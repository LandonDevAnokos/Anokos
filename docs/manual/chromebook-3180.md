# Dell Chromebook 3180

The Dell Chromebook 3180 (board name "Kefka": Intel Celeron N3060 "Braswell", 4 GB DDR3, 32 GB
eMMC) is the first machine Anokos supports fully. It runs Anokos with MrChromebox's UEFI
firmware, which is coreboot with an edk2 (TianoCore) payload. Anokos boots it through its UEFI
loader (see [Booting](boot.md)) and doesn't depend on ChromeOS's own firmware.

The profile is
[Machines/Chromebook3180.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Machines/Chromebook3180.TC).
`MachineRep;` shows it with what was found and which driver serves each device.

## What works

| Part | Driver | State |
| --- | --- | --- |
| Boot (UEFI, from USB or disk) | UEFI loader (`src/Boot/BootEFI.TC`) | Tested in QEMU (OVMF) and VirtualBox EFI |
| Display | GOP framebuffer (`vbe-fb`) | Tested in QEMU and VirtualBox |
| Built-in keyboard | PS/2 (`ps2-kbd`), the Chrome EC's 8042 | Needs the device; the key layer was tested in QEMU |
| USB keyboards, mice, drives | `xhci`, see [Drivers](drivers.md#usb) | Tested in QEMU and VirtualBox |
| eMMC (32 GB) | `sdhci`, see [Drivers](drivers.md#sd-cards-and-emmc) | Tested in QEMU (`sdhci-pci` + `emmc`); needs the device |
| SD card slot | `sdhci` | Tested in QEMU (`sd-card`); needs the device |
| Touchpad (Elan, I2C) | `lpss-i2c`, `i2c-hid` | Not testable in an emulator; needs the device |
| ACPI devices (I2C and eMMC in ACPI mode) | AML reader, `AcpiDevRep` | Tested on QEMU and VirtualBox tables; needs the device's tables |
| Power off, reboot | `acpi-pm` (FADT) | Tested in VirtualBox and QEMU; needs the device |
| Audio, Wi-Fi, lid switch, battery, keyboard backlight | none | Later updates |

Everything is polled: there are no USB, SD or I2C interrupts in 1.0.0. The USB task looks at the
controllers every 4 ms and the touchpad task every 10 ms.

## Firmware

> **Warning.** Replacing a Chromebook's firmware means turning off its firmware write protection
> and flashing new firmware. A mistake, a bad download or a power cut while flashing can leave the
> machine unable to start, and recovering it may need an external flash programmer. You do it at
> your own risk.

Anokos needs MrChromebox's **UEFI Full ROM** firmware for the 3180. Everything about it, how to
remove write protection on this model, how to back up the stock firmware and how to install the
new one, is in MrChromebox's documentation at
[https://docs.mrchromebox.tech](https://docs.mrchromebox.tech). Follow that documentation, not
instructions from here, and keep the firmware backup it makes.

Older MrChromebox builds also offered a legacy (SeaBIOS) firmware. The Anokos image boots that way
too, but the drivers on this page assume nothing about which firmware it is: they read the ACPI
tables coreboot made.

## Booting Anokos from USB

1. Build the image: `python tools/anokos_build.py all` makes `build/Anokos.img` (the same file as
   `build/Anokos.ISO`; see [Building Anokos](build.md)).
2. Write `build/Anokos.img` to a whole USB drive with a raw image writer. Copying the file onto
   a formatted drive doesn't work. Everything on the USB drive is lost.
3. Plug it into the Chromebook, turn it on and pick the USB drive in the firmware's boot menu.
4. Anokos loads itself into a RAM disk (`A:`), starts the terminal and then the default desktop
   environment, FdeFa. The USB drive is mounted
   too, and the eMMC's partitions that Anokos can read get letters from `C:`.

## The keyboard

The built-in keyboard is an 8042 keyboard emulated by the Chrome EC, so the PS/2 driver serves it.
The profile adds a key layer (`KbdChromebookMap`, run at boot):

| Key | Sends | In Anokos |
| --- | --- | --- |
| Back, Forward, Refresh | F1, F2, F3 | F1, F2, F3 |
| Fullscreen, Overview | F4, F5 | F4, F5 |
| Brightness down, up | F6, F7 | F6, F7 |
| Mute, Volume down, up | F8, F9, F10 | F8, F9, F10 |
| Search (where Caps Lock is on other keyboards) | left Windows key | Caps Lock |

If the EC sends the media codes (browser back/forward/refresh, mute, volume) for the top row
instead of F-keys, those become the same F-keys. `KbdChromebookMap(FALSE);` keeps Search as the
Windows key. As in TempleOS, Caps Lock shifts every key, not only letters. There is no Delete
key; Anokos has no Alt+Backspace replacement yet.

## The eMMC

The eMMC holds ChromeOS (or whatever was installed after it): a GPT with about a dozen
partitions. Anokos reads the GPT and gives a drive letter only to partitions with RedSea or FAT32
(ChromeOS's are ext4 and its EFI partition is usually FAT16, so normally none). `MmcRep;` lists
all of them.

**Anokos never writes to the eMMC unless you ask.** Its drives are read-only until you run
`MmcWriteAllow(TRUE);` (`MmcWriteAllow(FALSE);` turns writing off again). After that, copying to
or formatting an eMMC drive changes it.

## Test checklist

For the maintainer, on the Chromebook. Commands are typed at the Anokos terminal; each ends with
`;`. Build the image with `python tools/anokos_build.py all --no-de-autostart` so Anokos boots to
the terminal instead of the desktop. The serial driver log (`DrvrLogSer;`) needs a serial port, which the 3180 doesn't have, so
everything below reads from the screen.

1. **Boot.** Boot from the USB drive. Expected: the terminal at the panel's size (1366x768),
   `Display: 1366x768 (UEFI GOP ...)` among the boot messages.
2. `HwRep;` Expected: firmware UEFI, SMBIOS manufacturer `GOOGLE`, product `Kefka`, about 4 GB
   of RAM, ACPI tables listed (DSDT, FACP, APIC, MCFG, SSDT...).
3. `MachineRep;` Expected: "Dell Chromebook 3180", each line green with its driver: `sdhci`,
   `xhci`, `ps2-kbd`, `lpss-i2c`, `i2c-hid`, `vbe-fb`, `acpi-pm`. Red "needs ..." means the device
   was found but its driver failed; "not found" means it isn't in PCI or ACPI under that id.
4. `PciRep;` Note whether the eMMC (8086:2294) and the I2C controllers (8086:22C1-22C7) are
   listed. If not, they are in ACPI mode, which is normal under coreboot.
5. `AcpiDevRep;` Expected: devices `808622C1` (I2C controllers, with `mem` addresses),
   `80860F14` (eMMC), `ELAN0000` or a `PNP0C50` device (touchpad, with "I2C address ... on
   \_SB.PCI0.I2Cx" or similar), `GOOG0004` (EC), `PNP0C0D` (lid). Report the "parse/evaluation
   problems" line if there is one; `AcpiDevRep(TRUE);` lists everything.
6. `MmcRep;` Expected: `eMMC "<name>" ... 29xxx MiB, 8-bit bus, 52 MHz high speed`, writes
   off, then the GPT: partitions with names like `STATE`, `KERN-A`, `ROOT-A`, `EFI-SYSTEM`
   (ChromeOS) or whatever is installed. Errors here (with a status number) are the most useful
   thing to report.
7. `UsbRep;` with a USB keyboard and a USB stick plugged in. Expected: the xHCI controller
   (8086:22B5), the keyboard as `usb-kbd` and the stick as `usb-storage` with its size. Type on
   the USB keyboard: it should work like the built-in one, with key repeat and Caps Lock light.
8. `DrvRep;` Expected: `A:` (the RAM disk Anokos runs from), the boot USB drive's RedSea
   partition, and a second USB stick formatted FAT32 with its own letter. `Dir("D:/");` (the
   stick's letter) lists it. Copy a file to it, `Copy("A:/Home/Once.TC*","D:/");`, and read it on
   another computer.
9. **Keyboard layer.** Press Search, then type letters: they come out upper case. Press Search
   again. Top-row keys act as F1-F10.
10. **Touchpad.** `I2cRep;` Expected: an I2C controller with "SCL counts ... from ACPI" (or
    defaults), and the touchpad "Elan at 0x15 on I2C n: working" (or "HID over I2C"), its pad
    size, and a growing report count while you touch it. To see the pointer move:
    `"%d,%d\n",ms_hard.pos.x,ms_hard.pos.y;` before and after moving a finger. If it says
    "no answer", run `I2cScan(n);` with the bus number and report which addresses answer.
11. **Power.** `Reboot;` restarts; `PowerOff;` turns it off.

## Known gaps

- No USB hubs: only devices plugged straight into the Chromebook's ports.
- USB, SD and I2C are polled. A quick touchpad tap may be missed; there is no tap-to-click yet,
  only the pad's own click.
- The touchpad's interrupt line (a GPIO) isn't used: there is no GPIO driver.
- No lid switch, battery or keyboard backlight (the Chrome EC needs a driver), no audio, no Wi-Fi.
- eMMC: no HS200, no boot partitions, no TRIM.
