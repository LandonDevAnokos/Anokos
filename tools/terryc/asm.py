"""The x86 assembler for `asm {}` blocks: port of src/Compiler/Asm.TC.

PrsAsmBlk reads labels, asm keywords (ALIGN, ORG, DU8..DU64, DUP, IMPORT,
BINFILE, USE16/32/64, LIST/NOLIST) and instructions.  Each instruction's
operands are parsed by PrsAsmArg into aotc->arg1/arg2, then PrsAsmInst
tries every form of the opcode from OpCodes.DD (cmp.asm_hash) and emits
the shortest encoding.

Note on TerryC precedence, which several expressions here depend on:
`a&15>7` is `(a&15)>7`, `(r&7)<<3+5` is `((r&7)<<3)+5`, `x&0xF8+5` is
`(x&0xF8)+5`.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import vfs


def _copy_num(dst, src):
    """MemCpy(&dst,&src,sizeof(CAsmNum))"""
    dst.copy_from(src)


def PrsAsmImm(cc, arg):
    """PrsAsmImm (Asm.TC): an immediate/displacement expression.  If it
    references undefined labels its code is kept for AsmResolve."""
    if arg.imm_or_off_present:
        LexExcept(cc, "Already one immediate at ")
    arg.imm_or_off_present = True
    arg.num.local_asm_undef_hash = None
    arg.num.glbl_asm_undef_hash = None
    cc.asm_undef_hash = None
    cc.abs_cnts.set_i64(0)
    cc.flags &= ~(CCF_UNRESOLVED + CCF_LOCAL)
    mc = Ref(arg.num.machine_code)
    ok = IsLexExpression2Bin(cc, mc)
    arg.num.machine_code = mc.v
    if not ok:
        LexSkipEol(cc)
    else:
        if cc.abs_cnts.externs:
            LexExcept(cc, "Extern Not Allowed at ")
        if cc.flags & CCF_UNRESOLVED:
            if cc.flags & CCF_LOCAL:
                arg.num.local_asm_undef_hash = cc.asm_undef_hash
                cc.asm_undef_hash = None
            else:
                arg.num.glbl_asm_undef_hash = cc.asm_undef_hash
                cc.asm_undef_hash = None
        else:
            arg.num.i = Call(arg.num.machine_code)
            arg.num.glbl_asm_undef_hash = cc.asm_undef_hash
            cc.asm_undef_hash = None
            arg.num.machine_code = None
    return True


def _reset_arg(arg):
    """MemSet(arg,0,sizeof(CAsmArg))"""
    arg.num = CAsmNum()
    arg.seg = 0
    arg.size = 0
    arg.reg1 = 0
    arg.reg2 = 0
    arg.reg1_type = 0
    arg.reg2_type = 0
    arg.scale = 0
    arg.indirect = 0
    arg.imm_or_off_present = 0
    arg.just_seg = 0


def PrsAsmArg(cc, arg, rel):
    """PrsAsmArg (Asm.TC): one operand: register, segment prefix, size
    keyword, immediate, or [base+index*scale+disp]."""
    _reset_arg(arg)
    arg.seg = REG_NONE
    arg.reg1 = REG_NONE
    arg.reg2 = REG_NONE
    arg.scale = 1
    while True:
        direct_imm = False
        if cc.token == TK_IDENT:
            tmph = cc.hash_entry
            if tmph:
                if tmph.type & HTG_TYPE_MASK == HTT_REG:
                    tmpr = tmph
                    arg.reg1_type = tmpr.reg_type
                    rt_ = tmpr.reg_type
                    if rt_ in (REGT_R8, REGT_R16, REGT_R32, REGT_R64):
                        arg.size = {REGT_R8: 1, REGT_R16: 2, REGT_R32: 4, REGT_R64: 8}[rt_]
                        arg.reg1 = tmpr.reg_num
                        Lex(cc)
                        return
                    elif rt_ == REGT_SEG:
                        arg.seg = tmpr.reg_num
                        if Lex(cc) != ord(":"):
                            arg.just_seg = True
                            return
                        else:
                            Lex(cc)   # skip ":"
                    elif rt_ in (REGT_FSTK, REGT_MM, REGT_XMM):
                        arg.size = 8
                        arg.reg1 = tmpr.reg_num
                        Lex(cc)
                        return
                else:
                    if (tmph.type & HTG_TYPE_MASK == HTT_CLASS or
                            tmph.type & HTG_TYPE_MASK == HTT_INTERNAL_TYPE):
                        tmph1 = HashFind(cc.cur_str, cmp.asm_hash, HTT_ASM_KEYWORD)
                        if tmph1:
                            tmph = tmph1
                    if tmph.type & HTG_TYPE_MASK == HTT_ASM_KEYWORD:
                        k = tmph.user_data0
                        if k in (AKW_I8, AKW_U8):
                            arg.size = 1
                        elif k in (AKW_I16, AKW_U16):
                            arg.size = 2
                        elif k in (AKW_I32, AKW_U32):
                            arg.size = 4
                        elif k in (AKW_I64, AKW_U64):
                            arg.size = 8
                        else:
                            LexExcept(cc, "syntax error at ")
                        Lex(cc)   # skip keyword
                    else:
                        direct_imm = True
            else:
                direct_imm = True
        elif cc.token == ord("["):
            arg.indirect = True
            Lex(cc)   # skip [
            while cc.token and cc.token != ord("]"):
                indirect_imm = False
                if cc.token == TK_IDENT:
                    tmph = cc.hash_entry
                    if tmph:
                        if tmph.type & HTG_TYPE_MASK == HTT_REG and \
                                REGT_R16 <= tmph.reg_type <= REGT_R64:
                            tmpr = tmph
                            arg.reg2_type = tmpr.reg_type
                            if arg.reg1 == REG_NONE:
                                if tmpr.reg_num & 7 == REG_RSP:
                                    arg.reg1 = 4
                                    arg.reg2 = tmpr.reg_num
                                else:
                                    arg.reg1 = tmpr.reg_num
                            else:
                                arg.reg2 = tmpr.reg_num
                            Lex(cc)
                        else:
                            indirect_imm = True
                    else:
                        indirect_imm = True
                elif cc.token == ord("*"):
                    Lex(cc)
                    if cc.token != TK_I64:
                        LexExcept(cc, "Expecting scale factor at ")
                    arg.scale = cc.cur_i64
                    Lex(cc)   # skip scale
                    if arg.reg2 != REG_NONE:
                        arg.reg1, arg.reg2 = arg.reg2, arg.reg1
                        arg.reg1_type, arg.reg2_type = arg.reg2_type, arg.reg1_type
                elif cc.token == ord("+"):
                    Lex(cc)   # skip '+'
                else:
                    indirect_imm = True
                if indirect_imm:   # pa_asm_indirect_imm
                    PrsAsmImm(cc, arg)
                    arg.num.abs_cnts.copy_from(cc.abs_cnts)
            if cc.token != ord("]"):
                LexExcept(cc, "Missing ']' at ")
            Lex(cc)   # skip ]
            return
        else:
            direct_imm = True
        if direct_imm:   # pa_asm_direct_imm
            PrsAsmImm(cc, arg)
            arg.num.abs_cnts.copy_from(cc.abs_cnts)
            if arg.size <= 1 and not rel and arg.num.abs_cnts.as_i64() & 1:
                if cc.aotc.seg_size == 16:
                    arg.size = 2
                else:
                    arg.size = 4
            if cc.token != ord("["):
                return


def AsmMakeArgMask(cc, arg):
    """AsmMakeArgMask (Asm.TC): the set of ARGT_ operand types an operand
    can be encoded as."""
    aotc = cc.aotc
    res = 0
    if arg.just_seg:
        res = {0: 1 << ARGT_ES | 1 << ARGT_SREG, 1: 1 << ARGT_CS | 1 << ARGT_SREG,
               2: 1 << ARGT_SS | 1 << ARGT_SREG, 3: 1 << ARGT_DS | 1 << ARGT_SREG,
               4: 1 << ARGT_FS | 1 << ARGT_SREG, 5: 1 << ARGT_GS | 1 << ARGT_SREG}.get(arg.seg, 0)
        return res
    if arg.reg1_type == REGT_FSTK:
        if arg.reg1:
            res = 1 << ARGT_STI
        else:
            res = 1 << ARGT_ST0 | 1 << ARGT_STI
        return res
    res = cmp.size_arg_mask[arg.size]
    if aotc.seg_size == 64:
        res &= 0xFF0FFFFFFF

    if arg.reg1 != REG_NONE and arg.imm_or_off_present and not arg.num.i and \
            not arg.num.glbl_asm_undef_hash and not arg.num.local_asm_undef_hash:
        arg.imm_or_off_present = False   # Zero displacement

    if arg.reg2 != REG_NONE or arg.scale != 1:
        res &= 0x0000FF0000
        return res

    if arg.indirect:
        if arg.imm_or_off_present:
            res &= 0x00FFFF0000
        else:
            res &= 0x000FFF0000
    else:
        if arg.imm_or_off_present:
            res &= 0x000F000FFE
        else:
            res &= 0x3F0FFFF000
    if arg.seg != REG_NONE:
        res &= 0x00FFFF0000
    if arg.reg1 == REG_NONE:
        n = I64(arg.num.i)
        if arg.indirect:
            res &= 0x00FFFF0000
        elif n < 0:
            if n >= I8_MIN:
                res &= 0x8FE
            elif n >= I16_MIN:
                res &= 0x8EE
            elif n >= I32_MIN:
                res &= 0x8CE
            else:
                res &= 0x88E
        else:
            if n <= I8_MAX:
                res &= 0xFFE
            elif n <= U8_MAX:
                res &= 0xFEE
            elif n <= I16_MAX:
                res &= 0xEEE
            elif n <= U16_MAX:
                res &= 0xECE
            elif n <= I32_MAX:
                res &= 0xCCE
            elif n <= U32_MAX:
                res &= 0xC8E
            else:
                res &= 0x88E
    else:
        res &= 0x3F00FFF000
        if not arg.indirect:   # M8-M64
            res &= 0xFFFF0FFFFF
    if arg.reg1 == REG_RAX:
        res &= ~0x3000000000
    elif arg.reg1 == REG_RCX:
        res &= ~0x2F00000000
    elif arg.reg1 == REG_RDX:
        res &= ~0x1F00000000
    else:
        res &= ~0x3F00000000
    return res


def _abs_add(aotc, typ):
    tmpa = CAOTAbsAddr()
    tmpa.next = aotc.abss
    aotc.abss = tmpa
    tmpa.rip = aotc.rip
    tmpa.type = typ


def AsmStoreNum(cc, num2, cnt, U8_avail):
    """AsmStoreNum (Asm.TC): emit an immediate or displacement cnt times,
    recording unresolved references and relocations."""
    aotc = cc.aotc
    if not num2.imm_flag:
        num2.num.i = I64(num2.num.i - num2.rel)
    for i in range(cnt):
        undef = num2.num.local_asm_undef_hash or num2.num.glbl_asm_undef_hash
        if num2.U8_cnt == 1:
            if undef:
                AsmUnresolvedAdd(cc, num2.num.machine_code, IET_REL_I8 + num2.imm_flag,
                                 aotc.rip, num2.rel, num2.num.local_asm_undef_hash,
                                 num2.num.glbl_asm_undef_hash, cc.lex_include_stk.line_num,
                                 U8_avail)
            elif not num2.imm_flag and not (I8_MIN <= num2.num.i <= I8_MAX):
                LexExcept(cc, "Branch out of range at ")
            if num2.imm_flag:
                if num2.num.abs_cnts.abs_addres & 1:
                    _abs_add(aotc, AAT_ADD_U8)
            else:
                if num2.num.abs_cnts.c_addres & 1:
                    _abs_add(aotc, AAT_SUB_U8)
            AOTStoreCodeU8(cc, num2.num.i)
        else:
            if num2.U8_cnt == 2:
                if undef:
                    AsmUnresolvedAdd(cc, num2.num.machine_code, IET_REL_I16 + num2.imm_flag,
                                     aotc.rip, num2.rel, num2.num.local_asm_undef_hash,
                                     num2.num.glbl_asm_undef_hash, cc.lex_include_stk.line_num,
                                     U8_avail)
                elif not num2.imm_flag and not (I16_MIN <= num2.num.i <= I16_MAX):
                    LexExcept(cc, "Branch out of range at ")
                if num2.imm_flag:
                    if num2.num.abs_cnts.abs_addres & 1:
                        _abs_add(aotc, AAT_ADD_U16)
                else:
                    if num2.num.abs_cnts.c_addres & 1:
                        _abs_add(aotc, AAT_SUB_U16)
                AOTStoreCodeU8(cc, u8_at(num2.num.i, 0))
                AOTStoreCodeU8(cc, u8_at(num2.num.i, 1))
            elif num2.U8_cnt == 4:
                if undef:
                    AsmUnresolvedAdd(cc, num2.num.machine_code, IET_REL_I32 + num2.imm_flag,
                                     aotc.rip, num2.rel, num2.num.local_asm_undef_hash,
                                     num2.num.glbl_asm_undef_hash, cc.lex_include_stk.line_num,
                                     U8_avail)
                elif not num2.imm_flag and not (I32_MIN <= num2.num.i <= I32_MAX):
                    LexExcept(cc, "Branch out of range at ")
                if num2.imm_flag:
                    if num2.num.abs_cnts.abs_addres & 1:
                        _abs_add(aotc, AAT_ADD_U32)
                else:
                    if num2.num.abs_cnts.c_addres & 1:
                        _abs_add(aotc, AAT_SUB_U32)
                AOTStoreCodeU32(cc, num2.num.i)
            elif num2.U8_cnt == 8:
                if undef:
                    AsmUnresolvedAdd(cc, num2.num.machine_code, IET_REL_I64 + num2.imm_flag,
                                     aotc.rip, num2.rel, num2.num.local_asm_undef_hash,
                                     num2.num.glbl_asm_undef_hash, cc.lex_include_stk.line_num,
                                     U8_avail)
                if num2.imm_flag:
                    if num2.num.abs_cnts.abs_addres & 1:
                        _abs_add(aotc, AAT_ADD_U64)
                else:
                    if num2.num.abs_cnts.c_addres & 1:
                        _abs_add(aotc, AAT_SUB_U64)
                AOTStoreCodeU64(cc, num2.num.i)
            if U8_avail and not num2.num.local_asm_undef_hash and \
                    not num2.num.glbl_asm_undef_hash and \
                    not num2.imm_flag and -124 <= num2.num.i <= 123:
                LexWarn(cc, "could use I8 displacement at ")
                return False
    return True


asm_seg_prefixes = [0x26, 0x2E, 0x36, 0x3E, 0x64, 0x65]


def _rex_needed(aotc, ins, tmpins, tmpa1, tmpa2):
    """The REX-byte condition PrsAsmInst uses for sizing and emitting.
    (TerryC reads tmpa1/tmpa2 of the last form tried here, kept as is.)"""
    return (aotc.seg_size == 64 and ins.REX & 0x40 == 0x40 and
            (ins.REX != 0x40 or ins.has_REX) and
            (ins.REX & 7 or not (tmpins.flags & IEF_REX_ONLY_R8_R15 or
                                 (tmpins.flags & IEF_REX_XOR_LIKE and tmpa1.reg1 == tmpa2.reg1 and
                                  ins.ModrM & 0xC0 == 0xC0))))


def _set_rm_reg(cur, reg, rex_bit):
    """The repeated `if (r&15>7) cur.REX|=bit; if (r>=20) cur.has_REX=TRUE;`"""
    if reg & 15 > 7:
        cur.REX |= rex_bit
    if reg >= 20:   # RBPu8,RSPu8,RSIu8,RDIu8?
        cur.has_REX = True


def PrsAsmInst(cc, tmpo, argcnt):
    """PrsAsmInst (Asm.TC): pick the shortest form of opcode tmpo that
    matches the operands in aotc->arg1/arg2 and emit it."""
    aotc = cc.aotc
    U8_avail = False
    found_second_possible = False
    best = CAsmIns()
    best.U8_cnt = 255
    cur = CAsmIns()
    tmpa1 = aotc.arg1
    tmpa2 = aotc.arg2
    if argcnt > 0:
        arg1mask = AsmMakeArgMask(cc, aotc.arg1)
    else:
        arg1mask = 1
    if argcnt > 1:
        arg2mask = AsmMakeArgMask(cc, aotc.arg2)
    else:
        arg2mask = 1
    for i in range(tmpo.inst_entry_cnt):
        tmpins = tmpo.ins[i]
        if tmpins.arg1 == ARGT_REL8 or tmpins.arg2 == ARGT_REL8:
            U8_avail = True
        if not (Bt(arg1mask, tmpins.arg1) and Bt(arg2mask, tmpins.arg2) and
                (not (tmpins.flags & IEF_NOT_IN_64_BIT) or aotc.seg_size != 64)):
            continue
        cur = CAsmIns()
        cur.tmpins = tmpins
        ModrM_complete = False
        cur.is_dft = ToBool(tmpins.flags & IEF_DFT)
        if aotc.seg_size == 64:
            if tmpins.flags & IEF_48_REX:
                cur.REX = 0x48
            else:
                cur.REX = 0x40
        cur.disp.imm_flag = True
        cur.imm.imm_flag = True
        om = tmpins.opcode_modifier
        arg1 = tmpins.arg1
        arg2 = tmpins.arg2
        tmpa1 = aotc.arg1
        tmpa2 = aotc.arg2
        cur.last_opcode_U8 = tmpins.opcode[tmpins.opcode_cnt - 1]

        if tmpins.slash_val < 8:
            cur.ModrM |= tmpins.slash_val << 3
            cur.has_ModrM = True

        if (aotc.seg_size == 16 and tmpins.flags & IEF_OP_SIZE32) or \
                (aotc.seg_size != 16 and tmpins.flags & IEF_OP_SIZE16):
            cur.has_operand_prefix = True

        if om == OM_IB:
            cur.imm.U8_cnt = 1
        elif om == OM_IW:
            cur.imm.U8_cnt = 2
        elif om == OM_ID:
            cur.imm.U8_cnt = 4

        if om == OM_CB:
            cur.imm.U8_cnt = 1
            cur.imm.imm_flag = False
        elif om == OM_CW:
            cur.imm.U8_cnt = 2
            cur.imm.imm_flag = False
        elif om == OM_CD:
            cur.imm.U8_cnt = 4
            cur.imm.imm_flag = False

        if argcnt == 1:
            if best.U8_cnt != 255 and not found_second_possible and not best.is_dft:
                found_second_possible = True
                if not aotc.arg1.size:
                    PrintWarn("no size specified at %s,%04d\n" % (
                        cc.lex_include_stk.full_name.decode("latin-1"),
                        cc.lex_include_stk.line_num - 1))
            if tmpins.flags & IEF_PLUS_OPCODE:
                if tmpins.slash_val == SV_R_REG:
                    cur.last_opcode_U8 |= tmpa1.reg1 & 7
                    _set_rm_reg(cur, tmpa1.reg1, 1)
                else:   # SV_I_REG
                    if tmpa1.reg1_type == REGT_FSTK:
                        cur.last_opcode_U8 += tmpa1.reg1
            if arg1 == ARGT_R64 or arg1 == ARGT_RM64 or arg1 == ARGT_M64:
                cur.REX |= 8
            if ARGT_RM8 <= arg1 <= ARGT_RM64 or ARGT_M8 <= arg1 <= ARGT_M64:
                if aotc.seg_size == 16:
                    cur.has_addr_prefix = True
                cur.has_ModrM = True
                if tmpa1.imm_or_off_present and tmpa1.indirect and tmpa1.reg1 == REG_NONE:
                    cur.ModrM = cur.ModrM + 5
                    _copy_num(cur.disp.num, tmpa1.num)
                    cur.disp.U8_cnt = 4
                    if aotc.seg_size == 64:
                        cur.disp.imm_flag = False
                else:
                    if tmpa1.reg2 == REG_NONE and tmpa1.scale == 1:
                        cur.ModrM |= tmpa1.reg1 & 7
                        _set_rm_reg(cur, tmpa1.reg1, 1)
                    else:
                        cur.ModrM |= 4
                        cur.has_SIB = True
                        if tmpa1.scale == 1:
                            cur.SIB = 0
                        elif tmpa1.scale == 2:
                            cur.SIB = 0x40
                        elif tmpa1.scale == 4:
                            cur.SIB = 0x80
                        elif tmpa1.scale == 8:
                            cur.SIB = 0xC0
                        if tmpa1.reg2 == REG_NONE:
                            ModrM_complete = True
                            cur.SIB |= ((tmpa1.reg1 & 7) << 3) + REG_RBP
                            _set_rm_reg(cur, tmpa1.reg1, 2)
                            _copy_num(cur.disp.num, tmpa1.num)
                            cur.disp.U8_cnt = 4
                        else:
                            cur.SIB |= ((tmpa1.reg1 & 7) << 3) + (tmpa1.reg2 & 7)
                            _set_rm_reg(cur, tmpa1.reg1, 2)
                            _set_rm_reg(cur, tmpa1.reg2, 1)
                            if tmpa1.reg2 & 7 == REG_RBP and not tmpa1.imm_or_off_present and tmpa1.indirect:
                                cur.ModrM |= 0x40
                                cur.disp.U8_cnt = 1
                                ModrM_complete = True
                    if not ModrM_complete:
                        if tmpa1.imm_or_off_present:
                            _copy_num(cur.disp.num, tmpa1.num)
                            if not cur.disp.num.machine_code and I8_MIN <= cur.disp.num.i <= I8_MAX:
                                cur.ModrM |= 0x40
                                cur.disp.U8_cnt = 1
                            elif aotc.seg_size == 16:
                                cur.ModrM |= 0x80
                                cur.disp.U8_cnt = 2
                            else:
                                cur.ModrM |= 0x80
                                cur.disp.U8_cnt = 4
                        elif not tmpa1.indirect:
                            cur.has_addr_prefix = False
                            cur.ModrM |= 0xC0
                        else:
                            if tmpa1.reg1 & 7 == REG_RBP:
                                cur.ModrM |= 0x40
                                cur.disp.U8_cnt = 1
            elif ARGT_REL8 <= arg1 <= ARGT_REL32 or ARGT_IMM8 <= arg1 <= ARGT_IMM64 or \
                    ARGT_UIMM8 <= arg1 <= ARGT_UIMM64:
                if arg1 == ARGT_IMM64 or arg2 == ARGT_UIMM64:
                    cur.REX |= 8
                _copy_num(cur.imm.num, tmpa1.num)
        elif argcnt == 2:
            if best.U8_cnt != 255 and not found_second_possible and not best.is_dft:
                found_second_possible = True
                if not aotc.arg1.size and not aotc.arg2.size:
                    PrintWarn("no size specified at %s,%04d\n" % (
                        cc.lex_include_stk.full_name.decode("latin-1"),
                        cc.lex_include_stk.line_num - 1))
            if tmpins.flags & IEF_PLUS_OPCODE:
                if tmpins.slash_val == SV_R_REG:
                    if ARGT_AL <= arg1 <= ARGT_RAX:
                        cur.last_opcode_U8 |= tmpa2.reg1 & 7
                        _set_rm_reg(cur, tmpa2.reg1, 1)
                    else:
                        cur.last_opcode_U8 |= tmpa1.reg1 & 7
                        _set_rm_reg(cur, tmpa1.reg1, 1)
                else:   # SV_I_REG
                    if tmpa1.reg1_type == REGT_FSTK:
                        cur.last_opcode_U8 |= tmpa1.reg1
                    if tmpa2.reg1_type == REGT_FSTK:
                        cur.last_opcode_U8 |= tmpa2.reg1
            if arg1 == ARGT_RM64 or arg2 == ARGT_RM64 or arg1 == ARGT_M64 or \
                    arg2 == ARGT_M64 or arg1 == ARGT_R64 or arg2 == ARGT_R64:
                cur.REX |= 8
            if ARGT_RM8 <= arg1 <= ARGT_RM64 or ARGT_RM8 <= arg2 <= ARGT_RM64 or \
                    ARGT_M8 <= arg1 <= ARGT_M64 or ARGT_M8 <= arg2 <= ARGT_M64:
                if aotc.seg_size == 16:
                    cur.has_addr_prefix = True
                cur.has_ModrM = True
                if ARGT_RM8 <= arg2 <= ARGT_RM64 or ARGT_M8 <= arg2 <= ARGT_M64:
                    tmpa1 = aotc.arg2
                    tmpa2 = aotc.arg1
                if tmpins.slash_val == SV_R_REG:
                    if tmpa2.just_seg:
                        cur.ModrM |= tmpa2.seg << 3
                    else:
                        if tmpa2.reg1 == REG_NONE:
                            cur.ModrM |= (tmpa1.reg1 & 7) << 3
                            _set_rm_reg(cur, tmpa1.reg1, 4)
                        else:
                            cur.ModrM |= (tmpa2.reg1 & 7) << 3
                            _set_rm_reg(cur, tmpa2.reg1, 4)
                if tmpa1.reg2 == REG_NONE and tmpa1.scale == 1:
                    if tmpa1.reg1 != REG_NONE:
                        cur.ModrM |= tmpa1.reg1 & 7
                        _set_rm_reg(cur, tmpa1.reg1, 1)
                else:
                    cur.ModrM |= 4
                    cur.has_SIB = True
                    if tmpa1.scale == 1:
                        cur.SIB = 0
                    elif tmpa1.scale == 2:
                        cur.SIB = 0x40
                    elif tmpa1.scale == 4:
                        cur.SIB = 0x80
                    elif tmpa1.scale == 8:
                        cur.SIB = 0xC0
                    if tmpa1.reg2 == REG_NONE:
                        ModrM_complete = True
                        cur.SIB |= ((tmpa1.reg1 & 7) << 3) + 5
                        _set_rm_reg(cur, tmpa1.reg1, 2)
                        _copy_num(cur.disp.num, tmpa1.num)
                        cur.disp.U8_cnt = 4
                    else:
                        cur.SIB |= ((tmpa1.reg1 & 7) << 3) + (tmpa1.reg2 & 7)
                        _set_rm_reg(cur, tmpa1.reg1, 2)
                        _set_rm_reg(cur, tmpa1.reg2, 1)
                        if tmpa1.reg2 & 7 == REG_RBP and not tmpa1.imm_or_off_present and tmpa1.indirect:
                            cur.ModrM |= 0x40
                            cur.disp.U8_cnt = 1
                            ModrM_complete = True
                if not ModrM_complete:
                    if tmpa1.imm_or_off_present and tmpa1.indirect and tmpa1.reg1 == REG_NONE:
                        cur.ModrM = (cur.ModrM & 0xF8) + 5
                        _copy_num(cur.disp.num, tmpa1.num)
                        cur.disp.U8_cnt = 4
                        if aotc.seg_size == 64:
                            cur.disp.imm_flag = False
                    else:
                        if tmpa1.imm_or_off_present:
                            _copy_num(cur.disp.num, tmpa1.num)
                            if not cur.disp.num.machine_code and I8_MIN <= cur.disp.num.i <= I8_MAX:
                                cur.ModrM |= 0x40
                                cur.disp.U8_cnt = 1
                            elif aotc.seg_size == 16:
                                cur.ModrM |= 0x80
                                cur.disp.U8_cnt = 2
                            else:
                                cur.ModrM |= 0x80
                                cur.disp.U8_cnt = 4
                        elif not tmpa1.indirect:
                            cur.has_addr_prefix = False
                            cur.ModrM |= 0xC0
                        else:
                            if tmpa1.reg1 & 7 == REG_RBP:
                                cur.ModrM |= 0x40
                                cur.disp.U8_cnt = 1
            elif ARGT_MOFFS8 <= arg1 <= ARGT_MOFFS64:
                _copy_num(cur.disp.num, tmpa1.num)
                if aotc.seg_size == 16:
                    cur.disp.U8_cnt = 2
                else:
                    cur.disp.U8_cnt = 4
                cur.has_addr_prefix = False
            elif ARGT_MOFFS8 <= arg2 <= ARGT_MOFFS64:
                _copy_num(cur.disp.num, tmpa2.num)
                if aotc.seg_size == 16:
                    cur.disp.U8_cnt = 2
                else:
                    cur.disp.U8_cnt = 4
                cur.has_addr_prefix = False
            elif ARGT_IMM8 <= arg1 <= ARGT_IMM64 or ARGT_UIMM8 <= arg1 <= ARGT_UIMM64:
                _copy_num(cur.imm.num, tmpa1.num)
                if arg1 == ARGT_IMM8 or arg1 == ARGT_UIMM8:
                    cur.imm.U8_cnt = 1
                elif arg1 == ARGT_IMM16 or arg1 == ARGT_UIMM16:
                    cur.imm.U8_cnt = 2
                elif arg1 == ARGT_IMM32 or arg1 == ARGT_UIMM32:
                    cur.imm.U8_cnt = 4
                else:
                    cur.imm.U8_cnt = 8
                    cur.REX |= 8
            if ARGT_IMM8 <= arg2 <= ARGT_IMM64 or ARGT_UIMM8 <= arg2 <= ARGT_UIMM64:
                _copy_num(cur.imm.num, tmpa2.num)
                if arg2 == ARGT_IMM8 or arg2 == ARGT_UIMM8:
                    cur.imm.U8_cnt = 1
                elif arg2 == ARGT_IMM16 or arg2 == ARGT_UIMM16:
                    cur.imm.U8_cnt = 2
                elif arg2 == ARGT_IMM32 or arg2 == ARGT_UIMM32:
                    cur.imm.U8_cnt = 4
                    if tmpins.flags & IEF_REX_ONLY_R8_R15 and arg2 == ARGT_UIMM32:
                        cur.REX &= ~8
                else:
                    cur.imm.U8_cnt = 8
                    cur.REX |= 8
        cur.U8_cnt = tmpins.opcode_cnt + cur.disp.U8_cnt + cur.imm.U8_cnt
        if cur.has_ModrM:
            cur.U8_cnt += 1
        if cur.has_SIB:
            cur.U8_cnt += 1
        if _rex_needed(aotc, cur, tmpins, tmpa1, tmpa2):
            cur.U8_cnt += 1
        if cur.U8_cnt < best.U8_cnt and \
                not (tmpins.flags & IEF_DONT_SWITCH_MODES and
                     (cur.has_addr_prefix or cur.has_operand_prefix)):
            best.copy_from(cur)
    if best.U8_cnt < 255:
        tmpins = best.tmpins
        seg = REG_NONE
        if argcnt > 1 and aotc.arg2.seg != REG_NONE and not aotc.arg2.just_seg:
            seg = aotc.arg2.seg
        elif argcnt > 0 and aotc.arg1.seg != REG_NONE and not aotc.arg1.just_seg:
            seg = aotc.arg1.seg
        if seg != REG_NONE:
            AOTStoreCodeU8(cc, asm_seg_prefixes[seg])
        if best.has_operand_prefix:
            AOTStoreCodeU8(cc, OC_OP_SIZE_PREFIX)   # Operand size override
        if best.has_addr_prefix or (aotc.seg_size == 16 and best.has_SIB):
            AOTStoreCodeU8(cc, OC_ADDR_SIZE_PREFIX)   # Address size override
        if _rex_needed(aotc, best, tmpins, tmpa1, tmpa2):
            AOTStoreCodeU8(cc, best.REX)
        for j in range(tmpins.opcode_cnt - 1):
            AOTStoreCodeU8(cc, tmpins.opcode[j])
        AOTStoreCodeU8(cc, best.last_opcode_U8)

        if best.has_ModrM:
            AOTStoreCodeU8(cc, best.ModrM)
        if best.has_SIB:
            AOTStoreCodeU8(cc, best.SIB)

        if best.disp.U8_cnt:
            best.disp.rel = aotc.rip + best.disp.U8_cnt + best.imm.U8_cnt
            if not AsmStoreNum(cc, best.disp, 1, U8_avail):
                return False

        if best.imm.U8_cnt:
            best.imm.rel = aotc.rip + best.imm.U8_cnt
            if not AsmStoreNum(cc, best.imm, 1, U8_avail):
                return False
        if tmpins.flags & IEF_ENDING_ZERO:   # ENTER inst
            AOTStoreCodeU8(cc, 0)
        return True
    LexExcept(cc, "Invalid inst at ")


def PrsAsmDefine(cc, U8_cnt):
    """PrsAsmDefine (Asm.TC): DU8/DU16/DU32/DU64 data, strings and DUP()."""
    i = 0
    dup_val = 0
    num2 = CAsmNum2()
    num2.U8_cnt = U8_cnt
    while cc.token and cc.token != ord(";"):
        num2.num.local_asm_undef_hash = None
        num2.num.glbl_asm_undef_hash = None
        if cc.token == TK_STR:
            ptr = cc.cur_str
            i = cc.cur_str_len - 1
            for k in range(i):
                AOTStoreCodeU8(cc, ptr[k] if k < len(ptr) else 0)
            i = -1
            Lex(cc)   # Skip Str
        else:
            is_dup = False
            cc.abs_cnts.set_i64(0)
            cc.asm_undef_hash = None
            cc.flags &= ~(CCF_UNRESOLVED + CCF_LOCAL)
            mc = Ref(num2.num.machine_code)
            ok = IsLexExpression2Bin(cc, mc)
            num2.num.machine_code = mc.v
            if not ok:
                LexSkipEol(cc)
            else:
                if cc.abs_cnts.externs:
                    LexExcept(cc, "Extern Not Allowed at ")
                if cc.flags & CCF_UNRESOLVED:
                    if cc.flags & CCF_LOCAL:
                        num2.num.local_asm_undef_hash = cc.asm_undef_hash
                        cc.asm_undef_hash = None
                    else:
                        num2.num.glbl_asm_undef_hash = cc.asm_undef_hash
                        cc.asm_undef_hash = None
                else:
                    i = Call(num2.num.machine_code)
            if cc.token == TK_IDENT and cc.hash_entry:
                if cc.hash_entry.type & HTT_ASM_KEYWORD and cc.hash_entry.user_data0 == AKW_DUP:
                    is_dup = True
                    if Lex(cc) != ord("("):
                        LexExcept(cc, "Expecting '(' at ")
                    Lex(cc)   # skip (
                    dup_val = AsmLexExpression(cc)
                    if cc.token != ord(")"):
                        LexExcept(cc, "Expecting ')' at ")
                    Lex(cc)   # SKIP )
            num2.rel = 0
            num2.imm_flag = True
            num2.num.abs_cnts.copy_from(cc.abs_cnts)
            if is_dup:
                if num2.num.local_asm_undef_hash or num2.num.glbl_asm_undef_hash:
                    LexExcept(cc, "Undefined DUP cnt at ")
                num2.num.i = dup_val
                AsmStoreNum(cc, num2, i, False)
            else:
                num2.num.i = i
                AsmStoreNum(cc, num2, 1, False)
        if cc.token == ord(","):
            Lex(cc)
    if cc.token != ord(";"):
        LexExcept(cc, "Missing ';' at")
    Lex(cc)


def PrsBinFile(cc):
    """PrsBinFile (Asm.TC): BINFILE "name"; includes a file's bytes."""
    if cc.token != TK_STR:
        LexExcept(cc, "Expecting string at ")
    st = vfs.ExtDft(cc.cur_str, b"BIN")
    buf = vfs.FileRead(st)
    if buf is None:
        buf = b""
    for b in buf:
        AOTStoreCodeU8(cc, b)
    if Lex(cc) != ord(";"):
        LexExcept(cc, "Missing ';' at")
    Lex(cc)


def _ceil_u64(n, a):
    """CeilU64: n rounded up to a multiple of a."""
    return (n + a - 1) // a * a


def PrsAsmBlk(cc, cmp_flags):
    """PrsAsmBlk (Asm.TC): an `asm {}` block (or one instruction with
    CMPF_ONE_ASM_INS)."""
    aotc = cc.aotc
    old_flags = cc.flags & CCF_ASM_EXPRESSIONS
    aotc.seg_size = 64
    cc.flags |= CCF_ASM_EXPRESSIONS
    if not (cmp_flags & CMPF_ONE_ASM_INS):
        if cc.token != ord("{"):
            LexExcept(cc, "Expecting '{' at ")
        Lex(cc)
    while cc.token and cc.token != ord("}"):
        AsmLineLst(cc)
        if Bt(cc.opts, OPTf_ARM64) and PrsArm64Ins(cc):
            pass   # ARM64 instruction (PrsArm64Ins)
        elif cc.token == TK_IDENT and cc.hash_entry:
            he = cc.hash_entry
            if he.type & HTT_ASM_KEYWORD:
                i = he.user_data0
                Lex(cc)   # skip keyword
                if i == AKW_IMPORT:
                    while cc.token and cc.token != ord(";"):
                        if cc.token != TK_IDENT:
                            LexExcept(cc, "Expecting identifier at ")
                        else:
                            tmpex = CHashExport()
                            tmpex.str = cc.cur_str
                            cc.cur_str = None
                            tmpex.type = HTT_EXPORT_SYS_SYM | HTF_UNRESOLVED
                            HashAdd(tmpex, cc.htc.glbl_hash_table)
                            tmpex.type |= HTF_IMPORT
                            if Lex(cc) == ord(","):
                                Lex(cc)   # skip ','
                    if cc.token != ord(";"):
                        LexExcept(cc, "Missing ';' at")
                    Lex(cc)   # skip ';'
                elif i == AKW_ORG:
                    if cc.htc.local_var_lst:
                        LexExcept(cc, "ORG not allowed in fun asm blk ")
                    if aotc.org != INVALID_PTR:
                        LexExcept(cc, "Just one org allowed ")
                    if aotc.rip:
                        LexExcept(cc, "ORG must be at beginning ")
                    aotc.org = AsmLexExpression(cc)
                elif i == AKW_ALIGN:
                    if cc.htc.local_var_lst:
                        LexExcept(cc, "ALIGN not allowed in fun asm blk ")
                    i = AsmLexExpression(cc)
                    j = Bsf(i)
                    if not i or j != Bsr(i):
                        LexExcept(cc, "ALIGN must be power of two at ")
                    if not (cc.flags & CCF_AOT_COMPILE) and i > 8:
                        LexExcept(cc, "In JIT mode, max ALIGN is 8 ")
                    if j > aotc.max_align_bits:
                        aotc.max_align_bits = j
                    i = _ceil_u64(aotc.rip, i)
                    if cc.token != ord(","):
                        LexExcept(cc, "Expecting ',' at ")
                    Lex(cc)
                    k = AsmLexExpression(cc)
                    for j in range(aotc.rip, i):
                        AOTStoreCodeU8(cc, k)
                elif i == AKW_DU8:
                    PrsAsmDefine(cc, 1)
                elif i == AKW_DU16:
                    PrsAsmDefine(cc, 2)
                elif i == AKW_DU32:
                    PrsAsmDefine(cc, 4)
                elif i == AKW_DU64:
                    PrsAsmDefine(cc, 8)
                elif i == AKW_BINFILE:
                    PrsBinFile(cc)
                elif i == AKW_LIST:
                    aotc.lst = True
                elif i == AKW_NOLIST:
                    aotc.lst = False
                elif i == AKW_USE16:
                    aotc.seg_size = 16
                elif i == AKW_USE32:
                    aotc.seg_size = 32
                elif i == AKW_USE64:
                    aotc.seg_size = 64
                else:
                    LexExcept(cc, "Syntax error at ")
            elif he.type & HTT_OPCODE:
                if Bt(cc.opts, OPTf_ARM64):
                    LexExcept(cc, "x86 instruction in ARM64 code at ")
                tmpo = he
                Lex(cc)   # skip opcode
                argcnt = 0
                if tmpo.ins[0].arg1:
                    argcnt += 1
                    if ARGT_REL8 <= tmpo.ins[0].arg1 <= ARGT_REL32:
                        PrsAsmArg(cc, aotc.arg1, True)
                    else:
                        PrsAsmArg(cc, aotc.arg1, False)
                    if tmpo.ins[0].arg2:
                        argcnt += 1
                        if cc.token != ord(","):
                            LexExcept(cc, "Expecting ',' at ")
                        else:
                            Lex(cc)   # skip ','
                            if ARGT_REL8 <= tmpo.ins[0].arg2 <= ARGT_REL32:
                                PrsAsmArg(cc, aotc.arg2, True)
                            else:
                                PrsAsmArg(cc, aotc.arg2, False)
                PrsAsmInst(cc, tmpo, argcnt)
            elif he.type & HTT_EXPORT_SYS_SYM:
                if Btr(he, "type", HTf_UNRESOLVED):
                    if he.type & HTF_LOCAL:
                        he.val = aotc.rip
                        if Lex(cc) != ord(":"):
                            LexExcept(cc, "Expecting ':' at ")
                        Lex(cc)
                    else:
                        if he.type & HTF_IMPORT:
                            LexExcept(cc, "attempt to define import at ")
                        he.val = aotc.rip
                        next_last_label = he.str
                        Lex(cc)   # Skip cur_str
                        if cc.token != ord(":") and cc.token != TK_DBL_COLON:
                            LexExcept(cc, "Expecting ':' at ")
                        if cc.token == TK_DBL_COLON:
                            # Lex leaves cc->hash_entry alone for '::', so it
                            # is still the label's entry.
                            cc.hash_entry.type |= HTF_EXPORT
                            HashSrcFileSet(cc, cc.hash_entry)
                            AOTLocalsResolve(cc)
                            aotc.last_label = next_last_label
                        Lex(cc)
                elif he.val == aotc.rip:
                    Lex(cc)   # Skip cur_str
                    if cc.token != ord(":") and cc.token != TK_DBL_COLON:
                        LexExcept(cc, "Expecting ':' at ")
                    Lex(cc)
                else:
                    LexExcept(cc, "Redefinition at ")
            else:
                LexExcept(cc, "Syntax error at ")
        elif cc.token == TK_IDENT:
            tmpex = CHashExport()
            tmpex.str = cc.cur_str
            cc.cur_str = None
            tmpex.type = HTT_EXPORT_SYS_SYM
            tmpex.val = aotc.rip
            Lex(cc)   # Skip cur_str
            if cc.token != ord(":") and cc.token != TK_DBL_COLON:
                LexExcept(cc, "Expecting ':' at ")
            else:
                if tmpex.str[:2] == b"@@":
                    if cc.token == TK_DBL_COLON:
                        LexExcept(cc, "No local glbl exports at ")
                    HashAdd(tmpex, cc.htc.local_hash_table)
                else:
                    HashAdd(tmpex, cc.htc.glbl_hash_table)
                if cc.htc.local_var_lst:   # AsmBlk in fun? Also add goto-like label.
                    g_lb = COCGoToLabelFind(cc, tmpex.str)
                    if not g_lb:
                        g_lb = COCMiscNew(cc, CMT_ASM_LABEL)
                        g_lb.str = StrNew(tmpex.str)
                    elif g_lb.flags & CMF_DEFINED:
                        LexExcept(cc, "Duplicate goto label at ")
                    g_lb.type = CMT_ASM_LABEL
                    g_lb.flags |= CMF_DEFINED
                    g_lb.rip = aotc.rip
                    g_lb.use_cnt += 1   # Disable warning on unused labels.
                    ICAdd(cc, IC_LABEL, g_lb, None)
                if cc.token == TK_DBL_COLON:
                    tmpex.type |= HTF_EXPORT
                    HashSrcFileSet(cc, tmpex)
                    AOTLocalsResolve(cc)
                    aotc.last_label = tmpex.str
                Lex(cc)
        elif cc.token == ord(";"):
            Lex(cc)
        else:
            LexExcept(cc, "Syntax error at ")
        if cmp_flags & CMPF_ONE_ASM_INS:
            tmpo = cc.hash_entry
            if cc.token != TK_IDENT or not tmpo or not (tmpo.type & (HTT_OPCODE | HTT_ASM_KEYWORD)):
                break
    AOTLocalsResolve(cc)
    aotc.lst = False
    cc.flags &= (cc.flags & ~CCF_ASM_EXPRESSIONS) | old_flags
