# src/Drivers

Every Anokos driver lives here: code that talks to a device, a bus or the
firmware, and the file systems. The generic layers that drivers plug into
stay in `src/Kernel`: block devices, drives, files and directories
(`Kernel/BlkDev`), the key and message layer (`Kernel/KeyDev.TC`,
`Kernel/SerialDev/Message.TC`), interrupts, tasks and memory.

The manual page is `docs/manual/drivers.md` in the repository.

## Layout

| Folder | What |
| --- | --- |
| `DrvA.TH` | Driver classes and constants (`CDrvr`, `CHwDev`, `CPciGlbls`, `CAcpiGlbls`, ...) for the kernel and JIT code |
| `DrvC.TH` | Function and global declarations for JIT code (included by `StartOS.TC`) |
| `DrvExts.TC` | Declarations for kernel files compiled before `DrvModel.TC` |
| `DrvModel.TC` | The driver model: device list, driver registry, matching, `DrvrRep` |
| `DrvList.TC` | x86: registers the built-in drivers, adds the legacy and ACPI devices, `DrvrsInit`, `DrvrsLateInit` |
| `DrvLog.TC` | `DrvrLog`: the driver log to COM1 |
| `MakeDrivers.TC` | Included by `Kernel.PRJ` and `KernelArm64.PRJ` after the block layer |
| `Bus/` | `PCIBIOS.TC` (BIOS32 services), `PCI.TC` (config space, enumeration), `PCIRep.TC` (names, `PciRep`), `I2cDw.TC` (DesignWare I2C, `I2cRep`) |
| `Firmware/` | `FwHooks.TC` (what the boot path reports), `ACPI.TC`, `Aml.TC` (ACPI namespace and devices, `AcpiDevRep`), `SMBIOS.TC`, `HwDetect.TC` (CPU, `HwDetect`, `HwRep`) |
| `Machines/` | Machine profiles: `Machines.TC` and one file per machine |
| `Storage/` | `DskATA.TC`, `DskATAId.TC` (IDE/ATA/ATAPI), `DskCDDVD.TC` (CD/DVD and ISO images), `RAMDsk.TC`, `DskDrvr.TC` (disks a driver serves, GPT/MBR), `Sdhci.TC` (SD and eMMC, `MmcRep`) |
| `Usb/` | `Xhci.TC`, `UsbCore.TC` (the USB task, `UsbRep`), `UsbHid.TC` (keyboards, pointers), `UsbMsc.TC` (drives), `UsbNet.TC` (Ethernet adapters) |
| `Net/` | `Net.TC` (Ethernet, ARP, IPv4, ICMP, UDP), `Dhcp.TC` (DHCP client), `BrcmFmac.TC` (BCM43602 Wi-Fi; its firmware is in `src/Firmware/`) |
| `FileSys/` | `FileSysRedSea.TC`, `FileSysFAT.TC` |
| `Input/` | `Keyboard.TC`, `Mouse.TC` (PS/2 through the 8042), `Hid.TC` (HID reports to scan codes and pointer motion), `I2cHid.TC` (I2C touchpads) |
| `Video/` | `Display.TC` (VBE framebuffer and VGA text raw console), `IntelGpu.TC` (Iris Pro 5200: the glass blur on the GPU; a JIT file that `StartOS.TC` loads on that GPU only, not in the kernel) |
| `Timer/` | `Timers.TC` (PIT, HPET), `RtcCmos.TC` (CMOS clock) |
| `Power/` | `Power.TC` (`PowerOff`, `Reboot`, ACPI registers), `AppleSmc.TC` (Apple SMC; the battery on Macs: `BatteryGet`, `BatteryRep`) |
| `Arm64/` | ARM64 board drivers: `Board.TC`, `Serial.TC` (PL011), `IntCtrl.TC` (GICv2, BCM2836), `RtcPL031.TC`, `Video.TC` (ramfb, mailbox), `Keyboard.TC`, `KbdCtrl.TC`, `Mouse.TC`, `MsHard.TC`, `Ata.TC` (stand-ins), `Platform.TC` (devices for the driver model) |

## Why the file systems are here

RedSea and FAT32 are drivers in the same sense as ATA: each is one
implementation behind a generic interface (the file and directory layer in
`Kernel/BlkDev`), chosen per drive, and new ones (ISO 9660, exFAT, ext2)
will be added the same way. Keeping them under `Drivers/FileSys` puts
every pluggable implementation in one place, as the release plan asks for
"all current and future drivers". They are registered as drivers of type
`DRVT_FILESYS` that match no device; a drive picks its file system by the
partition type, as before.

## How the kernel builds them

Most driver files are still included at the point of `Kernel.PRJ` where the
kernel first needs them, because TerryC compiles in one pass: `Display` early
(the raw console), `Input/*` through `Kernel/SerialDev/MakeSerialDev.TC`,
`Bus/PCIBIOS` and `Bus/PCI` before the block layer, `Storage/*` and
`FileSys/*` through `Kernel/BlkDev/MakeBlkDev.TC`, `Timer/RtcCmos` through
`Kernel/KDate.TC`. Everything else comes in through `MakeDrivers.TC`.
Paths are absolute (`#include "/System/Drivers/..."`).

ARM64 keeps the `#ifdef ARCH_ARM64` structure: a shared file includes the
ARM64 version from `Drivers/Arm64` where it used to include
`Kernel/Arm64`, with the same function names.

## Boot

x86 `KMain` calls `HwDetect` (CPU, ACPI, SMBIOS, PCI, machine profile)
before `TimersInit`, `DrvrsInit` (register drivers, add devices, bind)
before the drives are mounted, and `DrvrsLateInit` once the drives,
keyboard and tasks work (eMMC drives, the USB task, I2C touchpads). Existing drivers are bound with
`DRVRF_BOOT`: the kernel's boot code starts them as before (`SysGrInit`,
`TimersInit`, `BlkDevsInitAll`, `KbdInit`...), binding records which driver
serves which device. ARM64 calls `DrvrsInit` from `KMainArm64B`.

## Adding a driver

1. Write the driver in the right folder, for example `Storage/AHCI.TC`.
2. Give it a registration function that says what it serves and how to
   start it:

   ```
   Bool AhciDrvrInit(CHwDev *hd)
   {//hd->pci has the BARs; return FALSE if the device can't be used.
     ...
     return TRUE;
   }

   U0 AhciDrvrReg()
   {
     CDrvr *d=DrvrNew("ahci","SATA disks (AHCI)",DRVT_STORAGE,&AhciDrvrInit);
     DrvrMatchAdd(d,DMK_PCI_CLASS,0x010601,0xFFFFFF);
   }
   ```

   Matches: `DMK_PCI_CLASS` (class<<16|subclass<<8|prog_if with a mask),
   `DMK_PCI_ID` (vendor<<16|device with a mask) or `DMK_HWID` (a PNP or
   ACPI id string such as `"PNP0303"`). Set `d->probe` for an extra check.
   Give it a `prio` above 0 to be tried before a generic driver.
3. Include the file from `MakeDrivers.TC` (or where the kernel needs it
   first) and call the registration function from `DrvrsRegister` in
   `DrvList.TC` (x86) or `ArmDrvrsReg` in `Arm64/Platform.TC` (ARM64).
4. A driver compiled at run time (JIT) can call `DrvrNew`, `DrvrMatchAdd`
   and then `DrvrsBind`, which binds any device still without a driver.
5. If a machine profile in `Machines/` lists the device, set the driver
   name there, and update `docs/manual/drivers.md`.

## Adding a machine

Add `Machines/<Name>.TC` with a function that calls `MachineNew` (SMBIOS
manufacturer, product names, board) and `MachNeedAdd` for each device the
machine has, include it from `Machines.TC` and call it from `MachinesReg`.
`MachineRep;` shows what was found and which driver serves each device.
