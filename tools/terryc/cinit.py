"""Compiler tables: port of src/Compiler/CInit.TC (and CInit() of CMain.TC).

internal_types_table, intermediate_code_table, CmpLoadDefines,
CmpFillTables and CInit.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403

__export__ = ["intermediate_code_table", "internal_types_table", "define_lsts"]

INTERNAL_TYPES_NUM = 17

# CInternalType internal_types_table[]: (type, size, name)
internal_types_table = [
    (RT_I0, 0, b"I0i"), (RT_I0, 0, b"I0"), (RT_U0, 0, b"U0i"), (RT_U0, 0, b"U0"),
    (RT_I8, 1, b"I8i"), (RT_I8, 1, b"I8"), (RT_I8, 1, b"Bool"),
    (RT_U8, 1, b"U8i"), (RT_U8, 1, b"U8"),
    (RT_I16, 2, b"I16i"), (RT_U16, 2, b"U16i"),
    (RT_I32, 4, b"I32i"), (RT_U32, 4, b"U32i"),
    (RT_I64, 8, b"I64i"), (RT_U64, 8, b"U64i"),
    (RT_F64, 8, b"F64i"), (RT_F64, 8, b"F64"),
]

F, T = 0, 1
_ICS = [
    (IS_0_ARG, 0, IST_NULL, F, F, "END"),
    (IS_0_ARG, 0, IST_NULL, F, F, "NOP1"),
    (IS_1_ARG, 0, IST_NULL, F, F, "END_EXP"),
    (IS_0_ARG, 0, IST_NULL, F, F, "NOP2"),
    (IS_0_ARG, 0, IST_NULL, F, F, "LABEL"),
    (IS_0_ARG, 0, IST_NULL, F, F, "CALL_START"),
    (IS_0_ARG, 1, IST_NULL, F, F, "CALL_END"),
    (IS_0_ARG, 0, IST_NULL, F, F, "CALL_END2"),
    (IS_1_ARG, 0, IST_NULL, F, F, "RETURN_VAL"),
    (IS_0_ARG, 0, IST_NULL, F, F, "RETURN_VAL2"),
    (IS_0_ARG, 1, IST_NULL, F, F, "IMM_I64"),
    (IS_0_ARG, 1, IST_NULL, F, F, "IMM_F64"),
    (IS_0_ARG, 1, IST_NULL, F, T, "STR_CONST"),
    (IS_0_ARG, 1, IST_NULL, F, T, "ABS_ADDR"),
    (IS_0_ARG, 1, IST_NULL, F, T, "ADDR_IMPORT"),
    (IS_0_ARG, 1, IST_NULL, F, T, "HEAP_GLBL"),
    (IS_0_ARG, 1, IST_NULL, F, F, "SIZEOF"),
    (IS_0_ARG, 1, IST_NULL, F, F, "TYPE"),
    (IS_0_ARG, 1, IST_NULL, F, T, "GET_LABEL"),
    (IS_0_ARG, 1, IST_NULL, F, T, "RBP"),
    (IS_0_ARG, 1, IST_NULL, F, T, "REG"),
    (IS_0_ARG, 0, IST_NULL, F, T, "FS"),
    (IS_0_ARG, 1, IST_NULL, F, T, "MOV_FS"),
    (IS_0_ARG, 0, IST_NULL, F, T, "GS"),
    (IS_0_ARG, 1, IST_NULL, F, T, "MOV_GS"),
    (IS_0_ARG, 1, IST_NULL, F, T, "LEA"),
    (IS_0_ARG, 1, IST_NULL, F, T, "MOV"),
    (IS_1_ARG, 0, IST_NULL, F, F, "TO_I64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "TO_F64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "TO_BOOL"),
    (IS_1_ARG, 0, IST_NULL, F, F, "TOUPPER"),
    (IS_1_ARG, 1, IST_NULL, F, F, "HOLYC_TYPECAST"),
    (IS_1_ARG, 1, IST_NULL, F, T, "ADDR"),
    (IS_1_ARG, 1, IST_NULL, F, F, "COM"),
    (IS_1_ARG, 1, IST_NULL, F, F, "NOT"),
    (IS_1_ARG, 1, IST_NULL, F, F, "UNARY_MINUS"),
    (IS_1_ARG, 1, IST_DEREF, F, T, "DEREF"),
    (IS_1_ARG, 1, IST_DEREF, F, T, "DEREF_PP"),
    (IS_1_ARG, 1, IST_DEREF, F, T, "DEREF_MM"),
    (IS_1_ARG, 1, IST_DEREF, T, T, "_PP"),
    (IS_1_ARG, 1, IST_DEREF, T, T, "_MM"),
    (IS_1_ARG, 1, IST_DEREF, T, T, "PP_"),
    (IS_1_ARG, 1, IST_DEREF, T, T, "MM_"),
    (IS_2_ARG, 1, IST_NULL, F, F, "SHL"),
    (IS_2_ARG, 1, IST_NULL, F, F, "SHR"),
    (IS_1_ARG, 1, IST_ASSIGN, F, F, "SHL_CONST"),
    (IS_1_ARG, 1, IST_ASSIGN, F, F, "SHR_CONST"),
    (IS_2_ARG, 1, IST_NULL, F, F, "POWER"),
    (IS_2_ARG, 1, IST_NULL, T, F, "MUL"),
    (IS_2_ARG, 1, IST_NULL, T, F, "DIV"),
    (IS_2_ARG, 1, IST_NULL, F, F, "MOD"),
    (IS_2_ARG, 1, IST_NULL, F, F, "AND"),
    (IS_2_ARG, 1, IST_NULL, F, F, "OR"),
    (IS_2_ARG, 1, IST_NULL, F, F, "XOR"),
    (IS_2_ARG, 1, IST_NULL, T, F, "ADD"),
    (IS_2_ARG, 1, IST_NULL, T, F, "SUB"),
    (IS_1_ARG, 1, IST_ASSIGN, F, F, "ADD_CONST"),
    (IS_1_ARG, 1, IST_ASSIGN, F, F, "SUB_CONST"),
    (IS_2_ARG, 1, IST_CMP, F, F, "EQU_EQU"),
    (IS_2_ARG, 1, IST_CMP, F, F, "NOT_EQU"),
    (IS_2_ARG, 1, IST_CMP, F, F, "LESS"),
    (IS_2_ARG, 1, IST_CMP, F, F, "GREATER_EQU"),
    (IS_2_ARG, 1, IST_CMP, F, F, "GREATER"),
    (IS_2_ARG, 1, IST_CMP, F, F, "LESS_EQU"),
    (IS_0_ARG, 1, IST_NULL, F, F, "PUSH_CMP"),
    (IS_2_ARG, 1, IST_NULL, F, F, "AND_AND"),
    (IS_2_ARG, 1, IST_NULL, F, F, "OR_OR"),
    (IS_2_ARG, 1, IST_NULL, F, F, "XOR_XOR"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "ASSIGN"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "ASSIGN_PP"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "ASSIGN_MM"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "SHL_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "SHR_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "MUL_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "DIV_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "MOD_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "AND_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "OR_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "XOR_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "ADD_EQU"),
    (IS_2_ARG, 1, IST_ASSIGN, F, T, "SUB_EQU"),
    (IS_0_ARG, 0, IST_NULL, F, F, "JMP"),
    (IS_0_ARG, 0, IST_NULL, F, F, "SUB_CALL"),
    (IS_2_ARG, 0, IST_NULL, F, F, "SWITCH"),
    (IS_2_ARG, 0, IST_NULL, F, F, "NOBOUND_SWITCH"),
    (IS_V_ARG, 0, IST_NULL, F, F, "ADD_RSP"),
    (IS_V_ARG, 0, IST_NULL, F, F, "ADD_RSP1"),
    (IS_0_ARG, 0, IST_NULL, F, F, "ENTER"),
    (IS_0_ARG, 0, IST_ASSIGN, F, F, "PUSH_REGS"),
    (IS_0_ARG, 0, IST_ASSIGN, F, F, "POP_REGS"),
    (IS_0_ARG, 0, IST_NULL, F, F, "LEAVE"),
    (IS_0_ARG, 0, IST_NULL, F, F, "RET"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CALL"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CALL_INDIRECT"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CALL_INDIRECT2"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CALL_IMPORT"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CALL_EXTERN"),
    (IS_0_ARG, 0, IST_NULL, F, T, "ASM"),
    (IS_1_ARG, 0, IST_NULL, F, T, "PUSH"),
    (IS_0_ARG, 0, IST_NULL, F, T, "POP"),
    (IS_1_ARG, 0, IST_NULL, F, T, "CLFLUSH"),
    (IS_1_ARG, 0, IST_NULL, F, T, "INVLPG"),
    (IS_1_ARG, 0, IST_NULL, F, T, "IN_U8"),
    (IS_1_ARG, 0, IST_NULL, F, T, "IN_U16"),
    (IS_1_ARG, 0, IST_NULL, F, T, "IN_U32"),
    (IS_2_ARG, 0, IST_NULL, F, T, "OUT_U8"),
    (IS_2_ARG, 0, IST_NULL, F, T, "OUT_U16"),
    (IS_2_ARG, 0, IST_NULL, F, T, "OUT_U32"),
    (IS_0_ARG, 0, IST_NULL, F, T, "GET_RFLAGS"),
    (IS_0_ARG, 0, IST_NULL, F, T, "CARRY"),
    (IS_1_ARG, 0, IST_NULL, F, T, "SET_RFLAGS"),
    (IS_0_ARG, 0, IST_NULL, F, T, "GET_RAX"),
    (IS_1_ARG, 0, IST_NULL, F, T, "SET_RAX"),
    (IS_0_ARG, 0, IST_NULL, F, T, "GET_RBP"),
    (IS_1_ARG, 0, IST_NULL, F, T, "SET_RBP"),
    (IS_0_ARG, 0, IST_NULL, F, T, "GET_RSP"),
    (IS_1_ARG, 0, IST_NULL, F, T, "SET_RSP"),
    (IS_0_ARG, 1, IST_NULL, F, T, "RIP"),
    (IS_0_ARG, 0, IST_NULL, F, T, "RDTSC"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BT"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BTS"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BTR"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BTC"),
    (IS_2_ARG, 0, IST_NULL, F, T, "LBTS"),
    (IS_2_ARG, 0, IST_NULL, F, T, "LBTR"),
    (IS_2_ARG, 0, IST_NULL, F, T, "LBTC"),
    (IS_1_ARG, 0, IST_NULL, F, T, "BSF"),
    (IS_1_ARG, 0, IST_NULL, F, T, "BSR"),
    (IS_1_ARG, 0, IST_NULL, F, T, "QUE_INIT"),
    (IS_2_ARG, 0, IST_NULL, F, T, "QUE_INS"),
    (IS_2_ARG, 0, IST_NULL, F, T, "QUE_INS_REV"),
    (IS_1_ARG, 0, IST_NULL, F, T, "QUE_REM"),
    (IS_1_ARG, 0, IST_NULL, F, T, "STRLEN"),
    (IS_1_ARG, 0, IST_NULL, F, F, "BR_ZERO"),
    (IS_1_ARG, 0, IST_NULL, F, F, "BR_NOT_ZERO"),
    (IS_0_ARG, 0, IST_NULL, F, F, "BR_CARRY"),
    (IS_0_ARG, 0, IST_NULL, F, F, "BR_NOT_CARRY"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_EQU_EQU"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_NOT_EQU"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_LESS"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_GREATER_EQU"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_GREATER"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_LESS_EQU"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2EQU_EQU"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2NOT_EQU"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2LESS"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2GREATER_EQU"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2GREATER"),
    (IS_2_ARG, 1, IST_NULL, F, F, "BR_2LESS_EQU"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_AND_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_AND_NOT_ZERO"),
    (IS_1_ARG, 0, IST_DEREF, F, T, "BR_MM_ZERO"),
    (IS_1_ARG, 0, IST_DEREF, F, T, "BR_MM_NOT_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_AND_AND_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_AND_AND_NOT_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_OR_OR_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, F, "BR_OR_OR_NOT_ZERO"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_BT"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_BTS"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_BTR"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_BTC"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_NOT_BT"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_NOT_BTS"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_NOT_BTR"),
    (IS_2_ARG, 0, IST_NULL, F, T, "BR_NOT_BTC"),
    (IS_2_ARG, 0, IST_NULL, F, T, "SWAP_U8"),
    (IS_2_ARG, 0, IST_NULL, F, T, "SWAP_U16"),
    (IS_2_ARG, 0, IST_NULL, F, T, "SWAP_U32"),
    (IS_2_ARG, 0, IST_NULL, F, T, "SWAP_U64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "ABS_I64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "SIGN_I64"),
    (IS_2_ARG, 0, IST_NULL, F, F, "I64_MIN"),
    (IS_2_ARG, 0, IST_NULL, F, F, "U64_MIN"),
    (IS_2_ARG, 0, IST_NULL, F, F, "I64_MAX"),
    (IS_2_ARG, 0, IST_NULL, F, F, "U64_MAX"),
    (IS_2_ARG, 0, IST_NULL, F, F, "MOD_U64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "SQRI64"),
    (IS_1_ARG, 0, IST_NULL, F, F, "SQRU64"),
    (IS_1_ARG, 1, IST_NULL, T, F, "SQR"),
    (IS_1_ARG, 1, IST_NULL, T, F, "ABS"),
    (IS_1_ARG, 1, IST_NULL, T, F, "SQRT"),
    (IS_1_ARG, 1, IST_NULL, T, F, "SIN"),
    (IS_1_ARG, 1, IST_NULL, T, F, "COS"),
    (IS_1_ARG, 1, IST_NULL, T, F, "TAN"),
    (IS_1_ARG, 1, IST_NULL, T, F, "ATAN"),
]
assert len(_ICS) == IC_ICS_NUM
intermediate_code_table = [CIntermediateStruct(*e) for e in _ICS]

# DefineLstLoad'ed lists (CmpLoadDefines).  The kernel keeps them as
# HTT_DEFINE_STR entries; DefineMatch()/DefineSub() read them.
define_lsts = {}


def DefineLstLoad(name, lst):
    """DefineLstLoad (KDefine.TC): a "\\0"-separated list define."""
    items = lst.split(b"\0")
    if items and items[-1] == b"":
        items.pop()
    define_lsts[name] = items
    h = CHashDefineStr()
    h.str = name if isinstance(name, bytes) else name.encode()
    h.type = HTT_DEFINE_STR
    h.data = lst
    h.cnt = len(items)
    h.sub_idx = items
    if Fs.hash_table is not None:
        HashAdd(h, Fs.hash_table)
    return h


def DefineMatch(needle, lst_name, flags=0):
    """DefineMatch (KDefine.TC): index of needle in a list define, -1 if
    not there."""
    items = define_lsts.get(lst_name if isinstance(lst_name, bytes) else lst_name.encode())
    if items is None:
        return -2
    n = StrNew(needle)
    for i, it in enumerate(items):
        if it == n:
            return i
    return -1


def DefineSub(sub, lst_name):
    items = define_lsts.get(lst_name if isinstance(lst_name, bytes) else lst_name.encode())
    if items is None or not (0 <= sub < len(items)):
        return None
    return items[sub]


def CmpLoadDefines():
    DefineLstLoad(b"ST_RAW_TYPES",
                  b"\0\0I0\0U0\0I8\0U8\0I16\0U16\0I32\0U32\0I64\0U64\0F32\0UF32\0F64\0UF64\0")
    DefineLstLoad(b"ST_NATURAL_TYPES", b"I8\0U8\0I16\0U16\0I32\0U32\0I64\0U64\0F64\0String\0")
    DefineLstLoad(b"ST_INT_SIZE_TYPES", b"I8\0U8\0I16\0U16\0I32\0U32\0I64\0U64\0")
    DefineLstLoad(b"ST_TY_TYPES", b"NULL\0STK\0IMM\0REG\0DISP\0SIB\0RIP\0")
    DefineLstLoad(b"ST_U8_REGS", b"AL\0CL\0DL\0BL\0AH\0CH\0DH\0BH\0"
                  b"R8u8\0R9u8\0R10u8\0R11u8\0R12u8\0R13u8\0R14u8\0R15u8\0")
    DefineLstLoad(b"ST_U8_REX_REGS", b"AL\0CL\0DL\0BL\0RSPu8\0RBPu8\0RSIu8\0RDIu8\0"
                  b"R8u8\0R9u8\0R10u8\0R11u8\0R12u8\0R13u8\0R14u8\0R15u8\0")
    DefineLstLoad(b"ST_U16_REGS", b"AX\0CX\0DX\0BX\0SP\0BP\0SI\0DI\0"
                  b"R8u16\0R9u16\0R10u16\0R11u16\0R12u16\0R13u16\0R14u16\0R15u16\0")
    DefineLstLoad(b"ST_U32_REGS", b"EAX\0ECX\0EDX\0EBX\0ESP\0EBP\0ESI\0EDI\0"
                  b"R8u32\0R9u32\0R10u32\0R11u32\0R12u32\0R13u32\0R14u32\0R15u32\0")
    DefineLstLoad(b"ST_U64_REGS", b"RAX\0RCX\0RDX\0RBX\0RSP\0RBP\0RSI\0RDI\0"
                  b"R8\0R9\0R10\0R11\0R12\0R13\0R14\0R15\0")
    DefineLstLoad(b"ST_MM_REGS", b"MM0\0MM1\0MM2\0MM3\0MM4\0MM5\0MM6\0MM7\0")
    DefineLstLoad(b"ST_XMM_REGS", b"XMM0\0XMM1\0XMM2\0XMM3\0XMM4\0XMM5\0XMM6\0XMM7\0")
    DefineLstLoad(b"ST_ARG_TYPES", b"NONE\0REL8\0REL16\0REL32\0"
                  b"IMM8\0IMM16\0IMM32\0IMM64\0UIMM8\0UIMM16\0UIMM32\0UIMM64\0"
                  b"R8\0R16\0R32\0R64\0RM8\0RM16\0RM32\0RM64\0"
                  b"M8\0M16\0M32\0M64\0M1632\0M16N32\0M16N16\0M32N32\0"
                  b"MOFFS8\0MOFFS16\0MOFFS32\0MOFFS64\0"
                  b"AL\0AX\0EAX\0RAX\0CL\0DX\0\0SREG\0"
                  b"SS\0DS\0ES\0FS\0GS\0CS\0ST0\0STI\0"
                  b"MM\0MM32\0MM64\0XMM\0XMM32\0XMM64\0XMM128\0XMM0\0")
    DefineLstLoad(b"ST_SEG_REGS", b"ES\0CS\0SS\0DS\0FS\0GS\0")
    DefineLstLoad(b"ST_FSTK_REGS", b"ST0\0ST1\0ST2\0ST3\0ST4\0ST5\0ST6\0ST7\0")


def CmpFillTables():
    cmp.to_reg_vars_map = [0] * REG_REGS_NUM
    cmp.num_reg_vars = 0
    cmp.reg_vars_mask = REGG_LOCAL_VARS
    for i in range(REG_REGS_NUM):
        if Bt(cmp.reg_vars_mask, i):
            cmp.to_reg_vars_map[cmp.num_reg_vars] = i
            cmp.num_reg_vars += 1

    cmp.non_ptr_vars_map = [0] * REG_REGS_NUM
    cmp.num_non_ptr_vars = 0
    cmp.non_ptr_vars_mask = REGG_LOCAL_NON_PTR_VARS
    for i in range(REG_REGS_NUM):
        if Bt(cmp.non_ptr_vars_mask, i):
            cmp.non_ptr_vars_map[cmp.num_non_ptr_vars] = i
            cmp.num_non_ptr_vars += 1

    o = ord
    d = cmp.dual_U16_tokens1 = [0] * TK_TKS_NUM
    d[o("!")] = (TK_NOT_EQU << 16) + o("=")
    d[o("&")] = (TK_AND_AND << 16) + o("&")
    d[o("*")] = (TK_MUL_EQU << 16) + o("=")
    d[o("+")] = (TK_PLUS_PLUS << 16) + o("+")
    d[o("-")] = (TK_DEREFERENCE << 16) + o(">")
    d[o("/")] = o("*")
    d[o(":")] = (TK_DBL_COLON << 16) + o(":")
    d[o("<")] = (TK_LESS_EQU << 16) + o("=")
    d[o("=")] = (TK_EQU_EQU << 16) + o("=")
    d[o(">")] = (TK_GREATER_EQU << 16) + o("=")
    d[o("^")] = (TK_XOR_EQU << 16) + o("=")
    d[o("|")] = (TK_OR_OR << 16) + o("|")
    d[o("%")] = (TK_MOD_EQU << 16) + o("=")

    d = cmp.dual_U16_tokens2 = [0] * TK_TKS_NUM
    d[o("&")] = (TK_AND_EQU << 16) + o("=")
    d[o("+")] = (TK_ADD_EQU << 16) + o("=")
    d[o("-")] = (TK_MINUS_MINUS << 16) + o("-")
    d[o("/")] = o("/")
    d[o("<")] = (TK_SHL << 16) + o("<")
    d[o(">")] = (TK_SHR << 16) + o(">")
    d[o("^")] = (TK_XOR_XOR << 16) + o("^")
    d[o("|")] = (TK_OR_EQU << 16) + o("=")

    d = cmp.dual_U16_tokens3 = [0] * TK_TKS_NUM
    d[o("-")] = (TK_SUB_EQU << 16) + o("=")
    d[o("/")] = (TK_DIV_EQU << 16) + o("=")

    d = cmp.binary_ops = [0] * TK_TKS_NUM
    d[o("`")] = ((PREC_EXP + ASSOCF_RIGHT) << 16) + IC_POWER
    d[TK_SHL] = ((PREC_EXP + ASSOCF_LEFT) << 16) + IC_SHL
    d[TK_SHR] = ((PREC_EXP + ASSOCF_LEFT) << 16) + IC_SHR
    d[o("*")] = (PREC_MUL << 16) + IC_MUL
    d[o("/")] = ((PREC_MUL + ASSOCF_LEFT) << 16) + IC_DIV
    d[o("%")] = ((PREC_MUL + ASSOCF_LEFT) << 16) + IC_MOD
    d[o("&")] = (PREC_AND << 16) + IC_AND
    d[o("^")] = (PREC_XOR << 16) + IC_XOR
    d[o("|")] = (PREC_OR << 16) + IC_OR
    d[o("+")] = (PREC_ADD << 16) + IC_ADD
    d[o("-")] = ((PREC_ADD + ASSOCF_LEFT) << 16) + IC_SUB
    d[o("<")] = (PREC_CMP << 16) + IC_LESS
    d[o(">")] = (PREC_CMP << 16) + IC_GREATER
    d[TK_LESS_EQU] = (PREC_CMP << 16) + IC_LESS_EQU
    d[TK_GREATER_EQU] = (PREC_CMP << 16) + IC_GREATER_EQU
    d[TK_EQU_EQU] = (PREC_CMP2 << 16) + IC_EQU_EQU
    d[TK_NOT_EQU] = (PREC_CMP2 << 16) + IC_NOT_EQU
    d[TK_AND_AND] = (PREC_AND_AND << 16) + IC_AND_AND
    d[TK_XOR_XOR] = (PREC_XOR_XOR << 16) + IC_XOR_XOR
    d[TK_OR_OR] = (PREC_OR_OR << 16) + IC_OR_OR
    d[o("=")] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_ASSIGN
    d[TK_SHL_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_SHL_EQU
    d[TK_SHR_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_SHR_EQU
    d[TK_MUL_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_MUL_EQU
    d[TK_DIV_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_DIV_EQU
    d[TK_MOD_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_MOD_EQU
    d[TK_AND_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_AND_EQU
    d[TK_OR_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_OR_EQU
    d[TK_XOR_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_XOR_EQU
    d[TK_ADD_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_ADD_EQU
    d[TK_SUB_EQU] = ((PREC_ASSIGN + ASSOCF_RIGHT) << 16) + IC_SUB_EQU


def CInit(opcodes_path):
    """CInit (CMain.TC): build the tables and load OpCodes.DD."""
    CmpLoadDefines()
    CmpFillTables()
    QueInit(cmp.ic_nop)
    cmp.ic_nop.ic_code = IC_NOP1
    AsmHashLoad(opcodes_path)
    cmp.ic_nop.ic_class = cmp.internal_types[RT_I64]
