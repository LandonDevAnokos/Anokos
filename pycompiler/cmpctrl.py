"""Compiler control-block, include-stack and buffer-level lexing.

Faithful port of the file/buffer management half of TempleOS
Compiler/Lex.HC & Compiler/LexLib.HC, with the structs from
src/Kernel/KernelA.th (CLexFile, CLexHashTableContext, CCmpCtrl).

Representation notes (Python port decisions):
  * Source text is `bytes`; the C `U8 *` pointers become integer indices
    (buf_ptr / line_start / cur_buf_ptr) into the buffer.  Reaching the
    end of a buffer is EOF, exactly like hitting a NUL byte in C.
  * The lexer's "last char" (CCF_USE_LAST_U16 put-back) is stored as an
    int 0..255 in `last_U16` (the header field is really U8).
  * The original uses raw MemCpy of CLexFile to restore a save-point
    (LexPopRestore).  Here lex_prs_stk entries are snapshots (CLexFile
    copies) which is exactly equivalent.
  * '#' in HolyC source means the '$' char (0x24): the original source
    writes `ch=='$$'` where a '$' literal is meant.  In the Python port,
    the int 0x24 is the char '$' and comparisons read `ch == DOLLAR`.
"""

from pycompiler.constants import (
    CCF_DONT_FREE_BUF, CCF_IN_IF, CCF_KEEP_AT_SIGN, CCF_NO_CHAR_CONST,
    CCF_NO_DEFINES, CCF_PMT, CCF_QUESTION_HELP, CCF_USE_LAST_U16,
    CH_BACKSPACE, CH_CR, CH_CURSOR, CH_LF, CH_SHIFT_SPACE, CH_SPACE, CH_TAB,
    HTG_TYPE_MASK, HTT_IMPORT_SYS_SYM, LFSF_DOC, OPTf_ECHO,
    OPTf_WARN_HEADER_MISMATCH, OPTf_WARN_UNUSED_VAR, TK_EOF,
)
from pycompiler import charmaps
from pycompiler import cmplibs
from pycompiler.cmpglbls import cmp, DOLLAR
from pycompiler.hashes import CHashTable


class _Fs:
    """Kernel `Fs` struct stub.  Holds the global symbol hash table that
    the compiler's htc table pointers all start from.  Filled in by
    CInit when the parser port registers keywords/types."""

    def __init__(self):
        self.hash_table = CHashTable(0x10000)
        self.last_cc = None
        self.run_level = 12  # RLf_COMPILER


Fs = _Fs()


class blkdev:
    """Kernel `blkdev` struct stub (only tmp_filename is used by Lex)."""
    tmp_filename = b"/tmp/anokos.tmp"


class CLexFile:
    """src/Kernel/KernelA.th class CLexFile."""

    __slots__ = ("next", "buf", "buf_ptr", "line_num", "flags",
                 "full_name", "line_start", "doc", "cur_entry",
                 "depth", "last_U16")

    def __init__(self):
        self.next = None
        self.buf = None          # bytes
        self.buf_ptr = 0         # index into buf
        self.line_num = 1
        self.flags = 0           # LFSF_*
        self.full_name = None    # str
        self.line_start = 0      # index into buf
        self.doc = None          # CDoc or None
        self.cur_entry = None    # CDocEntry or None
        self.depth = -1
        self.last_U16 = 0


class CLexHashTableContext:
    """src/Kernel/KernelA.th class CLexHashTableContext."""

    __slots__ = ("next", "old_flags", "hash_mask", "local_var_lst", "fun",
                 "hash_table_lst", "define_hash_table", "local_hash_table",
                 "glbl_hash_table")

    def __init__(self):
        self.next = None
        self.old_flags = 0
        self.hash_mask = 0
        self.local_var_lst = None
        self.fun = None
        self.hash_table_lst = None
        self.define_hash_table = None
        self.local_hash_table = None
        self.glbl_hash_table = None


class CCmpCtrl:
    """src/Kernel/KernelA.th class CCmpCtrl — one compiler pass context.

    Fields not yet ported (coc, ps, aot, aotc, abs_cnts, asm_undef_hash,
    local_var_entry, lb_leave, next_stream_blk, last_stream_blk, fun_lex_file)
    are initialised to None/0 placeholders for later ports."""

    def __init__(self):
        # Token state
        self.token = 0                 # TK_*
        self.flags = 0                 # CCF_*
        self.cur_i64 = 0
        self.cur_f64 = 0.0
        self.cur_str = None            # bytes (no NUL) or None
        self.cur_str_len = 0
        self.class_dol_offset = 0
        self.last_U16 = 0              # put-back char (with CCF_USE_LAST_U16)
        # Dollar-expansion (doc mode)
        self.dollar_buf = None
        self.dollar_cnt = 0
        # Line/statistics
        self.min_line = 0
        self.max_line = 0
        self.last_line_num = 0
        self.lock_cnt = 0
        self.error_cnt = 0
        self.warning_cnt = 0
        # Char bitmaps
        self.char_bmp_alpha_numeric = charmaps.alpha_numeric
        # Hash table context (stack of saved contexts via .next)
        self.htc = CLexHashTableContext()
        self.hash_entry = None         # CHash found for current TK_IDENT
        self.abs_cnts = None
        self.asm_undef_hash = None
        self.local_var_entry = None
        self.lb_leave = None
        self.cur_help_idx = None
        # Buffers and include stack
        self.cur_buf_ptr = 0           # index into current file's buf
        self.lex_include_stk = None    # CLexFile
        self.lex_prs_stk = None        # save points (CLexFile snapshots)
        self.fun_lex_file = None
        self.next_stream_blk = None
        self.last_stream_blk = None
        # AOT / pass state
        self.aot = None
        self.pass_ = 0
        self.opts = 0
        self.pass_trace = None
        self.saved_pass_trace = None
        # Float op state (used by parser)
        self.cur_ic_float_op_num = 0
        self.last_ic_float_op_num = 0
        self.last_float_op_ic = 0
        self.last_dont_pushable = 0
        self.last_dont_popable = 0
        self.last_float_op_pos = 0
        self.dont_push_float = 0
        self.coc = None
        self.ps = None
        self.aotc = None
        self.aot_depth = 0
        self.pmt_line = 0


def _ensure_nul(buf):
    """C buffers are NUL-terminated; guarantee the Python bytes are too."""
    if buf and buf[-1] != 0:
        buf = buf + b"\x00"
    return buf


def CmpCtrlNew(buf=None, flags=0, filename=None):
    """CmpCtrlNew (Compiler/Lex.HC): MAlloc and init CCmpCtrl."""
    cc = CCmpCtrl()
    cc.flags = flags
    cc.opts = (1 << OPTf_WARN_UNUSED_VAR) | (1 << OPTf_WARN_HEADER_MISMATCH)
    cc.htc.hash_mask = HTG_TYPE_MASK - HTT_IMPORT_SYS_SYM
    cc.htc.define_hash_table = cc.htc.hash_table_lst = \
        cc.htc.glbl_hash_table = cc.htc.local_hash_table = Fs.hash_table
    if flags & CCF_KEEP_AT_SIGN:
        cc.char_bmp_alpha_numeric = charmaps.alpha_numeric_no_at
    else:
        cc.char_bmp_alpha_numeric = charmaps.alpha_numeric
    tmpf = LexFilePush(cc)
    if filename is not None:
        tmpf.full_name = filename
    else:
        tmpf.full_name = blkdev.tmp_filename
    if flags & CCF_PMT:
        buf = b"\x00" * 8
    buf = _ensure_nul(buf if buf else b"")
    tmpf.buf = buf
    tmpf.buf_ptr = tmpf.line_start = cc.cur_buf_ptr = 0
    tmpf.line_num = 1
    return cc

def CmpCtrlDel(cc):
    """CmpCtrlDel (Compiler/Lex.HC): free everything.  Python has a GC,
    but the free order is kept for fidelity and to catch leaked refs."""
    while LexFilePop(cc):
        pass
    cc.lex_prs_stk = None
    cc.htc.next = None
    cc.ps = None
    cc.cur_str = None
    cc.cur_help_idx = None
    cc.dollar_buf = None


def LexFilePush(cc):
    """LexFilePush (Compiler/Lex.HC): push a new CLexFile (include)."""
    res = CLexFile()
    res.next = cc.lex_include_stk
    if res.next is not None:
        res.depth = res.next.depth + 1
    else:
        res.depth = -1  # Include depth starts with -1
    cc.lex_include_stk = res
    return res


def LexFilePop(cc):
    """LexFilePop (Compiler/Lex.HC): pop the current CLexFile."""
    tmpf = cc.lex_include_stk
    if tmpf is None:
        return None
    cc.lex_include_stk = tmpf.next
    if cc.lex_include_stk is not None or not (cc.flags & CCF_DONT_FREE_BUF):
        if tmpf.flags & LFSF_DOC:
            tmpf.doc = None  # DocDel when DolDoc port lands
        else:
            tmpf.buf = None
    tmpf.full_name = None
    return cc.lex_include_stk


def LexBackupLastChar(cc):
    """LexBackupLastChar (Compiler/LexLib.HC): save put-back char state."""
    tmpf = cc.lex_include_stk
    tmpf.buf_ptr = cc.cur_buf_ptr
    if cc.flags & CCF_USE_LAST_U16:
        tmpf.last_U16 = cc.last_U16
        cc.flags &= ~CCF_USE_LAST_U16
    else:
        tmpf.last_U16 = 0


def LexPush(cc):
    """LexPush (Compiler/LexLib.HC): create a token-stream save point."""
    LexBackupLastChar(cc)
    if cc.lex_include_stk.last_U16:
        cc.flags |= CCF_USE_LAST_U16
    snap = CLexFile()
    src = cc.lex_include_stk
    for name in CLexFile.__slots__:
        if name != "next":  # original: MemCpy all but the first pointer
            setattr(snap, name, getattr(src, name))
    snap.next = cc.lex_prs_stk
    cc.lex_prs_stk = snap


def LexPopRestore(cc):
    """LexPopRestore (Compiler/LexLib.HC): restore a token-stream save point."""
    tmpf = cc.lex_prs_stk
    cc.cur_buf_ptr = tmpf.buf_ptr
    cc.last_U16 = tmpf.last_U16
    if cc.last_U16:
        cc.flags |= CCF_USE_LAST_U16
    else:
        cc.flags &= ~CCF_USE_LAST_U16
    cur = cc.lex_include_stk
    for name in CLexFile.__slots__:
        if name != "next":
            setattr(cur, name, getattr(tmpf, name))
    cc.lex_prs_stk = tmpf.next


def LexPopNoRestore(cc):
    """LexPopNoRestore (Compiler/LexLib.HC): don't restore the save point."""
    tmpf = cc.lex_prs_stk
    cc.lex_prs_stk = tmpf.next


def LexDollar(cc, doc, doc_e):
    """LexDollar (Compiler/Lex.HC): doc-mode '$' macro expansion.
    DolDoc not ported yet."""
    raise NotImplementedError("LexDollar: DolDoc lexing not yet ported")


def LexInStr(cc, buf, size, str_done):
    """LexInStr (Compiler/Lex.HC): lex a string literal chunk into the
    caller's buffer `buf` (bytes, room for size bytes); on exit str_done
    (caller-provided one-element list, the C out-param) tells whether the
    closing quote was found.  Returns the number of bytes written.
    Note the original's quirk: the NUL written before returning on a
    closing quote is counted in the return value."""
    done = str_done
    done[0] = True
    i = 0
    while i < size - 1:
        ch = LexGetChar(cc)
        if ch == 0 or ch == ord('"'):
            done[0] = True
            buf[i] = 0
            return i + 1
        if ch == ord('\\'):
            ch = LexGetChar(cc)
            if ch == ord('0'):
                buf[i] = 0
            elif ch == ord('\''):
                buf[i] = 0x27
            elif ch == ord('`'):
                buf[i] = 0x60
            elif ch == ord('\\'):
                buf[i] = 0x5c
            elif ch == ord('"'):
                buf[i] = 0x22
            elif ch == DOLLAR:  # source writes "$$" == char 0x24
                buf[i] = 0x24
            elif ch == ord('n'):
                buf[i] = CH_LF
            elif ch == ord('r'):
                buf[i] = CH_CR
            elif ch == ord('t'):
                buf[i] = CH_TAB
            elif ch in (ord('x'), ord('X')):
                j = 0
                for _ in range(2):
                    ch = cmplibs.to_upper(LexGetChar(cc))
                    if charmaps.bt('hex_numeric', ch):
                        j = ((j << 4) + (ch - ord('0'))) if ch <= ord('9') \
                            else ((j << 4) + (ch - ord('A') + 10))
                    else:
                        cc.flags |= CCF_USE_LAST_U16
                        break
                buf[i] = j  # ALWAYS written, even on a bad hex digit
            else:
                cc.flags |= CCF_USE_LAST_U16
                buf[i] = ord('\\')
            i += 1
            continue
        if ch == DOLLAR:  # "$$" in the original source
            buf[i] = 0x24
            i += 1
            if cc.dollar_cnt:
                cc.dollar_cnt -= 1
            elif LexGetChar(cc) != DOLLAR:
                cc.dollar_cnt = 1
                cc.flags |= CCF_USE_LAST_U16
            continue
        buf[i] = ch
        i += 1
    done[0] = False
    return i
def LexSkipEol(cc):
    """LexSkipEol (Compiler/Lex.HC): GetChar to NULL until end-of-line."""
    while charmaps.bt('non_eol', LexGetChar(cc)):
        pass


def LexFirstRem(cc, marker, _len=None):
    """LexFirstRem (Compiler/Lex.HC): GetChar chars until the marker char
    (or NUL).  Sets USE_LAST_U16 if a marker char was found (not on EOF).
    Returns the collected bytes, NUL-terminated.  If _len is a list with
    one slot, the length is stored in it (original used an out-param)."""
    out = bytearray()
    i = 0
    while True:
        i = LexGetChar(cc)
        if not i or (marker is not None and i in marker):
            break
        out.append(i)
    if i:
        cc.flags |= CCF_USE_LAST_U16
    if _len is not None:
        _len[0] = len(out)
    return bytes(out) + b"\x00"


def LexIncludeStr(cc, abs_filename, src, actual_file):
    """LexIncludeStr (Compiler/Lex.HC): switch the lexer onto a new file."""
    LexBackupLastChar(cc)
    tmpf = LexFilePush(cc)
    if actual_file:
        tmpf.full_name = abs_filename
    else:
        tmpf.full_name = blkdev.tmp_filename
    tmpf.line_num = 1
    tmpf.flags = 0
    tmpf.buf = src
    tmpf.buf_ptr = 0
    tmpf.line_start = 0
    cc.cur_buf_ptr = 0
    tmpf.last_U16 = 0


def LexGetChar(cc):
    """LexGetChar (Compiler/Lex.HC): get the next source character.
    Allows a one-char put-back via CCF_USE_LAST_U16/last_U16.

    Python port notes:
      * The doc-file branch raises NotImplementedError (DolDoc not ported).
      * The CCF_PMT branch raises NotImplementedError too (prompt mode).
      * Return value is an int 0..255; TK_EOF marks true end of input.
    """
    if cc.flags & CCF_USE_LAST_U16:
        cc.flags &= ~CCF_USE_LAST_U16
        return cc.last_U16  # original returns last_U16 directly (no lgc_done)
    while True:
        tmpf = cc.lex_include_stk
        if tmpf.flags & LFSF_DOC:
            raise NotImplementedError("LexGetChar: DolDoc lexing not yet ported")
        if cc.cur_buf_ptr is None or cc.cur_buf_ptr >= len(tmpf.buf):
            cc.cur_buf_ptr = None
            ch = 0  # treat as NUL
        else:
            ch = tmpf.buf[cc.cur_buf_ptr]
            cc.cur_buf_ptr += 1
        cc.last_U16 = ch
        if ch == 0:
            # End of buffer (NUL byte): lgc_here
            tmpf = cc.lex_include_stk
            if tmpf.flags & LFSF_DOC:
                raise NotImplementedError("LexGetChar: DolDoc lexing not yet ported")
            if tmpf.next:
                parent = LexFilePop(cc)   # returns the parent file
                cc.cur_buf_ptr = parent.buf_ptr
                cc.flags &= ~CCF_USE_LAST_U16
                if not parent.last_U16:
                    continue  # goto lgc_start1: keep reading parent
                cc.last_U16 = parent.last_U16
                # fall through to lgc_done
            else:
                if cc.flags & CCF_PMT:
                    raise NotImplementedError(
                        "LexGetChar: CCF_PMT command-line mode not ported")
                cc.cur_buf_ptr = len(tmpf.buf) - 1  # rewind onto the NUL
                cc.last_U16 = TK_EOF
        elif ch == CH_CURSOR:
            continue  # goto lgc_start1
        elif ch == CH_LF:
            tmpf = cc.lex_include_stk
            if not (tmpf.flags & LFSF_DOC):
                tmpf.line_num += 1
                cmp.compiled_lines += 1
                tmpf.line_start = cc.cur_buf_ptr  # char after the LF
        # lgc_done
        if cc.last_U16 == CH_SHIFT_SPACE:
            cc.last_U16 = CH_SPACE
        if cc.opts & OPTf_ECHO and 0 <= cc.last_U16 < 256 \
                and charmaps.bt('printable', cc.last_U16):
            pass  # '' echo not ported
        return cc.last_U16