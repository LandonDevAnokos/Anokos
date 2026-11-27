# Drivers and hardware detection

Every driver is in
[src/Drivers/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/): disks and
CD/DVD, file systems, keyboard and mouse, PCI, the framebuffer console, timers, power and the
ARM64 board drivers. At boot the kernel finds out what machine it is running on (CPU, firmware,
ACPI and SMBIOS tables, PCI devices), lists the devices, and matches each one to a driver. This
page covers the folder, the PCI code, hardware detection, the driver model, machine profiles and
power off.

## The folder

| Folder | What |
| --- | --- |
| `DrvA.TH`, `DrvC.TH`, `DrvExts.TC` | classes and constants; declarations for JIT code; early kernel declarations |
| `DrvModel.TC`, `DrvList.TC` | the driver model, and the x86 list of built-in drivers and legacy devices |
| `Bus/` | `PCI.TC` (config space, enumeration), `PCIRep.TC` (names, `PciRep`), `PCIBIOS.TC` (BIOS32) |
| `Firmware/` | `ACPI.TC`, `SMBIOS.TC`, `HwDetect.TC` (CPU, `HwDetect`, `HwRep`), `FwHooks.TC` |
| `Machines/` | machine profiles: generic PC, VirtualBox, QEMU, Dell Chromebook 3180 |
| `Storage/` | IDE/ATA and ATAPI (`DskATA.TC`, `DskATAId.TC`), CD/DVD and ISO images (`DskCDDVD.TC`), RAM disk |
| `FileSys/` | RedSea and FAT32 |
| `Input/`, `Video/`, `Timer/`, `Power/` | PS/2 keyboard and mouse; VBE and VGA text console; PIT, HPET, CMOS clock; power off and reboot |
| `Arm64/` | PL011 UART, GICv2 and BCM2836 interrupt controllers, PL031 clock, ramfb and mailbox framebuffer, the board table, serial keyboard, storage stand-ins |

The generic layers stay in `src/Kernel`: block devices, drives and the file API
(`Kernel/BlkDev`, see [Block devices and file systems](filesystem.md)), the KeyDev chain and
messages ([Input and output](io.md)), interrupts, tasks and memory. The file systems count as
drivers because each is one implementation behind the file layer, chosen per drive, like ATA is
behind the block layer; new ones (ISO 9660, exFAT) will go next to them.

TerryC compiles in one pass, so most driver files are still included where the kernel first
needs them in
[Kernel.PRJ](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/Kernel.PRJ), with
absolute paths: `Video/Display` right after `KDefine`, the input drivers through
`Kernel/SerialDev/MakeSerialDev.TC`, `Bus/PCI` before the block layer, storage and file systems
through `Kernel/BlkDev/MakeBlkDev.TC`. The rest comes in through
[MakeDrivers.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/MakeDrivers.TC)
after the block layer. `src/Drivers/README.md` has the full table and a how-to.

## At boot

```
KMain
  ...IntInit1, RLf_RAW
  HwDetect       CPU (CPUID), RAM, ACPI tables, SMBIOS, PCI enumeration, machine profile
  TimersInit     PIT, HPET (enabled through the LPC bridge only when ACPI lists no HPET)
  IntsInit, IntInit2, TimeCal
  DrvrsInit      register drivers, add PCI/legacy/ACPI devices, bind them
                 prints "Devices: 16 found, 11 with drivers, machine: VirtualBox"
  BlkDevsInitAll mount drives (ATA, ATAPI)
  ...KbdInit, MsHardDrvrInstall, Load("Compiler"), StartOS
```

The drivers that existed before the driver model are started by the same boot code as before
(`SysGrInit`, `TimersInit`, `BlkDevsInitAll`, `KbdInit`). They are registered with
`DRVRF_BOOT`, and binding records which driver serves which device without changing what happens.

## PCI and PCI Express

[PCI.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Bus/PCI.TC) reaches
config space in one of two ways, recorded in `pci.mech`:

- **ECAM** (`PCIM_ECAM`): memory-mapped config space, 4 KiB per function, from the ACPI MCFG
  table (segment 0). It's used when the whole range is below 4 GiB, through the uncached alias
  (`dev.uncached_alias`, see [Memory](memory.md#the-uncached-alias)).
- **Ports 0xCF8/0xCFC** (`PCIM_CF8`), configuration mechanism 1, otherwise.

`PCIReadU8`, `PCIReadU16`, `PCIReadU32`, `PCIWriteU8`, `PCIWriteU16` and `PCIWriteU32` keep the
names and arguments they had in TempleOS, but TempleOS called the BIOS32 PCI services for each
access: a far call that switched the CPU back to 32-bit mode with paging off. That only works
with a legacy BIOS. The BIOS32 code (`PCIBIOS.TC`) is still there because `KStart32` looks for
the service directory, but nothing uses it for config space now.

`PciInit` (called by `HwDetect`) scans bus 0, or buses 0-7 when device 0:0 has several host
bridge functions, and recursively every bus behind a PCI-to-PCI bridge (`sec_bus`). For each
function it adds a `CPCIDev` to `dev.pci_head`, sorted by bus, device and function:

| Field | What |
| --- | --- |
| `vendor`, `dev_id`, `sub_vendor`, `sub_dev_id`, `rev` | ids |
| `base_code`, `sub_code`, `prog_if` | class code |
| `bar[6]`, `bar_size[6]`, `bar_type[6]` | BARs: `PCIBT_IO`, `PCIBT_MEM32`, `PCIBT_MEM64` (uses two slots), `PCIBT_MEM1M`, plus `PCIBTF_PREFETCH` |
| `int_line`, `int_pin` | legacy IRQ (pin 1 is INTA) |
| `cap_msi`, `cap_msix`, `cap_pcie`, `cap_pm` | capability offsets, 0 if absent |
| `sec_bus`, `sub_bus`, `parent` | bridges, and the bridge a function is behind |
| `hw_dev` | its `CHwDev` in the driver model |

BAR sizes are found the standard way: with I/O and memory decoding turned off in the command
register (and interrupts off), write all ones, read back, restore. Nothing else touches PCI
devices at that point of boot.

`PCIClassFind(class_code,n)` searches this list now. `PciDevFind(vendor,dev_id,n)` and
`PciAddrFind(addr)` (the function whose memory BAR holds an address) are new.

`PciRep;` prints every function: location, ids, class code and name, the driver bound to it,
vendor and device names, BARs, IRQ and capabilities. Names come from a short built-in vendor
list (`PciVendorName`) and `::/Misc/PCIDevices.DD`, read the first time `PciRep` runs
(`PciNamesLoad`). `PCIRep`, TempleOS's name, still works.

```
00:01.1 8086:7111 01018A IDE controller [ata]
        Intel 82371AB/EB/MB PIIX4 IDE
        BAR4 I/O 0xD000 16
        no IRQ
00:02.0 80EE:BEEF 030000 VGA controller [vbe-fb]
        VirtualBox VirtualBox Graphics Adapter
        BAR0 mem32 0xE0000000 64M pf
        IRQ 10 (INTA)
```

There is no MSI delivery yet: the capability offsets are recorded for the drivers that will
need them (xHCI, NVMe).

## Hardware detection

`HwDetect` in
[HwDetect.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/HwDetect.TC)
fills `hw_info` (`CHwInfo`), `acpi`, `smbios` and `pci`. `HwRep;` prints it all.

- **CPU**: `CPUID` leaf 0 (vendor), 1 (family, model, stepping with the extended fields), and
  0x80000002-4 (the name string).
- **Firmware**: `hw_info.fw_type` is `FW_BIOS` or `FW_UEFI`. The boot path reports it through
  three labels in
  [FwHooks.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/FwHooks.TC):
  `SYS_FW_TYPE`, `SYS_ACPI_RSDP` and `SYS_SMBIOS_EP` (`sys_fw_type`, `sys_acpi_rsdp`,
  `sys_smbios_ep` in TerryC). A legacy BIOS boot leaves them 0 and the tables are found by
  scanning. The UEFI loader (stage 4) sets them from the UEFI system table.
- **ACPI**
  ([ACPI.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/ACPI.TC)):
  the RSDP is searched for in the first KiB of the EBDA, then in 0xE0000-0xFFFFF (16-byte steps,
  checksum checked). The XSDT is used when the RSDP is revision 2 or later, else the RSDT. Every
  table goes in `acpi.tbls`; `AcpiTblFind("SSDT",n)` finds them. A wrong checksum is reported
  but doesn't stop a table being used (Linux does the same). Parsed: the FADT (PM1a/PM1b event
  and control blocks, SMI command port, reset register, `IAPC_BOOT_ARCH` flags, the DSDT), the
  MADT (local APIC address, enabled CPUs, I/O APICs), MCFG (ECAM) and HPET.
- **\_S5**: there's no AML interpreter. `AcpiS5Find` scans the DSDT (then the SSDTs) for the
  bytes of `Name(_S5_, Package(){a, b, ...})` and takes the first two integers as the sleep
  types for PM1a and PM1b.
- **SMBIOS**
  ([SMBIOS.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/SMBIOS.TC)):
  the `_SM3_` (64-bit) or `_SM_` entry point in 0xF0000-0xFFFFF. From the structures: BIOS vendor,
  version and date (type 0), system manufacturer, product, version and family (type 1), board
  (type 2), chassis type (type 3), and the installed memory from the memory devices (type 17).
- **RAM**: `BIOSTotalMem`, from the E820 map.
- **8042**: from the FADT's `IAPC_BOOT_ARCH` when the firmware fills it in, else by reading port
  0x64.

In VirtualBox:

```
Machine  innotek GmbH VirtualBox 1.2
         profile: VirtualBox
Board    Oracle Corporation VirtualBox 1.2
Firmware BIOS: innotek GmbH VirtualBox 12/01/2006
         SMBIOS 2.5, 10 structures at 0xE1000
CPU      AMD Ryzen 7 5800X3D 8-Core Processor
         AuthenticAMD family 25 model 33 stepping 2, TSC 3462 MHz
         2 cores running, 2 in the ACPI MADT
RAM      2048 MiB usable
PCI      7 functions on 1 buses, config through ports 0xCF8/0xCFC
ACPI     rev 2, OEM "VBOX  ", RSDP at 0xE0000, 3 tables: FACP APIC SSDT
  FADT   rev 4, SCI IRQ 9, PM1a ctl I/O 0x4004, \_S5 type 5/5
         reset I/O 0x4050=0x10, boot flags 0x3 (8042)
  MADT   local APIC 0xFEE00000, 2 CPUs, 1 I/O APICs (first at 0xFEC00000)
```

## The driver model

[DrvModel.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/DrvModel.TC) keeps
two lists in `drvrs`:

- **Devices** (`CHwDev`): what the kernel found. `bus` says where (`HWB_PCI`, `HWB_LEGACY`,
  `HWB_ACPI`, `HWB_PLATFORM`), `id` is a PNP/ACPI-style id for non-PCI devices (`"PNP0303"` for a
  PS/2 keyboard), `pci` points at the `CPCIDev`, and `io_base`, `io_base2`, `mmio_base`, `irq`
  hold its resources. `drvr` is the driver serving it, `state` is `HWS_FOUND`, `HWS_BOUND` or
  `HWS_FAILED`.
- **Drivers** (`CDrvr`): a name, a type (`DRVT_STORAGE`, `DRVT_INPUT`, ...), up to eight matches,
  an optional `probe` and `init`, a priority and flags.

```c
CDrvr *DrvrNew(U8 *name,U8 *desc,I64 type,Bool (*fp_init)(CHwDev *hd),
	I64 flags=0,I64 prio=0);
U0 DrvrMatchAdd(CDrvr *d,I64 kind,I64 val=0,I64 mask=0,U8 *id=NULL);
CHwDev *HwDevAdd(U8 *name,I64 bus,U8 *id=NULL,CHwDev *parent=NULL);
I64 DrvrsBind();
```

| Match kind | Matches when |
| --- | --- |
| `DMK_PCI_CLASS` | the class code (class, subclass and prog_if as `0xCCSSPP`) and `val` agree in the bits set in `mask` |
| `DMK_PCI_ID` | vendor and device as `0xVVVVDDDD` and `val` agree in the bits set in `mask` |
| `DMK_HWID` | the device's `id` equals the match's `id` (ignoring case) |
| `DMK_NONE` | never: file systems and the RAM disk are listed but serve no device |

`DrvrsBind` goes through the devices without a driver and tries the drivers, highest `prio` first,
then in registration order. The first whose match fits and whose `probe` (if any) returns `TRUE`
is bound, and its `init` (if any) runs; if `init` returns `FALSE` or throws, the device is marked
`HWS_FAILED` and the next driver is tried. `DrvrsBind` can run again: a driver compiled later
(JIT) registers itself and calls it to pick up devices nobody served.

`DrvrsInit` on x86
([DrvList.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/DrvList.TC))
registers the built-in drivers, adds one device per PCI function and the legacy and ACPI devices,
then binds:

| Driver | Serves |
| --- | --- |
| `pci-host`, `pci-bridge`, `isa-bridge` | PCI classes 0600, 0604/0609, 0601 |
| `ata` | PCI IDE controllers (class 0101), and legacy channels 0x1F0/0x170 (`PNP0600`) when there is no PCI IDE controller |
| `ps2-kbd`, `ps2-mouse` | `PNP0303`, `PNP0F13`, added when there is an 8042 |
| `vbe-fb`, `vga-text` | the display controller (class 03) whose BAR holds the VBE framebuffer, or VGA text mode |
| `pit`, `hpet`, `cmos-rtc` | `PNP0100`, `PNP0103`, `PNP0B00` |
| `pic-8259`, `lapic` | `PNP0000`, the local APIC |
| `acpi-pm` | `ACPI-PM`, added when there is a FADT |
| `redsea`, `fat32`, `ram-disk` | no device (`DMK_NONE`) |

Devices without a driver are listed too (the network card, serial ports, the I/O APIC), so
`DrvrRep;` shows what is missing:

```
Devices: 16 found, 11 with a driver
Num Where            Id       Device                       Driver
  2 PCI 00:01.1      -        IDE controller               ata
  3 PCI 00:02.0      -        VGA controller               vbe-fb
  4 PCI 00:03.0      -        Ethernet controller          -
 10 Legacy 0x60      PNP0303  PS/2 keyboard port           ps2-kbd
 15 ACPI 0x4004      ACPI-PM  ACPI power management        acpi-pm
```

How to add a driver is in `src/Drivers/README.md`.

## Machine profiles

A profile
([Machines/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Machines/)) names a
machine by its SMBIOS manufacturer, product and board, and lists the devices it has (`CMachNeed`:
how to find each, by PCI class or id or by id string, and which driver it needs). `HwDetect`
picks the first matching profile, highest `prio` first, and runs its `quirks` function. Every
machine's devices are matched to drivers the same way; the profile only says what to expect.
Unknown machines get the generic PC profile.

| Profile | Matches |
| --- | --- |
| Dell Chromebook 3180 | manufacturer `GOOGLE`, product `Kefka` (MrChromebox UEFI firmware) |
| VirtualBox | `innotek GmbH` or `Oracle Corporation`, `VirtualBox` |
| QEMU | manufacturer `QEMU` |
| Generic PC | anything |

`MachineRep;` prints the profile for this machine with what was found and which driver serves
it; `MachineLst;` lists the profiles; `MachineRep(MachineFind("Dell Chromebook 3180"));` shows
another one. The Chromebook 3180 profile lists what stage 5 has to write: SDHCI for the eMMC
(PCI 8086:2294) and SD slot, xHCI (8086:22B5), the keyboard through the 8042 of the Chrome EC,
the LPSS I2C controllers (8086:22C1-22C7) and the I2C HID touchpad, the GOP framebuffer and
ACPI power. coreboot can put the LPSS and eMMC controllers in ACPI mode, which hides them from
PCI; the profile also lists their ACPI ids (`808622C1`, `80860F14`), which need the ACPI
namespace, not there yet. What the real machine reports should be checked with `PciRep;` and
`HwRep;`.

## Power off and reboot

[Power.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Power/Power.TC):

- `PowerOff;` halts the other cores, switches the chipset to ACPI mode if needed (`AcpiEnable`:
  `ACPI_ENABLE` to the SMI command port, then waits for `SCI_EN`), and writes the \_S5 sleep
  type with `SLP_EN` to PM1b and PM1a control (bits 10-12 and 13). HW-reduced ACPI uses the
  sleep control register instead. If that returns, it tries the power-off ports of QEMU (0x604),
  Bochs (0xB004) and VirtualBox (0x4004), then halts.
- `Reboot;` halts the other cores, then tries the FADT reset register (I/O, memory or PCI config
  space), port 0xCF9 (full reset), the 8042 reset line, port 0x92, and finally a triple fault (an
  empty IDT and `INT3`). Ctrl+Alt+Del calls it too.

Both work in VirtualBox; there the reset register (I/O 0x4050) does the reboot.

## On ARM64

The driver model is shared.
[Arm64/Platform.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Arm64/Platform.TC)
registers drivers for the board's devices (PL011, GICv2, BCM2836 interrupt controller, the
generic timer, PL031, ramfb, the VideoCore mailbox, PSCI, the BCM watchdog), adds the devices
`arm_board` lists, with device tree "compatible" strings as ids, and binds them. `KMainArm64B`
calls `DrvrsInit` after the keyboard, and the serial shell has a `DrvrRep` command. There is no
PCI, ACPI or SMBIOS code on ARM64 yet: QEMU `virt` has PCIe through ECAM, found from the device
tree, which is future work. See [The ARM64 port](arm64.md).
