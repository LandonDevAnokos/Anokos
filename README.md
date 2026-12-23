# Anokos

**Anokos** stands for **"Another Kernel Operating System"**. It is a new operating system built from [TempleOS](https://templeos.org/), the free and public-domain OS created by Terry A. Davis, written entirely in his programming language **HolyC**.

Anokos is TempleOS without the graphical UI: a **terminal-only** kernel and environment, with HolyC as the programming language. The goal is the same as Terry's — a computer that belongs to the person sitting in front of it: no big corporations, no telemetry, no app stores, no subscriptions. Just an OS that does what you tell it to and nothing more.

## About this project

Anokos is a **Local LLM project**. It exists to explore, rebuild, and extend an operating system in a way that is:

- **Free and open source** — no licenses, no fees, no strings.
- **Universal** — usable by anyone, anywhere, on the hardware they already have.
- **Unique** — not a clone of anything else, but its own thing, growing from Terry Davis's ideas.

## What's in this repository

- `src/` — the full operating system source, extracted from the TempleOS RedSea source tree and stored as readable HolyC (`.tc` files, sometimes called **"TerryC"**). This is the tree that gets built and booted: the kernel, HolyC compiler, Adam framework, graphics libraries, and user apps all live here.
- `tools/` — development tooling:
  - `extract_redsea.py` — decompresses TempleOS's RedSea `.Z` files (ARC compression, reverse engineered and verified against TempleOS's own `TOSZ.CPP`).
  - `extract_holyC.py` — walks a TempleOS source tree and extracts every `.HC.Z` HolyC file into the `src/` layout as `.tc` files.
  - `EXTRACTION.md` — notes on the `.Z` format, the extractor, and how to re-run it.
- `.gitignore` — excludes Python caches and the `tools/TempleOS/` scratch tree (the raw extracted ISO tree used as input to `extract_holyC.py`; not committed).

## Source layout

```
src/
├── Kernel/     Kernel core: memory, tasks, scheduling, interrupts,
│               block devices, FAT/RedSea filesystems, serial devices,
│               multi-processing, fonts, printing
├── Compiler/   The HolyC compiler: lexer, parser, backends, optimizer,
│               embedded assembler
├── Adam/       The Adam framework: widgets, graphics, window manager,
│               registry, autocomplete, boot disk makers, utilities
├── Apps/       User programs (Budget, Psalmody, ToTheFront, …)
├── Demo/       Language, graphics, sound, and system demos
├── Doc/        Documentation sources
└── *.tc        Top-level entry points: StartOS.tc (boot task),
                MakeHome.tc (build home image), HomeSys.tc, Once.tc
```

File names and internal paths follow TempleOS's own layout, so build scripts such as `src/Adam/MakeAdam.tc` and the `#include "/Kernel/KernelA.HH"` directives resolve against the `src/` tree when it is installed as the OS root.

## Getting the source

The `.tc` tree in `src/` was generated from the original TempleOS distribution using the tools in `tools/` (see `tools/EXTRACTION.md`). `TempleOS.ISO` is not committed to this repository; the raw ISO lives with the project maintainer. To regenerate `src/`, extract the ISO with `tools/extract_redsea.py`, then run `tools/extract_holyC.py`.

## Development

Development happens by building and booting the OS in a virtual machine (VMware Fusion on macOS in the maintainer's setup). Source edits are made here in git; the updated tree is installed into the OS and built inside the Anokos VM, where the HolyC compiler produces the kernel and Adam libraries from the `Make*.tc` build scripts.

## License

TempleOS is public domain (created by Terry A. Davis). The tools and documentation in this repository are released under the same spirit: free for anyone to use, modify, and distribute.

## Status

Early stage. The complete TempleOS-derived source tree has been extracted, uncompressed, and set up in git so development can happen without booting a VM; the terminal-only build and boot workflow is what's being grown from here.