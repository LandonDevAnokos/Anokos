# Anokos Roadmap

This roadmap lists the major milestones planned for Anokos, in the order we intend to work on
them. Each milestone builds on the ones before it, so the order follows technical dependencies
rather than size or priority alone.

Plans may change as the project grows. Discussion and proposals are welcome in GitHub issues.

Releases are named and numbered. The first, **Starved Rock 1.0.0**, finished milestone 2 (except
MSI), started milestone 4 with a desktop on the framebuffer and brought the ARM64 port to a
booting terminal on QEMU `virt` and the emulated Raspberry Pi 3 and 4. Its plan is in
[releases/starved-rock-1.0.0.md](releases/starved-rock-1.0.0.md) and its release notes in
[releases/starved-rock-1.0.0-notes.md](releases/starved-rock-1.0.0-notes.md).

| # | Milestone | Status |
| --- | --- | --- |
| 0 | [Bootable terminal](#milestone-0-bootable-terminal) | Done |
| 1 | [TerryC language rename](#milestone-1-terryc-language-rename) | Done |
| 2 | [PCI and PCI Express support](#milestone-2-pci-and-pci-express-support) | Done in 1.0.0, except MSI |
| 3 | [Ring 3 (user mode)](#milestone-3-ring-3-user-mode) | Planned |
| 4 | [GPU and graphics support](#milestone-4-gpu-and-graphics-support) | Started: 2D library and desktop on the framebuffer |
| 5 | [Multi-architecture support](#milestone-5-multi-architecture-support) | ARM64 in progress: boots to the terminal |

### After 1.0.0

These are next, alongside the milestones above. They come from the
[known limitations](releases/starved-rock-1.0.0-notes.md#known-limitations) of 1.0.0.

- Test the Dell Chromebook 3180 drivers (eMMC, touchpad) on the device, then audio and Wi-Fi.
- Networking: Wi-Fi works on the 2015 MacBook Pro (BCM43602) with WPA2 and DHCP. Next: routing
  through the gateway, DNS, TCP, and Wi-Fi interrupts instead of polling.
- Interrupt-driven USB, eMMC and I2C instead of polling (needs MSI/MSI-X), and USB hubs.
- SATA (AHCI) and NVMe drivers, so a disk boot can write back to the disk it booted from instead
  of a RAM disk.
- A text editor and document viewer for the desktop, replacing the removed DolDoc editor.

### Why this order

- **TerryC comes first** because it renames files and identifiers across the whole tree. Doing it
  before other large changes avoids merge conflicts and means new code is written with the final
  names from the start.
- **PCI/PCIe is the foundation for hardware.** Graphics cards, modern storage and USB controllers
  are all found and configured through it.
- **Ring 3 comes before graphics and porting** because it changes how programs, drivers and the
  kernel talk to each other. Settling that model early keeps later drivers and ports from being
  written twice.
- **GPU support depends on PCIe** for finding and configuring graphics hardware, and on the Ring 3
  model for how applications reach it.
- **Multi-architecture support is last** because it is the largest effort. It needs a portable
  kernel, new compiler back ends and new boot paths, and benefits from every milestone before it.

---

## Milestone 0: Bootable terminal

**Status: Done**

- [x] Boot directly into a full-screen terminal with no desktop environment
- [x] Native display resolution through VBE, with an 80x25 VGA text mode fallback
- [x] Line editing, command history and Ctrl+Alt+C to stop a command
- [x] Host build pipeline that produces a bootable ISO

---

## Milestone 1: TerryC language rename

**Status: Done**

Rename the system programming language from HolyC to **TerryC**, in honor of Terry A. Davis, and
give its files their own extensions.

**Scope**

- [x] Rename source extensions: `.HC` to `.TC` and `.HH` to `.TH` (compressed files become
      `.TC.Z` and `.TH.Z`)
- [x] Update the compiler, `#include` lookup, file loaders and default-extension handling to use
      the new names
- [x] Rename "HolyC" in the compiler, documentation, help index and error messages
- [x] Update host tools (`build_iso.py`, `anokos_build.py`) and `.gitattributes` for the new
      extensions
- [x] Decide whether `.HC`/`.HH` files are still accepted for compatibility with existing TempleOS
      programs. **Decision:** yes. `.TC`/`.TH` are the default, `.HC`/`.HH` files are still recognized
      as source, and an extensionless `#include` or `ExeFile()` falls back to `.HC` when no `.TC`
      file exists.

**Done when** the full system builds and boots with no `.HC`/`.HH` files and no user-facing
"HolyC" references.

---

## Milestone 2: PCI and PCI Express support

**Status: Done in Starved Rock 1.0.0, except MSI**

Give Anokos a proper way to discover and configure hardware. See the
[drivers manual page](manual/drivers.md).

**Scope**

- [x] Enumerate all PCI buses, devices and functions, including bridges
- [x] PCI Express configuration access through memory-mapped configuration space (ECAM), found
      through ACPI (ports 0xCF8/0xCFC as the fallback)
- [x] Read device memory and I/O ranges (BARs) and capabilities
- [ ] Message-signaled interrupts (MSI and MSI-X). The USB, eMMC and I2C drivers poll for now.
- [x] A simple driver model: drivers register for vendor/device IDs or device classes, and also
      bind to legacy and ACPI devices (`DrvrRep`)
- [x] A command to list devices, similar to `lspci` (`PciRep`), plus `HwRep` and `MachineRep`

**Done when** Anokos lists every PCI/PCIe device in a VM and on real hardware, and a driver can
claim a device and receive its interrupts.

---

## Milestone 3: Ring 3 (user mode)

TempleOS runs everything in ring 0, the CPU's most privileged mode, so any program can crash or
overwrite the whole system. This milestone adds user mode, so applications run in ring 3 and the
kernel is protected from them.

**Scope**

- [ ] Separate kernel and user memory, with per-process address spaces
- [ ] A system call interface for programs to request kernel services
- [ ] Run the terminal and user programs in ring 3, with the kernel and drivers in ring 0
- [ ] Handle faults in user programs without bringing down the system
- [ ] Keep a clear, documented boundary between kernel and user code that can carry over to other
      CPU architectures

**Done when** a misbehaving user program can crash only itself, and the system keeps running.

**Starting point:** Terry left a working ring 3 example in
[`Examples/Lectures/Ring3.TC`](../Examples/Lectures/Ring3.TC). It switches to ring 3 using the
ring-3 code and data segments that already exist in the kernel's GDT (`GDT_CS64_RING3` and
`GDT_DS_RING3` in `src/Kernel/KStart16.TC`) and each CPU's ring-3 task state segment, then
returns to ring 0 through a general protection fault handler.

---

## Milestone 4: GPU and graphics support

**Status: Started.** Starved Rock 1.0.0 removed the 16-color TempleOS graphics and added a 2D
library on the boot framebuffer (`src/Anokos/Gfx`) with a backend boundary for a GPU driver, a
window system and a desktop modeled on Xfce's xfdesktop (`Desktop;`). Since then Anokos supports
more than one desktop environment (`src/DesktopEnvironments`, chosen at build time with `--de`):
that desktop is now AnoDesk, and the default is FdeFa, a Windows 7 style desktop with glass
windows, anti-aliased fonts and JPEG wallpapers, which starts at boot. See the
[desktop manual page](manual/desktop.md). The first GPU acceleration: on the MacBook Pro 11,4,
the compositor's glass blur runs on the Intel Iris Pro's execution units (about 8x faster than
the CPU; see [GPU](manual/drivers.md#gpu)).

Move beyond the boot-time framebuffer to real graphics hardware.

**Scope**

- [ ] A graphics driver interface built on the PCIe driver model (the Gfx backend boundary is
      where it plugs in)
- [ ] Drivers for common virtual GPUs first (for example VirtIO GPU and the QEMU/Bochs display),
      then selected real hardware
- [ ] Mode setting at runtime, multiple resolutions and display detection
- [ ] Hardware-accelerated drawing where available (started: the glass blur on the Iris Pro
      5200)
- [x] A modern graphics library replacing the 16-color TempleOS graphics (`Gfx`, on the
      framebuffer for now)

**Done when** Anokos can change display modes on a supported GPU and run graphical programs
through the new graphics library.

---

## Milestone 5: Multi-architecture support

Run Anokos on more than x86-64.

| Architecture | Target hardware |
| --- | --- |
| x86-64 | PCs and virtual machines (current platform) |
| ARM64 (AArch64) | Raspberry Pi 3, 4 and 5 |
| PowerPC 64 (ppc64) | Power Mac G5 |

> **Note:** PowerBook G4 models use 32-bit PowerPC processors, not ppc64. Supporting them would
> need a separate 32-bit PowerPC port, to be decided once the ppc64 port is underway.

**Status:** the ARM64 port has started ahead of milestones 3 and 4. The ARM64 kernel boots to
the Anokos terminal on QEMU `virt` and the emulated Raspberry Pi 3 and 4, and the in-OS compiler
and terryc build the same `kernel8.img` byte for byte. Progress and the per-file plan are in
[ARM64-PORT.md](ARM64-PORT.md).

**Scope**

- [ ] Split architecture-specific code (boot, interrupts, memory management, context switching)
      from portable kernel code (ARM64: boot, memory, tasks, interrupts and the asm routines done)
- [ ] TerryC compiler back ends that generate ARM64 and ppc64 machine code (ARM64 code
      generator and assembler working; ppc64 not started)
- [ ] Boot paths for each platform: Raspberry Pi firmware and device tree, and Open Firmware on
      Power Macs (ARM64 boot image runs on QEMU virt and the emulated Pi 3 and 4)
- [ ] Drivers for each platform's essentials: display, keyboard, timer, interrupt controller and
      storage
      (ARM64: framebuffer on QEMU virt and the Pi mailbox, serial console keyboard, generic timer,
      GICv2 and the BCM2836 local interrupt controller; the Anokos terminal runs on the emulated
      Pi 3 and 4)
- [x] Cross-build support in the host tools, so all architectures can be built from one machine
      (`anokos_build.py arm64`, or terryc with `--arch arm64` without a VM)

**Done when** Anokos boots to its terminal on a Raspberry Pi and a Power Mac G5, as well as on
x86-64.
