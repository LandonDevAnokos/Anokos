# Starved Rock 1.0.0: release plan

Anokos's first major update. This file is the working plan; the user-facing release notes are in
[starved-rock-1.0.0-notes.md](starved-rock-1.0.0-notes.md). Work happens on the `release/starved-rock-1.0.0` branch.

## Goals

1. Build Anokos without running Anokos: a portable TerryC compiler for Windows, Linux and macOS,
   and bootable USB/disk images as well as the ISO.
2. Drivers in one place: a top-level `src/Drivers/` folder for every driver, current and future.
3. Boot on legacy BIOS and UEFI, from disc, disk or USB; detect the hardware and load the right
   drivers for it.
4. First fully supported device: the Dell Chromebook 3180 (Intel Celeron N3060, 4 GB DDR3,
   32 GB eMMC).
5. A first desktop environment, written in TerryC and modeled on Xfce's xfdesktop.
6. Remove TempleOS's CPU-drawn 2D/3D graphics and its sound engine, to be replaced by GPU and
   onboard-audio drivers.
7. Remove `Misc/Bible.TXT` and `Misc/Tour`, and everything that needs them.
8. Move the programming demos from `src/Demo` to a top-level `Examples/` folder, kept in the
   repository but no longer part of the OS.
9. Empty `src/Downloads`.
10. Call the OS "Anokos" everywhere inside it, documentation and website updated, an update
    history page on the website, and bugs fixed as they're found (including TempleOS's own).

## Decisions

- **Portable compiler:** the existing TerryC compiler is ported to Python (`tools/terryc/`), so it
  runs anywhere Python 3 does, with no other toolchain. It must produce the same binaries as the
  compiler inside Anokos, byte for byte, which is how it's checked. TerryC that the kernel build runs
  at compile time (`#exe` blocks) runs in an interpreter inside the port. This replaces the
  "compile only inside Anokos" rule in AGENTS.md; the in-OS compiler stays and can still build
  everything.
- **Desktop:** written fresh in TerryC on a new 2D graphics library, following xfdesktop's design
  (wallpaper, desktop icons, right-click menu, window list) and using its source as the reference.
  xfdesktop is GPL-2.0-or-later, which can be used under Anokos's GPL-2.0-only.
- **Chromebook 3180 in 1.0.0:** UEFI boot, display, keyboard, touchpad, eMMC, USB keyboards and
  drives, power off and reboot. Audio and Wi-Fi come in later updates. The Chromebook needs
  MrChromebox's UEFI firmware to boot anything other than ChromeOS; the maintainer tests on the
  device.
- **TempleOS name:** Terry Davis's personal writings (Charter, Demands, Credits, AboutTempleOS and
  similar) are removed from the OS rather than reworded. Everywhere else in `src/`, "TempleOS"
  becomes "Anokos". The README and LICENSE keep their credit to Terry Davis and TempleOS, and the
  `TempleOS/` reference ISO stays unmodified.

## Stages

Stages run in this order because each needs the one before. Stages on the same line can run at
the same time.

| Stage | Work | Depends on |
| --- | --- | --- |
| 0 | Cleanup: Bible and Tour, `Demo` to `Examples`, `Downloads`, TempleOS name, personal docs | none |
| 1 | Portable TerryC compiler in Python (x86-64, then ARM64), verified against the in-OS compiler | none |
| 2 | Remove TempleOS graphics and sound, keeping the DolDoc data model the compiler needs | 0 |
| 3 | `src/Drivers/`, PCI/PCIe enumeration, hardware detection, driver matching | 0, 2 |
| 4 | Boot images: hybrid ISO/USB/disk image, UEFI loader (GOP framebuffer, memory map), BIOS and UEFI from disc, disk and USB | 1, 3 |
| 5 | Dell Chromebook 3180 drivers: eMMC (SDHCI), USB (xHCI), keyboard, I2C touchpad, power | 3, 4 |
| 6 | 2D graphics library, window system and the Anokos desktop | 2, 3 |
| 7 | Documentation, website (new features, update history page), version "Starved Rock 1.0.0", release notes | all |

### Stage 0: cleanup

- Delete `src/Misc/Bible.TXT` and `src/Misc/Tour/`, and remove what needs them: the DolDoc `BF:`
  Bible links, `BIBLE_FILENAME`, autocomplete settings that mention the Bible, tests and docs.
- Copy `src/Demo/` to `Examples/` at the repository root, then remove `src/Demo/` and fix or remove
  everything in the OS that points into it (demo index, test suite, documentation links).
- Empty `src/Downloads/`.
- Remove Terry Davis's personal writings; rename TempleOS to Anokos in the rest of `src/`.

### Stage 1: portable TerryC compiler

- `tools/terryc/`: lexer and preprocessor (DolDoc-aware), parser, intermediate code, optimizer
  passes, x86-64 code generator and assembler, AOT `.BIN` writer, `#exe` interpreter.
- Check: `Compiler.PRJ` and `Kernel.PRJ` compile to the same bytes as the checked-in binaries
  (except the compile timestamp).
- Then the ARM64 back end and assembler, checked against `KernelArm64.PRJ` built in Anokos.
- `anokos_build.py` uses it by default; the VM build stays available.

### Stage 2: remove TempleOS graphics and sound

- Remove `src/Anokos/Gr` (2D/3D drawing, sprites), the window manager and controls that draw
  through it, the sound engine (`ASnd`, `Snd`/`Beep`) and the Psalmody music app.
- Keep the DolDoc document model: the compiler reads source files through it and help files use
  it. Its on-screen editor and renderer depend on the removed graphics and go with them.
- The terminal draws on the framebuffer by itself and is unaffected. Without a VBE framebuffer it
  now runs in 80x25 VGA text mode, replacing TempleOS's 640x480 desktop fallback.
- Without the editor, `Ed`, `Man`, `E` and `Fix` print the source at their target, `Type` prints
  files and `DocForm` asks for fields on the terminal.
- Left for stage 6 (desktop): a mouse pointer, a text editor, a document viewer with clickable
  links, autocomplete in the terminal, and a driver for `ODEsUpdate` (the window manager called it
  every frame).

### Stage 3: drivers and hardware detection

- `src/Drivers/` holds every driver: disks (ATA, ATAPI), file systems, keyboard and mouse, PCI,
  display (VBE), timers, the ARM64 board drivers, and new ones.
- PCI/PCIe enumeration (ECAM from ACPI, legacy fallback), device classes, BARs.
- Hardware detection: CPU, firmware (BIOS or UEFI), SMBIOS/DMI for the machine model, and the
  PCI device list. A driver registry matches drivers to devices; a machine profile lists what a
  known device (the Chromebook 3180 first) needs.

### Stage 4: boot images

- `build_iso.py` grows into an image builder: the ISO, plus a raw disk image for USB drives and
  hard disks.
- UEFI: a loader written in TerryC, built as a PE32+ EFI application, that gets the GOP framebuffer
  and memory map and starts the kernel in 64-bit mode. Legacy BIOS keeps the current path.
- One image boots both ways where possible. Tested in VirtualBox (BIOS and EFI) and QEMU (SeaBIOS
  and OVMF).

### Stage 5: Dell Chromebook 3180

- eMMC through the SDHCI controller, USB through xHCI (keyboards and mass storage), the built-in
  keyboard (i8042 through the embedded controller), the touchpad (I2C HID), reboot and power off.
- Display: the UEFI GOP framebuffer at the panel's native size.
- Tested in emulators where possible (QEMU `sdhci-pci`, `qemu-xhci`); final testing on the device.

### Stage 6: desktop

- A 2D library on the framebuffer (rectangles, images, fonts, clipping), written so a GPU driver
  can take it over later.
- A small window system, then the Anokos desktop: wallpaper, desktop icons for files and apps,
  the right-click menu, a window list, following xfdesktop.

### Stage 7: release

- Version string "Starved Rock 1.0.0" in the kernel banner and `Ver`.
- Manual pages for each new part, README, BUILDING, AGENTS, ROADMAP and ARM64 updated.
- Website: the new features, and an update history page listing each release.
- Release notes (this file), then a `v1.0.0` tag when the maintainer approves.

## Status

| Stage | State |
| --- | --- |
| 0 | Done: Bible and Tour removed, `src/Demo` moved to `Examples/`, `Downloads` emptied, Terry's personal writings removed (third-party credits kept in `CREDITS.md`), TempleOS renamed to Anokos in `src/` |
| 1 | x86-64 done: `tools/terryc/` builds the compiler and kernel with every function, patch table entry and MAP identical to the in-OS build (only bytes the in-OS compiler leaves uninitialized differ). ARM64 done: `selfcheck` reports `kernel8.img` identical between terryc and the in-OS compiler. Fixed: F64 compares were not IEEE (-0.0, NaN). |
| 2 | Done: `src/Anokos/Gr`, the window manager, GUI, DolDoc editor and renderer, sound engine, `Psalmody` and `GrModels` removed; kernel sound, 640x480 VGA mode and graphics types removed; the terminal runs in 80x25 VGA text mode without VBE; DolDoc data model kept |
| 3 | Done: `src/Drivers` (storage, file systems, input, PCI, video, timers, power, ARM64 board drivers, moved byte-for-byte); PCI/PCIe enumeration through ECAM or ports 0xCF8/0xCFC with BARs and capabilities (`PciRep`); CPU, ACPI, SMBIOS and firmware detection (`HwRep`); a driver registry that binds drivers to PCI, legacy and ACPI devices (`DrvrRep`); machine profiles for a generic PC, VirtualBox, QEMU and the Chromebook 3180 (`MachineRep`); ACPI power off and reset (`PowerOff`, `Reboot`). Fixed: the code heap overwrote the ACPI tables, `Kill(task,,TRUE)` broke the caller, CMOS 12-hour clocks, HPET enable on non-ICH chipsets, BootDVDProbe leak |
| 4 | Done: one hybrid image (`build/Anokos.ISO` = `build/Anokos.img`, `anokos_build.py image`) boots BIOS and UEFI from CD, hard disk and USB; BIOS disk loader (`src/Boot/BootDisk.TC`, MBR + stage 2) and UEFI loader (`src/Boot/BootEFI.TC`, TerryC, PE32+ by `tools/mkefi.py`: GOP framebuffer, memory map to E820, ACPI/SMBIOS from the configuration table); disk and UEFI boots load the system into a RAM disk mounted as `A:`, so no driver for the boot device is needed; UEFI kernel entry `CORE0_64BIT_INIT`; tested in VirtualBox (BIOS, EFI) and QEMU (SeaBIOS, OVMF) on IDE, SATA and USB. Fixed: `BlkPoolsInit` skipped E820 holes only partly, `BootRAM` lost the VBE mode, `Reboot` wrote the warm-boot flag into the kernel |
| 5 | Done (merged; real-hardware test pending): xHCI USB (keyboards, mice and tablets, drives with BOT/SCSI), SDHCI with eMMC and SD (GPT, read-only until `MmcWriteAllow`), an ACPI namespace reader (`AcpiDevRep`; ACPI-mode devices in the driver model), DesignWare I2C and I2C touchpads (HID over I2C, Elan), the Chromebook key layer, `BDT_DRVR` block devices; all polled. Tested in QEMU (USB, eMMC, SD, UEFI from USB) and VirtualBox (USB 3 without the Extension Pack); I2C, touchpad and the real eMMC need the device (`docs/manual/chromebook-3180.md`) |
| 6 | Done (merged): Gfx 2D library with a backend boundary (`src/Anokos/Gfx`), window system (`src/Anokos/Wnd`), xfdesktop-style desktop with Terminal and Files apps (`src/Anokos/Desktop`), started with `Desktop;`. See `docs/manual/desktop.md`. |
| 7 | Done, released 2026-11-29 as `v1.0.0`: version `Anokos Starved Rock 1.0.0` (`OS_RELEASE_NAME`/`OS_RELEASE` in KernelA.TH, `sys_os_version` 1.000, new x86 `Ver`), README/BUILDING/AGENTS/ROADMAP/ARM64 and the manual updated, help documents in `src/Doc` rewritten in third person, release notes in [starved-rock-1.0.0-notes.md](starved-rock-1.0.0-notes.md). Left: the release date on the website and the `v1.0.0` tag |

## Testing notes

- QEMU runs on Windows hosts too: `tools/qemu_util.py` uses localhost TCP sockets where Python
  has no Unix-domain sockets.
- ARM64 boots (`@@ARM64 BOOT OK`, `Ver` works) on QEMU `virt`, `rpi3` and `rpi4`.
