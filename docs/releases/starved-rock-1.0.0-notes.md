# Anokos Starved Rock 1.0.0

Released 2026-11-29 (tag `v1.0.0`).

Starved Rock 1.0.0 is the first major update to Anokos, the operating system descended from
TempleOS by Terry A. Davis. Anokos now builds on Windows, Linux and macOS without a virtual
machine, boots from a CD, hard disk or USB drive with a legacy BIOS or UEFI, finds its hardware
through PCI, ACPI and SMBIOS, and has USB, eMMC and touchpad drivers and a first desktop. The
system reports itself as `Anokos Starved Rock 1.0.0` (it used to say `V5.03`, TempleOS's
version).

The plan behind the release is in [starved-rock-1.0.0.md](starved-rock-1.0.0.md). The update
history is on the [website](https://landondevanokos.github.io/Anokos/history.html).

All of this work was done by an AI (a large language model) under the direction of the project's
maintainer. Reviews, tests on real hardware and fixes from people are very welcome; see
[CONTRIBUTING.md](../../.github/CONTRIBUTING.md).

## What's new

### Build Anokos without running Anokos

- **terryc**, the TerryC compiler ported to Python ([tools/terryc](../../tools/terryc/README.md)).
  It has a DolDoc-aware lexer and preprocessor, the parser, the optimizer, the x86-64 and ARM64
  back ends and assemblers, the AOT writer, and an emulator for the TerryC that the kernel build
  runs at compile time (`#exe` blocks). It needs only Python 3.9 or later.
- terryc builds the compiler, the x86-64 kernel, their MAP files and the ARM64 `kernel8.img` byte
  for byte the same as the compiler inside Anokos. `python tools/terryc/verify.py` checks it
  against the checked-in binaries, and `python tools/anokos_build.py selfcheck` boots Anokos and
  checks that the in-OS compiler and terryc produce identical binaries.
- `anokos_build.py` uses terryc by default. `--compiler vm` still builds inside Anokos in a VM.
- The QEMU tools work on Windows hosts (localhost TCP sockets instead of Unix sockets).
- One hybrid image: `build/Anokos.ISO` and `build/Anokos.img` hold the same bytes, for a CD, a hard
  disk or a USB drive (`anokos_build.py image`).

### Drivers in one place

- Every driver is in `src/Drivers/`, in folders by kind: `Bus`, `Firmware`, `Storage`,
  `FileSys`, `Input`, `Usb`, `Video`, `Timer`, `Power`, `Machines` and `Arm64`.
- Timers, the real-time clock, the RAM disk, power and the ARM64 interrupt controllers were split
  out of the kernel into drivers.

### Boot on BIOS and UEFI, detect the hardware

- Boot with a legacy BIOS or UEFI, from a CD, hard disk or USB drive. The boot loaders are written
  in TerryC (`src/Boot`): a BIOS MBR loader and a UEFI loader built as a PE32+ application.
- The UEFI loader picks a GOP framebuffer mode at the display's native size, converts the memory
  map and passes the ACPI and SMBIOS tables to the kernel.
- Disk and UEFI boots load the whole system into a RAM disk mounted as `A:`, so no driver for the
  boot device is needed.
- PCI and PCIe enumeration through ECAM or ports 0xCF8/0xCFC, with BARs and capabilities
  (`PciRep`).
- CPU, ACPI, SMBIOS and firmware detection (`HwRep`), and how the machine booted (`BootInfoRep`).
- A driver model that binds drivers to PCI, legacy and ACPI devices (`DrvrRep`), and machine
  profiles for a generic PC, VirtualBox, QEMU and the Dell Chromebook 3180 (`MachineRep`).
- ACPI power off and reset (`PowerOff`, `Reboot`).

### Dell Chromebook 3180

- USB 3 (xHCI): keyboards, mice, tablets and USB drives, with a HID report parser (`UsbRep`).
- eMMC and SD cards on SDHCI controllers, with GPT and MBR partitions (`MmcRep`, `DskPrtRep`).
  Writes to the eMMC stay off until `MmcWriteAllow(TRUE)`.
- An ACPI AML reader that finds devices and their resources in the DSDT and SSDTs
  (`AcpiDevRep`).
- The DesignWare I2C controller and I2C touchpads, over HID-over-I2C or Elan's protocol
  (`I2cRep`).
- A Chromebook machine profile and keyboard layer: the top row is F1-F10, Search is Caps Lock.
- The Chromebook boots Anokos through MrChromebox's UEFI firmware. See the
  [Chromebook 3180 manual page](../manual/chromebook-3180.md).

### A first desktop

- Gfx, a 2D library on the framebuffer with a backend boundary for a later GPU driver
  (`src/Anokos/Gfx`).
- Wnd, a window system with overlapping windows, a mouse pointer and focus (`src/Anokos/Wnd`).
- The desktop, modeled on Xfce's xfdesktop: wallpaper, desktop icons, a right-click menu, a panel,
  a window list, and Terminal and Files apps (`src/Anokos/Desktop`). Start it with `Desktop;`.
- The terminal draws into a render target, so each window can have its own terminal.

### Anokos everywhere

- The system is called Anokos throughout `src/`, and the version is `Anokos Starved Rock 1.0.0`
  in the boot banner, the terminal and `Ver;` (new on x86-64; ARM64's shell already had `Ver`).
- The help documents in `src/Doc` were rewritten in neutral third person for Anokos, and pages and
  links for removed features were taken out.
- Without a framebuffer the terminal runs in 80x25 VGA text mode.
- New manual pages on [drivers](../manual/drivers.md), [the desktop](../manual/desktop.md)
  and [the Chromebook 3180](../manual/chromebook-3180.md), and an update history page on the
  website.

### ARM64

- The ARM64 kernel boots to the Anokos terminal on QEMU `virt` and the emulated Raspberry Pi 3 and
  4, with the board's devices in the driver model. See [ARM64-PORT.md](../ARM64-PORT.md).

## Removed

- TempleOS's CPU-drawn 2D/3D graphics (`src/Anokos/Gr`, sprites), the window manager and its GUI
  controls, the DolDoc on-screen editor and renderer, and the 640x480 16-color VGA mode. The
  DolDoc document model stays, because the compiler reads source through it. `Ed`, `Man`, `E` and
  `Fix` print source on the terminal, `Type` prints files and `DocForm` asks for fields on the
  terminal.
- The sound engine (`Snd`, `Beep`), Psalmody and `GrModels`.
- `Misc/Bible.TXT` and `Misc/Tour`, with the DolDoc Bible links, `BIBLE_FILENAME` and the
  settings, tests and docs that used them.
- `src/Demo`: the programming examples moved to `Examples/` at the top of the repository. They are
  no longer part of the OS image.
- The contents of `src/Downloads`.
- Terry Davis's personal writings (Charter, Demands, Credits, AboutTempleOS and similar) and the
  old editor menu `PersonalMenu.DD`. Third-party credits are kept in
  [CREDITS.md](../CREDITS.md).

## Bugs fixed

Bugs marked **(TempleOS)** were in the original TempleOS code.

Compiler (fixed in both the in-OS compiler and terryc):

- **(TempleOS)** F64 compares weren't IEEE: `-0.0==0.0` was false, `-0.0<0.0` was true, `<` and
  `>` returned true for NaN, and `!(a<b)` was turned into `a>=b`.
- **(TempleOS)** In AOT code, a dereferenced constant address such as `*0x472(U16 *)` became
  RIP-relative, so the kernel read and wrote its own image. This broke `AcpiInit`'s EBDA lookup,
  `MsHardRst` and the warm-boot flag in `Reboot`.
- **(TempleOS)** `TEST byte` got a useless REX prefix, and `ICAndBranch` never chose a short jump.
- **(TempleOS)** `*p++=v` on a non-pointer `p` read a size from memory before the class table.
- **(TempleOS)** The compiler output contained uninitialized heap bytes, so builds weren't
  reproducible.
- **(TempleOS)** Smaller slips: assignments written as comparisons in the optimizer,
  `CmpMinTypePointed` doing nothing, `PrsArrayDims` multiplying a word of the caller's stack,
  `#ifjit` inside `#if`, a wrong default for `LexStmt2Bin`, the 16-bit SIB address-size prefix,
  `AOTGlblsResolve` reading an unset pointer, and a leftover size in `PrsGlblVarLst`'s `VarInit`.

Kernel and drivers:

- **(TempleOS)** The code heap ran over the ACPI tables at the top of RAM, corrupting the FADT and
  DSDT.
- **(TempleOS)** `BlkPoolsInit` didn't skip every hole in the E820 memory map.
- **(TempleOS)** `Kill(task,,TRUE)` broke the calling task instead of `task`.
- **(TempleOS)** `BootDVDProbe` leaked its sector buffer, and `BootDVDProbeAll` could return
  garbage when no drive matched.
- **(TempleOS)** The CMOS clock was read wrong in 12-hour mode.
- **(TempleOS)** The HPET was enabled through the LPC bridge on chipsets that don't support it.
- `BootRAM` lost the video mode.
- Tasks that died on core 0 were never freed under the Anokos terminal.
- The desktop freed message boxes and per-session state, and fixed its line spacing, before it was
  merged.

## Known limitations

- No USB hubs: USB devices must be plugged into a root port.
- Input and storage are polled: the USB, eMMC and I2C drivers don't use interrupts (no MSI/MSI-X
  yet).
- The Chromebook 3180's touchpad and eMMC drivers are tested in emulators only, not yet on the
  real machine.
- On disk, USB and UEFI boots the system runs from a RAM disk (`A:`). Changes to `A:` are lost
  when the machine is turned off.
- No Secure Boot: the UEFI loader isn't signed, so turn Secure Boot off.
- No audio and no Wi-Fi.
- No SATA (AHCI) or NVMe driver. Anokos still boots from these disks through the RAM disk, but it
  can't read or write them afterwards. IDE and SATA in IDE mode work.
- No text editor or document viewer: the old DolDoc editor was removed with the TempleOS
  graphics.
- Everything still runs in ring 0, with no memory protection.
- The ARM64 port has no compiler on ARM64 (the command line has built-in commands only), no
  storage and only one core, and it hasn't been tried on a real Raspberry Pi.

## Build and boot

You need Python 3, and QEMU (or VirtualBox on an x86-64 host) to boot it. From the repository
root:

```sh
python tools/anokos_build.py all    # compiler, kernel, build/Anokos.ISO and build/Anokos.img (no VM)
python tools/anokos_build.py run    # boot the ISO in a VM
python tools/anokos_build.py run --firmware efi --medium img   # UEFI, from a disk image
python tools/anokos_build.py arm64 && python tools/anokos_build.py run-arm64 --board rpi4
```

To boot a real PC, write `build/Anokos.img` to a whole USB drive (Rufus or balenaEtcher in "DD
image" mode on Windows, `dd` on Linux and macOS), turn Secure Boot off and pick the drive in the
boot menu. A 64-bit PC with at least 512 MB of memory is needed. At the prompt, `Ver;` prints the
version, `HwRep;` the hardware and `Desktop;` starts the desktop.

[BUILDING.md](../BUILDING.md) has the details, and the [manual](../manual/README.md) explains
how the system works.

## License

Anokos is licensed under the [GNU General Public License v2.0 only](../../LICENSE). It is derived
from TempleOS by Terry A. Davis, which he released into the public domain.
