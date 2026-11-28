"""ARM64 (AArch64) code generator: port of src/Compiler/BackArm64.TC.

Turns the optimized intermediate code into AArch64 machine code.  It runs
instead of OptPass789A when an AOT compile has OPTf_ARM64 set (COCCompile
in prs_lib.py), so passes 0-6 are shared with x86-64.  The optimizer's x86
register numbers map onto X0-X15 (RSP is SP, RBP is X29); X16-X17 and
X19-X22 are the code generator's scratch registers.  See the comment at
the top of BackArm64.TC for the calling convention.

`a64.buf` is None while sizing and a prs_lib.CodeBuf on the final pass;
instruction words are stored little-endian at `buf.data[rip]`.
"""
import struct

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from arm64_lib import *  # noqa: F401,F403


class CA64Gen:
    """CA64Gen a64: the state of one code generation pass."""

    def __init__(self):
        self.cc = None
        self.tmpi = None
        self.buf = None        # None while sizing
        self.rip = 0           # Offset of the next instruction in this function
        self.rip_base = 0      # Offset of this function in the module


a64 = CA64Gen()

REG_A64 = 0x40   # OR'ed into a reg num: already an AArch64 reg

__export__ = ["a64", "REG_A64"]


def A64Err(msg):
    PrintErr("ARM64: %s\n" % msg)
    if a64.cc.htc.fun:
        PrintErr("ARM64: in %s, line %d\n" % (a64.cc.htc.fun.str.decode("latin-1"),
                                               a64.cc.lex_include_stk.line_num))
    LexExcept(a64.cc, "ARM64 code generation error at ")


def A64R(r):
    if r & REG_A64:
        return r & 31
    return A64Reg(r)


def A64PC():
    """Module offset of the next instruction."""
    return a64.rip_base + a64.rip


def A64I(ins):
    if a64.buf is not None:
        struct.pack_into("<I", a64.buf.data, a64.rip, ins & 0xFFFFFFFF)
    a64.rip += 4


def A64Imm(d, v):
    tmp = [0, 0, 0, 0]
    cnt = A64MovImm(tmp, d, v)
    for i in range(cnt):
        A64I(tmp[i])


def A64Mov(d, n):
    if d != n:
        A64I(A64MovReg(d, n))


def A64AddConst(d, n, v):
    """d=n+v. d,n may be SP. Uses IP1 for big constants."""
    a = v
    sub = False
    if not v:
        A64Mov(d, n)
        return
    if a < 0:
        a = -a
        sub = True
    if a < 0x1000:
        A64I(A64AddImm(d, n, a, sub))
    elif a < 0x1000000:
        A64I(A64AddImm(d, n, a >> 12, sub, True))
        if a & 0xFFF:
            A64I(A64AddImm(d, d, a & 0xFFF, sub))
    else:
        A64Imm(A64_IP1, v)
        A64I(A64AddExt(d, n, A64_IP1))


def A64Push(r):
    A64I(A64LSPre(A64LS_STRX, r, A64_SP, -8))


def A64Pop(r):
    A64I(A64LSPost(A64LS_LDRX, r, A64_SP, 8))


def A64Ld(op, t, base, off):
    ins = A64LSImm(op, t, base, off)
    if ins == -1:
        A64Imm(A64_IP1, off)
        A64I(A64LSReg(op, t, base, A64_IP1))
    else:
        A64I(ins)


def A64AdrAbs(d, target):
    """d=address of module offset target (PC relative, < 4 GiB away)."""
    pc = A64PC()
    A64I(A64Adrp(d, (target >> 12) - (pc >> 12)))
    A64I(A64AddImm(d, d, target & 0xFFF))


def A64Addr(t, r, d, _off):
    """Returns the base reg of a memory operand, with the offset in
    _off.v (_off is a Ref)."""
    k = Bsr(t & MDG_MASK)
    if k == MDf_DISP:
        _off.v = d
        return A64R(r)
    if k == MDf_SIB:
        base = u8_at(r, 0)
        idx = A64Reg(u8_at(r, 1) & 15)
        scale = u8_at(r, 1) >> 6
        if base == REG_NONE:
            A64I(A64LslImm(A64_IP0, idx, scale))
        else:
            base = A64Reg(base)
            if base == A64_SP:
                A64I(A64AddExt(A64_IP0, A64_SP, idx) | (scale << 10))
            else:
                A64I(A64Alu(A64OP_ADD, A64_IP0, base, idx, scale))
        _off.v = d
        return A64_IP0
    if k == MDf_RIP_DISP32:
        A64AdrAbs(A64_IP0, d)
        _off.v = 0
        return A64_IP0
    A64Err("Expected a memory operand")
    return 0


def A64Get(t, r, d, want):
    """Load an operand. Returns the reg holding its 64-bit value."""
    k = Bsr(t & MDG_MASK)
    if k == MDf_REG:
        r = A64R(r)
        if r == A64_SP:
            A64Mov(want, A64_SP)
            return want
        return r
    if k == MDf_IMM:
        A64Imm(want, d)
        return want
    if k == MDf_STK:
        A64Pop(want)
        return want
    if k in (MDf_DISP, MDf_SIB, MDf_RIP_DISP32):
        off = Ref(0)
        base = A64Addr(t, r, d, off)
        A64Ld(A64LoadOp(t & 0xFF), want, base, off.v)
        return want
    A64Err("Missing operand")
    return want


def A64Put(t, r, d, src):
    """Store a 64-bit value to an operand, narrowing to its type."""
    k = Bsr(t & MDG_MASK)
    if k == MDf_REG:
        A64Mov(A64R(r), src)
    elif k == MDf_STK:
        A64Push(src)
    elif k in (MDf_DISP, MDf_SIB, MDf_RIP_DISP32):
        off = Ref(0)
        base = A64Addr(t, r, d, off)
        A64Ld(A64StoreOp(t & 0xFF), src, base, off.v)
    elif k == MDf_IMM:
        A64Err("Store to an immediate")


def A64Ext(r, raw_type):
    """Sign/zero extend r in place, as reloading it from memory would."""
    if raw_type == RT_I8:
        A64I(A64Bfm(A64OP_SBFM, r, r, 0, 7))
    elif raw_type == RT_U8:
        A64I(A64Bfm(A64OP_UBFM, r, r, 0, 7))
    elif raw_type == RT_I16:
        A64I(A64Bfm(A64OP_SBFM, r, r, 0, 15))
    elif raw_type == RT_U16:
        A64I(A64Bfm(A64OP_UBFM, r, r, 0, 15))
    elif raw_type == RT_I32:
        A64I(A64Bfm(A64OP_SBFM, r, r, 0, 31))
    elif raw_type == RT_U32:
        A64I(A64Bfm(A64OP_UBFM, r, r, 0, 31))


def A64Arg(a, to_f64, to_int, want):
    """Load an IC arg, applying the int<->F64 conversion flags."""
    r = A64Get(a.type, a.reg, a.disp, want)
    if a64.tmpi.ic_flags & to_f64:
        A64I(A64Scvtf(0, r))
        A64I(A64FmovXD(want, 0))
        r = want
    elif a64.tmpi.ic_flags & to_int:
        A64I(A64FmovDX(0, r))
        A64I(A64Fcvtzs(want, 0))
        r = want
    return r


def A64Arg1(want=A64_T0):
    return A64Arg(a64.tmpi.arg1, ICF_ARG1_TO_F64, ICF_ARG1_TO_INT, want)


def A64Arg2(want=A64_T1):
    return A64Arg(a64.tmpi.arg2, ICF_ARG2_TO_F64, ICF_ARG2_TO_INT, want)


def A64Res(src):
    """Store an IC result, applying the result conversion flags."""
    tmpi = a64.tmpi
    if not (tmpi.res.type >> 8):
        # Like x86, which leaves results in RAX: every IC may clobber
        # RAX/X0, and some consumers read it from there.
        A64Mov(0, src)
        return
    if tmpi.ic_flags & ICF_RES_TO_F64:
        A64I(A64Scvtf(0, src))
        A64I(A64FmovXD(A64_T3, 0))
        src = A64_T3
    elif tmpi.ic_flags & ICF_RES_TO_INT:
        A64I(A64FmovDX(0, src))
        A64I(A64Fcvtzs(A64_T3, 0))
        src = A64_T3
    if tmpi.ic_flags & ICF_PUSH_CMP and tmpi.res.type & MDF_STK:
        # The value pushed for the next compare stays on top.
        A64Pop(A64_IP1)
        A64Push(src)
        A64Push(A64_IP1)
    else:
        A64Put(tmpi.res.type, tmpi.res.reg, tmpi.res.disp, src)


def A64ResRax(src):
    """ICs whose x86 version leaves the result in RAX and doesn't store res."""
    A64Mov(0, src)


def A64PushRegs(mask):
    for i in range(REG_REGS_NUM):
        if Bt(mask, i):
            A64Push(A64Reg(i))


def A64PopRegs(mask):
    for i in range(REG_REGS_NUM - 1, -1, -1):
        if Bt(mask, i):
            A64Pop(A64Reg(i))


def A64LabelOff(lb, pop_cmp_adj=8):
    """Branch offset from the next instruction to a label."""
    lb = OptLabelFwd(lb)
    addr = lb.addr
    if addr == INVALID_PTR:
        return 0
    if lb.flags & CMF_POP_CMP:
        addr += pop_cmp_adj
    return addr - a64.rip


def A64Unsigned():
    tmpi = a64.tmpi
    return ToBool(tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED)


def A64FBin(op, d, n, m):
    """d=n op m on F64 bit patterns in X regs."""
    A64I(A64FmovDX(0, n))
    A64I(A64FmovDX(1, m))
    A64I(A64Fop2(op, 0, 0, 1))
    A64I(A64FmovXD(d, 0))


def A64FMod(d, n, m):
    """d=n-Trunc(n/m)*m"""
    A64I(A64FmovDX(0, n))
    A64I(A64FmovDX(1, m))
    A64I(A64Fop2(A64OP_FDIV, 2, 0, 1))
    A64I(A64Fop1(0x1E65C000, 2, 2))   # FRINTZ D2,D2
    A64I(0x1F408000 | (1 << 16) | (0 << 10) | (2 << 5) | 0)   # FMSUB D0,D2,D1,D0
    A64I(A64FmovXD(d, 0))


def A64IntOp(code, d, n, m, is_unsigned):
    """d=n op m for the integer binary ops."""
    if code in (IC_ADD, IC_ADD_EQU):
        A64I(A64Alu(A64OP_ADD, d, n, m))
    elif code in (IC_SUB, IC_SUB_EQU):
        A64I(A64Alu(A64OP_SUB, d, n, m))
    elif code in (IC_AND, IC_AND_EQU):
        A64I(A64Alu(A64OP_AND, d, n, m))
    elif code in (IC_OR, IC_OR_EQU):
        A64I(A64Alu(A64OP_ORR, d, n, m))
    elif code in (IC_XOR, IC_XOR_EQU):
        A64I(A64Alu(A64OP_EOR, d, n, m))
    elif code in (IC_MUL, IC_MUL_EQU):
        A64I(A64Madd(d, n, m, A64_ZR))
    elif code in (IC_DIV, IC_DIV_EQU):
        if is_unsigned:
            A64I(A64DP2(A64OP_UDIV, d, n, m))
        else:
            A64I(A64DP2(A64OP_SDIV, d, n, m))
    elif code in (IC_MOD, IC_MOD_EQU):
        if is_unsigned:
            A64I(A64DP2(A64OP_UDIV, A64_IP0, n, m))
        else:
            A64I(A64DP2(A64OP_SDIV, A64_IP0, n, m))
        A64I(A64Madd(d, A64_IP0, m, n, True))
    elif code in (IC_SHL, IC_SHL_EQU):
        A64I(A64DP2(A64OP_LSLV, d, n, m))
    elif code in (IC_SHR, IC_SHR_EQU):
        if is_unsigned:
            A64I(A64DP2(A64OP_LSRV, d, n, m))
        else:
            A64I(A64DP2(A64OP_ASRV, d, n, m))
    else:
        A64Err("Unsupported integer op")


def A64FloatOp(code, d, n, m):
    if code in (IC_ADD, IC_ADD_EQU):
        A64FBin(A64OP_FADD, d, n, m)
    elif code in (IC_SUB, IC_SUB_EQU):
        A64FBin(A64OP_FSUB, d, n, m)
    elif code in (IC_MUL, IC_MUL_EQU):
        A64FBin(A64OP_FMUL, d, n, m)
    elif code in (IC_DIV, IC_DIV_EQU):
        A64FBin(A64OP_FDIV, d, n, m)
    elif code in (IC_MOD, IC_MOD_EQU):
        A64FMod(d, n, m)
    else:
        A64Err("Unsupported F64 op")


def A64LValue(_t, _r, _d):
    """The location an assignment-type IC changes (arg1 or what it points
    to).  _t, _r, _d are Refs."""
    tmpi = a64.tmpi
    if tmpi.ic_flags & ICF_BY_VAL:
        if tmpi.arg1.type & (MDF_STK | MDF_IMM):
            A64Err("By-value lvalue on the stack")
        _t.v = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
        _r.v = tmpi.arg1.reg
        _d.v = tmpi.arg1.disp
    else:
        p = A64Get(tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, A64_T3)
        A64Mov(A64_T3, p)
        _t.v = MDF_DISP + tmpi.arg1_type_pointed_to
        _r.v = REG_A64 | A64_T3
        _d.v = 0


def A64OpEqu():
    """x op= y"""
    tmpi = a64.tmpi
    pt = tmpi.arg1_type_pointed_to
    v2 = A64Arg2()
    lt, lr, ld = Ref(0), Ref(0), Ref(0)
    A64LValue(lt, lr, ld)
    old = A64Get(lt.v, lr.v, ld.v, A64_T0)
    if tmpi.ic_flags & ICF_USE_INT or IC_SHL_EQU <= tmpi.ic_code <= IC_SHR_EQU or \
            IC_AND_EQU <= tmpi.ic_code <= IC_XOR_EQU:
        A64IntOp(tmpi.ic_code, A64_T2, old, v2, A64Unsigned())
    else:
        if pt != RT_F64:
            A64I(A64Scvtf(0, old))
            A64I(A64FmovXD(A64_T0, 0))
            old = A64_T0
        A64FloatOp(tmpi.ic_code, A64_T2, old, v2)
        if pt != RT_F64:
            A64I(A64FmovDX(0, A64_T2))
            A64I(A64Fcvtzs(A64_T2, 0))
    A64Put(lt.v, lr.v, ld.v, A64_T2)
    if not (lt.v & MDF_REG):
        A64Ext(A64_T2, pt)
    A64Res(A64_T2)


def _cls_minus1(tmpc):
    """`tmpc-1`: the class with one less pointer star (None if it has
    none; TerryC would read the struct before the class array then)."""
    if tmpc is None or not tmpc.ptr_stars_cnt:
        return None
    return cls_add(tmpc, -1)


def A64Step(tmpc):
    """Amount ++/-- changes a value of this class by."""
    if tmpc and tmpc.ptr_stars_cnt and _cls_minus1(tmpc).size != 1:
        return _cls_minus1(tmpc).size
    return 1


def A64IncDec(dec, post):
    """++x, --x, x++, x--"""
    tmpi = a64.tmpi
    step = A64Step(tmpi.ic_class)
    pt = tmpi.arg1_type_pointed_to
    lt, lr, ld = Ref(0), Ref(0), Ref(0)
    A64LValue(lt, lr, ld)
    old = A64Get(lt.v, lr.v, ld.v, A64_T0)
    if tmpi.ic_flags & ICF_USE_INT:
        if dec:
            A64AddConst(A64_T2, old, -step)
        else:
            A64AddConst(A64_T2, old, step)
    else:   # F64 +/- 1.0
        A64Imm(A64_T1, 0x3FF0000000000000)
        if dec:
            A64FBin(A64OP_FSUB, A64_T2, old, A64_T1)
        else:
            A64FBin(A64OP_FADD, A64_T2, old, A64_T1)
    if post:
        A64Mov(A64_T0, old)
        A64Res(A64_T0)
        A64Put(lt.v, lr.v, ld.v, A64_T2)
    else:
        A64Put(lt.v, lr.v, ld.v, A64_T2)
        if not (lt.v & MDF_REG):
            A64Ext(A64_T2, pt)
        A64Res(A64_T2)


def A64DerefIncDec(dec):
    """*p++ and *p--"""
    tmpi = a64.tmpi
    t = tmpi.res.type & 0xFF
    step = 1
    if tmpi.ic_class:
        step = tmpi.ic_class.size
    if t > tmpi.arg1_type_pointed_to:
        t = tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        lt = (tmpi.arg1.type & MDG_MASK) + RT_I64
        lr = tmpi.arg1.reg
        ld = tmpi.arg1.disp
    else:
        p = A64Get(tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, A64_T3)
        A64Mov(A64_T3, p)
        lt = MDF_DISP + RT_I64
        lr = REG_A64 | A64_T3
        ld = 0
    p = A64Get(lt, lr, ld, A64_T0)
    A64Mov(A64_T0, p)
    A64Ld(A64LoadOp(t), A64_T2, A64_T0, 0)
    if dec:
        A64AddConst(A64_T1, A64_T0, -step)
    else:
        A64AddConst(A64_T1, A64_T0, step)
    A64Put(lt, lr, ld, A64_T1)
    A64Res(A64_T2)


def A64Assign():
    tmpi = a64.tmpi
    v2 = A64Arg2()
    lt, lr, ld = Ref(0), Ref(0), Ref(0)
    A64LValue(lt, lr, ld)
    A64Put(lt.v, lr.v, ld.v, v2)
    if tmpi.res.type >> 8:
        A64Mov(A64_T2, v2)
        if tmpi.ic_flags & ICF_BY_VAL and not (lt.v & MDF_REG):
            A64Ext(A64_T2, tmpi.arg1_type_pointed_to)
        A64Res(A64_T2)


def A64AssignIncDec(dec):
    """*p++=v and *p--=v"""
    tmpi = a64.tmpi
    step = 1
    if tmpi.ic_class2:
        c = _cls_minus1(tmpi.ic_class2)
        step = c.size if c else 1
    v2 = A64Arg2()
    A64Mov(A64_T1, v2)
    if tmpi.ic_flags & ICF_BY_VAL:
        lt = (tmpi.arg1.type & MDG_MASK) + RT_I64
        lr = tmpi.arg1.reg
        ld = tmpi.arg1.disp
    else:
        p = A64Get(tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, A64_T3)
        A64Mov(A64_T3, p)
        lt = MDF_DISP + RT_I64
        lr = REG_A64 | A64_T3
        ld = 0
    p = A64Get(lt, lr, ld, A64_T0)
    A64Mov(A64_T0, p)
    A64Ld(A64StoreOp(tmpi.arg1_type_pointed_to), A64_T1, A64_T0, 0)
    if dec:
        A64AddConst(A64_T0, A64_T0, -step)
    else:
        A64AddConst(A64_T0, A64_T0, step)
    A64Put(lt, lr, ld, A64_T0)
    A64Res(A64_T1)


def A64IntCond(code, is_unsigned):
    if code in (IC_EQU_EQU, IC_BR_EQU_EQU, IC_BR_EQU_EQU2):
        return A64C_EQ
    if code in (IC_NOT_EQU, IC_BR_NOT_EQU, IC_BR_NOT_EQU2):
        return A64C_NE
    if code in (IC_LESS, IC_BR_LESS, IC_BR_LESS2):
        return A64C_LO if is_unsigned else A64C_LT
    if code in (IC_GREATER_EQU, IC_BR_GREATER_EQU, IC_BR_GREATER_EQU2):
        return A64C_HS if is_unsigned else A64C_GE
    if code in (IC_GREATER, IC_BR_GREATER, IC_BR_GREATER2):
        return A64C_HI if is_unsigned else A64C_GT
    if code in (IC_LESS_EQU, IC_BR_LESS_EQU, IC_BR_LESS_EQU2):
        return A64C_LS if is_unsigned else A64C_LE
    A64Err("Bad compare")
    return A64C_AL


def A64FloatCond(code):
    """Conditions after FCMP that are false for NaNs."""
    if code in (IC_EQU_EQU, IC_BR_EQU_EQU):
        return A64C_EQ
    if code in (IC_NOT_EQU, IC_BR_NOT_EQU):
        return A64C_NE
    if code in (IC_LESS, IC_BR_LESS):
        return A64C_MI
    if code in (IC_GREATER_EQU, IC_BR_GREATER_EQU):
        return A64C_GE
    if code in (IC_GREATER, IC_BR_GREATER):
        return A64C_GT
    if code in (IC_LESS_EQU, IC_BR_LESS_EQU):
        return A64C_LS
    A64Err("Bad F64 compare")
    return A64C_AL


def A64Compare(is_float):
    """a<b etc. as a 0/1 value"""
    tmpi = a64.tmpi
    v2 = A64Arg2()
    if tmpi.ic_flags & ICF_POP_CMP:
        A64Pop(A64_T0)
        v1 = A64_T0
    else:
        v1 = A64Arg1()
    if tmpi.ic_flags & ICF_PUSH_CMP:
        A64Push(v2)
    if is_float:
        A64I(A64FmovDX(0, v1))
        A64I(A64FmovDX(1, v2))
        A64I(A64Fcmp(0, 1))
        cond = A64FloatCond(tmpi.ic_code)
    else:
        A64I(A64Cmp(v1, v2))
        cond = A64IntCond(tmpi.ic_code, A64Unsigned())
    A64I(A64Cset(A64_T2, cond))
    A64Res(A64_T2)


def A64CmpBranch(has_res, is_float):
    """if (a<b) goto label, etc."""
    tmpi = a64.tmpi
    adj = 8
    v2 = A64Arg2()
    v1 = A64Arg1()
    if is_float:
        A64I(A64FmovDX(0, v1))
        A64I(A64FmovDX(1, v2))
        A64I(A64Fcmp(0, 1))
        cond = A64FloatCond(tmpi.ic_code)
    else:
        A64I(A64Cmp(v1, v2))
        cond = A64IntCond(tmpi.ic_code, A64Unsigned())
    if tmpi.ic_flags & ICF_PUSH_CMP:
        adj = 4
    A64I(A64Bcond(cond, A64LabelOff(tmpi.ic_data, adj)))
    if has_res:   # Chained compares keep the right side for the next one.
        A64Mov(A64_T2, v2)
        A64Res(A64_T2)


def A64TestBranch(v, nz):
    """A chain's pushing compare (a<b<c, F64) lands on the label's pop."""
    adj = 4 if a64.tmpi.ic_flags & ICF_PUSH_CMP else 8
    A64I(A64Cbz(v, A64LabelOff(a64.tmpi.ic_data, adj), nz))


def A64AndBranch(nz):
    """if (a&b) goto label"""
    tmpi = a64.tmpi
    full = False
    v2 = A64Arg2()
    v1 = A64Arg1()
    it = tmpi.arg1.type & 0xFF
    if (tmpi.arg2.type & 0xFF) < it:
        it = tmpi.arg2.type & 0xFF
    if tmpi.arg1.type & MDF_IMM or tmpi.arg2.type & MDF_IMM:
        full = True
    A64I(A64Alu(A64OP_AND, A64_T2, v1, v2))
    if not full:
        A64Ext(A64_T2, (it & ~RTF_UNSIGNED) | RTF_UNSIGNED)
    A64TestBranch(A64_T2, nz)


def A64BitOp(code, branch, br_if_set):
    """Bt Bts Btr Btc LBts LBtr LBtc and their branch forms.  Leaves the
    old bit in T1 and stores it to res (or branches on it)."""
    tmpi = a64.tmpi
    op = 0
    by_val = ToBool(tmpi.ic_flags & ICF_BY_VAL)
    locked = code in (IC_LBTS, IC_LBTR, IC_LBTC)
    if code in (IC_BTS, IC_LBTS, IC_BR_BTS, IC_BR_NOT_BTS):
        op = A64OP_ORR
    elif code in (IC_BTR, IC_LBTR, IC_BR_BTR, IC_BR_NOT_BTR):
        op = A64OP_BIC
    elif code in (IC_BTC, IC_LBTC, IC_BR_BTC, IC_BR_NOT_BTC):
        op = A64OP_EOR
    if branch and tmpi.ic_flags & ICF_SWAP:
        bit_arg = tmpi.arg2
        base_arg = tmpi.arg1
    else:
        bit_arg = tmpi.arg1
        base_arg = tmpi.arg2
    # Stack order: arg2 first.
    if bit_arg is tmpi.arg2:
        vbit = A64Get(bit_arg.type, bit_arg.reg, bit_arg.disp, A64_T0)
        A64Mov(A64_T0, vbit)
    done = False
    if by_val and base_arg.type & MDF_REG:
        vb = A64R(base_arg.reg)
        if bit_arg is tmpi.arg1:
            vbit = A64Get(bit_arg.type, bit_arg.reg, bit_arg.disp, A64_T0)
            A64Mov(A64_T0, vbit)
        A64I(0x92401400 | (A64_T0 << 5) | A64_IP1)   # AND IP1,T0,63
        A64I(A64Movz(A64_IP0, 1))
        A64I(A64DP2(A64OP_LSLV, A64_T0, A64_IP0, A64_IP1))
        A64I(A64Tst(vb, A64_T0))
        A64I(A64Cset(A64_T1, A64C_NE))
        if op:
            A64I(A64Alu(op, vb, vb, A64_T0))
    else:
        if by_val:
            if base_arg.type & (MDF_STK | MDF_IMM):
                A64Err("Bit op on a non-memory value")
            off = Ref(0)
            base_reg = A64Addr(base_arg.type, base_arg.reg, base_arg.disp, off)
            A64AddConst(A64_T3, base_reg, off.v)
        else:
            vb = A64Get(base_arg.type, base_arg.reg, base_arg.disp, A64_T3)
            A64Mov(A64_T3, vb)
        if bit_arg.type & MDF_IMM and 0 <= bit_arg.disp < 64:
            # A constant bit: one 32 or 64-bit access, like x86 BT m32/m64,imm.
            is64 = bit_arg.disp >= 32
            A64Imm(A64_T0, I64(1 << bit_arg.disp))
            retry = a64.rip
            if locked:
                A64I(A64Ldaxr(A64_T2, A64_T3, is64))
            elif is64:
                A64I(A64LSImm(A64LS_LDRX, A64_T2, A64_T3, 0))
            else:
                A64I(A64LSImm(A64LS_LDRW, A64_T2, A64_T3, 0))
            A64I(A64Tst(A64_T2, A64_T0))
            A64I(A64Cset(A64_T1, A64C_NE))
            if op:
                A64I(A64Alu(op, A64_T2, A64_T2, A64_T0))
                if locked:
                    A64I(A64Stlxr(A64_IP0, A64_T2, A64_T3, is64))
                    A64I(A64Cbz(A64_IP0, retry - a64.rip, True))
                elif is64:
                    A64I(A64LSImm(A64LS_STRX, A64_T2, A64_T3, 0))
                else:
                    A64I(A64LSImm(A64LS_STRW, A64_T2, A64_T3, 0))
            done = True   # goto bo_done
        if not done:
            if bit_arg is tmpi.arg1:
                vbit = A64Get(bit_arg.type, bit_arg.reg, bit_arg.disp, A64_T0)
                A64Mov(A64_T0, vbit)
            # Bit strings: byte address = base+bit>>3 (signed), bit = bit&7.
            A64I(0x8B800000 | (A64_T0 << 16) | (3 << 10) | (A64_T3 << 5) | A64_T3)   # ADD T3,T3,T0,ASR 3
            A64I(0x92400800 | (A64_T0 << 5) | A64_IP1)   # AND IP1,T0,7
            A64I(A64Movz(A64_IP0, 1))
            A64I(A64DP2(A64OP_LSLV, A64_T0, A64_IP0, A64_IP1))
            retry = a64.rip
            if locked:
                A64I(A64Ldaxrb(A64_T2, A64_T3))
            else:
                A64I(A64LSImm(A64LS_LDRB, A64_T2, A64_T3, 0))
            A64I(A64Tst(A64_T2, A64_T0))
            A64I(A64Cset(A64_T1, A64C_NE))
            if op:
                A64I(A64Alu(op, A64_T2, A64_T2, A64_T0))
                if locked:
                    A64I(A64Stlxrb(A64_IP0, A64_T2, A64_T3))
                    A64I(A64Cbz(A64_IP0, retry - a64.rip, True))
                else:
                    A64I(A64LSImm(A64LS_STRB, A64_T2, A64_T3, 0))
    # bo_done:
    if branch:
        A64TestBranch(A64_T1, br_if_set)
    else:
        A64Res(A64_T1)


def A64Switch(nobound):
    tmpi = a64.tmpi
    lb = tmpi.ic_data
    if not nobound:
        v2 = A64Arg2()
        v1 = A64Arg1()
        A64I(A64Cmp(v1, v2))
        A64I(A64Bcond(A64C_HS, A64LabelOff(lb.dft, 0)))
    else:
        v1 = A64Arg1()
    # Table of I32 offsets from the table start, placed after the code.
    if lb.addr == INVALID_PTR:
        A64I(A64Adr(A64_IP0, 0))
    else:
        A64I(A64Adr(A64_IP0, lb.addr - a64.rip))
    A64I(0xB8A07800 | (v1 << 16) | (A64_IP0 << 5) | A64_IP1)   # LDRSW IP1,[IP0,v1,LSL 2]
    A64I(A64Alu(A64OP_ADD, A64_IP0, A64_IP0, A64_IP1))
    A64I(A64Br(A64_IP0))


def A64Enter(reg_offsets):
    cc = a64.cc
    tmpi = a64.tmpi
    A64I(0xA9BF7BFD)                       # STP X29,X30,[SP,-16]!
    A64I(A64AddImm(A64_FP, A64_SP, 0))     # MOV X29,SP
    if tmpi.ic_data:
        A64AddConst(A64_SP, A64_SP, -tmpi.ic_data)
    if cc.htc.fun:
        if Bt(cc.htc.fun.flags, Ff_INTERRUPT):
            A64Err("interrupt functions are not supported on ARM64; "
                   "use an asm exception vector")
        A64PushRegs(cc.htc.fun.used_reg_mask & (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS))
        for i in range(REG_REGS_NUM):
            if reg_offsets[i].offset > 0 and reg_offsets[i].offset != I64_MAX:
                tmpc = OptClassFwd(reg_offsets[i].m.member_class)
                A64Ld(A64LoadOp(tmpc.raw_type), A64Reg(i), A64_FP, reg_offsets[i].offset)


def A64Leave():
    cc = a64.cc
    f = cc.htc.fun
    if f:
        A64PopRegs(f.used_reg_mask & (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS))
    A64I(A64AddImm(A64_SP, A64_FP, 0))     # MOV SP,X29
    A64I(0xA8C17BFD)                       # LDP X29,X30,[SP],16
    if f and f.arg_cnt and (Bt(f.flags, Ff_RET1) or Bt(f.flags, Ff_ARGPOP)) and \
            not Bt(f.flags, Ff_NOARGPOP):
        A64AddConst(A64_SP, A64_SP, f.arg_cnt << 3)
    A64I(A64Ret())


def A64Que(code):
    if code == IC_QUE_INS or code == IC_QUE_INS_REV:
        r2 = A64Arg2()
        A64Mov(A64_T1, r2)
        r2 = A64_T1
    r1 = A64Arg1()
    A64Mov(A64_T0, r1)
    r1 = A64_T0
    if code == IC_QUE_INIT:
        A64I(A64LSImm(A64LS_STRX, r1, r1, 0))
        A64I(A64LSImm(A64LS_STRX, r1, r1, 8))
    elif code == IC_QUE_INS:   # Insert r2 after r1
        A64I(A64LSImm(A64LS_LDRX, A64_T3, r1, 0))
        A64I(A64LSImm(A64LS_STRX, r2, r1, 0))
        A64I(A64LSImm(A64LS_STRX, A64_T3, r2, 0))
        A64I(A64LSImm(A64LS_STRX, r1, r2, 8))
        A64I(A64LSImm(A64LS_STRX, r2, A64_T3, 8))
    elif code == IC_QUE_INS_REV:   # Insert r2 before r1
        A64I(A64LSImm(A64LS_LDRX, A64_T3, r1, 8))
        A64I(A64LSImm(A64LS_STRX, r2, A64_T3, 0))
        A64I(A64LSImm(A64LS_STRX, r1, r2, 0))
        A64I(A64LSImm(A64LS_STRX, A64_T3, r2, 8))
        A64I(A64LSImm(A64LS_STRX, r2, r1, 8))
    elif code == IC_QUE_REM:
        A64I(A64LSImm(A64LS_LDRX, A64_T3, r1, 0))
        A64I(A64LSImm(A64LS_LDRX, A64_T2, r1, 8))
        A64I(A64LSImm(A64LS_STRX, A64_T3, A64_T2, 0))
        A64I(A64LSImm(A64LS_STRX, A64_T2, A64_T3, 8))


def A64Swap(code):
    t = RT_U64
    if code == IC_SWAP_U8:
        t = RT_U8
    elif code == IC_SWAP_U16:
        t = RT_U16
    elif code == IC_SWAP_U32:
        t = RT_U32
    p2 = A64Arg2()
    p1 = A64Arg1()
    A64I(A64LSImm(A64LoadOp(t), A64_T2, p1, 0))
    A64I(A64LSImm(A64LoadOp(t), A64_T3, p2, 0))
    A64I(A64LSImm(A64StoreOp(t), A64_T2, p2, 0))
    A64I(A64LSImm(A64StoreOp(t), A64_T3, p1, 0))


def A64CallFun(name, a1, a2=-1):
    """Call a function of the image being built, for built-ins ARM64 has
    no instruction for. a1 (and a2) are registers holding the args. The
    regs an IC may otherwise expect to keep (X0-X5, X8, X9) are saved."""
    tmpf = HashFind(name, a64.cc.htc.hash_table_lst, HTT_FUN)
    if not tmpf or (Bt(tmpf.flags, Cf_EXTERN) and not tmpf.exe_addr):
        PrintErr("ARM64: needs %s defined earlier in the image\n" % StrNew(name).decode("latin-1"))
        A64Err("built-in function missing")
    for i in range(10):
        if i != 6 and i != 7:
            A64Push(i)
    if a2 >= 0:
        A64Push(a2)
    A64Push(a1)
    A64I(A64Bl(ptr_int(tmpf.exe_addr) - A64PC()))
    A64Mov(A64_T2, 0)
    for i in range(9, -1, -1):
        if i != 6 and i != 7:
            A64Pop(i)


def A64FTemplate(code):
    """Built-in F64 functions. Sin/Cos/Tan/ATan have no ARM64 instruction
    and call TerryC versions (see /Kernel/Arm64/KMathSoft.TC)."""
    v = A64Arg1()
    if code in (IC_SQR, IC_ABS, IC_SQRT):
        A64I(A64FmovDX(0, v))
        if code == IC_SQR:
            A64I(A64Fop2(A64OP_FMUL, 0, 0, 0))
        elif code == IC_ABS:
            A64I(A64Fop1(A64OP_FABS, 0, 0))
        else:
            A64I(A64Fop1(A64OP_FSQRT, 0, 0))
        A64I(A64FmovXD(A64_T2, 0))
    elif code == IC_SIN:
        A64CallFun(b"ArmSin", v)
    elif code == IC_COS:
        A64CallFun(b"ArmCos", v)
    elif code == IC_TAN:
        A64CallFun(b"ArmTan", v)
    elif code == IC_ATAN:
        A64CallFun(b"ArmATan", v)
    A64Mov(0, A64_T2)
    A64Res(A64_T2)


_IGNORED = (IC_NOP1, IC_NOP2, IC_PUSH_CMP, IC_CALL_END2, IC_END, IC_ADD_RSP1,
            IC_RETURN_VAL2, IC_GET_RAX)


def A64Ic(reg_offsets):
    """Code for one intermediate code."""
    tmpi = a64.tmpi
    code = tmpi.ic_code

    if code in _IGNORED:
        return
    if code == IC_LABEL:
        lb = tmpi.ic_data
        lb.addr = a64.rip
        if lb.flags & CMF_POP_CMP:   # Branches from chained compares land past these
            A64I(A64AddImm(A64_SP, A64_SP, 8, True))
            A64I(A64AddImm(A64_SP, A64_SP, 8))
        if lb.type == CMT_ASM_LABEL:
            A64Err("asm labels in functions are not supported on ARM64 yet")
    elif code == IC_JMP:
        A64I(A64B(A64LabelOff(tmpi.ic_data, 0)))
    elif code == IC_SUB_CALL:   # Calls a switch start:/end: block; returns with IC_RET
        A64I(A64Adr(A64_IP0, 12))
        A64Push(A64_IP0)
        A64I(A64B(A64LabelOff(tmpi.ic_data, 0)))
    elif code == IC_RET:
        A64Pop(A64_IP0)
        A64I(A64Br(A64_IP0))
    elif code == IC_ENTER:
        A64Enter(reg_offsets)
    elif code == IC_LEAVE:
        A64Leave()
    elif code == IC_ADD_RSP:
        A64AddConst(A64_SP, A64_SP, tmpi.ic_data)

    elif code == IC_CALL:
        A64I(A64Bl(ptr_int(tmpi.ic_data) - A64PC()))
    elif code == IC_CALL_EXTERN:   # Patched in AOTGlblsResolve
        if a64.buf is not None:
            tmpf = tmpi.ic_data
            tmpeu = CExternUsage()
            tmpeu.next = tmpf.ext_lst
            tmpf.ext_lst = tmpeu
            tmpeu.rip = A64PC()
        A64I(A64Bl(0))
    elif code == IC_CALL_INDIRECT:
        A64Ld(A64LS_LDRX, A64_IP0, A64_SP, tmpi.ic_data)
        A64I(A64Blr(A64_IP0))
    elif code == IC_CALL_INDIRECT2:
        A64AdrAbs(A64_IP0, ptr_int(tmpi.ic_data))
        A64I(A64LSImm(A64LS_LDRX, A64_IP0, A64_IP0, 0))
        A64I(A64Blr(A64_IP0))
    elif code == IC_CALL_IMPORT:
        # ARM64 images have no loader to resolve imports.  Call the image's
        # ArmImportTrap instead, which reports the caller.
        tmpf = HashFind(b"ArmImportTrap", a64.cc.htc.hash_table_lst, HTT_FUN)
        if not tmpf or Bt(tmpf.flags, Cf_EXTERN):
            PrintErr("ARM64: import %s\n" % tmpi.ic_data.str.decode("latin-1"))
            A64Err("calls to imports need ArmImportTrap defined earlier")
        A64I(A64Bl(ptr_int(tmpf.exe_addr) - A64PC()))
    elif code == IC_ADDR_IMPORT:   # Unresolved: NULL
        A64Res(A64_ZR)
    elif code == IC_HEAP_GLBL:
        A64Err("OPTf_GLBLS_ON_DATA_HEAP is not supported on ARM64")

    elif code in (IC_CALL_START, IC_PUSH_REGS):
        A64PushRegs(ptr_int(tmpi.ic_data))
    elif code == IC_CALL_END:
        A64PopRegs(ptr_int(tmpi.ic_data))
        A64Res(0)
    elif code == IC_POP_REGS:
        A64PopRegs(tmpi.ic_data)
    elif code == IC_PUSH:
        A64Push(A64Arg1())
    elif code == IC_POP:
        A64Pop(0)

    elif code == IC_ABS_ADDR:
        A64AdrAbs(A64_T2, ptr_int(tmpi.ic_data))
        A64Res(A64_T2)
    elif code == IC_RIP:
        A64I(A64Adr(A64_T2, 0))
        A64Res(A64_T2)
    elif code in (IC_STR_CONST, IC_GET_LABEL):
        lb = tmpi.ic_data
        if lb.addr == INVALID_PTR:
            A64I(A64Adr(A64_T2, 0))
        else:
            A64I(A64Adr(A64_T2, lb.addr - a64.rip))
        A64Res(A64_T2)

    elif code in (IC_HOLYC_TYPECAST, IC_ADDR, IC_MOV):
        A64Res(A64Arg1())
    elif code == IC_LEA:
        i = Ref(0)
        v1 = A64Addr(tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, i)
        A64AddConst(A64_T2, v1, i.v)
        A64Res(A64_T2)
    elif code == IC_DEREF:
        i = tmpi.res.type & 0xFF
        if i > tmpi.arg1_type_pointed_to:
            i = tmpi.arg1_type_pointed_to
        v1 = A64Arg1()
        A64Ld(A64LoadOp(i), A64_T2, v1, 0)
        A64Res(A64_T2)

    elif code == IC_COM:
        v1 = A64Arg1()
        A64I(A64Alu(A64OP_ORN, A64_T2, A64_ZR, v1))
        A64Res(A64_T2)
    elif code == IC_NOT:
        v1 = A64Arg1()
        A64I(A64CmpImm(v1, 0))
        A64I(A64Cset(A64_T2, A64C_EQ))
        A64Res(A64_T2)
    elif code == IC_UNARY_MINUS:
        v1 = A64Arg1()
        if (tmpi.res.type & 0xFF) == RT_F64:
            A64I(A64FmovDX(0, v1))
            A64I(A64Fop1(A64OP_FNEG, 0, 0))
            A64I(A64FmovXD(A64_T2, 0))
        else:
            A64I(A64Alu(A64OP_SUB, A64_T2, A64_ZR, v1))
        A64Res(A64_T2)

    elif code == IC_DEREF_PP:
        A64DerefIncDec(False)
    elif code == IC_DEREF_MM:
        A64DerefIncDec(True)
    elif code == IC__PP:
        A64IncDec(False, True)
    elif code == IC__MM:
        A64IncDec(True, True)
    elif code == IC_PP_:
        A64IncDec(False, False)
    elif code == IC_MM_:
        A64IncDec(True, False)

    elif code in (IC_SHL, IC_SHR):
        v2 = A64Arg2()
        v1 = A64Arg1()
        A64IntOp(code, A64_T2, v1, v2, A64Unsigned())
        A64Res(A64_T2)
    elif code == IC_SHL_CONST:
        v1 = A64Arg1()
        A64I(A64LslImm(A64_T2, v1, tmpi.ic_data))
        A64Res(A64_T2)
    elif code == IC_SHR_CONST:
        v1 = A64Arg1()
        if A64Unsigned():
            A64I(A64LsrImm(A64_T2, v1, tmpi.ic_data))
        else:
            A64I(A64AsrImm(A64_T2, v1, tmpi.ic_data))
        A64Res(A64_T2)
    elif code in (IC_AND, IC_OR, IC_XOR):
        v2 = A64Arg2()
        v1 = A64Arg1()
        A64IntOp(code, A64_T2, v1, v2, False)
        A64Res(A64_T2)
    elif code in (IC_ADD, IC_SUB, IC_MUL, IC_DIV, IC_MOD):
        v2 = A64Arg2()
        v1 = A64Arg1()
        if tmpi.ic_flags & ICF_USE_INT:
            A64IntOp(code, A64_T2, v1, v2, ToBool(tmpi.ic_class.raw_type & RTF_UNSIGNED))
        else:
            A64FloatOp(code, A64_T2, v1, v2)
        A64Res(A64_T2)
    elif code == IC_ADD_CONST:
        v1 = A64Arg1()
        A64AddConst(A64_T2, v1, tmpi.ic_data)
        A64Res(A64_T2)
    elif code == IC_SUB_CONST:
        v1 = A64Arg1()
        A64AddConst(A64_T2, v1, -tmpi.ic_data)
        A64Res(A64_T2)
    elif code == IC_POWER:   # base`power: Pow(base,power)
        v2 = A64Arg2()
        A64Mov(A64_T1, v2)
        v1 = A64Arg1()
        A64Mov(A64_T0, v1)
        A64CallFun(b"Pow", A64_T0, A64_T1)
        A64Res(A64_T2)

    elif code in (IC_EQU_EQU, IC_NOT_EQU):
        A64Compare(bool(tmpi.ic_flags & ICF_USE_F64) and not (tmpi.ic_flags & ICF_USE_INT))
    elif code in (IC_LESS, IC_GREATER_EQU, IC_GREATER, IC_LESS_EQU):
        A64Compare(not (tmpi.ic_flags & ICF_USE_INT))
    elif code in (IC_AND_AND, IC_OR_OR, IC_XOR_XOR):
        v2 = A64Arg2()
        v1 = A64Arg1()
        A64I(A64CmpImm(v1, 0))
        A64I(A64Cset(A64_T2, A64C_NE))
        A64I(A64CmpImm(v2, 0))
        A64I(A64Cset(A64_T3, A64C_NE))
        if code == IC_AND_AND:
            A64I(A64Alu(A64OP_AND, A64_T2, A64_T2, A64_T3))
        elif code == IC_OR_OR:
            A64I(A64Alu(A64OP_ORR, A64_T2, A64_T2, A64_T3))
        else:
            A64I(A64Alu(A64OP_EOR, A64_T2, A64_T2, A64_T3))
        A64Res(A64_T2)

    elif code == IC_ASSIGN:
        A64Assign()
    elif code == IC_ASSIGN_PP:
        A64AssignIncDec(False)
    elif code == IC_ASSIGN_MM:
        A64AssignIncDec(True)
    elif code in (IC_SHL_EQU, IC_SHR_EQU, IC_MUL_EQU, IC_DIV_EQU, IC_MOD_EQU,
                  IC_AND_EQU, IC_OR_EQU, IC_XOR_EQU, IC_ADD_EQU, IC_SUB_EQU):
        A64OpEqu()

    elif code in (IC_BR_ZERO, IC_BR_NOT_ZERO):
        v1 = A64Arg1()
        A64TestBranch(v1, code == IC_BR_NOT_ZERO)
    elif code in (IC_BR_MM_ZERO, IC_BR_MM_NOT_ZERO):
        A64IncDec(True, False)
        A64TestBranch(A64_T2, code == IC_BR_MM_NOT_ZERO)
    elif code in (IC_BR_EQU_EQU, IC_BR_NOT_EQU):
        A64CmpBranch(False, False)
    elif code in (IC_BR_LESS, IC_BR_GREATER_EQU, IC_BR_GREATER, IC_BR_LESS_EQU):
        A64CmpBranch(False, ToBool(tmpi.ic_flags & ICF_USE_F64))
    elif code in (IC_BR_EQU_EQU2, IC_BR_NOT_EQU2, IC_BR_LESS2, IC_BR_GREATER_EQU2,
                  IC_BR_GREATER2, IC_BR_LESS_EQU2):
        A64CmpBranch(True, False)
    elif code == IC_BR_AND_ZERO:
        A64AndBranch(False)
    elif code == IC_BR_AND_NOT_ZERO:
        A64AndBranch(True)
    elif code in (IC_BR_BT, IC_BR_BTS, IC_BR_BTR, IC_BR_BTC):
        A64BitOp(code, True, True)
    elif code in (IC_BR_NOT_BT, IC_BR_NOT_BTS, IC_BR_NOT_BTR, IC_BR_NOT_BTC):
        A64BitOp(code, True, False)
    elif code in (IC_BT, IC_BTS, IC_BTR, IC_BTC, IC_LBTS, IC_LBTR, IC_LBTC):
        A64BitOp(code, False, False)
    elif code == IC_SWITCH:
        A64Switch(False)
    elif code == IC_NOBOUND_SWITCH:
        A64Switch(True)

    elif code in (IC_RETURN_VAL, IC_SET_RAX):
        A64Mov(0, A64Arg1())
    elif code == IC_GET_RBP:
        A64Mov(0, A64_FP)
    elif code == IC_SET_RBP:
        A64Mov(A64_FP, A64Arg1())
    elif code == IC_GET_RSP:
        A64Mov(0, A64_SP)
    elif code == IC_SET_RSP:
        A64Mov(A64_SP, A64Arg1())
    elif code == IC_FS:
        A64I(A64Mrs(0, A64SR_TPIDR_EL1))
    elif code == IC_GS:
        A64I(A64Mrs(0, A64SR_TPIDRRO_EL0))
    elif code in (IC_MOV_FS, IC_MOV_GS):
        if code == IC_MOV_FS:
            A64I(A64Mrs(A64_IP0, A64SR_TPIDR_EL1))
        else:
            A64I(A64Mrs(A64_IP0, A64SR_TPIDRRO_EL0))
        A64Ld(A64LoadOp(CmpRawType(tmpi.ic_class)), A64_T2, A64_IP0, tmpi.ic_data)
        A64Res(A64_T2)
    elif code == IC_RDTSC:
        A64I(A64Mrs(0, A64SR_CNTVCT_EL0))
    elif code == IC_GET_RFLAGS:
        # Shared code tests x86 RFLAGS bit 9 (IF). Report IF=!DAIF.I, plus
        # bit 1 which is always set on x86.
        A64I(A64Mrs(A64_IP0, A64SR_DAIF))
        A64I(A64Bfm(A64OP_UBFM, A64_IP0, A64_IP0, 7, 7))   # UBFX IP0,IP0,7,1
        A64I(A64LslImm(A64_IP0, A64_IP0, 9))
        A64I(A64Movz(0, 0x202))
        A64I(A64Alu(A64OP_SUB, 0, 0, A64_IP0))
    elif code == IC_SET_RFLAGS:   # IF clear masks IRQ and FIQ (DAIF.I and DAIF.F)
        v1 = A64Arg1()
        A64I(A64Bfm(A64OP_UBFM, A64_IP0, v1, 9, 9))       # UBFX IP0,v1,9,1
        A64I(0xD2400000 | (A64_IP0 << 5) | A64_IP0)        # EOR IP0,IP0,1
        A64I(A64LslImm(A64_IP1, A64_IP0, 7))
        A64I(A64LslImm(A64_IP0, A64_IP0, 6))
        A64I(A64Alu(A64OP_ORR, A64_IP0, A64_IP0, A64_IP1))
        A64I(A64Msr(A64SR_DAIF, A64_IP0))
    elif code == IC_CLFLUSH:
        A64I(0xD50B7E20 | A64Arg1())   # DC CIVAC
    elif code == IC_INVLPG:
        A64I(A64LsrImm(A64_IP0, A64Arg1(), 12))
        A64I(0xD5088360 | A64_IP0)     # TLBI VAAE1IS
        A64I(A64_DSB_ISH)
        A64I(A64_ISB)
    elif code in (IC_IN_U8, IC_IN_U16, IC_IN_U32, IC_OUT_U8, IC_OUT_U16, IC_OUT_U32):
        A64Err("ARM64 has no I/O ports; use memory-mapped I/O")
    elif code in (IC_CARRY, IC_BR_CARRY, IC_BR_NOT_CARRY):
        A64Err("The carry flag is not available on ARM64")

    elif code in (IC_BSF, IC_BSR):
        v1 = A64Arg1()
        if code == IC_BSF:
            A64I(A64Rbit(A64_T2, v1))
            A64I(A64Clz(A64_T2, A64_T2))
        else:
            A64I(A64Clz(A64_T2, v1))
            A64I(A64Movz(A64_IP0, 63))
            A64I(A64Alu(A64OP_SUB, A64_T2, A64_IP0, A64_T2))
        A64I(A64CmpImm(v1, 0))
        A64I(0xDA800000 | (A64_ZR << 16) | (A64C_NE << 12) | (A64_T2 << 5) | 0)   # CSINV X0,T2,XZR,NE
    elif code == IC_SIGN_I64:
        v1 = A64Arg1()
        A64I(A64CmpImm(v1, 0))
        A64I(A64Cset(A64_T2, A64C_GT))
        A64I(0xDA800000 | (A64_ZR << 16) | (A64C_GE << 12) | (A64_T2 << 5) | 0)   # CSINV X0,T2,XZR,GE
    elif code == IC_ABS_I64:
        v1 = A64Arg1()
        A64I(A64CmpImm(v1, 0))
        A64I(A64Csneg(0, v1, v1, A64C_GE))
    elif code in (IC_MIN_I64, IC_MAX_I64, IC_MIN_U64, IC_MAX_U64):
        v2 = A64Arg2()
        v1 = A64Arg1()
        A64I(A64Cmp(v1, v2))
        i = {IC_MIN_I64: A64C_LT, IC_MAX_I64: A64C_GT,
             IC_MIN_U64: A64C_LO, IC_MAX_U64: A64C_HI}[code]
        A64I(A64Csel(0, v1, v2, i))
    elif code == IC_MOD_U64:   # arg2 points to the dividend, which gets the quotient
        v2 = A64Arg2()
        A64Mov(A64_T1, v2)
        v1 = A64Arg1()
        A64I(A64LSImm(A64LS_LDRX, A64_T2, A64_T1, 0))
        A64I(A64DP2(A64OP_UDIV, A64_IP0, A64_T2, v1))
        A64I(A64LSImm(A64LS_STRX, A64_IP0, A64_T1, 0))
        A64I(A64Madd(0, A64_IP0, v1, A64_T2, True))
    elif code in (IC_SQR_I64, IC_SQR_U64):
        v1 = A64Arg1()
        A64I(A64Madd(0, v1, v1, A64_ZR))
    elif code in (IC_SWAP_U8, IC_SWAP_U16, IC_SWAP_U32, IC_SWAP_I64):
        A64Swap(code)
    elif code in (IC_QUE_INIT, IC_QUE_INS, IC_QUE_INS_REV, IC_QUE_REM):
        A64Que(code)
    elif code == IC_STRLEN:
        v1 = A64Arg1()
        A64Mov(A64_IP0, v1)
        A64I(A64LSPost(A64LS_LDRB, A64_IP1, A64_IP0, 1))
        A64I(A64Cbz(A64_IP1, -4, True))
        A64I(A64Alu(A64OP_SUB, 0, A64_IP0, v1))
        A64I(A64AddImm(0, 0, 1, True))
    elif code == IC_TOUPPER:
        v1 = A64Arg1()
        A64I(A64AddImm(A64_IP0, v1, ord("a"), True))
        A64I(A64CmpImm(A64_IP0, ord("z") - ord("a")))
        A64I(A64AddImm(A64_IP1, v1, 32, True))
        A64I(A64Csel(0, A64_IP1, v1, A64C_LS))
    elif code == IC_TO_I64:
        v1 = A64Arg1()
        A64I(A64FmovDX(0, v1))
        A64I(A64Fcvtzs(0, 0))
    elif code == IC_TO_F64:
        v1 = A64Arg1()
        A64I(A64Scvtf(0, v1))
        A64I(A64FmovXD(0, 0))
    elif code == IC_TO_BOOL:
        v1 = A64Arg1()
        A64I(A64CmpImm(v1, 0))
        A64I(A64Cset(0, A64C_NE))
    elif code in (IC_SQR, IC_ABS, IC_SQRT, IC_SIN, IC_COS, IC_TAN, IC_ATAN):
        A64FTemplate(code)
    elif code == IC_ASM:
        tmpaot = tmpi.ic_data
        if tmpaot.aot_U8s & 3:
            A64Err("asm in a function must be whole ARM64 instructions")
        if tmpaot.abss or tmpaot.next_ie is not tmpaot.ie:
            A64Err("asm in a function can't use labels or addresses on ARM64 yet")
        if a64.buf is not None:
            b = tmpaot.buf
            if hasattr(b, "data"):
                b = b.data
            n = tmpaot.aot_U8s
            a64.buf.data[a64.rip:a64.rip + n] = (bytes(b or b"") + bytes(n))[:n]
        a64.rip += tmpaot.aot_U8s
    else:
        A64Err("Missing ARM64 handler for this intermediate code")


def A64Pass(cc, reg_offsets, buf, _dbg):
    """A64Pass (BackArm64.TC): one code generation pass.  buf=None sizes
    the code and places labels.  _dbg is a Ref (or anything with .v) or
    None.  Returns the code size."""
    dbg_info = None
    num_lines = cc.max_line + 1 - cc.min_line
    a64.cc = cc
    a64.buf = buf
    a64.rip = 0
    a64.rip_base = cc.aotc.rip
    a64.tmpi = None
    if _dbg is not None:
        dbg_info = CDbgInfo(num_lines + 1)
        _dbg.v = dbg_info
        dbg_info.min_line = cc.min_line
        dbg_info.max_line = cc.max_line
        dbg_info.body[0] = a64.rip_base
    tmpi = cc.coc.coc_head.next
    while tmpi.ic_code:
        tmpi_next = tmpi.next
        if tmpi.ic_code == IC_NOP1 or tmpi.ic_code == IC_NOP2:
            OptFree(tmpi)
        else:
            a64.tmpi = tmpi
            if dbg_info and cc.min_line <= tmpi.ic_line <= cc.max_line:
                i = tmpi.ic_line - cc.min_line
                if not dbg_info.body[i]:
                    dbg_info.body[i] = A64PC()
            A64Ic(reg_offsets)
        tmpi = tmpi_next
    a64.tmpi = None

    # Jump tables (I32 offsets from the table start), then string constants.
    lb = cc.coc.misc.next
    while lb is not cc.coc.misc:
        if lb.type == CMT_JMP_TABLE:
            lb.addr = a64.rip
            if buf is not None:
                for i in range(lb.range):
                    struct.pack_into("<I", buf.data, a64.rip + 4 * i,
                                     (OptLabelFwd(lb.jmp_table[i]).addr - lb.addr) & 0xFFFFFFFF)
            a64.rip += lb.range * 4
        lb = lb.next
    lb = cc.coc.misc.next
    while lb is not cc.coc.misc:
        if lb.type == CMT_STR_CONST:
            lb.addr = a64.rip
            if buf is not None:
                s = (bytes(lb.str or b"") + bytes(lb.st_len))[:lb.st_len]
                buf.data[a64.rip:a64.rip + lb.st_len] = s
            a64.rip += lb.st_len
        elif lb.type == CMT_FLOAT_CONSTS:
            A64Err("F64 constant tables are x86-only")
        lb = lb.next
    if dbg_info:
        dbg_info.body[num_lines] = A64PC()
    return a64.rip
