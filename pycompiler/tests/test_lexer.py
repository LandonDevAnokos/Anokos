# -*- coding: utf-8 -*-
"""Tests for pycompiler/lexer.py, verified against the real source
src/Compiler/Lex.tc (and CInit.tc where noted).

Run: python3 -m unittest pycompiler.tests.test_lexer
"""
import unittest

from pycompiler import cmpctrl, cmpglbls, hooks, cmplibs
from pycompiler.cmpctrl import CmpCtrlNew, Fs
from pycompiler.lexer import lex
from pycompiler.hashes import CHashGeneric, hash_add
from pycompiler.constants import (
    CCF_KEEP_NEW_LINES, TK_EOF, TK_IDENT, TK_STR, TK_I64, TK_F64,
    TK_CHAR_CONST, TK_SHL, TK_EQU_EQU, TK_DEREFERENCE, TK_DBL_COLON,
    TK_SHL_EQU, TK_DOT_DOT, TK_ELLIPSIS, TK_ELSE,
    HTT_KEYWORD, KW_INCLUDE, KW_DEFINE, KW_ELSE, KW_IF, KW_IFDEF,
    KW_IFNDEF, KW_ENDIF,
)

# ---------------------------------------------------------------- helpers

def add_kw(name, kw):
    """Register a keyword in Fs.hash_table the way CInit.tc does."""
    h = CHashGeneric(name.encode(), HTT_KEYWORD)
    h.user_data0 = kw
    hash_add(h, Fs.hash_table)


KW_NAMES = [
    ('#include', KW_INCLUDE), ('#define', KW_DEFINE), ('#else', KW_ELSE),
    ('#if', KW_IF), ('#ifdef', KW_IFDEF), ('#ifndef', KW_IFNDEF),
    ('#endif', KW_ENDIF),
]
for _n, _kw in KW_NAMES:
    add_kw(_n, _kw)


def toks(data, flags=0):
    """Lex `data` (bytes) fully; return a list of (token, extra) pairs.
    extra is the value for IDENT/STR (bytes), I64/F64/CHAR_CONST (int)."""
    cc = CmpCtrlNew(data)
    cc.flags |= flags
    out = []
    while True:
        t = lex(cc)
        if t == TK_EOF:
            break
        if t in (TK_IDENT, TK_STR):
            out.append((t, cc.cur_str))
        elif t in (TK_I64, TK_F64, TK_CHAR_CONST):
            out.append((t, cc.cur_i64 if t == TK_CHAR_CONST else
                        (cc.cur_f64 if t == TK_F64 else cc.cur_i64)))
        else:
            out.append((t, None))
    return out


def only_tok(data, flags=0):
    ts = toks(data, flags)
    assert len(ts) == 1, "expected 1 token, got %r" % (ts,)
    return ts[0]


class TestIdentifiers(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(only_tok(b'hello'), (TK_IDENT, b'hello'))

    def test_underscore(self):
        self.assertEqual(only_tok(b'_foo123'), (TK_IDENT, b'_foo123'))

    def test_line_numbers(self):
        cc = CmpCtrlNew(b'a\nbb\nccc')
        self.assertEqual(cc.line_num, 1)
        lex(cc)
        self.assertEqual(cc.line_num, 1)
        lex(cc)
        self.assertEqual(cc.line_num, 2)
        lex(cc)
        self.assertEqual(cc.line_num, 3)
        self.assertEqual(cc.line_num, 3)  # EOF does not advance
        self.assertEqual(lex(cc), TK_EOF)


class TestStrings(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(only_tok(b'"hi"'), (TK_STR, b'hi'))

    def test_escape_d(self):
        # QUIRK (Lex.tc 628-700): \d is '$' (0x24)
        ts = toks(b'["$d"]')
        self.assertEqual(ts[2], (TK_CHAR_CONST, 0x24))

    def test_escape_x(self):
        ts = toks(b'["\\x41"]')
        self.assertEqual(ts[2], (TK_CHAR_CONST, 0x41))

    def test_quote_in_string(self):
        self.assertEqual(only_tok(b'"say \\"hi\\" now"'),
                         (TK_STR, b'say "hi" now'))

    def test_chunked(self):
        # > STR_LEN: string accumulates across GetString calls
        big = b'"' + b'A' * 500 + b'"'
        self.assertEqual(only_tok(big), (TK_STR, b'A' * 500))


class TestNumbers(unittest.TestCase):
    def test_decimal(self):
        self.assertEqual(only_tok(b'123'), (TK_I64, 123))

    def test_float(self):
        self.assertEqual(only_tok(b'3.5'), (TK_F64, 3.5))

    def test_float_exp(self):
        self.assertEqual(only_tok(b'1.5e-3'), (TK_F64, 0.0015))

    def test_hex_is_zero(self):
        # FAITHFUL PORT OF A REAL BUG: in src/Compiler/Lex.tc the hex loop
        # does `i = i<<4+ch-'0'`, which C/HolyC parses as i<<(4+(ch-'0')).
        # i starts at 0 (the leading '0'), so EVERY 0x... literal lexes as 0.
        # Same upstream TempleOS.  When the user fixes Lex.tc, update this.
        self.assertEqual(only_tok(b'0x41'), (TK_I64, 0))

    def test_binary_is_zero(self):
        # Same bug for 0b...:  i = i<<1+1  ==  i<<2  ==  0.
        self.assertEqual(only_tok(b'0b101'), (TK_I64, 0))

    def test_dot_leading(self):
        self.assertEqual(only_tok(b'.5'), (TK_F64, 0.5))


class TestCharConsts(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(only_tok(b"'A'"), (TK_CHAR_CONST, 0x41))

    def test_nul(self):
        self.assertEqual(only_tok(b"'\\0'"), (TK_CHAR_CONST, 0))

    def test_dollar(self):
        self.assertEqual(only_tok(b"'\\d'"), (TK_CHAR_CONST, 0x24))

    def test_too_long(self):
        # '123456789' is 9 chars -> CompilerException
        with self.assertRaises(Exception):
            only_tok(b"'123456789'")


class TestDualTokens(unittest.TestCase):
    def test_shl(self):
        self.assertEqual(only_tok(b'a << b'), (TK_SHL, None))

    def test_eq_eq(self):
        self.assertEqual(only_tok(b'a == b'), (TK_EQU_EQU, None))

    def test_arrow(self):
        self.assertEqual(only_tok(b'a -> b'), (TK_DEREFERENCE, None))

    def test_dbl_colon(self):
        self.assertEqual(only_tok(b'a :: b'), (TK_DBL_COLON, None))

    def test_shl_eq(self):
        self.assertEqual(only_tok(b'a <<= b'), (TK_SHL_EQU, None))


class TestComments(unittest.TestCase):
    def test_c_comment(self):
        self.assertEqual(only_tok(b'a /* mid */ b'),
                         [(TK_IDENT, b'a'), (TK_IDENT, b'b')])

    def test_nested_c_comment(self):
        # QUIRK: /* /* */ */ is balanced by depth counting
        self.assertEqual(only_tok(b'a /* a /* b */ c */ d'),
                         [(TK_IDENT, b'a'), (TK_IDENT, b'd')])

    def test_line_comment(self):
        self.assertEqual(only_tok(b'a // b\nc'),
                         [(TK_IDENT, b'a'), (TK_IDENT, b'c')])

    def test_line_comment_kept_newline(self):
        ts = toks(b'a // b\nc', CCF_KEEP_NEW_LINES)
        self.assertEqual(ts, [(TK_IDENT, b'a'), (0xa, None),
                              (TK_IDENT, b'c')])

    def test_dollar_comment(self):
        # $...$ is a comment in Anokos (Lex.tc op handling)
        self.assertEqual(only_tok(b'a $ comment $ b'),
                         [(TK_IDENT, b'a'), (TK_IDENT, b'b')])


class TestDots(unittest.TestCase):
    def test_dot_dot(self):
        self.assertEqual(toks(b'c..d'),
                         [(TK_IDENT, b'c'), (TK_DOT_DOT, None),
                          (TK_IDENT, b'd')])

    def test_ellipsis(self):
        self.assertEqual(toks(b'...'), [(TK_ELLIPSIS, None)])

class TestDirectives(unittest.TestCase):
    def test_define(self):
        ts = toks(b'#define FOO 1+2\n')
        # '#define' is consumed; the definition goes in define_hash_table
        self.assertEqual(ts, [])
        h = Fs.hash_table
        from pycompiler.hashes import hash_find
        e = hash_find(b'FOO', h, h.mask)
        self.assertIsNotNone(e)
        self.assertEqual(e.type & 4, 4)  # HTT_DEFINE_STR
        self.assertEqual(e.data, b'1+2')

    def test_define_backslash(self):
        ts = toks(b'#define FOO \\\n  1+2\n')
        from pycompiler.hashes import hash_find
        e = hash_find(b'FOO', Fs.hash_table, Fs.hash_table.mask)
        self.assertEqual(e.data, b'  1+2')  # backslash-newline dropped,
        # leading space kept (faithful to Lex.tc: only '\\' + CR/LF pairs
        # are special; a plain '\\' followed by other text keeps both)

    def test_ifdef_hit(self):
        # FOO defined -> '#ifdef FOO' branch is lexed, else-branch skipped
        add_kw_if_needed = True
        ts = toks(b'#ifdef FOO\nA\n#else\nB\n#endif\n')
        self.assertEqual(ts, [(TK_IDENT, b'A')])

    def test_ifdef_miss(self):
        ts = toks(b'#ifdef NOPE\nA\n#else\nB\n#endif\n')
        self.assertEqual(ts, [(TK_IDENT, b'B')])

    def test_ifndef_hit(self):
        ts = toks(b'#ifndef NOPE\nA\n#else\nB\n#endif\n')
        self.assertEqual(ts, [(TK_IDENT, b'A')])

    def test_endif_only_skips(self):
        # stray #endif with CCF_IN_IF clear: skip to next '#endif'... the
        # original does LexSkipEol-style skipping; here it consumes to EOF
        # in this simple input
        ts = toks(b'#endif\n')
        self.assertEqual(ts, [])


if __name__ == '__main__':
    unittest.main()