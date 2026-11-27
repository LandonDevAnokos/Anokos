# The desktop: Gfx, windows and xfdesktop

Anokos's first desktop environment is three layers, each in its own folder of the system layer
and compiled at boot after the terminal (see `src/Anokos/MakeAnokos.TC`):

| Layer | Folder | What |
| --- | --- | --- |
| Gfx | [src/Anokos/Gfx](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Gfx) | 2D drawing on 32-bit surfaces, images, a compositor and the display backend |
| Wnd | [src/Anokos/Wnd](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Wnd) | overlapping windows, the mouse cursor, focus and input routing |
| Desktop | [src/Anokos/Desktop](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Desktop) | wallpaper, desktop icons, menus, panel, and the Terminal and Files apps |

The system still boots to [the full-screen terminal](terminal.md). Type `Desktop;` to start the
desktop; choose **Leave Desktop** in its menu to get the terminal back. None of this uses
TempleOS's graphics (`CDC`, `Gr*`, sprites) or window manager (`WinMgr`, `Win`, `Menu`, `Ctrls`).

## Gfx: the 2D library

### Surfaces

A `CGfxSurf` (in `GfxDefs.TC`) is a block of `U32` pixels, `0x00RRGGBB`, or `0xAARRGGBB` for
images with transparency:

```c
public class CGfxSurf
{
  I64 w,h,stride,         //stride: pixels per row
      cx0,cy0,cx1,cy1,    //clip rectangle
      flags;
  U32 *px;
  U8  *be_data;           //for the backend (a GPU texture, ...)
};
```

`GfxSurfNew(w,h)` makes one (pixels zeroed, from Adam's heap by default so other tasks can read it);
`GfxSurfDel` frees it. `GfxSurfView(&v,parent,x,y,w,h)` makes `v` a window onto part of another
surface, sharing its pixels: a window's client area is a view of the window's surface.

Every primitive clips to the surface's clip rectangle (`GfxClipSet`, `GfxClipAll`). The main ones,
in `GfxPrim.TC`:

| Function | Does |
| --- | --- |
| `GfxFill`, `GfxClear` | solid rectangle, one `MemSetU32` per row |
| `GfxBlend` | shade a rectangle with a color at alpha 0..255 (`GfxMix` blends two colors) |
| `GfxFrame`, `GfxHLine`, `GfxVLine`, `GfxLine` | outlines and Bresenham lines |
| `GfxRoundRect`, `GfxRoundFrame`, `GfxCircle` | rounded shapes, optionally see-through |
| `GfxGradV`, `GfxGradH` | gradients |
| `GfxBlit` | copy a rectangle, one `MemCpy` per row (forward only: not within one surface) |
| `GfxBlitAlpha`, `GfxBlitTint` | copy an image with alpha; tinted, for selected icons |
| `GfxScale` | nearest-pixel resize into a new surface |
| `GfxChar`, `GfxText`, `GfxTextFit`, `GfxTextShadow`, `GfxTextW` | text in the kernel's 8x8 font (`text.font`) at an integer scale |

Text uses `gfx.ui_scale` (equal to `vbe.scale`) for titles and menus and `gfx.sm_scale` (one less,
at least 1) for small text such as icon labels and terminal windows.

### Images

`GfxImg.TC` has two simple formats:

- **Text images**, for icons kept in source code. A palette string has one 9-char entry per color,
  a key character and 8 hex digits `AARRGGBB`; the pixel string has `w*h` key characters.
  `GfxImgTxt(16,16,pal,pix)` builds the surface. The desktop's icons are 16x16 text images in
  `Desktop/DeskArt.TC`, scaled up with `GfxScale`.
- **GFX files**: `"GFX1"`, `I32` width and height, then the pixels. `GfxImgLoad` and
  `GfxImgSave` read and write them; `GfxScrnShot("~/Shot.GFX.Z")` saves the screen. A `.Z` name
  makes RedSea compress the file.

### The compositor

Drawing code never touches the framebuffer. It draws into surfaces and marks what changed with
`GfxDirty(x,y,w,h)` (screen coordinates). `GfxDirty` merges the rectangle into a list of up to
`GFX_DIRTY_MAX` (32); when the list is full everything becomes one rectangle.

Once per frame `GfxUpdate` (in `GfxComp.TC`) takes the list and, for each rectangle, clips the
frame surface `gfx.scrn` to it and calls `gfx.compose` (the window system's `WndCompose`) to
redraw that region. Then it draws the mouse cursor into the frame, saving the pixels under it,
hands every changed region to the backend's `present`, and puts the saved pixels back. So the
frame never contains the cursor between frames, and moving the cursor only presents its old and
new rectangles.

### The backend boundary

The display is reached only through a `CGfxBackend`:

```c
public class CGfxBackend
{
  U8   name[32];
  I64  w,h;
  U0   (*present)(CGfxSurf *frame,I64 x,I64 y,I64 w,I64 h); //required
  U0   (*flush)();
  Bool (*fill)(CGfxSurf *s,I64 x,I64 y,I64 w,I64 h,U32 c);
  Bool (*blit)(CGfxSurf *d,I64 dx,I64 dy,CGfxSurf *s,I64 sx,I64 sy,I64 w,I64 h);
  Bool (*surf_alloc)(CGfxSurf *s);
  U0   (*surf_free)(CGfxSurf *s);
  Bool (*cursor_set)(CGfxSurf *img,I64 hot_x,I64 hot_y);
  U0   (*cursor_move)(I64 x,I64 y,Bool show);
  U0   (*shutdown)();
};
```

Only `present` is required. The software backend (`GfxSoftBackend`) keeps the frame in RAM and its
`present` copies the region to `vbe.fb` row by row, stepping by `vbe.pitch`. A GPU driver would
call `GfxInit(&its_backend)` instead and can take over, one hook at a time:

- `surf_alloc`/`surf_free` put surfaces in video memory (setting `GFXSF_DEV` and `be_data`);
- `fill` and `blit` do the work on the GPU; `GfxFill` and `GfxBlit` call them first and fall back to
  the CPU when a hook is `NULL` or returns `FALSE`;
- `cursor_set`/`cursor_move` use a hardware cursor, and the compositor stops drawing one;
- `present` can become a page flip or a copy from a GPU-side frame, and `flush` a fence.

Code above Gfx (windows, desktop, apps) only uses surfaces and `GfxDirty`, so it doesn't change.
Primitives that read pixels on the CPU (`GfxBlend`, `GfxBlitAlpha`, text) would need hooks of their
own, or a CPU-visible mapping, before surfaces can live only in video memory.

## Wnd: the window system

### Windows

A `CWnd` (in `Wnd/Wnd.TC`) has an outer rectangle on the screen, its own surface for the whole
window (title bar, border and client area), a `client` view of that surface for the app, an owner
task and flags:

| Flag | Meaning |
| --- | --- |
| `WNDF_DECOR` | title bar, border, minimize and close buttons |
| `WNDF_BOTTOM`, `WNDF_TOP`, `WNDF_POPUP` | stacking layer: the desktop, the panel, menus |
| `WNDF_MOUSE` | the owner wants mouse messages |
| `WNDF_NOFOCUS` | never gets the keyboard (the panel) |
| `WNDF_HIDDEN` | minimized |
| `WNDF_SHADOW` | soft drop shadow |
| `WNDF_CLOSE_MSG` | the close button sends `WND_MSG_CLOSE`; otherwise it kills the owner task |
| `WNDF_NOLIST` | not on the panel or in the window list |

An app makes a window and draws into its client area:

```c
CWnd *w=WndNew("Hello",WND_AUTO,WND_AUTO,320,200);
CWndEvt e;
GfxText(&w->client,8,8,"Hello",0x5B2C91,2);
WndUpdate(w);                  //or WndDirty(w,x,y,w,h) for part of it
do WndEvtGet(&e);
while (e.code!=WND_MSG_CLOSE && e.code!=MSG_KEY_DOWN);
WndDel(w);
```

Because each window keeps its own pixels, moving, raising or uncovering a window never asks the
app to redraw. The window list `wnd.z` is ordered bottom to top, in four ranks (bottom, normal,
top, popup); `WndCompose` finds the top window that covers the whole region, blits from there up,
and draws shadows under the windows that have them. The surfaces live in Adam's heap; a window
whose owner task dies is closed by the server (`WndReap`), which compares the task number so a
reused `CTask` doesn't fool it.

### The server and input

`WndStart` starts Gfx and spawns the **Window Server** task (`WndSrvTask` in `WndSrv.TC`). While it
runs, the full-screen terminal sets `term.paused`, so its pump task stops reading the keyboard and
the server is the input pump. Every `WND_FRAME_MS` (10 ms) it:

1. decodes PS/2 mouse packets from `ms_hard.fifo2` one at a time (the IRQ only queues whole
   packets), so a click shorter than a frame isn't lost;
2. calls `KbdMsHndlr(FALSE,TRUE)`, as the old window manager did, for the keyboard and for mice the
   kernel has to poll, and picks up any motion the kernel decoded from `ms_hard.prescale`;
3. turns each report into `WndMsInput(dx,dy,dz,l,r,m)`: the cursor moves by the packet's
   motion (doubled for fast moves) inside the real screen size, not TempleOS's 640x480 `ms`;
4. sends keys from `kbd.scan_code_fifo` to the focus window's task as `MSG_KEY_DOWN`/`MSG_KEY_UP`,
   after taking its own shortcuts;
5. closes windows of dead tasks, calls `wnd.tick` (the desktop flushes terminal windows there) and
   runs `GfxUpdate`. While the debugger is active it doesn't draw, and redraws everything after.

`WndMsInput` is public, so a test can drive the pointer without a mouse.

Clicking a window raises it and gives it the keyboard (`WndFocus` also sets `sys_focus_task`, so
Ctrl+Alt+C breaks the program in the focused window). The title bar drags the window; its buttons
minimize and close it. Messages to the owner carry the client coordinates packed in `arg1` and the
`CWnd` in `arg2`; `WndEvtGet` decodes them into a `CWndEvt`:

| Code | When |
| --- | --- |
| `MSG_KEY_DOWN` | a key, for the focus window (`ch`, `sc`) |
| `MSG_MS_MOVE` | the pointer moved over the window, or anywhere while a button pressed in it is held |
| `MSG_MS_L_DOWN`, `MSG_MS_L_D_DOWN`, `MSG_MS_L_UP` | left button, double click within `ms.dbl_time` |
| `MSG_MS_R_DOWN`, `MSG_MS_R_UP`, `WND_MSG_M_DOWN`, `WND_MSG_M_UP` | right and middle buttons |
| `WND_MSG_WHEEL` | wheel steps in `x` |
| `WND_MSG_CLOSE` | close button, Alt+F4, or a click outside a popup |
| `WND_MSG_CMD` | `WND_CMD_MENU`, `WND_CMD_CONTEXT`, `WND_CMD_TERM` from shortcuts |

Shortcuts the server keeps: **Alt+Tab** (next window), **Alt+F4** (close), the **Windows key** or
**Ctrl+Esc** (`WND_CMD_MENU` to the desktop), the **Menu key** or **Shift+F10**
(`WND_CMD_CONTEXT` to the focus window).

## The desktop

`Desktop` (in `Desktop/Desktop.TC`) checks for a 32-bit framebuffer, reads the settings, starts the
window system, pauses the full-screen terminal and spawns the **Desktop** task, then waits. When
the desktop asks to quit it kills the tasks that own windows, stops the server and gives the screen
back to the terminal (or reboots or powers off).

The design follows [xfdesktop](https://gitlab.xfce.org/xfce/xfdesktop), Xfce's desktop manager.
The Desktop task owns two windows: the desktop itself (bottom layer, full screen) and the panel
(top layer).

- **Wallpaper.** Generated in `DeskWallMake`: a vertical gradient with a soft glow, plain
  gradients, solid colors, or `~/Wallpaper.GFX` stretched to the screen. The default is "Anokos",
  deep purple with a lavender glow. **Change Wallpaper...** in the menu picks one (with color
  swatches).
- **Icons.** Launchers for Terminal, Home and File System, then the folders and files in
  `~/Desktop`, laid out in columns from the top left like xfdesktop's icon view, with labels on up
  to two lines. Click selects, Ctrl+click toggles, dragging on the wallpaper draws a rubber band that
  selects the icons it touches, double click opens, and dragging an icon drops it in the grid slot
  under the pointer (an icon already there swaps places). **Arrange Desktop Icons** sorts them
  (launchers, folders, files, by name); **Reload Desktop Folder** reads `~/Desktop` again.
- **Keyboard.** Arrows move between icons, Enter opens, Space toggles, Ctrl+A selects all, Esc
  clears, F5 reloads. The Menu key opens the menu of the selected icon.
- **Right-click menu.** Open Terminal, Open Home Folder, File System, Arrange Desktop Icons, Reload
  Desktop Folder, Change Wallpaper, Window List, Start at Boot, About Anokos, Leave Desktop, Reboot
  and Power Off (the last two ask first). On an icon: Open, Run in Terminal (TerryC files), Open
  Terminal Here (folders) and Properties.
- **Window list.** Middle click on the desktop or the panel (or Window List in the menu) lists the
  open windows, minimized ones in brackets, and Show Desktop.
- **Panel.** The **Anokos** button opens the main menu, then a button per window (click to focus or
  minimize, right click for Restore/Minimize/Close), and a clock on the right.

Opening a file (`DeskOpen`): folders open in a Files window, `.TC` and other TerryC files and
text files (`.DD`, `.TXT`, ...) are shown in a Terminal window with `"%F"`, Run executes a
TerryC file with `#include`, and `.GFX` images open in an image viewer.

### Apps

Each app is a task with one window, in `Desktop/DeskApps.TC`:

- **Terminal** (`DeskTermNew`, Ctrl+Alt+T): a `CAnoTerm` from `TermNew` that draws into the window's
  client surface, attached to the shell task with `TermAttach`. The shell runs `UserTaskCont`
  like the full-screen terminal, so it is the same TerryC command line and line editor. `Exit;`
  or the close button ends it. See [the terminal](terminal.md#terminals-in-windows).
- **Files** (`DeskFilesNew`): a list view of one folder, folders first, with size and date. Double
  click or Enter opens, Backspace or the Up button goes to the parent, the wheel scrolls, and the
  right-click menu has Open Terminal Here.
- **Message boxes** (`DeskMsgBox`): About Anokos, Properties and confirmations.

### Settings

The settings are in the registry under `Anokos/Desktop` (`desk_cfg.wall` and
`desk_cfg.autostart`). `DeskWallpaper(i)` changes the wallpaper and `DeskAutoStart(ON)` (or **Start
at Boot** in the menu) makes Anokos start the desktop at boot: the full-screen terminal calls
`fp_term_autorun` before its first prompt, and the desktop sets it to `DeskAutoRun`. Leaving the
desktop still returns to the terminal. On a read-only boot disc the registry can't be saved.

### Power off

**Power Off** uses ACPI sleep state S5 (`DeskAcpiPowerOff`): it finds the FADT through the RSDT,
reads `\_S5`'s sleep type from the DSDT, switches the chipset to ACPI mode if needed and writes
`PM1a_CNT`. With 2 GiB of RAM or less the kernel's code heap covers the ACPI tables at the top of
memory (see the bugs below), so when the DSDT can't be read it uses the known values of VirtualBox
(5) and QEMU (0), and otherwise reports that power off isn't available.

## Known limits and bugs

- Windows can't be resized or maximized yet, and there are no workspaces.
- Compared with xfdesktop: no trash, removable-drive or launcher (`.desktop`) icons, no file
  operations (create, rename, copy, delete, drag and drop), no icon size or font settings, no
  per-monitor layouts, icon positions aren't saved, and wallpapers can't be cycled.
- Output from tasks that aren't started from a terminal window goes to the full-screen terminal,
  which shows it when you leave the desktop.
- The kernel puts all RAM below `BIOSTotalMem` in the code heap when there is 2 GiB or less
  (`BlkPoolsInit` in `src/Kernel/Mem/BlkPool.TC`), including the E820 ACPI ranges, so the ACPI
  tables can be overwritten. This came from TempleOS.
- `Kill(task,,TRUE)` (just break) calls `Break`, which breaks the calling task, not `task`. Also
  from TempleOS.
