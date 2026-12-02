# Desktops: Gfx, windows, FdeFa and AnoDesk

Anokos's graphical desktops are built in layers. Gfx and Wnd are part of the system layer
(compiled at boot by `src/Anokos/MakeAnokos.TC`); the desktop environments on top of them are
separate folders, and the build chooses which ones go in the image.

| Layer | Folder | What |
| --- | --- | --- |
| Gfx | [src/Anokos/Gfx](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Gfx) | 2D drawing on 32-bit surfaces, alpha and blur, fonts, images (GFX, JPEG), a compositor and the display backend |
| Wnd | [src/Anokos/Wnd](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Wnd) | overlapping windows, glass, resizing, the mouse cursor, focus and input routing |
| Desktop environments | [src/DesktopEnvironments](https://github.com/LandonDevAnokos/Anokos/blob/main/src/DesktopEnvironments) | FdeFa and AnoDesk, registered with [DeskEnv.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/DeskEnv.TC) |

Anokos boots into the default desktop environment (FdeFa) when there is a 32-bit framebuffer,
and into [the full-screen terminal](terminal.md) otherwise. Leaving a desktop returns to the
terminal, where `Desktop;` starts it again. None of this uses TempleOS's graphics (`CDC`, `Gr*`,
sprites) or window manager (`WinMgr`, `Win`, `Menu`, `Ctrls`).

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

`GfxSurfNew(w,h)` makes one (pixels zeroed, from the Anokos task's heap by default so other tasks can read it);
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
  `GfxImgTxt(16,16,pal,pix)` builds the surface. AnoDesk's icons are 16x16 text images in
  `DeskArt.TC`, scaled up with `GfxScale`. FdeFa's icons are GFX files.
- **GFX files**: `"GFX1"`, `I32` width and height, then the pixels. `GfxImgLoad` and
  `GfxImgSave` read and write them; `GfxScrnShot("~/Shot.GFX.Z")` saves the screen. A `.Z` name
  makes RedSea compress the file.

### Alpha, glass and scaling

The primitives in `GfxPrim.TC` write `0x00RRGGBB`. Surfaces that are composed with their alpha
channel (glass windows, panels with round corners) use the `A` versions in `GfxFx.TC`, which take
`0xAARRGGBB` colors and keep the alpha channel: `GfxFillA`, `GfxGradVA`, `GfxPutA`, `GfxBlitOver`
and `GfxOver` (straight, not premultiplied, alpha). `GfxRRect` fills a rounded rectangle with a
vertical gradient and smooth corners (each corner pixel is sampled 4x4), `GfxRRectLine` draws its
outline. `GFXM_SET` replaces pixels, `GFXM_OVER` composites over them.

`GfxBlur(s,x,y,w,h,r,passes)` is a box blur done in place with running sums, rows then columns;
two passes look close to a Gaussian. Pixels outside the rectangle aren't read, so its edges are
extended. `GfxBlurRGB` is the same for callers that use only red, green and blue (the glass): when
a GPU driver sets `fp_gfx_blur_rgb`, it blurs on the GPU, which may blur alpha too and declines
small rectangles (see [GPU](drivers.md#gpu)). `GfxScaleSmooth` resizes with bilinear filtering and `GfxScaleCover` fills a size the
way a wallpaper does (keeps the aspect ratio and cuts the sides that stick out).

### Fonts

`GfxFont.TC` draws anti-aliased proportional text. The fonts are DejaVu Sans, regular and bold,
in `src/Anokos/Fonts` (`Sans.FNT`, `SansBold.FNT`, license in `DejaVu-License.TXT`).
[tools/mkfont.py](https://github.com/LandonDevAnokos/Anokos/blob/main/tools/mkfont.py) renders them with Pillow into AFN1 files: for each pixel
size from 10 to 36, the metrics and an 8-bit coverage bitmap per character (32 to 126).
`GfxFontGet(px,bold)` returns the nearest size, loaded once. `GfxFontText` draws one line (cut with
"..." past `max_w`), `GfxFontW` measures, and `GfxFontGlow` draws text with a soft halo, the
Windows 7 title bar look. Pass `keep_a=TRUE` when drawing on a surface with alpha.

### JPEG

`GfxJpeg.TC` decodes baseline JPEG files: Huffman coding, any sampling factors (4:2:0, 4:4:4,
...), restart markers, gray or YCbCr, with an integer IDCT. Progressive JPEGs return `NULL`.
`GfxImgRead(filename)` opens a JPEG or a GFX file, told apart by the first bytes.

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
and draws shadows under the windows that have them. The surfaces live in the Anokos task's heap; a window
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

### Glass, themes and resizing

These are what FdeFa uses; AnoDesk works as before without them.

- **Glass.** A window with `WNDF_GLASS` is composed with its alpha channel: alpha 255 is opaque,
  0 is see-through (round corners), and anything between mixes the pixel over a blurred copy of
  what is below it. With `WNDF_DECOR` only the decorations are glass and the client area is
  opaque. The blur radius is `wnd.blur` (0 turns glass off). Because a blur near the edge of a
  dirty region needs pixels outside it, `WndCompose` composes a region grown by
  `wnd.glass_pad` into a scratch frame and copies the dirty region back.
- **Themes.** A desktop environment can set `wnd.decor` (draws a window's decorations) and
  `wnd.part` (says which part of a window a point is on: client, title, close, minimize,
  maximize, border), plus the metrics `wnd.border`, `wnd.title_h`, `wnd.shadow` and
  `wnd.shadow_a`. `WndNew(...,ext_top)` adds glass below the title bar that the owner draws in
  (File Explorer's address bar); the decorations call the window's `ext_draw` after drawing the
  glass.
- **Resizing.** A window with `WNDF_RESIZE` can be resized from its edges and maximized (button or
  double click on the title bar) into the work area `wnd.work_x0..work_y1`. The server doesn't
  resize the surface itself, because the owner task draws into it: it sends `WND_MSG_SIZE` with the
  new client size in `e.x`, `e.y`, and the owner calls `WndResize(w,e.x,e.y)` and redraws. The
  server asks again only after the owner answered, so a slow app doesn't fall behind.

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
| `WND_MSG_CMD` | `WND_CMD_MENU`, `WND_CMD_CONTEXT`, `WND_CMD_TERM`, `WND_CMD_TASKS` from shortcuts |

Shortcuts the server keeps: **Alt+Tab** (next window), **Alt+F4** (close), the **Windows key** or
**Ctrl+Esc** (`WND_CMD_MENU` to the desktop), **Ctrl+Shift+Esc** (`WND_CMD_TASKS` to the desktop:
the task manager), the **Menu key** or **Shift+F10** (`WND_CMD_CONTEXT` to the focus window).

## Desktop environments

Like Linux, Anokos can have more than one desktop environment. Each is a folder in
`src/DesktopEnvironments` (`/System/DesktopEnvironments` in the image) with a `Load.TC` that
compiles it and registers it:

```c
DeskEnvAdd("FdeFa","Fancy Desktop Environment For Anokos (Aero glass)",&FdeFaStart);
```

[DeskEnv.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/DeskEnv.TC) keeps the list. `Desktop;` starts the default one,
`Desktop("AnoDesk");` another, `DeskEnvList;` lists them, `DeskEnvDefault("AnoDesk");` changes the
default and `DeskAutoStart(OFF);` makes Anokos boot to the terminal. Those two are saved in the
registry under `Anokos/Desktop`; the full-screen terminal calls `fp_term_autorun` before its first
prompt, and `DeskEnvAutoRun` starts the default desktop there.

`tools/anokos_build.py` chooses what goes in the image and writes
`/System/DesktopEnvironments/Load.TC`, which `StartOS.TC` includes:

```sh
python tools/anokos_build.py all                          # all of them, FdeFa the default
python tools/anokos_build.py all --de FdeFa               # only FdeFa
python tools/anokos_build.py all --de AnoDesk --no-de-autostart
python tools/anokos_build.py all --de none                # no desktop: the terminal only
```

To add one, make a folder with a `Load.TC` that calls `DeskEnvAdd`, and draw with Gfx and Wnd.

## FdeFa

FdeFa, the Fancy Desktop Environment For Anokos, is the default. It looks like Windows 7 with Aero
glass, with one difference: the start button sits at the right end of the taskbar, in the bottom
right corner. The code is in
[src/DesktopEnvironments/FdeFa](https://github.com/LandonDevAnokos/Anokos/blob/main/src/DesktopEnvironments/FdeFa).
It is developed in its own repository, [AnokosFdeFa](https://github.com/LandonDevAnokos/AnokosFdeFa),
whose `tools/sync.py` keeps the two copies the same and `tools/try.py` builds and boots Anokos
with it.

| File | What |
| --- | --- |
| `FdeDefs.TC` | globals, the UI scale, fonts, the icon cache, file types, settings |
| `FdeFrame.TC` | the Aero window frame (`wnd.decor`, `wnd.part`) and the theme |
| `FdeMenu.TC` | popup menus |
| `FdeApps.TC` | message boxes, buttons, Terminal, Photo Viewer, opening files |
| `FdeNote.TC` | Notepad |
| `FdeExpl.TC` | File Explorer |
| `FdeWifi.TC` | the Wi-Fi window and the tray's signal bars |
| `FdeSettings.TC` | Settings: window color and desktop background |
| `TaskMonitor/` | Task Monitor, the task manager ([its own repository](https://github.com/LandonDevAnokos/AnokosTaskMonitor)) |
| `FdeDesk.TC` | wallpaper and desktop icons |
| `FdeBar.TC` | taskbar, tray, clock, start button and start menu |
| `FdeMain.TC` | the FdeFa task and `FdeFaStart` |
| `Icons/` | icons, caption and navigation buttons, made by [tools/fdefa_art.py](https://github.com/LandonDevAnokos/Anokos/blob/main/tools/fdefa_art.py) |
| `Wallpapers/StarvedRock.jpg` | the default wallpaper |

- **Scale.** On screens 1400 pixels tall or more (a MacBook Pro's 2880x1800, for example)
  everything is drawn at twice the size: `fde.s` is 2, fonts and icons come in matching sizes.
- **Wallpaper.** The Starved Rock photo, decoded with `GfxJpeg` and scaled to cover the screen.
  `FdeWallpaper("~/Pictures/Me.jpg");` uses another JPEG or GFX file (saved in the registry under
  `Anokos/FdeFa`). On a writable boot drive FdeFa also puts a copy in `~/Pictures`.
- **Windows.** Glass frames: the wallpaper (or whatever is below) shows through blurred, with a
  gloss on the title bar, the window icon, the title with a white glow, and minimize, maximize and
  close buttons that light up under the pointer. Drag the title bar to move, the edges to resize,
  double click the title bar or press maximize to fill the space above the taskbar.
- **Desktop icons.** Computer, Anokos User (the home folder) and Recycle Bin, then what is in
  `~/Desktop`. Click selects, double click opens, right click for Open, Run in Terminal (TerryC
  files) or the desktop menu (Refresh, Open Terminal, File Explorer, About Anokos, Leave Desktop).
- **Taskbar.** File Explorer, Terminal and Notepad are pinned; other windows get buttons grouped
  by app. A click starts the app, brings its window up, minimizes it if it is in front, or goes
  round its windows; right click to start another or close them. On the right: volume, network
  and power icons and the clock. On a computer with a Wi-Fi chip Anokos drives, the network icon
  is four signal bars, lit by the signal of the network you're on. On a computer whose battery
  Anokos reads (a MacBook, see [Battery](drivers.md#battery)), the power icon is a battery filled
  to its charge, green while charging and red at 10% or less, with the percent next to it.
- **Wi-Fi.** Click the network icon. The window starts the chip and lists the networks in range,
  strongest first, with signal bars, security and channel. Click one, type its password and press
  Connect or Enter; it joins and gets an address. The header says what you're connected to and
  what Wi-Fi is doing. A worker task does the slow parts, so the window keeps responding. See
  [Networking](networking.md#wi-fi).
- **Start menu.** The start button or the Windows key. Programs on the left (File Explorer,
  Terminal, Notepad, Photo Viewer, About Anokos), places on the right (Anokos User, Documents,
  Pictures, Music, Downloads, Computer, Recycle Bin, Settings), a box that runs a TerryC command
  in a new Terminal window, and Shut down, with Restart and Leave Desktop behind the arrow.
- **Settings.** From the start menu, or Personalize on the desktop's menu. **Window color**
  changes the color of the glass (window frames, taskbar, start menu) as Windows 7 does: 16
  colors (Sky, the default, Twilight, Sea, Leaf, Lime, Sun, Pumpkin, Ruby, Fuchsia, Blush, Violet,
  Lavender, Taupe, Chocolate, Slate, Frost), Enable transparency, a color intensity slider and
  a color mixer (hue, saturation, brightness). Changes show at once; Save changes keeps them in
  the registry (`Anokos/FdeFa`), Cancel puts the old ones back. `FdeGlassMake` turns the color
  and intensity into the frame, taskbar and start menu colors; the frames take the color at the
  intensity's opacity, the taskbar and start menu a dark shade of it. **Desktop background**
  lists the default and the JPEG and GFX files in `~/Pictures`; a click sets the wallpaper.
- **File Explorer.** Back and forward, an address bar whose folders you can click, and a search
  box that filters the folder, all on the glass; a command bar (Organize, New folder, Open in
  Terminal); the navigation pane (Favorites, Libraries, the home folder, Computer); the details
  list (name, date, type, size); and the details pane. Double click or Enter opens, Backspace goes
  up, Alt+Left and Alt+Right go back and forward, F5 refreshes. Delete moves to the Recycle Bin
  (`~/.RecycleBin`); in the Recycle Bin it deletes for good after asking.
- **Notepad.** Edits text and TerryC files: typing, arrows, Home and End, Page Up and Down, the
  mouse, the wheel. Ctrl+S or File, Save writes the file; a new file goes in `~/Documents`.
  DolDoc files can carry binary sprite data after a 0 byte: Notepad keeps it and writes it back.
- **Terminal.** The TerryC command line in a window, like AnoDesk's (Ctrl+Alt+T).
- **Photo Viewer.** Shows a JPEG or GFX picture fitted to the window; resize the window to zoom.
- **Task Monitor.** The task manager: Ctrl+Shift+Esc, the start menu, or right click on the
  taskbar. It looks like the Windows 7 Task Manager and works like the Windows 10 one. Processes
  lists apps (tasks with windows), background processes and Anokos processes with their CPU and
  memory, shaded like a heat map; an app expands to its windows. Performance shows a minute of
  CPU (overall or one graph per core), memory, disk and network on green-on-black graphs.
  Startup enables or disables the desktop environment Anokos starts at boot; Users totals the
  user's processes; Details lists every task with its PID, core, CPU, CPU time and memory, sorted
  by any column. Right click a process for End task, End process tree, Suspend or Resume, Switch
  to, Go to details and Properties. File, Run new task opens a folder or file or runs TerryC in a
  Terminal window; Fewer details shows only the apps. CPU per task comes from a hook on the
  kernel's 1000 Hz timer (`profiler_timer_irq`) that counts ticks per task on every core; ticks
  of a waiting task count as idle, as the kernel's `idle_pt_hits` does. `Prof` takes the hook
  over while it runs. The source is kept in
  [AnokosTaskMonitor](https://github.com/LandonDevAnokos/AnokosTaskMonitor).

`FdeFaStart` checks for a 32-bit framebuffer, starts the window system, sets the theme hooks,
pauses the full-screen terminal and spawns the **FdeFa** task, which owns the desktop, taskbar and
start button windows. Each app runs in its own task with its own window.

## AnoDesk

AnoDesk is the desktop environment from Starved Rock 1.0.0, now in
[src/DesktopEnvironments/AnoDesk](https://github.com/LandonDevAnokos/Anokos/blob/main/src/DesktopEnvironments/AnoDesk). `Desktop("AnoDesk");` starts
it; `AnoDeskStart` (in `Desktop.TC`) checks for a 32-bit framebuffer, reads the settings, starts the
window system, pauses the full-screen terminal and spawns the **Desktop** task, then waits. When
the desktop asks to quit it kills the tasks that own windows, stops the server and gives the screen
back to the terminal (or reboots or powers off).

AnoDesk follows [xfdesktop](https://gitlab.xfce.org/xfce/xfdesktop), Xfce's desktop manager.
The AnoDesk task owns two windows: the desktop itself (bottom layer, full screen) and the panel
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

Each app is a task with one window, in `DeskApps.TC`:

- **Terminal** (`DeskTermNew`, Ctrl+Alt+T): a `CAnoTerm` from `TermNew` that draws into the window's
  client surface, attached to the shell task with `TermAttach`. The shell runs `UserTaskCont`
  like the full-screen terminal, so it is the same TerryC command line and line editor. `Exit;`
  or the close button ends it. See [the terminal](terminal.md#terminals-in-windows).
- **Files** (`DeskFilesNew`): a list view of one folder, folders first, with size and date. Double
  click or Enter opens, Backspace or the Up button goes to the parent, the wheel scrolls, and the
  right-click menu has Open Terminal Here.
- **Message boxes** (`DeskMsgBox`): About Anokos, Properties and confirmations.

### Settings

AnoDesk's wallpaper is in the registry under `Anokos/AnoDesk` (`desk_cfg.wall`);
`DeskWallpaper(i)` changes it. **Start at Boot** in its menu calls `DeskAutoStart`, which starts
the default desktop environment at boot. On a read-only boot disc the registry can't be saved.

### Power off

**Reboot** and **Power Off** ask first, leave the desktop and call the power driver's `Reboot`
and `PowerOff` ([src/Drivers/Power/Power.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Power/Power.TC)):
ACPI S5 from the DSDT's sleep type, then the power-off ports of QEMU, Bochs and VirtualBox.

## Known limits and bugs

- Everything is drawn by the CPU, except the glass blur on the MacBook Pro 11,4, which uses its
  GPU. A window move recomposes and blurs the glass it touches, which is fine on real hardware
  but slow in a VM without acceleration (QEMU on Windows, for example).
- FdeFa: the volume icon is only a picture (there is no sound driver), and so is the power icon
  where Anokos can't read the battery. File Explorer has no rename, copy or drag and drop, and
  Notepad has no selection or clipboard.
- AnoDesk windows can't be resized, and there are no workspaces.
- Compared with xfdesktop, AnoDesk has no trash, removable-drive or launcher (`.desktop`) icons, no file
  operations (create, rename, copy, delete, drag and drop), no icon size or font settings, no
  per-monitor layouts, icon positions aren't saved, and wallpapers can't be cycled.
- Output from tasks that aren't started from a terminal window goes to the full-screen terminal,
  which shows it when you leave the desktop.
