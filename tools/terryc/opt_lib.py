"""Optimizer helpers: port of src/Compiler/OptLib.TC.

Label/class forwarding, NOP marking, the OptLag/OptLead walkers, constant
folding setup for binary/unary ops (OptFixupBinaryOp1/2, OptFixupUnaryOp),
branch fusing (OptBrZero/OptBrNotZero), sizeof fixups, raw-type helpers,
float push/pop hints and the member-variable scoring record used by
OptPass3.

Out-parameters (`Bool *is_unsigned`, `CIntermediateCode **tmpi1`) are Refs.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from cinit import intermediate_code_table


def OptLabelFwd(lb):
    """OptLabelFwd: follow ->fwd links of a label."""
    while True:
        lb1 = lb.fwd
        if not lb1:
            return lb
        lb = lb1


def OptClassFwd(tmpc):
    """OptClassFwd: class forwarding for unions and subclasses."""
    while True:
        tmpc1 = tmpc.fwd_class
        if not tmpc1:
            return tmpc
        tmpc = tmpc1


def OptSetNOP1(tmpi):
    tmpi.ic_code = IC_NOP1
    tmpi.ic_flags = 0
    tmpi.arg1.type = MDF_NULL + (tmpi.arg1.type & 0xFF)
    tmpi.res.type = MDF_NULL + (tmpi.res.type & 0xFF)


def OptSetNOP2(tmpi, stk_delta=1):
    tmpi.ic_code = IC_NOP2
    tmpi.ic_data = stk_delta
    tmpi.arg1.type = MDF_NULL + (tmpi.arg1.type & 0xFF)
    tmpi.res.type = MDF_NULL + (tmpi.res.type & 0xFF)


def OptFree(tmpi):
    """OptFree: unlink (the entry may still be reached through tree links)."""
    QueRem(tmpi)
    return None


def OptLag(tmpi):
    while True:
        if not tmpi.ic_code:
            return None
        tmpi = tmpi.last
        if not (tmpi.ic_code <= IC_END_EXP):
            return tmpi


def OptLag1(tmpi):
    while True:
        if not tmpi.ic_code:
            return None
        tmpi = tmpi.last
        if not (tmpi.ic_code == IC_NOP1 or tmpi.ic_code == IC_NOP2):
            return tmpi


def OptLag2(tmpi):
    while True:
        if not tmpi.ic_code:
            return None
        tmpi = tmpi.last
        if not (tmpi.ic_code < IC_END_EXP):
            return tmpi


def OptLead1(tmpi):
    while True:
        tmpi = tmpi.next
        if not tmpi.ic_code:
            return None
        if not (tmpi.ic_code == IC_NOP1 or tmpi.ic_code == IC_NOP2):
            return tmpi


def CmpOffset2Reg(offset, reg_offsets):
    for i in range(REG_REGS_NUM):
        if offset == reg_offsets[i].offset:
            return i
    return -1


FBO1_NOT_CONST = 0
FBO1_INT = 1
FBO1_F64 = 2


def _imm_to_f64(tmpi1):
    """`tmpi1->ic_data(F64)=tmpi1->ic_data;` and the class/code change."""
    tmpi1.ic_data = f2i(float(tmpi1.ic_data))
    tmpi1.ic_class = cmp.internal_types[RT_F64]
    tmpi1.ic_code = IC_IMM_F64
    tmpi1.ic_flags &= ~ICF_RES_TO_F64


def OptFixupBinaryOp1(tmpi, tmpi1, tmpi2, is_unsigned):
    """OptFixupBinaryOp1 (OptLib.TC): result class of a binary op, int/F64
    conversion flags, and whether both args are constants.  `is_unsigned`
    is a Ref.  Returns FBO1_NOT_CONST/FBO1_INT/FBO1_F64."""
    if tmpi1.ic_flags & ICF_RES_TO_INT:
        tmpc1 = cmp.internal_types[RT_I64]
    elif tmpi1.ic_flags & ICF_RES_TO_F64:
        tmpc1 = cmp.internal_types[RT_F64]
    else:
        tmpc1 = OptClassFwd(tmpi1.ic_class)

    if tmpi2.ic_flags & ICF_RES_TO_INT:
        tmpc2 = cmp.internal_types[RT_I64]
    elif tmpi2.ic_flags & ICF_RES_TO_F64:
        tmpc2 = cmp.internal_types[RT_F64]
    else:
        tmpc2 = OptClassFwd(tmpi2.ic_class)

    if tmpc1.raw_type > tmpc2.raw_type:
        tmpc = tmpi.ic_class = tmpc1
    else:
        tmpc = tmpi.ic_class = tmpc2

    if tmpc.raw_type == RT_F64:
        if tmpi1.ic_code == IC_IMM_I64:
            _imm_to_f64(tmpi1)
        elif tmpc1.raw_type != RT_F64:
            tmpi1.ic_flags |= ICF_RES_TO_F64
        if tmpi2.ic_code == IC_IMM_I64:
            _imm_to_f64(tmpi2)
        elif tmpc2.raw_type != RT_F64:
            tmpi2.ic_flags |= ICF_RES_TO_F64
        tmpii = None
        if IC_LESS <= tmpi.ic_code <= IC_GREATER_EQU:
            tmpii = OptLead1(tmpi)
        if IC_LESS <= tmpi.ic_code <= IC_GREATER_EQU and tmpii and \
                tmpii.ic_code != IC_PUSH_CMP and tmpii.ic_code != IC_AND_AND:
            # We are looking for float comparisons to zero to convert to int.
            here1 = False
            if tmpi1.ic_code == IC_IMM_F64 and not tmpi1.ic_data and \
                    tmpi2.ic_code == IC_DEREF and tmpc2 is cmp.internal_types[RT_F64]:
                # TerryC has `tmpi1->ic_code==IC_IMM_I64;` here: a comparison
                # with no effect (the code stays IC_IMM_F64).  Kept as is.
                here1 = True
            elif tmpi2.ic_code == IC_IMM_F64 and not tmpi2.ic_data and \
                    tmpi1.ic_code == IC_DEREF and tmpc1 is cmp.internal_types[RT_F64]:
                # Same no-op `tmpi2->ic_code==IC_IMM_I64;` in TerryC.
                here1 = True
            if here1:
                # fb_here1:
                tmpi1.ic_flags &= ~ICF_RES_TO_F64
                tmpi.ic_class = tmpi1.ic_class = tmpi2.ic_class = cmp.internal_types[RT_I64]
                is_unsigned.v = False
                return FBO1_NOT_CONST
        # fb_here2:
        if tmpi1.ic_code == IC_IMM_F64 and tmpi2.ic_code == IC_IMM_F64 and \
                not (tmpi.ic_flags & (ICF_PUSH_CMP | ICF_POP_CMP)):
            tmpi.ic_flags |= tmpi1.ic_flags | tmpi2.ic_flags
            OptSetNOP1(tmpi1)
            OptSetNOP1(tmpi2)
            return FBO1_F64
        return FBO1_NOT_CONST
    is_unsigned.v = bool(tmpc1.raw_type & RTF_UNSIGNED or tmpc2.raw_type & RTF_UNSIGNED)
    if tmpi1.ic_code == IC_IMM_I64 and tmpi2.ic_code == IC_IMM_I64 and \
            not (tmpi.ic_flags & (ICF_PUSH_CMP | ICF_POP_CMP)):
        tmpi.ic_flags |= tmpi1.ic_flags | tmpi2.ic_flags
        OptSetNOP1(tmpi1)
        OptSetNOP1(tmpi2)
        return FBO1_INT
    return FBO1_NOT_CONST


def OptFixupBinaryOp2(tmpi1, tmpi2):
    """OptFixupBinaryOp2: put an int constant arg first.  tmpi1/tmpi2 are
    Refs to CIntermediateCode."""
    tmpii1 = tmpi1.v
    tmpii2 = tmpi2.v
    if tmpii1.ic_code == IC_IMM_I64 and not (tmpii1.ic_flags & ICF_RES_TO_F64):
        return True
    if tmpii2.ic_code == IC_IMM_I64 and not (tmpii2.ic_flags & ICF_RES_TO_F64):
        tmpi1.v = tmpii2
        tmpi2.v = tmpii1
        return True
    return False


def OptFixupUnaryOp(tmpi, tmpi1, is_unsigned):
    """OptFixupUnaryOp (OptLib.TC).  `is_unsigned` is a Ref."""
    tmpc1 = OptClassFwd(tmpi1.ic_class)
    tmpi.ic_class = tmpc1
    tmpc = tmpi.ic_class
    if tmpc.raw_type == RT_F64:
        if tmpi1.ic_code == IC_IMM_I64:
            _imm_to_f64(tmpi1)
        elif tmpc1.raw_type != RT_F64:
            tmpi1.ic_flags |= ICF_RES_TO_F64
        if tmpi1.ic_code == IC_IMM_F64:
            tmpi.ic_flags |= tmpi1.ic_flags
            OptSetNOP1(tmpi1)
            return FBO1_F64
        return FBO1_NOT_CONST
    is_unsigned.v = bool(tmpc1.raw_type & RTF_UNSIGNED)
    if tmpi1.ic_code == IC_IMM_I64:
        tmpi.ic_flags |= tmpi1.ic_flags
        OptSetNOP1(tmpi1)
        return FBO1_INT
    return FBO1_NOT_CONST


# IC_CARRY/BT/BTS... -> branch codes, for OptBrZero (not) and OptBrNotZero.
_BR_NOT_OF = {IC_CARRY: IC_BR_NOT_CARRY, IC_BT: IC_BR_NOT_BT,
              IC_LBTS: IC_BR_NOT_BTS, IC_BTS: IC_BR_NOT_BTS,
              IC_LBTR: IC_BR_NOT_BTR, IC_BTR: IC_BR_NOT_BTR,
              IC_LBTC: IC_BR_NOT_BTC, IC_BTC: IC_BR_NOT_BTC}
_BR_OF = {IC_CARRY: IC_BR_CARRY, IC_BT: IC_BR_BT,
          IC_LBTS: IC_BR_BTS, IC_BTS: IC_BR_BTS,
          IC_LBTR: IC_BR_BTR, IC_BTR: IC_BR_BTR,
          IC_LBTC: IC_BR_BTC, IC_BTC: IC_BR_BTC}
_LOCKED = (IC_LBTS, IC_LBTR, IC_LBTC)


def _br_fuse_tail(cc, tmpi, tmpii):
    """Common tail of OptBrZero/OptBrNotZero after the code was changed:
    take over tmpii's args and handle chained compares (ICF_PUSH_CMP)."""
    tmpi.ic_class = tmpii.ic_class
    tmpi.ic_flags |= tmpii.ic_flags
    tmpi.t.arg1_class = tmpii.t.arg1_class
    tmpi.t.arg2_class = tmpii.t.arg2_class
    tmpi.t.arg1_tree = tmpii.t.arg1_tree
    tmpi.t.arg2_tree = tmpii.t.arg2_tree
    OptFree(tmpii)

    if tmpi.ic_flags & ICF_PUSH_CMP and IC_BR_NOT_EQU <= tmpi.ic_code <= IC_BR_LESS_EQU and \
            not (tmpi.ic_flags & ICF_USE_F64):
        tmpi.ic_code += IC_BR_EQU_EQU2 - IC_BR_EQU_EQU
        tmpi.ic_flags &= ~ICF_PUSH_CMP
        tmpii = tmpi.next   # IC_PUSH_CMP inst
        while tmpii.ic_code != IC_PUSH_CMP:
            tmpii = tmpii.next
        tmpii.t.arg1_tree = tmpi
        OptSetNOP1(tmpii)


def _br_pop_cmp(tmpi):
    if tmpi.ic_flags & ICF_POP_CMP and tmpi.t.arg1_tree.ic_code == IC_NOP1:
        tmpi.t.arg1_tree = tmpi.t.arg1_tree.t.arg1_tree
        tmpi.ic_flags &= ~ICF_POP_CMP


def OptBrZero(cc, tmpi):
    """OptBrZero (OptLib.TC): fuse an IC_BR_ZERO with the code computing
    its condition (compares, !, &&, ||, &, --, Bt()...)."""
    tmpii = OptLag(tmpi)
    c = tmpii.ic_code
    if c == IC_NOT:
        tmpi.ic_code = IC_BR_NOT_ZERO
        tmpi.ic_class = tmpii.ic_class
        tmpi.ic_flags |= tmpii.ic_flags
        tmpi.t.arg1_class = tmpii.t.arg1_class
        tmpi.t.arg1_tree = tmpii.t.arg1_tree
        OptFree(tmpii)
        return OptBrNotZero(cc, tmpi)
    elif IC_EQU_EQU <= c <= IC_LESS_EQU:
        tmpi.ic_code = ((c - IC_EQU_EQU) ^ 1) + IC_BR_EQU_EQU
    elif c == IC_OR_OR:
        tmpi.ic_code = IC_BR_OR_OR_ZERO
    elif c == IC_AND_AND:
        tmpi.ic_code = IC_BR_AND_AND_ZERO
    elif c == IC_AND:
        tmpi.ic_code = IC_BR_AND_ZERO
    elif c == IC_MM_:
        if cc.pass_ == 2 and not (tmpii.ic_flags & ICF_RES_TO_F64) and \
                tmpii.ic_class.raw_type != RT_F64:
            tmpi.ic_code = IC_BR_MM_ZERO
    elif c == IC_CALL_END:
        tmpii2 = OptLag(tmpii)
        c2 = tmpii2.ic_code
        if c2 in _BR_NOT_OF:
            if c2 in _LOCKED:
                tmpii2.ic_flags |= ICF_LOCK
            tmpii2.ic_code = _BR_NOT_OF[c2]
            tmpii2.ic_data = tmpi.ic_data
            tmpii.ic_code = IC_CALL_END2
            OptSetNOP1(tmpi)
            return tmpii
    if tmpi.ic_code != IC_BR_ZERO:
        _br_fuse_tail(cc, tmpi, tmpii)
        lb_true = tmpi.ic_data
        if tmpi.ic_code == IC_BR_AND_AND_ZERO:
            tmpii = tmpi.t.arg1_tree.next
            tmpii.ic_data = lb_true
            tmpii.t.arg1_tree = tmpi.t.arg1_tree
            tmpii.t.arg1_class = tmpi.t.arg1_class
            tmpii.ic_code = IC_BR_ZERO
            OptBrZero(cc, tmpii)
            tmpii = tmpi.t.arg2_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg2_tree
            tmpii.t.arg1_class = tmpi.t.arg2_class
            tmpii.ic_data = lb_true
            tmpii.ic_code = IC_BR_ZERO
            tmpii = OptBrZero(cc, tmpii)
            OptSetNOP1(tmpi)
        elif tmpi.ic_code == IC_BR_OR_OR_ZERO:
            lb_false = COCMiscNew(cc, CMT_LABEL)
            tmpi.ic_code = IC_LABEL
            tmpi.ic_flags = 0
            tmpi.ic_data = lb_false
            tmpii = tmpi.t.arg1_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg1_tree
            tmpii.t.arg1_class = tmpi.t.arg1_class
            tmpii.ic_data = lb_false
            tmpii.ic_code = IC_BR_NOT_ZERO
            OptBrNotZero(cc, tmpii)
            tmpii = tmpi.t.arg2_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg2_tree
            tmpii.t.arg1_class = tmpi.t.arg2_class
            tmpii.ic_data = lb_true
            tmpii.ic_code = IC_BR_ZERO
            tmpii = OptBrZero(cc, tmpii)
        else:
            tmpii = tmpi
        _br_pop_cmp(tmpi)
        return tmpii
    return tmpi


def OptBrNotZero(cc, tmpi):
    """OptBrNotZero (OptLib.TC): like OptBrZero for IC_BR_NOT_ZERO."""
    tmpii = OptLag(tmpi)
    c = tmpii.ic_code
    if c == IC_NOT:
        tmpi.ic_code = IC_BR_ZERO
        tmpi.ic_class = tmpii.ic_class
        tmpi.ic_flags |= tmpii.ic_flags
        tmpi.t.arg1_class = tmpii.t.arg1_class
        tmpi.t.arg1_tree = tmpii.t.arg1_tree
        OptFree(tmpii)
        return OptBrZero(cc, tmpi)
    elif IC_EQU_EQU <= c <= IC_LESS_EQU:
        tmpi.ic_code = c + IC_BR_EQU_EQU - IC_EQU_EQU
    elif c == IC_OR_OR:
        tmpi.ic_code = IC_BR_OR_OR_NOT_ZERO
    elif c == IC_AND_AND:
        tmpi.ic_code = IC_BR_AND_AND_NOT_ZERO
    elif c == IC_AND:
        tmpi.ic_code = IC_BR_AND_NOT_ZERO
    elif c == IC_MM_:
        if cc.pass_ == 2 and not (tmpii.ic_flags & ICF_RES_TO_F64) and \
                tmpii.ic_class.raw_type != RT_F64:
            tmpi.ic_code = IC_BR_MM_NOT_ZERO
    elif c == IC_CALL_END:
        tmpii2 = OptLag(tmpii)
        c2 = tmpii2.ic_code
        if c2 in _BR_OF:
            if c2 in _LOCKED:
                tmpii2.ic_flags |= ICF_LOCK
            tmpii2.ic_code = _BR_OF[c2]
            tmpii2.ic_data = tmpi.ic_data
            tmpii.ic_code = IC_CALL_END2
            OptSetNOP1(tmpi)
            return tmpii
    if tmpi.ic_code != IC_BR_NOT_ZERO:
        _br_fuse_tail(cc, tmpi, tmpii)
        lb_true = tmpi.ic_data
        if tmpi.ic_code == IC_BR_OR_OR_NOT_ZERO:
            tmpii = tmpi.t.arg1_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg1_tree
            tmpii.t.arg1_class = tmpi.t.arg1_class
            tmpii.ic_data = lb_true
            tmpii.ic_code = IC_BR_NOT_ZERO
            OptBrNotZero(cc, tmpii)
            tmpii = tmpi.t.arg2_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg2_tree
            tmpii.t.arg1_class = tmpi.t.arg2_class
            tmpii.ic_data = lb_true
            tmpii.ic_code = IC_BR_NOT_ZERO
            tmpii = OptBrNotZero(cc, tmpii)
            OptSetNOP1(tmpi)
        elif tmpi.ic_code == IC_BR_AND_AND_NOT_ZERO:
            lb_false = COCMiscNew(cc, CMT_LABEL)
            tmpi.ic_code = IC_LABEL
            tmpi.ic_flags = 0
            tmpi.ic_data = lb_false
            tmpii = tmpi.t.arg1_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg1_tree
            tmpii.t.arg1_class = tmpi.t.arg1_class
            tmpii.ic_data = lb_false
            tmpii.ic_code = IC_BR_ZERO
            OptBrZero(cc, tmpii)
            tmpii = tmpi.t.arg2_tree.next
            tmpii.t.arg1_tree = tmpi.t.arg2_tree
            tmpii.t.arg1_class = tmpi.t.arg2_class
            tmpii.ic_data = lb_true
            tmpii.ic_code = IC_BR_NOT_ZERO
            tmpii = OptBrNotZero(cc, tmpii)
        else:
            tmpii = tmpi
        _br_pop_cmp(tmpi)
        return tmpii
    return tmpi


def OptFixSizeOf(tmpi1, tmpi_push, tmpcc):
    """OptFixSizeOf: resolve the IC_SIZEOF placeholder of pointer
    arithmetic once the pointer's class is known."""
    if tmpi1.ic_code == IC_MUL and tmpi1.t.arg2_tree.ic_code == IC_SIZEOF:
        tmpi1.t.arg2_tree.ic_code = IC_IMM_I64
        tmpi1.t.arg2_tree.ic_class = tmpcc
        tmpi_push.ic_class = tmpcc
        here = False
        if tmpcc.ptr_stars_cnt:
            tmpcc = cls_add(tmpcc, -1)
            if tmpcc.size == 1:
                here = True
            else:
                tmpi1.t.arg2_tree.ic_data = tmpcc.size
        else:
            here = True
        if here:
            if tmpi_push is tmpi1:
                tmpi1.t.arg2_tree.ic_data = 1
            else:
                OptSetNOP1(tmpi1.t.arg2_tree)
                OptSetNOP1(tmpi1)


def CmpRawType(tmpc):
    if tmpc:
        tmpc = OptClassFwd(tmpc)
        return tmpc.raw_type
    return 0


def CmpRawTypePointed(tmpc):
    if tmpc:
        if tmpc.ptr_stars_cnt:
            tmpc = cls_add(tmpc, -1)
        tmpc = OptClassFwd(tmpc)
        return tmpc.raw_type
    return 0


def CmpMinTypePointed(tmpi, pt1):
    """CmpMinTypePointed.  (Note: as in TerryC, the store writes back pt,
    the value already there, so this has no effect.)"""
    pt = tmpi.arg1_type_pointed_to
    if pt and pt != RT_F64 and 0 < pt1 < pt:
        tmpi.arg1_type_pointed_to = pt


def CmpF1PushPop(tmpi, tmpi2):
    if intermediate_code_table[tmpi2.ic_code].fpop or tmpi2.ic_flags & ICF_RES_TO_F64:
        tmpi.ic_flags |= 1 << ICf_DONT_PUSH_FLOAT0


def CmpF2PushPop(tmpi, tmpi1, tmpi2):
    if (tmpi2.ic_code == IC_MOV or tmpi2.ic_code == IC_IMM_F64) and \
            not (tmpi2.ic_flags & ICF_RES_TO_F64) and \
            (intermediate_code_table[tmpi1.ic_code].fpop or tmpi1.ic_flags & ICF_RES_TO_F64):
        tmpi.ic_flags |= 1 << ICf_DONT_PUSH_FLOAT0
    elif (intermediate_code_table[tmpi2.ic_code].fpop or tmpi2.ic_flags & ICF_RES_TO_F64) and \
            not (tmpi1.ic_flags & ICF_RES_TO_F64):
        tmpi.ic_flags |= 1 << ICf_DONT_PUSH_FLOAT0


class COptMemberVar:
    """COptMemberVar (OptLib.TC): register-variable candidate score."""
    __slots__ = ("score", "offset_start", "offset_end", "lea_balance", "m")

    def __init__(self):
        self.score = 0
        self.offset_start = 0
        self.offset_end = 0
        self.lea_balance = 0
        self.m = None


def OptMVCompare(mv1, mv2):
    return mv2.score - mv1.score
