"""ARM64 (AArch64) assembler for asm {} blocks: port of src/Compiler/AsmArm64.TC.

Used instead of the x86 instruction parser when OPTf_ARM64 is on: PrsAsmBlk
(asm.py) offers each line to PrsArm64Ins first.  Labels, ALIGN, DU8..DU64
and the rest of PrsAsmBlk work as for x86.  Syntax is standard ARM64 except
that immediates have no '#', mnemonics/registers/conditions are not case
sensitive, B.EQ and BEQ are both accepted, MOV Xd,imm64 expands to
MOVZ/MOVN/MOVK, out-of-range load/store offsets become MOV X17,off plus a
register-offset access, and the x86 one-liners shared kernel code uses
(CLI STI PUSHFD POPFD PAUSE HLT WBINVD CLD) get ARM64 meanings.

Label operands (B BL B.cond CBZ CBNZ TBZ TBNZ ADR ADRP LDR-literal) are PC
relative: resolved now with A64PatchRel or later through AsmUnresolvedAdd
with an IET_A64_* type.

The encoders (A64Movz, A64AddImm, A64Mrs, ...) and A64PatchRel live in
arm64_lib.py (Arm64Lib.TC) and are called by name through link.py.
Out-parameters (`I64 *_kind`, `Bool *_sp`) are Refs.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403

__export__ = ["a64_cond_names", "a64_sysreg_names", "a64_sysreg_codes"]

A64K_X = 1   # 64-bit general register
A64K_W = 2   # 32-bit general register
A64K_D = 3   # 64-bit FP/SIMD register
A64K_Q = 4   # 128-bit FP/SIMD register

# #defines of Arm64Lib.TC this file uses (same values; arm64_lib.py has them too).
A64_SP = 31
A64_ZR = 31
A64_IP0 = 16
A64_IP1 = 17
A64C_HS = 2
A64C_LO = 3
A64SR_DAIF = 0x33421
A64LS_STRX = 0xF8000000
A64LS_LDRX = 0xF8400000
A64_DSB_SY = 0xD5033F9F
A64OP_ORR = 0xAA000000
IET_A64_B26 = 32
IET_A64_B19 = 34
IET_A64_B14 = 36
IET_A64_ADR21 = 38
IET_A64_ADRP = 40

a64_cond_names = [b"EQ", b"NE", b"HS", b"LO", b"MI", b"PL", b"VS", b"VC",
                  b"HI", b"LS", b"GE", b"LT", b"GT", b"LE", b"AL", b"NV"]

# System registers: op0<<16+op1<<12+CRn<<8+CRm<<4+op2
A64_SYSREGS_NUM = 75
a64_sysreg_names = [
    b"CurrentEL", b"DAIF", b"NZCV", b"SPSel", b"FPCR", b"FPSR",
    b"SCTLR_EL1", b"SCTLR_EL2", b"SCTLR_EL3", b"ACTLR_EL1", b"CPACR_EL1",
    b"HCR_EL2", b"CPTR_EL2", b"HSTR_EL2", b"SCR_EL3",
    b"TTBR0_EL1", b"TTBR1_EL1", b"TCR_EL1", b"TTBR0_EL2", b"TCR_EL2",
    b"SPSR_EL1", b"ELR_EL1", b"SP_EL0", b"SPSR_EL2", b"ELR_EL2", b"SP_EL1",
    b"SPSR_EL3", b"ELR_EL3", b"SP_EL2",
    b"ESR_EL1", b"ESR_EL2", b"ESR_EL3", b"FAR_EL1", b"FAR_EL2", b"PAR_EL1",
    b"MAIR_EL1", b"MAIR_EL2", b"VBAR_EL1", b"VBAR_EL2", b"VBAR_EL3", b"ISR_EL1",
    b"CONTEXTIDR_EL1", b"TPIDR_EL1", b"TPIDR_EL0", b"TPIDRRO_EL0", b"TPIDR_EL2",
    b"MIDR_EL1", b"MPIDR_EL1", b"REVIDR_EL1",
    b"ID_AA64PFR0_EL1", b"ID_AA64MMFR0_EL1", b"ID_AA64ISAR0_EL1",
    b"CTR_EL0", b"DCZID_EL0",
    b"CNTFRQ_EL0", b"CNTPCT_EL0", b"CNTVCT_EL0",
    b"CNTP_TVAL_EL0", b"CNTP_CTL_EL0", b"CNTP_CVAL_EL0",
    b"CNTV_TVAL_EL0", b"CNTV_CTL_EL0", b"CNTV_CVAL_EL0",
    b"CNTKCTL_EL1", b"CNTHCTL_EL2", b"CNTVOFF_EL2", b"VPIDR_EL2", b"VMPIDR_EL2",
    b"ICC_SRE_EL1", b"ICC_IAR1_EL1", b"ICC_EOIR1_EL1", b"ICC_PMR_EL1",
    b"ICC_IGRPEN1_EL1", b"ICC_SRE_EL2", b"ICC_CTLR_EL1",
]
a64_sysreg_codes = [
    0x30422, 0x33421, 0x33420, 0x30420, 0x33440, 0x33441,
    0x30100, 0x34100, 0x36100, 0x30101, 0x30102,
    0x34110, 0x34112, 0x34113, 0x36110,
    0x30200, 0x30201, 0x30202, 0x34200, 0x34202,
    0x30400, 0x30401, 0x30410, 0x34400, 0x34401, 0x34410,
    0x36400, 0x36401, 0x36410,
    0x30520, 0x34520, 0x36520, 0x30600, 0x34600, 0x30740,
    0x30A20, 0x34A20, 0x30C00, 0x34C00, 0x36C00, 0x30C10,
    0x30D01, 0x30D04, 0x33D02, 0x33D03, 0x34D02,
    0x30000, 0x30005, 0x30006,
    0x30040, 0x30070, 0x30060,
    0x33001, 0x33007,
    0x33E00, 0x33E01, 0x33E02,
    0x33E20, 0x33E21, 0x33E22,
    0x33E30, 0x33E31, 0x33E32,
    0x30E10, 0x34E10, 0x34E03, 0x34000, 0x34005,
    0x30CC5, 0x30CC0, 0x30CC1, 0x30460,
    0x30CC7, 0x34C95, 0x30CC4,
]
assert len(a64_sysreg_names) == A64_SYSREGS_NUM == len(a64_sysreg_codes)


def A64Upper(src, max_=STR_LEN):
    """A64Upper: upper-case copy of src, at most max-1 chars (returns it)."""
    src = StrNew(src)[:max_ - 1]
    return bytes(ToUpper(c) for c in src)


def A64RegStr(st, _kind, _r, _sp):
    """A64RegStr: is st an ARM64 register name?  Sets _kind/_r/_sp (Refs)."""
    if st is None or StrLen(st) >= 8:
        return False
    buf = A64Upper(st, 8)
    _sp.v = False
    if buf == b"SP":
        _kind.v, _r.v, _sp.v = A64K_X, 31, True
        return True
    if buf == b"WSP":
        _kind.v, _r.v, _sp.v = A64K_W, 31, True
        return True
    if buf == b"XZR":
        _kind.v, _r.v = A64K_X, 31
        return True
    if buf == b"WZR":
        _kind.v, _r.v = A64K_W, 31
        return True
    if buf == b"LR":
        _kind.v, _r.v = A64K_X, 30
        return True
    if buf == b"FP":
        _kind.v, _r.v = A64K_X, 29
        return True
    c = buf[:1]
    if c == b"X":
        _kind.v = A64K_X
    elif c == b"W":
        _kind.v = A64K_W
    elif c == b"D":
        _kind.v = A64K_D
    elif c == b"Q":
        _kind.v = A64K_Q
    else:
        return False
    if len(buf) < 2:
        return False
    n = 0
    for ch in buf[1:]:
        if not (0x30 <= ch <= 0x39):
            return False
        n = n * 10 + ch - 0x30
    if (_kind.v <= A64K_W and n > 30) or n > 31:
        return False
    _r.v = n
    return True


def A64AtReg(cc):
    return cc.token == TK_IDENT and A64RegStr(cc.cur_str, Ref(0), Ref(0), Ref(False))


def A64PReg(cc, _kind, _sp=None):
    """A64PReg: parse a register, return its number."""
    k, r, sp = Ref(0), Ref(0), Ref(False)
    if cc.token != TK_IDENT or not A64RegStr(cc.cur_str, k, r, sp):
        LexExcept(cc, "Expecting ARM64 register at ")
    Lex(cc)
    if _kind is not None:
        _kind.v = k.v
    if _sp is not None:
        _sp.v = sp.v
    return r.v


def A64PGReg(cc, _kind, _sp=None):
    """A64PGReg: a general purpose register (X or W)."""
    r = A64PReg(cc, _kind, _sp)
    if _kind.v != A64K_X and _kind.v != A64K_W:
        LexExcept(cc, "Expecting X or W register at ")
    return r


def A64PComma(cc):
    if cc.token != ord(","):
        LexExcept(cc, "Expecting ',' at ")
    Lex(cc)


def A64TryComma(cc):
    if cc.token == ord(","):
        Lex(cc)
        return True
    return False


def A64PChar(cc, ch):
    if cc.token != ch:
        LexExcept(cc, "Expecting '%c' at " % ch)
    Lex(cc)


def A64PImm(cc):
    """A64PImm: constant expression (no '#')."""
    return AsmLexExpression(cc)


def A64IdentIs(cc, name):
    if cc.token != TK_IDENT:
        return False
    return A64Upper(cc.cur_str, STR_LEN) == name


def A64CondStr(st):
    if st is None or StrLen(st) >= 8:
        return -1
    buf = A64Upper(st, 8)
    if buf == b"CS":
        return A64C_HS
    if buf == b"CC":
        return A64C_LO
    for i in range(16):
        if buf == a64_cond_names[i]:
            return i
    return -1


def A64PCond(cc):
    c = -1
    if cc.token == TK_IDENT:
        c = A64CondStr(cc.cur_str)
    if c < 0:
        LexExcept(cc, "Expecting condition (EQ,NE,...) at ")
    Lex(cc)
    return c


def A64PShift(cc, _type, _amt):
    """A64PShift: optional ",LSL n" etc.  Call after the comma was seen."""
    if A64IdentIs(cc, b"LSL"):
        _type.v = 0
    elif A64IdentIs(cc, b"LSR"):
        _type.v = 1
    elif A64IdentIs(cc, b"ASR"):
        _type.v = 2
    elif A64IdentIs(cc, b"ROR"):
        _type.v = 3
    else:
        return False
    Lex(cc)
    _amt.v = A64PImm(cc)
    return True


def A64BitmaskImm(v, is64):
    """A64BitmaskImm: logical immediate encoding N:immr:imms (13 bits), or
    -1.  Works on the 64-bit pattern as TerryC's I64 arithmetic does."""
    if not is64:
        v = I64((v & 0xFFFFFFFF) | (v << 32))
    v = I64(v)
    if not v or v == -1:
        return -1
    u = v & M64
    size = 64
    while size > 2:
        mask = (1 << (size >> 1)) - 1
        if (u & mask) != ((u >> (size >> 1)) & mask):
            break
        size >>= 1
    if size == 64:
        mask = M64
    else:
        mask = (1 << size) - 1
    elem = u & mask
    ones = bin(elem).count("1")
    if ones == size:
        return -1
    pat = (1 << ones) - 1
    for r in range(size):
        if not r:
            rot = pat
        else:
            rot = ((pat >> r) | (pat << (size - r))) & mask
        if rot == elem:
            i = (((-size) << 1) | (ones - 1)) & 0x3F
            if size == 64:
                return 0x1000 | (r << 6) | i
            return (r << 6) | i
    return -1


def A64Sf(ins, kind):
    """A64Sf: clear the 64-bit (sf) bit for W registers."""
    ins &= 0xFFFFFFFF
    if kind == A64K_W:
        return ins & 0x7FFFFFFF
    return ins


def A64Emit(cc, ins):
    if cc.aotc.rip & 3:
        LexExcept(cc, "ARM64 instruction not 4-byte aligned (add ALIGN 4,0) at ")
    AOTStoreCodeU32(cc, ins & 0xFFFFFFFF)


def A64EmitRel(cc, ins, type_):
    """A64EmitRel: emit ins with a PC-relative label operand parsed from the
    source; resolve it now or leave it to AsmResolve."""
    rip = cc.aotc.rip
    lh = gh = None
    cc.asm_undef_hash = None
    cc.abs_cnts.set_i64(0)
    cc.flags &= ~(CCF_UNRESOLVED + CCF_LOCAL)
    mc = Ref()
    if not IsLexExpression2Bin(cc, mc):
        LexExcept(cc, "Expecting a label at ")
    mc = mc.v
    if cc.abs_cnts.externs:
        LexExcept(cc, "Extern Not Allowed at ")
    A64Emit(cc, ins)
    if cc.flags & CCF_UNRESOLVED:
        if cc.flags & CCF_LOCAL:
            lh = cc.asm_undef_hash
        else:
            gh = cc.asm_undef_hash
        cc.asm_undef_hash = None
        AsmUnresolvedAdd(cc, mc, type_, rip, rip, lh, gh, cc.lex_include_stk.line_num, False)
    else:
        val = Call(mc)
        if cc.asm_undef_hash:
            cc.asm_undef_hash = None
        A64PatchRel(cc, rip, type_, val - rip)


def _movimm(d, v):
    """A64MovImm(tmp,d,v) -> list of instructions (tolerates a buf that is
    filled by index or appended to)."""
    tmp = [0] * 4
    cnt = A64MovImm(tmp, d, v)
    if len(tmp) > 4:
        tmp = tmp[4:]
    return cnt, tmp


def A64PMovImm(cc, d, kind, v):
    """A64PMovImm: MOV Rd,imm with the shortest sequence."""
    if kind == A64K_W:
        v &= 0xFFFFFFFF
    if kind == A64K_W and v >> 16 and (v & 0xFFFF) != 0 and (~v & 0xFFFF0000) != 0:
        bm = A64BitmaskImm(v, False)
        if bm >= 0:
            A64Emit(cc, 0x32000000 | (bm << 10) | (A64_ZR << 5) | d)   # ORR Wd,WZR,imm
            return
    cnt, tmp = _movimm(d, v)
    if kind == A64K_W and cnt > 2:
        A64Emit(cc, A64Sf(A64Movz(d, v & 0xFFFF), kind))
        A64Emit(cc, A64Sf(A64Movk(d, (v >> 16) & 0xFFFF, 1), kind))
        return
    if cnt > 1 and kind == A64K_X:
        bm = A64BitmaskImm(v, True)
        if bm >= 0:
            A64Emit(cc, 0xB2000000 | (bm << 10) | (A64_ZR << 5) | d)   # ORR Xd,XZR,imm
            return
    for i in range(cnt):
        A64Emit(cc, A64Sf(tmp[i], kind))


def A64PAddSub(cc, sub, set_flags, no_dst):
    """A64PAddSub: ADD ADDS SUB SUBS CMP CMN."""
    d = A64_ZR
    kd, kn, km = Ref(A64K_X), Ref(0), Ref(0)
    dsp, nsp, msp = Ref(False), Ref(False), Ref(False)
    shift12 = False
    if not no_dst:
        d = A64PGReg(cc, kd, dsp)
        A64PComma(cc)
    n = A64PGReg(cc, kn, nsp)
    if no_dst:
        kd.v = kn.v
    A64PComma(cc)
    if A64AtReg(cc):
        m = A64PGReg(cc, km, msp)
        st, amt = Ref(0), Ref(0)
        if A64TryComma(cc) and not A64PShift(cc, st, amt):
            LexExcept(cc, "Expecting shift at ")
        if dsp.v or nsp.v:   # Extended register form (allows SP)
            if st.v or amt.v > 4:
                LexExcept(cc, "Only LSL 0-4 with SP at ")
            ins = 0x8B206000
            if kd.v == A64K_W:
                ins = 0x0B204000
        else:
            ins = A64Sf(0x8B000000, kd.v) | (st.v << 22)
        if sub:
            ins |= 0x40000000
        if set_flags:
            ins |= 0x20000000
        A64Emit(cc, ins | (m << 16) | (amt.v << 10) | (n << 5) | d)
    else:
        v = A64PImm(cc)
        if A64TryComma(cc):
            st, amt = Ref(0), Ref(0)
            if not A64PShift(cc, st, amt) or st.v or (amt.v != 12 and amt.v):
                LexExcept(cc, "Expecting LSL 12 at ")
            if amt.v:
                v = I64(v << 12)
        if v < 0:
            v = -v
            sub = not sub
        if v >= 0x1000:
            if v & 0xFFF or v >= 0x1000000:
                LexExcept(cc, "Immediate doesn't fit ADD/SUB (12 bits, optionally <<12) at ")
            v >>= 12
            shift12 = True
        ins = A64Sf(0x91000000, kd.v)
        if sub:
            ins |= 0x40000000
        if set_flags:
            ins |= 0x20000000
        if shift12:
            ins |= 0x400000
        A64Emit(cc, ins | (v << 10) | (n << 5) | d)


def A64PLogic(cc, op_reg, op_imm, no_dst, invert_imm):
    """A64PLogic: AND ANDS ORR EOR BIC ORN EON BICS TST."""
    d = A64_ZR
    kd, k, sp = Ref(A64K_X), Ref(0), Ref(False)
    if not no_dst:
        d = A64PGReg(cc, kd, sp)
        A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    if no_dst:
        kd.v = k.v
    A64PComma(cc)
    if A64AtReg(cc):
        m = A64PGReg(cc, k, sp)
        st, amt = Ref(0), Ref(0)
        if A64TryComma(cc) and not A64PShift(cc, st, amt):
            LexExcept(cc, "Expecting shift at ")
        A64Emit(cc, A64Sf(op_reg, kd.v) | (st.v << 22) | (m << 16) | (amt.v << 10) | (n << 5) | d)
    else:
        if not op_imm:
            LexExcept(cc, "No immediate form at ")
        v = A64PImm(cc)
        if invert_imm:
            v = ~v
        bm = A64BitmaskImm(v, kd.v == A64K_X)
        if bm < 0:
            LexExcept(cc, "Immediate is not a valid ARM64 bitmask at ")
        A64Emit(cc, A64Sf(op_imm, kd.v) | (bm << 10) | (n << 5) | d)


def A64PMov(cc):
    kd, kn, dsp, nsp = Ref(0), Ref(0), Ref(False), Ref(False)
    d = A64PGReg(cc, kd, dsp)
    A64PComma(cc)
    if A64AtReg(cc):
        n = A64PGReg(cc, kn, nsp)
        if dsp.v or nsp.v:
            A64Emit(cc, A64Sf(A64AddImm(d, n, 0), kd.v))
        else:
            A64Emit(cc, A64Sf(A64Alu(A64OP_ORR, d, A64_ZR, n), kd.v))
    else:
        A64PMovImm(cc, d, kd.v, A64PImm(cc))


def A64PMovWide(cc, op):
    """A64PMovWide: MOVZ MOVN MOVK Rd,imm16{,LSL n}."""
    k, sp = Ref(0), Ref(False)
    st, amt = Ref(0), Ref(0)
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    v = A64PImm(cc)
    if A64TryComma(cc) and (not A64PShift(cc, st, amt) or st.v or amt.v & 15):
        LexExcept(cc, "Expecting LSL 0/16/32/48 at ")
    A64Emit(cc, A64Sf(op, k.v) | ((amt.v >> 4) << 21) | ((v & 0xFFFF) << 5) | d)


def A64PShiftIns(cc, type_):
    """A64PShiftIns: LSL LSR ASR ROR, register or immediate amount."""
    k, sp = Ref(0), Ref(False)
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    A64PComma(cc)
    if A64AtReg(cc):
        m = A64PGReg(cc, k, sp)
        A64Emit(cc, A64Sf(0x9AC02000 | (type_ << 10), k.v) | (m << 16) | (n << 5) | d)
        return
    s = A64PImm(cc)
    if k.v == A64K_W:
        size = 32
    else:
        size = 64
    s &= size - 1
    if type_ == 0:   # LSL = UBFM d,n,-s,size-1-s
        ins = A64Sf(0xD3400000, k.v)
        if k.v == A64K_W:
            ins &= ~0x400000
        A64Emit(cc, ins | (((size - s) & (size - 1)) << 16) | ((size - 1 - s) << 10) | (n << 5) | d)
    elif type_ == 1:   # LSR = UBFM d,n,s,size-1
        ins = A64Sf(0xD3400000, k.v)
        if k.v == A64K_W:
            ins &= ~0x400000
        A64Emit(cc, ins | (s << 16) | ((size - 1) << 10) | (n << 5) | d)
    elif type_ == 2:   # ASR = SBFM d,n,s,size-1
        ins = A64Sf(0x93400000, k.v)
        if k.v == A64K_W:
            ins &= ~0x400000
        A64Emit(cc, ins | (s << 16) | ((size - 1) << 10) | (n << 5) | d)
    elif type_ == 3:   # ROR = EXTR d,n,n,s
        if k.v == A64K_W:
            ins = 0x13800000
        else:
            ins = 0x93C00000
        A64Emit(cc, ins | (n << 16) | (s << 10) | (n << 5) | d)


def A64PBitfield(cc, op, form):
    """A64PBitfield: form 0: xBFM d,n,immr,imms  1: xBFX d,n,lsb,width
    2: BFI d,n,lsb,width."""
    k, sp = Ref(0), Ref(False)
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    A64PComma(cc)
    a = A64PImm(cc)
    A64PComma(cc)
    b = A64PImm(cc)
    size = 32 if k.v == A64K_W else 64
    if form == 1:
        b = a + b - 1
    elif form == 2:
        b = b - 1
        a = (-a) & (size - 1)
    ins = A64Sf(op, k.v)
    if k.v == A64K_W:
        ins &= ~0x400000
    A64Emit(cc, ins | ((a & 63) << 16) | ((b & 63) << 10) | (n << 5) | d)


def A64PExtend(cc, op, imms):
    """A64PExtend: UXTB UXTH SXTB SXTH SXTW."""
    kd, kn, sp = Ref(0), Ref(0), Ref(False)
    d = A64PGReg(cc, kd, sp)
    A64PComma(cc)
    n = A64PGReg(cc, kn, sp)
    ins = A64Sf(op, kd.v)
    if kd.v == A64K_W:
        ins &= ~0x400000
    A64Emit(cc, ins | (imms << 10) | (n << 5) | d)


def A64PRR(cc, op):
    """A64PRR: op Rd,Rn."""
    k, sp = Ref(0), Ref(False)
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    A64Emit(cc, A64Sf(op, k.v) | (n << 5) | d)


def A64PRRR(cc, op, has_ra=False):
    """A64PRRR: op Rd,Rn,Rm{,Ra}."""
    k, sp = Ref(0), Ref(False)
    a = A64_ZR
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    A64PComma(cc)
    m = A64PGReg(cc, k, sp)
    if has_ra:
        A64PComma(cc)
        a = A64PGReg(cc, k, sp)
    A64Emit(cc, A64Sf(op, k.v) | (m << 16) | (a << 10) | (n << 5) | d)


def A64PCondSel(cc, op):
    """A64PCondSel: CSEL CSINC CSINV CSNEG Rd,Rn,Rm,cond."""
    k, sp = Ref(0), Ref(False)
    d = A64PGReg(cc, k, sp)
    A64PComma(cc)
    n = A64PGReg(cc, k, sp)
    A64PComma(cc)
    m = A64PGReg(cc, k, sp)
    A64PComma(cc)
    c = A64PCond(cc)
    A64Emit(cc, A64Sf(op, k.v) | (m << 16) | (c << 12) | (n << 5) | d)


def A64PLdSt(cc, op_x, op_w, lit_x, lit_w, is_store, unscaled_only=False):
    """A64PLdSt: op Rt,[Rn{,imm}]{!} | [Rn],imm | [Rn,Rm{,LSL s}] | label.
    op_x/op_w are LDUR-style opcodes for X/W (or D/Q) registers.  For
    byte/half and LDRSW forms op_w is used for both register kinds."""
    k, kn, sp = Ref(0), Ref(0), Ref(False)
    pre = post = is_reg = False
    st, amt = Ref(0), Ref(0)
    m = 0
    t = A64PReg(cc, k, sp)
    A64PComma(cc)
    op = 0
    scale = 0
    if k.v == A64K_X:
        op, scale = op_x, 3
    elif k.v == A64K_W:
        op, scale = op_w, 2
    elif k.v == A64K_D:
        op, scale = 0xFC000000, 3
    elif k.v == A64K_Q:
        op, scale = 0x3C800000, 4
    if k.v >= A64K_D:
        if not is_store:
            op |= 0x400000
        lit_x = lit_w = 0x5C000000
        if k.v == A64K_Q:
            lit_x = lit_w = 0x9C000000
    if op_x == op_w and k.v <= A64K_W:   # Byte/half/LDRSW: the size is in the opcode
        scale = (op >> 30) & 3
    if cc.token != ord("["):   # PC-relative literal
        if is_store or not lit_x:
            LexExcept(cc, "Expecting '[' at ")
        if k.v == A64K_W:
            A64EmitRel(cc, lit_w | t, IET_A64_B19)
        else:
            A64EmitRel(cc, lit_x | t, IET_A64_B19)
        return
    Lex(cc)
    n = A64PReg(cc, kn, sp)
    v = 0
    if A64TryComma(cc):
        if A64AtReg(cc):
            m = A64PReg(cc, kn, sp)
            is_reg = True
            st.v = 0
            amt.v = 0
            if A64TryComma(cc) and (not A64PShift(cc, st, amt) or st.v or (amt.v and amt.v != scale)):
                LexExcept(cc, "Expecting LSL 0 or the access size shift at ")
        else:
            v = A64PImm(cc)
    A64PChar(cc, ord("]"))
    if cc.token == ord("!"):
        Lex(cc)
        pre = True
    elif not is_reg and A64TryComma(cc):
        v = A64PImm(cc)
        post = True
    if is_reg:
        op |= 0x206800 | (m << 16)
        if amt.v:
            op |= 0x1000
        A64Emit(cc, op | (n << 5) | t)
    elif pre or post:
        if not (-256 <= v <= 255):
            LexExcept(cc, "Pre/post index must be -256..255 at ")
        if pre:
            op |= 0xC00
        else:
            op |= 0x400
        A64Emit(cc, op | ((v & 0x1FF) << 12) | (n << 5) | t)
    elif not unscaled_only and v >= 0 and not (v & ((1 << scale) - 1)) and (v >> scale) < 4096:
        A64Emit(cc, op | 0x01000000 | ((v >> scale) << 10) | (n << 5) | t)
    elif -256 <= v <= 255:
        A64Emit(cc, op | ((v & 0x1FF) << 12) | (n << 5) | t)
    elif n == A64_IP1:
        LexExcept(cc, "Offset out of range (X17 base can't use the long form) at ")
    else:   # Packed TerryC classes give odd offsets: MOV X17,off / op t,[n,X17]
        A64PMovImm(cc, A64_IP1, A64K_X, v)
        A64Emit(cc, op | 0x206800 | (A64_IP1 << 16) | (n << 5) | t)


def A64PLdStPair(cc, is_load):
    """A64PLdStPair: LDP/STP Rt,Rt2,[Rn{,imm}]{!} | [Rn],imm."""
    k, k2, sp = Ref(0), Ref(0), Ref(False)
    v = 0
    pre = post = False
    t = A64PReg(cc, k, sp)
    A64PComma(cc)
    t2 = A64PReg(cc, k2, sp)
    A64PComma(cc)
    op = 0
    scale = 0
    if k.v == A64K_X:
        op, scale = 0xA9000000, 3
    elif k.v == A64K_W:
        op, scale = 0x29000000, 2
    elif k.v == A64K_D:
        op, scale = 0x6D000000, 3
    elif k.v == A64K_Q:
        op, scale = 0xAD000000, 4
    if is_load:
        op |= 0x400000
    A64PChar(cc, ord("["))
    n = A64PReg(cc, k2, sp)
    if A64TryComma(cc):
        v = A64PImm(cc)
    A64PChar(cc, ord("]"))
    if cc.token == ord("!"):
        Lex(cc)
        pre = True
    elif A64TryComma(cc):
        v = A64PImm(cc)
        post = True
    if v & ((1 << scale) - 1) or not (-64 <= (v >> scale) <= 63):
        LexExcept(cc, "LDP/STP offset out of range or misaligned at ")
    if pre:
        op |= 0x800000
    elif post:
        op = op & ~0x1000000 | 0x800000
    A64Emit(cc, op | (((v >> scale) & 0x7F) << 15) | (t2 << 10) | (n << 5) | t)


def A64PExcl(cc, op_x, op_w, has_status):
    """A64PExcl: LDXR LDAXR LDAR STXR STLXR STLR (byte forms pass
    op_x==op_w)."""
    k, k2, sp = Ref(0), Ref(0), Ref(False)
    s = A64_ZR
    if has_status:
        s = A64PGReg(cc, k, sp)
        A64PComma(cc)
    t = A64PGReg(cc, k, sp)
    A64PComma(cc)
    A64PChar(cc, ord("["))
    n = A64PReg(cc, k2, sp)
    if A64TryComma(cc) and A64PImm(cc):
        LexExcept(cc, "Exclusive access takes no offset at ")
    A64PChar(cc, ord("]"))
    op = op_w if k.v == A64K_W else op_x
    if has_status:
        op |= s << 16
    A64Emit(cc, op | (n << 5) | t)


def A64PSysReg(cc):
    if cc.token != TK_IDENT:
        LexExcept(cc, "Expecting system register at ")
    buf = A64Upper(cc.cur_str, STR_LEN)
    for i, name in enumerate(a64_sysreg_names):
        if buf == A64Upper(name, STR_LEN):
            Lex(cc)
            return a64_sysreg_codes[i]
    LexExcept(cc, "Unknown system register at ")
    return 0


def A64PSys(cc, op1, crn, crm, op2, has_reg):
    """A64PSys: SYS-style ops: DC IC TLBI."""
    t = A64_ZR
    if has_reg:
        A64PComma(cc)
        t = A64PGReg(cc, Ref(0), Ref(False))
    A64Emit(cc, 0xD5080000 | (op1 << 16) | (crn << 12) | (crm << 8) | (op2 << 5) | t)


_BARRIERS = [(b"SY", 15), (b"ST", 14), (b"LD", 13), (b"ISH", 11), (b"ISHST", 10),
             (b"ISHLD", 9), (b"NSH", 7), (b"NSHST", 6), (b"OSH", 3), (b"OSHST", 2)]


def A64PBarrier(cc):
    for name, v in _BARRIERS:
        if A64IdentIs(cc, name):
            Lex(cc)
            return v
    return 15


def A64PBranchCond(cc, cond):
    A64EmitRel(cc, 0x54000000 | cond, IET_A64_B19)


# Table-driven parts of PrsArm64Ins: mnemonic -> handler(cc).  Each entry
# keeps the TerryC operands of the corresponding `if (!StrCmp(m,...))` line.
_SIMPLE = {   # mnemonic -> fixed instruction
    b"PAUSE": 0xD503203F, b"HLT": 0xD503207F, b"WBINVD": A64_DSB_SY, b"CLD": 0xD503201F,
    b"CLI": 0xD50343DF, b"STI": 0xD50343FF,
    b"NOP": 0xD503201F, b"YIELD": 0xD503203F, b"WFE": 0xD503205F, b"WFI": 0xD503207F,
    b"SEV": 0xD503209F, b"SEVL": 0xD50320BF, b"ERET": 0xD69F03E0,
}
_ADDSUB = {b"ADD": (False, False, False), b"ADDS": (False, True, False), b"SUB": (True, False, False),
           b"SUBS": (True, True, False), b"CMP": (True, True, True), b"CMN": (False, True, True)}
_LOGIC = {b"AND": (0x8A000000, 0x92000000, False, False), b"ANDS": (0xEA000000, 0xF2000000, False, False),
          b"ORR": (0xAA000000, 0xB2000000, False, False), b"EOR": (0xCA000000, 0xD2000000, False, False),
          b"BIC": (0x8A200000, 0x92000000, False, True), b"BICS": (0xEA200000, 0xF2000000, False, True),
          b"ORN": (0xAA200000, 0xB2000000, False, True), b"EON": (0xCA200000, 0xD2000000, False, True),
          b"TST": (0xEA000000, 0xF2000000, True, False)}
_MOVWIDE = {b"MOVZ": 0xD2800000, b"MOVN": 0x92800000, b"MOVK": 0xF2800000}
_SHIFTS = {b"LSL": 0, b"LSR": 1, b"ASR": 2, b"ROR": 3}
_RRR = {b"MUL": (0x9B007C00, False), b"MADD": (0x9B000000, True), b"MSUB": (0x9B008000, True),
        b"UDIV": (0x9AC00800, False), b"SDIV": (0x9AC00C00, False), b"UMULH": (0x9BC07C00, False),
        b"SMULH": (0x9B407C00, False)}
_BITFIELD = {b"UBFM": (0xD3400000, 0), b"SBFM": (0x93400000, 0), b"BFM": (0xB3400000, 0),
             b"UBFX": (0xD3400000, 1), b"SBFX": (0x93400000, 1), b"BFI": (0xB3400000, 2)}
_EXTEND = {b"UXTB": (0xD3400000, 7), b"UXTH": (0xD3400000, 15), b"SXTB": (0x93400000, 7),
           b"SXTH": (0x93400000, 15), b"SXTW": (0x93400000, 31)}
_RR = {b"CLZ": 0xDAC01000, b"RBIT": 0xDAC00000, b"REV": 0xDAC00C00}
_CONDSEL = {b"CSEL": 0x9A800000, b"CSINC": 0x9A800400, b"CSINV": 0xDA800000, b"CSNEG": 0xDA800400}
_LDST = {   # op_x, op_w, lit_x, lit_w, is_store, unscaled_only
    b"LDR": (0xF8400000, 0xB8400000, 0x58000000, 0x18000000, False, False),
    b"STR": (0xF8000000, 0xB8000000, 0, 0, True, False),
    b"LDUR": (0xF8400000, 0xB8400000, 0, 0, False, True),
    b"STUR": (0xF8000000, 0xB8000000, 0, 0, True, True),
    b"LDRB": (0x38400000, 0x38400000, 0, 0, False, False),
    b"STRB": (0x38000000, 0x38000000, 0, 0, True, False),
    b"LDRH": (0x78400000, 0x78400000, 0, 0, False, False),
    b"STRH": (0x78000000, 0x78000000, 0, 0, True, False),
    b"LDRSB": (0x38800000, 0x38800000, 0, 0, False, False),
    b"LDRSH": (0x78800000, 0x78800000, 0, 0, False, False),
    b"LDRSW": (0xB8800000, 0xB8800000, 0x98000000, 0x98000000, False, False),
}
_EXCL = {b"LDXR": (0xC85F7C00, 0x885F7C00, False), b"LDAXR": (0xC85FFC00, 0x885FFC00, False),
         b"LDAR": (0xC8DFFC00, 0x88DFFC00, False), b"STXR": (0xC8007C00, 0x88007C00, True),
         b"STLXR": (0xC800FC00, 0x8800FC00, True), b"STLR": (0xC89FFC00, 0x889FFC00, False),
         b"LDAXRB": (0x085FFC00, 0x085FFC00, False), b"STLXRB": (0x0800FC00, 0x0800FC00, True),
         b"LDAXRH": (0x485FFC00, 0x485FFC00, False), b"STLXRH": (0x4800FC00, 0x4800FC00, True)}
_DC = [(b"CIVAC", (3, 7, 14, 1, True)), (b"CVAC", (3, 7, 10, 1, True)), (b"CVAU", (3, 7, 11, 1, True)),
       (b"IVAC", (0, 7, 6, 1, True)), (b"ZVA", (3, 7, 4, 1, True))]
_IC = [(b"IALLU", (0, 7, 5, 0, False)), (b"IALLUIS", (0, 7, 1, 0, False)), (b"IVAU", (3, 7, 5, 1, True))]
_TLBI = [(b"VMALLE1", (0, 8, 7, 0, False)), (b"VMALLE1IS", (0, 8, 3, 0, False)),
         (b"VAE1", (0, 8, 7, 1, True)), (b"VAE1IS", (0, 8, 3, 1, True)),
         (b"VAAE1", (0, 8, 7, 3, True)), (b"VAAE1IS", (0, 8, 3, 3, True)),
         (b"ALLE2", (4, 8, 7, 0, False))]
_EXC = {b"SVC": 0xD4000001, b"HVC": 0xD4000002, b"SMC": 0xD4000003, b"BRK": 0xD4200000}
_FOP2 = {b"FADD": 0x1E602800, b"FSUB": 0x1E603800, b"FMUL": 0x1E600800, b"FDIV": 0x1E601800,
         b"FMAX": 0x1E604800, b"FMIN": 0x1E605800}
_FOP1 = {b"FSQRT": 0x1E61C000, b"FABS": 0x1E60C000, b"FNEG": 0x1E614000, b"FRINTN": 0x1E644000,
         b"FRINTP": 0x1E64C000, b"FRINTM": 0x1E654000, b"FRINTZ": 0x1E65C000,
         b"FRINTA": 0x1E664000, b"FRINTX": 0x1E674000}


def _psys_choice(cc, choices, err):
    for name, a in choices:
        if A64IdentIs(cc, name):
            Lex(cc)
            A64PSys(cc, *a)
            return
    LexExcept(cc, err)


def PrsArm64Ins(cc):
    """PrsArm64Ins (AsmArm64.TC): assemble one ARM64 instruction.  False if
    the token isn't a mnemonic.  The mnemonic checks are done in the same
    order as the TerryC chain of `if (!StrCmp(m,...))`."""
    if cc.token != TK_IDENT or StrLen(cc.cur_str) >= STR_LEN - 1:
        return False
    m = A64Upper(cc.cur_str, STR_LEN)
    k = Ref(0)

    # x86 one-liners the shared kernel uses inside functions, given their
    # ARM64 meaning: the x86 interrupt flag becomes the DAIF I and F masks.
    if m in (b"CLI", b"STI"):
        Lex(cc)
        A64Emit(cc, _SIMPLE[m])
        return True
    if m == b"PUSHFD":   # MRS X16,DAIF / STR X16,[SP,-8]!
        Lex(cc)
        A64Emit(cc, A64Mrs(A64_IP0, A64SR_DAIF))
        A64Emit(cc, A64LSPre(A64LS_STRX, A64_IP0, A64_SP, -8))
        return True
    if m == b"POPFD":   # LDR X16,[SP],8 / MSR DAIF,X16
        Lex(cc)
        A64Emit(cc, A64LSPost(A64LS_LDRX, A64_IP0, A64_SP, 8))
        A64Emit(cc, A64Msr(A64SR_DAIF, A64_IP0))
        return True
    if m in (b"PAUSE", b"HLT", b"WBINVD", b"CLD"):
        Lex(cc)
        A64Emit(cc, _SIMPLE[m])
        return True

    # Branches
    if m == b"B":
        Lex(cc)
        if cc.token == ord("."):
            Lex(cc)
            A64PBranchCond(cc, A64PCond(cc))
        else:
            A64EmitRel(cc, 0x14000000, IET_A64_B26)
        return True
    if m == b"BL":
        Lex(cc)
        A64EmitRel(cc, 0x94000000, IET_A64_B26)
        return True
    if m == b"BR":
        Lex(cc)
        A64Emit(cc, A64Br(A64PGReg(cc, k)))
        return True
    if m == b"BLR":
        Lex(cc)
        A64Emit(cc, A64Blr(A64PGReg(cc, k)))
        return True
    if m == b"RET":
        Lex(cc)
        if A64AtReg(cc):
            A64Emit(cc, A64Ret(A64PGReg(cc, k)))
        else:
            A64Emit(cc, A64Ret())
        return True
    if m[:1] == b"B" and len(m) == 3:
        c = A64CondStr(m[1:])
        if c >= 0:   # BEQ BNE ...
            Lex(cc)
            A64PBranchCond(cc, c)
            return True
    if m in (b"CBZ", b"CBNZ"):
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        v = 0x34000000
        if m[2:3] == b"N":
            v = 0x35000000
        if k.v == A64K_X:
            v |= 0x80000000
        A64EmitRel(cc, v | d, IET_A64_B19)
        return True
    if m in (b"TBZ", b"TBNZ"):
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        n = A64PImm(cc) & 63
        A64PComma(cc)
        v = 0x36000000
        if m[2:3] == b"N":
            v = 0x37000000
        A64EmitRel(cc, v | ((n & 32) << 26) | ((n & 31) << 19) | d, IET_A64_B14)
        return True
    if m in (b"ADR", b"ADRP"):
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        if m[3:4] == b"P":
            A64EmitRel(cc, 0x90000000 | d, IET_A64_ADRP)
        else:
            A64EmitRel(cc, 0x10000000 | d, IET_A64_ADR21)
        return True

    # Arithmetic and logic
    if m in _ADDSUB:
        Lex(cc)
        A64PAddSub(cc, *_ADDSUB[m])
        return True
    if m == b"NEG":
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        n = A64PGReg(cc, k)
        A64Emit(cc, A64Sf(0xCB000000, k.v) | (n << 16) | (A64_ZR << 5) | d)
        return True
    if m in _LOGIC:
        Lex(cc)
        A64PLogic(cc, *_LOGIC[m])
        return True
    if m == b"MVN":
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        n = A64PGReg(cc, k)
        A64Emit(cc, A64Sf(0xAA200000, k.v) | (n << 16) | (A64_ZR << 5) | d)
        return True
    if m == b"MOV":
        Lex(cc)
        A64PMov(cc)
        return True
    if m in _MOVWIDE:
        Lex(cc)
        A64PMovWide(cc, _MOVWIDE[m])
        return True
    if m in _SHIFTS:
        Lex(cc)
        A64PShiftIns(cc, _SHIFTS[m])
        return True
    if m in _RRR:
        Lex(cc)
        A64PRRR(cc, *_RRR[m])
        return True
    if m in _BITFIELD:
        Lex(cc)
        A64PBitfield(cc, *_BITFIELD[m])
        return True
    if m in _EXTEND:
        Lex(cc)
        A64PExtend(cc, *_EXTEND[m])
        return True
    if m in _RR:
        Lex(cc)
        A64PRR(cc, _RR[m])
        return True
    if m in _CONDSEL:
        Lex(cc)
        A64PCondSel(cc, _CONDSEL[m])
        return True
    if m in (b"CSET", b"CSETM"):
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        c = A64PCond(cc) ^ 1
        if m[4:5] == b"M":
            v = 0xDA800000
        else:
            v = 0x9A800400
        A64Emit(cc, A64Sf(v, k.v) | (A64_ZR << 16) | (c << 12) | (A64_ZR << 5) | d)
        return True
    if m == b"CINC":
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        n = A64PGReg(cc, k)
        A64PComma(cc)
        c = A64PCond(cc) ^ 1
        A64Emit(cc, A64Sf(0x9A800400, k.v) | (n << 16) | (c << 12) | (n << 5) | d)
        return True

    # Loads and stores
    if m in _LDST:
        Lex(cc)
        A64PLdSt(cc, *_LDST[m])
        return True
    if m in (b"LDP", b"STP"):
        Lex(cc)
        A64PLdStPair(cc, m == b"LDP")
        return True
    if m in _EXCL:
        Lex(cc)
        A64PExcl(cc, *_EXCL[m])
        return True

    # System
    if m == b"MRS":
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        A64Emit(cc, A64Mrs(d, A64PSysReg(cc)))
        return True
    if m == b"MSR":
        Lex(cc)
        if A64IdentIs(cc, b"DAIFSET") or A64IdentIs(cc, b"DAIFCLR") or A64IdentIs(cc, b"SPSEL"):
            if A64IdentIs(cc, b"DAIFSET"):
                v = 0xD50340DF
            elif A64IdentIs(cc, b"DAIFCLR"):
                v = 0xD50340FF
            else:
                v = 0xD50040BF
            Lex(cc)
            A64PComma(cc)
            if A64AtReg(cc) and v == 0xD50040BF:   # MSR SPSel,Xt
                A64Emit(cc, A64Msr(0x30420, A64PGReg(cc, k)))
                return True
            A64Emit(cc, v | ((A64PImm(cc) & 15) << 8))
            return True
        v = A64PSysReg(cc)
        A64PComma(cc)
        A64Emit(cc, A64Msr(v, A64PGReg(cc, k)))
        return True
    if m == b"DC":
        Lex(cc)
        _psys_choice(cc, _DC, "Unknown DC op at ")
        return True
    if m == b"IC":
        Lex(cc)
        _psys_choice(cc, _IC, "Unknown IC op at ")
        return True
    if m == b"TLBI":
        Lex(cc)
        _psys_choice(cc, _TLBI, "Unknown TLBI op at ")
        return True
    if m in (b"NOP", b"YIELD", b"WFE", b"WFI", b"SEV", b"SEVL"):
        Lex(cc)
        A64Emit(cc, _SIMPLE[m])
        return True
    if m == b"ISB":
        Lex(cc)
        if A64IdentIs(cc, b"SY"):
            Lex(cc)
        A64Emit(cc, 0xD5033FDF)
        return True
    if m == b"DSB":
        Lex(cc)
        A64Emit(cc, 0xD503309F | (A64PBarrier(cc) << 8))
        return True
    if m == b"DMB":
        Lex(cc)
        A64Emit(cc, 0xD50330BF | (A64PBarrier(cc) << 8))
        return True
    if m == b"ERET":
        Lex(cc)
        A64Emit(cc, _SIMPLE[m])
        return True
    if m in _EXC:
        Lex(cc)
        A64Emit(cc, _EXC[m] | ((A64PImm(cc) & 0xFFFF) << 5))
        return True

    # FP arithmetic (double precision)
    if m in _FOP2:
        v = _FOP2[m]
        Lex(cc)
        d = A64PReg(cc, k)
        A64PComma(cc)
        n = A64PReg(cc, k)
        A64PComma(cc)
        c = A64PReg(cc, k)
        if k.v != A64K_D:
            LexExcept(cc, "Expecting D registers at ")
        A64Emit(cc, v | (c << 16) | (n << 5) | d)
        return True
    if m in _FOP1:
        v = _FOP1[m]
        Lex(cc)
        d = A64PReg(cc, k)
        A64PComma(cc)
        n = A64PReg(cc, k)
        if k.v != A64K_D:
            LexExcept(cc, "Expecting D registers at ")
        A64Emit(cc, v | (n << 5) | d)
        return True
    if m == b"FCMP":   # FCMP Dn,Dm or FCMP Dn,0
        Lex(cc)
        n = A64PReg(cc, k)
        A64PComma(cc)
        if A64AtReg(cc):
            A64Emit(cc, A64Fcmp(n, A64PReg(cc, k)))
        elif A64PImm(cc):
            LexExcept(cc, "FCMP compares with a register or 0 at ")
        else:
            A64Emit(cc, 0x1E602008 | (n << 5))
        return True
    if m in (b"SCVTF", b"UCVTF"):
        Lex(cc)
        d = A64PReg(cc, k)
        A64PComma(cc)
        n = A64PGReg(cc, k)
        if m[:1] == b"S":
            A64Emit(cc, A64Scvtf(d, n))
        else:
            A64Emit(cc, A64Ucvtf(d, n))
        return True
    if m == b"FCVTZS":
        Lex(cc)
        d = A64PGReg(cc, k)
        A64PComma(cc)
        n = A64PReg(cc, k)
        A64Emit(cc, A64Fcvtzs(d, n))
        return True

    # FP moves
    if m == b"FMOV":
        Lex(cc)
        sp = Ref(False)
        c = Ref(0)
        d = A64PReg(cc, k, sp)
        A64PComma(cc)
        n = A64PReg(cc, c, sp)
        if k.v == A64K_D and c.v == A64K_X:
            A64Emit(cc, A64FmovDX(d, n))
        elif k.v == A64K_X and c.v == A64K_D:
            A64Emit(cc, A64FmovXD(d, n))
        elif k.v == A64K_D and c.v == A64K_D:
            A64Emit(cc, 0x1E604000 | (n << 5) | d)
        else:
            LexExcept(cc, "FMOV supports Dd,Xn  Xd,Dn  Dd,Dn at ")
        return True
    return False
