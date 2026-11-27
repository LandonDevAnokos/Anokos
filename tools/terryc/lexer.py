"""Lexer and preprocessor: port of src/Compiler/LexLib.TC, Lex.TC and the
error reporting of CExcept.TC.

Input pointers: TerryC's `U8 *cur_buf_ptr` is the pair
(`cc.cur_buf`, `cc.cur_buf_ptr`): a bytes object and an index.  Reading past
the end of the bytes reads the terminating 0.  `cc.cur_buf is None` is a
NULL pointer.  CLexFile.buf_ptr saves the same pair as a tuple.
"""
import sys

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import doldoc
import vfs

LEX_ZEROS = b""      # &lex_zeros: reads as 0


class Glbl:
    """Kernel/compiler globals the lexer reads."""
    sys_run_level_doc = True       # Bt(&sys_run_level,RLf_DOC)
    tmp_filename = b"B:/Home/Tmp.DD.Z"   # blkdev.tmp_filename
    quiet = False


def _getc(buf, i):
    return buf[i] if i < len(buf) else 0


# --------------------------------------------------------------- CExcept.TC

def LexPutPos(cc):
    f = cc.lex_include_stk
    name = f.full_name.decode("latin-1") if f and f.full_name else "?"
    line = f.line_num if f else 0
    tok = cc.token
    if tok in (TK_IDENT, TK_STR) and cc.cur_str is not None:
        t = cc.cur_str.decode("latin-1")
    elif tok == TK_I64:
        t = "INT:%X" % (cc.cur_i64 & M64)
    elif 32 <= tok < 127:
        t = chr(tok)
    else:
        t = "T:%X" % tok
    sys.stderr.write(f'"{t}" {name},{line}\n')


def PrintErr(msg):
    sys.stderr.write("ERROR: " + (msg.decode("latin-1") if isinstance(msg, bytes) else msg))


def PrintWarn(msg):
    if not Glbl.quiet:
        sys.stderr.write("WARNING: " + (msg.decode("latin-1") if isinstance(msg, bytes) else msg))


def LexWarn(cc, s=None):
    """LexWarn (CExcept.TC): print a warning and count it."""
    if s and not Glbl.quiet:
        PrintWarn(s)
        if cc.htc.fun:
            sys.stderr.write("in fun '%s'.\n" % cc.htc.fun.str.decode("latin-1"))
        else:
            LexPutPos(cc)
    cc.warning_cnt += 1


def LexExcept(cc, s=None):
    """LexExcept (CExcept.TC): print the error and position, throw
    'Compiler'."""
    if s:
        PrintErr(s)
    LexPutPos(cc)
    cc.error_cnt += 1
    raise TerryCExcept(EXCEPT_COMPILER, s)


def ParenWarning(cc):
    if Bt(cc.opts, OPTf_WARN_PAREN) and not (cc.lex_include_stk.flags & LFSF_DEFINE):
        LexWarn(cc, "Unnecessary parenthesis ")


def UnusedExternWarning(cc, tmpc):
    PrintWarn("Unused extern '%s'\n" % tmpc.str.decode("latin-1"))
    cc.warning_cnt += 1


# ------------------------------------------------------------- KHashB.TC

def HashSrcFileSet(cc, h, line_num_offset=0):
    """HashSrcFileSet (KHashB.TC): set src_link "FL:file,line", the help
    index, and HTF_PRIVATE under OPTf_KEEP_PRIVATE."""
    tmpf = cc.lex_include_stk
    line_num = tmpf.line_num + line_num_offset
    if line_num < 1:
        line_num = 1
    h.src_link = b"FL:" + tmpf.full_name + b"," + str(line_num).encode()
    if Bt(cc.opts, OPTf_KEEP_PRIVATE):
        h.type |= HTF_PRIVATE
    if cc.cur_help_idx:
        h.idx = cc.cur_help_idx
    else:
        h.idx = None


# --------------------------------------------------------------- LexLib.TC

def SrcFileDft(name):
    """SrcFileDft (LexLib.TC): default extension .TC.Z, falling back to a
    TempleOS .HC file."""
    res = vfs.ExtDft(name, b"TC.Z")
    if vfs.FileExtDot(name) is None and not vfs.FileFind(res):
        legacy = vfs.ExtDft(name, b"HC.Z")
        if vfs.FileFind(legacy):
            return legacy
    return res


def LexBackupLastChar(cc):
    tmpf = cc.lex_include_stk
    tmpf.buf_ptr = None if cc.cur_buf is None else (cc.cur_buf, cc.cur_buf_ptr)
    if cc.flags & CCF_USE_LAST_U16:
        tmpf.last_U16 = cc.last_U16
        cc.flags &= ~CCF_USE_LAST_U16
    else:
        tmpf.last_U16 = 0


def _set_ptr(cc, p):
    if p is None:
        cc.cur_buf = None
        cc.cur_buf_ptr = 0
    else:
        cc.cur_buf, cc.cur_buf_ptr = p


def LexPush(cc):
    """Create token-stream save point."""
    LexBackupLastChar(cc)
    if cc.lex_include_stk.last_U16:
        cc.flags |= CCF_USE_LAST_U16
    tmpf = CLexFile()
    tmpf.copy_from(cc.lex_include_stk)
    tmpf.next = cc.lex_prs_stk
    cc.lex_prs_stk = tmpf


def LexPopRestore(cc):
    """Restore token-stream saved-point."""
    tmpf = cc.lex_prs_stk
    _set_ptr(cc, tmpf.buf_ptr)
    cc.last_U16 = tmpf.last_U16
    if cc.last_U16:
        cc.flags |= CCF_USE_LAST_U16
    else:
        cc.flags &= ~CCF_USE_LAST_U16
    dst = cc.lex_include_stk
    nxt = dst.next
    dst.copy_from(tmpf)     # everything but ->next
    dst.next = nxt
    cc.lex_prs_stk = tmpf.next


def LexPopNoRestore(cc):
    cc.lex_prs_stk = cc.lex_prs_stk.next


def MemberMetaData(needle_str, haystack_member_lst):
    meta = haystack_member_lst.meta
    while meta:
        if meta.str == needle_str:
            return meta.user_data
        meta = meta.next
    return 0


def MemberMetaFind(needle_str, haystack_member_lst):
    meta = haystack_member_lst.meta
    while meta:
        if meta.str == needle_str:
            return meta
        meta = meta.next
    return None


def MemberFind(needle_str, haystack_class):
    """MemberFind (LexLib.TC): search the class's member tree, then its base
    classes."""
    needle_str = StrNew(needle_str)
    while True:
        tmpm = haystack_class.member_lst_and_root
        while tmpm:
            i = StrCmp(tmpm.str, needle_str)
            if not i:
                tmpm.use_cnt += 1
                return tmpm
            if i <= 0:
                tmpm = tmpm.left
            else:
                tmpm = tmpm.right
        haystack_class = haystack_class.base_class
        if not haystack_class:
            return None


def MemberClassBaseFind(needle_class, haystack_class):
    tmpm = haystack_class.member_class_base_root
    while tmpm:
        if needle_class is tmpm.member_class_base:
            return tmpm
        if cls_lt(needle_class, tmpm.member_class_base):
            tmpm = tmpm.left_class_base
        else:
            tmpm = tmpm.right_class_base
    return None


def MemberAdd(cc, tmpm, tmpc, mode):
    """MemberAdd (LexLib.TC): add to the class's name tree and member list.
    `tmpc.last_in_member_lst is tmpc` stands for &tmpc->member_lst_and_root
    (an empty list)."""
    st = tmpm.str
    if MemberFind(st, tmpc) and st not in (b"pad", b"reserved", b"_anon_"):
        LexExcept(cc, "Duplicate member at ")
    # tree insert
    if tmpc.member_lst_and_root is None:
        tmpc.member_lst_and_root = tmpm
    else:
        tmpm2 = tmpc.member_lst_and_root
        while True:
            if StrCmp(tmpm2.str, st) <= 0:
                if tmpm2.left is None:
                    tmpm2.left = tmpm
                    break
                tmpm2 = tmpm2.left
            else:
                if tmpm2.right is None:
                    tmpm2.right = tmpm
                    break
                tmpm2 = tmpm2.right

    if mode == PRS1B_LOCAL_VAR:
        tmpm.member_class_base = cls_base(tmpm.member_class)
        if Bt(cc.opts, OPTf_WARN_DUP_TYPES) and MemberClassBaseFind(tmpm.member_class_base, tmpc):
            LexWarn(cc, "Duplicate type at ")
        if tmpc.member_class_base_root is None:
            tmpc.member_class_base_root = tmpm
        else:
            tmpm2 = tmpc.member_class_base_root
            while True:
                if tmpm.member_class_base is tmpm2.member_class_base:
                    break
                if cls_lt(tmpm.member_class_base, tmpm2.member_class_base):
                    if tmpm2.left_class_base is None:
                        tmpm2.left_class_base = tmpm
                        break
                    tmpm2 = tmpm2.left_class_base
                else:
                    if tmpm2.right_class_base is None:
                        tmpm2.right_class_base = tmpm
                        break
                    tmpm2 = tmpm2.right_class_base
    else:
        tmpm.member_class_base = None

    tmpm.left = None
    tmpm.right = None
    tmpm.left_class_base = None
    tmpm.right_class_base = None
    last = tmpc.last_in_member_lst
    if last is None or last is tmpc:
        # last_in_member_lst==&tmpc->member_lst_and_root: the list was empty
        # and the tree insert above already made tmpm the head.
        tmpc.member_lst_and_root = tmpm
    else:
        last.next = tmpm
    tmpc.last_in_member_lst = tmpm


def MemberLstNew(_reg):
    res = CMemberLst()
    res.reg = _reg
    return res


def MemberLstCmp(tmpm1, tmpm2, cnt=I64_MAX):
    while tmpm1 and tmpm2:
        c = cnt
        cnt -= 1
        if not c:
            break
        if (StrCmp(tmpm1.str, tmpm2.str) or tmpm1.member_class is not tmpm2.member_class or
                tmpm1.member_class_base is not tmpm2.member_class_base):
            return False
        if tmpm1.flags & MLF_DFT_AVAILABLE or tmpm2.flags & MLF_DFT_AVAILABLE:
            if (tmpm1.flags & (MLF_DFT_AVAILABLE | MLF_STR_DFT_AVAILABLE)) !=                     (tmpm2.flags & (MLF_DFT_AVAILABLE | MLF_STR_DFT_AVAILABLE)):
                return False
            if tmpm1.flags & MLF_STR_DFT_AVAILABLE:
                if StrCmp(tmpm1.dft_val, tmpm2.dft_val):
                    return False
            elif tmpm1.dft_val != tmpm2.dft_val:
                return False
        tmpm1 = tmpm1.next
        tmpm2 = tmpm2.next
    return cnt < 0 or (not tmpm1 and not tmpm2)


def MemberLstDel(tmpm):
    pass


def ClassMemberLstDel(tmpc):
    tmpc.size = 0
    tmpc.last_in_member_lst = tmpc
    tmpc.member_lst_and_root = None
    tmpc.member_class_base_root = None
    tmpc.member_cnt = 0
    if tmpc.type & HTT_FUN:
        tmpc.arg_cnt = 0


def LexExtStr(cc, _size=None, lex_next=True):
    """LexExtStr: join adjacent TK_STR tokens into one string.  `_size` (a
    Ref or None) gets the size including the terminator."""
    ln = cc.cur_str_len
    st = cc.cur_str
    cc.cur_str = None
    while cc.token == TK_STR:
        st1 = st
        len1 = ln
        if not lex_next and LexGetChar(cc) != ord("\\"):
            cc.flags |= CCF_USE_LAST_U16
            break
        if Lex(cc) == TK_STR:
            len2 = cc.cur_str_len
            st2 = cc.cur_str
            cc.cur_str = None
            ln = len1 + len2 - 1
            st = (st1[:len1 - 1] if len1 > 1 else b"") + st2
    if _size is not None:
        _size.v = ln
    return st


# ------------------------------------------------------------------ Lex.TC

def LexFilePush(cc):
    res = CLexFile()
    res.next = cc.lex_include_stk
    if res.next:
        res.depth = res.next.depth + 1
    else:
        res.depth = -1
    cc.lex_include_stk = res
    return res


def LexFilePop(cc):
    tmpf = cc.lex_include_stk
    if tmpf:
        cc.lex_include_stk = tmpf.next
    return cc.lex_include_stk


def CmpCtrlNew(buf=None, flags=0, filename=None):
    """CmpCtrlNew (Lex.TC)."""
    cc = CCmpCtrl()
    QueInit(cc)
    cc.flags = flags
    cc.opts = 1 << OPTf_WARN_UNUSED_VAR | 1 << OPTf_WARN_HEADER_MISMATCH
    cc.htc.hash_mask = HTG_TYPE_MASK - HTT_IMPORT_SYS_SYM
    cc.htc.define_hash_table = cc.htc.hash_table_lst = \
        cc.htc.glbl_hash_table = cc.htc.local_hash_table = Fs.hash_table
    if flags & CCF_KEEP_AT_SIGN:
        cc.char_bmp_alpha_numeric = char_bmp_alpha_numeric_no_at
    else:
        cc.char_bmp_alpha_numeric = char_bmp_alpha_numeric
    tmpf = LexFilePush(cc)
    QueInit(cc.streams)
    if filename:
        tmpf.full_name = vfs.FileNameAbs(filename)
    else:
        tmpf.full_name = Glbl.tmp_filename
    if flags & CCF_PMT:
        buf = b""
    buf = bytes(buf) if buf is not None else None
    tmpf.buf = buf
    tmpf.buf_ptr = None if buf is None else (buf, 0)
    tmpf.line_start = 0
    _set_ptr(cc, tmpf.buf_ptr)
    tmpf.line_num = 1
    return cc


def CmpCtrlDel(cc):
    pass


def LexDollar(cc, doc, doc_e):
    """LexDollar: inside a string literal a DolDoc command reads as its
    "$...$" text."""
    if cc.flags & CCF_IN_QUOTES:
        if doc_e.cmd is None:
            raise NotImplementedError("Doc2PlainText of a non-command entry")
        cc.dollar_buf = b"$" + doc_e.cmd + b"$"
        cc.dollar_cnt = 2
        return True
    return False


_DOC_TEXT_OK = (DOCEF_TAG | DOCEF_DEFINE | DOCEF_TAG_CB | DOCG_BL_IV_UL | DOCEF_WORD_WRAP |
                DOCEF_HIGHLIGHT | DOCEF_SKIP | DOCEF_FILTER_SKIP)


def LexGetChar(cc):
    """LexGetChar (Lex.TC): one char from the input, walking DolDoc entries
    and popping finished #include files.  Allows one char of put-back via
    CCF_USE_LAST_U16."""
    if cc.flags & CCF_USE_LAST_U16:
        cc.flags &= ~CCF_USE_LAST_U16
        return cc.last_U16
    while True:  # lgc_start1
        src_valid = cc.cur_buf is not None
        if src_valid:
            buf = cc.cur_buf
            src = cc.cur_buf_ptr
            cc.cur_buf_ptr = src + 1
            ch = buf[src] if src < len(buf) else 0
            src += 1
            cc.last_U16 = ch
        else:
            ch = 0
            buf = None
            src = 0
        if ch == CH_CURSOR:
            continue
        if ch == 10:
            tmpf = cc.lex_include_stk
            if not (tmpf.flags & LFSF_DOC):
                tmpf.line_num += 1
                tmpf.line_start = src
            break
        if ch != 0:
            break
        # lgc_here: end of the current buffer
        tmpf = cc.lex_include_stk
        done = False
        if tmpf.flags & LFSF_DOC:
            doc = tmpf.doc
            doc_e = tmpf.cur_entry.next
            restart1 = False
            while doc_e is not doc:   # lgc_start2
                tmpf.cur_entry = doc_e
                t = doc_e.type_u8
                if t == DOCT_TEXT:
                    if doc_e.de_flags & ~_DOC_TEXT_OK and LexDollar(cc, doc, doc_e) and cc.dollar_buf:
                        tmpf.line_num = doc_e.y + 1
                        tmpf.buf_ptr = (cc.dollar_buf, 0)
                        _set_ptr(cc, tmpf.buf_ptr)
                    elif doc_e.tag:
                        tmpf.buf_ptr = (doc_e.tag, 0)
                        _set_ptr(cc, tmpf.buf_ptr)
                    else:
                        doc_e = doc_e.next
                        continue
                    restart1 = True
                    break
                elif t == DOCT_NEW_LINE:
                    tmpf.buf_ptr = (LEX_ZEROS, 0)
                    _set_ptr(cc, tmpf.buf_ptr)
                    tmpf.line_start = doc_e.next
                    tmpf.line_num = doc_e.y + 2
                    cc.last_U16 = 10
                    done = True
                    break
                elif t == DOCT_TAB:
                    tmpf.buf_ptr = (LEX_ZEROS, 0)
                    _set_ptr(cc, tmpf.buf_ptr)
                    tmpf.line_num = doc_e.y + 1
                    cc.last_U16 = 9
                    done = True
                    break
                elif t == DOCT_INS_BIN:
                    tmpf.buf_ptr = (LEX_ZEROS, 0)
                    _set_ptr(cc, tmpf.buf_ptr)
                    tmpf.line_num = doc_e.y + 1
                    cc.cur_str = None
                    cc.cur_str_len = 0
                    if doc_e.bin_data is not None:
                        cc.cur_str = bytes(doc_e.bin_data)
                        cc.cur_str_len = len(doc_e.bin_data)
                    cc.last_U16 = TK_INS_BIN
                    done = True
                    break
                elif t == DOCT_INS_BIN_SIZE:
                    tmpf.buf_ptr = (LEX_ZEROS, 0)
                    _set_ptr(cc, tmpf.buf_ptr)
                    cc.cur_i64 = len(doc_e.bin_data) if doc_e.bin_data is not None else 0
                    tmpf.line_num = doc_e.y + 1
                    cc.last_U16 = TK_INS_BIN_SIZE
                    done = True
                    break
                elif t == DOCT_SHIFTED_Y:
                    if LexDollar(cc, doc, doc_e) and cc.dollar_buf:
                        tmpf.line_num = doc_e.y + 1
                        tmpf.buf_ptr = (cc.dollar_buf, 0)
                        _set_ptr(cc, tmpf.buf_ptr)
                        restart1 = True
                        break
                    tmpf.buf_ptr = (LEX_ZEROS, 0)
                    _set_ptr(cc, tmpf.buf_ptr)
                    tmpf.line_num = doc_e.y + 1
                    if doc_e.attr < 0:
                        cc.last_U16 = TK_SUPERSCRIPT
                    elif doc_e.attr > 0:
                        cc.last_U16 = TK_SUBSCRIPT
                    else:
                        cc.last_U16 = TK_NORMALSCRIPT
                    done = True
                    break
                elif t in (DOCT_MARKER, DOCT_CURSOR):
                    doc_e = doc_e.next
                    continue
                else:
                    if LexDollar(cc, doc, doc_e) and cc.dollar_buf:
                        tmpf.line_num = doc_e.y + 1
                        tmpf.buf_ptr = (cc.dollar_buf, 0)
                        _set_ptr(cc, tmpf.buf_ptr)
                        restart1 = True
                        break
                    doc_e = doc_e.next
                    continue
            if done:
                break
            if restart1:
                continue
            tmpf.cur_entry = doc.last   # When take next, will still be end.
        tmpf = cc.lex_include_stk
        if tmpf.next:
            tmpf = LexFilePop(cc)
            _set_ptr(cc, tmpf.buf_ptr)
            cc.flags &= ~CCF_USE_LAST_U16
            cc.last_U16 = tmpf.last_U16
            if not cc.last_U16:
                continue
            break
        else:
            if cc.flags & CCF_PMT:
                raise NotImplementedError("command line prompt")
            if src_valid:
                cc.cur_buf_ptr = src - 1
            cc.last_U16 = TK_EOF
            break
    if cc.last_U16 == CH_SHIFT_SPACE:
        cc.last_U16 = CH_SPACE
    return cc.last_U16


def LexSkipEol(cc):
    while True:
        ch = LexGetChar(cc)
        if not BtBmp(char_bmp_non_eol, ch):
            break


def LexFirstRem(cc, marker, _len=None):
    res = bytearray()
    while True:
        i = LexGetChar(cc)
        if not i or (i < 256 and bytes([i]) in marker):
            break
        res.append(i & 0xFF)
    if i:
        cc.flags |= CCF_USE_LAST_U16
    return bytes(res)


def LexIncludeStr(cc, abs_filename, src, actual_file):
    """Push a string (a #define body, a stream block) as a new input."""
    LexBackupLastChar(cc)
    tmpf = LexFilePush(cc)
    if actual_file:
        tmpf.full_name = bytes(abs_filename)
    else:
        tmpf.full_name = Glbl.tmp_filename
    tmpf.line_num = 1
    src = bytes(src)
    z = src.find(b"\0")
    if z >= 0:
        src = src[:z]
    tmpf.buf = src
    tmpf.buf_ptr = (src, 0)
    tmpf.line_start = 0
    _set_ptr(cc, tmpf.buf_ptr)


_cmp_type_flags_src_code = (1 << DOCT_TEXT | 1 << DOCT_TAB | 1 << DOCT_INS_BIN | 1 << DOCT_INS_BIN_SIZE)


def LexAttachDoc(cc, tmpf=None, doc=None, abs_filename=None, doc_e=None, col=0):
    """LexAttachDoc (Lex.TC): start lexing a document."""
    if doc is None:
        src = vfs.FileRead(abs_filename)
        if src is None:
            raise FileNotFoundError(abs_filename.decode("latin-1"))
        doc = doldoc.LexDocRead(abs_filename, src)
    if tmpf is None:
        LexBackupLastChar(cc)
        tmpf = LexFilePush(cc)
    if doc_e is None:
        doc_e = doc.next
    tmpf.full_name = bytes(doc.filename)
    tmpf.doc = doc
    while doc_e is not doc:
        if _cmp_type_flags_src_code >> doc_e.type_u8 & 1:
            break
        doc_e = doc_e.next
        col = doc_e.min_col if doc_e is not doc else 0
    if doc_e is not doc:
        col = ClampI64(col, doc_e.min_col, doc_e.max_col)
        tmpf.line_start = doc_e
        tmpf.buf = None
        tmpf.line_num = doc_e.y + 1
        if doc_e.type_u8 == DOCT_TEXT:
            tmpf.cur_entry = doc_e
            tmpf.buf_ptr = (doc_e.tag, 0)
        else:
            tmpf.cur_entry = doc_e.last
            tmpf.buf_ptr = (LEX_ZEROS, 0)
        tmpf.flags = LFSF_DOC
    else:
        col = 0
        tmpf.buf = b""
        tmpf.buf_ptr = (b"", 0)
        tmpf.line_start = 0
        tmpf.line_num = 1
        tmpf.flags = 0
    b, i = tmpf.buf_ptr
    _set_ptr(cc, (b, i + col))
    tmpf.last_U16 = 0


def LexInStr(cc, buf, size):
    """LexInStr: read string-literal chars into buf (a bytearray, appended
    to).  Returns (count, done)."""
    i = 0
    while i < size - 1:
        ch = LexGetChar(cc)
        if not ch or ch == ord('"'):
            buf.append(0)
            i += 1
            return i, True
        elif ch == ord("\\"):
            ch = LexGetChar(cc)
            if ch == ord("0"):
                buf.append(0)
            elif ch == ord("'"):
                buf.append(ord("'"))
            elif ch == ord("`"):
                buf.append(ord("`"))
            elif ch == ord("\\"):
                buf.append(ord("\\"))
            elif ch == ord('"'):
                buf.append(ord('"'))
            elif ch == ord("d"):
                buf.append(ord("$"))
            elif ch == ord("n"):
                buf.append(10)
            elif ch == ord("r"):
                buf.append(13)
            elif ch == ord("t"):
                buf.append(9)
            elif ch in (ord("x"), ord("X")):
                j = 0
                for k in range(2):
                    ch = ToUpper(LexGetChar(cc))
                    if BtBmp(char_bmp_hex_numeric, ch):
                        if ch <= ord("9"):
                            j = (j << 4) + ch - ord("0")
                        else:
                            j = (j << 4) + ch - ord("A") + 10
                    else:
                        cc.flags |= CCF_USE_LAST_U16
                        break
                buf.append(j & 0xFF)
            else:
                cc.flags |= CCF_USE_LAST_U16
                buf.append(ord("\\"))
            i += 1
        elif ch == ord("$"):
            buf.append(ord("$"))
            i += 1
            if cc.dollar_cnt:
                cc.dollar_cnt -= 1
            elif LexGetChar(cc) != ord("$"):
                cc.dollar_cnt = 1
                cc.flags |= CCF_USE_LAST_U16
        else:
            buf.append(ch & 0xFF)
            i += 1
    return i, False


def Pow10I64(i):
    """Pow10I64 (KMathB.TC): 10.0`i from the table filled with Pow10()."""
    if i > 308:
        return float("inf")
    if i < -308:
        return 0.0
    return float(10.0 ** i) if i >= 0 else 1.0 / (10.0 ** -i) if i > -23 else 10.0 ** i


def _skip_cond(cc, j, stop_at_else):
    """The `do {...} while (j)` loops that skip a false #if branch.
    Returns True if it ran into EOF (token set to TK_EOF)."""
    while j:
        ch = LexGetChar(cc)
        if ch:
            if ch == ord("#"):
                if not Lex(cc):
                    return "end"
                i = PrsKeyWord(cc)
                if i in (KW_IF, KW_IFDEF, KW_IFNDEF, KW_IFAOT, KW_IFJIT):
                    j += 1
                elif i == KW_ENDIF:
                    j -= 1
                elif stop_at_else and i == KW_ELSE and j == 1:
                    break
        else:
            cc.token = TK_EOF
            return "end"
    return None


def Lex(cc):
    """Lex (Lex.TC): fetch the next token, handling #directives and
    #define expansion."""
    cc.last_line_num = cc.lex_include_stk.line_num
    goto = None
    while True:
        # lex_cont
        if goto is None:
            ch = LexGetChar(cc)
        else:
            ch = goto
            goto = None
        if ch == 0:
            cc.token = TK_EOF
            return cc.token
        if ch in (TK_SUPERSCRIPT, TK_SUBSCRIPT, TK_NORMALSCRIPT) or ch == ord("@") or \
                ord("A") <= ch <= ord("Z") or ord("a") <= ch <= ord("z") or ch == ord("_") or 128 <= ch <= 255:
            if ch == ord("@") and cc.flags & CCF_KEEP_AT_SIGN:
                cc.token = ch
                break
            if ch == TK_SUPERSCRIPT:
                ch = ord(">")
            elif ch == TK_SUBSCRIPT:
                ch = ord("<")
            elif ch == TK_NORMALSCRIPT:
                ch = ord("=")
            # lex_ident
            buf = bytearray([ch])
            bmp = cc.char_bmp_alpha_numeric
            while True:
                if len(buf) >= STR_LEN:
                    LexExcept(cc, "Ident limited to STR_LEN chars at ")
                ch = LexGetChar(cc)
                if not ch:
                    break
                elif BtBmp(bmp, ch):
                    buf.append(ch)
                elif ch == TK_SUPERSCRIPT:
                    buf.append(ord(">"))
                elif ch == TK_SUBSCRIPT:
                    buf.append(ord("<"))
                elif ch == TK_NORMALSCRIPT:
                    buf.append(ord("="))
                else:
                    cc.flags |= CCF_USE_LAST_U16
                    break
            name = bytes(buf)
            tmph = None
            if cc.htc.local_var_lst:
                cc.local_var_entry = MemberFind(name, cc.htc.local_var_lst)
            else:
                cc.local_var_entry = None
            if not cc.local_var_entry and cc.htc.hash_table_lst:
                tmph = HashFind(name, cc.htc.hash_table_lst, cc.htc.hash_mask)
            j = tmph.type if tmph else 0
            if j & HTT_DEFINE_STR and not (cc.flags & CCF_NO_DEFINES):
                LexIncludeStr(cc, tmph.str, tmph.data, False)
                cc.lex_include_stk.flags |= LFSF_DEFINE
                continue
            cc.hash_entry = tmph
            cc.cur_str = name
            cc.cur_str_len = len(name) + 1
            cc.token = TK_IDENT
            break
        if ord("0") <= ch <= ord("9"):
            i = ch - ord("0")
            ch = ToUpper(LexGetChar(cc))
            if ch == ord("X"):
                while True:
                    ch = ToUpper(LexGetChar(cc))
                    if BtBmp(char_bmp_hex_numeric, ch):
                        if ch <= ord("9"):
                            i = I64((i << 4) + ch - ord("0"))
                        else:
                            i = I64((i << 4) + ch - ord("A") + 10)
                    else:
                        cc.cur_i64 = i
                        cc.flags |= CCF_USE_LAST_U16
                        cc.token = TK_I64
                        break
                break
            elif ch == ord("B"):
                while True:
                    ch = LexGetChar(cc)
                    if ch == ord("0"):
                        i = I64(i << 1)
                    elif ch == ord("1"):
                        i = I64((i << 1) + 1)
                    else:
                        cc.cur_i64 = i
                        cc.flags |= CCF_USE_LAST_U16
                        cc.token = TK_I64
                        break
                break
            is_int = False
            while True:
                if BtBmp(char_bmp_dec_numeric, ch):
                    i = I64(i * 10 + ch - ord("0"))
                else:
                    if ch in (ord("."), ord("e"), ord("E")):
                        break
                    is_int = True
                    break
                ch = LexGetChar(cc)
            if not is_int and ch == ord("."):
                ch = LexGetChar(cc)
                if ch == ord("."):
                    cc.flags |= CCF_LAST_WAS_DOT
                    is_int = True
            if is_int:
                cc.cur_i64 = i
                cc.flags |= CCF_USE_LAST_U16
                cc.token = TK_I64
                break
            _lex_float(cc, i, ch)
            break
        if ch == ord('"'):
            cc.flags |= CCF_IN_QUOTES
            out = bytearray()
            while True:
                part = bytearray()
                j, done = LexInStr(cc, part, STR_LEN)
                out += part
                if done:
                    break
            cc.cur_str = bytes(out[:-1]) if out and out[-1] == 0 else bytes(out)
            cc.cur_str_len = len(out)
            cc.flags &= ~CCF_IN_QUOTES
            cc.token = TK_STR
            break
        if ch == ord("'"):
            if cc.flags & CCF_NO_CHAR_CONST:
                continue
            k = 0
            for j in range(8):
                ch = LexGetChar(cc)
                if not ch or ch == ord("'"):
                    break
                if ch == ord("\\"):
                    ch = LexGetChar(cc)
                    if ch == ord("0"):
                        b = 0
                    elif ch == ord("'"):
                        b = ord("'")
                    elif ch == ord("`"):
                        b = ord("`")
                    elif ch == ord('"'):
                        b = ord('"')
                    elif ch == ord("\\"):
                        b = ord("\\")
                    elif ch == ord("d"):
                        b = ord("$")
                    elif ch == ord("n"):
                        b = 10
                    elif ch == ord("r"):
                        b = 13
                    elif ch == ord("t"):
                        b = 9
                    elif ch in (ord("x"), ord("X")):
                        i = 0
                        for l_ in range(2):
                            ch = ToUpper(LexGetChar(cc))
                            if BtBmp(char_bmp_hex_numeric, ch):
                                if ch <= ord("9"):
                                    i = (i << 4) + ch - ord("0")
                                else:
                                    i = (i << 4) + ch - ord("A") + 10
                            else:
                                cc.flags |= CCF_USE_LAST_U16
                                break
                        b = i
                    else:
                        b = ord("\\")
                        cc.flags |= CCF_USE_LAST_U16
                elif ch == ord("$"):
                    ch = LexGetChar(cc)
                    b = ord("$")
                    if ch != ord("$"):
                        cc.flags |= CCF_USE_LAST_U16
                else:
                    b = ch
                k = (k & ~(0xFF << (8 * j))) | ((b & 0xFF) << (8 * j))
            else:
                j = 8
            if ch != ord("'"):
                ch = LexGetChar(cc)
                if ch and ch != ord("'"):
                    LexExcept(cc, "Char const limited to 8 chars at ")
            cc.cur_i64 = I64(k)
            cc.token = TK_CHAR_CONST
            break
        if ch == ord("#"):
            if cc.flags & CCF_KEEP_SIGN_NUM:
                cc.token = ch
                break
            r = _lex_directive(cc)
            if r == "end":
                break
            if isinstance(r, tuple):   # ("goto", ch)
                goto = r[1]
            continue
        if ch == 10:
            if not (cc.flags & CCF_KEEP_NEW_LINES):
                continue
            cc.token = ch
            break
        if ch in (TK_INS_BIN, TK_INS_BIN_SIZE):
            cc.token = ch
            break
        if ch == ord("."):
            if cc.flags & CCF_KEEP_DOT:
                cc.token = ch
                break
            if cc.flags & CCF_LAST_WAS_DOT:
                cc.flags &= ~CCF_LAST_WAS_DOT
                _lex_dot_dot(cc)
                break
            ch = LexGetChar(cc)
            if ord("0") <= ch <= ord("9"):
                _lex_float(cc, 0, ch, frac_start=True)
                break
            elif ch == ord("."):
                _lex_dot_dot(cc)
                break
            cc.flags |= CCF_USE_LAST_U16
            cc.token = ord(".")
            break
        if ch == ord("!") or ord("$") <= ch <= ord("&") or ord("(") <= ch <= ord("-") or ch == ord("/") or \
                ord(":") <= ch <= ord("?") or ch == ord("[") or ord("]") <= ch <= ord("^") or \
                ord("{") <= ch <= ord("~") or ch == ord("`"):
            i = cmp.dual_U16_tokens1[ch]
            if not i:
                if ch == ord("$"):
                    ch = LexGetChar(cc)
                    if ch == ord("$"):
                        cc.token = ord("$")
                        break
                    elif ch:
                        while True:
                            ch = LexGetChar(cc)
                            if not (ch and ch != ord("$")):
                                break
                        if not ch:
                            cc.token = TK_EOF
                            break
                        continue
                    else:
                        cc.flags |= CCF_USE_LAST_U16
                        cc.token = ord("$")
                        break
                cc.token = ch
                break
            j = LexGetChar(cc)
            if (i & 0xFFFF) == j:
                i >>= 16
                if not i:   # "/*"
                    r = _lex_comment(cc)
                    if r == "eof":
                        cc.token = TK_EOF
                        return cc.token
                    continue
                cc.token = i
                break
            i = cmp.dual_U16_tokens2[ch]
            if i:
                if (i & 0xFFFF) == j:
                    i >>= 16
                    if not i:   # "//"
                        LexSkipEol(cc)
                        if cc.flags & CCF_KEEP_NEW_LINES:
                            cc.token = 10
                            break
                        continue
                    if i in (TK_SHL, TK_SHR):
                        j = LexGetChar(cc)
                        if j == ord("="):
                            i = TK_SHL_EQU if i == TK_SHL else TK_SHR_EQU
                        else:
                            cc.flags |= CCF_USE_LAST_U16
                    cc.token = i
                    break
                i = cmp.dual_U16_tokens3[ch]
                if i:
                    if (i & 0xFFFF) == j:
                        cc.token = i >> 16
                        break
            cc.flags |= CCF_USE_LAST_U16
            cc.token = ch
            break
        # other chars (control chars, TK_TKS_NUM...) are skipped
    # lex_end
    LexGetChar(cc)   # Do this so WAS_NEW_LINE is right
    cc.flags |= CCF_USE_LAST_U16
    return cc.token


def _lex_dot_dot(cc):
    cc.token = TK_DOT_DOT
    if LexGetChar(cc) == ord("."):
        cc.token = TK_ELLIPSIS
    else:
        cc.flags |= CCF_USE_LAST_U16


def _lex_float(cc, i, ch, frac_start=False):
    """The lex_float_start part of Lex: fraction digits then exponent.
    `ch` is the first char after the '.' (or the 'e')."""
    if not frac_start and ch in (ord("e"), ord("E")):
        k = 0
    else:
        k = 0
        while True:
            if BtBmp(char_bmp_dec_numeric, ch):
                i = I64(i * 10 + ch - ord("0"))
                k += 1
            else:
                if ch in (ord("e"), ord("E")):
                    break
                cc.cur_f64 = i * Pow10I64(-k)
                cc.flags |= CCF_USE_LAST_U16
                cc.token = TK_F64
                return
            ch = LexGetChar(cc)
    ch = LexGetChar(cc)
    neg_e = False
    if ch == ord("-"):
        neg_e = True
        ch = LexGetChar(cc)
    j = 0
    while True:
        if BtBmp(char_bmp_dec_numeric, ch):
            j = j * 10 + ch - ord("0")
        else:
            if neg_e:
                cc.cur_f64 = i * Pow10I64(-j - k)
            else:
                cc.cur_f64 = i * Pow10I64(j - k)
            cc.flags |= CCF_USE_LAST_U16
            cc.token = TK_F64
            return
        ch = LexGetChar(cc)


def _lex_comment(cc):
    """Skip a nested /* */ comment."""
    j = 1
    while j:
        ch = LexGetChar(cc)
        if not ch:
            return "eof"
        while True:   # lex_check_comment
            if ch == ord("*"):
                ch = LexGetChar(cc)
                if not ch:
                    return "eof"
                if ch == ord("/"):
                    j -= 1
                    break
                continue
            elif ch == ord("/"):
                ch = LexGetChar(cc)
                if not ch:
                    return "eof"
                if ch == ord("*"):
                    j += 1
                    break
                continue
            break
    return None


def _lex_directive(cc):
    """The `case '#':` part of Lex.  Returns "end" to return the current
    token, None to continue lexing."""
    if Lex(cc) != TK_IDENT:   # skip '#'
        return "end"
    tmph = cc.hash_entry
    if not tmph:
        return "end"
    if not (tmph.type & HTT_KEYWORD):
        return "end"
    i = tmph.user_data0
    if i == KW_INCLUDE:
        if Lex(cc) != TK_STR:
            return "end"
        fbuf = SrcFileDft(cc.cur_str)
        buf2 = vfs.FileNameAbs(fbuf)
        if Glbl.sys_run_level_doc:
            LexAttachDoc(cc, None, None, buf2)
        else:
            data = vfs.FileRead(buf2)
            if data is None:
                raise FileNotFoundError(buf2.decode("latin-1"))
            LexIncludeStr(cc, buf2, data, True)
        return None
    if i == KW_DEFINE:
        _lex_define(cc)
        return None
    if i == KW_ELSE:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_ELSE
            return "end"
        return _lex_else(cc)
    if i == KW_IF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IF
            return "end"
        return _lex_if(cc)
    if i == KW_IFDEF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFDEF
            return "end"
        return _lex_ifdef(cc, True)
    if i == KW_IFNDEF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFNDEF
            return "end"
        return _lex_ifdef(cc, False)
    if i == KW_IFAOT:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFAOT
            return "end"
        return _lex_ifaot(cc, True)
    if i == KW_IFJIT:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFAOT   # (sic) Lex.TC returns TK_IFAOT here
            return "end"
        return _lex_ifaot(cc, False)
    if i == KW_ENDIF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_ENDIF
            return "end"
        return None
    if i == KW_ASSERT:
        if not Lex(cc):
            return "end"
        if not LexExpression(cc):
            LexWarn(cc, "Assert Failed ")
        return "end"
    if i == KW_EXE:
        if not Lex(cc):
            return "end"
        PrsStreamBlk(cc)
        return "end"
    if i == KW_HELP_INDEX:
        if Lex(cc) != TK_STR:
            return "end"
        cc.cur_help_idx = StrNew(LexExtStr(cc, None, False))
        return None
    if i == KW_HELP_FILE:
        if Lex(cc) != TK_STR:
            return "end"
        tmph = CHashSrcSym()
        fbuf = vfs.ExtDft(cc.cur_str, b"DD.Z")
        tmph.str = vfs.FileNameAbs(fbuf)
        tmph.type = HTT_HELP_FILE | HTF_PUBLIC
        HashSrcFileSet(cc, tmph)
        HashAdd(tmph, cc.htc.glbl_hash_table)
        return None
    return None


def _lex_define(cc):
    cc.flags |= CCF_NO_DEFINES
    if Lex(cc) == TK_IDENT:
        tmph = CHashDefineStr()
        tmph.str = cc.cur_str
        cc.cur_str = None
        tmph.type = HTT_DEFINE_STR
        HashSrcFileSet(cc, tmph)
        while True:   # skip space between define name and start
            ch = LexGetChar(cc)
            if not BtBmp(char_bmp_non_eol_white_space, ch):
                break
        buf = bytearray()
        if ch:
            in_str = False
            while True:
                if ch == ord("\\"):
                    ch = LexGetChar(cc)
                    if ch:
                        if ch != 13 and ch != 10:
                            buf += b"\\" + bytes([ch & 0xFF])
                        elif ch == 13 and LexGetChar(cc) != 10:
                            cc.flags |= CCF_USE_LAST_U16
                    else:
                        buf += b"\\"
                        break
                elif ch != 10:
                    if ch == ord('"'):
                        in_str = not in_str
                    buf.append(ch & 0xFF)
                else:
                    break
                while True:
                    ch = LexGetChar(cc)
                    if not ch:
                        break
                    if ch == ord("/"):
                        ch = LexGetChar(cc)
                        if ch == ord("/") and not in_str:
                            while True:
                                ch = LexGetChar(cc)
                                if not BtBmp(char_bmp_non_eol, ch):
                                    break
                            break
                        else:
                            buf.append(ord("/"))
                            cc.flags |= CCF_USE_LAST_U16
                    elif ch == ord("\\"):
                        ch = LexGetChar(cc)
                        if ch:
                            if ch == ord('"'):
                                buf += b"\\" + bytes([ch])
                            else:
                                cc.flags |= CCF_USE_LAST_U16
                                ch = ord("\\")
                                break
                    elif BtBmp(char_bmp_non_eol, ch):
                        if ch == ord('"'):
                            in_str = not in_str
                        buf.append(ch & 0xFF)
                    else:
                        break
                if ch != ord("\\"):
                    break
        tmph.data = bytes(buf)
        tmph.cnt = -1
        HashAdd(tmph, cc.htc.define_hash_table)
    cc.flags &= ~CCF_NO_DEFINES


def _lex_else(cc):
    if _skip_cond(cc, 1, False) == "end":
        return "end"
    return None


def _lex_if(cc):
    while True:
        cc.flags |= CCF_IN_IF
        if not Lex(cc):
            cc.flags &= ~CCF_IN_IF
            return "end"
        if LexExpression(cc):
            cc.flags &= ~CCF_IN_IF
            t = cc.token
            if t == TK_IF:
                continue
            if t == TK_IFDEF:
                return _lex_ifdef(cc, True)
            if t == TK_IFNDEF:
                return _lex_ifdef(cc, False)
            if t == TK_IFAOT:
                return _lex_ifaot(cc, True)
            if t == TK_IFJIT:
                return _lex_ifaot(cc, False)
            if t == TK_ELSE:
                return _lex_else(cc)
            if t == TK_ENDIF:
                return None
            return "end"
        else:
            cc.flags &= ~CCF_IN_IF
            if cc.token != TK_ENDIF and cc.token != TK_ELSE:
                if cc.token in (TK_IF, TK_IFDEF, TK_IFNDEF, TK_IFAOT, TK_IFJIT):
                    j = 2
                else:
                    j = 1
                if _skip_cond(cc, j, True) == "end":
                    return "end"
            return None


def _lex_ifdef(cc, want_defined):
    cc.flags |= CCF_NO_DEFINES
    if not Lex(cc):
        cc.flags &= ~CCF_NO_DEFINES
        return "end"
    cc.flags &= ~CCF_NO_DEFINES
    if cc.token != TK_IDENT:
        return "end"
    if bool(cc.hash_entry) == want_defined:
        return None
    if _skip_cond(cc, 1, True) == "end":
        return "end"
    return None


def _lex_ifaot(cc, want_aot):
    if bool(cc.flags & CCF_AOT_COMPILE) == want_aot:
        return None
    if _skip_cond(cc, 1, True) == "end":
        return "end"
    return None
