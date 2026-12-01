# Credits

Anokos is derived from [TempleOS](https://en.wikipedia.org/wiki/TempleOS), written by Terry A.
Davis and released into the public domain. Almost all of the kernel, compiler and system layer
started as his work.

Terry's own credits list (TempleOS's `Doc/Credits.DD`) was removed from the OS with his other
personal writings. These are the third-party sources it named for code and data that are still in
Anokos:

| Part of Anokos | Source |
| --- | --- |
| Standard font, [`src/Kernel/FontStd.TC`](../src/Kernel/FontStd.TC) | Taken from [FreeDOS](https://www.freedos.org); public domain |
| Cyrillic font, [`src/Kernel/FontCyrillic.TC`](../src/Kernel/FontCyrillic.TC) | Taken from an OrientDisplay Cyrillic font chart |
| ATA register and command definitions (`ATA_*` in [`src/Kernel/KernelA.TH`](../src/Kernel/KernelA.TH)) | Originally from Linux, later checked against the ATA specification |
| Heap allocator, [`src/Kernel/Mem/MAllocFree.TC`](../src/Kernel/Mem/MAllocFree.TC) | Adapted from an algorithm Terry saw at Ticketmaster (VAX operating system) |
| LZW compression, [`src/Kernel/Compress.TC`](../src/Kernel/Compress.TC) | From a magazine article; implemented by Terry at Ticketmaster |
| Adaptive step-size Runge-Kutta solver, [`src/Anokos/AMathODE.TC`](../src/Anokos/AMathODE.TC) | Adapted from *Numerical Recipes in C* |
| Random number generator | Donald Knuth's linear congruential generator constants |
| PCI device list, [`src/Misc/PCIDevices.DD`](../src/Misc/PCIDevices.DD) | The PCI ID database at pcidatabase.com |
| Autocomplete dictionary, [`src/Anokos/AutoComplete/`](../src/Anokos/AutoComplete/) | Webster's Dictionary from Project Gutenberg |

The AnoDesk desktop environment
([`src/DesktopEnvironments/AnoDesk/`](../src/DesktopEnvironments/AnoDesk/)) follows the design of
[xfdesktop](https://gitlab.xfce.org/xfce/xfdesktop), the desktop manager of the
[Xfce](https://xfce.org) project (GPL-2.0-or-later): its icon view layout and label wrapping,
rubber-band selection, the right-click desktop menu, the window list on the middle button, Arrange
Desktop Icons and the wallpaper settings. The code is new TerryC, written with xfdesktop's source
as the reference. Thanks to the Xfce developers.

The anti-aliased fonts in [`src/Anokos/Fonts/`](../src/Anokos/Fonts/) (`Sans.FNT` and
`SansBold.FNT`), which the desktop environments use, are rendered from
[DejaVu Sans](https://dejavu-fonts.github.io) by `tools/mkfont.py`. DejaVu is based on Bitstream
Vera and includes glyphs from the Arev fonts. It is under the Bitstream Vera license, with the
DejaVu changes in the public domain; the full license is in
[`src/Anokos/Fonts/DejaVu-License.TXT`](../src/Anokos/Fonts/DejaVu-License.TXT).

The Wi-Fi driver ([`src/Drivers/Net/BrcmFmac.TC`](../src/Drivers/Net/BrcmFmac.TC)) follows
Linux's `brcmfmac` driver (ISC license) for the chip's bring-up order, the msgbuf ring protocol and
the firmware commands. The code is new TerryC. The BCM43602 firmware in
[`src/Firmware/`](../src/Firmware/) is Broadcom's, taken unchanged from
[linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git) and
redistributed under Broadcom's licence in
[`src/Firmware/LICENCE.broadcom_bcm43xx`](../src/Firmware/LICENCE.broadcom_bcm43xx).

FAT32 is Microsoft's file system. FreeDOS is a trademark of Jim Hall. Other names are trademarks of
their owners.
