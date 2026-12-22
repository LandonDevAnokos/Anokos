# Anokos

**Anokos** stands for **"Another Kernel Operating System"**. It is a new operating system built on top of [TempleOS](https://github.com/nytpiv/TempleOS), the free and public-domain OS created by Terry A. Davis, written entirely in his programming language **HolyC**.

## About this project

Anokos is a **Local LLM project**. It exists to explore, rebuild, and extend an operating system in a way that is:

- **Free and open source** — no licenses, no fees, no strings.
- **Universal** — usable by anyone, anywhere, on the hardware they already have.
- **Unique** — not a clone of anything else, but its own thing, growing from Terry Davis's ideas.

The goal is to finally give you a way to use your computer that belongs to **you**: no big corporations, no corporate influence, no telemetry, no app stores, no subscriptions. Just an OS that does what you tell it to and nothing more.

Anokos is also a way to honor the work of **Terry A. Davis** and his vision of being able to control your computer without strings attached — a computer that serves the person sitting in front of it, not a company.

## What's in this repository

- `TempleOS/` — the full TempleOS source tree, extracted from `TempleOS.ISO` (the RedSea filesystem image). This is the starting point for building Anokos: the kernel, HolyC compiler, Adam framework, libraries, and user programs live here.
- `tools/` — development tooling, including `extract_redsea.py`, a Python tool that extracts the RedSea filesystem from ISO images (see the file header for its research sources).
- `TempleOS.ISO` — the original RedSea image the `TempleOS/` tree was extracted from.

Most source files are HolyC, usually stored compressed with the `.HC.Z` extension (TempleOS's own compression). The kernel binary is at `TempleOS/0000Boot/0000Kernel.BIN.C`.

## License

TempleOS is public domain (created by Terry A. Davis). The tools and documentation in this repository are released under the same spirit: free for anyone to use, modify, and distribute.

## Status

This is the very beginning of Anokos. The TempleOS source has been extracted and set up in git so development can happen without booting a VM. Building and booting the OS will come next.