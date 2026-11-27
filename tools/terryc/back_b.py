"""x86-64 unary operators, logic, compares and branches: port of
src/Compiler/BackB.TC.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from back_lib import _PTR_AS_REG

CN_INST = 2    # BackFA.TC


def ICUnaries(tmpi, op, rip):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    ICSlashOp(tmpi, MDF_REG + RT_I64, REG_RAX, 0, op, rip)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICNot(tmpi, rip):
    """ICNot (BackB.TC).  The original passes `tmpi` (a pointer) as the
    register to ICModr1; see _PTR_AS_REG."""
    if (tmpi.arg1.type & 0xFF) <= RT_U8 and tmpi.arg1.type & MDG_DISP_SIB_RIP:
        i = ICModr1(_PTR_AS_REG, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp)
        ICRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + 0xF6)   # TEST ?,0xFF
        ICModr2(tmpi, i, 0, tmpi.arg1.disp, rip + 1)
        ICU8(tmpi, 0xFF)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICTest(tmpi, REG_RAX)
    ICU24(tmpi, 0xC0940F)     # SETZ AL
    ICU32(tmpi, 0xC0B60F48)   # MOVZX RAX,AL
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_U64, REG_RAX, 0, rip)


def ICAndAnd(tmpi, rip):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    if not (tmpi.arg1.type & MDF_REG) or tmpi.arg1.reg == REG_RAX:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        r2 = REG_RDX
    else:
        r2 = tmpi.arg1.reg
    ICZero(tmpi, REG_RAX)
    ICTest(tmpi, r2)
    ICU16(tmpi, 0x0874)
    ICTest(tmpi, REG_RCX)
    ICU16(tmpi, 0x0374)
    ICU24(tmpi, 0xC0FF48)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICOrOr(tmpi, rip):
    i = 0x48
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    if not (tmpi.arg1.type & MDF_REG) or tmpi.arg1.reg == REG_RAX:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        r2 = REG_RDX
    else:
        r2 = tmpi.arg1.reg
    if r2 > 7:
        i += 1
        r2 &= 7
    ICZero(tmpi, REG_RAX)
    ICU24(tmpi, 0xC80B00 + i + (r2 << 16))
    ICU16(tmpi, 0x0374)
    ICU24(tmpi, 0xC0FF48)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICXorXor(tmpi, rip):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    if not (tmpi.arg1.type & MDF_REG):
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        r2 = REG_RDX
    else:
        r2 = tmpi.arg1.reg
    ICZero(tmpi, REG_RBX)
    ICTest(tmpi, r2)
    ICU16(tmpi, 0x0374)
    ICU24(tmpi, 0xC3FF48)

    ICZero(tmpi, REG_RAX)
    ICTest(tmpi, REG_RCX)
    ICU16(tmpi, 0x0374)
    ICU24(tmpi, 0xC0FF48)

    ICU24(tmpi, 0xC33348)

    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICCmp(tmpi, us, is_, rip):
    """ICCmp (BackB.TC): compare to a 0/1 value.  us/is is the Jcc rel8
    opcode that skips the INC."""
    i = 0x48
    j = tmpi.arg2.disp
    if tmpi.arg2.type & MDF_IMM and I32_MIN <= j <= I32_MAX:
        if not (tmpi.ic_flags & (ICF_POP_CMP | ICF_PUSH_CMP)) and \
                tmpi.arg1.type & MDF_DISP and \
                (tmpi.arg1.type & 0xFF) >= RT_I64 and tmpi.arg1.reg != REG_RAX:
            r1 = tmpi.arg1.reg
            d1 = tmpi.arg1.disp
            ICZero(tmpi, REG_RAX)
            if r1 > 7:
                i += 1
            if I8_MIN <= j <= I8_MAX:
                i += 0x388300
            else:
                i += 0x388100
            if not d1:
                ICU24(tmpi, 0x000000 + i + ((r1 & 7) << 16))
            elif I8_MIN <= d1 <= I8_MAX:
                ICU24(tmpi, 0x400000 + i + ((r1 & 7) << 16))
                ICU8(tmpi, d1)
            else:
                ICU24(tmpi, 0x800000 + i + ((r1 & 7) << 16))
                ICU32(tmpi, d1)
            if I8_MIN <= j <= I8_MAX:
                ICU8(tmpi, j)
            else:
                ICU32(tmpi, j)
        else:
            if tmpi.ic_flags & ICF_POP_CMP:
                ICPopRegs(tmpi, 1 << REG_RCX)
                r1 = REG_RCX
            else:
                if tmpi.arg1.type & MDF_REG and tmpi.arg1.reg != REG_RAX:
                    r1 = tmpi.arg1.reg
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
                    r1 = REG_RCX
            ICZero(tmpi, REG_RAX)
            if r1 > 7:
                i += 1
            if I8_MIN <= j <= I8_MAX:
                ICU24(tmpi, 0xF88300 + i + ((r1 & 7) << 16))
                ICU8(tmpi, j)
            else:
                ICU24(tmpi, 0xF88100 + i + ((r1 & 7) << 16))
                ICU32(tmpi, j)
        if tmpi.ic_flags & ICF_PUSH_CMP:
            ICPush(tmpi, MDF_IMM + RT_I64, 0, j, rip)
        if tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED:
            is_ = us
        ICU16(tmpi, 0x300 + is_)
        ICU24(tmpi, 0xC0FF48)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
    else:
        if tmpi.arg2.type & MDF_REG and tmpi.arg2.reg != REG_RAX:
            r2 = tmpi.arg2.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            r2 = REG_RCX
        if tmpi.ic_flags & ICF_POP_CMP:
            ICPopRegs(tmpi, 1 << REG_RDX)
            r1 = REG_RDX
        else:
            if tmpi.arg1.type & MDF_REG and tmpi.arg1.reg != REG_RAX:
                r1 = tmpi.arg1.reg
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                      tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
                r1 = REG_RDX
        ICZero(tmpi, REG_RAX)
        if r2 > 7:
            i += 1
        if r1 > 7:
            i += 4
        if tmpi.ic_flags & ICF_PUSH_CMP:
            ICPushRegs(tmpi, 1 << r2)
        ICU24(tmpi, 0xC03B00 + i + ((r2 & 7) << 16) + ((r1 & 7) << 19))
        if tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED:
            is_ = us
        ICU16(tmpi, 0x300 + is_)
        ICU24(tmpi, 0xC0FF48)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICBitOps(tmpi, arg1, arg2, tmpi2, op, op_imm, rip):
    """ICBitOps (BackB.TC): BT/BTS/BTR/BTC.  arg1 is the bit number, arg2
    the base (CICArg objects)."""
    res_not_used = ToBool(tmpi2.ic_flags & ICF_RES_NOT_USED)
    i = 0x48
    if tmpi.ic_flags & ICF_BY_VAL:
        t2 = (arg2.type & MDG_MASK) + RT_I64   # TODO: check overflow
        r2 = arg2.reg
        d2 = arg2.disp
        if not (t2 & MDG_REG_DISP_SIB_RIP) or not (
                ((r2 & 0xFF) != REG_RAX and (not (t2 & MDF_SIB) or (u8_at(r2, 1) & 15) != REG_RAX))
                or res_not_used):
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
            t2 = MDF_REG + RT_I64
            r2 = REG_RCX
            d2 = 0
        if arg1.type & MDF_REG and (arg1.reg != REG_RAX or res_not_used):
            r1 = arg1.reg
        elif not (arg1.type & MDF_IMM) or arg1.disp > 63:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip)
            r1 = REG_RDX
        else:
            r1 = 0
    else:
        t2 = MDF_DISP + RT_I64
        d2 = 0
        if arg2.type & MDF_REG and (arg2.reg != REG_RAX or res_not_used):
            r2 = arg2.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg2.type, arg2.reg, arg2.disp, rip)
            r2 = REG_RCX
        if arg1.type & MDF_REG and (arg1.reg != REG_RAX or res_not_used):
            r1 = arg1.reg
        elif not (arg1.type & MDF_IMM) or arg1.disp > 63:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip)
            r1 = REG_RDX
        else:
            r1 = 0
    if not res_not_used:
        ICZero(tmpi, REG_RAX)
    if tmpi.ic_flags & ICF_LOCK and op != 0xA30F:
        ICU8(tmpi, OC_LOCK_PREFIX)
    if arg1.type & MDF_IMM and arg1.disp < 32:
        t2 = (t2 & MDG_MASK) + RT_U32
    i = ICModr1(r1, t2, r2, d2)
    ICRex(tmpi, u8_at(i, 1))
    if arg1.type & MDF_IMM and arg1.disp < 64:
        ICU24(tmpi, (u8_at(i, 2) << 16) + op_imm)
        ICModr2(tmpi, i, 0, d2, rip + 1)
        ICU8(tmpi, arg1.disp)
    else:
        ICU24(tmpi, (u8_at(i, 2) << 16) + op)
        ICModr2(tmpi, i, 0, d2, rip)
    if not res_not_used:
        ICU24(tmpi, 0xC0920F)   # SETC AL
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICToUpper(tmpi, rip):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    ICU32(tmpi, 0x61F88348)
    ICU16(tmpi, 0x0A7C)
    ICU32(tmpi, 0x7AF88348)
    ICU16(tmpi, 0x047F)
    ICU32(tmpi, 0xE0C08348)


def ICToI64(cc, tmpi, rip):
    ICFCvt(cc, tmpi, REG_RAX,
           tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, True, CN_INST, rip)


def ICToF64(cc, tmpi, rip):
    ICFCvt(cc, tmpi, REG_RAX,
           tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, False, CN_INST, rip)


def ICToBool(cc, tmpi, rip):
    if tmpi.arg1.type & MDF_REG:
        r = tmpi.arg1.reg
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        r = REG_RAX
    ICTest(tmpi, r)
    ICU24(tmpi, 0xC0950F)     # SETNZ AL
    ICU32(tmpi, 0xC0B60F48)   # MOVZX RAX,AL


def ICPreIncDec(tmpi, op, rip):
    """ICPreIncDec (BackB.TC).  op is SLASH_OP_INC/DEC; op.u16[3] is the
    ADD/SUB op for pointer steps."""
    tmpc = tmpi.ic_class
    a1t = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        if tmpc.ptr_stars_cnt and cls_add(tmpc, -1).size != 1:
            ICAddSubEctImm(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           cls_add(tmpc, -1).size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, op, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        if tmpi.arg1.type & MDF_REG:
            r = tmpi.arg1.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            r = REG_RCX
        if tmpc.ptr_stars_cnt and cls_add(tmpc, -1).size != 1:
            ICAddSubEctImm(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, r, 0,
                           MDF_DISP + tmpi.arg1_type_pointed_to, r, 0,
                           cls_add(tmpc, -1).size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, r, 0, op, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_DISP + tmpi.arg1_type_pointed_to, r, 0, rip)


def ICPostIncDec(tmpi, op, rip):
    """ICPostIncDec (BackB.TC)."""
    tmpc = tmpi.ic_class
    a1t = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        if tmpc.ptr_stars_cnt and cls_add(tmpc, -1).size != 1:
            ICAddSubEctImm(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           cls_add(tmpc, -1).size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, op, rip)
    else:
        if tmpi.arg1.type & MDF_REG and \
                not (tmpi.res.type & MDF_REG and tmpi.res.reg == tmpi.arg1.reg):
            r = tmpi.arg1.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            r = REG_RCX
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_DISP + tmpi.arg1_type_pointed_to, r, 0, rip)
        if tmpc.ptr_stars_cnt and cls_add(tmpc, -1).size != 1:
            ICAddSubEctImm(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, r, 0,
                           MDF_DISP + tmpi.arg1_type_pointed_to, r, 0,
                           cls_add(tmpc, -1).size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, r, 0, op, rip)


def ICDerefPostIncDec(tmpi, op, rip):
    """ICDerefPostIncDec (BackB.TC): *p++ and *p--."""
    tmpc1 = tmpi.ic_class
    t = tmpi.res.type & 0xFF
    if t > tmpi.arg1_type_pointed_to:
        t = tmpi.arg1_type_pointed_to
    a1t = (tmpi.arg1.type & MDG_MASK) + RT_I64
    if tmpi.ic_flags & ICF_BY_VAL:
        if tmpi.arg1.type & MDF_REG:
            r = tmpi.arg1.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            r = REG_RDX
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_DISP + t, r, 0, rip)
        if tmpc1.size != 1:
            ICAddSubEctImm(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           a1t, tmpi.arg1.reg, tmpi.arg1.disp,
                           tmpc1.size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, op, rip)
    else:
        if tmpi.arg1.type & MDF_REG:
            r = tmpi.arg1.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            r = REG_RCX
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_DISP + RT_I64, r, 0, rip)
        if tmpc1.size != 1:
            ICAddSubEctImm(tmpi, MDF_DISP + RT_I64, r, 0, MDF_DISP + RT_I64, r, 0,
                           tmpc1.size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, MDF_DISP + RT_I64, r, 0, op, rip)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_DISP + t, REG_RDX, 0, rip)


def ICAssignPostIncDec(tmpi, op, rip):
    """ICAssignPostIncDec (BackB.TC): *p++=x and *p--=x."""
    tmpc1 = cls_add(tmpi.ic_class2, -1)
    if tmpi.ic_flags & ICF_BY_VAL:
        if tmpi.arg1.type & MDF_REG:
            r = tmpi.arg1.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                  (tmpi.arg1.type & MDG_MASK) + RT_I64, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            r = REG_RDX
        ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, r, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpc1.size != 1 or tmpi.arg1.type & MDF_STK:
            ICAddSubEctImm(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                           MDF_REG + RT_I64, r, 0, tmpc1.size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, op, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, MDF_DISP + RT_I64, REG_RDX, 0, rip)
        ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpc1.size != 1:
            ICAddSubEctImm(tmpi, MDF_DISP + RT_I64, REG_RDX, 0,
                           MDF_REG + RT_I64, REG_RCX, 0, tmpc1.size, u16_at(op, 3), rip)
        else:
            ICSlashOp(tmpi, MDF_DISP + RT_I64, REG_RDX, 0, op, rip)


def _branch_tail(tmpi, rip, is_, buf, pop_cmp_adj):
    """The common jump emission at the end of the branch emitters.
    `pop_cmp_adj` is the bytes to add when the label has CMF_POP_CMP."""
    rip += tmpi.ic_cnt
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = ToBool(tmpi.ic_flags & ICF_SHORT_JMP)
    if not buf and lb.addr != INVALID_PTR:
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += pop_cmp_adj
        if I8_MIN <= i <= I8_MAX:
            short_jmp = True
    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += pop_cmp_adj
        ICU16(tmpi, (i << 8) + u8_at(is_, 2))
    else:
        tmpi.ic_flags &= ~ICF_SHORT_JMP
        i = lb.addr - (rip + 6)
        if lb.flags & CMF_POP_CMP:
            i += pop_cmp_adj
        ICU16(tmpi, u16_at(is_, 0))
        ICU32(tmpi, i)


def ICCmpAndBranch(tmpi, has_res, rip, us, is_, not_us, not_is, buf, rip2):
    """ICCmpAndBranch (BackB.TC).  The jcc codes pack the rel32 form in
    u16[0] and the rel8 opcode in u8[2]."""
    i = 0x48
    r1 = r2 = 0
    res_reg = 0
    arg1 = tmpi.arg1
    arg2 = tmpi.arg2
    j = arg1.disp
    if arg1.type & MDF_IMM and I32_MIN <= j <= I32_MAX:
        arg1, arg2 = arg2, arg1
        swap = True
        us = not_us
        is_ = not_is
    else:
        swap = False
    if tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED:
        is_ = us

    j = arg2.disp
    if arg2.type & MDF_IMM and I32_MIN <= j <= I32_MAX:
        if not has_res and arg1.type & MDG_REG_DISP_SIB_RIP:
            ICAddSubEctImm(tmpi, arg1.type, arg1.reg, arg1.disp,
                           arg1.type, arg1.reg, arg1.disp, j, 0x073B, rip2)
        else:
            if arg1.type & MDF_REG:
                r1 = arg1.reg
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type,
                      arg1.reg, arg1.disp, rip2)
                r1 = REG_RDX
            if not j:
                b2 = u8_at(is_, 2)
                if b2 == 0x7C:
                    ICTest(tmpi, r1)
                    is_ = 0x78880F
                elif b2 == 0x7D:
                    ICTest(tmpi, r1)
                    is_ = 0x79890F
                elif b2 == 0x74 or b2 == 0x75:
                    ICTest(tmpi, r1)
                else:
                    if r1 > 7:
                        i += 1
                    ICU24(tmpi, 0xF88300 + i + ((r1 & 7) << 16))
                    ICU8(tmpi, j)
            else:
                if r1 > 7:
                    i += 1
                if I8_MIN <= j <= I8_MAX:
                    ICU24(tmpi, 0xF88300 + i + ((r1 & 7) << 16))
                    ICU8(tmpi, j)
                else:
                    ICU24(tmpi, 0xF88100 + i + ((r1 & 7) << 16))
                    ICU32(tmpi, j)
        if has_res:
            if not swap:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, MDF_IMM + RT_I64, 0, j, rip2)
                res_reg = REG_RCX
            else:
                res_reg = r1
    else:
        done = False
        t1 = arg1.type
        r1 = arg1.reg
        r2 = arg2.reg
        t2 = arg2.type
        if (t2 & 0xFF) >= RT_I64 and not has_res and t2 & MDG_DISP_SIB_RIP:
            if not (t1 & MDF_REG) or (t1 & 0xFF) < RT_I64:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg1.type,
                      arg1.reg, arg1.disp, rip2)
                r1 = REG_RAX
            i = ICModr1(r1, t2, r2, arg2.disp)
            ICRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0x3B)
            ICModr2(tmpi, i, 0, arg2.disp, rip2)
            done = True
        elif (t1 & 0xFF) >= RT_I64 and t1 & MDG_REG_DISP_SIB_RIP:
            if not (t2 & MDF_REG) or (t2 & 0xFF) < RT_I64:
                if t1 & MDF_REG and r1 == REG_RAX:
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg2.type,
                          arg2.reg, arg2.disp, rip2)
                    r2 = REG_RCX
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type,
                          arg2.reg, arg2.disp, rip2)
                    r2 = REG_RAX
            i = ICModr1(r2, t1, r1, arg1.disp)
            ICRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0x39)
            ICModr2(tmpi, i, 0, arg1.disp, rip2)
            if has_res:
                res_reg = r2
            done = True
        if not done:
            if arg2.type & MDF_REG:
                r2 = arg2.reg
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type,
                      arg2.reg, arg2.disp, rip2)
                r2 = REG_RAX
            if arg1.type & MDF_REG:
                r1 = arg1.reg
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg1.type,
                      arg1.reg, arg1.disp, rip2)
                r1 = REG_RCX
            if r2 > 7:
                i += 1
            if r1 > 7:
                i += 4
            ICU24(tmpi, 0xC03B00 + i + ((r2 & 7) << 16) + ((r1 & 7) << 19))
            if has_res:
                res_reg = r2

    rip += tmpi.ic_cnt
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = ToBool(tmpi.ic_flags & ICF_SHORT_JMP)
    pop_adj = 4 if tmpi.ic_flags & ICF_PUSH_CMP else 8
    if not buf and lb.addr != INVALID_PTR:
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += pop_adj
        if I8_MIN <= i <= I8_MAX:
            short_jmp = True
    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += pop_adj
        ICU16(tmpi, (i << 8) + u8_at(is_, 2))
    else:
        tmpi.ic_flags &= ~ICF_SHORT_JMP
        i = lb.addr - (rip + 6)
        if lb.flags & CMF_POP_CMP:
            i += pop_adj
        ICU16(tmpi, u16_at(is_, 0))
        ICU32(tmpi, i)
    if has_res:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, res_reg, 0, rip2)


def ICTestAndBranch(tmpi, rip, is_, buf, rip2):
    """ICTestAndBranch (BackB.TC).  Like ICNot, the original passes `tmpi`
    as ICModr1's register."""
    if not (tmpi.arg1.type & MDF_REG):
        if (tmpi.arg1.type & 0xFF) <= RT_U8 and tmpi.arg1.type & MDG_DISP_SIB_RIP:
            i = ICModr1(_PTR_AS_REG, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp)
            ICRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0xF6)
            ICModr2(tmpi, i, 0, tmpi.arg1.disp, rip2 + 1)
            ICU8(tmpi, 0xFF)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
            ICTest(tmpi, REG_RAX)
    else:
        ICTest(tmpi, tmpi.arg1.reg)
    _branch_tail(tmpi, rip, is_, buf, 8)


def ICFlagBranch(tmpi, rip, is_, buf):
    """ICFlagBranch (BackB.TC)."""
    _branch_tail(tmpi, rip, is_, buf, 8)
