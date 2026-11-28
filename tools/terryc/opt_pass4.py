"""Optimizer pass 4: port of src/Compiler/OptPass4.TC.

Removes dead code after unconditional jumps, rewrites accesses to register
variables (CmpOffset2Reg), and folds patterns (add-constant into IC_LEA,
SIB addressing, RIP-relative globals, stack operands into register or
memory operands) with OptIC4.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit


def _raw(t):
    return t & 0xFF


def OptIC4(tmpi):
    """OptIC4 (OptPass4.TC): fold the previous IC into this one's operand.
    Returns TRUE if something changed (it is called until FALSE)."""
    if tmpi.ic_code < IC_IMM_I64:
        return False

    tmpil1 = tmpi
    tmpil2 = OptLag1(tmpil1)
    if not tmpil2:
        return False

    # OptLag1 can return &cc->coc.coc_head, a CIntermediateCodeBase.  TerryC
    # then reads past it (fields of CCmpCtrl and beyond), but with its
    # ic_code of 0 none of the folds below can match, so skip them.
    if isinstance(tmpil2, CIntermediateCode) and             tmpil2.res.type & MDF_STK and not (tmpil2.ic_flags & ICF_PUSH_RES):
        if tmpil1.ic_code == IC_ADD_CONST and tmpil1.arg1.type & MDF_STK:
            if (tmpil2.ic_code == IC_REG or tmpil2.ic_code == IC_MOV) and \
                    tmpil2.arg1.type & MDF_REG:
                i = tmpil1.ic_data
                if I32_MIN <= i <= I32_MAX and not Bt(cmp.non_ptr_vars_mask, tmpil2.arg1.reg):
                    tmpil1.ic_flags |= tmpil2.ic_flags & ICG_NO_CVT_MASK
                    tmpil1.ic_code = IC_LEA
                    tmpil1.arg1.type = MDF_DISP + _raw(tmpil1.arg1.type)
                    tmpil1.arg1.reg = tmpil2.arg1.reg
                    tmpil1.arg1.disp = i
                    OptFree(tmpil2)
                    return True
            elif tmpil2.ic_code == IC_SHL_CONST and tmpil2.arg1.type & MDF_REG:
                i = tmpil1.ic_data
                if I32_MIN <= i <= I32_MAX and tmpil2.arg1.reg != REG_RSP and \
                        1 <= tmpil2.ic_data <= 3:
                    tmpil1.ic_flags |= tmpil2.ic_flags & ICG_NO_CVT_MASK
                    tmpil1.ic_code = IC_LEA
                    tmpil1.arg1.type = MDF_SIB + _raw(tmpil1.arg1.type)
                    tmpil1.arg1.reg = U16((tmpil2.arg1.reg << 8) + REG_NONE)
                    if tmpil2.ic_data == 1:
                        tmpil1.arg1.reg |= 0x4000
                    elif tmpil2.ic_data == 2:
                        tmpil1.arg1.reg |= 0x8000
                    else:
                        tmpil1.arg1.reg |= 0xC000
                    tmpil1.arg1.disp = i
                    OptFree(tmpil2)
                    return True
        if tmpil2.ic_code == IC_MOV or tmpil2.ic_code == IC_REG:
            if tmpil1.arg2.type & MDF_STK:
                if tmpil2.ic_flags & ICF_RES_TO_INT:
                    if tmpil2.arg1.type & MDF_IMM:
                        tmpil2.arg1.disp = ToI64(i2f(tmpil2.arg1.disp))
                    else:
                        tmpil1.ic_flags |= ICF_ARG2_TO_INT
                elif tmpil2.ic_flags & ICF_RES_TO_F64:
                    if tmpil2.arg1.type & MDF_IMM:
                        tmpil2.arg1.disp = f2i(ToF64(tmpil2.arg1.disp))
                    else:
                        tmpil1.ic_flags |= ICF_ARG2_TO_F64
                tmpil1.arg2.type = (tmpil2.arg1.type & MDG_MASK) + \
                    MinI64(_raw(tmpil1.arg2.type),
                           MinI64(_raw(tmpil2.res.type), _raw(tmpil2.arg1.type)))
                tmpil1.arg2.reg = tmpil2.arg1.reg
                tmpil1.arg2.disp = tmpil2.arg1.disp
                tmpil1.ic_flags |= tmpil2.ic_flags & ICG_NO_CVT_MASK
                OptSetNOP2(tmpil2)
                return True
            if tmpil1.arg1.type & MDF_STK:
                if tmpil2.ic_flags & ICF_RES_TO_INT:
                    if tmpil2.arg1.type & MDF_IMM:
                        tmpil2.arg1.disp = ToI64(i2f(tmpil2.arg1.disp))
                    else:
                        tmpil1.ic_flags |= ICF_ARG1_TO_INT
                elif tmpil2.ic_flags & ICF_RES_TO_F64:
                    if tmpil2.arg1.type & MDF_IMM:
                        if tmpil2.arg1.type & RTF_UNSIGNED:
                            tmpil2.arg1.disp = f2i(ToF64(U64(tmpil2.arg1.disp)))
                        else:
                            tmpil2.arg1.disp = f2i(ToF64(tmpil2.arg1.disp))
                    else:
                        tmpil1.ic_flags |= ICF_ARG1_TO_F64
                tmpil1.arg1.type = (tmpil2.arg1.type & MDG_MASK) + \
                    MinI64(_raw(tmpil1.arg1.type),
                           MinI64(_raw(tmpil2.res.type), _raw(tmpil2.arg1.type)))
                tmpil1.arg1.reg = tmpil2.arg1.reg
                tmpil1.arg1.disp = tmpil2.arg1.disp
                tmpil1.ic_flags |= tmpil2.ic_flags & ICG_NO_CVT_MASK
                OptSetNOP2(tmpil2)
                return True
        if tmpil1.ic_code == IC_DEREF:
            if tmpil2.ic_code == IC_ADD_CONST and tmpil2.arg1.type & MDF_REG and \
                    tmpil1.arg1.type & MDF_STK:
                i = tmpil2.ic_data
                if I32_MIN <= i <= I32_MAX and not Bt(cmp.non_ptr_vars_mask, tmpil2.arg1.reg):
                    tmpil1.ic_flags |= tmpil2.ic_flags
                    tmpil1.ic_code = IC_MOV
                    tmpil1.arg1.type = MDF_DISP + tmpil1.arg1_type_pointed_to
                    tmpil1.arg1.reg = tmpil2.arg1.reg
                    tmpil1.arg1.disp = i
                    OptSetNOP2(tmpil2, -1)
                    return True
            if tmpil2.ic_code == IC_LEA and tmpil1.arg1.type & MDF_STK:
                tmpil1.ic_flags |= tmpil2.ic_flags
                tmpil1.ic_code = IC_MOV
                tmpil1.arg1.type = (tmpil2.arg1.type & MDG_MASK) + tmpil1.arg1_type_pointed_to
                tmpil1.arg1.reg = tmpil2.arg1.reg
                tmpil1.arg1.disp = tmpil2.arg1.disp
                OptFree(tmpil2)
                return True
    if tmpil1.ic_code == IC_DEREF:
        if tmpil1.arg1.type & MDF_REG:
            tmpil1.arg1.type = MDF_DISP + tmpil1.arg1_type_pointed_to
            tmpil1.arg1.disp = 0
            tmpil1.ic_code = IC_MOV
            return True
    return False


_imm_rip = True


def _rip_ok(t, imm_rip):
    """`tmpi1->ic_code==IC_ABS_ADDR || tmpi1->ic_code==IC_MOV &&
    tmpi1->arg1.type==MDF_IMM+RT_I64 && 0<=tmpi1->arg1.disp<=I32_MAX &&
    imm_rip`, then `&& !(tmpi1->ic_flags&ICF_NO_RIP)`.  `imm_rip` is false
    for AOT code: a constant address is absolute, and RIP-relative in a
    module means module-relative."""
    return (t.ic_code == IC_ABS_ADDR or
            (t.ic_code == IC_MOV and t.arg1.type == MDF_IMM + RT_I64 and
             0 <= t.arg1.disp <= I32_MAX and imm_rip)) and not (t.ic_flags & ICF_NO_RIP)


def OptPass4(cc, reg_offsets, _type):
    """OptPass4 (OptPass4.TC).  `_type` is a Ref or None."""
    global _imm_rip
    _imm_rip = not (cc.flags & CCF_AOT_COMPILE)   # TerryC: local imm_rip
    ict = cinit.intermediate_code_table
    nop = cmp.ic_nop
    dead_code = False
    tmpc1 = tmpc2 = None
    ps = cc.ps
    ps.ptr = 0
    ps.ptr2 = 0

    if _type is not None:
        _type.v = RT_I64

    tmpi = cc.coc.coc_head.next
    while True:
        code = tmpi.ic_code
        if not code:
            break
        tmpi_next = tmpi.next
        if dead_code and code != IC_LABEL:
            if code == IC_JMP or code == IC_SUB_CALL:
                lb = OptLabelFwd(tmpi.ic_data)
                if lb.use_cnt > 0:
                    lb.use_cnt -= 1
            tmpi = OptFree(tmpi)
        else:
            tmpc = tmpi.ic_class
            tmpi1 = tmpi2 = nop
            tmpil1 = OptLag2(tmpi)
            if tmpil1:
                tmpil2 = OptLag2(tmpil1)
                if tmpil2:
                    tmpil3 = OptLag2(tmpil2)
                    if not tmpil3:
                        tmpil3 = nop
                else:
                    tmpil2 = tmpil3 = nop
            else:
                tmpil1 = tmpil2 = tmpil3 = nop
            ac = ict[code].arg_cnt
            if ac == IS_V_ARG:
                ps.ptr -= tmpi.ic_data >> 3
            elif ac == IS_2_ARG or ac == IS_1_ARG:
                if ac == IS_2_ARG:
                    tmpi2 = PrsPop(ps)
                    tmpc2 = tmpi2.ic_class
                tmpi1 = PrsPop(ps)
                tmpc1 = tmpi1.ic_class

            if code == IC_IMM_I64 or code == IC_TYPE:
                tmpi.arg1.type = MDF_IMM + RT_I64
                tmpi.arg1.disp = tmpi.ic_data
                tmpi.ic_code = IC_MOV
            elif code == IC_IMM_F64:
                tmpi.arg1.type = MDF_IMM + RT_I64
                tmpi.arg1.disp = tmpi.ic_data
                tmpi.arg1_type_pointed_to = RT_F64
                tmpi.ic_code = IC_MOV
            elif code == IC_MOV:
                if tmpi.arg1.type & MDF_DISP and tmpi.arg1.reg == REG_RBP:
                    i = CmpOffset2Reg(tmpi.arg1.disp, reg_offsets)
                    if i >= 0:
                        tmpi.arg1.type = MDF_REG + _raw(tmpi.arg1.type)
                        tmpi.arg1.reg = i
                        tmpi.arg1.disp = 0
            elif code == IC_DEREF:
                if tmpi1.ic_code == IC_LEA:
                    if tmpi1.arg1.type & MDF_DISP and tmpi1.arg1.reg == REG_RBP:
                        i = CmpOffset2Reg(tmpi1.arg1.disp, reg_offsets)
                        if i >= 0:
                            tmpi.ic_flags |= tmpi1.ic_flags
                            tmpi.ic_code = IC_REG
                            tmpi.arg1.type = MDF_REG + _raw(tmpi.arg1.type)
                            tmpi.arg1.reg = i
                            tmpi.arg1.disp = 0
                            OptFree(tmpi1)
                elif _rip_ok(tmpi1, _imm_rip):
                    if tmpi1.ic_code == IC_ABS_ADDR:
                        tmpi.arg1.disp = tmpi1.ic_data
                    else:
                        tmpi.arg1.disp = tmpi1.arg1.disp
                    tmpi.ic_flags |= tmpi1.ic_flags
                    tmpi.ic_code = IC_MOV
                    tmpi.arg1.type = MDF_RIP_DISP32 + tmpi.arg1_type_pointed_to
                    tmpi.arg1.reg = REG_RIP
                    OptFree(tmpi1)
            elif code in (IC_BR_MM_ZERO, IC_BR_MM_NOT_ZERO, IC_DEREF_PP, IC_DEREF_MM,
                          IC__PP, IC__MM, IC_PP_, IC_MM_):
                # (branch ++ to zero is unlikely)
                if tmpi1.ic_code == IC_LEA:
                    lea_gone = True
                    if tmpi1.arg1.type & MDF_DISP and tmpi1.arg1.reg == REG_RBP:
                        i = CmpOffset2Reg(tmpi1.arg1.disp, reg_offsets)
                        if i >= 0:
                            lea_gone = False
                            tmpi.ic_flags |= tmpi1.ic_flags
                            tmpi.arg1.type = MDF_REG + _raw(tmpi.arg1.type)
                            tmpi.arg1.reg = i
                            tmpi.arg1.disp = 0
                            tmpi.ic_flags |= ICF_BY_VAL
                            OptSetNOP2(tmpi1)
                    if lea_gone:   # p4_lea_gone:
                        tmpi.ic_flags |= tmpi1.ic_flags
                        tmpi.arg1.type = tmpi1.arg1.type
                        tmpi.arg1.reg = tmpi1.arg1.reg
                        tmpi.arg1.disp = tmpi1.arg1.disp
                        tmpi.ic_flags |= ICF_BY_VAL
                        OptSetNOP2(tmpi1)
                elif _rip_ok(tmpi1, _imm_rip):
                    tmpi.ic_flags |= tmpi1.ic_flags
                    if tmpi1.ic_code == IC_ABS_ADDR:
                        tmpi.arg1.disp = tmpi1.ic_data
                    else:
                        tmpi.arg1.disp = tmpi1.arg1.disp
                    tmpi.arg1.type = MDF_RIP_DISP32 + tmpi.arg1_type_pointed_to
                    tmpi.arg1.reg = REG_RIP
                    tmpi.ic_flags |= ICF_BY_VAL
                    OptFree(tmpi1)
            elif code == IC_ADD:
                _p4_add(tmpi, tmpi1, tmpi2, reg_offsets)
            elif code in (IC_ASSIGN_PP, IC_ASSIGN_MM, IC_ASSIGN, IC_SHL_EQU, IC_SHR_EQU,
                          IC_MUL_EQU, IC_DIV_EQU, IC_MOD_EQU, IC_AND_EQU, IC_OR_EQU,
                          IC_XOR_EQU, IC_ADD_EQU, IC_SUB_EQU):
                if code == IC_ASSIGN_PP or code == IC_ASSIGN_MM:
                    # this val was stashed during pass012 for pointer arithmetic
                    tmpi.ic_class2 = tmpi.t.class2   # See ic_class2 in BackB.TC
                if tmpi1.ic_code == IC_LEA:
                    if tmpi1.arg1.type & (MDF_DISP | MDF_SIB):
                        tmpi2 = tmpi.next
                        if tmpi1.arg1.type & MDF_DISP and tmpi1.arg1.reg == REG_RBP:
                            i = CmpOffset2Reg(tmpi1.arg1.disp, reg_offsets)
                            if i >= 0:
                                tmpi.ic_flags |= tmpi1.ic_flags
                                tmpi.arg1.type = MDF_REG + _raw(tmpi.arg1.type)
                                tmpi.arg1.reg = i
                                tmpi.arg1.disp = 0
                                OptSetNOP2(tmpi1)
                            else:
                                tmpi.ic_flags |= tmpi1.ic_flags
                                tmpi.arg1.type = MDF_DISP + _raw(tmpi.arg1.type)
                                tmpi.arg1.reg = REG_RBP
                                tmpi.arg1.disp = tmpi1.arg1.disp
                                OptSetNOP2(tmpi1)
                        else:
                            tmpi.ic_flags |= tmpi1.ic_flags
                            tmpi.arg1.type = (tmpi1.arg1.type & MDG_MASK) + _raw(tmpi.arg1.type)
                            tmpi.arg1.reg = tmpi1.arg1.reg
                            tmpi.arg1.disp = tmpi1.arg1.disp
                            OptSetNOP2(tmpi1)
                        if tmpi.res.type & MDF_STK and tmpi2.arg2.type & MDF_STK and \
                                code != IC_ASSIGN_PP and code != IC_ASSIGN_MM:
                            tmpi.res.type = tmpi.arg1.type
                            tmpi.res.reg = tmpi.arg1.reg
                            tmpi.res.disp = tmpi.arg1.disp
                            tmpi2.arg2.type = tmpi.arg1.type
                            tmpi2.arg2.reg = tmpi.arg1.reg
                            tmpi2.arg2.disp = tmpi.arg1.disp
                        tmpi.ic_flags |= ICF_BY_VAL
                elif _rip_ok(tmpi1, _imm_rip):
                    tmpi.ic_flags |= tmpi1.ic_flags
                    if tmpi1.ic_code == IC_ABS_ADDR:
                        tmpi.arg1.disp = tmpi1.ic_data
                    else:
                        tmpi.arg1.disp = tmpi1.arg1.disp
                    tmpi.arg1.type = MDF_RIP_DISP32 + _raw(tmpi.arg1.type)
                    tmpi.arg1.reg = REG_RIP
                    tmpi.ic_flags |= ICF_BY_VAL
                    OptSetNOP2(tmpi1)
            elif code == IC_RETURN_VAL or code == IC_RETURN_VAL2:
                if not tmpi.ic_class:
                    if _type is not None:
                        tmpil1 = tmpi
                        while True:
                            tmpil1 = OptLag1(tmpil1)
                            if not tmpil1:
                                break
                            # (coc_head's "ic_class" is CCmpCtrl.pmt_line, 0)
                            if getattr(tmpil1, "ic_class", None):
                                if tmpil1.ic_flags & ICF_RES_TO_F64:
                                    _type.v = RT_F64
                                elif tmpil1.ic_flags & ICF_RES_TO_INT:
                                    _type.v = RT_I64
                                else:
                                    _type.v = tmpil1.ic_class.raw_type
                                break
                    tmpi.ic_class = cmp.internal_types[RT_I64]
                elif _type is not None:
                    _type.v = tmpi.ic_class.raw_type
            elif code == IC_NOP1:
                tmpi = OptFree(tmpi)
            elif code in (IC_BR_BT, IC_BR_BTS, IC_BR_BTR, IC_BR_BTC, IC_BR_NOT_BT,
                          IC_BR_NOT_BTS, IC_BR_NOT_BTR, IC_BR_NOT_BTC, IC_BT, IC_BTS,
                          IC_BTR, IC_BTC, IC_LBTS, IC_LBTR, IC_LBTC):
                if not (tmpi.ic_flags & ICF_BY_VAL):
                    _p4_bt(tmpi, tmpi2)
            elif IC_BR_EQU_EQU <= code <= IC_BR_LESS_EQU or \
                    IC_BR_EQU_EQU2 <= code <= IC_BR_LESS_EQU2 or \
                    code in (IC_BR_CARRY, IC_BR_NOT_CARRY, IC_BR_ZERO, IC_BR_NOT_ZERO):
                lb = tmpi.ic_data
                if tmpi.ic_flags & ICF_PUSH_CMP:
                    lb.flags |= CMF_POP_CMP
                    lb.fwd = None
            elif code == IC_LABEL:
                lb = tmpi.ic_data
                if lb.use_cnt:
                    dead_code = False
            elif code == IC_JMP or code == IC_RET:
                dead_code = True
            elif code == IC_NOP2:
                ps.ptr += tmpi.ic_data
            elif code == IC_CALL_END or code == IC_END_EXP:
                if not (tmpil1.ic_flags & ICF_PUSH_RES):
                    if tmpi.ic_flags & ICF_RES_NOT_USED:
                        tmpil1.ic_flags |= ICF_RES_NOT_USED
                        tmpil1.res.type = MDF_NULL + _raw(tmpil1.res.type)
                    elif tmpi.arg1.type & MDF_STK and tmpil1.res.type & MDF_STK:
                        tmpi.arg1.type = MDF_REG + _raw(tmpi.arg1.type)
                        tmpi.arg1.disp = 0
                        tmpil1.res.type = MDF_REG + _raw(tmpil1.res.type)
                        tmpil1.res.disp = 0
                        if ict[tmpi.ic_code].arg_cnt == IS_2_ARG:
                            tmpi.arg1.reg = REG_R8
                            tmpil1.res.reg = REG_R8
                        else:
                            tmpi.arg1.reg = REG_RAX
                            tmpil1.res.reg = REG_RAX
            elif code in _P4_NOTHING:
                pass
            else:
                PrintErr("Pass:%d Missing IC hndlr\n" % cc.pass_)
                LexExcept(cc, "Compiler Optimization Error at ")
            if tmpi:
                while OptIC4(tmpi):
                    pass
                code = tmpi.ic_code
                if ict[code].res_cnt:
                    PrsPush(ps, tmpi)
        tmpi = tmpi_next
    if ps.ptr > 2:
        PrintErr("Pass:%d Stk:%08X\n" % (cc.pass_, ps.ptr & 0xFFFFFFFF))
        LexExcept(cc, "Compiler Optimization Error at ")


def _p4_sib(tmpi, tmpi1, tmpi2):
    """p4_sib: of OptPass4's IC_ADD case."""
    tmpi.ic_flags |= (tmpi1.ic_flags | tmpi2.ic_flags) & ICG_NO_CVT_MASK
    OptSetNOP2(tmpi1)
    OptFree(tmpi2)
    tmpi.ic_code = IC_LEA
    tmpi.arg1.type = MDF_SIB + RT_I64
    tmpi.arg1_type_pointed_to = RT_I64
    tmpi.arg2.type = MDF_NULL + _raw(tmpi.arg2.type)


def _scale(tmpi, n):
    if n == 1:
        tmpi.arg1.reg |= 0x4000
    elif n == 2:
        tmpi.arg1.reg |= 0x8000
    else:
        tmpi.arg1.reg |= 0xC000


def _is_reg_i64(t):
    return (t.ic_code == IC_MOV and t.arg1.type == MDF_REG + RT_I64) or t.ic_code == IC_REG


def _p4_add(tmpi, tmpi1, tmpi2, reg_offsets):
    """The IC_ADD case of OptPass4: reg+reg, reg+reg<<n and lea+reg into
    an IC_LEA with a SIB operand."""
    if _is_reg_i64(tmpi1):
        if _is_reg_i64(tmpi2):
            if tmpi2.arg1.reg != REG_RSP:
                tmpi.arg1.disp = 0
                tmpi.arg1.reg = U16(tmpi1.arg1.reg + (tmpi2.arg1.reg << 8))
                _p4_sib(tmpi, tmpi1, tmpi2)
            elif tmpi1.arg1.reg != REG_RSP:
                tmpi.arg1.disp = 0
                tmpi.arg1.reg = U16(tmpi2.arg1.reg + (tmpi1.arg1.reg << 8))
                _p4_sib(tmpi, tmpi1, tmpi2)
        elif tmpi2.ic_code == IC_SHL_CONST and tmpi2.arg1.type == MDF_REG + RT_I64 and \
                tmpi2.ic_data <= 3:
            if tmpi2.arg1.reg != REG_RSP:
                tmpi.arg1.disp = 0
                tmpi.arg1.reg = U16(tmpi1.arg1.reg + (tmpi2.arg1.reg << 8))
                _scale(tmpi, tmpi2.ic_data)
                _p4_sib(tmpi, tmpi1, tmpi2)
    elif tmpi1.ic_code == IC_LEA and tmpi1.arg1.type & MDF_DISP:
        if tmpi1.arg1.reg == REG_RBP and CmpOffset2Reg(tmpi1.arg1.disp, reg_offsets) >= 0:
            return
        if _is_reg_i64(tmpi2):
            if tmpi2.arg1.reg != REG_RSP:
                tmpi.arg1.disp = tmpi1.arg1.disp
                tmpi.arg1.reg = U16(tmpi1.arg1.reg + (tmpi2.arg1.reg << 8))
                _p4_sib(tmpi, tmpi1, tmpi2)
            elif tmpi1.arg1.reg != REG_RSP:
                tmpi.arg1.disp = tmpi1.arg1.disp
                tmpi.arg1.reg = U16(tmpi2.arg1.reg + (tmpi1.arg1.reg << 8))
                _p4_sib(tmpi, tmpi1, tmpi2)
        elif tmpi2.ic_code == IC_SHL_CONST and tmpi2.arg1.type == MDF_REG + RT_I64 and \
                tmpi2.ic_data <= 3:
            if tmpi2.arg1.reg != REG_RSP:
                tmpi.arg1.disp = tmpi1.arg1.disp
                tmpi.arg1.reg = U16(tmpi1.arg1.reg + (tmpi2.arg1.reg << 8))
                _scale(tmpi, tmpi2.ic_data)
                _p4_sib(tmpi, tmpi1, tmpi2)


def _p4_bt(tmpi, tmpi2):
    """The BT/BTS/... case of OptPass4: a bit array operand that is the
    address of a variable or global becomes a memory operand."""
    if tmpi2.ic_code == IC_ADDR:
        if tmpi2.arg1.type & MDF_STK and tmpi2.res.type & MDF_STK:
            tmpil2 = OptLag1(tmpi2)
            if tmpil2:
                if tmpil2.ic_code == IC_LEA:
                    if tmpil2.arg1.type & (MDF_IMM | MDG_REG_DISP_SIB_RIP):
                        if tmpi2:
                            tmpi.ic_flags |= tmpi2.ic_flags
                            OptFree(tmpi2)
                        tmpi.ic_flags |= tmpil2.ic_flags | ICF_BY_VAL
                        tmpi.arg2.type = tmpil2.arg1.type
                        tmpi.arg2.reg = tmpil2.arg1.reg
                        tmpi.arg2.disp = tmpil2.arg1.disp
                        OptFree(tmpil2)
                    return   # break
                elif (tmpil2.ic_code != IC_ABS_ADDR and
                      not (tmpil2.ic_code == IC_MOV and tmpil2.arg1.type == MDF_IMM + RT_I64 and
                           0 <= tmpil2.arg1.disp <= I32_MAX and _imm_rip)) or \
                        tmpil2.ic_flags & ICF_NO_RIP:
                    tmpil2 = None
                else:
                    if tmpil2.ic_code == IC_ABS_ADDR:
                        tmpi.arg2.disp = tmpil2.ic_data
                    else:
                        tmpi.arg2.disp = tmpil2.arg1.disp
        else:
            if tmpi2.arg1.type == MDF_IMM + RT_I64 and 0 <= tmpi2.arg1.disp <= I32_MAX and \
                    _imm_rip and not (tmpi2.ic_flags & ICF_NO_RIP):
                tmpil2 = tmpi2
                tmpi2 = None
                tmpi.arg2.disp = tmpil2.arg1.disp
            else:
                tmpil2 = None
        if tmpil2:
            if tmpi2:
                tmpi.ic_flags |= tmpi2.ic_flags
                OptFree(tmpi2)
            tmpi.ic_flags |= tmpil2.ic_flags | ICF_BY_VAL
            tmpi.arg2.type = MDF_RIP_DISP32 + _raw(tmpi.arg2.type)
            tmpi.arg2.reg = REG_RIP
            OptFree(tmpil2)
    elif tmpi2.ic_code == IC_MOV and tmpi2.res.type & MDF_STK and \
            tmpi2.arg1.type == MDF_IMM + RT_I64 and 0 <= tmpi2.arg1.disp <= I32_MAX and \
            _imm_rip and not (tmpi2.ic_flags & ICF_NO_RIP):
        tmpi.arg2.disp = tmpi2.arg1.disp
        tmpi.ic_flags |= tmpi2.ic_flags | ICF_BY_VAL
        tmpi.arg2.type = MDF_RIP_DISP32 + _raw(tmpi.arg2.type)
        tmpi.arg2.reg = REG_RIP
        OptFree(tmpi2)


_P4_NOTHING = frozenset([
    IC_STR_CONST, IC_FS, IC_GS, IC_MOV_FS, IC_MOV_GS, IC_RIP, IC_RBP, IC_REG, IC_COM,
    IC_HOLYC_TYPECAST, IC_NOT, IC_UNARY_MINUS, IC_PUSH_CMP, IC_ADD_CONST, IC_SUB_CONST,
    IC_ENTER, IC_ADD_RSP, IC_ADD_RSP1, IC_CALL, IC_CALL_INDIRECT, IC_CALL_INDIRECT2,
    IC_CALL_EXTERN, IC_CALL_IMPORT, IC_PUSH, IC_POP, IC_INVLPG, IC_CLFLUSH, IC_GET_RFLAGS,
    IC_CARRY, IC_RDTSC, IC_SET_RFLAGS, IC_GET_RBP, IC_SET_RBP, IC_GET_RSP, IC_GET_RAX,
    IC_SET_RSP, IC_SET_RAX, IC_SHL_CONST, IC_LEA, IC_SHR_CONST, IC_POWER, IC_SHL, IC_SHR,
    IC_MUL, IC_DIV, IC_MOD, IC_AND, IC_OR, IC_XOR, IC_SUB,
    *range(IC_EQU_EQU, IC_LESS_EQU + 1),
    IC_AND_AND, IC_OR_OR, IC_XOR_XOR, IC_GET_LABEL, IC_ABS_ADDR, IC_HEAP_GLBL,
    IC_ADDR_IMPORT, IC_BSF, IC_BSR, IC_SIGN_I64, IC_TOUPPER, IC_TO_I64, IC_TO_F64,
    IC_TO_BOOL, IC_SQR, IC_ABS, IC_SQRT, IC_SIN, IC_COS, IC_TAN, IC_ATAN, IC_ABS_I64,
    IC_MIN_I64, IC_MAX_I64, IC_MIN_U64, IC_MAX_U64, IC_MOD_U64, IC_SQR_I64, IC_SQR_U64,
    IC_SWAP_U8, IC_SWAP_U16, IC_SWAP_U32, IC_SWAP_I64, IC_QUE_INIT, IC_QUE_INS,
    IC_QUE_INS_REV, IC_QUE_REM, IC_IN_U32, IC_IN_U16, IC_IN_U8, IC_STRLEN, IC_OUT_U32,
    IC_OUT_U16, IC_OUT_U8, IC_NOBOUND_SWITCH, IC_SWITCH, IC_END, IC_ADDR, IC_CALL_START,
    IC_LEAVE, IC_PUSH_REGS, IC_POP_REGS, IC_ASM, IC_BR_AND_NOT_ZERO, IC_BR_AND_ZERO,
    IC_SUB_CALL, IC_CALL_END2,
])
