<p align="center">
  <img src="docs/assets/readme-banner.jpg" alt="Anokos" width="560">
</p>

<p align="center">
  <a href="https://github.com/LandonDevAnokos/Anokos/actions/workflows/build.yml"><img alt="Build" src="https://img.shields.io/github/actions/workflow/status/LandonDevAnokos/Anokos/build.yml?branch=main&style=for-the-badge&logo=github&label=build"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/LandonDevAnokos/Anokos?style=for-the-badge&logo=gnu&color=0b4ea8"></a>
  <br>
  <img alt="Repository size" src="https://img.shields.io/github/repo-size/LandonDevAnokos/Anokos">
  <a href="https://github.com/LandonDevAnokos/Anokos/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/LandonDevAnokos/Anokos?style=flat&color=d4a72c"></a>
  <a href="https://github.com/LandonDevAnokos/Anokos/forks"><img alt="Forks" src="https://img.shields.io/github/forks/LandonDevAnokos/Anokos?style=flat&color=8c959f"></a>
  <a href="https://github.com/LandonDevAnokos/Anokos/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/LandonDevAnokos/Anokos?color=4c1"></a>
  <a href="https://github.com/LandonDevAnokos/Anokos/issues"><img alt="Issues" src="https://img.shields.io/github/issues/LandonDevAnokos/Anokos?color=fe7d37"></a>
  <br>
  <a href="https://github.com/LandonDevAnokos/Anokos/releases/latest"><img alt="Download the latest release" src="https://img.shields.io/github/v/release/LandonDevAnokos/Anokos?style=for-the-badge&label=download&color=0b4ea8"></a>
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
in progress. It boots into FdeFa, a Windows 7 style desktop, and has a full-screen terminal for the
TerryC command line. The latest release is **Starved Rock 1.0.0**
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
| [`src/`](src/) | the operating system: kernel, drivers, boot loaders, compiler, system layer and desktop environments |
| [`tools/`](tools/) | build tools, including terryc, the TerryC compiler in Python |
| [`docs/`](docs/) | the [manual](docs/manual/), build guide, roadmap, release notes and website |
| [`Examples/`](Examples/) | TerryC programming examples |
| [`Documentation/`](Documentation/) | TempleOS's help pages in DolDoc, updated for Anokos names (not in the built image) |
| [`TempleOS/`](TempleOS/) | the original TempleOS ISO, kept unmodified |

## License

Anokos is licensed under the [GNU General Public License v2.0 only](LICENSE). It is derived from
TempleOS by Terry A. Davis, which he released into the public domain.
