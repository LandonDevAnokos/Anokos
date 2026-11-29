<p align="center">
  <img src="docs/assets/logo.png" alt="Anokos logo: a steaming bowl of chili" width="220">
</p>

<h1 align="center">Anokos</h1>

<p align="center">
  An open-source operating system descended from TempleOS.<br>
  <a href="https://landondevanokos.github.io/Anokos/">Website</a> ·
  <a href="https://landondevanokos.github.io/Anokos/manual/">Docs</a> ·
  <a href="https://landondevanokos.github.io/Anokos/code-map/">Code City</a> ·
  <a href="docs/ROADMAP.md">Roadmap</a> ·
  <a href=".github/CONTRIBUTING.md">Contributing</a>
</p>

Anokos boots straight into a full-screen terminal at your display's native resolution, with a
desktop one command away (`Desktop;`). Everything, from the kernel and compiler to the apps and the
command line, is written in **TerryC** (formerly HolyC) and compiled by the system itself. It runs
on x86-64 PCs with a legacy BIOS or UEFI, from a CD, hard disk or USB drive. An ARM64 port boots
to the terminal on QEMU and the emulated Raspberry Pi 3 and 4, see [ARM64-PORT.md](docs/ARM64-PORT.md), and
PowerPC is planned.

**Latest release: Starved Rock 1.0.0.** It builds without a virtual machine, boots on BIOS and
UEFI, adds PCI/ACPI hardware detection, USB, eMMC and touchpad drivers for the Dell Chromebook
3180, and a first desktop. See the [release notes](docs/releases/starved-rock-1.0.0-notes.md).

> [!NOTE]
> **AI notice:** All work on Anokos so far, including the code, build tools, documentation and
> website, has been done by an AI (a large language model) under the direction of the project's
> maintainer. Human contributions are wanted and appreciated far more. If you can review, test,
> fix or build anything, please [get involved](.github/CONTRIBUTING.md).

## Quick start

You need Python 3 to build, and [QEMU](https://www.qemu.org/) (or
[VirtualBox](https://www.virtualbox.org/) on an x86-64 host) to boot it. Windows, Linux and macOS
hosts all work.

```sh
python tools/anokos_build.py all    # build the compiler, kernel, build/Anokos.ISO and build/Anokos.img (no VM needed)
python tools/anokos_build.py run    # boot it in a virtual machine
python tools/anokos_build.py run --firmware efi --medium img   # UEFI, from a disk

python tools/anokos_build.py arm64      # compile the ARM64 kernel
python tools/anokos_build.py run-arm64  # boot it in qemu-system-aarch64 (--board virt, rpi3 or rpi4)
```

The compiler is built by terryc, a port of the TerryC compiler to Python
([tools/terryc](tools/terryc/README.md)) that produces the same binaries as the compiler inside
Anokos.

`build/Anokos.img` (the same bytes as the ISO) boots from a USB drive or hard disk with a legacy BIOS
or UEFI. See [BUILDING.md](docs/BUILDING.md) for writing it to a USB drive, how the build works and how to
boot on real hardware.

## What's in the repository

- [`src/`](src/): the operating system: `Kernel/`, `Drivers/`, `Boot/` (BIOS and UEFI loaders),
  `Compiler/`, the `Anokos/` system layer (including the terminal and the desktop), `Apps/` and
  `Doc/`
- [`Examples/`](Examples/): TerryC programming examples (formerly the OS's `/Demo` folder)
- [`tools/`](tools/): build tools, including terryc
- [`docs/`](docs/): the documentation and the website:
  - [`docs/manual/`](docs/manual/): the manual on how the kernel and OS work
  - [`BUILDING.md`](docs/BUILDING.md), [`ROADMAP.md`](docs/ROADMAP.md),
    [`ARM64-PORT.md`](docs/ARM64-PORT.md) and [`CREDITS.md`](docs/CREDITS.md)
  - [`docs/releases/`](docs/releases/): release plans and release notes
  - `index.html`, `history.html` and `code-map/`: the website and Code City
- [`TempleOS/`](TempleOS/): the original TempleOS ISO, kept unmodified

## Roadmap

1. ~~TerryC language rename~~ (done)
2. ~~PCI and PCI Express support~~ (done in Starved Rock 1.0.0, except MSI)
3. Ring 3 (user mode)
4. GPU and graphics support (started: a 2D library and desktop on the framebuffer)
5. Multi-architecture support: ARM64 (Raspberry Pi; boots to the terminal) and ppc64 (Power Mac G5)

Details are in [ROADMAP.md](docs/ROADMAP.md).

## License

Anokos is licensed under the [GNU General Public License v2.0 only](LICENSE). It is derived from TempleOS by Terry A. Davis, which he released into the public domain.
