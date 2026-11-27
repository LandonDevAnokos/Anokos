"""Optimizer pass 5: port of src/Compiler/OptPass5.TC.

Where an operand comes off the stack from a plain IC_MOV or IC_REG, fold
that operand into the consumer (the producer becomes a NOP2) and apply
int/F64 conversions to immediates at compile time.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit


def OptPass5(cc):
    """OptPass5 (OptPass5.TC)."""
    ict = cinit.intermediate_code_table
    ps = cc.ps
    ps.ptr = 0
    ps.ptr2 = 0

    tmpi = cc.coc.coc_head.next
    while True:
        code = tmpi.ic_code
        if not code:
            break
        if code > IC_NOP2:
            if ict[code].arg_cnt == IS_V_ARG:
                ps.ptr -= tmpi.ic_data >> 3
            if code == IC_PUSH_REGS:
                for i in range(REG_REGS_NUM):
                    if Bt(tmpi.ic_data, i):
                        ps.ptr += 1
            elif code == IC_POP_REGS:
                for i in range(REG_REGS_NUM):
                    if Bt(tmpi.ic_data, i):
                        ps.ptr -= 1
            if tmpi.arg2.type & MDF_STK:
                tmpi1 = PrsPop(ps)
                if tmpi1.ic_code == IC_MOV or tmpi1.ic_code == IC_REG:
                    if tmpi1.ic_flags & ICF_RES_TO_INT:
                        if tmpi1.arg1.type & MDF_IMM:
                            tmpi1.arg1.disp = ToI64(i2f(tmpi1.arg1.disp))
                        else:
                            tmpi.ic_flags |= ICF_ARG2_TO_INT
                    elif tmpi1.ic_flags & ICF_RES_TO_F64:
                        if tmpi1.arg1.type & MDF_IMM:
                            tmpi1.arg1.disp = f2i(ToF64(tmpi1.arg1.disp))
                        else:
                            tmpi.ic_flags |= ICF_ARG2_TO_F64
                    tmpi.arg2.type = (tmpi1.arg1.type & MDG_MASK) + \
                        MinI64(tmpi.arg2.type & 0xFF,
                               MinI64(tmpi1.res.type & 0xFF, tmpi1.arg1.type & 0xFF))
                    tmpi.arg2.reg = tmpi1.arg1.reg
                    tmpi.arg2.disp = tmpi1.arg1.disp
                    tmpi.ic_flags |= tmpi1.ic_flags & ICG_NO_CVT_MASK
                    OptSetNOP2(tmpi1)

            if tmpi.arg1.type & MDF_STK:
                tmpi1 = PrsPop(ps)
                if tmpi1.ic_code == IC_MOV or tmpi1.ic_code == IC_REG:
                    if tmpi1.ic_flags & ICF_RES_TO_INT:
                        if tmpi1.arg1.type & MDF_IMM:
                            tmpi1.arg1.disp = ToI64(i2f(tmpi1.arg1.disp))
                        else:
                            tmpi.ic_flags |= ICF_ARG1_TO_INT
                    elif tmpi1.ic_flags & ICF_RES_TO_F64:
                        if tmpi1.arg1.type & MDF_IMM:
                            if tmpi1.arg1.type & RTF_UNSIGNED:
                                tmpi1.arg1.disp = f2i(ToF64(U64(tmpi1.arg1.disp)))
                            else:
                                tmpi1.arg1.disp = f2i(ToF64(tmpi1.arg1.disp))
                        else:
                            tmpi.ic_flags |= ICF_ARG1_TO_F64
                    tmpi.arg1.type = (tmpi1.arg1.type & MDG_MASK) + \
                        MinI64(tmpi.arg1.type & 0xFF,
                               MinI64(tmpi1.res.type & 0xFF, tmpi1.arg1.type & 0xFF))
                    CmpMinTypePointed(tmpi, tmpi1.arg1_type_pointed_to)
                    tmpi.arg1.reg = tmpi1.arg1.reg
                    tmpi.arg1.disp = tmpi1.arg1.disp
                    tmpi.ic_flags |= tmpi1.ic_flags & ICG_NO_CVT_MASK
                    OptSetNOP2(tmpi1)
            if tmpi.res.type & MDF_STK and not (tmpi.ic_flags & ICF_RES_NOT_USED):
                PrsPush(ps, tmpi)
        tmpi = tmpi.next
    if ps.ptr > 2:
        PrintErr("Pass:%d Stk:%08X\n" % (cc.pass_, ps.ptr & 0xFFFFFFFF))
        LexExcept(cc, "Compiler Optimization Error at ")
