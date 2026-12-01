# The Anokos terminal

Anokos has a full-screen, black-and-white text terminal drawn straight onto the framebuffer at
the display's native resolution, or in 80x25 VGA text mode when there is no framebuffer. With a
32-bit framebuffer Anokos starts the default desktop environment (FdeFa) from this terminal at
boot, and you come back to the terminal when you leave it. Without one, or with the desktop's
autostart off (`DeskAutoStart(OFF);` or a build with `--no-de-autostart`), Anokos boots to the
terminal. `Desktop;` starts the default desktop environment, and `Desktop("AnoDesk");` a named
one; see [the desktop](desktop.md). The TempleOS desktop (window manager, wallpaper, DolDoc
terminal windows and editor) and its graphics library were removed in Starved Rock 1.0.0. The
command line is still the TerryC compiler; only the screen and the line editor are new. The code is
[src/Anokos/Term.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Term.TC).

## When it starts

`src/StartOS.TC` calls `AnoTermStart` as its last step. With a VBE linear framebuffer
(`RLf_VBE` in `sys_run_level`, see [Booting](boot.md)) the terminal draws on it. Without one the
kernel has put the screen in 80x25 VGA text mode, and the terminal uses that (`term.text_mode`).

`AnoTermStart`:

1. sizes the text grid: from the kernel's `vbe` globals on the framebuffer (`term.cols=vbe.cols`,
   `term.rows=vbe.rows`; the kernel picks `vbe.scale` so text stays readable on large screens), or
   from `text.cols` and `text.rows` (80x25) in text mode, where it also hides the VGA hardware
   cursor;
2. allocates the character grid (`term.chars`), a dirty flag per row and, on the framebuffer, a
   one-line pixel buffer;
3. replaces the line editor: `fp_getstr2=&AnoGetStr2`, so every `GetStr` (including the command
   line) uses the terminal's editor;
4. hooks output with `KeyDevAdd(&AnoTermPutKey,&AnoTermPutS,TERM_PRIORITY,FALSE)`;
5. spawns two tasks: **Term Pump** (`AnoTermPumpTask`) and **Terminal** (`AnoTermTask`).

## Output: the KeyDev hook

Everything printed (`Print`, the `""` shortcut, `PutS`, `PutKey`) goes down the kernel's
keyboard-device chain, a list of handlers ordered by priority (see
[Input and output](io.md)). The terminal's handlers sit at `TERM_PRIORITY` (`0x50000000`): after
the input filter, before the raw console. They return `TRUE` (output consumed) while
`TermOwnsOutput` is true, that is while the terminal is active and the system isn't in debug mode.
In debug mode output falls through to the raw console, so the debugger still works, and the
terminal redraws everything afterwards. The debugger runs with interrupts off, so the pump task
may never see debug mode; it also redraws everything whenever the raw console's cursor
(`text.raw_col`) has moved since it last drew.

`TermPutChar` handles one character with the terminal lock held:

- printable characters go into the grid at the cursor (`TermRawChar`), wrapping at the edge;
- `\n`, `\r`, `\t` and backspace move the cursor;
- DolDoc commands (`$...$`) are collected; `$CL$` clears the screen, the visible text of links and
  text widgets (`$TX`, `$LK`, `$BT` ...) is shown, and the rest (colors, etc.) is dropped.

The grid is a ring buffer: `term.top` is the physical row shown at the top of the screen, so
scrolling clears one row and moves `top` instead of copying the whole screen.

## Drawing

Rows are drawn only when they change. `TermDirty(t,y)` marks a row, and `TermRender(t)` draws
dirty rows with `TermDrawRow`, which renders each character from the kernel font (`text.font`),
scaled by the terminal's `scale`, into a one-line pixel buffer and copies that line to the render
target `scale` times. The cursor is an inverted cell.

Each `CAnoTerm` has its own render target: `fb` (the top left pixel), `pitch` (bytes per pixel
row) and `scale`. For the full-screen terminal `term` they are `vbe.fb`, `vbe.pitch` and
`vbe.scale`. After drawing, `TermRender` calls the optional `drawn(t,y,h)` callback with the pixel
rows it changed; a window uses it to tell the compositor. While `paused` is set nothing is drawn
and the rows stay dirty, so the terminal is complete when it shows again.

In text mode `TermDrawRowText` copies the row into VGA text memory (`text.vga_text_alias`, two
bytes per cell: the character and an attribute). Text is white on black (`TERM_TEXT_ATTR`) and
the cursor cell is black on light gray (`TERM_TEXT_ATTR_CURSOR`). The VGA card draws the glyphs
with its own font.

While output is streaming, `TermMaybeRender` redraws at most `TERM_FPS` (30) times a second; the
pump task flushes the rest as soon as the printing task yields. This keeps big outputs fast.

## Input: the pump task

The Term Pump task loops every 15 ms:

```
  TaskKillDying            free tasks that died on core 0 (after boot)
  KbdMsHndlr(FALSE,FALSE)  turn keyboard bytes into scan codes
  KbdMsgsQue               send MSG_KEY_DOWN/UP to sys_focus_task
  blink the cursor every TERM_BLINK (0.5 s), render dirty rows
  Sleep(15)
```

If the focus task has died, focus goes back to the Terminal task. Outside the desktop there is
no window manager, so this task is what feeds the keyboard to programs and frees dead tasks on core 0 (other cores'
Seth tasks free their own). While `term.paused` is set (the desktop is running) the pump only
frees dead tasks: the desktop's window server is the input pump then.

## The line editor

`AnoGetStr2` replaces the DolDoc line editor for every `GetStr`. It remembers where the line
starts (`anchor_x`, `anchor_y`), reads keys with `GetKey`, and redraws the line with
`TermEditDraw` after each change.

| Key | Action |
| --- | --- |
| Left, Right, Home, End | move the cursor |
| Backspace, Delete | delete before / at the cursor |
| Up, Down | command history (`TERM_HIST_MAX`, 64 lines) |
| Esc, Ctrl+U | clear the line |
| Ctrl+L | clear the screen, keep the line |
| Enter | return the line (a `MAlloc`ed string) and add it to the history |

Lines are at most `TERM_LINE_MAX` (1024) characters.

## The command line

The Terminal task (`AnoTermTask`) sets itself as the focus task, changes to the home directory,
prints a banner with the release (`Anokos Starved Rock 1.0.0`, from `OS_RELEASE_NAME` and
`OS_RELEASE` in `src/Kernel/KernelA.TH`), and runs

```c
while (TRUE)
  UserTaskCont;
```

`UserTaskCont` (in `src/Kernel/KTask.TC`) starts the compiler in command-line mode
(`CCF_CMD_LINE|CCF_PMT`). Whenever the lexer needs more input, `CmdLinePmt` (in
`src/Compiler/CMisc.TC`) prints the current directory and `>` and reads a line with `GetStr`,
which is the terminal's editor. `ExeCmdLine` compiles and runs each statement as TerryC, the same
as the TempleOS command line. So `Dir;`, `Cd("/System/Kernel");` and `"%d\n",1+2;` all
work, and any function in the system can be called by name. Ctrl+Alt+C stops a running command.
`Ver;` (in `Term.TC`) prints the release, the kernel's compile time, how it booted, the display
mode and the number of CPU cores.

There is no text editor or sound, and the terminal has no graphics. `Ed`, `Man`, `E` and `Fix` print the source lines at
their target instead of opening an editor (`Ed` in `src/Anokos/DolDoc/DocLink.TC`), `Type` prints
a file, and `DocForm` asks for each field on its own line. TempleOS programs that draw (the
`Examples/Graphics` folder in the repository) don't run on Anokos. `Desktop;` starts the
default [desktop environment](desktop.md), which has its own windows and 2D library.

## On ARM64

The ARM64 kernel includes `Term.TC` itself (`src/Kernel/KernelArm64.PRJ`), because there's no
compiler on ARM64 yet to load it from StartOS. Differences, all in `#ifdef ARCH_ARM64` blocks:

- `AnoTermTask` runs `ArmShell` (in `src/Kernel/Arm64/KMain.TC`) instead of `UserTaskCont`: a
  line is matched against built-in commands (`Help`, `Cls`, `Ver`, `Mem`, `Tasks`, `Date`,
  `DrvrRep`, `SelfTest`, `Reboot`, `PowerOff`), typed like TerryC calls (`Mem;`, `Mem();` or `Mem`).
- Output is mirrored to the serial console (`TermRawChar` and the newline cases call
  `ArmSerPutChar`), and `TermSerEdit` redraws the line being edited on serial with VT100
  save/restore-cursor sequences. That makes the terminal usable from a terminal on the host.
- The keyboard is the serial console: `src/Drivers/Arm64/Keyboard.TC` turns its bytes into PS/2
  scan codes, so the pump task and line editor work unchanged.
- The framebuffer comes from ramfb (QEMU virt) or the VideoCore mailbox (Raspberry Pi), see
  [ARM64](arm64.md). With no framebuffer `AnoTermStart` returns at once (there is no VGA text
  mode), and the same shell runs on the serial console alone.

## Terminals in windows

There can be more terminals than the full-screen one. `TermNew(fb,pitch,cols,rows,scale,fg,bg)`
makes a terminal that draws anywhere, for example into a desktop window's surface, and
`TermAttach(t,task)` puts it in the list `term_lst` for a task. `TermOf(task)` picks the terminal
a task prints to: the one attached to the task or to the nearest of its parents, else `term`. The
KeyDev hooks (`AnoTermPutKey`, `AnoTermPutS`), `Cls` and the line editor `AnoGetStr2` all use
`TermOf(Fs)`, so a shell task attached to a window terminal prints and edits there and nothing
else changes. Whoever owns such a terminal calls `TermTick(t)` regularly (it blinks the cursor
when `focused` is set and draws what changed), and `TermDel(t)` when it is done. The desktop's
Terminal app is built this way; see [the desktop](desktop.md#apps).

Before its first prompt, the Terminal task calls `fp_term_autorun` if it is set.
`DeskEnvAutoRun` in
[src/Anokos/DeskEnv.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/DeskEnv.TC)
uses it: it reads the `Anokos/Desktop` registry entry and starts the default desktop
environment when autostart is on and there is a 32-bit framebuffer.

## Changing it

- Colors: `term.fg` and `term.bg` (0x00RRGGBB) are set in `AnoTermStart`; in text mode,
  `TERM_TEXT_ATTR` and `TERM_TEXT_ATTR_CURSOR`.
- Text size: `vbe.scale` is set where the framebuffer is set up (`SysGrInit` in
  `src/Kernel/KMain.TC`; `ArmVideoInit` on ARM64).
- New editor keys: add a case to the `switch (sc.u8[0])` (scan codes) or `switch (ch)` (ASCII)
  in `AnoGetStr2`.
- Mind the lock: functions named `...NoLock` and `TermPutChar` expect `TermLock(t)` to be held.
  Every terminal has its own lock.
