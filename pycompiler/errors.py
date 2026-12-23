"""Compiler error/warning machinery, ported from Compiler/CExcept.HC.

HolyC signals compiler errors with `throw('Compiler')` after printing the
message, file, line and source line. Here LexExcept/LexWarn print in the
same raw format and LexExcept raises CompilerException, which the driver
catches the way the kernel catches 'Compiler'.
"""
import sys

from .constants import (
    TK_IDENT, TK_STR, TK_I64, TK_CHAR_CONST, TK_F64,
)
from .charmaps import bt, char_bmp_displayable
from . import constants as C


class CompilerException(Exception):
    """Raised by LexExcept; corresponds to HolyC `throw('Compiler')`.
    Carries the message and the error count at throw time."""

    def __init__(self, message="", error_cnt=0):
        super().__init__(message)
        self.message = message
        self.error_cnt = error_cnt


def _put_token(cc):
    """LexPutToken (CExcept.HC): crude one-line description of cur token."""
    if cc.token in (TK_IDENT, TK_STR):
        tok = repr(cc.cur_str)
    elif cc.token == TK_I64:
        tok = "INT:%X" % cc.cur_i64
    elif cc.token == TK_CHAR_CONST:
        tok = "U8:%X" % cc.cur_i64
    elif cc.token == TK_F64:
        tok = "FLOAT:%e" % cc.cur_f64
    elif cc.token == 10:  # '\n'
        tok = "<NEW_LINE>"
    elif bt(char_bmp_displayable, cc.token):
        tok = chr(cc.token)
    else:
        tok = "T:%X" % cc.token
    return tok


def _put_line(cc, start):
    """LexPutLine: print from start to end of current line (LF/CRLF
    agnostic). Text-only files, so no Doc path."""
    if start is None:
        return
    text = cc.lex_include_stk.buf
    if text is None:
        return
    pos = start
    end = len(text)
    while pos < end:
        ch = text[pos]
        if ch == "\n":
            break
        if ch == "\r":
            if pos + 1 < end and text[pos + 1] == "\n":
                pos += 1
            break
        pos += 1
    sys.stdout.write(text[start:pos] + "\n")


def _put_pos(cc):
    """LexPutPos: token, file/line, then the rest of the source line."""
    lf = cc.lex_include_stk
    sys.stdout.write('%s:%d %s "' % (lf.full_name, lf.line_num,
                                     _put_token(cc)))
    # Show the current char token the way LexPutToken quotes it:
    sys.stdout.write('\n')
    _put_line(cc, lf.line_start)


def lex_warn(cc, msg=None):
    """LexWarn: print warning message + position, bump warning_cnt."""
    if msg:
        sys.stdout.write("WARNING: " + msg)
    if cc.htc.fun is not None:
        sys.stdout.write("in fun '%s'.\n" % cc.htc.fun.str)
    else:
        _put_pos(cc)
    cc.warning_cnt += 1


def lex_except(cc, msg=None):
    """LexExcept: print error message + position, bump error_cnt, throw."""
    if msg:
        sys.stdout.write("ERROR: " + msg)
    _put_pos(cc)
    cc.error_cnt += 1
    raise CompilerException(msg or "", cc.error_cnt)