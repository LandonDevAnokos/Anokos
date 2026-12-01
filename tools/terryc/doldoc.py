"""DolDoc document reading for the lexer.

TerryC source files are DolDoc documents.  With RLf_DOC set (always, when
the build runs), `#include` reads a file with LexDocRead ->
DocLoad(doc,src) -> DocPutS, which splits the text into entries, and the
lexer (LexGetChar in Lex.TC) walks those entries:

  * plain text runs become DOCT_TEXT entries; their `tag` is the text;
  * `$$` becomes a DOCT_TEXT entry whose tag is "$$" (DOCF_DBL_DOLLARS),
    so the lexer still sees two dollars and turns them into one;
  * '\\t' is a DOCT_TAB entry and a line end (\\n, \\r\\n...) a DOCT_NEW_LINE;
  * `$...$` is a DolDoc command parsed by PrsDollarCmd: `$TX,"x"$` is text
    (with D="NAME" the text is the value of #define NAME, set by
    DocRecalc), every other command is an entry the lexer skips outside
    string literals;
  * a NUL ends the text (binary data such as sprites may follow).

Ported from the stock TempleOS Adam/DolDoc/DocPutS.HC (DocPutS),
DocFile.HC (DocLoad) and DocRecalc.HC (DOCEF_DEFINE tags, entry y).
`y` here counts line ends before the entry, which is what DocRecalc gives
for source files (no word wrap).
"""
import re

from consts import *  # noqa: F401,F403

# Defines stock TempleOS's first task has (Adam/ADefine.HC) that sources use in
# $TX,...,D="..."$ entries.
ANOKOS_DEFINES = {
    b"DD_MEM_MIN_MEG": b"512Meg",
}


class DocEntry:
    __slots__ = ("next", "last", "type_u8", "de_flags", "tag", "y", "attr",
                 "bin_data", "min_col", "max_col", "define_str", "cmd")

    def __init__(self, type_u8, tag=None):
        self.next = self
        self.last = self
        self.type_u8 = type_u8
        self.de_flags = 0
        self.tag = tag
        self.y = 0
        self.attr = 0
        self.bin_data = None
        self.min_col = 0
        self.max_col = len(tag) if tag is not None else 0
        self.define_str = None
        self.cmd = None       # the raw "$...$" command text, for LexDollar


class Doc:
    """A document; it is also the sentinel of its entry list
    (`doc_e!=doc` loops)."""

    def __init__(self, filename):
        self.next = self
        self.last = self
        self.filename = filename
        self.flags = 0

    @property
    def head(self):
        return self

    def append(self, e):
        e.last = self.last
        e.next = self
        self.last.next = e
        self.last = e


CH_CURSOR_B = 5

_TX_RE = re.compile(rb'^TX(?:[+-][A-Z]+)*,"((?:[^"\\]|\\.)*)"(.*)$', re.S)


def _unescape(s):
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == 0x5C and i + 1 < len(s):
            i += 1
            c = s[i]
            c = {ord("n"): 10, ord("t"): 9, ord("r"): 13, ord("0"): 0}.get(c, c)
        out.append(c)
        i += 1
    return bytes(out)


def PrsDollarCmd(doc, st):
    """PrsDollarCmd (DocPlain.HC), reduced: TX entries are text, the rest
    are skipped entries of type DOCT_ERROR (any non-text type works for the
    lexer)."""
    m = _TX_RE.match(st)
    if m:
        e = DocEntry(DOCT_TEXT, _unescape(m.group(1)))
        e.de_flags = DOCEF_TAG
        rest = m.group(2)
        d = re.search(rb',D="([^"]*)"', rest)
        if d:
            e.de_flags |= DOCEF_DEFINE
            e.define_str = d.group(1)
            e.tag = ANOKOS_DEFINES.get(e.define_str, b"")
            e.max_col = len(e.tag)
        e.cmd = st
        return e
    e = DocEntry(DOCT_ERROR)
    e.cmd = st
    return e


def DocPutS(doc, st):
    """DocPutS (DocPutS.HC) for a doc without DOCF_PLAIN_TEXT."""
    dbl = doc.flags & DOCF_DBL_DOLLARS
    i = 0
    n = len(st)
    while i < n:
        j = i
        while j < n and st[j] not in (0, 9, 10, 13, CH_CURSOR_B, 0x24):
            j += 1
        if j > i:
            doc.append(DocEntry(DOCT_TEXT, bytes(st[i:j])))
        if j >= n or st[j] == 0:
            return
        ch = st[j]
        i = j
        if ch == CH_CURSOR_B:
            doc.append(DocEntry(DOCT_CURSOR))
            i += 1
        elif ch == 9:
            doc.append(DocEntry(DOCT_TAB))
            i += 1
        elif ch == 0x24:
            i += 1
            k = i
            while k < n and st[k] and st[k] != 0x24:
                k += 1
            if k < n and st[k] == 0x24:
                cmd = st[i:k]
                if len(cmd) == 1 and cmd[0] == CH_CURSOR_B:
                    doc.append(DocEntry(DOCT_CURSOR))
                    cmd = b""
                    # DocPutS then treats the (now empty) cmd as "$$"? No:
                    # ptr2 was advanced past the cursor, so ptr==ptr2.
                if not cmd:
                    e = DocEntry(DOCT_TEXT, b"$$" if dbl else b"$")
                    e.max_col = 1
                    doc.append(e)
                else:
                    if CH_CURSOR_B in cmd:
                        for c in cmd:
                            if c == CH_CURSOR_B:
                                doc.append(DocEntry(DOCT_CURSOR))
                        cmd = bytes(c for c in cmd if c != CH_CURSOR_B)
                    e = PrsDollarCmd(doc, cmd)
                    if e:
                        doc.append(e)
                i = k + 1
            else:
                # Unterminated '$': DocPutS stops at the NUL.
                return
        else:
            doc.append(DocEntry(DOCT_NEW_LINE))
            if ch == 13:
                while i < n and st[i] == 13:
                    i += 1
            if i < n and st[i] == 10:
                i += 1
            while i < n and st[i] == 13:
                i += 1


def DocRecalcY(doc):
    """Entry y (row) like DocRecalc gives for unwrapped source text."""
    y = 0
    e = doc.next
    while e is not doc:
        e.y = y
        if e.type_u8 == DOCT_NEW_LINE:
            y += 1
        e = e.next


def LexDocRead(abs_filename, src, flags=DOCF_DBL_DOLLARS):
    """LexDocRead (Lex.TC): DocNew + DocLoad of a file's bytes."""
    doc = Doc(abs_filename)
    doc.flags |= flags
    if src:
        z = src.find(b"\0")
        DocPutS(doc, src if z < 0 else src[:z])
    DocRecalcY(doc)
    return doc
