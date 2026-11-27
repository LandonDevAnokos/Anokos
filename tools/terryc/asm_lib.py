"""Module code output and asm expressions: port of src/Compiler/AsmLib.TC.

The TerryC module code is a list of 64KB CAOTBinBlk blocks; here it is one
bytearray, `cc.aotc.bin`.  The AOTStoreCode* functions write at
`aotc->rip`, advance it and keep `aotc->num_bin_U8s` at the high-water
mark, exactly like the originals (holes read as zero, as CAlloc'ed blocks
do).  The listing output (`aotc->lst`) is not printed.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403


def _aot_put(aotc, rip, data):
    """Write bytes into the module at offset rip, growing it as needed."""
    b = aotc.bin
    end = rip + len(data)
    if end > len(b):
        b.extend(bytes(end - len(b)))
    b[rip:end] = data


def AOTStoreCodeU8(cc, b):
    """AOTStoreCodeU8 (AsmLib.TC)."""
    aotc = cc.aotc
    _aot_put(aotc, aotc.rip, bytes([b & 0xFF]))
    aotc.rip += 1
    if aotc.rip > aotc.num_bin_U8s:
        aotc.num_bin_U8s = aotc.rip


def AOTStoreCodeU32(cc, d):
    """AOTStoreCodeU32 (AsmLib.TC)."""
    aotc = cc.aotc
    _aot_put(aotc, aotc.rip, (d & 0xFFFFFFFF).to_bytes(4, "little"))
    aotc.rip += 4
    if aotc.rip > aotc.num_bin_U8s:
        aotc.num_bin_U8s = aotc.rip


def AOTStoreCodeU64(cc, q):
    """AOTStoreCodeU64 (AsmLib.TC)."""
    aotc = cc.aotc
    _aot_put(aotc, aotc.rip, (q & M64).to_bytes(8, "little"))
    aotc.rip += 8
    if aotc.rip > aotc.num_bin_U8s:
        aotc.num_bin_U8s = aotc.rip


def AOTStoreCodeU8At(cc, rip, *args):
    """AOTStoreCodeU8At (AsmLib.TC): bytes at a given module offset."""
    aotc = cc.aotc
    for a in args:
        _aot_put(aotc, rip, bytes([a & 0xFF]))
        rip += 1
    if rip > aotc.num_bin_U8s:
        aotc.num_bin_U8s = rip


def AsmLexExpression(cc):
    """AsmLexExpression (AsmLib.TC): compile and run an asm expression
    that must be resolved now."""
    res = 0
    cc.asm_undef_hash = None
    cc.flags &= ~(CCF_UNRESOLVED + CCF_LOCAL)
    cc.abs_cnts.set_i64(0)
    machine_code = Ref()
    if not IsLexExpression2Bin(cc, machine_code):
        LexSkipEol(cc)
    else:
        if cc.abs_cnts.externs:
            LexExcept(cc, "Extern Not Allowed at ")
        if cc.flags & CCF_UNRESOLVED:
            LexExcept(cc, "Undefined sym at ")
        res = Call(machine_code.v)
    return res


def AsmLineLst(cc):
    """AsmLineLst (AsmLib.TC): listing bookkeeping (nothing is printed)."""
    aotc = cc.aotc
    tmpf = cc.lex_include_stk
    doc_e = tmpf.line_start
    if aotc.lst and aotc.lst_last_lfn is tmpf and doc_e is not None:
        if aotc.lst_last_line is None:
            aotc.lst_last_line = doc_e
        else:
            aotc.lst_last_line = doc_e
    else:
        aotc.lst_last_line = None
        aotc.lst_last_lfn = tmpf
    aotc.lst_last_rip = aotc.rip


# Module bytes whose value in the in-OS build is whatever its heap held
# (code-buffer slack after a function, never-written bytes of initialized
# globals).  They are never executed or read; verify.py reports them
# separately.  List of (rip, count) for the top-level module.
UNDEF_BYTES = []


def NoteUndefBytes(cc, rip, n):
    """Record n module bytes at rip as uninitialized in the original."""
    if n > 0 and cc.aot_depth <= 1:
        UNDEF_BYTES.append((rip, n))

