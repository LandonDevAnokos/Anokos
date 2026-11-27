"""Optimizer pass 6: port of src/Compiler/OptPass6.TC.

Decides which stack temporaries can live in a register (R9, REGG_STK_TMP),
passes results between neighbouring codes in RAX/R8, works out the
registers each call clobbers, and folds add-constant plus deref into a
displacement (OptIC6).
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit

assert REGG_STK_TMP == 1 << 9


def OptIC6(tmpi):
    """OptIC6 (OptPass6.TC)."""
    if tmpi.ic_code < IC_IMM_I64:
        return False
    tmpil1 = OptLag1(tmpi)
    if not tmpil1:
        return False
    if (tmpil1.ic_code == IC_ADD_CONST and tmpi.ic_code == IC_DEREF and
            tmpi.ic_flags & ICF_ARG1_WAS_STK and tmpi.arg1.type & MDF_REG and
            tmpil1.res.type & MDF_REG and I32_MIN <= tmpil1.ic_data <= I32_MAX and
            not Bt(cmp.non_ptr_vars_mask, tmpil1.arg1.reg)):
        if tmpil1.arg1.type & MDF_REG:
            tmpi.ic_flags = (tmpi.ic_flags & ~ICF_ARG1_WAS_STK) | tmpil1.ic_flags
            tmpi.ic_code = IC_MOV
            tmpi.arg1.type = MDF_DISP + tmpi.arg1_type_pointed_to
            tmpi.arg1.reg = tmpil1.arg1.reg
            tmpi.arg1.disp = tmpil1.ic_data
            OptSetNOP2(tmpil1, -1)
        else:
            tmpil1.ic_code = IC_MOV
            tmpi.ic_code = IC_MOV
            tmpi.arg1.type = MDF_DISP + tmpi.arg1_type_pointed_to
            tmpi.arg1.disp = tmpil1.ic_data
        return True
    return False


def OptPass6Lag(cc, ps, tmpi, _stk_ptr, reg_stk_size, _clobbered_reg_mask):
    """OptPass6Lag (OptPass6.TC): place one code's stack operands.
    `_stk_ptr` and `_clobbered_reg_mask` are Refs."""
    stk_ptr = _stk_ptr.v
    clobbered_reg_mask = _clobbered_reg_mask.v
    code = tmpi.ic_code
    if code == IC_CALL_START:
        if reg_stk_size == 1 and stk_ptr > 0:
            clobbered_stk_tmp_mask = REGG_STK_TMP
        else:
            clobbered_stk_tmp_mask = 0
        tmpf = tmpi.ic_data
        if tmpf and not isinstance(tmpf, int):
            if Bt(tmpf.flags, Ff_INTERNAL):
                clobbered_stk_tmp_mask = 0
            else:
                clobbered_stk_tmp_mask &= tmpf.clobbered_reg_mask
                clobbered_reg_mask |= tmpf.clobbered_reg_mask
        tmpi.ic_data = clobbered_stk_tmp_mask
        PrsPush(ps, stk_ptr)
        PrsPush(ps, clobbered_stk_tmp_mask)
    elif code == IC_CALL_END:
        tmpi.ic_data = PrsPop(ps)
        stk_ptr = PrsPop(ps)
    elif code == IC_CALL_END2:
        ps.ptr -= 1
        stk_ptr = PrsPop(ps)
    if cinit.intermediate_code_table[code].arg_cnt == IS_V_ARG:
        stk_ptr -= tmpi.ic_data >> 3
    if tmpi.arg2.type & MDF_STK:
        stk_ptr -= 1
        if stk_ptr < reg_stk_size:
            tmpi.arg2.type = MDF_REG + (tmpi.arg2.type & 0xFF)
            tmpi.arg2.reg = Bsf(REGG_STK_TMP)
            tmpi.arg2.disp = 0
    if tmpi.arg1.type & MDF_STK:
        stk_ptr -= 1
        if stk_ptr < reg_stk_size:
            tmpi.arg1.type = MDF_REG + (tmpi.arg1.type & 0xFF)
            tmpi.arg1.reg = Bsf(REGG_STK_TMP)
            tmpi.arg1.disp = 0
    if tmpi.res.type & MDF_STK and not (tmpi.ic_flags & ICF_PUSH_RES):
        stk_ptr += 1
        if stk_ptr <= reg_stk_size:
            tmpi.res.type = MDF_REG + (tmpi.res.type & 0xFF)
            tmpi.res.reg = Bsf(REGG_STK_TMP)
            clobbered_reg_mask |= REGG_STK_TMP
            tmpi.res.disp = 0
    while OptIC6(tmpi):
        pass
    if (tmpi.res.type & 0xFF) != RT_F64 and not (tmpi.ic_flags & ICF_USE_F64):
        tmpi.ic_flags |= ICF_USE_INT
    _stk_ptr.v = stk_ptr
    _clobbered_reg_mask.v = clobbered_reg_mask


def OptPass6(cc):
    """OptPass6 (OptPass6.TC)."""
    ict = cinit.intermediate_code_table
    stk_ptr = Ref(0)
    clobbered_reg_mask = Ref(REGG_CLOBBERED)
    ps = cc.ps
    ps.ptr = 0
    ps.ptr2 = 0
    if Bt(cc.opts, OPTf_NO_REG_VAR) or cc.flags & CCF_NO_REG_OPT:
        reg_stk_size = 0
    else:
        reg_stk_size = 1
    tmpi = cc.coc.coc_head.next
    old_tmpil2 = None
    tmpil1 = tmpil2 = cmp.ic_nop
    while tmpi.ic_code:
        if tmpi.ic_code > IC_NOP2:
            if tmpil1.ic_code > IC_NOP2:
                tmpil2 = tmpil1
            tmpil1 = tmpi
            if tmpi.arg2.type & MDF_STK:
                if tmpil2.res.type & MDF_STK and not (tmpil2.ic_flags & ICF_PUSH_RES):
                    if (tmpi.ic_code == IC_ASSIGN and tmpi.ic_flags & ICF_BY_VAL and
                            tmpi.ic_flags & ICF_RES_NOT_USED and
                            tmpil2.ic_code != IC_CALL_END and
                            tmpil2.ic_code != IC_CALL_END2 and
                            tmpil2.ic_code != IC_SET_RAX and
                            not (tmpi.ic_flags & (ICF_ARG2_TO_F64 | ICF_ARG2_TO_INT)) and
                            not (tmpil2.ic_flags & (ICF_RES_TO_F64 | ICF_RES_TO_INT))):
                        tmpil2.res.type = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
                        tmpil2.res.reg = tmpi.arg1.reg
                        tmpil2.res.disp = tmpi.arg1.disp
                        tmpil2.ic_flags = (tmpil2.ic_flags & ~(ICF_RES_NOT_USED | ICF_RES_WAS_STK)) | \
                            (tmpi.ic_flags & ~(ICF_BY_VAL | ICF_ARG1_WAS_STK | ICF_ARG2_WAS_STK))
                        old_tmpil2 = None
                        OptSetNOP1(tmpi)
                    else:
                        tmpi.arg2.type = MDF_REG + (tmpi.arg2.type & 0xFF)
                        tmpi.arg2.reg = REG_RAX
                        tmpi.arg2.disp = 0
                        tmpil2.res.type = MDF_REG + (tmpil2.res.type & 0xFF)
                        tmpil2.res.reg = REG_RAX
                        tmpil2.res.disp = 0
            elif tmpi.arg1.type & MDF_STK and tmpil2.res.type & MDF_STK and \
                    not (tmpil2.ic_flags & ICF_PUSH_RES):
                tmpi.arg1.type = MDF_REG + (tmpi.arg1.type & 0xFF)
                tmpi.arg1.disp = 0
                tmpil2.res.type = MDF_REG + (tmpil2.res.type & 0xFF)
                tmpil2.res.disp = 0
                if ict[tmpi.ic_code].arg_cnt == IS_2_ARG:
                    tmpi.arg1.reg = REG_R8
                    tmpil2.res.reg = REG_R8
                else:
                    tmpi.arg1.reg = REG_RAX
                    tmpil2.res.reg = REG_RAX
            # (sic) OptPass6.TC has `tmpi->res.type==MDF_STK+...;` here, a
            # comparison with no effect, for ICF_PUSH_RES codes.
            if old_tmpil2 is not tmpil2:
                if tmpil2.ic_code > IC_NOP2:
                    OptPass6Lag(cc, ps, tmpil2, stk_ptr, reg_stk_size, clobbered_reg_mask)
                old_tmpil2 = tmpil2
        tmpi_next = tmpi.next
        if tmpi.ic_code <= IC_NOP2:
            OptFree(tmpi)
        tmpi = tmpi_next
    if ps.ptr > 2:
        PrintErr("Pass:%d Stk:%08X\n" % (cc.pass_, ps.ptr & 0xFFFFFFFF))
        LexExcept(cc, "Compiler Optimization Error at ")
    fun = cc.htc.fun
    if fun:
        fun.used_reg_mask &= ~REGG_STK_TMP
        fun.used_reg_mask |= clobbered_reg_mask.v
        fun.clobbered_reg_mask = clobbered_reg_mask.v
