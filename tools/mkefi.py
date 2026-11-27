"""Wrap a TerryC BIN module in a PE32+ EFI application (x86-64).

Usage:
  python tools/mkefi.py <BootEFI.BIN> <BOOTX64.EFI> [--entry EFI_ENTRY]

The UEFI loader (src/Boot/BootEFI.PRJ) is compiled by terryc into an
ordinary TerryC BIN file: a 32-byte CBinFile header, the code and data
(compiled as if at address 0) and the patch table, which lists every
32-bit absolute address in the module. The whole file becomes the PE's one
.text section and the PE entry point is the exported label --entry.

The PE needs no base relocations: the entry code (EFI_ENTRY) only uses
position-independent code, copies the BIN file to pages below 2 GiB and
applies the patch table itself (TerryC code uses 32-bit absolute
addresses, which a PE loader putting the image above 4 GiB couldn't
relocate). The .reloc section holds one empty block, so the firmware knows
the image may be loaded anywhere.

Standard library only.
"""
import argparse
import struct
import sys

IET_REL32_EXPORT = 16
IET_IMM32_EXPORT = 17
IET_ABS_ADDR = 20
BIN_SIGNATURE = b"TOSB"


def align(n, a):
    return (n + a - 1) // a * a


def parse_bin(data):
    """Return (patch table offset, abs address list, exports {name: offset})
    of a TerryC BIN file. Refuses imports: the loader runs without a kernel."""
    if len(data) < 32 or data[4:8] != BIN_SIGNATURE:
        raise SystemExit("not a TerryC BIN file")
    pt, fsize = struct.unpack_from("<qq", data, 16)
    if fsize != len(data):
        raise SystemExit(f"BIN file size {len(data)} != header {fsize}")
    p = pt
    if data[p] != IET_ABS_ADDR:
        raise SystemExit("patch table doesn't start with the absolute address list")
    cnt = struct.unpack_from("<I", data, p + 1)[0]
    absl = list(struct.unpack_from(f"<{cnt}I", data, p + 6))
    p += 6 + 4 * cnt
    exports = {}
    while data[p]:
        typ = data[p]
        val = struct.unpack_from("<I", data, p + 1)[0]
        end = data.index(b"\0", p + 5)
        name = data[p + 5:end].decode("latin-1")
        if typ in (IET_REL32_EXPORT, IET_IMM32_EXPORT):
            exports[name] = val
        else:
            raise SystemExit(f"patch table entry type {typ} ({name!r}): the module must not "
                             "import anything or use the data heap")
        p = end + 1
    return pt, absl, exports


def make_efi(data, entry="EFI_ENTRY"):
    _, _, exports = parse_bin(data)
    if entry not in exports:
        raise SystemExit(f"{entry} isn't exported by the module")
    file_align, sect_align = 0x200, 0x1000
    hdr_size = 0x200
    text_rva = sect_align
    text_raw = align(len(data), file_align)
    reloc_rva = align(text_rva + len(data), sect_align)
    reloc = struct.pack("<IIHH", text_rva, 12, 0, 0)   # one block, two ABSOLUTE (padding) entries
    reloc_raw = align(len(reloc), file_align)
    image_size = align(reloc_rva + len(reloc), sect_align)
    entry_rva = text_rva + 32 + exports[entry]

    dos = bytearray(0x40)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = struct.pack("<HHIIIHH", 0x8664, 2, 0, 0, 0, 240,
                       0x0002 | 0x0020)          # executable, large address aware
    opt = struct.pack("<HBBIIIII", 0x20B, 1, 0, text_raw, reloc_raw, 0, entry_rva, text_rva)
    opt += struct.pack("<QII", 0x400000, sect_align, file_align)
    opt += struct.pack("<HHHHHH", 0, 0, 0, 0, 0, 0)
    opt += struct.pack("<IIII", 0, image_size, hdr_size, 0)
    opt += struct.pack("<HH", 10, 0)              # EFI application
    opt += struct.pack("<QQQQ", 0x10000, 0x10000, 0x10000, 0x1000)
    opt += struct.pack("<II", 0, 16)
    dirs = [(0, 0)] * 16
    dirs[5] = (reloc_rva, len(reloc))             # base relocation table
    for rva, size in dirs:
        opt += struct.pack("<II", rva, size)
    assert len(opt) == 240
    sects = struct.pack("<8sIIIIIIHHI", b".text", len(data), text_rva, text_raw, hdr_size,
                        0, 0, 0, 0, 0xE0000020)   # code, execute, read, write
    sects += struct.pack("<8sIIIIIIHHI", b".reloc", len(reloc), reloc_rva, reloc_raw,
                         hdr_size + text_raw, 0, 0, 0, 0, 0x42000040)
    head = bytes(dos) + b"PE\0\0" + coff + opt + sects
    assert len(head) <= hdr_size
    out = bytearray(head.ljust(hdr_size, b"\0"))
    out += data.ljust(text_raw, b"\0")
    out += reloc.ljust(reloc_raw, b"\0")
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bin")
    ap.add_argument("efi")
    ap.add_argument("--entry", default="EFI_ENTRY")
    a = ap.parse_args()
    data = open(a.bin, "rb").read()
    efi = make_efi(data, a.entry)
    open(a.efi, "wb").write(efi)
    print(f"{a.efi}: {len(efi)} bytes")


if __name__ == "__main__":
    sys.exit(main())
