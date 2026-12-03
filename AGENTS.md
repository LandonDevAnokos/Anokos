# AGENTS.md

Guidance for AI coding agents working on Anokos. Humans: see [CONTRIBUTING.md](.github/CONTRIBUTING.md).

Anokos is an operating system descended from TempleOS. The kernel, compiler, system layer and
apps are all written in **TerryC** (TempleOS's HolyC, renamed) and compiled by Anokos's own
compiler, inside the OS or on the host by its Python port. The current release is Starved Rock
1.0.0 (`OS_RELEASE_NAME`/`OS_RELEASE` in `src/Kernel/KernelA.TH`). Targets: x86-64 (main) and
ARM64 (QEMU `virt`, Raspberry Pi 3/4; boots to the terminal, in progress).

## Read first

- [docs/manual/](docs/manual/README.md): how the kernel and OS work, page by page, with links
  to the source. Start with `overview.md` and `language.md`.
- [BUILDING.md](docs/BUILDING.md): build stages and commands.
- [ARM64-PORT.md](docs/ARM64-PORT.md): ARM64 port status, design and the per-file conversion checklist.
- [ROADMAP.md](docs/ROADMAP.md): milestones and what's planned next.
- [docs/releases/](docs/releases/): the plan and release notes for each release.

## Repository layout

| Path | What |
| --- | --- |
| `src/Kernel/` | kernel (AOT-compiled). `Kernel.PRJ` = x86-64 file list, `KernelArm64.PRJ` = ARM64 |
| `src/Kernel/Arm64/` | ARM64 versions of the x86-specific parts |
| `src/Drivers/` | every driver, compiled into the kernel (`src/Drivers/README.md`); the driver model is `DrvModel.TC`, headers `DrvA.TH`/`DrvC.TH` |
| `src/Drivers/Bus/` | PCI/PCIe enumeration (ECAM or ports), I2C (DesignWare) |
| `src/Drivers/Firmware/` | ACPI tables and the AML namespace reader, SMBIOS, hardware detection (`HwRep`) |
| `src/Drivers/Storage/`, `FileSys/` | ATA/ATAPI, SDHCI eMMC/SD, RAM disks; RedSea and FAT32 file systems |
| `src/Drivers/Input/`, `Usb/` | PS/2 keyboard and mouse, I2C touchpads; xHCI USB (keyboards, mice, drives, Ethernet adapters) |
| `src/Drivers/Net/` | network stack, DHCP, BCM43602 Wi-Fi (`BrcmFmac.TC`) |
| `src/Firmware/` | device firmware with its licence, stored uncompressed in `/System/Firmware` (BCM43602 Wi-Fi) |
| `src/Drivers/Video/`, `Timer/`, `Power/`, `Machines/` | VBE/GOP framebuffer, PIT/HPET/RTC, ACPI power off and reset, machine profiles (Chromebook 3180, QEMU, VirtualBox) |
| `src/Drivers/Arm64/` | ARM64 board drivers (UART, interrupt controllers, framebuffer, clock) |
| `src/Boot/` | boot loaders, built by terryc in stage 2: `BootDisk` (BIOS MBR + stage 2), `BootEFI` (UEFI, PE32+ by `tools/mkefi.py`) |
| `src/Compiler/` | TerryC compiler and assemblers (x86-64 and ARM64 back ends) |
| `src/Anokos/` | system layer, JIT-compiled at boot (DolDoc, utilities, `Term.TC` terminal, `Gfx`/`Wnd` display layer, `DeskEnv.TC` desktop framework, `Fonts/`) |
| `src/DesktopEnvironments/` | desktop environments, one folder each with a `Load.TC`: `FdeFa` (Windows 7 style, the default), `AnoDesk` (Xfce-like). FdeFa is developed in its own repository, [AnokosFdeFa](https://github.com/LandonDevAnokos/AnokosFdeFa), and Task Monitor (`FdeFa/TaskMonitor`) in [AnokosTaskMonitor](https://github.com/LandonDevAnokos/AnokosTaskMonitor); see "Desktop repositories" below |
| `src/StartOS.TC` | runs at boot after the kernel: settings, utilities, map files, desktop environments, then the terminal |
| `src/Home/`, `src/Apps/`, `src/Misc/`, `src/Downloads/` | the user's files (`/Home` in the image) |
| `src/0000Boot/0000Kernel.BIN.C`, `src/Compiler/Compiler.BIN`, `*.MAP` | generated binaries, checked in |
| `tools/` | host build tools (Python 3); `tools/terryc/` is the TerryC compiler in Python |
| `Examples/` | TerryC programming examples, not part of the OS |
| `Documentation/` | TempleOS's DolDoc help pages, updated for Anokos names; not in the built image |
| `docs/` | documentation and the website (GitHub Pages from `main`): `manual/`, `BUILDING.md`, `ROADMAP.md`, `ARM64-PORT.md`, `CREDITS.md`, `releases/` (plans and notes), `index.html`/`history.html`/`roadmap.html` (shared styles in `assets/theme.css`; `roadmap.html` renders `ROADMAP.md`), `code-map/` |
| `.github/` | `CONTRIBUTING.md`, issue and pull request templates |
| `TempleOS/` | the pristine upstream ISO. **Never modify.** |

The built image isn't laid out like `src/`. The system is under `/System` (`/System/Kernel`,
`/System/Compiler`, `/System/Anokos`, `/System/Drivers`, `/System/Boot`, `/System/0000Boot`,
`/System/DesktopEnvironments`, `/System/Firmware`, `/System/StartOS.TC`) and the user's files under `/Home`
(`src/Home`, plus `/Home/Apps`, `/Home/Misc`, `/Home/Downloads`). `IMAGE_DIRS` in
`tools/terryc/vfs.py` is the mapping; terryc and `tools/anokos_build.py` both use it. Source
paths use the image names: `#include "/System/Kernel/KernelA.TH"`. A new top-level folder in
`src/` needs an `IMAGE_DIRS` entry.

## Desktop repositories

FdeFa and Task Monitor each have their own repository, so work on them doesn't need this one.
The copies here are what Anokos builds with, and stay in sync:

- FdeFa: [AnokosFdeFa](https://github.com/LandonDevAnokos/AnokosFdeFa), checked out next to
  this repository (`../AnokosFdeFa`). Its `tools/sync.py` copies `src/` to and from
  `src/DesktopEnvironments/FdeFa` byte for byte. If you change FdeFa here (for an OS change
  that needs it), run `python ../AnokosFdeFa/tools/sync.py from-anokos` and commit the same
  change there too.
- Task Monitor: [AnokosTaskMonitor](https://github.com/LandonDevAnokos/AnokosTaskMonitor); its
  `tools/install.py` copies it into `FdeFa/TaskMonitor` and adds its hooks.

## Hard rules

- **Kernel and compiler code is TerryC and ARM64/x86 assembly only.** Don't add C or a GNU
  toolchain to build OS code. It is compiled by the TerryC compiler, which exists twice: the
  in-OS compiler (`src/Compiler/`) and its Python port (`tools/terryc/`), which builds Anokos on
  Windows, Linux and macOS without a VM. **The two must stay in sync:** mirror every change to
  `src/Compiler/` in `tools/terryc/`. `python3 tools/terryc/verify.py` must report the output
  identical to the checked-in binaries, and after a compiler change
  `python3 tools/anokos_build.py selfcheck` must report that the in-OS compiler and terryc
  produce identical binaries. Host-side Python tooling in `tools/` is fine.
- **The ARM64 port converts the existing kernel; it isn't a rewrite.** In shared files, wrap
  x86-only parts as below and put the ARM64 version in `src/Kernel/Arm64/` with the same
  labels/function names, so callers don't change (ARM64 versions of drivers go in
  `src/Drivers/Arm64/`):

  ```
  #ifdef ARCH_ARM64
  #include "/System/Kernel/Arm64/<File>"
  #else
  ...x86 code...
  #endif
  ```

  Every change to a shared file must keep x86-64 building and booting.
- **`src/` files are bytes, not UTF-8 text.** Many contain non-UTF-8 bytes and binary sprite
  data after the text. Edit existing files with a byte-preserving method (for example Python
  with `encoding='latin-1'` for read and write). Editors or tools that re-encode, normalize line
  endings or strip trailing whitespace will corrupt them. New files you create can be plain ASCII.
- Don't hand-edit generated files (`*.BIN*`, `*.MAP`, `docs/code-map/*.json`). Regenerate them.
- Commit or push only when the maintainer asks. Work on a branch, not `main`.

## Build and test

Run from the repo root. Python 3 and QEMU are required (`sh tools/build_qemu.sh` builds QEMU
into `build/qemu/` where packages aren't available, such as macOS 14). The tools work on Windows
too: there they talk to QEMU over localhost TCP ports instead of Unix sockets. On a host with
VirtualBox the default VM backend is VirtualBox; pass `--vm-backend qemu` to use QEMU.

```sh
python3 tools/terryc/verify.py                               # Python compiler vs. checked-in binaries
python3 tools/anokos_build.py kernel                         # stage 1: compiler + kernel, Python compiler (~15 s)
python3 tools/anokos_build.py kernel --compiler vm --vm-backend qemu   # stage 1 inside Anokos in a VM
python3 tools/anokos_build.py all --update-src --headless    # stage 1+2, copy binaries into src/
python3 tools/anokos_build.py image                          # stage 2 only: build/Anokos.ISO = build/Anokos.img
python3 tools/anokos_build.py image --de FdeFa --de-default FdeFa   # choose the desktop environments
python3 tools/anokos_build.py image --no-de-autostart        # boot to the terminal, not the desktop
python3 tools/anokos_build.py run --headless                 # boot the ISO, screenshot build/run.png
python3 tools/anokos_build.py run --headless --firmware efi --medium img --disk-ctl usb --keys 'Ver;\r'
python3 tools/anokos_build.py selfcheck                      # in-OS compiler vs. terryc, x86 and ARM64 (~2 min)
python3 tools/anokos_build.py arm64                          # stage 3: ARM64 kernel, terryc (~4 s)
python3 tools/anokos_build.py run-arm64 --board virt --headless --keys 'Ver\r'   # virt|rpi3|rpi4
python3 tools/codemap.py                                     # refresh the website's Code City data
```

- Stage 1 with terryc prints `Errs:0` for each project; with `--compiler vm` the log is
  `build/stage1_serial.log` and success is `@@ERRORS 0`.
- terryc compiles independent projects in parallel (`-j N`, default: the CPU count); each
  project's output is in `build/terryc-logs/`.
- Stage 3 with `--compiler vm` logs to `build/arm64_serial.log`; on failure the first real error
  is a few lines after `@@ARM64 START` (filter out hex dump lines and `ParenWarning`s, which are
  normal).
- `run` options: `--firmware bios|efi`, `--medium iso|img`, `--disk-ctl sata|ide|usb` (for
  `img`), `--wait`/`--keys`/`--wait2` to type a command and take the screenshot later.
- Anokos starts the default desktop environment (FdeFa) at boot when there is a 32-bit
  framebuffer. `run --keys` types into the terminal, so build the image with `--no-de-autostart`
  (or `--de none`) first. `--de` (`iso`/`image`/`all`) takes names separated by commas, `all`
  (default) or `none`; `--de-default NAME` picks the default (FdeFa).
- `run-arm64` waits for `@@ARM64 BOOT OK`, types `--keys` on the serial console (the ARM64
  keyboard), and saves `build/arm64/run_<board>.png`. Look at the screenshot.
- Changes outside `src/Kernel`, `src/Drivers` and `src/Compiler` are JIT-compiled at boot: `iso` + `run` is
  enough to test them.

Before you call a change done:

- kernel or compiler change: stage 1 has 0 errors, and `run` boots to the desktop (or, with
  `--no-de-autostart`, to the terminal);
- shared kernel file or ARM64 change: also `arm64` builds and `run-arm64` reports
  `@@ARM64 BOOT OK` on `virt`, `rpi3` and `rpi4`;
- after `--update-src`, commit the regenerated binaries and MAP files with the source;
- after source changes, run `tools/codemap.py` and commit `docs/code-map/*.json`.

## TerryC traps

These cause most bugs. Details are in `docs/manual/language.md`.

- **Operator precedence is not C's.** Tightest to loosest: `` ` `` `<<` `>>`, then `*` `/` `%`,
  then `&`, then `^`, then `|`, then `+` `-`, then comparisons. So `a+b<<2` is `a+(b<<2)` and
  `x&0xFF+1` is `(x&0xFF)+1`. Parenthesize.
- No `?:` operator. Chained comparisons work: `0<=x<10`.
- No unsized global arrays (`U8 a[]={...}` at global scope); give the size.
- No arrays of function pointers; use `U8 *tbl[N]` and `Call(tbl[i])`.
- `#define` has no parameters. `#ifdef`, `#ifndef`, `#else`, `#endif` work.
- Casts are postfix: `ptr(U8 *)`, `x(I64)`.
- In strings, a literal `$` is `$$` (files are DolDoc documents).
- JIT-compiled globals aren't zeroed; initialize them.
- Classes are packed (no padding).
- `MemCpy` copies forward only; overlapping copies with `dst>src` need a backward loop.
- Fixed-argument functions pop their own arguments. Asm routines callable from TerryC must
  remove their stack arguments before returning (`RET1 n` on x86, `ADD SP,SP,n` then `RET` on
  ARM64).
- ARM64 inline asm: refer to an already-defined TerryC function as `&Name`, to a later one as a
  bare label. `ADR` can't reach TerryC globals. A statement can't start with an ARM64-only
  mnemonic such as `WFI`; use the pseudo-op (`HLT`).
- Boot starts in debug mode. The terminal hides output until `DbgMode(OFF)`.

## Docs

- When behavior changes, update the matching `docs/manual/*.md` page. New pages must be added to
  the `PAGES` list in `docs/manual/index.html`. The renderer supports headings, paragraphs,
  lists (one nesting level), fenced code, inline code, bold, italic, links, tables, block quotes
  and rules. No HTML or images.
- Keep `docs/ARM64-PORT.md` (status table and checklist) current for ARM64 work.
- Link source files with full GitHub URLs (`https://github.com/LandonDevAnokos/Anokos/blob/main/src/...`).
- Write plainly: short sentences, no marketing tone.

## Pull requests

Follow [CONTRIBUTING.md](.github/CONTRIBUTING.md): one logical change per PR, explain what and why, and say exactly how you
tested it (which build stages, which boards, screenshots). Say that the work was done with AI.
