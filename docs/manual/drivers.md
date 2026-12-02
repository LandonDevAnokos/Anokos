# Drivers and hardware detection

Every driver is in
[src/Drivers/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/): disks and
CD/DVD, file systems, keyboard and mouse, PCI, the framebuffer console, timers, power and the
ARM64 board drivers, and since Starved Rock 1.0.0 USB (xHCI), SD and eMMC (SDHCI), I2C and
touchpads, and an ACPI namespace reader. At boot the kernel finds out what machine it is running
on (CPU, firmware, ACPI and SMBIOS tables, PCI devices, ACPI devices), lists the devices, and
matches each one to a driver. This page covers the folder, the PCI code, hardware detection, the
driver model, ACPI devices, USB, SD and eMMC, I2C, machine profiles and power off. The Dell
Chromebook 3180, which most of the new drivers are for, has [its own page](chromebook-3180.md).

## The folder

| Folder | What |
| --- | --- |
| `DrvA.TH`, `DrvC.TH`, `DrvExts.TC` | classes and constants; declarations for JIT code; early kernel declarations |
| `DrvModel.TC`, `DrvList.TC`, `DrvLog.TC` | the driver model; the x86 list of built-in drivers, legacy devices and late start; the driver log |
| `Bus/` | `PCI.TC` (config space, enumeration), `PCIRep.TC` (names, `PciRep`), `PCIBIOS.TC` (BIOS32), `I2cDw.TC` (DesignWare I2C) |
| `Firmware/` | `ACPI.TC`, `Aml.TC` (ACPI namespace, `AcpiDevRep`), `SMBIOS.TC`, `HwDetect.TC` (CPU, `HwDetect`, `HwRep`), `FwHooks.TC` |
| `Machines/` | machine profiles: generic PC, VirtualBox, QEMU, Dell Chromebook 3180 |
| `Storage/` | IDE/ATA and ATAPI (`DskATA.TC`, `DskATAId.TC`), CD/DVD and ISO images (`DskCDDVD.TC`), RAM disk, disks served by drivers and partition tables (`DskDrvr.TC`), SD and eMMC (`Sdhci.TC`) |
| `Usb/` | `Xhci.TC` (host controller), `UsbCore.TC` (devices, the USB task, `UsbRep`), `UsbHid.TC`, `UsbMsc.TC`, `UsbNet.TC` (Ethernet adapters) |
| `Net/` | `Net.TC` (the network stack), `Dhcp.TC`, `BrcmFmac.TC` (BCM43602 Wi-Fi); see [Networking](networking.md) |
| `FileSys/` | RedSea and FAT32 |
| `Input/` | PS/2 keyboard and mouse; `Hid.TC` (HID reports to scan codes and pointer motion); `I2cHid.TC` (I2C touchpads) |
| `Video/`, `Timer/`, `Power/` | VBE and VGA text console; PIT, HPET, CMOS clock; power off and reboot, the Mac battery (Apple SMC) |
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
  ...KbdInit, MsHardDrvrInstall
  DrvrsLateInit  eMMC/SD drives, the USB task (waits up to 5 s for the first scan),
                 binding again, the touchpad task
  Load("Compiler"), StartOS
```

`DrvrsLateInit` is for drivers that need what isn't there during `DrvrsInit`: the block device
table (USB and eMMC drives), the keyboard FIFOs (USB keyboards) and tasks.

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
list (`PciVendorName`) and `::/Home/Misc/PCIDevices.DD`, read the first time `PciRep` runs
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

There is no MSI delivery yet: the capability offsets are recorded for drivers that will need
them. The xHCI driver doesn't; it polls.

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
| `brcmfmac` | the BCM43602 Wi-Fi chip, PCI `14E4:43BA`; the firmware is loaded later, by `WifiUp` |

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

## ACPI devices

[Firmware/Aml.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/Aml.TC)
reads the ACPI namespace. Under coreboot, Braswell's I2C and eMMC controllers can be hidden from
PCI and described only there.

- `AmlLoad` walks the DSDT and every SSDT and records the named objects: scopes, devices,
  `Name`s, methods (with their argument counts), operation regions and the fields in them. It
  skips any term it doesn't need by knowing every opcode's operands; method invocations in
  expressions use the argument counts. `If` and `Else` bodies at the top level are both walked.
- `AmlEval(path,&val)` evaluates a `Name` or runs a method with a small interpreter: `Name`,
  `CreateDWordField` and friends, `Store`, `If`/`Else`/`While`, `Return`, arithmetic, logic,
  `Index`, `SizeOf`, `CondRefOf`, method calls, and reads of `SystemMemory` and `PCI_Config`
  fields. That is what firmware uses for `_STA`, `_CRS` (a buffer patched from a global NVS
  area or PCI config space) and `_DSM`. It never writes hardware: stores into region fields are
  dropped, and `SystemIO`, `EmbeddedControl` and `IndexField` reads give 0 and count as
  problems. A method that changes a global buffer changes a copy.
- `AcpiDevsAdd`, from `DrvrsInit`, evaluates each `Device`'s `_HID`, `_CID`, `_UID`, `_ADR`,
  `_STA` and `_CRS`. `_CRS` gives memory ranges (Memory32Fixed, Memory32, DWord and QWord
  address spaces), I/O ports, IRQs (IRQ and extended interrupt descriptors), the I2C connection
  (I2cSerialBusV2: address, speed, the controller's path) and the GPIO interrupt. Each present
  device with a `_HID` becomes a `CHwDev` (`HWB_ACPI`, `id` = `_HID`, `cid` = `_CID`, `acpi` =
  its `CAcpiDev`), unless a legacy device already has that id; `DMK_HWID` matches `_CID` too. A
  device with only `_ADR` under the PCI root is linked to its PCI function's `CHwDev`.
- `AcpiDevRep;` lists the devices with a `_HID`, `AcpiDevRep(TRUE);` all of them, with the
  number of parse and evaluation problems.

Tested on the tables of QEMU (i440FX and Q35, SeaBIOS and OVMF) and VirtualBox: the PCI link
devices' `_CRS` methods, which read PCI config space, evaluate to their IRQs.

## Disks served by drivers

USB drives and the eMMC aren't IDE disks, so the block layer has a type for disks a driver
serves: `BDT_DRVR`, whose `CBlkDev` carries the driver's `drvr_rblks`/`drvr_wblks` functions and
`drvr_data` (see [Block devices and file systems](filesystem.md)).
[Storage/DskDrvr.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Storage/DskDrvr.TC):

- `DskDrvrAdd(blk_cnt,&read,&write,data,model,serial,flags)` makes the `CBlkDev` (the model and
  serial show in `DrvRep`).
- `DskDrvrMount(bd)` reads the partition table: GPT (behind a protective MBR), MBR primary
  partitions, or a file system on the whole device. Each partition whose first block is RedSea or
  FAT32 gets the next free letter from `C:` to `L:`; others are only listed.
- `DskPrtRep(bd)` prints the table with GPT type names (ChromeOS kernel and root, EFI system,
  basic data...). `DskDrvrDel(bd)` drops the drives when a device goes away. `DskDrvrRep;`
  lists the disks.

## USB

[Usb/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Usb/) is a USB 3 stack
for xHCI controllers (PCI class `0C0330`; Braswell's is 8086:22B5), written from the xHCI 1.2
specification.

- `Xhci.TC` takes the controller from the firmware (USB legacy support capability), resets it and
  runs one command ring, one event ring and a transfer ring per endpoint, each a 4 KiB page of 256
  TRBs closed by a link TRB. There are no interrupts: the event ring is polled by the USB task and
  by any task waiting for its own transfer (the ring is locked, so they take turns). DMA memory
  comes from the code heap, below 2 GiB. Registers above 4 GiB (UEFI may put 64-bit BARs there)
  are mapped by `HwMmioPtr`.
- `UsbCore.TC` finds devices on the root ports (reset, Enable Slot, Address Device), reads the
  descriptors and strings, sets the configuration, sets up the endpoints of the interfaces it has
  a driver for, and handles unplugging. The **USB task** polls every controller, the ports and
  the HID devices every 4 ms. Hubs aren't supported yet.
- `UsbHid.TC`: keyboards use the boot protocol. Each report becomes PS/2 set 1 scan codes put in
  `kbd.fifo2`, the same path as the PS/2 keyboard (see [Input and output](io.md)), with key
  repeat done by the task and the lock lights set from the lock keys. Mice, tablets and
  touchpads use the report protocol and the report descriptor parser in `Input/Hid.TC`; their
  motion goes to `ms_hard` as the PS/2 mouse's does.
- `UsbMsc.TC`: mass storage with the bulk-only transport and SCSI (INQUIRY, TEST UNIT READY,
  REQUEST SENSE, READ CAPACITY 10 and 16, READ 10, WRITE 10), with stall and reset recovery.
  Each unit with 512-byte blocks becomes a `BDT_DRVR` disk.
- `UsbRep;` shows the controllers, devices, interfaces and drivers; `UsbRep(TRUE);` adds each
  port's status register.

Tested in QEMU (`qemu-xhci` with `usb-kbd`, `usb-mouse`, `usb-tablet`, `usb-storage`, also as the
UEFI boot drive) and in VirtualBox 7.0 (the USB 3 controller works without the Extension Pack;
`--usbxhci on --keyboard usb --mouse usb` and a disk on a USB storage controller).

## SD cards and eMMC

[Storage/Sdhci.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Storage/Sdhci.TC)
drives SD host controllers (SDHCI 3.0; PCI class `0805`, or ACPI `80860F14`, `80860F16`,
`PNP0D40`). For Braswell's ACPI mode it first puts the controller in D0 through its private
config space, as coreboot's `_PS0` does.

- The controller is reset, the slot powered at the highest voltage it has and clocked at
  400 kHz. Commands wait for their status bits with timeouts; on an error the command and data
  lines are reset and the error status is kept for `MmcRep`.
- eMMC: CMD1 until ready, CMD2, CMD3, CMD9, CMD7, then EXT_CSD (CMD8) for the size. The bus is
  set to 8 bits (else 4) with CMD6 and checked by reading EXT_CSD again; then high speed at
  52 MHz if card and controller have it, else 26 MHz.
- SD: CMD8, ACMD41, CMD2, CMD3, CMD9, CMD7, a 4-bit bus, 25 MHz.
- Data moves by ADMA2 through a 64 KiB buffer, or by PIO if the controller has no ADMA2 or ADMA
  fails. Blocks are read and written with CMD17/18 and CMD24/25 (auto CMD12).
- **Writes are off** until `MmcWriteAllow(TRUE);`: the Chromebook's eMMC holds ChromeOS. Until
  then the drives are read-only and the driver refuses writes itself too.
- `MmcStart` (late init) mounts the partitions; `MmcRep;` shows controllers, cards, EXT_CSD
  fields and the partition table.

Tested in QEMU 11 with `-device sdhci-pci,sd-spec-version=3 -device emmc,drive=...` (ADMA2 and,
with `capareg` changed, PIO) and with `-device sd-card` on a version 2 controller.

## I2C and touchpads

[Bus/I2cDw.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Bus/I2cDw.TC)
drives Synopsys DesignWare I2C controllers as Intel's LPSS has them (Braswell PCI
8086:22C1-22C7 or ACPI `808622C1`, Bay Trail too): it takes them out of reset, uses master mode
with 7-bit addresses at 100 or 400 kHz, with SCL timing from the ACPI `SSCN`/`FMCN` packages or
defaults for a 133 MHz clock. `I2cXfer(bus,addr,wr,wlen,rd,rlen)` writes, reads, or writes then
reads with a repeated start, and reports a missing device (address NAK), other aborts and
timeouts. `I2cRep;` lists the buses; `I2cScan(n);` shows which addresses answer on bus n.

[Input/I2cHid.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Input/I2cHid.TC)
drives touchpads found in ACPI by their I2cSerialBus resource:

- HID over I2C (`PNP0C50`, `ACPI0C50`): the HID descriptor register from `_DSM` (else 1), power
  on, reset, the report descriptor through the parser in `Input/Hid.TC`.
- Elan's protocol (`ELAN0000` and others, as Linux's elan_i2c speaks it): reset, power on,
  absolute mode, the pad's size, then finger reports.

Without a GPIO driver the interrupt line isn't used: a task reads each touchpad every 10 ms.
Finger motion becomes relative pointer motion in `ms_hard` and the pad's click is the left
button. Neither QEMU nor VirtualBox has this I2C controller, so this part runs first on the
Chromebook.

## The driver log

[DrvLog.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/DrvLog.TC):
`DrvrLog(fmt,...)` prints to COM1 when `drvr_log_ser` is on (`DrvrLogSer;`). The new drivers log
what they find and every failure there, so a VM's serial file shows what happened even if the
screen doesn't. It is off by default; for a log of the boot, set `drvr_log_ser=TRUE` in
`DrvLog.TC`.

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
another one. The Chromebook 3180 profile is described on [its own page](chromebook-3180.md). Its
`quirks` function installs the Chromebook key layer (`KbdChromebookMap`). When several devices
match a profile entry, `MachNeedDev` shows the one with a driver.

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

## Battery

[Power/AppleSmc.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Power/AppleSmc.TC)
reads the battery of Intel Macs from Apple's System Management Controller (SMC), at I/O ports
0x300 (data) and 0x304 (command and status), with the protocol Linux's `applesmc` uses. Only
machines whose SMBIOS vendor is Apple are probed, so nothing is written to those ports elsewhere.

- The SMC holds values under four-character keys. `SmcRead(key,buf,len)` reads one,
  `SmcKeyInfo` gives its length and type, and `SmcKeyRep("B0RM");` prints it. Numbers are
  big-endian (`ui16`, `si16`, `flag`, ...).
- `BatteryGet(&b)` fills a `CBattery` (percent, mAh left and when full, current, voltage, cycles,
  AC power, charging), reading the SMC at most every 2 seconds. The keys are `B0RM` and `B0FC`
  (charge left and when full), `B0AC` (current, negative while discharging), `B0AV`, `B0CT` and
  `ACIN` (AC power). `BatteryPct` returns the percent, or -1 without a battery. `BatteryRep;`
  prints it all.
- FdeFa's taskbar shows the percent and a battery filled to it (see [FdeFa](desktop.md#fdefa)).

Tested on the MacBook Pro 11,4: 8600 mAh when full, charging and discharging both reported.
Other machines (ACPI `_BST` batteries, such as the Chromebook 3180's) aren't read yet: that needs
the ACPI methods to run, and Anokos only reads the AML namespace.

## GPU

[Video/IntelGpu.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Video/IntelGpu.TC)
drives the Intel Iris Pro 5200 (Haswell GT3, 8086:0D26) in the MacBook Pro 11,4. It is the first
GPU acceleration in Anokos: the glass blur of the window compositor runs on the GPU's execution
units. It is a JIT file, not part of the kernel. `StartOS.TC` loads it only when that GPU is on
the PCI bus, then calls `IgGlassOn`.

- **Rings.** The display stays the firmware's framebuffer. The driver maps BAR0 (registers and
  the GGTT), puts its own memory in the GGTT above the firmware's 96 MiB, and starts the blitter
  and render command rings. Every submission ends by writing a sequence number to a status page
  that the CPU waits for.
- **Kernels.** There is no shader compiler. `EuRRI`, `EuRRR`, `EuSendR` and the other `Eu`
  functions encode Gen7 EU instructions directly. A GPGPU walker runs a kernel on a grid of
  one-thread groups, with eight parameters in register r1 (the CURBE). Memory is accessed with
  stateless OWord block reads and writes: absolute GPU addresses, no surfaces.
- **Blur.** `IgBlur` does what `GfxBlur` does. Every pass is vertical: a thread owns 8 columns
  and 32 rows and keeps running sums of the rows in its window in registers, so each row is read
  once whatever the radius. Rows outside the rectangle are clamped in the kernel. The last
  vertical pass of each direction writes its result transposed, so the horizontal blur is a
  vertical blur of the transpose. A two-pass blur is four walks in one submission. For 803x601
  pixels with radius 10 it takes 2.1 ms, against 17 ms for `GfxBlur`. The colors differ by at
  most 1 because the order of rounding differs. Radii above 10 stay on the CPU.
- **Glass.** `IgGlassOn` checks `IgBlur` against `GfxBlur` on a test image, then sets
  `fp_gfx_blur_rgb`, which `GfxBlurRGB` (and so `WndGlassPart`) calls. Rectangles under 8192
  pixels stay on the CPU, which is faster there: a submission costs about 120 us. After three
  GPU failures the hook resets the GPU and turns itself off. `IgGlassRep` shows the counts.
- **Clock.** The firmware leaves turbo asking for 200 MHz. `IgClk` asks for the maximum (1200
  MHz) before each blur and the minimum after. At 200 MHz the kernels run about 5 times slower.

The notes at the end of the file list the traps found on the way: the GPU caches interface
descriptors by address (every walk gets new ones), message headers must not carry the thread
group's Y, OWord block writes of 64 or 128 bytes need a SIMD16 send, and more.

## On ARM64

The driver model is shared.
[Arm64/Platform.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Arm64/Platform.TC)
registers drivers for the board's devices (PL011, GICv2, BCM2836 interrupt controller, the
generic timer, PL031, ramfb, the VideoCore mailbox, PSCI, the BCM watchdog), adds the devices
`arm_board` lists, with device tree "compatible" strings as ids, and binds them. `KMainArm64B`
calls `DrvrsInit` after the keyboard, and the serial shell has a `DrvrRep` command. There is no
PCI, ACPI or SMBIOS code on ARM64 yet: QEMU `virt` has PCIe through ECAM, found from the device
tree, which is future work. See [The ARM64 port](arm64.md).
