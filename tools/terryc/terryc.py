"""terryc: compile a TerryC project (.PRJ) or file (.TC) like the in-OS
compiler's Cmp(), on any host with Python 3.9+.

    python tools/terryc/terryc.py src/Compiler/Compiler.PRJ -o build/Compiler.BIN
    python tools/terryc/terryc.py src/Kernel/Kernel.PRJ -o build/Kernel.BIN.C --map build/Kernel.MAP
    python tools/terryc/terryc.py src/Kernel/KernelArm64.PRJ --arch arm64 -o build/kernel8.img

A project that does Option(OPTf_ARM64,ON) (KernelArm64.PRJ) is compiled by
the ARM64 back end and written as a flat boot image (A64ImageWrite)
instead of a BIN file; --arch arm64 checks that this happened.

The project is compiled the way tools/stage1/AnokosBuild.HC does it: the
directory given by --root (default: the repository's src/) is the RAM drive
B:, the current directory is B:/, and the kernel configuration questions
of Kernel.PRJ get the distro answers (--cfg to change them).
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
REPO = os.path.dirname(os.path.dirname(HERE))
sys.setrecursionlimit(20000)


def compile_project(path, out=None, map_out=None, root=None, arch="x86_64",
                    cfg=None, verbose=False, compile_time=None):
    """Compile `path` (a host path under root) and return (errors, bin bytes,
    map bytes)."""
    import kernel
    import cmain
    root = os.path.abspath(root or os.path.join(REPO, "src"))
    kernel.Env.verbose = verbose
    kernel.Env.compile_time = compile_time
    kernel.init(root, quiet=not verbose)
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    if rel.startswith(".."):
        raise SystemExit(f"{path} is not under the root {root}")
    import vfs
    rel = vfs.image_rel(rel)  # src/Kernel/Kernel.PRJ is /System/Kernel/Kernel.PRJ in Anokos
    base, ext = os.path.splitext(rel)
    name = ("/" + base).encode("latin-1")
    kernel.Env.stdin = bytearray(kernel.DISTRO_CFG_ANSWERS if cfg is None else cfg)
    map_name = os.path.basename(base).encode("latin-1") if map_out else None
    t0 = time.time()
    if ext.upper() in (".PRJ", ""):
        errs = cmain.Cmp(name, map_name, None, ord(":"), out, map_out)
    else:
        errs = cmain.Cmp(name + ext.encode("latin-1"), map_name, None, ord(":"), out, map_out)
    if verbose:
        print(f"compiled {rel} in {time.time() - t0:.1f}s, {errs} errors")
    is_img = any(k.upper().endswith(b".IMG") for k in cmain.written_files)
    if arch == "arm64" and not is_img and not errs:
        raise SystemExit(f"{rel} did not set OPTf_ARM64: the ARM64 target is selected by the "
                         "project (src/Kernel/KernelArm64.PRJ does Option(OPTf_ARM64,ON))")
    return errs, cmain.last_bin, cmain.last_map


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help=".PRJ or .TC file under --root")
    ap.add_argument("-o", "--out", help="output BIN file")
    ap.add_argument("--map", help="output MAP file")
    ap.add_argument("--root", default=os.path.join(REPO, "src"),
                    help="directory that is drive B: (default: src/)")
    ap.add_argument("--arch", choices=["x86_64", "arm64"], default="x86_64")
    ap.add_argument("--cfg", help="kernel configuration answers (Python escapes)")
    ap.add_argument("--compile-time", type=lambda s: int(s, 0),
                    help="the CDate Now() returns during the compile (default: the current "
                    "time), e.g. to find or fix SYS_COMPILE_TIME in the output")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    cfg = a.cfg.encode("latin-1").decode("unicode_escape").encode("latin-1") if a.cfg else None
    errs, data, _ = compile_project(a.file, a.out, a.map, a.root, a.arch, cfg, a.verbose,
                                    a.compile_time)
    if data is not None and not a.out:
        print(f"{len(data)} bytes (use -o to write them)")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
