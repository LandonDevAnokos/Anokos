"""Compiler globals (TempleOS `cmp`), ported from Compiler/CInit.HC init.

HolyC packs dual-token table entries as (token << 16) | char into a U32,
and binary_ops as ((prec + assoc) << 16) | ic_opcode.  In Python we keep
plain dicts: char -> (token, second_char) for dual tokens, and
key -> (prec, assoc, ic) for binary_ops, so the semantics match exactly
while staying readable.

The '$$' character literal in HolyC source is the char '$' (0x24).
"""

from pycompiler.constants import (
    TK_NOT_EQU, TK_AND_AND, TK_MUL_EQU, TK_PLUS_PLUS, TK_DEREFERENCE,
    TK_DBL_COLON, TK_LESS_EQU, TK_EQU_EQU, TK_GREATER_EQU, TK_XOR_EQU,
    TK_OR_OR, TK_MOD_EQU, TK_AND_EQU, TK_ADD_EQU, TK_MINUS_MINUS,
    TK_SHL, TK_SHR, TK_XOR_XOR, TK_OR_EQU, TK_SUB_EQU, TK_DIV_EQU,
    TK_SHL_EQU, TK_SHR_EQU,
    IC_POWER, IC_SHL, IC_SHR, IC_MUL, IC_DIV, IC_MOD, IC_AND, IC_XOR,
    IC_OR, IC_ADD, IC_SUB, IC_LESS, IC_GREATER, IC_LESS_EQU,
    IC_GREATER_EQU, IC_EQU_EQU, IC_NOT_EQU, IC_AND_AND, IC_XOR_XOR,
    IC_OR_OR, IC_ASSIGN, IC_SHL_EQU, IC_SHR_EQU, IC_MUL_EQU, IC_DIV_EQU,
    IC_MOD_EQU, IC_AND_EQU, IC_OR_EQU, IC_XOR_EQU, IC_ADD_EQU, IC_SUB_EQU,
    PREC_EXP, PREC_MUL, PREC_ADD, PREC_AND, PREC_XOR, PREC_OR, PREC_CMP,
    PREC_CMP2, PREC_AND_AND, PREC_XOR_XOR, PREC_OR_OR, PREC_ASSIGN,
    ASSOCF_LEFT, ASSOCF_RIGHT,
)

DOLLAR = 0x24  # HolyC '$$' == '$'


class CmpCtrl:
    """TempleOS's global `cmp` struct holds state shared by whole compile."""

    def __init__(self):
        # dual_U16_tokens1/2/3: char(ord) -> (token, second_char_ord).
        # Faithful to the original packed U32 ((token<<16)|char):
        # '/' is special — tokens1['/'] = (0, '*') and tokens2['/'] = (0, '/');
        # a token part of 0 means the comment prefixes "/*" and "//".
        self.dual_U16_tokens1 = {
            ord('!'): (TK_NOT_EQU, ord('=')),
            ord('&'): (TK_AND_AND, ord('&')),
            ord('*'): (TK_MUL_EQU, ord('=')),
            ord('+'): (TK_PLUS_PLUS, ord('+')),
            ord('-'): (TK_DEREFERENCE, ord('>')),
            ord('/'): (0, ord('*')),      # "/*" comment
            ord(':'): (TK_DBL_COLON, ord(':')),
            ord('<'): (TK_LESS_EQU, ord('=')),
            ord('='): (TK_EQU_EQU, ord('=')),
            ord('>'): (TK_GREATER_EQU, ord('=')),
            ord('^'): (TK_XOR_EQU, ord('^')),
            ord('|'): (TK_OR_OR, ord('|')),
            ord('%'): (TK_MOD_EQU, ord('%')),
        }
        self.dual_U16_tokens2 = {
            ord('&'): (TK_AND_EQU, ord('=')),
            ord('+'): (TK_ADD_EQU, ord('=')),
            ord('-'): (TK_MINUS_MINUS, ord('-')),
            ord('/'): (0, ord('/')),      # "//" comment
            ord('<'): (TK_SHL, ord('<')),
            ord('>'): (TK_SHR, ord('>')),
            ord('^'): (TK_XOR_XOR, ord('^')),
            ord('|'): (TK_OR_EQU, ord('=')),
        }
        self.dual_U16_tokens3 = {
            ord('-'): (TK_SUB_EQU, ord('=')),
            ord('/'): (TK_DIV_EQU, ord('=')),
        }

        # binary_ops: key (char int or TK_ token int) -> (prec, assoc, ic)
        def mk(prec, assoc, ic):
            return (prec + assoc, ic)

        self.binary_ops = {
            ord('`'): (PREC_EXP, ASSOCF_RIGHT, IC_POWER),
            TK_SHL: (PREC_EXP, ASSOCF_LEFT, IC_SHL),
            TK_SHR: (PREC_EXP, ASSOCF_LEFT, IC_SHR),
            ord('*'): (PREC_MUL, 0, IC_MUL),
            ord('/'): (PREC_MUL, ASSOCF_LEFT, IC_DIV),
            ord('%'): (PREC_MUL, ASSOCF_LEFT, IC_MOD),
            ord('&'): (PREC_AND, 0, IC_AND),
            ord('^'): (PREC_XOR, 0, IC_XOR),
            ord('|'): (PREC_OR, 0, IC_OR),
            ord('+'): (PREC_ADD, 0, IC_ADD),
            ord('-'): (PREC_ADD, ASSOCF_LEFT, IC_SUB),
            ord('<'): (PREC_CMP, 0, IC_LESS),
            ord('>'): (PREC_CMP, 0, IC_GREATER),
            TK_LESS_EQU: (PREC_CMP, 0, IC_LESS_EQU),
            TK_GREATER_EQU: (PREC_CMP, 0, IC_GREATER_EQU),
            TK_EQU_EQU: (PREC_CMP2, 0, IC_EQU_EQU),
            TK_NOT_EQU: (PREC_CMP2, 0, IC_NOT_EQU),
            TK_AND_AND: (PREC_AND_AND, 0, IC_AND_AND),
            TK_XOR_XOR: (PREC_XOR_XOR, 0, IC_XOR_XOR),
            TK_OR_OR: (PREC_OR_OR, 0, IC_OR_OR),
            ord('='): (PREC_ASSIGN, ASSOCF_RIGHT, IC_ASSIGN),
            TK_SHL_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_SHL_EQU),
            TK_SHR_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_SHR_EQU),
            TK_MUL_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_MUL_EQU),
            TK_DIV_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_DIV_EQU),
            TK_MOD_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_MOD_EQU),
            TK_AND_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_AND_EQU),
            TK_OR_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_OR_EQU),
            TK_XOR_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_XOR_EQU),
            TK_ADD_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_ADD_EQU),
            TK_SUB_EQU: (PREC_ASSIGN, ASSOCF_RIGHT, IC_SUB_EQU),
        }

        # misc globals
        self.non_ptr_vars_map = None
        self.num_non_ptr_vars = 0
        self.non_ptr_vars_mask = None
        self.compiled_lines = 0


cmp = CmpCtrl()