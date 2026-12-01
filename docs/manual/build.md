# Building Anokos

TerryC is compiled by its own compiler, which exists twice: inside the OS (`src/Compiler/`) and
as terryc, its port to Python (`tools/terryc/`), which produces the same bytes. By default the
build uses terryc and needs no virtual machine. The older path, running the OS in a virtual
machine and getting the results back over the VM's serial port, is still there as an option and
is what the self-check and the ARM64 stage use. This page explains the stages, the host tools
and the fast edit-build-test loop. The commands are also in
[BUILDING.md](https://github.com/LandonDevAnokos/Anokos/blob/main/docs/BUILDING.md).

## What gets built

Only two parts of the system are compiled ahead of time:

| Output | From | Used by |
| --- | --- | --- |
| `src/0000Boot/0000Kernel.BIN.C` | `src/Kernel/Kernel.PRJ` | the boot loader |
| `src/Compiler/Compiler.BIN` | `src/Compiler/Compiler.PRJ` | the kernel, which loads it at boot |
| `build/arm64/kernel8.img` | `src/Kernel/KernelArm64.PRJ` | ARM64 boards (see [ARM64](arm64.md)) |

Everything else (`src/Anokos`, `src/StartOS.TC`, `src/DesktopEnvironments`, Home, apps) stays
source and is compiled just-in-time at boot or when run. Changing those files needs only a new
ISO, not a compile. In the image the binaries are `/System/0000Boot/0000Kernel.BIN.C` and
`/System/Compiler/Compiler.BIN`.

The compiled binaries are checked into `src/`, so a fresh clone can build an ISO without
compiling anything.

## Stages

```
  stage 1  src/Compiler, src/Kernel, src/Drivers  --terryc-->  Kernel.BIN.C, Compiler.BIN
           (--compiler vm: stock TempleOS ISO + the same sources as .HC/.HH  --VM-->  serial)
  stage 2  src/ + new binaries, src/Boot  --terryc, mkefi.py, build_iso.py-->  build/Anokos.ISO
                                                                    (and .img, same bytes)
  stage 3  src/Kernel/KernelArm64.PRJ                       --terryc-->  kernel8.img
           (--compiler vm: Anokos.ISO + Arm64Build.TC  --VM-->  serial)
```

**Stage 1** (`python tools/anokos_build.py kernel`). By default `stage1_python()` in
`tools/anokos_build.py` runs `tools/terryc/terryc.py` on `src/Compiler/Compiler.PRJ` and
`src/Kernel/Kernel.PRJ` and writes the binaries and MAP files to `build/kernel/` (about 8 s).
`run_terryc()` runs independent projects at the same time, each in its own Python process:
the compiler and the kernel, plus the boot loaders for `all` and the ARM64 kernel for
`selfcheck`. A single project can't be split, because TerryC compiles it as one stream and runs
its `#exe` blocks as it reaches them. `-j N` sets how many compiles run at once (default: the
number of CPU cores; `-j 1` runs them one at a time). Each project's output is written to
`build/terryc-logs/` and printed when it finishes.
`python tools/terryc/verify.py` compiles both and compares them with the binaries checked into
`src/`.

With `--compiler vm` stage 1 runs in a VM instead. The Anokos compiler doesn't exist yet when
you start from nothing, so this path uses the stock TempleOS compiler from the reference ISO in
`TempleOS/`. `stage1()` in `tools/anokos_build.py`:

1. copies the stock TempleOS tree, and `src/Kernel`, `src/Compiler` and `src/Drivers` under the
   old `.HC`/`.HH` names into `AnokosSrc/`;
2. adds `tools/stage1/AnokosBuild.HC`, and a start-up file for stock TempleOS that runs it;
3. builds an ISO with `tools/build_iso.py` and boots it headless;
4. `AnokosBuild.HC` copies the sources to `B:/System/Kernel`, `B:/System/Compiler` and
   `B:/System/Drivers` (the paths the `#include` lines expect), compiles the compiler and the
   kernel, prints `@@ERRORS n`, then sends each
   binary as hex between `@@BEGIN TAG size` and `@@END TAG` lines on COM1;
5. the host reads `build/stage1_serial.log`, checks the sizes and writes `build/kernel/`.

With `--update-src` the binaries and `.MAP` files are also copied into `src/`.

**Stage 2** (`python tools/anokos_build.py iso` or `image`). `stage2()` lays out `src/` as the
image with `stage_tree()`: the system goes under `/System` and the user's files under `/Home`,
following `IMAGE_DIRS` in `tools/terryc/vfs.py` (see
[The Anokos image layout](filesystem.md#the-anokos-image-layout)). It copies the desktop
environments chosen with `--de` into `/System/DesktopEnvironments` and writes the `Load.TC` there
that `StartOS.TC` includes (`write_desktops()`). `--de` takes names separated by commas, `all`
(the default) or `none`; `--de-default NAME` picks the one `Desktop;` starts (default FdeFa), and
`--no-de-autostart` makes Anokos boot to the terminal instead of the desktop. Then `stage2()`
drops in the binaries from `build/kernel/` (or uses the ones in `src/`), and builds the boot loaders in
`src/Boot` (`boot_loaders()`): terryc compiles `BootDisk.PRJ` (MBR and BIOS stage 2) and
`BootEFI.PRJ` (the UEFI loader) into `build/boot/`, and `tools/mkefi.py` wraps `BootEFI.BIN` in a
PE32+ application, `build/boot/BOOTX64.EFI`. These are build products, not checked in. Then
`tools/build_iso.py` writes `build/Anokos.ISO`: a RedSea file system (see
[File systems](filesystem.md)) with 4 MiB free, the ISO descriptors and CD stage 1 taken from the
reference ISO, its own El Torito catalog (BIOS and EFI entries), the MBR and BootDisk stage 2 in
the ISO system area, and a FAT16 EFI system partition with `BOOTX64.EFI` at the end. `image`
also writes the same bytes to `build/Anokos.img`. The layout and the boot paths are in
[Booting](boot.md#booting-from-a-disk-usb-drive-or-uefi). Text files go in as `.Z` files with a
"stored" compression header, which the kernel reads like any other `.Z`.

`all` runs stage 1 then `image`.

**Stage 3** (`python tools/anokos_build.py arm64`). By default `arm64_python()` compiles
`src/Kernel/KernelArm64.PRJ` with terryc into `build/arm64/kernel8.img` (about 4 s). With
`--compiler vm` the ARM64 kernel is compiled in Anokos itself, in QEMU: `arm64_hook()` copies
`tools/stage3/Arm64Build.TC` into the root of the ISO, and `startos_hook()` adds
`#include "::/Arm64Build"` to `/System/StartOS.TC`, just before `AnoTermStart;`. This image has no
desktop environments. When Anokos boots, it runs

```c
Cmp("::/System/Kernel/KernelArm64","B:/KernelArm64","B:/Kernel8");
```

and sends `Kernel8.IMG` back over the serial port. `Arm64Build.TC` also adds a KeyDev hook that
copies all screen output to the serial log, so compile errors end up in
`build/arm64_serial.log`.

**Self-check** (`python tools/anokos_build.py selfcheck`). Checks that the compiler inside
Anokos and terryc, its Python port, produce the same bytes. It builds the compiler and kernel
with terryc, boots an ISO with them and `tools/stage1/SelfCheck.TC` (included from
`/System/StartOS.TC` by `startos_hook()`, like `Arm64Build.TC`), and there the new in-OS
compiler copies the sources to `B:/System` and compiles `Compiler.PRJ`, `Kernel.PRJ` and `KernelArm64.PRJ` again. The binaries come
back over the serial port to `build/selfcheck/` and must equal terryc's byte for byte (MAP
files too), with only the compile timestamp `SYS_COMPILE_TIME` masked. Both compilers zero
every buffer they copy into a module, so the output doesn't depend on what the heap held.

## Host tools

| Tool | Job |
| --- | --- |
| `tools/anokos_build.py` | the stages above, `selfcheck`, plus `image`, `run` (boot the ISO or the disk image with BIOS or UEFI, take a screenshot) and `run-arm64` |
| `tools/terryc/` | terryc, the TerryC compiler in Python (x86-64 and ARM64); `verify.py` compares its output with `src/` |
| `tools/qemu_util.py` | finds QEMU, starts it with a monitor socket (a localhost TCP socket on Windows), screenshots |
| `tools/build_iso.py` | writes the hybrid image: a RedSea ISO from a directory tree, plus MBR, El Torito EFI entry and EFI system partition |
| `tools/mkefi.py` | wraps a TerryC BIN module (the UEFI loader) in a PE32+ EFI application |
| `tools/build_qemu.sh` | builds QEMU into `build/qemu/` (for macOS 14, which Homebrew no longer supports) |
| `tools/redsea_extract.py` | reads RedSea ISOs; used to extract `src/` from the official TempleOS ISO |
| `tools/codemap.py` | regenerates the website's Code City data from `src/` |
| `tools/mkfont.py` | makes the anti-aliased fonts in `src/Anokos/Fonts` from DejaVu Sans |
| `tools/fdefa_art.py` | makes FdeFa's icons in `src/DesktopEnvironments/FdeFa/Icons` |

The VM is QEMU (`--vm-backend qemu`, on Windows, Linux and macOS hosts) or, on x86 hosts,
VirtualBox (`--vm-backend vbox`). QEMU runs an i440FX PC with an IDE CD drive and standard VGA.
`run --firmware efi` boots it with UEFI (OVMF in QEMU; `--ovmf FILE` if it isn't found), and
`run --medium img --disk-ctl sata|ide|usb` boots `build/Anokos.img` from a hard disk or USB
drive instead of the ISO. The tools wait for markers in the serial log rather than for fixed
times, so a stage ends as soon as the VM is done.

## The edit-build-test loop

For kernel or compiler work:

```sh
python tools/anokos_build.py kernel                       # terryc, about 15 s
python tools/anokos_build.py all --update-src --headless  # rebuild, update src/, make the ISO
python tools/anokos_build.py run --headless               # boot it, screenshot build/run.png
```

Anokos starts the default desktop environment at boot. To type commands into the terminal with
`run --keys`, build the image with `--no-de-autostart` (or `--de none`):

```sh
python tools/anokos_build.py image --no-de-autostart
python tools/anokos_build.py run --headless --keys 'Ver;\r'
```

For ARM64 work, rebuild the compiler with `kernel` only if you changed the compiler, then:

```sh
python tools/anokos_build.py arm64                        # about 4 s
python tools/anokos_build.py run-arm64 --board virt --headless --keys 'Ver\r'
```

`run-arm64` waits for `@@ARM64 BOOT OK`, types the `--keys` on the serial console (the ARM64
keyboard), and saves `build/arm64/run_<board>.png`. Boards: `virt`, `rpi3`, `rpi4`.

## Reading errors

- Stage 1 with terryc: errors are printed on the console and the tool stops (`-v` on
  `terryc.py` shows all compiler output).
- Stage 1 with `--compiler vm`: `build/stage1_serial.log` has the full compiler output. The tool
  stops with an error if `@@ERRORS` isn't 0.
- terryc in parallel: each project's full output is in `build/terryc-logs/<project>.log`.
- Stage 3 with terryc: errors are printed on the console. With `--compiler vm`:
  `build/arm64_serial.log`. A failed compile ends in the debugger (the tool stops when it sees
  "Anokos Debugger"); the first real error is a few lines after `@@ARM64 START`.
- Warnings such as `ParenWarning` are common in the original TempleOS sources and harmless.

## Source files are bytes, not text

`src/` files are DolDoc documents and some contain binary data (sprites) after the text. Git
stores them byte-exact (`.gitattributes`). Use an editor or script that doesn't change line endings
or re-encode them. Python with `encoding='latin-1'` round-trips them safely.
