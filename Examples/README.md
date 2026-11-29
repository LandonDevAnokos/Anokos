# Examples

These are TerryC programming examples. They used to ship inside the OS under `/Demo`, and are
kept here for people and agents who are learning TerryC and the kernel.

- Many of them use the old TempleOS graphics, sound and window system, which Anokos is removing.
  Expect that many will not run on current Anokos. They are still useful as reading material:
  how tasks, memory, the compiler, DolDoc, disks, multicore and interrupts are used from TerryC.
- Documentation and code comments in `src/` that say "Examples/..." point at files in this folder.
- The files are DolDoc (`.TC`, `.DD`, `.IN`) and are bytes, not UTF-8 text. Many have non-UTF-8
  bytes, and some carry binary sprite data after the first NUL byte. Edit them with a
  byte-preserving method (for example Python reading and writing bytes, or `latin-1`), never with a
  tool that re-encodes text or changes line endings.
- In TerryC and DolDoc source a literal `$` is written `$$`, and `$XX,...$` sequences are DolDoc
  commands (for example a link is `$LK,"text",A="FI:::/Doc/Foo.DD"$`). Old links in these files that
  begin with `::/Demo/` refer to files in this folder.
- This folder is not part of the OS image. `tools/build_iso.py` packs `src/` only.
