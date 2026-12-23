"""Lexer — faithful port of Compiler/Lex.HC's Lex() (the token scanner)
and the small helpers it shares with Compiler/LexLib.HC.

Port notes:
  * The original is a `switch (ch=LexGetChar(cc))` with `goto`s; here the
    cases are if/elif branches of a big dispatch and the labels are
    module-level helper functions.
  * `goto lex_end` becomes `return _lex_end(cc)`, `goto lex_cont` becomes
    `continue` in the main loop.
  * Character constants and the '$' rule: HolyC source writes "$$" but the
    char is '$' (0x24).  Comparisons use DOLLAR (0x24).
  * Quirks preserved verbatim (see comments marked QUIRK): the original's
    `i<<4+ch-'0'` operator-precedence in hex parsing, `i<<1+1` in binary,
    NUL-in-define-data, NUL counted in cur_str_len, etc.
"""

from pycompiler.charmaps import bt
from pycompiler.cmplibs import (
    ext_dft, file_read, filename_abs, pow10_i64, to_upper)
from pycompiler.cmpctrl import (
    CCmpCtrl, CmpCtrlNew, CmpCtrlDel, Fs, LexGetChar, LexIncludeStr,
    LexSkipEol, LexInStr)
from pycompiler.cmpglbls import cmp, DOLLAR
from pycompiler.constants import (
    CCF_AOT_COMPILE, CCF_IN_IF, CCF_IN_QUOTES, CCF_KEEP_AT_SIGN,
    CCF_KEEP_DOT, CCF_KEEP_NEW_LINES, CCF_KEEP_SIGN_NUM, CCF_LAST_WAS_DOT,
    CCF_NO_CHAR_CONST, CCF_NO_DEFINES, CCF_USE_LAST_U16, CH_LF,
    CCF_NO_DEFINES, CCF_USE_LAST_U16, CH_LF, HTT_DEFINE_STR, HTT_KEYWORD,
    HTF_PUBLIC, KW_ASSERT, KW_DEFINE, KW_ELSE, KW_ENDIF, KW_EXE,
    KW_HELP_FILE, KW_HELP_INDEX, KW_IF, KW_IFAOT, KW_IFDEF, KW_IFJIT,
    KW_IFNDEF, KW_INCLUDE, LFSF_DOC, LFSF_DEFINE, RLf_DOC, STR_LEN,
    TK_CHAR_CONST, TK_DOT_DOT, TK_ELLIPSIS, TK_EOF, TK_F64, TK_I64,
    TK_IDENT, TK_INS_BIN, TK_INS_BIN_SIZE, TK_NORMALSCRIPT, TK_SHL,
    TK_SHL_EQU, TK_SHR, TK_SHR_EQU, TK_STR, TK_SUBSCRIPT, TK_SUPERSCRIPT,
    TK_TKS_NUM)
from pycompiler.errors import CompilerException, lex_except, lex_warn
from pycompiler.hashes import (
    CHashDefineStr, CHashSrcSym, hash_add, hash_find)
from pycompiler import hooks


def _lex_end(cc):
    """lex_end: one more char so WAS_NEW_LINE etc. are right, put it back,
    return the pending token."""
    LexGetChar(cc)
    cc.flags |= CCF_USE_LAST_U16
    return cc.token


def _lex_ident(cc, ch):
    """lex_ident: scan an identifier (or $-free word) starting with ch.
    Returns the token, or None when a #define expansion was consumed and
    the main loop should continue."""
    i = 0
    buf = bytearray()
    buf.append(ch)
    while True:
        if i >= STR_LEN:
            lex_except(cc, "Ident limited to STR_LEN chars at ")
        ch2 = LexGetChar(cc)
        if not ch2:
            break
        elif ch2 in cc.char_bmp_alpha_numeric:
            buf.append(ch2)
        elif ch2 == TK_SUPERSCRIPT:
            buf.append(ord('>'))
        elif ch2 == TK_SUBSCRIPT:
            buf.append(ord('<'))
        elif ch2 == TK_NORMALSCRIPT:
            buf.append(ord('='))
        else:
            cc.flags |= CCF_USE_LAST_U16
            break
    buf.append(0)          # QUIRK: i is incremented past the NUL
    i += 1
    cc.local_var_entry = None
    if cc.htc.local_var_lst:
        cc.local_var_entry = hooks.MemberFind(bytes(buf[:-1]),
                                              cc.htc.local_var_lst)
    tmph = None
    if cc.local_var_entry is None and cc.htc.hash_table_lst:
        tmph = hash_find(bytes(buf[:-1]), cc.htc.hash_table_lst,
                         cc.htc.hash_mask)
    j = tmph.type if tmph else 0
    if j & HTT_DEFINE_STR and not (cc.flags & CCF_NO_DEFINES):
        # expand #define: swap onto the expansion's file
        ds = tmph
        if ds.data is None:
            # data not yet ported in full; expansion needs the stored text
            raise NotImplementedError(
                "Lex: #define expansion needs full CHashDefineStr data")
        LexIncludeStr(cc, ds.str, ds.data, False)
        cc.lex_include_stk.flags |= LFSF_DEFINE
        return None
    cc.hash_entry = tmph
    cc.cur_str = bytes(buf[:-1])
    cc.cur_str_len = i  # QUIRK: includes the NUL
    cc.token = TK_IDENT
    return _lex_end(cc)


def _lex_number(cc, ch):
    """'0'...'9' case: hex (0x), binary (0b), decimal, floats."""
    i = ch - ord('0')
    ch = to_upper(LexGetChar(cc))
    if ch == ord('X'):
        while True:
            ch = to_upper(LexGetChar(cc))
            if bt('hex_numeric', ch):
                # QUIRK: original `i=i<<4+ch-'0'` is i<<(4+(ch-'0')) by
                # C precedence — reproduced verbatim, do not "fix".
                shift = 4 + ch - ord('0') if ch <= ord('9') \
                    else 4 + ch - ord('A') + 10
                i = i << shift
            else:
                cc.cur_i64 = i
                cc.flags |= CCF_USE_LAST_U16
                cc.token = TK_I64
                return _lex_end(cc)
    elif ch == ord('B'):
        while True:
            ch = LexGetChar(cc)
            if ch == ord('0'):
                i = i << 1
            elif ch == ord('1'):
                # QUIRK: original `i=i<<1+1` is i<<(1+1), i.e. i*4.
                i = i << (1 + 1)
            else:
                cc.cur_i64 = i
                cc.flags |= CCF_USE_LAST_U16
                cc.token = TK_I64
                return _lex_end(cc)
    while True:
        if bt('dec_numeric', ch):
            i = i * 10 + ch - ord('0')
        else:
            if ch in (ord('.'), ord('e'), ord('E')):
                break
            # lex_is_int
            cc.cur_i64 = i
            cc.flags |= CCF_USE_LAST_U16
            cc.token = TK_I64
            return _lex_end(cc)
        ch = LexGetChar(cc)
    if ch == ord('.'):
        ch = LexGetChar(cc)
        if ch == ord('.'):
            cc.flags |= CCF_LAST_WAS_DOT
            cc.cur_i64 = i
            cc.flags |= CCF_USE_LAST_U16
            cc.token = TK_I64
            return _lex_end(cc)
    return _lex_float(cc, i, ch)


def _lex_float(cc, i, ch):
    """lex_float_start: i is the mantissa built so far, ch the lookahead."""
    k = 0
    while True:
        if bt('dec_numeric', ch):
            i = i * 10 + ch - ord('0')
            k += 1
        else:
            if ch in (ord('e'), ord('E')):
                break
            cc.cur_f64 = i * pow10_i64(-k)
            cc.flags |= CCF_USE_LAST_U16
            cc.token = TK_F64
            return _lex_end(cc)
        ch = LexGetChar(cc)
    ch = LexGetChar(cc)
    neg_e = False
    if ch == ord('-'):
        neg_e = True
        ch = LexGetChar(cc)
    j = 0
    while True:
        if bt('dec_numeric', ch):
            j = j * 10 + ch - ord('0')
        else:
            cc.cur_f64 = i * pow10_i64((j if not neg_e else -j) - k)
            cc.flags |= CCF_USE_LAST_U16
            cc.token = TK_F64
            return _lex_end(cc)
        ch = LexGetChar(cc)


def _lex_string(cc):
    """'"' case: collect (possibly chunked) string literal into cur_str."""
    cc.flags |= CCF_IN_QUOTES
    buf2 = bytearray()
    i = 0
    while True:
        chunk = bytearray(STR_LEN)
        str_done = [True]
        j = LexInStr(cc, chunk, STR_LEN, str_done)
        buf2 += chunk[:j]
        i += j
        if str_done[0]:
            break
    cc.cur_str = bytes(buf2)   # QUIRK: may contain embedded NULs
    cc.cur_str_len = i
    cc.flags &= ~CCF_IN_QUOTES
    cc.token = TK_STR
    return _lex_end(cc)


def _lex_char_const(cc):
    """'\\'' case: up to 8 bytes packed into cur_i64."""
    if cc.flags & CCF_NO_CHAR_CONST:
        return None  # continue main loop
    k = bytearray(8)
    ch = 0
    for j in range(8):
        ch = LexGetChar(cc)
        if not ch or ch == ord("'"):
            break
        if ch == ord('\\'):
            ch = LexGetChar(cc)
            if ch == ord('0'):
                k[j] = 0
            elif ch == ord("'"):
                k[j] = 0x27
            elif ch == ord('`'):
                k[j] = 0x60
            elif ch == ord('"'):
                k[j] = 0x22
            elif ch == ord('\\'):
                k[j] = 0x5c
            elif ch == ord('d'):  # original: case 'd': k.u8[j]='$$'
                k[j] = 0x24
            elif ch == ord('n'):
                k[j] = CH_LF
            elif ch == ord('r'):
                k[j] = 13
            elif ch == ord('t'):
                k[j] = 9
            elif ch in (ord('x'), ord('X')):
                i = 0
                for _ in range(2):
                    ch = to_upper(LexGetChar(cc))
                    if bt('hex_numeric', ch):
                        # QUIRK: same C precedence quirk as hex above.
                        shift = 4 + ch - ord('0') if ch <= ord('9') \
                            else 4 + ch - ord('A') + 10
                        i = i << shift
                    else:
                        cc.flags |= CCF_USE_LAST_U16
                        break
                k[j] = i  # ALWAYS written, even on a bad hex digit
            else:
                k[j] = ord('\\')
                cc.flags |= CCF_USE_LAST_U16
        elif ch == DOLLAR:
            ch = LexGetChar(cc)
            k[j] = 0x24
            if ch != DOLLAR:
                cc.flags |= CCF_USE_LAST_U16
        else:
            k[j] = ch
    if ch != ord("'") and (ch := LexGetChar(cc)) != 0 \
            and ch != ord("'"):
        lex_except(cc, "Char const limited to 8 chars at ")
    cc.cur_i64 = int.from_bytes(k, 'little', signed=True)
    cc.token = TK_CHAR_CONST
    return _lex_end(cc)


def _skip_conditional(cc, j):
    """The six-fold "#if/#endif/#else nesting skip" used by KW_ELSE, the
    KW_IF else-branch and KW_IFDEF/IFNDEF/IFAOT/IFJIT.  Returns a token
    (caller does _lex_end with it already set) or None to continue the
    main loop."""
    while True:
        ch = LexGetChar(cc)
        if ch == 0:
            cc.token = TK_EOF
            return _lex_end(cc)
        if ch == ord('#'):
            if lex(cc) == TK_EOF:      # !Lex(cc)
                return _lex_end(cc)
            i = hooks.PrsKeyWord(cc)
            if i in (KW_IF, KW_IFDEF, KW_IFNDEF, KW_IFAOT, KW_IFJIT):
                j += 1
            elif i == KW_ENDIF:
                j -= 1
            elif i == KW_ELSE and j == 1:
                return None
        if j <= 0:
            return None
def _lex_define(cc):
    """KW_DEFINE body: accumulate the (possibly multi-line, backslash-
    continued, quote/comment-aware) macro text into a CHashDefineStr and
    add it to define_hash_table."""
    cc.flags |= CCF_NO_DEFINES
    if lex(cc) != TK_IDENT:
        cc.flags &= ~CCF_NO_DEFINES
        return None
    tmph = CHashDefineStr()
    tmph.str = cc.cur_str
    cc.cur_str = None
    tmph.type = HTT_DEFINE_STR
    hooks.HashSrcFileSet(cc, tmph)
    ch = 0
    while True:  # skip space between define name and start
        ch = LexGetChar(cc)
        if not bt('non_eol_white_space', ch):
            break
    i = j = 0
    buf2 = bytearray()
    if ch:
        in_str = False
        while True:  # do { ... } while (ch=='\\')
            if ch == ord('\\'):
                ch = LexGetChar(cc)
                if ch:
                    if ch not in (13, 10):
                        buf2.append(ord('\\'))
                        buf2.append(ch)
                    elif ch == 13 and LexGetChar(cc) != 10:
                        cc.flags |= CCF_USE_LAST_U16
                else:
                    buf2.append(ord('\\'))  # QUIRK: EOF puts the backslash
                    break
            elif ch != 10:
                if ch == ord('"'):
                    in_str = not in_str
                buf2.append(ch)
            else:
                break
            while True:  # while (ch=LexGetChar(cc)) { ... }
                ch = LexGetChar(cc)
                if ch == 0:
                    break
                if ch == ord('/'):
                    ch = LexGetChar(cc)
                    if ch == ord('/') and not in_str:
                        while bt('non_eol', LexGetChar(cc)):
                            pass
                        break
                    else:
                        buf2.append(ord('/'))
                        cc.flags |= CCF_USE_LAST_U16
                elif ch == ord('\\'):
                    ch = LexGetChar(cc)
                    if ch:
                        if ch == ord('"'):
                            buf2.append(ord('\\'))
                            buf2.append(ch)
                        else:
                            cc.flags |= CCF_USE_LAST_U16
                            ch = ord('\\')
                            break
                    # ch==0: fall through to the while-condition re-test
                elif bt('non_eol', ch):
                    if ch == ord('"'):
                        in_str = not in_str
                    buf2.append(ch)
                else:
                    break
                if j >= STR_LEN - 4:  # room for NULs + terminator
                    i += len(buf2)
                    buf2.append(0)
                    j = 0
            if ch == ord('\\'):
                continue
            break
        i += len(buf2)
    buf2.append(0)   # QUIRK: final NUL is INCLUDED in the data
    tmph.data = bytes(buf2)
    tmph.cnt = -1
    hash_add(tmph, cc.htc.define_hash_table)
    cc.flags &= ~CCF_NO_DEFINES
    return None


def _lex_directive(cc, ch):
    """'\\#' case: '#directive'.  Returns a token (→ _lex_end) or None to
    continue the main loop."""
    if cc.flags & CCF_KEEP_SIGN_NUM:
        cc.token = ch
        return _lex_end(cc)
    if lex(cc) != TK_IDENT:  # skip '#'
        return _lex_end(cc)
    tmph = cc.hash_entry
    if tmph is None:
        return _lex_end(cc)
    if not (tmph.type & HTT_KEYWORD):
        return _lex_end(cc)
    kw = tmph.user_data0
    if kw == KW_INCLUDE:
        if lex(cc) != TK_STR:
            return _lex_end(cc)
        fbuf = ext_dft(cc.cur_str, "HC.Z")
        abs_name = filename_abs(fbuf)
        if Fs.run_level & RLf_DOC:
            hooks.LexAttachDoc(cc, None, None, abs_name)
        else:
            LexIncludeStr(cc, abs_name, file_read(abs_name), True)
        return None
    if kw == KW_DEFINE:
        return _lex_define(cc)
    if kw == KW_ELSE:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_ELSE
            return _lex_end(cc)
        return _skip_conditional(cc, 1)
    if kw == KW_IF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IF
            return _lex_end(cc)
        # lex_if (looped: `goto lex_if` becomes `continue`)
        while True:
            cc.flags |= CCF_IN_IF
            if lex(cc) == TK_EOF:
                cc.flags &= ~CCF_IN_IF
                return _lex_end(cc)
            if hooks.LexExpression(cc):
                cc.flags &= ~CCF_IN_IF
                tok = cc.token
                if tok == TK_IF:
                    continue  # goto lex_if
                if tok in (TK_IFDEF, TK_IFNDEF, TK_IFAOT, TK_IFJIT,
                           TK_ENDIF):
                    # goto lex_cont / the sibling case bodies; for the
                    # skip-ahead family, re-dispatch as #ifdef-like:
                    if tok == TK_ENDIF:
                        return None
                    return _lex_sibling_skip(cc, tok)
                if tok == TK_ELSE:
                    return _skip_conditional(cc, 1)  # lex_else
                return _lex_end(cc)
            cc.flags &= ~CCF_IN_IF
            if cc.token not in (TK_ENDIF, TK_ELSE):
                j = 2 if cc.token in (TK_IF, TK_IFDEF, TK_IFNDEF,
                                      TK_IFAOT, TK_IFJIT) else 1
                return _skip_conditional(cc, j)
            return _lex_end(cc)
    if kw in (KW_IFDEF, KW_IFNDEF):
        defined = kw == KW_IFDEF
        return _lex_ifdef(cc, defined)
    if kw == KW_IFAOT:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFAOT
            return _lex_end(cc)
        if cc.flags & CCF_AOT_COMPILE:
            return None
        return _skip_conditional(cc, 1)
    if kw == KW_IFJIT:
        # QUIRK: original sets TK_IFAOT when already inside an #if
        if cc.flags & CCF_IN_IF:
            cc.token = TK_IFAOT
            return _lex_end(cc)
        if not (cc.flags & CCF_AOT_COMPILE):
            return None
        return _skip_conditional(cc, 1)
    if kw == KW_ENDIF:
        if cc.flags & CCF_IN_IF:
            cc.token = TK_ENDIF
            return _lex_end(cc)
        return None
    if kw == KW_ASSERT:
        if lex(cc) == TK_EOF:
            return _lex_end(cc)
        if not hooks.LexExpression(cc):
            lex_warn(cc, "Assert Failed ")
        return _lex_end(cc)
    if kw == KW_EXE:
        if lex(cc) == TK_EOF:
            return _lex_end(cc)
        hooks.PrsStreamBlk(cc)
        return _lex_end(cc)
    if kw == KW_HELP_INDEX:
        if lex(cc) != TK_STR:
            return _lex_end(cc)
        cc.cur_help_idx = hooks.LexExtStr(cc, None, False)
        return None
    if kw == KW_HELP_FILE:
        if lex(cc) != TK_STR:
            return _lex_end(cc)
        tmph = CHashSrcSym()
        fbuf = ext_dft(cc.cur_str, "DD.Z")
        tmph.str = filename_abs(fbuf)
        tmph.type = HTT_HELP_FILE | HTF_PUBLIC
        hooks.HashSrcFileSet(cc, tmph)
        hash_add(tmph, cc.htc.glbl_hash_table)
        return None
    return None
def _lex_ifdef(cc, defined):
    """lex_ifdef / lex_ifndef bodies (no CCF_IN_IF pre-check: this helper
    is also reached via `goto` from KW_IF)."""
    cc.flags |= CCF_NO_DEFINES
    if lex(cc) == TK_EOF:
        cc.flags &= ~CCF_NO_DEFINES
        return _lex_end(cc)
    cc.flags &= ~CCF_NO_DEFINES
    if cc.token != TK_IDENT:
        return _lex_end(cc)
    hit = cc.hash_entry is not None
    if hit == defined:
        # #ifdef of a defined name (or #ifndef of an undefined name):
        # the block IS lexed normally.
        return None
    return _skip_conditional(cc, 1)


def _lex_sibling_skip(cc, tok):
    """Reached only from KW_IF's LexExpression switch when the expression
    token was #ifdef/#ifndef/#ifaot/#ifjit: the original `goto`s into the
    matching case, which re-checks CCF_IN_IF (now cleared) and then either
    continues or skips ahead.  Mirror that by re-dispatching."""
    if tok == TK_IFDEF:
        return _lex_ifdef(cc, True)
    if tok == TK_IFNDEF:
        return _lex_ifdef(cc, False)
    if tok == TK_IFAOT:
        if cc.flags & CCF_AOT_COMPILE:
            return None
        return _skip_conditional(cc, 1)
    if tok == TK_IFJIT:
        if not (cc.flags & CCF_AOT_COMPILE):
            return None
        return _skip_conditional(cc, 1)
    return None


_OPS = frozenset(
    [0x24, 0x25, 0x26, 0x28, 0x29, 0x2a, 0x2b, 0x2c, 0x2d, 0x2f,
     0x3a, 0x3b, 0x3c, 0x3d, 0x3e, 0x3f, 0x5b, 0x5d, 0x5e,
     0x7b, 0x7c, 0x7d, 0x7e, 0x60])


def _lex_op(cc, ch):
    """The operator characters: dual tokens, '$' comment, "/*" and "//"."""
    i = cmp.dual_U16_tokens1.get(ch, 0)
    if not i:
        if ch == DOLLAR:
            ch = LexGetChar(cc)
            if ch == DOLLAR:
                cc.token = DOLLAR
                return _lex_end(cc)
            if ch:
                # "$ comment until next $" (TempleOS $-comments)
                while ch and ch != DOLLAR:
                    ch = LexGetChar(cc)
                if not ch:
                    cc.token = TK_EOF
                    return _lex_end(cc)
                return None  # goto lex_cont
            cc.flags |= CCF_USE_LAST_U16
            cc.token = DOLLAR
            return _lex_end(cc)
        cc.token = ch
        return _lex_end(cc)
    j = LexGetChar(cc)
    if i[1] == j:  # original: i.u16[0]==j — low 16 bits hold the 2nd char
        if i[0] == 0:
            # "/*" comment (tokens1['/'] has token 0 = comment prefix)
            depth = 1
            while True:
                ch = LexGetChar(cc)
                if ch == 0:
                    cc.token = TK_EOF
                    return TK_EOF  # original returns directly at EOF
                while True:
                    if ch == ord('*'):
                        ch = LexGetChar(cc)
                        if ch == 0:
                            cc.token = TK_EOF
                            return TK_EOF
                        if ch == ord('/'):
                            depth -= 1
                            break
                    elif ch == ord('/'):
                        ch = LexGetChar(cc)
                        if ch == 0:
                            cc.token = TK_EOF
                            return TK_EOF
                        if ch == ord('*'):
                            depth += 1
                            break
                    ch = LexGetChar(cc)
                if depth <= 0:
                    break
            return None  # goto lex_cont
        cc.token = i[0]
        return _lex_end(cc)
    i2 = cmp.dual_U16_tokens2.get(ch, 0)
    if i2 and i2[1] == j:
        if i2[0] == 0:
            # "//" comment
            LexSkipEol(cc)
            if cc.flags & CCF_KEEP_NEW_LINES:
                cc.token = 10
                return _lex_end(cc)
            return None  # goto lex_cont
        tok = i2[0]
        if tok in (TK_SHL, TK_SHR):
            j2 = LexGetChar(cc)
            if j2 == ord('='):
                tok = TK_SHL_EQU if tok == TK_SHL else TK_SHR_EQU
            else:
                cc.flags |= CCF_USE_LAST_U16
        cc.token = tok
        return _lex_end(cc)
    if i2:
        # tokens3 only when tokens2's second char did NOT match
        i3 = cmp.dual_U16_tokens3.get(ch, 0)
        if i3 and i3[1] == j:
            cc.token = i3[0]
            return _lex_end(cc)
    cc.flags |= CCF_USE_LAST_U16
    cc.token = ch
    return _lex_end(cc)


def lex(cc):
    """Lex (Compiler/Lex.HC): fetch the next token.  Returns a TK_* value;
    TK_EOF at end of input.  Raises CompilerException on lex errors."""
    cc.last_line_num = cc.lex_include_stk.line_num
    while True:
        ch = LexGetChar(cc)
        if ch == 0:
            cc.token = TK_EOF
            return TK_EOF
        if ch in (TK_SUPERSCRIPT, TK_SUBSCRIPT, TK_NORMALSCRIPT):
            ch = {TK_SUPERSCRIPT: ord('>'), TK_SUBSCRIPT: ord('<'),
                  TK_NORMALSCRIPT: ord('=')}[ch]
            t = _lex_ident(cc, ch)
            if t is not None:
                return t
            continue
        if ch == ord('@'):
            if cc.flags & CCF_KEEP_AT_SIGN:
                cc.token = ch
                return _lex_end(cc)
            # fall through to identifier handling
        if (65 <= ch <= 90) or (97 <= ch <= 122) or ch == ord('_') \
                or ch >= 128 or ch == ord('@'):
            t = _lex_ident(cc, ch)
            if t is not None:
                return t
            continue
        if 48 <= ch <= 57:
            return _lex_number(cc, ch)
        if ch == ord('"'):
            return _lex_string(cc)
        if ch == ord("'"):
            t = _lex_char_const(cc)
            if t is not None:
                return t
            continue
        if ch == ord('#'):
            t = _lex_directive(cc, ch)
            if t is not None:
                return t
            continue
        if ch == CH_LF or ch in (TK_INS_BIN, TK_INS_BIN_SIZE):
            if ch == CH_LF and not (cc.flags & CCF_KEEP_NEW_LINES):
                continue  # QUIRK: falls through to break unless kept
            cc.token = ch
            return _lex_end(cc)
        if ch == ord('.'):
            if cc.flags & CCF_KEEP_DOT:
                cc.token = ch
                return _lex_end(cc)
            if cc.flags & CCF_LAST_WAS_DOT:
                cc.flags &= ~CCF_LAST_WAS_DOT
                cc.token = TK_DOT_DOT
                if LexGetChar(cc) == ord('.'):
                    cc.token = TK_ELLIPSIS
                else:
                    cc.flags |= CCF_USE_LAST_U16
                return _lex_end(cc)
            ch2 = LexGetChar(cc)
            if 48 <= ch2 <= 57:
                # QUIRK: i=0 and float parsing starts AT the digit, so a
                # leading digit of the fraction is consumed by the caller
                # and the value starts from the SECOND digit... actually
                # no: lex_float_start is entered with i=0 and ch=digit,
                # so the first digit IS accumulated.
                return _lex_float(cc, 0, ch2)
            if ch2 == ord('.'):
                cc.token = TK_DOT_DOT
                if LexGetChar(cc) == ord('.'):
                    cc.token = TK_ELLIPSIS
                else:
                    cc.flags |= CCF_USE_LAST_U16
                return _lex_end(cc)
            cc.flags |= CCF_USE_LAST_U16
            cc.token = ord('.')
            return _lex_end(cc)
        if ch in _OPS:
            t = _lex_op(cc, ch)
            if t is not None:
                return t
            continue  # "$" comment / "//" comment ended: goto lex_cont
        # TK_TKS_NUM (295) can never come out of LexGetChar; the original's
        # `case TK_TKS_NUM: break;` is a no-op fallthrough.
    # unreachable