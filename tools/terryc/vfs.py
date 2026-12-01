"""TempleOS-style file names on top of the host file system.

The in-OS build (tools/stage1/AnokosBuild.HC) copies src/Kernel and
src/Compiler to the RAM drive B: (as B:/System/Kernel, ...), does Cd("B:/")
and compiles "/System/Compiler/Compiler" and "/System/Kernel/Kernel".  This module maps such names to
host files: drive B: (and every other letter) is the root directory given
to `mount()`, normally the repository's src/, seen through IMAGE_DIRS:
"/System/Kernel/KMain.TC" is src/Kernel/KMain.TC.

Ported kernel routines: FileNameAbs, ExtDft, ExtChg, FileExtDot, DirFile,
FileFind (FUF_Z_OR_NOT_Z) and FileRead, from src/Kernel/BlkDev and
src/Kernel/StrA.TC, reduced to what the compiler needs.
"""
import os

_root = None
# "::" is the boot drive.  The in-OS build boots TempleOS from the VM's CD
# drive, T:, which shows up in names such as #help_file entries in the MAP.
BOOT_DRV = ord("T")
_cur_drv = ord("B")
_cur_dir = b"/"


def mount(root, drv="B"):
    global _root, _cur_drv, _cur_dir
    _root = os.path.abspath(root)
    _cur_drv = ord(drv)
    _cur_dir = b"/"


def cur_dir():
    return bytes([_cur_drv]) + b":" + _cur_dir


def _norm(path):
    """Resolve "." and ".." in an absolute "/a/b" path."""
    parts = []
    for p in path.split(b"/"):
        if p in (b"", b"."):
            continue
        if p == b"..":
            if parts:
                parts.pop()
            continue
        parts.append(p)
    return b"/" + b"/".join(parts)


def FileNameAbs(name):
    """FileNameAbs: "X" -> "B:/cur/dir/X" (drive-letter form)."""
    name = bytes(name)
    drv = _cur_drv
    if len(name) >= 2 and name[1:2] == b":":
        if name[0:1] == b":":
            drv = BOOT_DRV
        else:
            drv = name[0]
        name = name[2:]
        if not name.startswith(b"/"):
            name = b"/" + name
    if name.startswith(b"/"):
        path = _norm(name)
    elif name.startswith(b"~"):
        path = _norm(b"/Home" + name[1:])
    else:
        path = _norm(_cur_dir + b"/" + name)
    return bytes([drv]) + b":" + path


def Cd(name=None, make_dirs=False):
    global _cur_drv, _cur_dir
    if not name:
        return True
    a = FileNameAbs(name)
    _cur_drv = a[0]
    _cur_dir = a[2:]
    return True


def DirCur():
    return cur_dir()


def FileExtDot(name):
    """Index of the extension's dot in the last path element, or None."""
    i = name.rfind(b".")
    j = name.rfind(b"/")
    if i > j and i >= 0:
        return i
    return None


def ExtDft(name, ext):
    """ExtDft: add .ext if the name has no extension."""
    if FileExtDot(name) is None:
        return bytes(name) + b"." + bytes(ext)
    return bytes(name)


def ExtChg(name, ext):
    i = FileExtDot(name)
    base = name if i is None else name[:i]
    # ExtChg strips a ".Z" first, then the extension.
    if base.endswith(b".Z") or (i is not None and name[i:] == b".Z"):
        j = FileExtDot(base[:-2] if base.endswith(b".Z") else base)
        if j is not None:
            base = base[:j]
    return bytes(base) + b"." + bytes(ext)


def DirFile(name):
    """DirFile: the directory part of an abs file name."""
    i = name.rfind(b"/")
    if i < 0:
        return None
    d = name[:i]
    if d.endswith(b":"):
        d += b"/"
    return d


# Where the repository's src/ folders are in the Anokos image (A:).  The
# image keeps the system under /System and the user's files under /Home;
# the repository keeps src/Kernel, src/Compiler, ... at the top.
# tools/anokos_build.py lays out the image with the same table.
IMAGE_DIRS = {
    "Kernel": "System/Kernel",
    "Compiler": "System/Compiler",
    "Anokos": "System/Anokos",
    "Drivers": "System/Drivers",
    "Boot": "System/Boot",
    "0000Boot": "System/0000Boot",
    "DesktopEnvironments": "System/DesktopEnvironments",
    "Firmware": "System/Firmware",
    "StartOS.TC": "System/StartOS.TC",
    "Home": "Home",
    "Apps": "Home/Apps",
    "Misc": "Home/Misc",
    "Downloads": "Home/Downloads",
}


def image_rel(src_rel):
    """"Kernel/KMain.TC" -> "System/Kernel/KMain.TC": a src/ path in the image."""
    parts = src_rel.split("/", 1)
    top = IMAGE_DIRS.get(parts[0])
    if top is None:
        return src_rel
    return top + ("/" + parts[1] if len(parts) > 1 else "")


def src_rel(img_rel):
    """The inverse of image_rel(): "System/Kernel/KMain.TC" -> "Kernel/KMain.TC"."""
    best = None
    for s, i in IMAGE_DIRS.items():
        if (img_rel == i or img_rel.startswith(i + "/")) and (best is None or len(i) > len(best[1])):
            best = (s, i)
    if best is None:
        return img_rel
    return best[0] + img_rel[len(best[1]):]


def host_path(abs_name):
    """B:/Kernel/KCfg.TC.Z -> <root>/Kernel/KCfg.TC (or the .Z name if it
    exists).  Returns None if neither exists."""
    a = FileNameAbs(abs_name)
    rel = src_rel(a[3:].decode("latin-1"))
    p = os.path.join(_root, *rel.split("/"))
    if os.path.isfile(p):
        return p
    if p.endswith(".Z") and os.path.isfile(p[:-2]):
        return p[:-2]
    if not p.endswith(".Z") and os.path.isfile(p + ".Z"):
        return p + ".Z"
    return None


def FileFind(name, z_or_not_z=True):
    return host_path(name) is not None


def FileRead(name):
    p = host_path(name)
    if p is None:
        return None
    with open(p, "rb") as f:
        return f.read()
