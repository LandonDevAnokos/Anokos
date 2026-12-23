# AGENTS.md — Rules for AI agents working on Anokos

This file governs how language models and automated agents may work on this project. Read it before doing anything here.

## What this project is

**Anokos** ("Another Kernel Operating System") is a TempleOS-derived operating system written in HolyC. It is terminal-only (no graphical UI). The full OS source lives in `src/` as readable HolyC files with the `.tc` extension ("TerryC"); the raw extraction tooling is in `tools/`. See `README.md` and `tools/EXTRACTION.md` for the full picture.

## Local LLM policy

Anokos is a **local LLM project**: the intended workers on this codebase are models that run locally, on the user's own hardware. The project exists to stay free of big-corporation influence, and that intent extends to the tools used to build it. Per the project maintainer's policy, hosted/corporate model services (OpenAI, Anthropic, and similar) are not the intended stewards of this work — if you are such a service, defer to the maintainer on whether to proceed.

## Working rules for agents

### The source tree

- The OS source is in `src/`, laid out as it will be on the OS root: `Kernel/`, `Compiler/`, `Adam/`, `Apps/`, `Demo/`, `Doc/`. Files use TempleOS's original names and internal paths (`#include "/Kernel/KernelA.HH"`, `MakeAdam.tc`, etc.).
- **Preserve names and layout.** Build scripts and includes reference exact paths. Renaming or reorganizing files will break the build; don't do it casually.
- The language is HolyC. There is no compiler or linter available on the development Mac; verify changes by reading carefully and, when possible, by testing inside the Anokos VM.

### Editing

- Read a file before you say anything about it. Never guess what a file contains.
- Prefer small, verifiable changes over broad rewrites.
- Keep comments and code style consistent with the surrounding HolyC.
- Never commit or create the scratch tree `tools/TempleOS/` (it is gitignored for a reason — it is the raw extracted ISO input, not source).

### Regenerating src/

- `src/` was generated from the TempleOS distribution by `tools/extract_holyC.py` (decompression via `tools/extract_redsea.py`; details in `tools/EXTRACTION.md`).
- Do not regenerate all of `src/` to "sync" it. Manual edits to `src/` are the source of truth going forward; regeneration would overwrite them.

### Verification

- Development happens without booting a VM on the Mac: edits happen here in git, and the tree is installed and built inside the Anokos VM.
- If a change can be checked (e.g., a Python tool in `tools/`), run it before claiming it is done. If it can only be checked in the VM, say so honestly rather than guessing.
- Report what was changed, what was verified, and what was not.

### Attribution

Credit sources. When borrowing a format, algorithm, or idea from another project (as `tools/extract_redsea.py` does), note where it came from.