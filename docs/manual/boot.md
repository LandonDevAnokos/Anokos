# Booting

This page follows x86-64 Anokos from the BIOS handing control to a boot loader, through real,
protected and long mode, to `KMain`, `StartOS.TC` and the Anokos terminal. The last section
covers the ARM64 port, which boots from a Linux-style `Image` and starts the terminal straight
from the kernel.

## The big picture

The kernel is one flat binary, `Kernel.BIN.C`, made by the compiler in AOT mode from
[Kernel.PRJ](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/Kernel.PRJ). There is
no ELF and no linker. A tiny boot loader copies the file to physical address `BOOT_RAM_BASE`
(`0x7C00`) and jumps to it in 16-bit real mode. From there the kernel does everything itself:

```
BIOS -> boot block (BootDVD / BootDisk / BootHD / BootMHD)
     -> Kernel.BIN.C at 0x7C00, real mode
KStart16.TC   VBE mode, E801/E820 memory maps, PCI BIOS bus count, A20, GDT, CR0.PE
                 UEFI -> BOOTX64.EFI (BootEFI): RAM disk, GOP, memory map
                      -> Kernel.BIN.C at 0x7C00, CORE0_64BIT_INIT in KStart64.TC:
                         boot GDT, leave long mode
KStart32.TC   patch absolute addresses, build page tables, first code BlkPool
KStart64.TC   long mode, boot CPU struct, the Anokos task's heap and task, jump to KMain
KMain.TC      KMain(): pools, globals, display, hardware detection, timers,
              interrupts, drivers, drives, other cores, keyboard/mouse,
              load the Compiler, ExeFile("StartOS")
StartOS.TC    JIT-compile headers and the Anokos layer, registry, settings,
              utilities, desktop environments, AnoTermStart
KMain.TC      SrvTaskCont(): the Anokos task becomes a server task, forever
```

Everything above runs in the Anokos task, the first task, which never dies. See [Tasks](tasks.md).

## The kernel file and its header

The compiler puts a `CBinFile` header in front of every BIN module (see the code after
`//Needs 16 ALIGN` in
[CMain.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Compiler/CMain.TC)):

```c
class CBinFile
{
  U16 jmp;                 //0xEB, short jump over the header
  U8  module_align_bits,reserved;
  U32 bin_signature;       //'TOSB'
  I64 org,
      patch_table_offset,  //where the import/export/abs-address table starts
      file_size;
};
```

The header is 32 bytes and starts with a short `JMP`, so jumping to the start of the file runs
straight into the kernel's code. `KStart16.TC` is the first file in `Kernel.PRJ`, so its first
label, `SYS_KERNEL`, is the first byte after the header. The class `CKernel` in
[KernelA.TH](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KernelA.TH)
describes this start of the image: the header, the boot variables (`boot_src`, `boot_blk`,
`sys_run_level`, the compile time), the BIOS memory maps and the GDT. An `#assert` in
`KStart16.TC` keeps the two in step.

The patch table at `patch_table_offset` lists, among other things, every 32-bit absolute address
in the image (`IET_ABS_ADDR`). The kernel is compiled as if it sat at address 0, so these must be
fixed up once the kernel knows where it was loaded. That happens in `KStart32.TC`.

The `.C` in the file name means "contiguous" (`IsDotC`, `RS_ATTR_CONTIGUOUS`). The file system
keeps such a file in consecutive blocks, which is what lets a 512-byte boot loader read it with
nothing more than a start block and a count.

## Boot loaders

TempleOS's loaders are in
[src/Anokos/Opt/Boot/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Opt/Boot/).
The loaders for disks, USB drives and UEFI are in [src/Boot/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Boot/); see
[Booting from a disk, USB drive or UEFI](#booting-from-a-disk-usb-drive-or-uefi).
Each of TempleOS's loaders first copies itself high, just below `BOOT_RAM_LIMIT` (`0x97000`), so it is not overwritten
while it loads the kernel at `0x7C00`. Each ends with a hand-coded far jump to
`BOOT_RAM_BASE:0000` and passes the boot source in `EAX` (`BOOT_SRC_HARDDRV`, `BOOT_SRC_DVD`,
`BOOT_SRC_RAM`) and a block number in `EBX`.

| File | What it is |
| --- | --- |
| `BootDVD.TC` | El Torito stage 1 for CDs/DVDs. Checks for a 64-bit CPU, prints dots while it reads `BDVD_BLK_CNT` 2 KiB blocks, then shifts the image down to align it |
| `BootDVDIns.TC` | `BootDVDIns` builds the kernel and moves it to `/System/0000Boot/0000Kernel.BIN.C` |
| `DskISORedSea.TC` | Writes the ISO and patches `BDVD_BLK_LO`, `BDVD_BLK_CNT`, `BDVD_SHIFT_BLKS` into stage 1 |
| `BootHD.TC` | Partition boot record. Reads `BHD_BLK_CNT` blocks from `BHD_DAP_BLK` with `INT 0x13` AH=0x42 |
| `BootHDIns.TC` | `BootHDIns` builds the kernel, moves it to `/Kernel.BIN.C` and patches `BHD_BLK_CNT` and `BHD_DAP_BLK` into the partition's boot record |
| `BootMHD.TC`, `BootMHD2.TC`, `BootMHDIns.TC` | Master boot record and its second stage, for choosing a partition |
| `BootRAM.TC` | `BootRAM` soft-reboots into a new kernel file without a hardware reset |

The project's build does not run `DskISORedSea`. `tools/build_iso.py` takes the ISO descriptors
and the stage-1 loader from the reference TempleOS ISO, patches the stage-1 loader for the new
layout, writes its own El Torito catalog, MBR and EFI system partition, and writes the prebuilt
kernel `src/0000Boot/0000Kernel.BIN.C` into the image. See [Building](build.md).

`BootRAM` is different: it reads the new kernel into memory, copies the boot variables from the
running kernel's `CKernel` area into it, copies the small `SYS_RAM_REBOOT` routine (end of
`KStart64.TC`) to a heap block above 1 MiB, copies the new image over the old one, and calls
the routine. It turns paging and long mode off and
jumps to `CORE0_32BIT_INIT`, so a soft reboot skips the 16-bit stage and reuses the BIOS data
gathered at the first boot. The boot information (framebuffer, RAM disk, firmware) is in
`CKernel`, so it is kept too.

## Booting from a disk, USB drive or UEFI

The build writes one hybrid image, `build/Anokos.ISO` (`build/Anokos.img` is the same bytes), that
boots four ways: BIOS from CD, BIOS from a disk or USB drive, UEFI from CD and UEFI from a disk or
USB drive. Only the first uses Anokos's own disk driver. The other three loaders read the system
into memory with the firmware's disk services and Anokos mounts it as a RAM disk, so the kernel
never needs a driver for the device it booted from. That matters for SATA (AHCI) and NVMe disks,
which have no Anokos driver. USB drives (xHCI) and eMMC (SDHCI) do have drivers, and the boot
drive is mounted as well once they find it (see [Drivers](drivers.md)), but the system still
runs from the RAM disk.

### The image

`tools/build_iso.py` writes it, in 512-byte blocks
([Boot.TH](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Boot/Boot.TH)):

| Blocks | What |
| --- | --- |
| 0 | MBR: BootDisk stage 1 and the partition table (1: EFI system partition, type `0xEF`; 2: RedSea, type `0x88`, active) |
| 1 to 63 | BootDisk stage 2. Its first bytes are the `CBootDiskDesc`: kernel block and size, RAM disk size, RedSea offset |
| 64 to 79 | ISO9660 volume descriptors (primary, El Torito boot record, supplementary with the "Anokos RedSea" publisher, terminator) |
| 80 to 83 | El Torito boot catalog: the BIOS entry (BootDVD) and an EFI section whose entry is the EFI system partition |
| 84 to 87 | BootDVD, the CD stage 1 |
| 88 to end of RedSea | The RedSea file system with every file of `src/` (about 30 MB) and 4 MiB free |
| next 1 MiB boundary, 4 MiB | FAT16 EFI system partition with `/EFI/BOOT/BOOTX64.EFI` |

The ISO system area (the first 32 KiB) is free for the MBR and stage 2, so the CD descriptors and
the disk partition table don't get in each other's way. A CD-ROM firmware reads the El Torito
catalog; a disk firmware reads the MBR. UEFI firmware may use either on a USB drive: both lead to
the same FAT partition.

### The RAM disk

The RAM disk is image blocks 0 up to the end of the RedSea file system, loaded at or above
`BOOT_RAMDSK_MIN_ADDR` (16 MiB). Because it starts at block 0, the RedSea file system sits at
block 88 in it, as on the CD. The loader writes its address and size into the kernel's
`CKernel` (`ramdsk_base`, `ramdsk_size`); the kernel reads them as `sys_boot_ramdsk_base` and
`sys_boot_ramdsk_size`, and in `KMain`:

1. `BootRAMDskReserve`, before `BlkPoolsInit`, marks the RAM disk reserved in the E820 map, so
   no heap gets it. `BlkPoolsInit` only uses usable (type 1) E820 ranges.
2. `GetBaseUnit` doesn't look for a boot CD (and doesn't ask for I/O ports) when there's a RAM
   disk.
3. `BootRAMDskMount`, after `BlkDevsInitAll`, removes the CD drive that wasn't probed, mounts the
   RAM disk as `A:` (`BDT_RAM`, `drv_offset` 88, the RAM disk driver in
   [RAMDsk.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Storage/RAMDsk.TC)) and makes it the boot drive, so
   `DskChg(':')`, `/System/Compiler` and `~/` all come from it.

The drive is writable, but writes stay in memory.

### BIOS, disk or USB drive

[BootDisk.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Boot/BootDisk.TC) is TerryC 16-bit assembly, compiled by terryc
when the image is built:

1. The BIOS loads the MBR to `0x7C00`. It normalizes `CS` to `0x07C0`, sets a stack at
   `0x9000:6000`, and reads stage 2 (`INT 0x13` AH=0x42) to `0x9000:0200`.
2. Stage 2 checks for a 64-bit CPU and enables A20.
3. It reads the RAM disk 32 KiB at a time to a buffer at `0x80000` and copies each chunk above
   16 MiB in unreal mode (load `DS`/`ES` with a 4 GiB limit in protected mode, return to real
   mode, `REP MOVSD` with 32-bit addresses). It prints a dot per MiB.
4. It reads the kernel the same way to `BOOT_RAM_BASE`, writes `ramdsk_base` and `ramdsk_size`
   into its `CKernel`, clears the upper halves of the registers (the VirtualBox VGA BIOS, which
   `KStart16` calls, uses 32-bit offsets) and jumps to `07C0:0000` with `EAX=BOOT_SRC_HARDDRV`.

From there the boot is the normal BIOS one (`KStart16`).

### UEFI, CD or disk

[BootEFI.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Boot/BootEFI.TC) is TerryC and x86-64 assembly. terryc compiles
`BootEFI.PRJ` into an ordinary BIN module and
[tools/mkefi.py](https://github.com/LandonDevAnokos/Anokos/blob/main/tools/mkefi.py) puts the whole BIN file into the `.text` section of
a PE32+ EFI application, with the entry point at the exported label `EFI_ENTRY`.

1. **Relocation.** TerryC code uses 32-bit absolute addresses, which a PE loader can't fix up if
   it puts the image above 4 GiB. `EFI_ENTRY` is position-independent: it allocates pages below
   2 GiB (`AllocatePages`, `AllocateMaxAddress`), copies the BIN file there, adds the new base to
   every address in the module's patch table (as `KStart32` does for the kernel) and calls
   `EfiMain`. The PE has an empty `.reloc` section so the firmware may load it anywhere.
2. **Calls.** `EfiCall(fn,a1..a6)` turns TerryC's stack arguments into the Microsoft x64
   convention: `RCX`, `RDX`, `R8`, `R9`, then the stack above 32 bytes of shadow space, `RSP`
   16-byte aligned, and it saves `RSI`, `RDI`, `R10`, `R11`, which TerryC callees must keep and
   UEFI may change.
3. **Boot disk.** The loaded image's device handle is the EFI system partition (or the El Torito
   image). Its device path minus the last (media) node, given to `LocateDevicePath`, is the whole
   disk's Block I/O. A block size of 2048 means a CD. If that fails, the loader looks for a disk
   whose block 1 holds the `CBootDiskDesc`.
4. **RAM disk.** It reads the RAM disk with `ReadBlocks` in 4 MiB pieces into pages it allocates
   (`AllocateAddress`) in free memory at or above 16 MiB.
5. **Display.** It picks a GOP mode like `VBE_SET_MODE` does: the monitor's native size from the
   EDID (EDID Active or Discovered protocol), otherwise the largest mode up to 1920x1080, with
   32-bit pixels in VBE order (`PixelBlueGreenRedReserved8BitPerColor`, or an equal bit mask), and
   fills a `CVbeBootInfo` (`mode` is the GOP mode number). The kernel's `SysGrInit` and the
   `vbe-fb` driver then work as with VBE.
6. **Firmware tables.** The ACPI 2.0 (else 1.0) RSDP and the SMBIOS (else SMBIOS 3) entry point
   come from the configuration table.
7. **Exit.** `GetMemoryMap` and `ExitBootServices` (retried if the map changed). From here there
   are no firmware services; messages go to COM1 only.
8. **Memory map.** UEFI descriptors become E820 entries, sorted and merged: loader, boot-services
   and conventional memory are usable (1), ACPI reclaim 3, ACPI NVS 4, unusable 5, persistent 7,
   runtime services and the rest reserved (2); memory-mapped I/O is left out. `MEM_E801` gets the
   usable run from 1 MiB (up to 16 MiB), which `KStart32` gives to the first code pool, and
   `mem_physical_space` covers at least 4 GiB and the framebuffer.
9. **Kernel.** It copies the kernel from the RAM disk to `BOOT_RAM_BASE`, fills in its `CKernel`
   (`boot_src` = `BOOT_SRC_DVD` or `BOOT_SRC_HARDDRV`, `sys_run_level` = `RLF_VBE` with a
   framebuffer, the memory maps, `sys_vbe_info`, the RAM disk, the RSDP and SMBIOS addresses,
   `boot_firmware` = `BOOT_FW_UEFI`) and jumps to `CORE0_64BIT_INIT`, whose offset is in
   `CKernel.boot_entry64`.

Low memory: the kernel goes at `BOOT_RAM_BASE`, its boot stack ends at `BOOT_RAM_LIMIT` and the
other cores start at `MP_VECT_ADDR` (`0x97000`), so the loader allocates `0x1000`-`0x98000` early,
and after `ExitBootServices` warns on COM1 if any of it, or 1-4 MiB, isn't free memory.

### The 64-bit kernel entry

`CORE0_64BIT_INIT` (in [KStart64.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KStart64.TC)) runs in long mode on
the firmware's identity-mapped page tables. The kernel isn't relocated yet, so it finds its base
with `CALL`/`POP` and addresses its data relative to it. It does what the end of `KStart16`
does: sets `MEM_BOOT_BASE` and `SYS_BOOT_PATCH_TABLE_BASE`, adds the base to the boot GDT
entries and loads the kernel's GDT. If the firmware left the local APIC in x2APIC mode it turns
it back to xAPIC. Then it leaves long mode the way `SYS_RAM_REBOOT` does: `IRETQ` to the 32-bit
code segment, paging off, `EFER` and `CR4` cleared, and on to `CORE0_32BIT_INIT`, which relocates
the kernel, builds Anokos's page tables and enters long mode again. From there UEFI and BIOS
boots are the same.

### Boot information

The boot information is part of `CKernel`, after the GDT, so a loader can fill it in at a fixed
offset and `BootRAM` copies it to the new kernel:

| `CKernel` field | Label, TerryC name | Set by |
| --- | --- | --- |
| `sys_vbe_info` | `SYS_VBE_INFO`, `sys_vbe_info` | `KStart16` (VBE) or BootEFI (GOP) |
| `ramdsk_base`, `ramdsk_size` | `SYS_BOOT_RAMDSK_BASE`, `sys_boot_ramdsk_base`; `..._SIZE` | BootDisk, BootEFI |
| `acpi_rsdp`, `smbios_entry` | `SYS_BOOT_ACPI_RSDP`, `SYS_BOOT_SMBIOS` | BootEFI |
| `boot_firmware` | `SYS_BOOT_FIRMWARE`, `sys_boot_firmware` | `BOOT_FW_BIOS` in the file, BootEFI writes `BOOT_FW_UEFI` |
| `boot_entry64` | `SYS_BOOT_ENTRY64` | the compiler: offset of `CORE0_64BIT_INIT` |

`KMain`'s `BootFwHooksSet` hands the firmware type, RSDP and SMBIOS entry point to the drivers'
hooks (`sys_fw_type`, `sys_acpi_rsdp`, `sys_smbios_ep` in
[FwHooks.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Firmware/FwHooks.TC)) before `HwDetect`; with a BIOS the
drivers find the tables by scanning low memory. `BootInfoRep;` prints how the machine booted, and
`HwRep;` shows the firmware type.

## KStart16: real mode

[KStart16.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KStart16.TC) starts
with `JMP CORE0_16BIT_INIT` over a block of data that must be reachable in real mode:
`SYS_BOOT_SRC`, `SYS_BOOT_BLK`, `SYS_RUN_LEVEL`, `MEM_E801`, `MEM_E820`, `MEM_PHYSICAL_SPACE`,
the GDT (`SYS_GDT`) and `SYS_VBE_INFO`. These are the same bytes `CKernel` describes. Later,
TerryC code reaches them through `_extern` globals in `KernelB.TH`, such as `sys_run_level` and
`mem_boot_base`.

`CORE0_16BIT_INIT` does, in order:

1. Sets up a stack under `BOOT_RAM_LIMIT` and saves `EAX`/`EBX` from the loader.
2. Reloads `CS` so that the assembler's offsets match where the code really is. It uses the
   `CALL`/`POP` trick (`GET_RIP`) to find its own address.
3. Sets `sys_run_level` to `RLF_16BIT`.
4. Unless the kernel was configured for text mode (`CFG_TEXT_MODE`), calls `VBE_SET_MODE`.
   `VBE_EDID` reads the monitor's EDID (`INT 0x10` AX=0x4F15) to get its native size, or uses
   `VBE_DFT_MAX_WIDTH` x `VBE_DFT_MAX_HEIGHT` (1920x1080) as the limit. `VBE_CHECK_MODE` walks
   the mode list and keeps the largest 32-bit direct-colour linear framebuffer mode that fits.
   The result goes into `SYS_VBE_INFO` (a `CVbeBootInfo`). If the mode is set, `RLf_VBE` is set.
5. If VBE failed (or was skipped), sets 80x25 VGA text mode (`INT 0x10` AX=0x0003). The Anokos
   terminal runs there. (TempleOS tried a 640x480 16-colour mode here; that was removed in
   Starved Rock 1.0.0.)
6. Reads the memory maps: `INT 0x15` AX=0xE801 into `MEM_E801`, and `INT 0x15` EAX=0xE820 in a
   loop into `MEM_E820` (up to `MEM_E820_ENTRIES_NUM`-1 entries; a zero `type` ends the table).
7. Computes `MEM_PHYSICAL_SPACE`: the highest end address of any E820 entry, or the E801 limit.
8. Asks the PCI BIOS (`INT 0x1A` AX=0xB101) for the number of buses (`sys_pci_busses`). Nothing
   needs it any more: `PciInit` finds the buses itself (see [Drivers](drivers.md)).
9. Disables interrupts, enables the A20 line (port `0x92`), and stores `MEM_BOOT_BASE`, the
   linear address of the code (just after the `CBinFile` header).
10. Finds the patch table (`SYS_BOOT_PATCH_TABLE_BASE`), patches the boot GDT entries with the
    load address, loads the GDT, sets `CR0` to `SYS_START_CR0` (protection on) and far-jumps
    to `CORE0_32BIT_INIT`.

The assembler only handles 16-bit code well enough for this file. Far jumps are written as raw
bytes (`DU8 0x66,0xEA`), and conditional code is split into small routines that return early,
because 16-bit conditional jumps can only be short.

## KStart32: protected mode

[KStart32.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KStart32.TC) first
defines the rest of the asm globals that are not needed in real mode (`MEM_HEAP_BASE`,
`MEM_PML2`..`MEM_PML4`, `SYS_CODE_BP`, `SYS_DATA_BP`, the progress bars, `SYS_SEMAS` and
others). `CORE0_32BIT_INIT` is also the entry point for `BootRAM`.

1. Loads flat data segments, sets `RLf_32BIT`, and uses a temporary stack at `BOOT_RAM_LIMIT`.
2. Walks the `CPatchTableAbsAddr` record at the start of the patch table and adds
   `MEM_BOOT_BASE` to every listed 32-bit absolute address. Then it jumps to the flat 32-bit code
   segment and sets `RLf_PATCHED`. From here on the kernel's absolute addresses are correct.
3. `SYS_FIND_PCIBIOS_SERVICE_DIR` and `SYS_FIND_PCI_SERVICES` (in `Drivers/Bus/PCIBIOS.TC`)
   locate the BIOS32 PCI services. TempleOS read PCI config space through them; Anokos uses ECAM
   or ports 0xCF8/0xCFC instead, so this is only kept for other BIOS32 users.
4. `SYS_INIT_PAGE_TABLES` builds the identity map, and `SYS_INIT_16MEG_SYS_CODE_BP` gives the
   first code block pool the free RAM below 16 MiB. Both are in
   [Mem/PageTables.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/Mem/PageTables.TC)
   and explained in [Memory](memory.md#the-identity-map).
5. Calls `SYS_ENTER_LONG_MODE` (in `KStart64.TC`): sets PSE, PAE and PGE in `CR4`, loads `CR3`
   with `MEM_PML4`, sets `IA32F_LME` in the `IA32_EFER` MSR, turns paging on and far-jumps to
   the 64-bit code segment. It returns in 64-bit mode and falls through into `KStart64.TC`.

## KStart64: long mode

[KStart64.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KStart64.TC) is
short. It sets `RLf_64BIT`, initializes the FPU and saves a clean FPU state in the
`CSysFixedArea` at `SYS_FIXED_AREA` (`0x100000`). That fixed area holds the objects that must
exist before any heap does: the boot `CCPU`, the Anokos task's `CTask`, the first `CBlkPool` and the Anokos task's
`CHeapCtrl`.

1. `CPUStructInit` sets up the boot CPU's `CCPU`, and `SET_GS_BASE` makes it `Gs`.
2. The Anokos task's heap control is filled in by hand (the same work `HeapCtrlInit` does later in TerryC),
   pointed at `sys_code_bp`, and used for both the Anokos task's `code_heap` and `data_heap`. This sets
   `RLf_16MEG_ANOKOS_HEAP_CTRL`.
3. `TaskInit` builds the Anokos task with a `MEM_ANOKOS_STK` stack, `SET_FS_BASE` makes it `Fs`, and
   the stack pointer moves to the Anokos task's stack.
4. `JMP I32 &KMain`.

`KStart64.TC` also holds `CORE0_64BIT_INIT`, the UEFI entry point (see
[The 64-bit kernel entry](#the-64-bit-kernel-entry)), and `SYS_RAM_REBOOT` for `BootRAM`.

## KMain step by step

`KMain` in
[KMain.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KMain.TC#L200) is
ordinary TerryC, running as the Anokos task on CPU 0.

| Step | What it does |
| --- | --- |
| `anokos_task=Fs` | Remembers the Anokos task |
| `BootRAMDskReserve` | Takes the boot RAM disk, if any, out of the usable E820 memory |
| `BlkPoolsInit` | Gives the rest of RAM to the code and data block pools, sets `RLf_FULL_HEAPS` ([Memory](memory.md#block-pools)) |
| `SysGlblsInit` | Cache line width, bit tables, `ext` table, `KeyDevInit`, disk cache, `pow10_I64`, progress bars, `dev.mem64_ptr`, fault handler stubs |
| `Mem32DevInit`, `UncachedAliasAlloc` | Device address bookkeeping and the uncached alias of the low 4 GiB |
| `BootFwHooksSet` | Gives the firmware type and the UEFI loader's RSDP and SMBIOS addresses to the drivers |
| `LoadKernel` | Registers the kernel's exported symbols in the Anokos task's hash table (`LoadPass1` with `LDF_NO_ABSS`, since the addresses are already patched) |
| `SysGrInit` | Fills `vbe` from `sys_vbe_info` and clears the screen, or sets up the 80x25 text console; sets `text.cols`/`text.rows` |
| Task name, `TaskDerivedValsUpdate` | Names the Anokos task "Anokos Task CPU00" |
| `SysDefinesLoad` | Loads the system define lists (`ST_MONTHS`, `ST_FILE_ATTRS` and so on) |
| `Core0Init`, `IntInit1` | Allocates `cpu_structs`, starts the local APIC, loads an IDT of `IntNop` entries |
| `LBts(..,RLf_RAW)` | From here, `RawPrint` and the raw console work; before this only `Busy` can help you debug |
| `HwDetect` | CPU, RAM, ACPI tables, SMBIOS, PCI enumeration, machine profile ([Drivers](drivers.md)) |
| `TimersInit` | Programs the PIT and enables the HPET (`Drivers/Timer/Timers.TC`) |
| Memory check | Warns if `BIOSTotalMem` is under `MEM_MIN_MEG` (512 MiB) |
| `IntsInit`, `IntInit2` | Programs the 8259 PICs, turns interrupts on, installs the fault, timer and IPI handlers, sets `RLf_INTERRUPTS` ([Interrupts](interrupts.md)) |
| `TimeCal` | Calibrates the time-stamp counter |
| `DrvrsInit` | Registers the drivers, lists the devices and binds them; prints the device count and the machine |
| `BootInfoRep` | Prints the firmware, the boot device and the RAM disk |
| `BlkDevsInitAll`, `BootRAMDskMount`, `DskChg(':')` | Finds and mounts drives, changes to the boot drive, sets the home directory, sets `RLf_BLKDEV` ([I/O](io.md)) |
| `Core0StartMP` | Unless built with `CFG_NO_MP`: wakes the other cores, sets `RLf_MP` ([Multicore](multicore.md)) |
| `KbdMsInit`, `MsInit`, `KbdInit` | PS/2 keyboard and mouse; `Spawn(&MsHardDrvrInstall)` |
| `Load("Compiler")` | Loads `/System/Compiler/Compiler.BIN` and links it to the kernel, sets `RLf_COMPILER` ([Compiler](compiler.md)) |
| `DbgMode(OFF)`, `TimeCal` | Leaves debug mode, recalibrates |
| `ExeFile("StartOS")` | JIT-compiles and runs `/System/StartOS.TC`. If it throws, the exception is shown and the debugger starts |
| `RLf_ANOKOS_SERVER`, `SrvTaskCont` | The Anokos task becomes a server task and never returns |

Many lines in `KMain` are generated at compile time by `#exe` blocks that read `kernel_cfg`,
the answers given when the kernel was compiled (see `KCfg.TC`). That is how the boot drive
letter, the home directory, the disk cache size and the `NoMP` option end up baked into the
kernel.

## StartOS.TC

Once the compiler is loaded, the rest of the system is plain source compiled just-in-time.
[StartOS.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/StartOS.TC) runs in the Anokos task:

1. Includes the kernel and compiler headers (`KernelA.TH`, `CompilerA.TH`, `KernelB.TH`,
   `KernelC.TH`, `CompilerB.TH`) so JIT code knows the kernel's types and functions, then calls
   `HashTablePurge(anokos_task->hash_table)`.
2. Includes `/System/Anokos/MakeAnokos`, which compiles the system layer: math, memory reports, disk
   utilities, the debugger reports, DolDoc (after which `RLf_DOC` is set), the registry,
   autocomplete, the terminal `Term.TC`, the Gfx library, the window system (`Wnd`) and the
   desktop environment framework `DeskEnv.TC`. (TempleOS also compiled its graphics library,
   sound, menus, windows and window manager here; they were removed in Starved Rock 1.0.0.)
3. `RegInit` loads the registry and sets `RLf_REGISTRY`.
4. Makes `/System/Tmp` if the drive is writable.
5. Sets the keyboard repeat rate, the time zone offset and the mouse scale, and defines empty
   `UserStartUp` and `SrvStartUp` functions. TempleOS kept these in start-up files in its
   home directory, which Anokos no longer has. Then it sets `RLf_HOME`.
6. Includes the boot and utility code in `/System/Anokos/Opt` (`Opt/Boot/MakeBoot` and
   `Opt/Utils/MakeUtils`) and loads the kernel and compiler map files with `MapFileLoad`, for the
   debugger.
7. Includes `/System/DesktopEnvironments/Load`, which the build writes. It compiles each desktop
   environment in the image, registers it with `DeskEnvAdd` and sets the default. See
   [The desktop](desktop.md).
8. Calls `AnoTermStart` ([Terminal](terminal.md)). It takes over the screen (the framebuffer, or
   80x25 VGA text mode without one), spawns the "Term Pump" and "Terminal" tasks, and returns.
   Before its first prompt the Terminal task starts the default desktop environment, if
   autostart is on and there is a 32-bit framebuffer.

`StartOS.TC` then ends, `ExeFile` returns into `KMain`, and the Anokos task enters `SrvTaskCont`. In that
loop the Anokos task waits for jobs other tasks send it (code to compile in the Anokos task's context, for example) and
runs them. Each task's hash table chains to its parent's, ending at the Anokos task's, which holds the
kernel's symbols, so anything compiled in the Anokos task is visible to every task. See [Tasks](tasks.md).

## Run levels

`sys_run_level` is a 32-bit set of flags, one per boot milestone. Code checks them to know what
is available yet. For example, `SysGrInit` and `AnoTermStart` test `RLf_VBE` to choose between
the framebuffer and VGA text mode. The `RLf_` constants are bit numbers for
`Bt`/`LBts`. The `RLF_` constants are the matching masks.

| Flag | Set in | Meaning |
| --- | --- | --- |
| `RLf_16BIT` | `KStart16` | Kernel started in real mode |
| `RLf_VBE` | `KStart16` | VBE linear framebuffer is up (Anokos addition, bit 21) |
| `RLf_32BIT` | `KStart32` | Protected mode |
| `RLf_PATCHED` | `KStart32` | Absolute addresses relocated |
| `RLf_16MEG_SYS_CODE_BP` | `PageTables.TC` | First code block pool ready |
| `RLf_64BIT` | `KStart64` | Long mode |
| `RLf_16MEG_ANOKOS_HEAP_CTRL` | `KStart64` | The Anokos task can `MAlloc` |
| `RLf_FULL_HEAPS` | `BlkPoolsInit` | All RAM is in the block pools |
| `RLf_RAW` | `KMain` | Raw screen output works |
| `RLf_INTERRUPTS` | `KMain` | IDT and IRQs are on |
| `RLf_BLKDEV` | `KMain` | Drives are mounted |
| `RLf_MP` | `KMain` | Other cores are running |
| `RLf_COMPILER` | `KMain` | The compiler is loaded |
| `RLf_DOC` | `MakeAnokos.TC` | DolDoc is compiled |
| `RLf_REGISTRY` | `StartOS.TC` | Registry loaded |
| `RLf_HOME` | `StartOS.TC` | Settings made; utilities and desktop environments are next |
| `RLf_AUTO_COMPLETE` | `ACInit.TC` | Autocomplete word lists ready |
| `RLf_ANOKOS_SERVER` | `KMain` | Boot finished, the Anokos task is serving |
| `RLf_ONCE_ANOKOS`, `RLf_ONCE_USER` | `ARegistry.TC` | The registry's run-once code has run |

Bits 1 and 14 were TempleOS's `RLf_VGA` (640x480 16-colour mode) and `RLf_WINMGR` (window manager
running). They're unused since Starved Rock 1.0.0.

The order on a normal VBE boot:

```
real mode    16BIT, VBE
protected    32BIT, PATCHED, 16MEG_SYS_CODE_BP
long mode    64BIT, 16MEG_ANOKOS_HEAP_CTRL
KMain        FULL_HEAPS, RAW, INTERRUPTS, BLKDEV, MP, COMPILER
StartOS      DOC, REGISTRY, HOME
KMain        ANOKOS_SERVER
```

## On ARM64

The ARM64 kernel is built from
[KernelArm64.PRJ](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/KernelArm64.PRJ),
which replaces `KStart16/32/64` with
[Arm64/KStart.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/Arm64/KStart.TC)
and `KMain` with
[Arm64/KMain.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Kernel/Arm64/KMain.TC).
With `OPTf_ARM64` on, the compiler writes a boot image (`A64ImageWrite` in `Arm64Lib.TC`)
instead of a BIN file. See [ARM64](arm64.md) for the port as a whole.

**The image header.** The file begins with an arm64 Linux `Image` header (`ARM64_IMAGE_START`):
a branch to `ARM64_ENTRY`, `text_offset` 0x80000, `image_size`, flags 0xA (little endian, 4 KiB
pages, load anywhere) and the magic `ARM\x64`. QEMU `-kernel` and the Raspberry Pi firmware
(`kernel8.img`) both load this format. The compiler adds the file size to `ARM64_IMAGE_SIZE`, so
`image_size` covers the image plus a reserved area after it, which becomes the boot stack. It also
fills `ARM64_RELOCS` and `ARM64_MAINS` with the offsets of two tables it appends to the image.

**ARM64_ENTRY** runs with the MMU off and the device tree address in `X0`:

1. Parks every CPU whose `MPIDR_EL1` affinity is not 0 in a `WFE` loop.
2. Drops to EL1. From EL3 it sets `SCR_EL3` and `ERET`s to EL2. From EL2 it sets `HCR_EL2`
   (EL1 is AArch64), lets EL1 use the physical timer, turns off FP traps and `ERET`s to EL1. The
   entry EL is saved in `ARM64_BOOT_EL`.
3. At EL1, sets `SCTLR_EL1` (MMU and caches off, stack alignment checks off, because TerryC uses
   8-byte stack slots) and enables FP/SIMD.
4. Self-relocates. For each entry of the relocation table it adds the load address to the 64-bit
   word at that offset. This is the ARM64 version of the `KStart32` patch loop. It then stores
   `ARM64_LOAD_BASE` and `ARM64_DTB`.
5. Puts `SP` at the end of the reserved area and points `VBAR_EL1` at `ARM64_VECTORS`.
6. `ARM64_MMU_INIT` builds the early identity map and turns the MMU and caches on. This has to
   happen before any TerryC runs: TerryC classes are packed, so compiled code does unaligned
   accesses, and those are only allowed on Normal memory. The layouts are described in
   [Memory](memory.md#on-arm64).
7. Runs the module's top-level code blocks listed in the `ARM64_MAINS` table, in order. On x86
   the kernel has no top-level code to run (`LoadKernel` leaves `LoadPass2` commented out).
8. Pushes the device tree pointer and calls `KMainArm64`.

**KMainArm64** does the work of `KStart64`, on the boot stack: `ArmBoardInit` picks the board
from the layout, `ArmSerInit` starts the UART, `ArmBanner` prints the board, CPU, EL and load
address, and `ArmMemInit` reads RAM into `MEM_E820` and seeds `sys_code_bp`. Then it sets `Fs`
and `Gs` (`ArmSetFs`, `ArmSetGs`), fills in the Anokos task's `CHeapCtrl` in `arm64_sys_fixed`, calls
`TaskInit(anokos,MEM_ANOKOS_STK)`, and switches to the Anokos task's stack with
`ArmSwitchStk(anokos->rsp,&KMainArm64B)`.

**KMainArm64B** follows `KMain` for the parts converted so far:

- `ArmDtbSave` copies the device tree into the Anokos task's heap first, because `BlkPoolsInit` hands out
  the RAM it sits in.
- `BlkPoolsInit` (the ARM64 version), `ArmTextInit`, `ArmVideoInit` (ramfb on QEMU, the
  VideoCore mailbox on a Pi; sets `RLf_VBE`), `ArmSysGlblsInit`, `Mem32DevInit`,
  `UncachedAliasAlloc`, `SysDefinesLoad`, `Core0Init`, `IntInit1`, `IntsInit`, `IntInit2`,
  `TimeCal`, `BlkDevsInitAll` (no ARM64 storage drivers yet), `KbdMsInit`, `MsInit`, `KbdInit`
  (the serial console).
- It skips `LoadKernel`, `Core0StartMP` (single core) and loading the compiler, which does not
  run on ARM64 yet.
- It runs boot self-tests (`ArmSelfTest`, `ArmMemTest`, `ArmExceptTest`, a timer IRQ test and a
  two-task test) and prints `@@ARM64 BOOT OK` or `@@ARM64 BOOT FAILED n` on the serial port.
- There is no `StartOS.TC`. `Term.TC` is compiled into the ARM64 kernel (it is in
  `KernelArm64.PRJ`), so the kernel calls `AnoTermStart` itself. With no framebuffer it runs
  `ArmSerialConsole`, a shell on the serial port.
- It sets `RLf_ANOKOS_SERVER`, then the Anokos task sleeps in a loop. On x86 the Anokos task runs `SrvTaskCont`, which
  needs the compiler.

```
loader (QEMU -kernel / Pi firmware), MMU off, X0=DTB
ARM64_ENTRY   park CPUs, EL3/EL2 -> EL1, relocate, stack, VBAR
ARM64_MMU_INIT  identity map, MMU+caches on
top-level code blocks (ARM64_MAINS)
KMainArm64    board, UART, banner, ArmMemInit, Anokos task heap+task, switch stack
KMainArm64B   pools, video, globals, IRQs, timer, keyboard, self tests,
              AnoTermStart (or ArmSerialConsole), the Anokos task idles
```
