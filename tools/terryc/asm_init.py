"""Opcode, register and keyword tables: port of src/Compiler/AsmInit.TC.

AsmHashLoad reads OpCodes.DD into cmp.asm_hash (keywords, asm keywords,
registers, opcodes) and adds the internal types (I0..F64).  The insertion
order matters: entries with the same name (the type U8 and the asm keyword
U8) share a bucket, and lookups take the first that matches the mask.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit
import vfs


def AsmPrsInsFlags(cc, tmpins):
    """AsmPrsInsFlags: the flag characters after an opcode's bytes."""
    while True:
        t = cc.token
        if t == TK_IDENT:
            i = LstMatch(cc.cur_str, b"NO\0CB\0CW\0CD\0CP\0IB\0IW\0ID\0")
            if i >= 0:
                tmpins.opcode_modifier = i
            else:
                return
        elif t == TK_I64:
            if cc.cur_i64 == 16:
                tmpins.flags |= IEF_OP_SIZE16
            elif cc.cur_i64 == 32:
                tmpins.flags |= IEF_OP_SIZE32
            else:
                return
        elif t in (ord("+"), ord("/")):
            if t == ord("+"):
                tmpins.flags |= IEF_PLUS_OPCODE
            if Lex(cc) == TK_I64 and cc.cur_i64 < 8:
                tmpins.slash_val = cc.cur_i64
            elif cc.token == TK_IDENT:
                if cc.cur_str == b"R":
                    tmpins.slash_val = SV_R_REG
                elif cc.cur_str == b"I":
                    tmpins.slash_val = SV_I_REG
                else:
                    return
            else:
                return
        elif t == ord("!"):
            tmpins.flags |= IEF_DONT_SWITCH_MODES
        elif t == ord("&"):
            tmpins.flags |= IEF_DFT
        elif t == ord("%"):
            tmpins.flags |= IEF_NOT_IN_64_BIT
        elif t == ord("="):
            tmpins.flags |= IEF_48_REX
        elif t == ord("`"):
            tmpins.flags |= IEF_REX_ONLY_R8_R15
        elif t == ord("^"):
            tmpins.flags |= IEF_REX_XOR_LIKE
        elif t == ord("*"):
            tmpins.flags |= IEF_STI_LIKE
        elif t == ord("$"):
            tmpins.flags |= IEF_ENDING_ZERO
        else:
            return
        Lex(cc)


def _size_of(j):
    if Bt(cmp.size_arg_mask[1], j):
        return 8
    if Bt(cmp.size_arg_mask[2], j):
        return 16
    if Bt(cmp.size_arg_mask[4], j):
        return 32
    if Bt(cmp.size_arg_mask[8], j):
        return 64
    return 0


def AsmHashLoad(opcodes_path):
    """AsmHashLoad: parse OpCodes.DD (a plain-text read, not a DolDoc)."""
    cmp.size_arg_mask[0] = 0x3FF0FFFFFE
    cmp.size_arg_mask[1] = 0x1110111112
    cmp.size_arg_mask[2] = 0x2220222224
    cmp.size_arg_mask[4] = 0x0440444448
    cmp.size_arg_mask[8] = 0x0880888880

    cmp.asm_hash = HashTableNew(1024)
    cmp.asm_hash.name = "asm_hash"

    data = open(opcodes_path, "rb").read()
    cc = CmpCtrlNew(data, 0, b"OpCodes.DD.Z")
    cc.htc.hash_table_lst = None
    Lex(cc)
    while cc.token:
        if cc.token != TK_IDENT:
            LexExcept(cc, "Expecting identifier at ")
        i = LstMatch(cc.cur_str, b"NONE\0R8\0R16\0R32\0R64\0SEG\0FSTK\0MM\0XMM\0OPCODE\0KEYWORD\0ASM_KEYWORD\0")
        if i <= 0:
            LexExcept(cc, "Unknown Stmt")
        Lex(cc)   # skip keyword
        if cc.token != TK_IDENT:
            LexExcept(cc, "Expecting identifier at ")
        if REGT_R8 <= i <= REGT_XMM:
            tmpr = CHashReg()
            tmpr.str = cc.cur_str
            cc.cur_str = None
            Lex(cc)   # skip keyword name
            if cc.token != TK_I64:
                LexExcept(cc, "Expecting int at ")
            tmpr.type = HTT_REG
            tmpr.reg_type = i
            tmpr.reg_num = cc.cur_i64 & 0xFF
            HashAdd(tmpr, cmp.asm_hash)
            Lex(cc)   # Skip INT
        elif i == 9:   # OPCODE
            if cc.token != TK_IDENT:
                LexExcept(cc, "Expecting opcode at ")
            tmpo = CHashOpcode()
            tmpo.type = HTT_OPCODE
            tmpo.inst_entry_cnt = 0
            tmpo.str = cc.cur_str
            cc.cur_str = None
            Lex(cc)   # Skip OPCODE
            while cc.token and cc.token != ord(";") and cc.token != ord(":"):
                tmpins = CInst()
                tmpo.ins.append(tmpins)
                tmpins.ins_entry_num = tmpo.inst_entry_cnt
                tmpo.inst_entry_cnt += 1
                tmpins.slash_val = SV_NONE   # Not zero!!
                while cc.token == TK_I64:
                    tmpins.opcode[tmpins.opcode_cnt] = cc.cur_i64 & 0xFF
                    tmpins.opcode_cnt += 1
                    Lex(cc)
                if cc.token == ord(","):
                    Lex(cc)
                elif cc.token != ord(";"):
                    LexExcept(cc, "Expecting ',' at ")
                AsmPrsInsFlags(cc, tmpins)
                tmpins.uasm_slash_val = tmpins.slash_val
                if tmpins.flags & IEF_STI_LIKE and tmpins.slash_val != SV_I_REG:
                    tmpins.uasm_slash_val = SV_STI_LIKE
                tmpins.arg1 = tmpins.arg2 = tmpins.size1 = tmpins.size2 = 0
                if cc.token == TK_IDENT:
                    j = cinit.DefineMatch(cc.cur_str, b"ST_ARG_TYPES")
                    tmpins.arg1 = j
                    tmpins.size1 = _size_of(j)
                    if Lex(cc) == TK_IDENT:
                        j = cinit.DefineMatch(cc.cur_str, b"ST_ARG_TYPES")
                        Lex(cc)
                        tmpins.arg2 = j
                        tmpins.size2 = _size_of(j)
            tmpo.use_cnt = 0
            if HashFind(tmpo.str, cmp.asm_hash, HTT_OPCODE):
                LexExcept(cc, "Duplicate OPCODE entry ")
            HashAdd(tmpo, cmp.asm_hash)
            # Parse aliases.
            if cc.token == ord(":"):
                while Lex(cc) == TK_IDENT:
                    tmpo2 = CHashOpcode()
                    tmpo2.type = tmpo.type
                    tmpo2.inst_entry_cnt = tmpo.inst_entry_cnt
                    tmpo2.oc_flags = tmpo.oc_flags | OCF_ALIAS
                    tmpo2.ins = tmpo.ins   # MAllocIdent copies the CInst array
                    tmpo2.str = cc.cur_str
                    cc.cur_str = None
                    if HashFind(tmpo2.str, cmp.asm_hash, HTT_OPCODE):
                        LexExcept(cc, "Duplicate OPCODE ALIAS entry ")
                    HashAdd(tmpo2, cmp.asm_hash)
        else:   # KEYWORD, ASM_KEYWORD
            tmph = CHashGeneric()
            tmph.str = cc.cur_str
            cc.cur_str = None
            Lex(cc)   # skip keyword name
            if cc.token != TK_I64:
                LexExcept(cc, "Expecting int at ")
            tmph.user_data0 = cc.cur_i64
            if i == 10:
                tmph.type = HTT_KEYWORD
            else:
                tmph.type = HTT_ASM_KEYWORD
            HashAdd(tmph, cmp.asm_hash)
            Lex(cc)   # Skip INT
        if cc.token != ord(";"):
            LexExcept(cc, "Missing ';' at")
        Lex(cc)   # Skip ';'
    for (t, size, name) in cinit.internal_types_table:
        tmpc = PrsClassNew()
        tmpc.type = HTT_INTERNAL_TYPE
        tmpc.raw_type = t
        tmpc.flags |= 1 << Cf_INTERNAL_TYPE
        tmpc.size = size
        tmpc.str = name
        HashAdd(tmpc, cmp.asm_hash)
        cmp.internal_types[tmpc.raw_type] = tmpc
    if Fs.hash_table is not None:
        Fs.hash_table.next = cmp.asm_hash
