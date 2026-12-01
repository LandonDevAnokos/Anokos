# Building Anokos

## Requirements

- Python 3
- [QEMU](https://www.qemu.org/) (`qemu-system-x86_64`, and `qemu-system-aarch64` for ARM64) or,
  on x86 hosts, [VirtualBox](https://www.virtualbox.org/). These test-boot Anokos, compile the
  ARM64 kernel and run `selfcheck`.

Building the compiler, the kernel and the image needs only Python: terryc, the TerryC compiler
ported to Python, does it without a virtual machine. QEMU and VirtualBox work on Windows, Linux
and macOS hosts (on Windows the tools talk to QEMU over localhost TCP ports). The build tools use
VirtualBox on x86-64 hosts that have it, and QEMU everywhere else, including Apple Silicon Macs.
Pick one with `--vm-backend qemu` or `--vm-backend vbox`. If your package
manager has no QEMU for your system (Homebrew on macOS 14, for example), `sh tools/build_qemu.sh`
builds one into `build/qemu/`, which the tools look in first.

## Commands

Run these from the repository root:

```sh
python tools/anokos_build.py kernel             # compiler and kernel only, with terryc (~15 s)
python tools/anokos_build.py all                # compiler, kernel, then build/Anokos.ISO and build/Anokos.img
python tools/anokos_build.py all --update-src   # same, and copy the new binaries into src/
python tools/anokos_build.py iso                # only rebuild build/Anokos.ISO from src/
python tools/anokos_build.py image              # rebuild build/Anokos.ISO and build/Anokos.img from src/
python tools/anokos_build.py all --de FdeFa     # put only FdeFa in the image (default: all of them)
python tools/anokos_build.py all --de none      # no desktop environment: boot to the terminal
python tools/anokos_build.py image --de-default AnoDesk   # make AnoDesk the default desktop
python tools/anokos_build.py image --no-de-autostart      # boot to the terminal, not the desktop
python tools/anokos_build.py run                # boot build/Anokos.ISO in a VM and take a screenshot
python tools/anokos_build.py run --firmware efi --medium img   # boot the disk image with UEFI
python tools/anokos_build.py run --keys 'Ver;\r'               # type a command, then screenshot
python tools/anokos_build.py arm64              # compile the ARM64 kernel (terryc, about 4 s)
python tools/anokos_build.py run-arm64          # boot it in qemu-system-aarch64 (--board virt/rpi3/rpi4)
python tools/anokos_build.py selfcheck          # in-OS compiler vs. terryc, byte for byte (~2 min)
```

Add `--headless` to `run` or `run-arm64` to run without a QEMU window. The ARM64 port is described
in [ARM64-PORT.md](ARM64-PORT.md).

Anokos starts its default desktop at boot when it has a 32-bit framebuffer. `run --keys` types into the terminal, so build the image with
`--no-de-autostart` or `--de none` before you use it.

With VirtualBox the tools create a VM called `AnokosBuild` (or the one `--vm` names) in
`build/vm/`. With QEMU they run a PC (i440FX, IDE CD, standard VGA) and talk to it through a monitor
socket in `build/` (a localhost TCP port on Windows).

## Images: CD, USB drive, hard disk

`build/Anokos.ISO` and `build/Anokos.img` are the same bytes: one hybrid image that boots four
ways on any x86-64 PC with at least 512 MB of memory.

| | Legacy BIOS | UEFI |
| --- | --- | --- |
| CD/DVD | El Torito BIOS entry; the system files are read from the CD drive (IDE/ATAPI driver) | El Torito EFI entry (`BOOTX64.EFI`); the system is loaded into a RAM disk |
| USB drive, SATA/IDE/NVMe/eMMC disk | MBR loader; the system is loaded into a RAM disk | EFI system partition (`EFI/BOOT/BOOTX64.EFI`); the system is loaded into a RAM disk |

Anokos has drivers for IDE/ATAPI, USB (xHCI) drives and eMMC/SD cards, but none for SATA in
AHCI mode or NVMe. So that every boot works without a driver for the boot device, the disk and
UEFI loaders read the whole system (about 30 MB) into memory with the firmware's own disk
services, and Anokos uses it as its boot drive `A:`. Changes you make on `A:` are lost when you turn the machine off. See
[Booting](manual/boot.md#booting-from-a-disk-usb-drive-or-uefi).

Write the image to a whole USB drive (not a partition). This erases the drive.

- **Windows**: [Rufus](https://rufus.ie/) (pick the image; if it asks, choose "DD image" mode) or
  [balenaEtcher](https://etcher.balena.io/).
- **Linux**: find the drive with `lsblk`, then
  `sudo dd if=build/Anokos.img of=/dev/sdX bs=4M conv=fsync status=progress`.
- **macOS**: find the drive with `diskutil list`, then `diskutil unmountDisk /dev/diskN` and
  `sudo dd if=build/Anokos.img of=/dev/rdiskN bs=4m`.

Then boot from the drive with the machine's boot menu. On UEFI machines turn Secure Boot off: the
loader isn't signed. Booting a hard disk works the same way: write the image to it, or attach it
to a VM (VirtualBox: `VBoxManage convertfromraw build/Anokos.img Anokos.vdi --format VDI`; QEMU:
`-drive file=build/Anokos.img,format=raw`).

`run` tests the combinations: `--firmware bios|efi`, `--medium iso|img` and, for `img`,
`--disk-ctl sata|ide|usb`. VirtualBox needs a VM per firmware type (for example
`--vm AnokosBoot` and `--vm AnokosEfi`); it can't boot USB drives with its legacy BIOS. With QEMU,
`efi` uses the OVMF firmware that comes with QEMU (or `--ovmf FILE`) and `usb` is a `qemu-xhci`
`usb-storage` drive. `--keys 'Dir;\r'` types a command after `--wait` seconds and takes the
screenshot `--wait2` seconds later (on an image built with `--no-de-autostart`).

## How the build works

TerryC's compiler runs inside the OS, and also as terryc, a port of it to Python
([tools/terryc](../tools/terryc/README.md)) that produces the same binaries on any host:

1. **Stage 1** (`anokos_build.py kernel`): compiles the compiler and the kernel, by default with
   terryc (no VM; `python tools/terryc/verify.py` checks the output against `src/`). With
   `--compiler vm` it builds an ISO of stock TempleOS with `src/Compiler`, `src/Kernel` and `src/Drivers` added
   under TempleOS's `.HC`/`.HH` file names, boots it headless in VirtualBox or QEMU, compiles the
   compiler and the kernel there, and receives both binaries over the VM's serial port
   (`build/stage1_serial.log` has the full compiler output). With `--update-src` the results are
   copied into `src/0000Boot/`, `src/Compiler/` and `src/Kernel/`.
2. **Stage 2** (`anokos_build.py iso` or `image`): compiles the boot loaders in `src/Boot` with
   terryc (`BootDisk.PRJ`, the MBR; `BootEFI.PRJ`, wrapped into `BOOTX64.EFI` by
   `tools/mkefi.py`) and writes `build/Anokos.ISO` from `src/` with the new compiler and kernel.
   `image` (and `all`) also writes `build/Anokos.img`. The image isn't laid out like `src/`: the
   system goes under `/System` (`/System/Kernel`, `/System/Compiler`, `/System/Anokos`,
   `/System/Drivers`, `/System/Boot`, `/System/0000Boot`, `/System/DesktopEnvironments`,
   `/System/StartOS.TC`) and the user's files under `/Home` (`src/Home`, plus `/Home/Apps`,
   `/Home/Misc` and `/Home/Downloads`). `IMAGE_DIRS` in
   [tools/terryc/vfs.py](../tools/terryc/vfs.py) is the table; terryc uses the same table to find
   `/System/...` paths in `src/`. See
   [the image layout](manual/filesystem.md#the-anokos-image-layout).

3. **Stage 3** (`anokos_build.py arm64`, optional): terryc compiles
   `src/Kernel/KernelArm64.PRJ` with its ARM64 back end into `build/arm64/kernel8.img`.
   With `--compiler vm` it boots x86-64 Anokos in QEMU with `tools/stage3/Arm64Build.TC` included
   from `/System/StartOS.TC` instead; the Anokos compiler builds the same image and sends it back over the
   serial port. See [ARM64-PORT.md](ARM64-PORT.md).

terryc compiles independent projects at the same time, each in its own process: the compiler,
the kernel and the boot loaders for `all`, plus the ARM64 kernel for `selfcheck`. A single project
can't be split, because TerryC compiles it as one stream and runs its `#exe` blocks as it goes.
`-j N` (`--jobs`) sets how many run at once; the default is the number of CPU cores, and `-j 1`
compiles one project at a time. On a 16-core PC, `all` takes about 10 s instead of 15 s. Each
project's output goes to `build/terryc-logs/` and is printed when it finishes.

Everything outside `Kernel/`, `Drivers/` and `Compiler/` (the Anokos system layer, the desktop
environments and apps) is compiled just-in-time at boot, so changes there only need stage 2.

### Checking the in-OS compiler against terryc

`python tools/anokos_build.py selfcheck` checks that the compiler inside Anokos and terryc are
still the same compiler. It compiles the compiler and the kernel with terryc (stage 1), builds an
ISO with them plus `tools/stage1/SelfCheck.TC` (included from `/System/StartOS.TC`), and boots it (VirtualBox or QEMU, as above; pick
a VM with `--vm NAME`). In Anokos, the compiler that terryc just built compiles `src/Compiler`,
`src/Kernel` and `src/Kernel/KernelArm64.PRJ` again, and sends the results over the serial port
to `build/selfcheck/` (log: `build/selfcheck_serial.log`). The tool then requires them to equal
terryc's output byte for byte: `Compiler.BIN`, `Kernel.BIN.C`, both MAP files and the ARM64
`kernel8.img`, with only the compile timestamp (`SYS_COMPILE_TIME`) masked. Run it after every
change to `src/Compiler/` or `tools/terryc/`; it takes about two minutes.

### Automatic builds on GitHub

Every push to `main` and every pull request runs
[`.github/workflows/build.yml`](../.github/workflows/build.yml) on GitHub Actions (Linux):
`tools/terryc/verify.py`, then `anokos_build.py all` and `anokos_build.py arm64`. The README's
build badge shows the result. Each run keeps `Anokos.img` and the ARM64 `kernel8.img` as a
download for 30 days (under the run's "Artifacts"). It doesn't boot the images and doesn't run
`selfcheck`, which needs a VM.

### Debugging another machine over the network

With a USB Ethernet adapter (CDC-ECM, such as most RTL8153 gigabit adapters) on the Anokos machine
and a cable to this computer, `tools/anoremote.py` runs commands and takes screenshots remotely.
Give this computer's Ethernet port 192.168.77.1/24, then
`python tools/anoremote.py run "Ver;"`. See [Networking](manual/networking.md).

## The Anokos terminal

At boot the kernel asks the video BIOS (VBE) for the monitor's native resolution (from its EDID)
and picks the largest 32-bit linear-framebuffer mode that fits. Without EDID it uses the largest
mode up to 1920x1080, and if there is no such mode the terminal runs in 80x25 VGA text mode. With
UEFI the loader does the same with the GOP (Graphics Output Protocol) modes and the EDID the
firmware reports.

The banner shows the release, `Anokos Starved Rock 1.0.0`, and `Ver;` prints it with the boot
method and display. The terminal runs the TerryC command line: type statements such as `Dir;` or
`Cd("/System/Kernel");`. It supports line editing (arrows, Home/End, Delete), command history (Up/Down),
`Cls;` or Ctrl+L to clear, and Ctrl+Alt+C to stop a running command. `Desktop;` starts the
default desktop environment and returns to the terminal when you leave it.
TempleOS's graphics, window manager, sound and text editor were removed in Starved Rock 1.0.0.
There is no text editor or sound yet: `Man("Dir");` and `Ed("file")` print source lines instead
of opening an editor.

## Desktop environments

With a 32-bit framebuffer, Anokos starts its default desktop environment at boot, after the
terminal. Without one, it stays in the terminal. Each desktop environment is a folder in
[`src/DesktopEnvironments`](../src/DesktopEnvironments) (`/System/DesktopEnvironments` in the
image) with a `Load.TC` that compiles it and registers it with `DeskEnvAdd`. There are two:

- **FdeFa** (Fancy Desktop Environment For Anokos), a Windows 7 style desktop with Aero glass
  windows. It's the default.
- **AnoDesk**, the Xfce-like desktop from Starved Rock 1.0.0.

At the terminal, `Desktop;` starts the default one, `Desktop("AnoDesk");` a named one and
`DeskEnvList;` lists the ones in the image. `DeskEnvDefault("AnoDesk");` changes the default and
`DeskAutoStart(OFF);` makes Anokos boot to the terminal; both are saved in the registry (under
`Anokos/Desktop`). The framework is
[`src/Anokos/DeskEnv.TC`](../src/Anokos/DeskEnv.TC); all of them draw with the Gfx library and
the window system in `src/Anokos`.

The build chooses which ones go in the image and writes `/System/DesktopEnvironments/Load.TC`:
`--de FdeFa,AnoDesk` (names separated by commas, `all` by default, or `none`), `--de-default NAME`
(default FdeFa) and `--no-de-autostart`. These options work with `iso`, `image` and `all`.
`tools/fdefa_art.py` makes FdeFa's icons and `tools/mkfont.py` the anti-aliased fonts in
`src/Anokos/Fonts` (from DejaVu Sans). See [the desktop](manual/desktop.md).

## TerryC

TerryC, named in honor of Terry A. Davis, is the language TempleOS called HolyC. Anokos uses it
for everything: the kernel, the compiler, applications and the command line.

- Source files are `.TC`, headers are `.TH` (stored compressed as `.TC.Z` and `.TH.Z`).
- `#include "Name"` and `ExeFile("Name")` look for `Name.TC` first.
- TempleOS programs still work: `.HC`/`.HH` files are recognized as source, and an extensionless
  `#include` falls back to `Name.HC` when there is no `Name.TC`.
- Source files are DolDoc documents: a literal `$` is written `$$`, and some files carry binary
  sprite data after the text. Git stores `src/` byte-exact (see `.gitattributes`), so don't let an
  editor change line endings or strip that data.

## How `src/` was produced

`src/` was extracted **only** from the official `TempleOS.ISO` in `TempleOS/`; no code was taken
from GitHub mirrors or websites. The ISO uses RedSea, TempleOS's own file system, so it was read
with [`tools/redsea_extract.py`](../tools/redsea_extract.py), a clean-room implementation of RedSea
and TempleOS's LZW compression. Each expanded file was checked against the size in its compression
header. The files were later renamed from `.HC`/`.HH` to `.TC`/`.TH`.

```sh
python tools/redsea_extract.py TempleOS/TempleOS.ISO extracted/   # --raw keeps .Z files compressed
```

Reference ISO SHA-256: `5d0fc944e5d89c155c0fc17c148646715bc1db6fa5750c0b913772cfec19ba26`

## Website and Code City

The website in [`docs/`](./) is served by GitHub Pages from the `main` branch. The Code City
(`docs/code-map/index.html`) and graph view (`docs/code-map/graph.html`) read data generated from
`src/`. Refresh it after changing the source:

```sh
python tools/codemap.py
```

The manual (`docs/manual/`) is a set of Markdown pages about how the kernel and OS work.
`docs/manual/index.html` renders them on the website with a sidebar and search; add new pages to
its `PAGES` list.

To preview the site, run `python -m http.server --directory docs` and open `http://localhost:8000`.
