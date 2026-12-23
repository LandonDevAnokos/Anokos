"""Hooks between the lexer and the (not-yet-ported) parser/runtime.

The original Lex()/LexLib call a handful of parser, kernel, and DolDoc
functions.  Most are stubs that raise NotImplementedError until those
modules are ported; the ones the lexer itself needs to behave correctly
(HashSrcFileSet, MemberFind, LexExtStr) are real ports.
"""

from pycompiler.constants import (
    CCF_USE_LAST_U16, OPTf_KEEP_PRIVATE, HTF_PRIVATE, HTT_KEYWORD,
    TK_IDENT, TK_STR,
)
from pycompiler.cmpctrl import LexGetChar


def not_ported(name):
    def stub(*args, **kwargs):
        raise NotImplementedError("%s: parser not ported yet" % name)
    return stub


def PrsKeyWord(cc):
    """I64 PrsKeyWord (Compiler/PrsLib.tc): if the current token is an
    HTT_KEYWORD identifier, return its KW number; else -1."""
    if (cc.token == TK_IDENT and cc.hash_entry is not None
            and cc.hash_entry.type & HTT_KEYWORD):
        return cc.hash_entry.user_data0
    return -1

LexExpression = not_ported('LexExpression')
"""Bool LexExpression(cc): lexes/parses an expression. Compiler/PrsExp.HC."""

PrsStreamBlk = not_ported('PrsStreamBlk')
"""void PrsStreamBlk(cc): parses a `{...}` statement block. Compiler/PrsStmt.HC."""

LexAttachDoc = not_ported('LexAttachDoc')
"""void LexAttachDoc(cc, fbuf, fbuf2, abs_filename): DolDoc attach.
Compiler/Lex.HC (doc mode only)."""


def MemberFind(name, lst):
    """Kernel/KCtorB.HC MemberFind: find a CMember with .name == name.
    Returns the entry or None.  local_var_lst entries are not ported yet,
    so an empty/None list simply yields None."""
    if not lst:
        return None
    for entry in lst:
        if getattr(entry, 'name', None) == name:
            return entry
    return None


def HashSrcFileSet(cc, h, line_num_offset=0):
    """Kernel/KHashB.HC HashSrcFileSet: stamp a CHashSrcSym with the source
    file/line of the current include-stack frame."""
    tmpf = cc.lex_include_stk
    line_num = max(tmpf.line_num + line_num_offset, 1)
    name = tmpf.full_name
    if isinstance(name, str):
        name = name.encode('utf-8', 'replace')
    h.src_link = b'FL:%s,%d' % (name, line_num)
    if cc.opts & OPTf_KEEP_PRIVATE:
        h.type |= HTF_PRIVATE
    h.idx = cc.cur_help_idx or None


def LexExtStr(cc, _size=None, lex_next=True):
    """Compiler/LexLib.HC LexExtStr: concatenate adjacent TK_STR tokens
    (e.g. $LK,"a","b"$ into one string).  Returns bytes."""
    from pycompiler.lexer import lex  # lazy: lexer.py imports hooks
    len_ = cc.cur_str_len
    st = cc.cur_str
    cc.cur_str = None
    while cc.token == TK_STR:
        st1 = st
        len1 = len_
        if not lex_next:
            if LexGetChar(cc) != ord('\\'):
                cc.flags |= CCF_USE_LAST_U16
                break
        if lex(cc) == TK_STR:
            len2 = cc.cur_str_len
            st2 = cc.cur_str
            cc.cur_str = None
            len_ = len1 + len2 - 1
            new = bytearray(len_)
            if len1 > 1:
                new[:len1 - 1] = st1[:len1 - 1]
            new[len1 - 1:] = st2
            st = bytes(new)
    if _size is not None:
        _size[0] = len_
    return st