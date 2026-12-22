#!/usr/bin/env python3
"""Extract files and directories from a RedSea filesystem image (e.g. TempleOS.iso).

RedSea is the filesystem Terry Davis wrote; it is used inside TempleOS ISO
images and by AnokosOS. This tool is an original Python implementation
written for the Anokos project.

Research / format references (all checked against the image bytes):
  - ecpre/FUSE-RedSea, a read-only FUSE driver for the RedSea filesystem,
    BSD-3-Clause licensed (https://github.com/ecpre/FUSE-RedSea, FuseRedSea.c).
    It documents the on-disk layout used here:
      * block size 512 bytes;
      * superblock at byte offset 0x58*512 (45056); root directory block
        number is a u64 at superblock offset 0x18;
      * each directory entry is 64 bytes: u16 type, 38-byte NUL-padded
        name, u64 data block, u64 size, u64 CDate timestamp;
      * type 0x0810 = directory, 0x0820 = file, 0x0c20/0x0c00 = compressed
        (.Z) file; entries with the 0x0100 bit set are deleted and skipped.
  - The format was verified directly against TempleOS.ISO in this project.

Usage: python3 tools/extract_redsea.py TempleOS.ISO output_dir
"""
import os
import struct
import sys

BLOCK = 512
SUPERBLOCK_OFFSET = 0x58 * BLOCK  # 45056


def read_entry(data, off):
    """Return (ftype, name, block, size, ts) or None if entry type is 0 (end)."""
    ftype = struct.unpack('<H', data[off:off + 2])[0]
    if ftype == 0:
        return None
    name = data[off + 2:off + 40].split(b'\x00')[0].decode('latin1')
    blk, size = struct.unpack('<QQ', data[off + 40:off + 56])
    ts = struct.unpack('<Q', data[off + 56:off + 64])[0]
    return ftype, name, blk, size, ts


def extract(data, block, out_path, count, path_so_far, dir_name=''):
    """Recursively extract everything under directory block 'block'.

    RedSea directories list themselves as their first entry, so entries
    whose name equals this directory's own name are skipped too.
    """
    off = block * BLOCK
    i = 0
    while True:
        entry = read_entry(data, off + i * 64)
        if entry is None:
            break
        ftype, name, blk, size, ts = entry
        i += 1
        if name in ('.', '..') or (dir_name and name == dir_name):
            continue
        if ftype & 0x0100:  # deleted entry
            continue
        if ftype == 0x0810:  # directory
            child = os.path.join(out_path, name)
            os.makedirs(child, exist_ok=True)
            extract(data, blk, child, count, os.path.join(path_so_far, name), name)
            continue
        # file (0x0820/0x0800) or compressed .Z file (0x0c20/0x0c00)
        content = data[blk * BLOCK: blk * BLOCK + size]
        if len(content) != size:
            print(f'WARNING: truncated {name} in {path_so_far}')
        with open(os.path.join(out_path, name), 'wb') as f:
            f.write(content)
        count[0] += 1


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    iso_path, out_dir = sys.argv[1], sys.argv[2]
    data = open(iso_path, 'rb').read()
    root_block = struct.unpack('<Q', data[SUPERBLOCK_OFFSET + 0x18:
                                          SUPERBLOCK_OFFSET + 0x18 + 8])[0]
    os.makedirs(out_dir, exist_ok=True)
    count = [0]
    extract(data, root_block, out_dir, count, '')
    print(f'Extracted {count[0]} files to {out_dir}')


if __name__ == '__main__':
    main()