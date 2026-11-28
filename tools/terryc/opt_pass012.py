"""Optimizer passes 0, 1 and 2: port of src/Compiler/OptPass012.TC.

Pass#0
When parsing the arg expressions to a function call, there is a call to
OptPass012 to determine the type of the expression (see PrsExp.TC).

Pass#1&2
Constant expressions are simplified.  Eliminated opcodes are set to NOP.
Types are determined by reconstructing an expression tree for operators
(CIntermediateCode.t, the CICTreeLinks).  Pointer arithmetic size is set,
once the type is determined.  Branches are expressed with short-circuit
logic.  3-Arg comparisons are established.

Constant folding reproduces what the compiled TerryC code does on x86-64:
64-bit wrap-around, shift counts masked to 6 bits (SHL/SAR/SHR RAX,CL),
signed division truncating toward zero, and F64 values handled through
their I64 bit patterns in `ic_data` (i2f/f2i).
"""
import math

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit

# OptLib.TC #defines (not in the headers, so not in consts.py)
FBO1_NOT_CONST = 0
FBO1_INT = 1
FBO1_F64 = 2

_X87_INDEFINITE = -0x8000000000000 * 2  # 0xFFF8000000000000 as I64


# ------------------------------------------------------------ F64 helpers

def _F(v):
    """`x(F64)` of an I64 ic_data."""
    return i2f(v)


def _fbits(d):
    """Store an F64 into an I64 ic_data."""
    return f2i(d)


def _fadd(a, b):
    return a + b


def _fdiv(a, b):
    """x87 FDIV with masked exceptions: x/0 is +-inf, 0/0 is the
    "indefinite" NaN."""
    try:
        return a / b
    except ZeroDivisionError:
        if a == 0.0 or math.isnan(a):
            return i2f(0xFFF8000000000000)
        neg = (math.copysign(1.0, a) < 0) != (math.copysign(1.0, b) < 0)
        return -math.inf if neg else math.inf


def _fmod(a, b):
    """x87 FPREM loop (Templates.TC CMP_TEMPLATE_MOD): truncating remainder,
    sign of the dividend."""
    try:
        return math.fmod(a, b)
    except ValueError:
        return i2f(0xFFF8000000000000)


def _fshl(a, n):
    """F64<<I64 in TerryC scales by a power of two."""
    try:
        return math.ldexp(a, n)
    except OverflowError:
        return math.copysign(math.inf, a)


def _fshr(a, n):
    try:
        return math.ldexp(a, -n)
    except OverflowError:
        return math.copysign(math.inf, a)


# -------------------------------------------------------- integer helpers

def _idiv(a, b):
    """I64 IDIV: truncate toward zero."""
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return I64(q)


def _imod(a, b):
    """I64 IDIV remainder: sign of the dividend."""
    return I64(a - _idiv(a, b) * b)


def _cls_sub1(c):
    """`tmpc-1` on a CHashClass* (one less pointer star).  With no stars
    TerryC points before the class array (garbage), which OptFixSizeOf
    only reads in a pattern that can't occur then; None here."""
    if c is None or not c.ptr_stars_cnt:
        return None
    return cls_add(c, -1)


def _set_class2_end(tmpi_push, is_unsigned_v, use_unsigned):
    """The `end:` blocks that set ic_class2 from the pushed result's type."""
    if not tmpi_push.ic_class.ptr_stars_cnt:
        if tmpi_push.ic_class.raw_type == RT_F64:
            tmpi_push.ic_class2 = cmp.internal_types[RT_F64]
        elif use_unsigned and is_unsigned_v:
            tmpi_push.ic_class2 = cmp.internal_types[RT_U64]
        else:
            tmpi_push.ic_class2 = cmp.internal_types[RT_I64]


def _nop_call_start_back(tmpi1):
    """`tmpi2=tmpi1->last; while (tmpi2->ic_code!=IC_CALL_START) ...`"""
    tmpi2 = tmpi1.last
    while tmpi2.ic_code != IC_CALL_START:
        tmpi2 = tmpi2.last
    OptSetNOP1(tmpi2)


def _call_end_fwd(tmpi):
    tmpi2 = tmpi.next
    while tmpi2.ic_code != IC_CALL_END:
        tmpi2 = tmpi2.next
    return tmpi2


def _nop_matching_call_start(tmpi1):
    """The nesting-counting walk back to this conversion's IC_CALL_START."""
    i = 0
    tmpi2 = tmpi1.last
    while True:
        if tmpi2.ic_code == IC_CALL_START:
            if not i:
                break
            i -= 1
        elif tmpi2.ic_code == IC_CALL_END:
            i += 1
        tmpi2 = tmpi2.last
    OptSetNOP1(tmpi2)


_GROUP_UNARY = (IC_NOT, IC_UNARY_MINUS, IC_SHL_CONST, IC_SHR_CONST, IC_SHL, IC_SHR)
_GROUP_ARITH = (IC_MUL, IC_DIV, IC_MOD, IC_AND, IC_OR, IC_XOR, IC_ADD, IC_SUB,
                IC_AND_AND, IC_OR_OR, IC_XOR_XOR)
_GROUP_CMP = (IC_EQU_EQU, IC_NOT_EQU, IC_LESS, IC_GREATER_EQU, IC_GREATER, IC_LESS_EQU)
_GROUP_ASSIGN_INNER = (IC_MUL_EQU, IC_DIV_EQU, IC_MOD_EQU, IC_ADD_EQU, IC_SUB_EQU)
_GROUP_ASSIGN = _GROUP_ASSIGN_INNER + (IC_ASSIGN, IC_SHL_EQU, IC_SHR_EQU, IC_AND_EQU,
                                       IC_OR_EQU, IC_XOR_EQU)

_NOTHING = frozenset([
    IC_STR_CONST, IC_RBP, IC_MOV_FS, IC_MOV_GS, IC_RIP, IC_SIZEOF, IC_SQR, IC_ABS,
    IC_SQRT, IC_SIN, IC_COS, IC_TAN, IC_ATAN, IC_BR_CARRY, IC_BR_NOT_CARRY,
    *range(IC_BR_EQU_EQU, IC_BR_LESS_EQU + 1), *range(IC_BR_EQU_EQU2, IC_BR_LESS_EQU2 + 1),
    IC_BR_OR_OR_NOT_ZERO, IC_BR_OR_OR_ZERO, IC_BR_AND_AND_NOT_ZERO, IC_BR_AND_AND_ZERO,
    IC_BR_AND_NOT_ZERO, IC_BR_AND_ZERO, IC_BR_MM_NOT_ZERO, IC_BR_MM_ZERO, IC_BR_BT,
    IC_BR_BTS, IC_BR_BTR, IC_BR_BTC, IC_BR_NOT_BT, IC_BR_NOT_BTS, IC_BR_NOT_BTR,
    IC_BR_NOT_BTC, IC_END, IC_ADDR, IC_RET, IC_END_EXP, IC_CALL_START, IC_CALL_END,
    IC_CALL_END2, IC_PUSH_REGS, IC_POP_REGS, IC_SUB_CALL, IC_CALL, IC_CALL_INDIRECT,
    IC_CALL_INDIRECT2, IC_CALL_EXTERN, IC_CALL_IMPORT, IC_PUSH, IC_POP, IC_INVLPG,
    IC_CLFLUSH, IC_GET_RFLAGS, IC_CARRY, IC_GET_RBP, IC_GET_RSP, IC_GET_RAX,
    IC_RETURN_VAL, IC_RETURN_VAL2, IC_ABS_ADDR, IC_HEAP_GLBL, IC_ADDR_IMPORT,
    IC_GET_LABEL, IC_TYPE, IC_RDTSC, IC_SET_RFLAGS, IC_SET_RBP, IC_SET_RSP, IC_SET_RAX,
    IC_SIGN_I64, IC_TOUPPER, IC_ABS_I64, IC_MIN_I64, IC_MAX_I64, IC_MIN_U64, IC_MAX_U64,
    IC_MOD_U64, IC_SQR_I64, IC_SQR_U64, IC_SWAP_U8, IC_SWAP_U16, IC_SWAP_U32,
    IC_SWAP_I64, IC_IN_U32, IC_IN_U16, IC_IN_U8, IC_STRLEN, IC_BT, IC_BTS, IC_BTR,
    IC_BTC, IC_QUE_INIT, IC_QUE_REM, IC_QUE_INS, IC_QUE_INS_REV, IC_OUT_U32,
    IC_OUT_U16, IC_OUT_U8, IC_NOBOUND_SWITCH, IC_SWITCH, IC_ASM,
])


def OptPass012(cc):
    """OptPass012 (OptPass012.TC): simplify CONST arithmetic, set the class
    throughout expression trees.  Returns the last IC with a class (the type
    of an expression, for int<->F64 conversions of fun args).

    Locals keep their values from one IC to the next as in TerryC
    (tmpi1, tmpi2, tmpc1, tmpc2, i, is_unsigned)."""
    ict = cinit.intermediate_code_table
    last_with_class = None
    tmpi1 = tmpi2 = tmpi3 = None
    tmpc1 = tmpc2 = None
    i = 0
    is_unsigned = Ref(0)
    ps = cc.ps
    if not ps:
        ps = cc.ps = CPrsStk()
    ps.ptr = 0
    ps.ptr2 = 0
    tmpi = cc.coc.coc_head.next
    while True:
        code = tmpi.ic_code
        if not code:
            break
        tmpc = tmpi.ic_class
        tmpi.ic_class2 = tmpc
        tmpi_push = tmpi
        for a in (tmpi.arg1, tmpi.arg2, tmpi.res):
            a.type = 0
            a.reg = 0
            a.disp = 0
        tmpi.arg1_type_pointed_to = 0
        ac = ict[code].arg_cnt
        if ac == IS_V_ARG:
            ps.ptr -= tmpi.ic_data >> 2
        elif ac == IS_2_ARG or ac == IS_1_ARG:
            if ac == IS_2_ARG:
                tmpi2 = PrsPop(ps)
                tmpc2 = tmpi2.ic_class
                tmpi.t.arg2_tree = tmpi2
                tmpi.t.arg2_class = PrsPop(ps)
            tmpi1 = PrsPop(ps)
            tmpc1 = tmpi1.ic_class
            tmpi.t.arg1_tree = tmpi1
            tmpi.t.arg1_class = PrsPop(ps)
        if ict[code].not_const:
            cc.flags |= CCF_NOT_CONST

        if code == IC_IMM_F64:
            tmpi.ic_flags &= ~ICF_RES_TO_F64
            if cc.pass_ == 2 and tmpi.ic_flags & ICF_RES_TO_INT:
                tmpi.ic_data = ToI64(_F(tmpi.ic_data))
                tmpi.ic_flags &= ~ICF_RES_TO_INT
                tmpi.ic_code = IC_IMM_I64
                tmpi.ic_class = cmp.internal_types[RT_I64]
        elif code == IC_IMM_I64:
            tmpi.ic_flags &= ~ICF_RES_TO_INT
            if cc.pass_ == 2 and tmpi.ic_flags & ICF_RES_TO_F64:
                tmpi.ic_data = _fbits(ToF64(tmpi.ic_data))
                tmpi.ic_flags &= ~ICF_RES_TO_F64
                tmpi.ic_code = IC_IMM_F64
                tmpi.ic_class = cmp.internal_types[RT_F64]
        elif code == IC_HOLYC_TYPECAST:
            if tmpi1.ic_code == IC_IMM_I64 or tmpi1.ic_code == IC_IMM_F64:
                if tmpi.ic_class.raw_type == RT_F64:
                    tmpi1.ic_code = IC_IMM_F64
                else:
                    tmpi1.ic_code = IC_IMM_I64
                tmpi1.ic_class = tmpi.ic_class
                tmpi1.ic_flags |= tmpi.ic_flags
                tmpi_push = tmpi1
                OptSetNOP1(tmpi)
            else:
                if tmpi.ic_data:   # was paren
                    if not tmpi_push.ic_class.ptr_stars_cnt:
                        if tmpi_push.ic_class.raw_type == RT_F64:
                            tmpi_push.ic_class2 = cmp.internal_types[RT_F64]
                        else:
                            tmpi_push.ic_class2 = cmp.internal_types[RT_I64]
                else:
                    tmpi1.ic_class = tmpi.ic_class
                    tmpi1.ic_flags |= tmpi.ic_flags
                    tmpi_push = tmpi1
                    OptSetNOP1(tmpi)
        elif code == IC_FS or code == IC_GS:
            # CALL,FS/GS,CALL_END,IMM,ADD,DEREF-->MOV_FS/GS
            tmpi1 = tmpi.next.next   # IMM
            tmpi2 = tmpi1.next       # ADD
            tmpi3 = tmpi2.next       # DEREF
            if (tmpi1.ic_code == IC_IMM_I64 and tmpi2.ic_code == IC_ADD and
                    tmpi3.ic_code == IC_DEREF and not (tmpi3.ic_flags & ~ICG_NO_CVT_MASK)):
                tmpi.ic_flags |= tmpi1.ic_flags | tmpi2.ic_flags | tmpi3.ic_flags
                if tmpi.ic_code == IC_FS:
                    tmpi.ic_code = IC_MOV_FS
                else:
                    tmpi.ic_code = IC_MOV_GS
                tmpi.ic_data = tmpi1.ic_data
                tmpi.ic_class = tmpi3.ic_class
                tmpi.ic_class2 = tmpi3.ic_class2
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi3)
                tmpi1 = tmpi.last   # CALL
                tmpi2 = tmpi.next   # CALL_END
                tmpi.ic_flags |= tmpi1.ic_flags | tmpi2.ic_flags
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi2)
        elif code == IC_PUSH_CMP:
            tmpi1 = OptLag(tmpi)
            if tmpi1:
                if tmpi1.ic_code == IC_AND_AND:
                    tmpi1 = OptLag(tmpi1)
                if tmpi1:
                    tmpi.ic_class = tmpi1.ic_class
            tmpi.ic_class2 = tmpi.ic_class
            tmpi.ic_data = 0
            if tmpi.ic_class.raw_type == RT_F64:
                tmpi.ic_flags |= ICF_USE_F64
        elif code == IC_COM:
            if tmpi1.ic_code == IC_IMM_I64:
                tmpi.ic_data = I64(~tmpi1.ic_data)
                tmpi.ic_code = IC_IMM_I64
                tmpi.ic_flags |= tmpi1.ic_flags
                OptSetNOP1(tmpi1)
            tmpi_push.ic_class2 = cmp.internal_types[RT_I64]

        # -------- start: NOT .. SHR  end: ic_class2 from the result type
        elif code in _GROUP_UNARY:
            if code == IC_NOT:
                if tmpc.raw_type == RT_F64:
                    if tmpi1.ic_code == IC_IMM_F64:
                        tmpi.ic_data = _fbits(float(not _F(tmpi1.ic_data)))
                        tmpi.ic_code = IC_IMM_F64
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
                else:
                    if tmpi1.ic_code == IC_IMM_I64:
                        tmpi.ic_data = 0 if tmpi1.ic_data else 1
                        tmpi.ic_code = IC_IMM_I64
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
            elif code == IC_UNARY_MINUS:
                i = OptFixupUnaryOp(tmpi, tmpi1, is_unsigned)
                if i:
                    if i == FBO1_INT:
                        tmpi.ic_data = I64(-tmpi1.ic_data)
                        tmpi.ic_code = IC_IMM_I64
                    else:
                        tmpi.ic_data = _fbits(-_F(tmpi1.ic_data))
                        tmpi.ic_code = IC_IMM_F64
                if tmpc1.type & HTT_INTERNAL_TYPE and tmpc1.raw_type & RTF_UNSIGNED:
                    tmpi.ic_class = cmp.internal_types[tmpc1.raw_type - 1]
            elif code == IC_SHL_CONST:
                i = OptFixupUnaryOp(tmpi, tmpi1, is_unsigned)
                if i:
                    if i == FBO1_INT:
                        tmpi.ic_data = I64(U64(tmpi1.ic_data) << (tmpi.ic_data & 63))
                        tmpi.ic_code = IC_IMM_I64
                    else:
                        tmpi.ic_data = _fbits(_fshl(_F(tmpi1.ic_data), tmpi.ic_data))
                        tmpi.ic_code = IC_IMM_F64
                elif tmpi1.ic_code == IC_SHL_CONST:
                    tmpi.ic_flags |= tmpi1.ic_flags
                    tmpi.ic_data = I64(tmpi.ic_data + tmpi1.ic_data)
                    OptSetNOP1(tmpi1)
            elif code == IC_SHR_CONST:
                i = OptFixupUnaryOp(tmpi, tmpi1, is_unsigned)
                if i:
                    if i == FBO1_INT:
                        if is_unsigned.v:
                            tmpi.ic_data = I64(U64(tmpi1.ic_data) >> (tmpi.ic_data & 63))
                        else:
                            tmpi.ic_data = I64(tmpi1.ic_data >> (tmpi.ic_data & 63))
                        tmpi.ic_code = IC_IMM_I64
                    else:
                        tmpi.ic_data = _fbits(_fshr(_F(tmpi1.ic_data), tmpi.ic_data))
                        tmpi.ic_code = IC_IMM_F64
                elif tmpi1.ic_code == IC_SHR_CONST:
                    tmpi.ic_flags |= tmpi1.ic_flags
                    tmpi.ic_data = I64(tmpi.ic_data + tmpi1.ic_data)
                    OptSetNOP1(tmpi1)
            elif code == IC_SHL:
                i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
                if i:
                    if i == FBO1_INT:
                        tmpi.ic_data = I64(U64(tmpi1.ic_data) << (tmpi2.ic_data & 63))
                        tmpi.ic_code = IC_IMM_I64
                    else:
                        tmpi.ic_data = _fbits(_fshl(_F(tmpi1.ic_data), ToI64(_F(tmpi2.ic_data))))
                        tmpi.ic_code = IC_IMM_F64
                elif tmpi2.ic_code == IC_IMM_I64:
                    tmpi.ic_flags |= tmpi2.ic_flags
                    tmpi.ic_data = tmpi2.ic_data
                    tmpi.ic_code = IC_SHL_CONST
                    OptSetNOP1(tmpi2)
            else:   # IC_SHR
                i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
                if i:
                    if i == FBO1_INT:
                        if is_unsigned.v:
                            tmpi.ic_data = I64(U64(tmpi1.ic_data) >> (tmpi2.ic_data & 63))
                        else:
                            tmpi.ic_data = I64(tmpi1.ic_data >> (tmpi2.ic_data & 63))
                        tmpi.ic_code = IC_IMM_I64
                    else:
                        tmpi.ic_data = _fbits(_fshr(_F(tmpi1.ic_data), ToI64(_F(tmpi2.ic_data))))
                        tmpi.ic_code = IC_IMM_F64
                elif tmpi2.ic_code == IC_IMM_I64:
                    tmpi.ic_flags |= tmpi2.ic_flags
                    tmpi.ic_data = tmpi2.ic_data
                    tmpi.ic_code = IC_SHR_CONST
                    OptSetNOP1(tmpi2)
            # end:
            _set_class2_end(tmpi_push, 0, False)

        elif code == IC_DEREF:
            if cc.pass_ == 2:
                if not tmpc.size:
                    LexWarn(cc, "Dereference U0 ")
                if tmpi1.ic_class.raw_type != RT_F64:
                    if tmpi1.ic_code == IC__PP:
                        tmpi.ic_code = IC_DEREF_PP
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
                    elif tmpi1.ic_code == IC__MM:
                        tmpi.ic_code = IC_DEREF_MM
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
        elif code in (IC__PP, IC__MM, IC_PP_, IC_MM_):
            if cc.pass_ == 2 and not tmpc.size:
                LexWarn(cc, "Dereference U0 ")
        elif code == IC_POWER:
            tmpc = tmpi.ic_class = cmp.internal_types[RT_F64]
            if tmpc1.raw_type != RT_F64:
                tmpi1.ic_flags |= ICF_RES_TO_F64
            if tmpc2.raw_type != RT_F64:
                tmpi2.ic_flags |= ICF_RES_TO_F64
            tmpi_push.ic_class2 = cmp.internal_types[RT_F64]

        # -------- start: MUL .. XOR_XOR  end: ic_class2 (with unsigned)
        elif code in _GROUP_ARITH:
            tmpi_push, i = _arith(cc, code, tmpi, tmpi1, tmpi2, tmpi_push, is_unsigned, i)
            # end:
            _set_class2_end(tmpi_push, is_unsigned.v, True)

        # -------- start: comparisons
        elif code in _GROUP_CMP:
            i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
            if code == IC_EQU_EQU or code == IC_NOT_EQU:
                if i:
                    if i == FBO1_F64:
                        a, b = _F(tmpi1.ic_data), _F(tmpi2.ic_data)
                    else:
                        a, b = tmpi1.ic_data, tmpi2.ic_data
                    if code == IC_EQU_EQU:
                        tmpi.ic_data = 1 if a == b else 0
                    else:
                        tmpi.ic_data = 1 if a != b else 0
                    tmpi.ic_code = IC_IMM_I64
                elif tmpi.ic_class.raw_type == RT_F64:
                    tmpi.ic_flags |= ICF_USE_F64
            else:
                if i:
                    if i == FBO1_INT:
                        if is_unsigned.v:
                            a, b = U64(tmpi1.ic_data), U64(tmpi2.ic_data)
                        else:
                            a, b = tmpi1.ic_data, tmpi2.ic_data
                    else:
                        a, b = _F(tmpi1.ic_data), _F(tmpi2.ic_data)
                    if code == IC_LESS:
                        r = a < b
                    elif code == IC_GREATER_EQU:
                        r = a >= b
                    elif code == IC_GREATER:
                        r = a > b
                    else:
                        r = a <= b
                    tmpi.ic_data = 1 if r else 0
                    tmpi.ic_code = IC_IMM_I64
                else:
                    if is_unsigned.v:
                        tmpi.ic_flags |= ICF_USE_UNSIGNED
                    if tmpi.ic_class.raw_type == RT_F64:
                        tmpi.ic_flags |= ICF_USE_F64
            # end:
            tmpi.ic_flags &= ~ICF_RES_TO_INT
            _set_class2_end(tmpi_push, is_unsigned.v, True)
            if tmpi_push.ic_flags & ICF_PUSH_CMP:
                tmpi.ic_class = tmpi.ic_class2
            else:
                tmpi.ic_class = cmp.internal_types[RT_I64]

        # -------- start: assignments (start code: "Assign U0" warning)
        elif code in _GROUP_ASSIGN:
            if cc.pass_ == 2 and (not tmpc.size or not tmpc2.size):
                LexWarn(cc, "Assign U0 ")
            if code in _GROUP_ASSIGN_INNER:
                if code == IC_MUL_EQU:
                    if tmpi2.ic_code == IC_IMM_I64 and tmpc.raw_type != RT_F64 and \
                            tmpc2.raw_type != RT_F64:
                        i = tmpi2.ic_data
                        if i:
                            if Bsf(i) == Bsr(i):
                                tmpi2.ic_data = Bsf(i)
                                tmpi.ic_code = IC_SHL_EQU
                elif code == IC_DIV_EQU:
                    if tmpi2.ic_code == IC_IMM_I64 and tmpc.raw_type != RT_F64 and \
                            tmpc2.raw_type != RT_F64:
                        i = tmpi2.ic_data
                        if i and Bsf(i) == Bsr(i):
                            tmpi2.ic_data = Bsf(i)
                            tmpi.ic_code = IC_SHR_EQU
                elif code == IC_MOD_EQU:
                    if tmpi2.ic_code == IC_IMM_I64 and tmpc.raw_type != RT_F64 and \
                            tmpc2.raw_type != RT_F64:
                        i = tmpi2.ic_data
                        if i and Bsf(i) == Bsr(i):
                            tmpi2.ic_data = I64(i - 1)
                            tmpi.ic_code = IC_AND_EQU
                # IC_ADD_EQU, IC_SUB_EQU: nothing
                # inner end:
                if tmpi2.ic_class.raw_type == RT_F64:
                    tmpi.ic_flags = tmpi.ic_flags | ICF_USE_F64
                if tmpc.raw_type == RT_F64:
                    if tmpc2.raw_type != RT_F64:
                        tmpi2.ic_flags |= ICF_RES_TO_F64
            elif code == IC_ASSIGN:
                if tmpc.raw_type == RT_F64:
                    if tmpc2.raw_type != RT_F64:
                        tmpi2.ic_flags |= ICF_RES_TO_F64
                else:
                    if tmpc2.raw_type == RT_F64:
                        tmpi2.ic_flags |= ICF_RES_TO_INT
                if cc.pass_ == 2 and tmpi1.ic_class.raw_type != RT_F64:
                    if tmpi1.ic_code == IC__PP:
                        tmpi.ic_code = IC_ASSIGN_PP
                        tmpi.ic_flags |= tmpi1.ic_flags
                        tmpi.t.class2 = tmpi1.ic_class
                        OptSetNOP1(tmpi1)
                    elif tmpi1.ic_code == IC__MM:
                        tmpi.ic_code = IC_ASSIGN_MM
                        tmpi.ic_flags |= tmpi1.ic_flags
                        tmpi.t.class2 = tmpi1.ic_class
                        OptSetNOP1(tmpi1)
            else:   # SHL_EQU SHR_EQU AND_EQU OR_EQU XOR_EQU
                if tmpc2.raw_type == RT_F64:
                    tmpi2.ic_flags |= ICF_RES_TO_INT
            # outer end: nothing

        elif code == IC_ENTER or code == IC_LEAVE:
            tmpi.ic_data = I64(-cc.htc.fun.size)
        elif code == IC_ADD_RSP or code == IC_ADD_RSP1:
            if code == IC_ADD_RSP:
                tmpi1 = OptLag(tmpi)
                if tmpi1:
                    if tmpi1.ic_code == IC_ADD_RSP:
                        tmpi.ic_data = I64(tmpi.ic_data + tmpi1.ic_data)
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
        elif code == IC_BSF or code == IC_BSR:
            if tmpi1.ic_code == IC_IMM_I64:
                if code == IC_BSF:
                    tmpi1.ic_data = Bsf(tmpi1.ic_data)
                else:
                    tmpi1.ic_data = Bsr(tmpi1.ic_data)
                tmpi_push = tmpi1
                OptSetNOP1(OptLag(tmpi1))   # CALL_START
                tmpi2 = OptLead1(tmpi)
                tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                OptSetNOP1(tmpi2)           # CALL_END
                OptSetNOP1(tmpi)            # BSF/BSR
        elif code in (IC_LBTS, IC_LBTR, IC_LBTC):
            tmpi.ic_flags |= ICF_LOCK
        elif code == IC_TO_I64:
            if tmpi1.ic_code == IC_IMM_F64:
                _nop_call_start_back(tmpi1)
                tmpi2 = _call_end_fwd(tmpi)
                tmpi.ic_flags |= (tmpi1.ic_flags & ~ICF_RES_TO_INT) | tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi.ic_code = IC_IMM_I64
                tmpi.ic_data = ToI64(_F(tmpi1.ic_data))
                tmpi.ic_class = cmp.internal_types[RT_I64]
                tmpi.ic_class2 = cmp.internal_types[RT_I64]
                OptSetNOP1(tmpi1)
            elif tmpi1.ic_code == IC_IMM_I64:
                _nop_call_start_back(tmpi1)
                tmpi2 = _call_end_fwd(tmpi)
                tmpi.ic_flags |= (tmpi1.ic_flags & ~ICF_RES_TO_F64) | tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi.ic_code = IC_IMM_I64
                tmpi.ic_data = tmpi1.ic_data
                tmpi.ic_class = cmp.internal_types[RT_I64]
                tmpi.ic_class2 = cmp.internal_types[RT_I64]
                OptSetNOP1(tmpi1)
            if tmpi1.ic_flags & ICF_RES_TO_F64:
                _nop_matching_call_start(tmpi1)
                tmpi2 = tmpi1.next
                while tmpi2.ic_code != IC_CALL_END:
                    tmpi2 = tmpi2.next
                tmpi1.ic_flags = tmpi.ic_flags | (tmpi1.ic_flags & ~(ICF_RES_TO_F64 | ICF_PUSH_RES)) | \
                    tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi1.ic_class = cmp.internal_types[RT_I64]
                tmpi1.ic_class2 = cmp.internal_types[RT_I64]
                tmpi_push = tmpi1
                OptSetNOP1(tmpi)
        elif code == IC_TO_F64:
            if tmpi1.ic_code == IC_IMM_I64:
                _nop_call_start_back(tmpi1)
                tmpi2 = _call_end_fwd(tmpi)
                tmpi.ic_flags |= (tmpi1.ic_flags & ~ICF_RES_TO_F64) | tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi.ic_code = IC_IMM_F64
                tmpi.ic_data = _fbits(ToF64(tmpi1.ic_data))
                tmpi.ic_class = cmp.internal_types[RT_F64]
                tmpi.ic_class2 = cmp.internal_types[RT_F64]
                OptSetNOP1(tmpi1)
            elif tmpi1.ic_code == IC_IMM_F64:
                _nop_call_start_back(tmpi1)
                tmpi2 = _call_end_fwd(tmpi)
                tmpi.ic_flags |= (tmpi1.ic_flags & ~ICF_RES_TO_INT) | tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi.ic_code = IC_IMM_F64
                tmpi.ic_data = tmpi1.ic_data
                tmpi.ic_class = cmp.internal_types[RT_F64]
                tmpi.ic_class2 = cmp.internal_types[RT_F64]
                OptSetNOP1(tmpi1)
            if tmpi1.ic_flags & ICF_RES_TO_INT:
                _nop_matching_call_start(tmpi1)
                tmpi2 = tmpi1.next
                while tmpi2.ic_code != IC_CALL_END:
                    tmpi2 = tmpi2.next
                tmpi1.ic_flags = tmpi.ic_flags | (tmpi1.ic_flags & ~(ICF_RES_TO_INT | ICF_PUSH_RES)) | \
                    tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi1.ic_class = cmp.internal_types[RT_F64]
                tmpi1.ic_class2 = cmp.internal_types[RT_F64]
                tmpi_push = tmpi1
                OptSetNOP1(tmpi)
        elif code == IC_TO_BOOL:
            if tmpi1.ic_code == IC_IMM_I64 or tmpi1.ic_code == IC_IMM_F64:
                _nop_call_start_back(tmpi1)
                tmpi2 = _call_end_fwd(tmpi)
                tmpi.ic_flags |= (tmpi1.ic_flags & ~ICF_RES_TO_F64) | tmpi2.ic_flags
                OptSetNOP1(tmpi2)
                tmpi.ic_code = IC_IMM_I64
                tmpi.ic_data = ToBool(tmpi1.ic_data)
                tmpi.ic_class = cmp.internal_types[RT_I64]
                tmpi.ic_class2 = cmp.internal_types[RT_I64]
                OptSetNOP1(tmpi1)
        elif code == IC_BR_ZERO:
            tmpi_push = OptBrZero(cc, tmpi)
        elif code == IC_BR_NOT_ZERO:
            tmpi_push = OptBrNotZero(cc, tmpi)
        elif code == IC_NOP1:
            if tmpi.ic_flags & ICF_PUSH_RES:
                tmpi1 = tmpi
                while True:
                    tmpi1 = tmpi1.last
                    if tmpi1.ic_code != IC_NOP1:
                        break
                tmpi1.ic_flags |= ICF_PUSH_RES
                tmpi.ic_flags &= ~ICF_PUSH_RES
        elif code == IC_NOP2:
            ps.ptr += tmpi.ic_data << 1
        elif code == IC_LABEL:
            lb = OptLabelFwd(tmpi.ic_data)
            lb1 = tmpi.ic_data
            while True:
                lb2 = lb1.fwd
                if not lb2:
                    break
                lb1.fwd = lb
                lb1 = lb2
            tmpi1 = OptLag(tmpi)
            if tmpi1:
                if tmpi1.ic_code == IC_JMP:
                    lb1 = tmpi1.ic_data
                    while lb1.fwd:
                        lb1 = lb1.fwd
                    if lb1 is lb:
                        tmpi.ic_flags |= tmpi1.ic_flags
                        OptSetNOP1(tmpi1)
                elif tmpi1.ic_code == IC_LABEL:
                    lb1 = tmpi1.ic_data
                    if not lb1.fwd:
                        lb1.fwd = lb
                    tmpi1 = OptLag(tmpi1)
                    if tmpi1:
                        if tmpi1.ic_code == IC_JMP:
                            lb1 = tmpi1.ic_data
                            while lb1.fwd:
                                lb1 = lb1.fwd
                            if lb1 is lb:
                                tmpi.ic_flags |= tmpi1.ic_flags
                                OptSetNOP1(tmpi1)
        elif code == IC_JMP:
            tmpi1 = OptLag(tmpi)
            if tmpi1:
                if tmpi1.ic_code == IC_LABEL:
                    lb = OptLabelFwd(tmpi.ic_data)
                    lb1 = OptLabelFwd(tmpi1.ic_data)
                    if lb is not lb1:
                        lb1.fwd = lb
        elif code in _NOTHING:
            pass
        else:
            PrintErr("Pass:%d Missing IC hndlr\n" % cc.pass_)
            LexExcept(cc, "Compiler Optimization Error at ")

        if ac == IS_2_ARG:
            if (tmpi_push.ic_precedence & ~ASSOC_MASK) == PREC_ASSIGN:
                OptFixSizeOf(tmpi2, tmpi_push, _cls_sub1(tmpi1.ic_class))
            else:
                OptFixSizeOf(tmpi1, tmpi_push, tmpi2.ic_class)
                OptFixSizeOf(tmpi2, tmpi_push, tmpi1.ic_class)
        if ict[tmpi_push.ic_code].res_cnt:
            PrsPush(ps, tmpi.ic_class2)
            PrsPush(ps, tmpi_push)
        if tmpi.ic_class:
            if tmpi.ic_class.raw_type == RT_F64:
                tmpi.ic_flags &= ~ICF_RES_TO_F64
            else:
                tmpi.ic_flags &= ~ICF_RES_TO_INT
            if code > IC_END_EXP:
                last_with_class = tmpi
        tmpi = tmpi.next
    if ps.ptr > 2:
        PrintErr("Pass:%d Stk:%08X\n" % (cc.pass_, ps.ptr & 0xFFFFFFFF))
        LexExcept(cc, "Compiler Optimization Error at ")
    # This is for determining type conversions for passing args to funs.
    return last_with_class


def _arith(cc, code, tmpi, tmpi1, tmpi2, tmpi_push, is_unsigned, i):
    """The MUL .. XOR_XOR cases of OptPass012's switch (without the group's
    end: code).  Returns (tmpi_push, i)."""
    if code == IC_MUL:
        i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if i:
            if i == FBO1_INT:
                tmpi.ic_data = I64(tmpi1.ic_data * tmpi2.ic_data)
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_data = _fbits(_F(tmpi1.ic_data) * _F(tmpi2.ic_data))
                tmpi.ic_code = IC_IMM_F64
        else:
            if tmpi1.ic_code == IC_IMM_I64 and cc.pass_ == 2:
                i = tmpi1.ic_data
                if i == 0:
                    pass
                elif i == 1:
                    tmpi2.ic_flags |= tmpi.ic_flags | tmpi1.ic_flags
                    tmpi2.ic_class2 = tmpi.ic_class2
                    tmpi_push = tmpi2
                    OptSetNOP1(tmpi1)
                    OptSetNOP1(tmpi)
                else:
                    if Bsf(i) == Bsr(i):
                        tmpi.ic_flags |= tmpi1.ic_flags
                        tmpi.t.arg1_class = tmpi.t.arg2_class
                        tmpi.ic_data = Bsf(i)
                        tmpi.ic_code = IC_SHL_CONST
                        OptSetNOP1(tmpi1)
            elif tmpi2.ic_code == IC_IMM_I64:
                i = tmpi2.ic_data
                if i == 0:
                    pass
                elif i == 1:
                    tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                    tmpi1.ic_class2 = tmpi.ic_class2
                    tmpi_push = tmpi1
                    OptSetNOP1(tmpi2)
                    OptSetNOP1(tmpi)
                else:
                    if Bsf(i) == Bsr(i):
                        tmpi.ic_flags |= tmpi2.ic_flags
                        tmpi.ic_data = Bsf(i)
                        tmpi.ic_code = IC_SHL_CONST
                        OptSetNOP1(tmpi2)
                    elif tmpi1.ic_code == IC_MUL and cc.pass_ == 2:
                        if tmpi1.t.arg1_tree.ic_code == IC_IMM_I64:
                            tmpi1.ic_flags |= tmpi.ic_flags
                            tmpi1.t.arg1_tree.ic_data = I64(tmpi1.t.arg1_tree.ic_data * tmpi2.ic_data)
                            tmpi1.ic_class2 = tmpi.ic_class2
                            tmpi_push = tmpi1
                            OptSetNOP1(tmpi2)
                            OptSetNOP1(tmpi)
                        elif tmpi1.t.arg2_tree.ic_code == IC_IMM_I64:
                            tmpi1.ic_flags |= tmpi.ic_flags
                            tmpi1.t.arg2_tree.ic_data = I64(tmpi1.t.arg2_tree.ic_data * tmpi2.ic_data)
                            tmpi1.ic_class2 = tmpi.ic_class2
                            tmpi_push = tmpi1
                            OptSetNOP1(tmpi2)
                            OptSetNOP1(tmpi)
            elif tmpi2.ic_code == IC_IMM_F64 and cc.pass_ == 2:
                if _F(tmpi2.ic_data) == 1.0:
                    tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                    tmpi1.ic_class2 = tmpi.ic_class2
                    tmpi_push = tmpi1
                    OptSetNOP1(tmpi2)
                    OptSetNOP1(tmpi)
                elif tmpi1.ic_code == IC_MUL:
                    if tmpi1.t.arg1_tree.ic_code == IC_IMM_F64:
                        tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                        t = tmpi1.t.arg1_tree
                        t.ic_data = _fbits(_F(t.ic_data) * _F(tmpi2.ic_data))
                        tmpi1.ic_class2 = tmpi.ic_class2
                        tmpi_push = tmpi1
                        OptSetNOP1(tmpi2)
                        OptSetNOP1(tmpi)
                    elif tmpi1.t.arg2_tree.ic_code == IC_IMM_F64:
                        tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                        t = tmpi1.t.arg2_tree
                        t.ic_data = _fbits(_F(t.ic_data) * _F(tmpi2.ic_data))
                        tmpi1.ic_class2 = tmpi.ic_class2
                        tmpi_push = tmpi1
                        OptSetNOP1(tmpi2)
                        OptSetNOP1(tmpi)
    elif code == IC_DIV:
        r = 0
        if tmpi2.ic_data or (tmpi2.ic_code != IC_IMM_I64 and tmpi2.ic_code != IC_IMM_F64):
            r = i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if r:
            if i == FBO1_INT:
                if is_unsigned.v:
                    tmpi.ic_data = I64(U64(tmpi1.ic_data) // U64(tmpi2.ic_data))
                else:
                    tmpi.ic_data = _idiv(tmpi1.ic_data, tmpi2.ic_data)
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_data = _fbits(_fdiv(_F(tmpi1.ic_data), _F(tmpi2.ic_data)))
                tmpi.ic_code = IC_IMM_F64
        else:
            if tmpi2.ic_code == IC_IMM_I64:
                i = tmpi2.ic_data
                if i:
                    if i == 1:
                        tmpi1.ic_flags |= tmpi2.ic_flags | tmpi.ic_flags
                        tmpi1.ic_class2 = tmpi.ic_class2
                        tmpi_push = tmpi1
                        OptSetNOP1(tmpi2)
                        OptSetNOP1(tmpi)
                    elif Bsf(i) == Bsr(i):
                        tmpi.ic_flags |= tmpi2.ic_flags
                        tmpi.ic_data = Bsf(i)
                        tmpi.ic_code = IC_SHR_CONST
                        OptSetNOP1(tmpi2)
    elif code == IC_MOD:
        r = 0
        if tmpi2.ic_data or (tmpi2.ic_code != IC_IMM_I64 and tmpi2.ic_code != IC_IMM_F64):
            r = i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if r:
            if i == FBO1_INT:
                if is_unsigned.v:
                    tmpi.ic_data = I64(U64(tmpi1.ic_data) % U64(tmpi2.ic_data))
                else:
                    tmpi.ic_data = _imod(tmpi1.ic_data, tmpi2.ic_data)
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_data = _fbits(_fmod(_F(tmpi1.ic_data), _F(tmpi2.ic_data)))
                tmpi.ic_code = IC_IMM_F64
        elif cc.pass_ == 2 and tmpi2.ic_code == IC_IMM_I64:
            i = tmpi2.ic_data
            if i and Bsf(i) == Bsr(i) and tmpi_push.ic_class.raw_type != RT_F64 and \
                    tmpi_push.ic_class.raw_type & RTF_UNSIGNED:   # do only unsigned
                tmpi2.ic_data = I64(i - 1)
                tmpi.ic_code = IC_AND
    elif code in (IC_AND, IC_OR, IC_XOR):
        i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if i:
            if code == IC_AND:
                tmpi.ic_data = tmpi1.ic_data & tmpi2.ic_data
            elif code == IC_OR:
                tmpi.ic_data = tmpi1.ic_data | tmpi2.ic_data
            else:
                tmpi.ic_data = tmpi1.ic_data ^ tmpi2.ic_data
            if i == FBO1_INT:
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_code = IC_IMM_F64
    elif code == IC_ADD:
        i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if i:
            if i == FBO1_INT:
                tmpi.ic_data = I64(tmpi1.ic_data + tmpi2.ic_data)
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_data = _fbits(_F(tmpi1.ic_data) + _F(tmpi2.ic_data))
                tmpi.ic_code = IC_IMM_F64
        else:
            if tmpi1.ic_code == IC_ABS_ADDR and tmpi2.ic_code == IC_IMM_I64:
                tmpi.ic_flags |= tmpi1.ic_flags | tmpi2.ic_flags
                tmpi.ic_data = I64(tmpi1.ic_data + tmpi2.ic_data)
                tmpi.ic_code = IC_ABS_ADDR
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi2)
            elif cc.pass_ == 2:
                tmpi_push = _add_pass2(tmpi, tmpi1, tmpi2, tmpi_push)
    elif code == IC_SUB:
        i = OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned)
        if i:
            if i == FBO1_INT:
                tmpi.ic_data = I64(tmpi1.ic_data - tmpi2.ic_data)
                tmpi.ic_code = IC_IMM_I64
            else:
                tmpi.ic_data = _fbits(_F(tmpi1.ic_data) - _F(tmpi2.ic_data))
                tmpi.ic_code = IC_IMM_F64
        else:
            if cc.pass_ == 2:
                tmpi_push = _sub_pass2(tmpi, tmpi1, tmpi2, tmpi_push)
    elif code == IC_AND_AND:
        if OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned):
            tmpi.ic_data = 1 if (tmpi1.ic_data and tmpi2.ic_data) else 0
            tmpi.ic_code = IC_IMM_I64
        tmpi.ic_class = cmp.internal_types[RT_I64]
    elif code == IC_OR_OR:
        if OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned):
            tmpi.ic_data = 1 if (tmpi1.ic_data or tmpi2.ic_data) else 0
            tmpi.ic_code = IC_IMM_I64
        tmpi.ic_class = cmp.internal_types[RT_I64]
    elif code == IC_XOR_XOR:
        if OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned):
            tmpi.ic_data = 1 if (bool(tmpi1.ic_data) != bool(tmpi2.ic_data)) else 0
            tmpi.ic_code = IC_IMM_I64
        tmpi.ic_class = cmp.internal_types[RT_I64]
    return tmpi_push, i


def _add_pass2(tmpi, tmpi1, tmpi2, tmpi_push):
    """IC_ADD, pass 2, not constant: drop +0 and merge constants into a
    neighbouring ADD/SUB."""
    if tmpi1.ic_code == IC_IMM_I64:
        if not tmpi1.ic_data:
            tmpi2.ic_flags |= tmpi1.ic_flags | tmpi.ic_flags
            tmpi2.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi2
            OptSetNOP1(tmpi1)
            OptSetNOP1(tmpi)
        elif tmpi2.ic_code == IC_ADD or tmpi2.ic_code == IC_SUB:
            if tmpi2.t.arg1_tree.ic_code == IC_IMM_I64:
                tmpi2.ic_flags |= tmpi.ic_flags
                t = tmpi2.t.arg1_tree
                t.ic_data = I64(t.ic_data + tmpi1.ic_data)
                tmpi2.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi2
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi)
            elif tmpi2.t.arg2_tree.ic_code == IC_IMM_I64:
                tmpi2.ic_flags |= tmpi.ic_flags
                t = tmpi2.t.arg2_tree
                if tmpi2.ic_code == IC_ADD:
                    t.ic_data = I64(t.ic_data + tmpi1.ic_data)
                else:
                    t.ic_data = I64(t.ic_data - tmpi1.ic_data)
                tmpi2.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi2
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi)
    elif tmpi2.ic_code == IC_IMM_I64:
        if not tmpi2.ic_data:
            tmpi1.ic_flags |= tmpi2.ic_flags | tmpi.ic_flags
            tmpi1.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi1
            OptSetNOP1(tmpi2)
            OptSetNOP1(tmpi)
        elif tmpi1.ic_code == IC_ADD or tmpi1.ic_code == IC_SUB:
            if tmpi1.t.arg1_tree.ic_code == IC_IMM_I64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg1_tree
                t.ic_data = I64(t.ic_data + tmpi2.ic_data)
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
            elif tmpi1.t.arg2_tree.ic_code == IC_IMM_I64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg2_tree
                if tmpi1.ic_code == IC_ADD:
                    t.ic_data = I64(t.ic_data + tmpi2.ic_data)
                else:
                    t.ic_data = I64(t.ic_data - tmpi2.ic_data)
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
    elif tmpi1.ic_code == IC_IMM_F64:
        if not tmpi1.ic_data:
            tmpi2.ic_flags |= tmpi1.ic_flags | tmpi.ic_flags
            tmpi2.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi2
            OptSetNOP1(tmpi1)
            OptSetNOP1(tmpi)
        elif tmpi2.ic_code == IC_ADD or tmpi2.ic_code == IC_SUB:
            if tmpi2.t.arg1_tree.ic_code == IC_IMM_F64:
                tmpi2.ic_flags |= tmpi.ic_flags
                t = tmpi2.t.arg1_tree
                t.ic_data = _fbits(_F(t.ic_data) + _F(tmpi1.ic_data))
                tmpi2.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi2
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi)
            elif tmpi2.t.arg2_tree.ic_code == IC_IMM_F64:
                tmpi2.ic_flags |= tmpi.ic_flags
                t = tmpi2.t.arg2_tree
                if tmpi2.ic_code == IC_ADD:
                    t.ic_data = _fbits(_F(t.ic_data) + _F(tmpi1.ic_data))
                else:
                    t.ic_data = _fbits(_F(t.ic_data) - _F(tmpi1.ic_data))
                tmpi2.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi2
                OptSetNOP1(tmpi1)
                OptSetNOP1(tmpi)
    elif tmpi2.ic_code == IC_IMM_F64:
        if not tmpi2.ic_data:
            tmpi1.ic_flags |= tmpi2.ic_flags | tmpi.ic_flags
            tmpi1.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi1
            OptSetNOP1(tmpi2)
            OptSetNOP1(tmpi)
        elif tmpi1.ic_code == IC_ADD or tmpi1.ic_code == IC_SUB:
            if tmpi1.t.arg1_tree.ic_code == IC_IMM_F64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg1_tree
                t.ic_data = _fbits(_F(t.ic_data) + _F(tmpi2.ic_data))
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
            elif tmpi1.t.arg2_tree.ic_code == IC_IMM_F64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg2_tree
                if tmpi1.ic_code == IC_ADD:
                    t.ic_data = _fbits(_F(t.ic_data) + _F(tmpi2.ic_data))
                else:
                    t.ic_data = _fbits(_F(t.ic_data) - _F(tmpi2.ic_data))
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
    return tmpi_push


def _sub_pass2(tmpi, tmpi1, tmpi2, tmpi_push):
    """IC_SUB, pass 2, not constant: drop -0 and merge constants."""
    if tmpi2.ic_code == IC_IMM_I64:
        if not tmpi2.ic_data:
            tmpi1.ic_flags |= tmpi2.ic_flags | tmpi.ic_flags
            tmpi1.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi1
            OptSetNOP1(tmpi2)
            OptSetNOP1(tmpi)
        elif tmpi1.ic_code == IC_ADD or tmpi1.ic_code == IC_SUB:
            if tmpi1.t.arg1_tree.ic_code == IC_IMM_I64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg1_tree
                t.ic_data = I64(t.ic_data - tmpi2.ic_data)
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
            elif tmpi1.t.arg2_tree.ic_code == IC_IMM_I64:
                tmpi1.ic_flags |= tmpi.ic_flags
                t = tmpi1.t.arg2_tree
                if tmpi1.ic_code == IC_ADD:
                    t.ic_data = I64(t.ic_data - tmpi2.ic_data)
                else:
                    t.ic_data = I64(t.ic_data + tmpi2.ic_data)
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
    elif tmpi2.ic_code == IC_IMM_F64:
        if not tmpi2.ic_data:
            tmpi1.ic_flags |= tmpi2.ic_flags | tmpi.ic_flags
            tmpi1.ic_class2 = tmpi.ic_class2
            tmpi_push = tmpi1
            OptSetNOP1(tmpi2)
            OptSetNOP1(tmpi)
        elif tmpi1.ic_code == IC_ADD or tmpi1.ic_code == IC_SUB:
            if tmpi1.t.arg1_tree.ic_code == IC_IMM_F64:
                tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                t = tmpi1.t.arg1_tree
                t.ic_data = _fbits(_F(t.ic_data) - _F(tmpi2.ic_data))
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
            elif tmpi1.t.arg2_tree.ic_code == IC_IMM_F64:
                tmpi1.ic_flags |= tmpi.ic_flags | tmpi2.ic_flags
                t = tmpi1.t.arg2_tree
                if tmpi1.ic_code == IC_ADD:
                    t.ic_data = _fbits(_F(t.ic_data) - _F(tmpi2.ic_data))
                else:
                    t.ic_data = _fbits(_F(t.ic_data) + _F(tmpi2.ic_data))
                tmpi1.ic_class2 = tmpi.ic_class2
                tmpi_push = tmpi1
                OptSetNOP1(tmpi2)
                OptSetNOP1(tmpi)
    return tmpi_push
