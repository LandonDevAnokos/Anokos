<p align="center">
  <img src="docs/assets/readme-banner.webp" alt="Anokos" width="100%">
</p>

<p align="center">
  <a href="https://landondevanokos.github.io/Anokos/">Website</a> ·
  <a href="https://landondevanokos.github.io/Anokos/manual/">Docs</a> ·
  <a href="https://github.com/LandonDevAnokos/Anokos/releases/latest">Latest release</a> ·
  <a href="docs/ROADMAP.md">Roadmap</a> ·
  <a href=".github/CONTRIBUTING.md">Contributing</a>
</p>

**Anokos** (short for *Another Kernel/Operating System*) is an open-source operating system for
anyone to tinker with, build on, or use for everyday tasks. It is derived from TempleOS and brings
a fresh kernel architecture to the operating system scene.

Anokos has two aims: to show that anyone can create their own kernel and operating system, and to
honor the legacy of Terry A. Davis and his idea of a computer its owner fully controls, in the
spirit of the Commodore 64.

The kernel, compiler, drivers and desktop are written in **TerryC** (formerly HolyC). Anokos runs
on x86-64 PCs with a legacy BIOS or UEFI, from a CD, hard disk or USB drive, and an ARM64 port is
in progress. The latest release is **Starved Rock 1.0.0**
([release notes](docs/releases/starved-rock-1.0.0-notes.md)).

> [!NOTE]
> **About AI in Anokos:** Anokos was created and set up almost entirely by an AI (a large language
> model) under the direction of its maintainer. That is where it starts, not where it is headed:
> the goal is for Anokos to be improved and maintained mostly by people. AI is used now to lay the
> groundwork, and may later still help with bug reports, security reports and testing.
> [Contributions](.github/CONTRIBUTING.md) are welcome.

## Quick start

You need Python 3 to build Anokos, and [QEMU](https://www.qemu.org/) or
[VirtualBox](https://www.virtualbox.org/) to run it. Windows, Linux and macOS all work.

```sh
python tools/anokos_build.py all    # build the compiler, kernel and boot image (no VM needed)
python tools/anokos_build.py run    # boot it in a virtual machine
```

To run Anokos on a real PC, write `build/Anokos.img` to a USB drive. See
[BUILDING.md](docs/BUILDING.md) for details, UEFI and ARM64.

## Repository

| Folder | Contents |
| --- | --- |
| [`src/`](src/) | the operating system: kernel, drivers, boot loaders, compiler, system layer and desktop |
| [`tools/`](tools/) | build tools, including terryc, the TerryC compiler in Python |
| [`docs/`](docs/) | the [manual](docs/manual/), build guide, roadmap, release notes and website |
| [`Examples/`](Examples/) | TerryC programming examples |
| [`TempleOS/`](TempleOS/) | the original TempleOS ISO, kept unmodified |

## License

Anokos is licensed under the [GNU General Public License v2.0 only](LICENSE). It is derived from
TempleOS by Terry A. Davis, which he released into the public domain.
