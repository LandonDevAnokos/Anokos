"""Make the anti-aliased fonts the Anokos desktops use (src/Anokos/Fonts).

Anokos can't read TrueType, so this renders DejaVu Sans (regular and bold)
with Pillow at a range of pixel sizes into AFN1 files that
src/Anokos/Gfx/GfxFont.TC loads.  The TTF files come from matplotlib, which
ships DejaVu (pip install matplotlib pillow), or from --ttf-dir.

    python tools/mkfont.py

AFN1 format, all integers int32 little endian:
    "AFN1", n_sizes, then n_sizes x (px, offset of the size block)
    size block: px, ascent, descent, line_h, first_char, char_cnt,
                char_cnt x (adv, bx, by, w, h, data_off) glyph records,
                then the 8-bit alpha bitmaps (w*h bytes each).
    bx, by: where the bitmap's top left goes, relative to the pen
    position on the line's top (by counts down from the top of the line).
    data_off: from the start of the size block.

DejaVu fonts are under the Bitstream Vera license (with public domain
changes); src/Anokos/Fonts/DejaVu-License.TXT has it.
"""
import argparse
import os
import struct

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "src", "Anokos", "Fonts")
SIZES = [10, 11, 12, 13, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36]
FIRST, LAST = 32, 126
FONTS = {"Sans.FNT": "DejaVuSans.ttf", "SansBold.FNT": "DejaVuSans-Bold.ttf"}


def ttf_dir():
    import matplotlib
    return os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")


def size_block(path, px):
    font = ImageFont.truetype(path, px)
    ascent, descent = font.getmetrics()
    line_h = ascent + descent
    recs, data = [], bytearray()
    cnt = LAST - FIRST + 1
    for ch in range(FIRST, LAST + 1):
        c = chr(ch)
        adv = int(round(font.getlength(c)))
        mask, (ox, oy) = font.getmask2(c, mode="L")
        w, h = mask.size
        if w == 0 or h == 0 or c == " ":
            recs.append((adv, 0, 0, 0, 0, 0))
            continue
        img = Image.frombytes("L", (w, h), bytes(mask))
        # Trim empty rows and columns.
        bbox = img.getbbox()
        if not bbox:
            recs.append((adv, 0, 0, 0, 0, 0))
            continue
        img = img.crop(bbox)
        ox += bbox[0]
        oy += bbox[1]
        recs.append((adv, ox, oy, img.size[0], img.size[1], len(data)))
        data += img.tobytes()
    head = struct.pack("<6i", px, ascent, descent, line_h, FIRST, cnt)
    base = len(head) + cnt * 24
    body = b"".join(struct.pack("<6i", a, bx, by, w, h, (off + base) if w else 0)
                    for a, bx, by, w, h, off in recs)
    return head + body + bytes(data)


def make(ttf, out):
    blocks = [size_block(ttf, px) for px in SIZES]
    hdr = b"AFN1" + struct.pack("<i", len(SIZES))
    off = len(hdr) + 8 * len(SIZES)
    table = b""
    for px, b in zip(SIZES, blocks):
        table += struct.pack("<2i", px, off)
        off += len(b)
    with open(out, "wb") as f:
        f.write(hdr + table + b"".join(blocks))
    return off


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ttf-dir", help="folder with DejaVuSans.ttf and DejaVuSans-Bold.ttf")
    a = ap.parse_args()
    src = a.ttf_dir or ttf_dir()
    os.makedirs(OUT, exist_ok=True)
    for name, ttf in FONTS.items():
        n = make(os.path.join(src, ttf), os.path.join(OUT, name))
        print(f"{os.path.join(OUT, name)}: {n} bytes, sizes {SIZES}")


if __name__ == "__main__":
    main()
