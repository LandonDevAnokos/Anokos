"""Character bitmaps, faithfully ported from TempleOS Kernel/StrA.HC.

Bitmap layout (verified against StrA.HC): each bitmap is 16 x 32-bit words
covering chars 0..511.  Char c lives in word (c >> 5), bit (c & 31),
LSB first: Bt(ptr, c) == (ptr[c >> 5] >> (c & 31)) & 1.

Note on '$$': in HolyC source, a character literal written '$$' evaluates
to the single character '$' (0x24).  This is why StrA.HC's safe_dollar
bitmap clears bit 4 of word 1 (char 36) and why the lexer's
`case '$$'...'&'` covers exactly '$', '%', '&'.
"""

_raw = {
    'alpha':   [0x0000000, 0x00000000, 0x87FFFFFF, 0x07FFFFFE]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'alpha_numeric': [0x0000000, 0x03FF0000, 0x87FFFFFF, 0x07FFFFFE]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'alpha_numeric_no_at': [0x0000000, 0x03FF0000, 0x87FFFFFE, 0x07FFFFFE]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'word':    [0x0000000, 0x03FF0080, 0x87FFFFFE, 0x07FFFFFE]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'filename': [0x0000000, 0x03FF73FB, 0xEFFFFFFF, 0x6FFFFFFF]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'dec_numeric': [0x0000000, 0x03FF0000] + [0] * 14,
    'hex_numeric': [0x0000000, 0x03FF0000, 0x7E, 0x7E] + [0] * 12,
    'white_space': [0x80002600, 1] + [0] * 14,
    'non_eol_white_space': [0x80000200, 1] + [0] * 14,
    'zero_cr_nl_cursor': [0x00002421] + [0] * 15,
    'zero_tab_cr_nl_cursor': [0x00002621] + [0] * 15,
    'zero_tab_cr_nl_cursor_dollar': [0x00002621, 0x10] + [0] * 14,
    'macro':   [0x80002600, 0xFFFFFFDF, 0xFFFFFFFF, 0x7FFFFFFF]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'printable': [0x80002600, 0xFFFFFFFF, 0xFFFFFFFF, 0x7FFFFFFF]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'displayable': [0x80000000, 0xFFFFFFFF, 0xFFFFFFFF, 0x7FFFFFFF]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'safe_dollar': [0x80000000, 0xFFFFFFEF, 0xFFFFFFFF, 0x7FFFFFFF]
               + [0xFFFFFFFF] * 4 + [0] * 8,
    'non_eol':   [0xFFFFDBFE] + [0xFFFFFFFF] * 15,
}


def _expand(words):
    assert len(words) == 16
    s = set()
    for w, word in enumerate(words):
        for b in range(32):
            if word >> b & 1:
                s.add(w * 32 + b)
    return frozenset(s)


#: frozenset of ints (0..511): name -> set
CHAR_BMP = {name: _expand(w) for name, w in _raw.items()}


def bt(name, ch):
    """TempleOS Bt(): test bitmap by name. Returns bool."""
    return ch in CHAR_BMP[name]


# Convenience aliases used by the lexer
alpha = CHAR_BMP['alpha']
alpha_numeric = CHAR_BMP['alpha_numeric']
alpha_numeric_no_at = CHAR_BMP['alpha_numeric_no_at']
dec_numeric = CHAR_BMP['dec_numeric']
hex_numeric = CHAR_BMP['hex_numeric']
white_space = CHAR_BMP['white_space']
non_eol_white_space = CHAR_BMP['non_eol_white_space']
non_eol = CHAR_BMP['non_eol']
printable = CHAR_BMP['printable']
char_bmp_alpha_numeric_no_at = CHAR_BMP['alpha_numeric_no_at']
char_bmp_white_space = CHAR_BMP['white_space']
char_bmp_displayable = CHAR_BMP['displayable']