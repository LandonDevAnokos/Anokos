"""x87 floating point code generation, part B: port of src/Compiler/BackFB.TC.

ICFOpEqu (F64 op-assign), ICFCmpAndBranch (F64 compare-and-branch), and the
small ICFAdd/ICFSub/ICFMul/ICFDiv/ICFPreIncDec/ICFPostIncDec/ICFTemplateFun
dispatchers.  Shares helpers and SLASH_OP_ constants with back_fa.py.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from back_fa import (CN_INST, SLASH_OP_FLD, SLASH_OP_FSTP, SLASH_OP_FSUBR, SLASH_OP_FDIVR,
                     SLASH_OP_FADD, SLASH_OP_FSUB, SLASH_OP_FMUL, SLASH_OP_FDIV,
                     _RSP_SIB, _bufaddr, _f64)


def ICFOpEqu(cc, tmpi, op, buf2, rip):
    """ICFOpEqu (BackFB.TC): F64 +=, -=, *=, /= (also on int targets)."""
    arg1 = tmpi.arg1
    arg2 = tmpi.arg2
    rsp_size = 0
    builtin2 = 0
    t1 = r1 = d1 = t2 = r2 = d2 = 0
    if cc.flags & CCF_AOT_COMPILE:
        buf2 = cc.aotc.rip
    buf2 = _bufaddr(buf2)

    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if dont_pop_float:
        throw(EXCEPT_COMPILER)

    ptd = tmpi.arg1_type_pointed_to
    a1m = (arg1.type & MDG_MASK) + ptd
    if tmpi.ic_flags & ICF_BY_VAL:
        p1_mem = False
        if dont_push_float:
            if ptd != RT_F64:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, a1m, arg1.reg, arg1.disp, rip)
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, False, rip)
                ICPush(tmpi, MDF_REG + RT_I64, REG_RAX, 0, rip)
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 0
                rsp_size += 8
            else:
                if ptd >= RT_I64 and arg1.type & MDG_DISP_SIB_RIP:
                    t1 = a1m
                    r1 = arg1.reg
                    d1 = arg1.disp
                    p1_mem = True
                else:
                    ICPush(tmpi, a1m, arg1.reg, arg1.disp, rip)
                    t1 = MDF_SIB + RT_I64
                    r1 = _RSP_SIB
                    d1 = 0
                    rsp_size += 8
        else:
            if ptd != RT_F64 or arg1.type & MDF_STK:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, a1m, arg1.reg, arg1.disp, rip)
                if ptd != RT_F64:
                    ICFCvt2(cc, tmpi, REG_RDX, MDF_REG + RT_I64, REG_RDX, 0, False, rip)
                ICU16(tmpi, 0x5052)   # PUSH EDX PUSH EAX
                rsp_size = 16
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 8
                t2 = MDF_SIB + RT_I64
                r2 = _RSP_SIB
                d2 = 0
            else:
                if (arg2.type & 0xFF) >= RT_I64 and arg2.type & MDG_DISP_SIB_RIP:
                    t2 = arg2.type
                    r2 = arg2.reg
                    d2 = arg2.disp
                else:
                    if arg2.type & MDF_IMM:
                        builtin2 = ICBuiltInFloatConst(_f64(arg2.disp))
                        if not builtin2:
                            t2 = MDF_RIP_DISP32 + RT_I64
                            r2 = REG_RIP
                            d2 = I64(COCFloatConstFind(cc, _f64(arg2.disp)) + buf2)
                    else:
                        ICPush(tmpi, arg2.type, arg2.reg, arg2.disp, rip)
                        t2 = MDF_SIB + RT_I64
                        r2 = _RSP_SIB
                        d2 = 0
                        rsp_size += 8
                if ptd >= RT_I64 and arg1.type & MDG_DISP_SIB_RIP:
                    t1 = a1m
                    r1 = arg1.reg
                    d1 = arg1.disp
                    p1_mem = True
                else:
                    ICPush(tmpi, a1m, arg1.reg, arg1.disp, rip)
                    t1 = MDF_SIB + RT_I64
                    r1 = _RSP_SIB
                    d1 = 0
                    rsp_size += 8
                    if r2 == _RSP_SIB:
                        d2 += 8
        if not rsp_size and not (p1_mem and ptd == RT_F64):
            rsp_size = 8
            ICAddRSP(tmpi, -8)
        if not dont_push_float:
            if builtin2:
                ICU16(tmpi, U16(builtin2))
            else:
                ICSlashOp(tmpi, t2, r2, d2, SLASH_OP_FLD, rip)
        b0 = op & 0xFF
        if b0 == 4:
            op = SLASH_OP_FSUBR
        elif b0 == 6:
            op = SLASH_OP_FDIVR
        ICSlashOp(tmpi, t1, r1, d1, op, rip)
        CmpNoteFloatOp(cc, tmpi, True, False, CN_INST)
        if p1_mem and ptd == RT_F64:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_FSTP, rip)
            if rsp_size:
                ICAddRSP(tmpi, rsp_size)
        else:
            if rsp_size == 8:
                ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, SLASH_OP_FSTP, rip)
            elif rsp_size > 8:
                ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, rsp_size - 8, SLASH_OP_FSTP, rip)
                ICAddRSP(tmpi, rsp_size - 8)
            if ptd != RT_F64:
                ICPop(tmpi, MDF_REG + RT_I64, REG_RAX, 0, rip)
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, True, rip)
                ICMov(tmpi, a1m, arg1.reg, arg1.disp, MDF_REG + RT_I64, REG_RAX, 0, rip)
            else:
                ICPop(tmpi, a1m, arg1.reg, arg1.disp, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  a1m, arg1.reg, arg1.disp, rip)
    else:
        p1_mem = ptd >= RT_I64
        if dont_push_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg1.type, arg1.reg, arg1.disp, rip)
            if ptd != RT_F64:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + ptd, REG_RCX, 0, rip)
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, False, rip)
                ICPush(tmpi, MDF_REG + RT_I64, REG_RAX, 0, rip)
            else:
                ICPush(tmpi, MDF_DISP + ptd, REG_RCX, 0, rip)
            t1 = MDF_SIB + RT_I64
            r1 = _RSP_SIB
            d1 = 0
            rsp_size += 8
        else:
            if ptd != RT_F64 or arg1.type & MDF_STK:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg1.type, arg1.reg, arg1.disp, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_DISP + ptd, REG_RCX, 0, rip)
                if ptd != RT_F64:
                    ICFCvt2(cc, tmpi, REG_RDX, MDF_REG + RT_I64, REG_RDX, 0, False, rip)
                ICU16(tmpi, 0x5052)   # PUSH EDX PUSH EAX
                rsp_size = 16
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 8
                t2 = MDF_SIB + RT_I64
                r2 = _RSP_SIB
                d2 = 0
            else:
                if (arg2.type & 0xFF) >= RT_I64 and arg2.type & MDG_DISP_SIB_RIP:
                    t2 = arg2.type
                    r2 = arg2.reg
                    d2 = arg2.disp
                else:
                    if arg2.type & MDF_IMM:
                        builtin2 = ICBuiltInFloatConst(_f64(arg2.disp))
                        if not builtin2:
                            t2 = MDF_RIP_DISP32 + RT_I64
                            r2 = REG_RIP
                            d2 = I64(COCFloatConstFind(cc, _f64(arg2.disp)) + buf2)
                    else:
                        ICPush(tmpi, arg2.type, arg2.reg, arg2.disp, rip)
                        t2 = MDF_SIB + RT_I64
                        r2 = _RSP_SIB
                        d2 = 0
                        rsp_size += 8
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg1.type, arg1.reg, arg1.disp, rip)
                ICPush(tmpi, MDF_DISP + ptd, REG_RCX, 0, rip)
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 0
                rsp_size += 8
                if r2 == _RSP_SIB:
                    d2 += 8
        if not rsp_size and not (p1_mem and ptd == RT_F64):
            rsp_size = 8
            ICAddRSP(tmpi, -8)
        if not dont_push_float:
            if builtin2:
                ICU16(tmpi, U16(builtin2))
            else:
                ICSlashOp(tmpi, t2, r2, d2, SLASH_OP_FLD, rip)
        b0 = op & 0xFF
        if b0 == 4:
            op = SLASH_OP_FSUBR
        elif b0 == 6:
            op = SLASH_OP_FDIVR
        ICSlashOp(tmpi, t1, r1, d1, op, rip)
        CmpNoteFloatOp(cc, tmpi, True, False, CN_INST)
        if p1_mem and ptd == RT_F64:
            ICSlashOp(tmpi, MDF_DISP + ptd, REG_RCX, 0, SLASH_OP_FSTP, rip)
            if rsp_size:
                ICAddRSP(tmpi, rsp_size)
        else:
            if rsp_size == 8:
                ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, SLASH_OP_FSTP, rip)
            elif rsp_size > 8:
                ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, rsp_size - 8, SLASH_OP_FSTP, rip)
                ICAddRSP(tmpi, rsp_size - 8)
            ICPop(tmpi, MDF_REG + RT_I64, REG_RAX, 0, rip)
            if ptd != RT_F64:
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, True, rip)
            ICMov(tmpi, MDF_DISP + ptd, REG_RCX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFCmpAndBranch(cc, tmpi, rip, us, not_us, buf, rip2):
    """ICFCmpAndBranch (BackFB.TC): F64 compare (FCOMIP) and Jcc to the
    label in ic_data; also handles chained compares (ICF_PUSH_CMP,
    ICF_POP_CMP)."""
    rsp_size = 0
    builtin1 = builtin2 = 0
    t1 = r1 = d1 = t2 = r2 = d2 = 0
    if tmpi.ic_flags & ICF_ALT_TEMPLATE:
        arg1 = tmpi.arg2
        arg2 = tmpi.arg1
        alt = True
    else:
        arg1 = tmpi.arg1
        arg2 = tmpi.arg2
        alt = False
    if cc.flags & CCF_AOT_COMPILE:
        buf2 = cc.aotc.rip
    else:
        buf2 = _bufaddr(buf)

    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if dont_push_float:
        if tmpi.ic_flags & ICF_POP_CMP and alt:
            t2 = MDF_SIB + RT_I64
            r2 = _RSP_SIB
            d2 = 0
            rsp_size += 8
        else:
            if (arg2.type & 0xFF) >= RT_I64 and arg2.type & MDG_DISP_SIB_RIP:
                t2 = arg2.type
                r2 = arg2.reg
                d2 = arg2.disp
            else:
                if arg2.type & MDF_IMM:
                    builtin2 = ICBuiltInFloatConst(_f64(arg2.disp))
                    if not builtin2 or tmpi.ic_flags & ICF_PUSH_CMP:
                        t2 = MDF_RIP_DISP32 + RT_I64
                        r2 = REG_RIP
                        d2 = I64(COCFloatConstFind(cc, _f64(arg2.disp)) + buf2)
                else:
                    ICPush(tmpi, arg2.type, arg2.reg, arg2.disp, rip2)
                    t2 = MDF_SIB + RT_I64
                    r2 = _RSP_SIB
                    d2 = 0
                    rsp_size += 8
    else:
        if alt:
            if not (arg2.type & MDF_STK):
                if tmpi.ic_flags & ICF_POP_CMP:
                    t1 = MDF_SIB + RT_I64
                    r1 = _RSP_SIB
                    d1 = 0
                    rsp_size += 8
                else:
                    if (arg1.type & 0xFF) >= RT_I64 and arg1.type & MDG_DISP_SIB_RIP:
                        t1 = arg1.type
                        r1 = arg1.reg
                        d1 = arg1.disp
                    else:
                        if arg1.type & MDF_IMM:
                            builtin1 = ICBuiltInFloatConst(_f64(arg1.disp))
                            if not builtin1:
                                t1 = MDF_RIP_DISP32 + RT_I64
                                r1 = REG_RIP
                                d1 = I64(COCFloatConstFind(cc, _f64(arg1.disp)) + buf2)
                        else:
                            ICPush(tmpi, arg1.type, arg1.reg, arg1.disp, rip2)
                            t1 = MDF_SIB + RT_I64
                            r1 = _RSP_SIB
                            d1 = 0
                            rsp_size += 8
                if (arg2.type & 0xFF) >= RT_I64 and arg2.type & MDG_DISP_SIB_RIP:
                    t2 = arg2.type
                    r2 = arg2.reg
                    d2 = arg2.disp
                else:
                    if arg2.type & MDF_IMM:
                        builtin2 = ICBuiltInFloatConst(_f64(arg2.disp))
                        if not builtin2 or tmpi.ic_flags & ICF_PUSH_CMP:
                            t2 = MDF_RIP_DISP32 + RT_I64
                            r2 = REG_RIP
                            d2 = I64(COCFloatConstFind(cc, _f64(arg2.disp)) + buf2)
                    else:
                        ICPush(tmpi, arg2.type, arg2.reg, arg2.disp, rip2)
                        t2 = MDF_SIB + RT_I64
                        r2 = _RSP_SIB
                        d2 = 0
                        rsp_size += 8
                        if r1 == _RSP_SIB:
                            d1 += 8
            else:
                if tmpi.ic_flags & ICF_POP_CMP:
                    ICPopRegs(tmpi, 1 << REG_RDX)
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                ICU16(tmpi, 0x5052)   # PUSH EDX PUSH EAX
                rsp_size = 16
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 8
                t2 = MDF_SIB + RT_I64
                r2 = _RSP_SIB
                d2 = 0
        else:
            if not (arg1.type & MDF_STK):
                if (arg2.type & 0xFF) >= RT_I64 and arg2.type & MDG_DISP_SIB_RIP:
                    t2 = arg2.type
                    r2 = arg2.reg
                    d2 = arg2.disp
                else:
                    if arg2.type & MDF_IMM:
                        builtin2 = ICBuiltInFloatConst(_f64(arg2.disp))
                        if not builtin2 or tmpi.ic_flags & ICF_PUSH_CMP:
                            t2 = MDF_RIP_DISP32 + RT_I64
                            r2 = REG_RIP
                            d2 = I64(COCFloatConstFind(cc, _f64(arg2.disp)) + buf2)
                    else:
                        ICPush(tmpi, arg2.type, arg2.reg, arg2.disp, rip2)
                        t2 = MDF_SIB + RT_I64
                        r2 = _RSP_SIB
                        d2 = 0
                        rsp_size += 8
                if tmpi.ic_flags & ICF_POP_CMP:
                    t1 = MDF_SIB + RT_I64
                    r1 = _RSP_SIB
                    d1 = 0
                    rsp_size += 8
                    if r2 == _RSP_SIB:
                        d1 += 8
                else:
                    if (arg1.type & 0xFF) >= RT_I64 and arg1.type & MDG_DISP_SIB_RIP:
                        t1 = arg1.type
                        r1 = arg1.reg
                        d1 = arg1.disp
                    else:
                        if arg1.type & MDF_IMM:
                            builtin1 = ICBuiltInFloatConst(_f64(arg1.disp))
                            if not builtin1:
                                t1 = MDF_RIP_DISP32 + RT_I64
                                r1 = REG_RIP
                                d1 = I64(COCFloatConstFind(cc, _f64(arg1.disp)) + buf2)
                        else:
                            ICPush(tmpi, arg1.type, arg1.reg, arg1.disp, rip2)
                            t1 = MDF_SIB + RT_I64
                            r1 = _RSP_SIB
                            d1 = 0
                            rsp_size += 8
                            if r2 == _RSP_SIB:
                                d2 += 8
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                if tmpi.ic_flags & ICF_POP_CMP:
                    ICPopRegs(tmpi, 1 << REG_RDX)
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                ICU16(tmpi, 0x5052)   # PUSH EDX PUSH EAX
                rsp_size = 16
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 8
                t2 = MDF_SIB + RT_I64
                r2 = _RSP_SIB
                d2 = 0
    if not dont_push_float:
        if builtin1:
            ICU16(tmpi, U16(builtin1))
        else:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_FLD, rip2)
    if not alt:
        us = not_us
    if builtin2:
        ICU16(tmpi, U16(builtin2))
    else:
        ICSlashOp(tmpi, t2, r2, d2, SLASH_OP_FLD, rip2)
    if tmpi.ic_flags & ICF_PUSH_CMP:
        t2 = MDF_SIB + RT_I64
        r2 = _RSP_SIB
        d2 = 0
        if not rsp_size:
            rsp_size = 8
            ICAddRSP(tmpi, -8)
        elif rsp_size == 16:
            d2 = 8
        if alt:
            ICU16(tmpi, 0xF1DF)   # FCOMIP
            ICSlashOp(tmpi, t2, r2, d2, SLASH_OP_FSTP, rip2)
        else:
            ICU16(tmpi, 0xF1DB)   # FCOMI
            ICSlashOp(tmpi, t2, r2, d2, SLASH_OP_FSTP, rip2)
            ICU32(tmpi, 0xF7D9C0DD)   # FFREE,FINCSTP
    else:
        ICU16(tmpi, 0xF1DF)   # FCOMIP
        ICU32(tmpi, 0xF7D9C0DD)   # FFREE,FINCSTP
    CmpNoteFloatOp(cc, tmpi, True, False, CN_INST)

    if tmpi.ic_flags & ICF_PUSH_CMP:
        if (r2 & 0xFF) == REG_RSP:
            while d2 and rsp_size:
                ICU8(tmpi, 0x5B)   # POP RBX (Dont change flags)
                rsp_size -= 8
                d2 -= 8
        else:
            while rsp_size:
                ICU8(tmpi, 0x5B)   # POP RBX (Dont change flags)
                rsp_size -= 8
            ICPush(tmpi, t2, r2, d2, rip2)
    else:
        while rsp_size:
            ICU8(tmpi, 0x5B)   # POP RBX (Dont change flags)
            rsp_size -= 8

    rip += tmpi.ic_cnt
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = bool(tmpi.ic_flags & ICF_SHORT_JMP)
    if not buf and lb.addr != INVALID_PTR:
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            if tmpi.ic_flags & ICF_PUSH_CMP:
                i += 4
            else:
                i += 8
        if I8_MIN <= i <= I8_MAX:
            short_jmp = True

    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            if tmpi.ic_flags & ICF_PUSH_CMP:
                i += 4
            else:
                i += 8
        ICU16(tmpi, U16((i << 8) + u8_at(us, 2)))
    else:
        tmpi.ic_flags &= ~ICF_SHORT_JMP
        i = lb.addr - (rip + 6)
        if lb.flags & CMF_POP_CMP:
            if tmpi.ic_flags & ICF_PUSH_CMP:
                i += 4
            else:
                i += 8
        ICU16(tmpi, us & 0xFFFF)
        ICU32(tmpi, U32(i))


def ICFMul(cc, tmpi, buf, rip):
    """ICFMul (BackFB.TC): x*1.0 is a move."""
    if tmpi.arg1.type & MDF_IMM and (tmpi.arg1.type & RTG_MASK) == RT_F64 and \
            _f64(tmpi.arg1.disp) == 1.0:
        CmpNoteFloatOp(cc, tmpi, False, False, CN_INST)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    elif tmpi.arg2.type & MDF_IMM and (tmpi.arg2.type & RTG_MASK) == RT_F64 and \
            _f64(tmpi.arg2.disp) == 1.0:
        CmpNoteFloatOp(cc, tmpi, False, False, CN_INST)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        ICFOp(cc, tmpi, SLASH_OP_FMUL, buf, rip)


def ICFDiv(cc, tmpi, buf, rip):
    """ICFDiv (BackFB.TC): x/1.0 is a move."""
    if tmpi.arg2.type & MDF_IMM and (tmpi.arg2.type & RTG_MASK) == RT_F64 and \
            _f64(tmpi.arg2.disp) == 1.0:
        CmpNoteFloatOp(cc, tmpi, False, False, CN_INST)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        ICFOp(cc, tmpi, SLASH_OP_FDIV, buf, rip)


def ICFAdd(cc, tmpi, buf, rip):
    """ICFAdd (BackFB.TC): adding an immediate 0 is a move (or FSTP/FLD
    template when chained on the x87 stack)."""
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if tmpi.arg1.type & MDF_IMM and not tmpi.arg1.disp:
        if dont_push_float:
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FSTP, False, True, True, CN_INST)
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
        elif dont_pop_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FLD, False, True, True, CN_INST)
        else:
            CmpNoteFloatOp(cc, tmpi, True, True, CN_INST)
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    elif tmpi.arg2.type & MDF_IMM and not tmpi.arg2.disp:
        if dont_push_float:
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FSTP, False, True, True, CN_INST)
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
        elif dont_pop_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FLD, False, True, True, CN_INST)
        else:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            CmpNoteFloatOp(cc, tmpi, True, True, CN_INST)
    else:
        ICFOp(cc, tmpi, SLASH_OP_FADD, buf, rip)


def ICFSub(cc, tmpi, buf, rip):
    """ICFSub (BackFB.TC): subtracting an immediate 0 is a move."""
    if tmpi.arg2.type & MDF_IMM and not tmpi.arg2.disp:
        p, q = Ref(), Ref()
        CmpSetFloatOpPushPop(cc, tmpi, p, q)
        dont_push_float, dont_pop_float = p.v, q.v
        if dont_push_float:
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FSTP, False, True, True, CN_INST)
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
        elif dont_pop_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_FLD, False, True, True, CN_INST)
        else:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            CmpNoteFloatOp(cc, tmpi, True, True, CN_INST)
    else:
        ICFOp(cc, tmpi, SLASH_OP_FSUB, buf, rip)


def ICFPreIncDec(cc, tmpi, op, rip):
    """ICFPreIncDec (BackFB.TC): ++x/--x on an F64 with the INC/DEC
    templates."""
    if tmpi.ic_flags & ICF_BY_VAL:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              (tmpi.arg1.type & MDG_MASK) + RT_I64, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICCopyTemplate(cc, tmpi, op, False, True, True, CN_INST)
        ICMov(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + RT_I64, REG_RCX, 0, rip)
        ICCopyTemplate(cc, tmpi, op, False, True, True, CN_INST)
        ICMov(tmpi, MDF_DISP + RT_I64, REG_RCX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip)
    if tmpi.res.type >> 8:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFPostIncDec(cc, tmpi, op, rip):
    """ICFPostIncDec (BackFB.TC): x++/x-- on an F64."""
    if tmpi.ic_flags & ICF_BY_VAL:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              (tmpi.arg1.type & MDG_MASK) + RT_I64, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip)
        ICCopyTemplate(cc, tmpi, op, False, True, True, CN_INST)
        ICMov(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + RT_I64, REG_RCX, 0, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip)
        ICCopyTemplate(cc, tmpi, op, False, True, True, CN_INST)
        ICMov(tmpi, MDF_DISP + RT_I64, REG_RCX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip)
    if tmpi.res.type >> 8:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RDX, 0, rip)


def ICFTemplateFun(cc, tmpi, op, rip):
    """ICFTemplateFun (BackFB.TC): Sqr, Abs, Sqrt, Sin, Cos, Tan, ATan."""
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if not dont_push_float:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    ICCopyTemplate(cc, tmpi, op, False, True, True, CN_INST)
    if tmpi.res.type >> 8 and not (tmpi.ic_flags & ICF_RES_TO_F64) and \
            not (tmpi.ic_flags & ICF_RES_TO_INT):
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
