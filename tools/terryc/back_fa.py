"""x87 floating point code generation, part A: port of src/Compiler/BackFA.TC.

Float ops keep values on the x87 stack between neighbouring intermediate
codes when they can (ICf_DONT_PUSH_FLOAT0/ICf_DONT_POP_FLOAT0 bits, set in
pass 7 by CmpNoteFloatOp).  Template sequences come from templates.py
(Templates.TC assembled by the port's assembler).

Integer emitters (ICU8, ICMov, ICPush, ICSlashOp, ...) are in back_lib.py
and friends and are reached through link.py.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import templates

CN_A2 = 0
CN_A1 = 1
CN_INST = 2
CN_RES = 3

# SLASH_OP_ constants of BackLib.TC (the integer back end defines them too).
SLASH_OP_INC = 0x0003000000FFFE00
SLASH_OP_DEC = 0x052B000000FFFE01
SLASH_OP_NOT = 0x0000000000F7F602
SLASH_OP_NEG = 0x0000000000F7F603
SLASH_OP_MUL = 0x0000000000F7F604
SLASH_OP_IMUL = 0x0000000000F7F605
SLASH_OP_FADD = 0x0000C1DE01DCDC00
SLASH_OP_FSUB = 0x0000E9DE01DCDC04
SLASH_OP_FSUBR = 0x0000E1DE01DCDC05
SLASH_OP_FMUL = 0x0000C9DE01DCDC01
SLASH_OP_FDIV = 0x0000F9DE01DCDC06
SLASH_OP_FDIVR = 0x0000F1DE01DCDC07
SLASH_OP_FLD = 0x0000000001DDDD00
SLASH_OP_FSTP = 0x0000000001DDDD03
SLASH_OP_FISTTP = 0x0000000001DDDD01
SLASH_OP_FILD = 0x0000000001DFDF05

_RSP_SIB = REG_RSP + (REG_RSP << 8)     # REG_RSP+REG_RSP<<8: [RSP] as SIB


def _bufaddr(buf2):
    """A `U8 *buf` argument as an address: None is NULL, a prs_lib.CodeBuf
    gives its run address, an int (cc->aotc->rip) passes through."""
    if buf2 is None:
        return 0
    if isinstance(buf2, int):
        return buf2
    return buf2.addr


def _f64(i):
    return i2f(i)


def CmpNoteFloatOp(cc, tmpi, dont_pushable, dont_popable, pos):
    """CmpNoteFloatOp (BackFA.TC): in pass 7, link this float op with the
    previous one so the value can stay on the x87 stack."""
    link = False
    if cc.pass_ == 7 and cc.last_float_op_ic and cc.last_dont_popable and dont_pushable:
        if pos == CN_A2:
            if cc.last_float_op_ic is not tmpi and cc.dont_push_float:
                link = True
        elif pos == CN_A1:
            if cc.last_float_op_ic is not tmpi and cc.dont_push_float:
                link = True
        elif pos == CN_INST:
            if cc.last_float_op_ic is not tmpi:
                if cc.dont_push_float:
                    if intermediate_code_table[tmpi.ic_code].arg_cnt == IS_2_ARG and \
                            cc.last_float_op_ic.res.reg != REG_R8:
                        tmpi.ic_flags |= ICF_ALT_TEMPLATE
                    else:
                        tmpi.ic_flags &= ~ICF_ALT_TEMPLATE
                    link = True
            else:
                if intermediate_code_table[tmpi.ic_code].arg_cnt == IS_2_ARG and \
                        cc.last_float_op_pos != CN_A1:
                    tmpi.ic_flags |= ICF_ALT_TEMPLATE
                else:
                    tmpi.ic_flags &= ~ICF_ALT_TEMPLATE
                link = True
        elif pos == CN_RES:
            if cc.last_float_op_ic is tmpi and cc.last_float_op_pos == CN_INST:
                link = True
        if link:
            if not Bts(cc.last_float_op_ic, "ic_flags", ICf_DONT_POP_FLOAT0 + cc.last_ic_float_op_num):
                cc.last_float_op_ic.ic_flags &= ~ICF_CODE_FINAL
            if not Bts(tmpi, "ic_flags", ICf_DONT_PUSH_FLOAT0 + cc.cur_ic_float_op_num):
                tmpi.ic_flags &= ~ICF_CODE_FINAL
    cc.last_float_op_ic = tmpi
    cc.last_dont_pushable = dont_pushable
    cc.last_dont_popable = dont_popable
    cc.last_ic_float_op_num = cc.cur_ic_float_op_num
    cc.cur_ic_float_op_num += 1
    cc.last_float_op_pos = pos
    if cc.cur_ic_float_op_num > 4:
        throw(EXCEPT_COMPILER)


def CmpSetFloatOpPushPop(cc, tmpi, dont_push_float, dont_pop_float):
    """CmpSetFloatOpPushPop (BackFA.TC).  The two Bool out-params are Refs."""
    if cc.pass_ == 7:
        dont_push_float.v = False
        dont_pop_float.v = False
        tmpi.ic_flags &= ~ICF_CODE_FINAL
    else:
        dont_push_float.v = bool(Bt(tmpi.ic_flags, ICf_DONT_PUSH_FLOAT0 + cc.cur_ic_float_op_num))
        dont_pop_float.v = bool(Bt(tmpi.ic_flags, ICf_DONT_POP_FLOAT0 + cc.cur_ic_float_op_num))


def ICCopyTemplate(cc, tmpi, op, off_the_record, dont_pushable, dont_popable, pos):
    """ICCopyTemplate (BackFA.TC): copy one of the Templates.TC sequences,
    picking the variant that skips the x87 push and/or pop."""
    i = 0
    tpl = b""
    if not off_the_record:
        alt = bool(tmpi.ic_flags & ICF_ALT_TEMPLATE)
        p, q = Ref(), Ref()
        CmpSetFloatOpPushPop(cc, tmpi, p, q)
        dont_push_float, dont_pop_float = p.v, q.v
    else:
        dont_push_float = False
        dont_pop_float = False
        alt = False
    if alt and dont_push_float and not dont_pop_float:
        tpl = templates.template_bytes("cmp_templates_dont_push2", op)
        i = len(tpl)
    if not i:
        if dont_push_float:
            if dont_pop_float:
                tpl = templates.template_bytes("cmp_templates_dont_push_pop", op)
            else:
                tpl = templates.template_bytes("cmp_templates_dont_push", op)
        else:
            if dont_pop_float:
                tpl = templates.template_bytes("cmp_templates_dont_pop", op)
            else:
                tpl = templates.template_bytes("cmp_templates", op)
        i = len(tpl)
    cnt = tmpi.ic_cnt
    tmpi.ic_body[cnt:cnt + i] = tpl
    if not off_the_record:
        CmpNoteFloatOp(cc, tmpi, dont_pushable, dont_popable, pos)
    tmpi.ic_cnt += i


def ICFCvt(cc, tmpi, r1, t2, r2, d2, to_int, pos, rip):
    """ICFCvt (BackFA.TC): int<->F64 conversion of an arg or the result
    through the x87 unit (FILD/FSTP or FLD/FISTTP)."""
    rsp_size = 0
    if to_int:
        op1 = SLASH_OP_FLD
        op2 = SLASH_OP_FISTTP
    else:
        op1 = SLASH_OP_FILD
        op2 = SLASH_OP_FSTP
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if not dont_push_float:
        if not ((t2 & 0xFF) >= RT_I64 and t2 & MDG_DISP_SIB_RIP):
            ICPush(tmpi, t2, r2, d2, rip)
            t2 = MDF_SIB + RT_I64
            r2 = _RSP_SIB
            d2 = 0
            rsp_size = 8
        else:
            if not dont_pop_float:
                rsp_size = 8
                ICAddRSP(tmpi, -8)
        ICSlashOp(tmpi, t2, r2, d2, op1, rip)
    else:
        if not dont_pop_float:
            rsp_size = 8
            ICAddRSP(tmpi, -8)
    if to_int:
        CmpNoteFloatOp(cc, tmpi, True, False, pos)
    else:
        CmpNoteFloatOp(cc, tmpi, False, True, pos)
    if dont_pop_float:
        if rsp_size:
            ICAddRSP(tmpi, rsp_size)
    else:
        ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, op2, rip)
        ICPop(tmpi, MDF_REG + RT_I64, r1, 0, rip)


def ICFCvt2(cc, tmpi, r1, t2, r2, d2, to_int, rip):
    """ICFCvt2 (BackFA.TC): conversion that never shares the x87 stack."""
    rsp_size = 0
    if to_int:
        op1 = SLASH_OP_FLD
        op2 = SLASH_OP_FISTTP
    else:
        op1 = SLASH_OP_FILD
        op2 = SLASH_OP_FSTP
    if not ((t2 & 0xFF) >= RT_I64 and t2 & MDG_DISP_SIB_RIP):
        ICPush(tmpi, t2, r2, d2, rip)
        t2 = MDF_SIB + RT_I64
        r2 = _RSP_SIB
        d2 = 0
        rsp_size = 8
    else:
        rsp_size = 8
        ICAddRSP(tmpi, -8)
    ICSlashOp(tmpi, t2, r2, d2, op1, rip)
    ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, op2, rip)
    ICPop(tmpi, MDF_REG + RT_I64, r1, 0, rip)
    cc.last_dont_pushable = cc.last_dont_popable = False   # TODO: improve this


def ICFUnaryMinus(cc, tmpi, buf2, rip):
    """ICFUnaryMinus (BackFA.TC): FCHS."""
    arg1 = tmpi.arg1
    rsp_size = 0
    builtin1 = 0
    t1 = r1 = d1 = 0
    if cc.flags & CCF_AOT_COMPILE:
        buf2 = cc.aotc.rip
    buf2 = _bufaddr(buf2)
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if not dont_push_float:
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
                ICPush(tmpi, arg1.type, arg1.reg, arg1.disp, rip)
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 0
                rsp_size += 8
        if builtin1:
            ICU16(tmpi, U16(builtin1))
        else:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_FLD, rip)
    if not dont_pop_float and not rsp_size:
        rsp_size = 8
        ICAddRSP(tmpi, -8)
    ICU16(tmpi, 0xE0D9)   # FCHS
    CmpNoteFloatOp(cc, tmpi, True, True, CN_INST)
    if dont_pop_float:
        if rsp_size:
            ICAddRSP(tmpi, rsp_size)
    else:
        ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, SLASH_OP_FSTP, rip)
        ICPop(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp, rip)


def ICFMod(cc, tmpi, rip):
    """ICFMod (BackFA.TC): F64 MOD with the MOD template."""
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if dont_push_float:
        if tmpi.ic_flags & ICF_ALT_TEMPLATE:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    # TODO: unpushable,unpop?  Not sure
    ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_MOD, False, False, False, CN_INST)
    if not dont_pop_float:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFPow(cc, tmpi, buf, rip):
    """ICFPow (BackFA.TC): x`y calls SYS_POW (an import in AOT modules
    other than the kernel)."""
    tmpex = HashFind(b"SYS_POW", cc.htc.hash_table_lst, HTT_EXPORT_SYS_SYM)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    if cc.flags & CCF_AOT_COMPILE:
        if not tmpex:
            tmpex = CHashExport()
            tmpex.str = b"SYS_POW"
            tmpex.type = HTT_EXPORT_SYS_SYM | HTF_UNRESOLVED | HTF_IMPORT
            HashAdd(tmpex, cc.htc.glbl_hash_table)
        if tmpex.type & HTF_IMPORT:
            if GetOption(OPTf_USE_IMM64):
                ICU16(tmpi, 0xBB48)
                ICU64(tmpi, 0)
                if buf:
                    tmpie = CAOTImportExport()
                    tmpie.type = IET_IMM_I64
                    tmpie.rip = rip + tmpi.ic_cnt - 8
                    tmpie.next = tmpex.ie_lst
                    tmpex.ie_lst = tmpie
                ICU16(tmpi, 0xD3FF)
            else:
                ICU8(tmpi, 0xE8)
                ICU32(tmpi, U32(-(rip + tmpi.ic_cnt + 4)))
                if buf:
                    tmpie = CAOTImportExport()
                    tmpie.type = IET_REL_I32
                    tmpie.rip = rip + tmpi.ic_cnt - 4
                    tmpie.next = tmpex.ie_lst
                    tmpex.ie_lst = tmpie
        else:   # Kernel
            if tmpex.type & HTF_UNRESOLVED:
                throw(EXCEPT_COMPILER)
            else:
                i = tmpex.val - (rip + tmpi.ic_cnt + 5)
                if not (I32_MIN <= i <= I32_MAX):
                    throw(EXCEPT_COMPILER)
                else:
                    ICU8(tmpi, 0xE8)
                    ICU32(tmpi, U32(i))
    else:
        i = tmpex.val - (rip + tmpi.ic_cnt + 5)
        if not (I32_MIN <= i <= I32_MAX):
            ICU16(tmpi, 0xBB48)
            ICU64(tmpi, U64(tmpex.val))
            ICU16(tmpi, 0xD3FF)
        else:
            ICU8(tmpi, 0xE8)
            ICU32(tmpi, U32(i))
    tmpi.ic_flags &= ~ICF_CODE_FINAL
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFOp(cc, tmpi, op, buf2, rip):
    """ICFOp (BackFA.TC): F64 ADD, SUB, MUL, DIV."""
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
    buf2 = _bufaddr(buf2)

    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if dont_push_float:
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
    else:
        if alt:
            if not (arg2.type & MDF_STK):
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
                        ICPush(tmpi, arg1.type, arg1.reg, arg1.disp, rip)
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
                        if r1 == _RSP_SIB:
                            d1 += 8
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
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
                        ICPush(tmpi, arg1.type, arg1.reg, arg1.disp, rip)
                        t1 = MDF_SIB + RT_I64
                        r1 = _RSP_SIB
                        d1 = 0
                        rsp_size += 8
                        if r2 == _RSP_SIB:
                            d2 += 8
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip)
                ICU16(tmpi, 0x5052)   # PUSH EDX PUSH EAX
                rsp_size = 16
                t1 = MDF_SIB + RT_I64
                r1 = _RSP_SIB
                d1 = 8
                t2 = MDF_SIB + RT_I64
                r2 = _RSP_SIB
                d2 = 0
    if not dont_pop_float and not rsp_size:
        rsp_size = 8
        ICAddRSP(tmpi, -8)
    if not dont_push_float:
        if builtin2 and not builtin1:
            alt = not alt
            t1, t2 = t2, t1
            r1, r2 = r2, r1
            d1, d2 = d2, d1
            builtin1, builtin2 = builtin2, builtin1
        if builtin1:
            ICU16(tmpi, U16(builtin1))
        else:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_FLD, rip)
    if alt:
        b0 = op & 0xFF
        if b0 == 4:
            op = SLASH_OP_FSUBR
        elif b0 == 6:
            op = SLASH_OP_FDIVR
    if builtin2:
        ICU16(tmpi, U16(builtin2))
        ICU16(tmpi, (op >> 32) & 0xFFFF)   # op.u16[2]
    else:
        ICSlashOp(tmpi, t2, r2, d2, op, rip)
    CmpNoteFloatOp(cc, tmpi, True, True, CN_INST)
    if dont_pop_float:
        if rsp_size:
            ICAddRSP(tmpi, rsp_size)
    else:
        if rsp_size == 8:
            ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, 0, SLASH_OP_FSTP, rip)
        elif rsp_size > 8:
            ICSlashOp(tmpi, MDF_SIB + RT_I64, _RSP_SIB, rsp_size - 8, SLASH_OP_FSTP, rip)
            ICAddRSP(tmpi, rsp_size - 8)
        ICPop(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp, rip)


def ICFCmp(cc, tmpi, op, rip):
    """ICFCmp (BackFA.TC): F64 compare with a template, result in RAX."""
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    if dont_push_float:
        if tmpi.ic_flags & ICF_ALT_TEMPLATE:
            if tmpi.ic_flags & ICF_POP_CMP:
                ICPopRegs(tmpi, 1 << REG_RAX)
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                      tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpi.ic_flags & ICF_POP_CMP:
            ICPopRegs(tmpi, 1 << REG_RDX)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    if tmpi.ic_flags & ICF_PUSH_CMP:
        ICPushRegs(tmpi, 1 << REG_RAX)
    ICCopyTemplate(cc, tmpi, op, False, True, False, CN_INST)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFCmpEqu(tmpi, not_equ, rip):
    """ICFCmpEqu (BackFA.TC): F64 == and != with FCOMI, which gives ZF=1,
    PF=0 only for equal values (-0.0==0.0, NaN!=NaN)."""
    a1z = tmpi.arg1.type & MDF_IMM and not tmpi.arg1.disp
    a2z = tmpi.arg2.type & MDF_IMM and not tmpi.arg2.disp
    if not (tmpi.ic_flags & (ICF_PUSH_CMP | ICF_POP_CMP)) and (a1z or a2z):
        # Against 0.0 the bits without the sign bit tell: x==0.0 iff x<<1==0.
        if a2z:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        ICU24(tmpi, 0xC00148)      # ADD RAX,RAX
        ICU24(tmpi, 0xC0950F if not_equ else 0xC0940F)   # SETNZ/SETZ AL
        ICU32(tmpi, 0xC0B60F48)    # MOVZX RAX,AL
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
        return
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    if tmpi.ic_flags & ICF_POP_CMP:
        ICPopRegs(tmpi, 1 << REG_RDX)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    if tmpi.ic_flags & ICF_PUSH_CMP:
        ICPushRegs(tmpi, 1 << REG_RAX)
    ICU16(tmpi, 0x5052)        # PUSH RDX PUSH RAX
    ICU24(tmpi, 0x2404DD)      # FLD U64 [RSP]
    ICU32(tmpi, 0x082444DD)    # FLD U64 8[RSP]
    ICU16(tmpi, 0xF1DF)        # FCOMIP ST0,ST1
    ICU16(tmpi, 0xD8DD)        # FSTP ST0
    if not_equ:
        ICU24(tmpi, 0xC0950F)  # SETNZ AL
        ICU24(tmpi, 0xC29A0F)  # SETP DL
        ICU16(tmpi, 0xD008)    # OR AL,DL
    else:
        ICU24(tmpi, 0xC0940F)  # SETZ AL
        ICU24(tmpi, 0xC29B0F)  # SETNP DL
        ICU16(tmpi, 0xD020)    # AND AL,DL
    ICU32(tmpi, 0xC0B60F48)    # MOVZX RAX,AL
    ICU32(tmpi, 0x10C48348)    # ADD RSP,16
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICFModEqu(cc, tmpi, rip):
    """ICFModEqu (BackFA.TC): F64 %=."""
    p, q = Ref(), Ref()
    CmpSetFloatOpPushPop(cc, tmpi, p, q)
    dont_push_float, dont_pop_float = p.v, q.v
    a1m = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        if dont_push_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, a1m, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            if tmpi.arg1_type_pointed_to != RT_F64:
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, False, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, a1m, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            if tmpi.arg1_type_pointed_to != RT_F64:
                ICFCvt2(cc, tmpi, REG_RDX, MDF_REG + RT_I64, REG_RDX, 0, False, rip)
        # TODO: unpushable,unpop?  Not sure
        ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_MOD, False, False, False, CN_INST)
        if tmpi.arg1_type_pointed_to != RT_F64:
            ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, True, rip)
        ICMov(tmpi, a1m, tmpi.arg1.reg, tmpi.arg1.disp, MDF_REG + RT_I64, REG_RAX, 0, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  a1m, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        if dont_push_float:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, tmpi.arg1.type,
                  tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0, rip)
            if tmpi.arg1_type_pointed_to != RT_F64:
                ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, False, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, tmpi.arg1.type,
                  tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                  MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0, rip)
            if tmpi.arg1_type_pointed_to != RT_F64:
                ICFCvt2(cc, tmpi, REG_RDX, MDF_REG + RT_I64, REG_RDX, 0, False, rip)
        # TODO: unpushable,unpop?  Not sure
        ICCopyTemplate(cc, tmpi, CMP_TEMPLATE_MOD, False, False, False, CN_INST)
        if tmpi.arg1_type_pointed_to != RT_F64:
            ICFCvt2(cc, tmpi, REG_RAX, MDF_REG + RT_I64, REG_RAX, 0, True, rip)
        ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0,
              MDF_REG + RT_I64, REG_RAX, 0, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
