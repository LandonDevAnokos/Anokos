# Anokos manual

How the Anokos kernel and operating system work, for programmers who want to read or change the
code. Every page links to the real source files on GitHub. The pages are plain Markdown: read
them here, on GitHub, or on the website's documentation page.

If you're new, read [How Anokos is put together](overview.md) first, then
[The TerryC language](language.md). After that the pages can be read in any order.

## Start here

- [How Anokos is put together](overview.md): the design, the layers and where everything is.
- [The TerryC language](language.md): what's different from C, including the traps.
- [Building Anokos](build.md): the build stages, terryc (the compiler in Python), the optional
  VM build, and the fast test loop.

## The kernel

- [Booting](boot.md): from the boot loader to the terminal.
- [Memory](memory.md): the identity map, block pools, heaps and `MAlloc`.
- [Tasks and scheduling](tasks.md): `CTask`, `Yield`, `Spawn`, jobs and messages.
- [Interrupts and timers](interrupts.md): the IDT, IRQs, the timer and jiffies.
- [Multicore](multicore.md): starting the other cores and sending them work.
- [Exceptions and the debugger](exceptions.md): `try`/`catch`/`throw`, faults and `Dbg`.
- [Input and output](io.md): `Print`, the KeyDev chain, the raw console, keyboard and mouse.
- [Block devices and file systems](filesystem.md): drives, the image layout (`/System` and
  `/Home`), RedSea, FAT32 and the file API.
- [Drivers and hardware detection](drivers.md): `src/Drivers`, PCI, ACPI and its namespace,
  SMBIOS, the driver model, USB, SD and eMMC, I2C, machine profiles, power off and reboot.

## Machines

- [Dell Chromebook 3180](chromebook-3180.md): what works, firmware, booting from USB, the
  keyboard, the eMMC and a test checklist.

## The compiler

- [The compiler](compiler.md): from source to machine code, ahead of time or just in time.
- [Symbols, hash tables and loading](symbols.md): how names are found and binaries loaded.

## The system

- [The Anokos terminal](terminal.md): the full-screen terminal and line editor.
- [The desktop](desktop.md): the Gfx 2D library, the window system and the desktop environments
  (FdeFa, the default, and AnoDesk).
- [The ARM64 port](arm64.md): how the same kernel runs on ARM64 and the Raspberry Pi.

## Other documents

- [README](https://github.com/LandonDevAnokos/Anokos/blob/main/README.md),
  [BUILDING](https://github.com/LandonDevAnokos/Anokos/blob/main/docs/BUILDING.md),
  [ROADMAP](https://github.com/LandonDevAnokos/Anokos/blob/main/docs/ROADMAP.md) and
  [ARM64 status](https://github.com/LandonDevAnokos/Anokos/blob/main/docs/ARM64-PORT.md) in the repository.
- [Documentation/](https://github.com/LandonDevAnokos/Anokos/blob/main/Documentation/README.md): the help documents inherited
  from TempleOS, in DolDoc. They're kept in the repository, not in the image. Much of it still
  applies; where it and the code disagree, the code is right.

## Writing these pages

Each page explains one part of the system, names real functions and files, and links them on
GitHub. Where ARM64 differs, a page says so in an "On ARM64" note. The website renders a subset
of Markdown: headings, paragraphs, lists (one nesting level), fenced code, inline code, bold,
italic, links, tables, block quotes and rules. No HTML or images. To add a page, write the
Markdown file here and add it to the `PAGES` list in `docs/manual/index.html`.
