# TempleOS source extraction notes

## What this does

Two tools, one purpose: get readable source out of TempleOS's
`RedSea`-compressed `.Z` files so VS Code / editors show real HolyC.

- `extract_redsea.py` — decompresses individual `.Z` blobs. Contains a
  pure-Python implementation of TempleOS's ARC compression, verified
  byte-for-byte against the reference C in
  `TempleOS/Downloads/Linux/TOSZ.CPP`.
- `extract_holyC.py` — walks `TempleOS/**` and decompresses every
  `.HC.Z` (HolyC source only) into the project's `src/` tree, renaming
  `.HC.Z` → `.tc` ("TerryC"). Non-source files are ignored. This is the
  tool to use for the `src/` deliverable.

## The ARC .Z format (reverse engineered, verified)

Layout of a `.Z` blob:

| Offset | Size | Field |
|---|---|---|
| 0 | u64 | compressed_file_size (== blob length) |
| 8 | u64 | expanded_size |
| 16 | u8 | compression_type: 1=stored, 2=7-bit codes, 3=8-bit codes |
| 17 | … | bitstream body (starts at bit 136) |

Decoding rules (all confirmed against TOSZ.CPP):

- Bits are read **LSB-first** out of a little-endian bitstream
  (matches `BFieldExtDWORD`).
- Dictionary is 4096 entries; codes start at `min_bits` (7 or 8),
  grow to 12 bits. Entry stores `(char, basecode)`.
- The KK case: a basecode equal to the just-written entry means "repeat
  the last output character" (classic LZW).
- **12-bit recycling is the subtle part.** When the dictionary is full,
  TOSZ picks the next slot whose hash bucket is empty and unlinks it from
  its old parent's hash chain. A naive "reuse the next index" overwrites
  entries that are still being walked, which creates table cycles and
  hangs the decoder forever. This was the cause of the multi-minute
  "stuck" runs and why small files sometimes hung. `extract_redsea.py`
  now mirrors the C hash-chain scheme faithfully; it is verified
  byte-identical on Print.HC.Z, FileMgr.HC.Z (the file that used to
  hang) and sampled game/graphics files.
- `extract_holyC.py` output is raw decoder output, no ASCII remapping
  (some TempleOS files legitimately contain non-ASCII bytes for glyphs
  and embedded data, so "low printable ratio" files are usually normal).

## Ground truth

`TOSZ.CPP` from the ISO's `Downloads/Linux` can be compiled with clang
and used to validate any blob (its own main() has an argument-parsing
bug and it deletes inputs on success — pass names carefully).

## Performance

Pure Python, roughly 100–300 KB of compressed data per second. The
whole `TempleOS/**` tree's `.HC.Z` files (~1.4 MB) extract in well
under a minute; the full 17 MB tree including data files would take
many minutes. The largest file in the tree, `ACDefs.DATA.Z`
(11.8 MB → 26.4 MB), is a data file, not source, and is skipped by
`extract_holyC.py`.