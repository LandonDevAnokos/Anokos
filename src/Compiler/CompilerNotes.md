# Anokos Compiler Notes

A guide to `/src/Compiler` (33 `.tc` files, ~18,100 lines of HolyC): how the
compiler works, its quirks, and what makes it unique. Written for maintainers
and agents; every claim below was taken from reading the sources.

---

## 1. Overview

Files, grouped by role:

| Area | Files |
|---|---|
| Frontend entry | `CInit.tc`, `CMain.tc`, `CExcept.tc`, `CMisc.tc`, `CHash.tc`, `CExts.tc` |
| Lexing | `Lex.tc`, `LexLib.tc` |
| Parsing | `PrsLib.tc`, `PrsExp.tc`, `PrsStmt.tc`, `PrsVar.tc` |
| Optimizer | `OptLib.tc`, `OptPass012.tc`, `OptPass3.tc`, `OptPass4.tc`, `OptPass5.tc`, `OptPass6.tc`, `OptPass789A.tc` |
| Code emission | `BackA.tc`, `BackB.tc`, `BackC.tc`, `BackFA.tc`, `BackFB.tc`, `BackLib.tc` |
| Embedded asm | `Asm.tc`, `AsmInit.tc`, `AsmLib.tc`, `AsmResolve.tc`, `UAsm.tc` |
| Floating-point templates | `Templates.tc` |

### The pipeline (from `COCCompile` in `PrsLib.tc`)

- **Passes 0/1/2** — `OptPass012` runs 3×: type resolution, constant
  folding, pointer scales, branch fusion (details in §3).
- **Pass 3** — `OptPass3`: stack layout of locals/temps.
- **Pass 4** — `OptPass4`: register allocation into `COptReg reg_offsets`.
- **Passes 5/6** — `OptPass5`/`OptPass6`: label resolution and layout.
- **Passes 7, 8, 9** — `OptPass789A`: instruction selection *and* x86-64
  encoding. **Pass 9 is repeated until the emitted code size stops
  shrinking** (a fixpoint, because branch encodings change size depending
  on distances). Growth is a hard error: `"Pass:9 Code Size"` +
  `"Compiler Optimization Error at "`.
- **Pass 10** — final emission into `buf` (JIT) or the AOT stream.
- **Fixups** — `CmpFixUpJITAsm`/`CmpFixUpAOTAsm` resolve relocation lists
  (`aotc->abss`, IET import/export lists).

---

## 2. Lexing and preprocessing (`Lex.tc`)

- Character-at-a-time lexer producing `TK_*` tokens.
- Preprocessing is minimal: `#define`, `#include`, `#if`, `#assert`, and
  `#exe{}` (compile-time execution).
- Errors/warnings are runtime-formatted via `LexExcept`/`LexWarn` using
  `$$"FL:%d"`-style location macros — file, line and column are built at
  report time, colored for the terminal.
- `no_warn` suppresses per-variable unused warnings (`PrsNoWarn`).

## 3. Parsing (`PrsExp.tc`, `PrsStmt.tc`, `PrsVar.tc`)

- **Operator-precedence state machine** with precedence and associativity
  packed into `I64` bitfields (quirky but compact).
- Output is a **linear `COC` list, not a tree** — this shapes everything
  downstream (§4, §7).
- **Types are star counts**: `ptr_stars_cnt` + raw type + `RTF_UNSIGNED`.
  Pointer arithmetic is scaled by a parser-inserted `IC_SIZEOF*IC_MUL` op.
- Functions returning ≤16 bytes get `Ff_RET1` (caller-cleanup convention):
  `if (0<tmpf->arg_cnt<<3<=I16_MAX && !Ff_DOT_DOT_DOT)`.
- **Switch** supports case *ranges* `a..b:` (via `TK_ELLIPSIS`), a dense
  jump table over 0..0xFFFF, nested `start:`/`end:` blocks, and the
  `nobound switch[...]` extension.
- **try/catch** is compiled to `SysTry()`/`SysUntry()` runtime unwinding
  with label addresses pushed on the stack; functions using try lose
  register optimization (`CCF_NO_REG_OPT`).
- Magic syntax: `Print()`/`PutChars()` with empty literals are implicit
  calls. Default args use `MLF_DFT_AVAILABLE`; varargs `MLF_DOT_DOT_DOT`.

## 4. Optimizer passes 0–6 (`OptPass012`, `OptPass3–6`, `OptLib`)

- **Pass 0** runs while parsing each *argument* of a function call, just to
  determine the expression type (for int↔F64 argument promotion).
- **Passes 1–2** (`OptPass012`, twice) walk the linear list and:
  - rebuild an expression tree per instruction into
    `tmpi->t.arg1_tree/arg2_tree` using a stack (`CPrsStk`);
  - constant-fold (`OptFixupBinaryOp1` → `FBO1_INT`/`FBO1_F64`/`NOT_CONST`;
    unary `~`, `-`, shifts fold too);
  - turns ×/÷ powers of two into `IC_SHL_CONST`/`IC_SHR_CONST`
    (`Bsf(i)==Bsr(i)`); unsigned `%` power of two becomes `AND mask`
    (pass 2, unsigned only);
  - chain-folds constants through ADD/SUB/MUL trees; folds constant casts
    (`IC_HOLYC_TYPECAST`);
  - recognizes `CALL,FS/GS,CALL_END,IMM,ADD,DEREF` → `IC_MOV_FS`/`MOV_GS`;
  - sets `ic_class2` (true result type) and pointer scale;
  - warns `"Dereference U0"` on derefs of zero-size types.
  - **Key rule: eliminated ops are set to NOP (`OptSetNOP1/2`), never
    freed** — stale tree links may still reference them. `OptLib.tc`
    comments this: "We might access freed entries in CICTreeLinks".
- **Branch optimization** (`OptLib`, huge and central): comparison+branch
  fuse into `IC_BR_EQU_EQU … IC_BR_LESS_EQU`; NOT+BR becomes inverted BR;
  `&&`/`||` become `IC_BR_AND_AND_ZERO`/`IC_BR_OR_OR_ZERO` short-circuits;
  BT/BTS/LBT/CARRY become `IC_BR_BT` etc. with `ICF_LOCK` propagation;
  CALL_END+BT fuses into CALL_END2. PUSH_CMP/POP_CMP give a three-address
  compare protocol. Because there is no CFG, "short-circuit" is just
  branch opcodes on a flat list.
- **Pass 3/4** — stack layout and register allocation into
  `COptReg reg_offsets[REG_REGS_NUM]`; register-allocated locals become
  `[RBP+offset]` in the prologue.
- **Pass 5/6** — label resolution (`OptLabelFwd`), jump tables,
  short-jump marking (`ICF_SHORT_JMP`), layout.

## 5. Instruction selection & emission (`OptPass789A`, `Back*.tc`)

- `OptPass789A` does selection *and* encoding in one pass at passes 7, 8,
  9, then **repeat pass 9 until size stops shrinking**; guard: on growth,
  `"Pass:9 Code Size"` + `"Compiler Optimization Error at"`. Only pass 10
  writes real bytes.
- Each `COC` maps to **raw x86-64 byte emission**: `ICU8/U16/U24/U32/U64`
  write opcode bytes; `ICMov`/`ICAddEct`/`ICShift`/… pick ModRM/REX/immed
  forms by hand. No assembler library — encodings like `0x03/0x0B/0x33`
  (AND/OR/XOR), `0x820F` sign-extended branches, `0x9948` (CQO signed
  div), `0xEB` (jmp) are literal in the source. Shortest-encoding
  selection is inline (imm8 vs imm32, imul vs LEA-as-add tricks).
- The fixpoint exists because encoding sizes depend on branch distances,
  which depend on sizes — chicken-and-egg solved by iterating.
- **F64 never uses SSE.** It runs on the x87 FPU through templates in
  `Templates.tc` (HolyC with embedded `asm{}`): `CMP_TEMPLATE_INC/DEC/MOD/
  LESS/…/SQR/ABS/SQRT/SIN/COS/TAN/ATAN/RDTSC/STRLEN/SIGN_I64`, dispatched
  via @-label tables and DU32 opcode jumps, with DONT_PUSH/DONT_POP/
  DONT_PUSH2 variants for stack hygiene. Quirks: FPTAN/FPATAN-based
  transcendental *retry loops* (FPTAN handles <~45°, code loops reducing
  the angle with FINCSTP); integer ops inside templates push/pop RAX.
  `ICf_DONT_PUSH_FLOAT0` tracks whether a float sits in an ST register.
- **Interrupt handlers** (`Ff_INTERRUPT`): special prologue/epilogue —
  clobbered-register push/pop, errcode popping (`Ff_HASERRCODE`), IRETQ
  (`0xCF48`), special LEAVE variants; `Ff_RET1`/`Ff_ARGPOP` choose
  `RET imm16` (caller cleanup) vs bare `RET`.

## 6. The embedded assembler (`Asm.tc`, `AsmResolve`, `UAsm`, `AsmLib/AsmInit`)

- `asm { }` blocks are assembled at compile time: `PrsAsmArg` parses
  registers (`[reg+reg*scale+disp]`) and size keywords (`I8/U8…I64/U64`
  via `HTT_ASM_KEYWORD`); `AsmMakeArgMask` builds the bit-mask of
  encodings each operand form accepts; `PrsAsmInst` scans the opcode
  table (`cmp.asm_hash`, `UAsm` hash for extended instructions) and picks
  the **shortest total encoding** (`"Invalid inst at"` if none). Handles
  REX, ModRM/SIB, segment prefixes, operand-size/address-size override
  prefixes, 16-bit AOT mode, ENTER's ending zero byte, RBP-ModRM cases.
- Warnings: `"no size specified at %s,%04d"`; `"could use I8 displacement
  at"`. Errors: `"Branch out of range at"`, `"Extern Not Allowed at"`.
- Relocation is **two-pass and list-based**: unknown labels go into
  `asm_undef_hash` lists (separate local and global); `CmpFixUpJITAsm`/
  `CmpFixUpAOTAsm` then patch entries (`IET_REL_I8…IET_IMM_I64`,
  `AAT_ADD_U8…AAT_SUB_U64`).
- `$$` is the current RIP. `@`-prefixed symbols are forward asm labels;
  labels get `CCodeMisc` entries (`CMT_ASM_LABEL`) finalized at pass 10 /
  fixup time.

## 7. AOT vs JIT and the `.BIN.Z` module format (`CMain.tc`)

- Same frontend and optimizer for both; `CCF_AOT_COMPILE` switches the
  backend details: direct `IC_CALL_IMPORT`/`IC_CALL_EXTERN` calls,
  RIP-relative globals, globals emitted into the module
  (`OPTf_GLBLS_ON_DATA_HEAP`), absolute-address fixups on `aotc->abss`.
- `CmpBuf` compiles a buffer (always AOT). `ExePutS`/`ExeFile` JIT-compile
  and run immediately — the kernel can compile and run code at runtime;
  the same compiler compiles the OS.
- AOT output is a **`.BIN.Z` file**: `CBinFile` header + machine code +
  **patch table** (`IET_ABS_ADDR`, `IET_DATA_HEAP`, export entries, import
  entries, `IET_END`). The loader reads the patch table and
  relocates/links the module. `#assert sizeof(CBinFile)-2<=I8_MAX` keeps
  the leading JMP rel8 (`0xEB…`) in range.
- Errors are exceptions: the compiler catches via
  `Fs->except_ch == 'Compiler'`, so a bad statement doesn't kill the
  session; error/warning counts are returned.

---

## 8. Quirks checklist

1. **Types as star counts.** Class identity is mostly `ptr_stars_cnt` +
   raw type + signedness flag; no full struct type graph. Member access
   relies on `OptClassFwd`/`COptMemberVar`; class forwarding handles
   unions and single inheritance (`"Only one base class allowed at this
   time at"`).
2. **No CFG.** Control flow is a flat `COC` list; branches are opcodes
   (`IC_BR_*`), short-circuits are built in the optimizer, labels fixed up
   in passes 5/6. Register allocation is a simple linear assignment to
   RBP-relative slots, not graph coloring.
3. **NOPs instead of deletion.** Optimizer removes ops by setting
   `IC_NOP1`; memory is deliberately kept because tree nodes can be
   referenced after removal.
4. **Size-fixpoint compilation.** Pass 9 repeats until size stops
   shrinking; growth is a hard error. Cheap and effective, but the guard
   only catches growth.
5. **FPU-based F64.** No SSE anywhere in generated float code; x87
   semantics, with FPTAN/FPATAN range-reduction retry loops.
6. **Hand-rolled encoders.** Literal hex bytes in the source; no external
   assembler; the only disassembly is the built-in `Un()` under
   `OPTf_TRACE`.
7. **try/catch by runtime unwinding** (`SysTry`/`SysUntry` + label
   addresses on the stack), not SEH; try forfeits register optimization.
8. **Magic built-ins.** `Print()`/`PutChars()` with empty literals; `$$` =
   current RIP in asm; `no_warn` keyword.
9. **Two-pass asm label resolution** with separate local/global undef
   hash lists; externs inside asm are an error.
10. **AOT-only corners.** `__`-prefixed extern/import symbols, `"import
    not needed at"` outside AOT, 16-bit mode via `aotc->seg_size==16`,
    heap globals, patch tables.
11. **Style quirks.** Terse three-letter prefixes (Prs/Lex/Opt/IC/CO\*);
    precedence+assoc+flags bit-packed into `I64`s; `start:`/`end:` labels
    inside switches; error strings assembled at runtime from literals.

## 9. What makes this compiler unique

1. **Fully self-hosted, no external toolchain.** The compiler is HolyC,
   compiles itself, and contains its own embedded assembler and
   disassembler (`Un`). Even the OS loader format (BIN.Z + patch table)
   is produced by its own `Cmp()`.
2. **HolyC is not C.** Use-before-declare is the norm; `switch` on any
   scalar; case ranges `a..b:`; nested labeled blocks inside switch;
   `class`/`union` keywords with single inheritance and member
   functions; try/catch as language keywords over a custom unwinder;
   `#exe{}` compile-time execution.
3. **"Linear list + repeated passes" architecture.** ~250 `IC_*` pseudo
   ops over a flat list; passes rebuild subtrees on demand; a size
   fixpoint settles encoding-dependent layout. Closer to an interpreter's
   expression compiler than LLVM.
4. **Types as pointer-star counts** with signedness as a flag — tiny and
   fast, enough for HolyC semantics (values are I64s).
5. **F64 on x87 via HolyC-embedded-asm templates**, dispatched by @-label
   tables, including classic angle-reduction tricks.
6. **Terminal-only, screen-addressed diagnostics** with compiler-internal
   formatted, colored errors; interactive compile-and-run from the kernel
   IDE (`ExePutS`/`RunFile`).
7. **x86-64 IS the backend vocabulary.** No abstract IR/ISAs — the
   optimizer fuses x86-specific instruction families (BT/CARRY →
   bit-test branches, CALL_END2 fusion, PUSH_CMP three-address compares).
8. **The source tree doubles as documentation** via `$LK,"name",A=
   "file,fn"$` cross-reference links.

**In short:** a tiny, self-hosting, x86-64-native HolyC compiler that
treats types, branches and encodings as flat data, folds and fuses
everything it can in linear passes, iterates encoding sizes to a
fixpoint, and gets floating-point and exception handling to work with
hand-written templates and a custom unwinder.