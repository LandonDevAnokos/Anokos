# How Anokos is put together

Anokos is a small, single-user operating system descended from TempleOS. The current release is
Starved Rock 1.0.0: the banner and `Ver;` print `Anokos Starved Rock 1.0.0`, from
`OS_RELEASE_NAME` and `OS_RELEASE` in
[KernelA.TH](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KernelA.TH)
(`sys_os_version` holds the same number as an F64, 1.000). This page is the map:
the big design decisions, the layers the system is built from, and where each part lives in
`src/`. The other pages go into each part in detail.

## The design in one paragraph

Everything runs in one address space, at the highest privilege level, with memory identity
mapped (a virtual address is the physical address). There are no processes, no user mode and no
system calls: a "task" is a thread with its own stack, heap and symbol table, and any code can call
any kernel function directly. Almost all of the system is written in TerryC (the language TempleOS
called HolyC) and compiled by the system's own compiler. Only the kernel, the compiler and the
boot loaders are compiled ahead of time; everything else is compiled just-in-time when the system
boots. The same compiler also exists as terryc, a Python port in
[tools/terryc](https://github.com/LandonDevAnokos/Anokos/blob/main/tools/terryc/README.md) that
builds Anokos on Windows, Linux or macOS without a virtual machine and produces the same bytes.

This trades protection for simplicity. A bug can overwrite anything, but there is very little
machinery between a program and the hardware, and the whole system fits in one person's head.

## Layers

```
  +--------------------------------------------------------------+
  |  Desktop         src/DesktopEnvironments: FdeFa (default)    |  JIT at boot
  |  environments    and AnoDesk, chosen at build time (--de)    |
  +--------------------------------------------------------------+
  |  Anokos layer    src/Anokos: DolDoc, the Anokos terminal,    |  JIT at boot
  |                  Gfx, Wnd, utilities, debugger tools ...     |  (StartOS.TC)
  +--------------------------------------------------------------+
  |  Compiler        src/Compiler -> Compiler.BIN                |  AOT, loaded by
  |                  lexer, parser, optimizer, x86-64/ARM64 code |  the kernel
  +--------------------------------------------------------------+
  |  Kernel          src/Kernel + src/Drivers -> Kernel.BIN.C    |  AOT, loaded by
  |                  boot, memory, tasks, interrupts, drivers... |  the boot loader
  +--------------------------------------------------------------+
  |  Boot loaders    src/Boot: BIOS disk/USB, UEFI; CDs with     |  AOT, run by
  |                  BIOS: src/Anokos/Opt/Boot/BootDVD           |  the firmware
  +--------------------------------------------------------------+
  |  Hardware        x86-64 PC (BIOS or UEFI), or ARM64: QEMU    |
  |                  virt, Raspberry Pi                          |
  +--------------------------------------------------------------+
```

- **Kernel** (`src/Kernel`). Boot code, memory, tasks and the scheduler, interrupts, the key and
  message layer, block devices, drives and the file API, hash tables (symbol tables), the binary
  loader and a small debugger.
- **Drivers** (`src/Drivers`), compiled into the kernel: disks and CD/DVD, RedSea and FAT32,
  keyboard and mouse, PCI/PCIe, xHCI USB (keyboards, mice, drives), SDHCI eMMC and SD cards, I2C
  touchpads, the raw console (framebuffer or VGA text mode), timers, power off and reboot, the
  ARM64 board drivers, ACPI (with an AML namespace reader) and SMBIOS, the driver model that
  matches drivers to the devices found at boot, and machine profiles such as the Dell Chromebook
  3180. See [Drivers](drivers.md). It's compiled to `Kernel.BIN.C`, which the boot
  loader puts in memory. See [Booting](boot.md).
- **Compiler** (`src/Compiler`). The TerryC compiler and assembler. The kernel loads
  `Compiler.BIN` during boot, after which source code can be compiled and run. See
  [The compiler](compiler.md).
- **Anokos layer** (`src/Anokos`, called `Adam` in TempleOS). Everything else a user sees:
  DolDoc (the document format used for text, help and source files), file and disk utilities,
  the registry, autocomplete word lists, debugger reports, the Anokos terminal, the 2D graphics
  library and window system that every desktop draws with (`src/Anokos/Gfx`, `Wnd`), and the
  desktop environment framework (`DeskEnv.TC`).
  TempleOS's graphics library, window manager, editor and sound engine were removed in Starved
  Rock 1.0.0. There is no sound and no text editor yet. `src/StartOS.TC` runs
  at boot in the Anokos task and compiles this layer from source with `#include
  "/System/Anokos/MakeAnokos"`.
- **Desktop environments** (`src/DesktopEnvironments`). Each one is a folder with a `Load.TC`
  that compiles it and registers it. FdeFa (Fancy Desktop Environment For Anokos, Windows 7 style)
  is the default and starts at boot when there is a 32-bit framebuffer; AnoDesk is the Xfce-like
  desktop from 1.0.0. `Desktop;` starts the default one. The build chooses which ones go in the
  image. See [The desktop](desktop.md).
- **Home** (`~` in paths, `/Home` on the boot drive). The user's files: `Apps`, `Misc`,
  `Downloads`, `Desktop`, `Documents`, `Music`, `Pictures`, `Videos` and `Once.TC`. TempleOS's
  start-up files in Home are gone; the settings they made are now in `src/StartOS.TC`, and the
  old files are kept as examples in `Examples/AcctExample`.
- **Apps** (`src/Apps`, `/Home/Apps` in the image). Compiled when you run them. Programming
  examples that used to ship as `/Demo` are now in the repository's `Examples/` folder and
  aren't part of the OS.

In the image the system is under `/System` and the user's files are under `/Home`, while the
repository keeps the folders directly in `src/`. See
[The Anokos image layout](filesystem.md#the-anokos-image-layout).

## Tasks, the Anokos task and the symbol tables

The first task is **the Anokos task** (`anokos_task`). The kernel builds it during boot, and everything compiled
at boot (StartOS, the Anokos layer, the desktop environments) is compiled into the Anokos task's symbol table. Every other task is
a descendant of the Anokos task. When code in a task looks up a name, the search goes from the task's own
hash table to its parent's and up to the Anokos task's, so every task sees the whole system and can add its
own definitions without affecting others. See [Symbols, hash tables and loading](symbols.md).

Each CPU core has a **Seth** task (`Gs->seth_task`; on core 0 it's the Anokos task), which serves jobs
sent to that core and is the default parent for tasks spawned there, and an **idle task**
(`Gs->idle_task`) that runs when nothing else can. See [Tasks and scheduling](tasks.md) and [Multicore](multicore.md).

The current task and the current CPU are always at hand as `Fs` (a `CTask *`) and `Gs` (a
`CCPU *`). On x86-64 they're read through the FS and GS segment bases, hence the names.

## Run levels

`sys_run_level` is a bit set that records how far boot has got. Code checks it to know what is
safe to use; for example, output goes to the raw console until a document system exists.

| Flag | Set when |
| --- | --- |
| `RLf_16MEG_ANOKOS_HEAP_CTRL` | The Anokos task's heap works (very early) |
| `RLf_VBE` | a VBE framebuffer was set up (without it the screen is in 80x25 VGA text mode) |
| `RLf_RAW` | the raw console can print |
| `RLf_INTERRUPTS` | interrupts are on |
| `RLf_BLKDEV` | drives are mounted |
| `RLf_MP` | the other CPU cores are running |
| `RLf_COMPILER` | the compiler is loaded |
| `RLf_DOC` | DolDoc is loaded (from `MakeAnokos`) |
| `RLf_REGISTRY` | the registry is read |
| `RLf_HOME` | `StartOS.TC` made its settings; the utilities and desktop environments are next |
| `RLf_ANOKOS_SERVER` | boot is finished; the Anokos task serves jobs |

The full list is in `src/Kernel/KernelA.TH` (search for `RLf_`).

## Where things are in src/

| Path | What |
| --- | --- |
| `src/0000Boot/0000Kernel.BIN.C` | the compiled kernel the boot loader loads |
| `src/Boot/` | the BIOS disk loader (`BootDisk`) and the UEFI loader (`BootEFI`), see [Booting](boot.md) |
| `src/Kernel/Kernel.PRJ` | the x86-64 kernel's file list, in compile order |
| `src/Kernel/KernelArm64.PRJ` | the ARM64 kernel's file list (same files plus `Arm64/`) |
| `src/Kernel/KernelA.TH`, `KernelB.TH`, `KernelC.TH` | kernel headers: classes, constants, declarations |
| `src/Kernel/KStart16.TC` ... `KStart64.TC`, `KMain.TC` | boot, see [Booting](boot.md) |
| `src/Kernel/Mem/` | block pools, heaps, page tables, see [Memory](memory.md) |
| `src/Kernel/Sched.TC`, `KTask.TC`, `Job.TC`, `MultiProc.TC` | tasks, scheduling, jobs, cores |
| `src/Kernel/KInts.TC` | interrupts and the timer, see [Interrupts](interrupts.md) |
| `src/Kernel/KExcept.TC`, `KDbg.TC` | try/catch and the debugger, see [Exceptions](exceptions.md) |
| `src/Kernel/KeyDev.TC`, `SerialDev/` | output and input, see [Input and output](io.md) |
| `src/Kernel/BlkDev/` | block devices, drives and the file API, see [File systems](filesystem.md) |
| `src/Drivers/` | every driver, PCI, ACPI, SMBIOS, the driver model, machine profiles, see [Drivers](drivers.md) |
| `src/Drivers/Arm64/` | the ARM64 board drivers (UART, interrupt controllers, framebuffer, clock) |
| `src/Kernel/KHashA.TC`, `KHashB.TC`, `KLoad.TC` | symbol tables and the loader |
| `src/Kernel/Arm64/` | ARM64 versions of the x86-specific parts, see [ARM64](arm64.md) |
| `src/Compiler/` | the compiler, see [The compiler](compiler.md) |
| `src/Anokos/` | the Anokos layer; `Term.TC` is [the terminal](terminal.md) |
| `src/Anokos/Gfx/`, `Wnd/` | 2D graphics and the window system, see [the desktop](desktop.md) |
| `src/Anokos/DeskEnv.TC` | the desktop environment framework: `Desktop`, `DeskEnvList`, `DeskEnvAdd` |
| `src/Anokos/Fonts/` | anti-aliased fonts made from DejaVu Sans by `tools/mkfont.py` |
| `src/DesktopEnvironments/` | the desktop environments: `FdeFa/` (the default) and `AnoDesk/` |
| `src/StartOS.TC` | runs at boot after the kernel (`/System/StartOS.TC` in the image) |
| `src/Home/`, `src/Apps/`, `src/Misc/`, `src/Downloads/` | the user's files, under `/Home` in the image |
| `Documentation/` | the TempleOS help documents in DolDoc, updated for Anokos names; not in the image |
| `tools/` | host-side build tools (Python), see [Building](build.md) |
| `tools/terryc/` | terryc, the TerryC compiler in Python |

## Things that surprise newcomers

- **No memory protection.** A wild pointer can corrupt the kernel. In return, calling into the
  kernel costs no more than any other function call.
- **Source is the interface.** Programs are kept as source and compiled when run; the command line
  is the compiler (on x86-64, every line you type is TerryC).
- **Files are documents.** Source files are DolDoc: a literal `$` is written `$$`, and some files
  carry binary sprite data after the text (kept as data; Anokos doesn't draw sprites). See [The TerryC language](language.md).
- **Mostly cooperative.** Tasks give up the CPU by calling `Yield`, `Sleep` or a blocking
  function. See [Tasks and scheduling](tasks.md) for exactly when the timer switches tasks.
- **Two architectures, one tree.** The ARM64 port converts the same kernel source. x86-only parts
  are wrapped in `#ifdef ARCH_ARM64` with an ARM64 version in `src/Kernel/Arm64/`. See
  [ARM64](arm64.md).
