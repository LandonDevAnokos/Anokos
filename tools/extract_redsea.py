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


ARC_MAX_BITS = 12


def _read_bits(blob, pos, nbits):
    """Read nbits bits starting at bit position pos, LSB-first (matches
    BFieldExtDWORD in TempleOS/Downloads/Linux/TOSZ.CPP).

    Bits are taken LSB-first out of each byte, bytes advancing forward,
    which is equivalent to viewing the stream as a little-endian bit
    sequence, so a 16-byte window read is exact for nbits<=12 and
    (pos&7)<=7.
    """
    window = int.from_bytes(blob[pos >> 3:(pos >> 3) + 16], 'little')
    return (window >> (pos & 7)) & ((1 << nbits) - 1)


def arc_decompress(blob):
    """Decompress a TempleOS ARC (.Z) blob and return the expanded bytes.

    Layout: u64 compressed_file_size, u64 expanded_size, u8 compression_type
    (1=none, 2=7-bit codes, 3=8-bit codes), then the bitstream starting at
    byte 17. Verified byte-for-byte against the reference implementation in
    TempleOS/Downloads/Linux/TOSZ.CPP (CArcExpandBuf).
    """
    if len(blob) < 17:
        raise ValueError('blob too small for ARC header')
    comp_size = struct.unpack('<Q', blob[0:8])[0]
    exp_size = struct.unpack('<Q', blob[8:16])[0]
    ctype = blob[16]
    if comp_size != len(blob):
        raise ValueError('header size %d != blob size %d' % (comp_size, len(blob)))
    if ctype == 1:  # stored, no compression
        return blob[17:17 + exp_size]
    if ctype not in (2, 3):
        raise ValueError('unknown compression type %d' % ctype)
    min_bits = 7 if ctype == 2 else 8
    min_table_entry = 1 << min_bits
    table = [None] * (1 << ARC_MAX_BITS)
    # Hash chains exactly as in TOSZ.CPP: hash_head[k] is the head index of
    # the chain of dictionary slots whose basecode (parent key) is k, and
    # entry_next[j] is the rest of slot j's chain. Chains are only ever
    # prepended-to (main loop) and spliced-from (recycling in
    # arc_entry_get) - faithfully mirroring the C, dangling-pointer quirks
    # included, so output is identical.
    hash_head = [None] * (1 << ARC_MAX_BITS)
    entry_next = [None] * (1 << ARC_MAX_BITS)
    free_idx = min_table_entry
    next_bits_in_use = min_bits + 1
    free_limit = 1 << next_bits_in_use
    next_entry = min_table_entry
    cur_entry = 0
    cur_bits = next_bits_in_use
    last_ch = None
    lastcode = None
    src_pos = 17 * 8
    src_size = comp_size * 8

    def arc_entry_get():
        nonlocal free_idx, next_entry, cur_entry, cur_bits
        nonlocal next_bits_in_use, free_limit
        i = free_idx
        cur_entry = next_entry
        cur_bits = next_bits_in_use
        if next_bits_in_use < ARC_MAX_BITS:
            next_entry = i
            i += 1
            if i == free_limit:
                next_bits_in_use += 1
                free_limit = 1 << next_bits_in_use
        else:
            # Dictionary full (12 bits): recycle a slot. TOSZ.CPP picks the
            # first index >= min_table_entry whose hash bucket is empty
            # ("do if (++i==free_limit) i=min_table_entry while(hash[i])"),
            # then unlinks that slot from its old parent's chain. A flat
            # "reuse next index" would overwrite entries still referenced
            # and create table cycles (infinite decode).
            i += 1
            if i == free_limit:
                i = min_table_entry
            while hash_head[i] is not None:
                i += 1
                if i == free_limit:
                    i = min_table_entry
            # tmp = slot i: remove it from hash chain keyed by its old basecode
            oldb = table[i]
            if oldb is not None:
                key = oldb[1]
                if hash_head[key] == i:
                    hash_head[key] = entry_next[i]
                else:
                    p = hash_head[key]
                    while p is not None and entry_next[p] != i:
                        p = entry_next[p]
                    if p is not None:
                        entry_next[p] = entry_next[i]
            next_entry = i
        free_idx = i

    # Bit-window reader: codes are read LSB-first from a little-endian bit
    # stream, so keep a 576-bit (72-byte) window aligned to a 512-bit block
    # boundary. A read of at most 12 bits at an offset <= 511 always fits in
    # the window; the window is rebased only when src_pos enters a new block.
    # This replaces the per-code slice/int.from_bytes call, which dominates
    # runtime on the multi-megabyte files.
    WIN_BITS = 576
    base = src_pos >> 9
    w = int.from_bytes(blob[base << 6:(base << 6) + 72], 'little')

    def read_code():
        nonlocal src_pos, base, w
        shift = src_pos & 511
        bits = next_bits_in_use
        if base != src_pos >> 9 or shift + bits > WIN_BITS:
            base = src_pos >> 9
            w = int.from_bytes(blob[base << 6:(base << 6) + 72], 'little')
            shift = src_pos & 511
        src_pos += bits
        return (w >> shift) & ((1 << bits) - 1)

    arc_entry_get()
    lastcode = read_code()
    dst = bytearray((lastcode & 0xFF,))
    arc_entry_get()
    last_ch = lastcode
    stk = []
    push = stk.append
    pop = stk.pop
    dst_append = dst.append
    table_set = table.__setitem__
    while len(dst) < exp_size and src_pos + next_bits_in_use <= src_size:
        basecode = read_code()
        if basecode == cur_entry:  # repeated last entry (LZW "KK" case)
            push(last_ch)
            code = lastcode
        else:
            code = basecode
        while code >= min_table_entry:
            entry = table[code]
            if entry is None:
                raise ValueError('corrupt stream: code %d not in table' % code)
            push(entry[0])
            code = entry[1]
        push(code)
        last_ch = code
        table_set(cur_entry, (last_ch, lastcode))
        # hash[lastcode] prepend (TOSZ.CPP ArcExpandBuf)
        entry_next[cur_entry] = hash_head[lastcode]
        hash_head[lastcode] = cur_entry
        arc_entry_get()
        while stk and len(dst) < exp_size:
            dst_append(pop())
        lastcode = basecode
    return bytes(dst[:exp_size])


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
        out_name = name
        if ftype & 0x0C00:  # compressed .Z file
            try:
                content = arc_decompress(content)
                if out_name.lower().endswith('.z'):
                    out_name = out_name[:-2]  # .HC.Z -> .HC like TOSZ does
            except (ValueError, struct.error) as e:
                print(f'WARNING: failed to decompress {path_so_far}/{name}: {e}')
        with open(os.path.join(out_path, out_name), 'wb') as f:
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