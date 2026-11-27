"""Check the port against the in-OS compiler.

Compiles src/Compiler/Compiler.PRJ and src/Kernel/Kernel.PRJ with terryc
and compares the results with the binaries the in-OS compiler built and
that are checked in (src/Compiler/Compiler.BIN, src/0000Boot/0000Kernel.BIN.C).
The kernel's compile timestamp (SYS_COMPILE_TIME) is masked.

Some bytes of the in-OS binaries are heap garbage: the compiler copies
each function's code in 8-byte units from a MAlloc'd buffer and copies
string initializers past their end.  terryc lists those bytes (--undef)
and differences there are reported separately, not as failures.  The MAP
files are compared too.

For the first real difference it prints the module offset, the function
and source line it belongs to (from the checked-in MAP files) and the
bytes around it.

    python tools/terryc/verify.py                 # both projects
    python tools/terryc/verify.py compiler        # one of them
    python tools/terryc/verify.py kernel --keep   # keep build/terryc/*.BIN
"""
import argparse
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(REPO, "src")
OUT = os.path.join(REPO, "build", "terryc")

PROJECTS = {
    "compiler": ("Compiler/Compiler.PRJ", "Compiler/Compiler.BIN", "Compiler/Compiler.MAP"),
    "kernel": ("Kernel/Kernel.PRJ", "0000Boot/0000Kernel.BIN.C", "Kernel/Kernel.MAP"),
}
HDR = 32   # sizeof(CBinFile)

IET_NAMES = {0: "END", 2: "REL_I0", 3: "IMM_U0", 4: "REL_I8", 5: "IMM_U8", 6: "REL_I16",
             7: "IMM_U16", 8: "REL_I32", 9: "IMM_U32", 10: "REL_I64", 11: "IMM_I64",
             16: "REL32_EXPORT", 17: "IMM32_EXPORT", 20: "ABS_ADDR", 23: "DATA_HEAP", 25: "MAIN"}


def parse_bin(data):
    """CBinFile header and patch table (KLoad.TC Load/LoadPass1)."""
    jmp, align, _, sig, org, pto, fsize = struct.unpack_from("<HBBIqqq", data, 0)
    entries = []
    p = pto
    while p < len(data):
        t = data[p]
        p += 1
        if t == 0:
            break
        v = struct.unpack_from("<I", data, p)[0]
        p += 4
        if t == 20:   # IET_ABS_ADDR: cnt, zero byte, U32s
            p += 1
            rips = list(struct.unpack_from("<%dI" % v, data, p))
            p += 4 * v
            entries.append((t, v, b"", rips))
            continue
        z = data.index(b"\0", p)
        name = data[p:z]
        p = z + 1
        if t == 23:   # IET_DATA_HEAP: size, refs
            size = struct.unpack_from("<q", data, p)[0]
            p += 8
            rips = list(struct.unpack_from("<%dI" % v, data, p))
            p += 4 * v
            entries.append((t, v, name, (size, rips)))
            continue
        entries.append((t, v, name, None))
    return {"align": align, "org": org, "pto": pto, "size": fsize, "entries": entries}


def parse_map(data):
    """MAP file: DolDoc text of $LK,"name",A="FL:file,line",BI=n$ links, then
    the CDbgInfo bins {min_line,max_line,body[]} of functions."""
    z = data.index(b"\0")
    text = data[:z].decode("latin-1")
    bins = {}
    p = z + 1
    while p + 16 <= len(data):
        num, flags, size, use = struct.unpack_from("<IIII", data, p)
        p += 16
        bins[num] = data[p:p + size]
        p += size
    funs = []
    for m in re.finditer(r'\$LK,"([^"]*)",A="FL:([^,"]*),(\d+)"(?:,BI=(\d+))?\$', text):
        name, f, line, bi = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        if bi and int(bi) in bins:
            b = bins[int(bi)]
            mn, mx = struct.unpack_from("<II", b, 0)
            body = struct.unpack_from("<%dI" % (mx + 2 - mn), b, 8)
            funs.append((body[0], body[-1], name, f, mn, body))
    funs.sort()
    return funs


def locate(funs, off):
    for start, end, name, f, mn, body in funs:
        if start <= off < end:
            line = mn
            for i, a in enumerate(body[:-1]):
                if a <= off:
                    line = mn + i
            return f"{name} ({f} line ~{line}, +{off - start:#x})"
    best = None
    for start, end, name, f, mn, body in funs:
        if start <= off:
            best = (start, name, f)
    if best:
        return f"after {best[1]} ({best[2]}) +{off - best[0]:#x}"
    return "?"


def compile_one(key, keep):
    prj, _, _ = PROJECTS[key]
    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, os.path.basename(PROJECTS[key][1]))
    mp = os.path.join(OUT, os.path.basename(PROJECTS[key][2]))
    for f in (out, mp):
        if os.path.exists(f):
            os.remove(f)
    t0 = time.time()
    und = os.path.join(OUT, key + ".undef.json")
    r = subprocess.run([sys.executable, os.path.join(HERE, "terryc.py"), os.path.join(SRC, prj),
                        "-o", out, "--map", mp, "--undef", und], capture_output=True, text=True)
    dt = time.time() - t0
    log = os.path.join(OUT, key + ".log")
    with open(log, "w") as f:
        f.write(r.stdout + r.stderr)
    data = open(out, "rb").read() if os.path.exists(out) else None
    return data, r, dt, log


def compare(key, data, oracle, oracle_map, undef=()):
    funs = parse_map(oracle_map)
    ob = parse_bin(oracle)
    mask = []
    for t, rip, name, _ in ob["entries"]:
        if name == b"SYS_COMPILE_TIME" and t in (16, 17):
            mask.append((HDR + rip, 8))
    a = bytearray(oracle)
    b = bytearray(data)
    for off, n in mask:
        a[off:off + n] = b"\0" * n
        if off + n <= len(b):
            b[off:off + n] = b"\0" * n
    n = min(len(a), len(b))
    same = sum(1 for i in range(n) if a[i] == b[i])
    print(f"  size: ours {len(b)} / in-OS {len(a)} bytes; matching bytes {same}/{len(a)}"
          f" ({100.0 * same / max(1, len(a)):.2f}%)")
    if a == b:
        print("  IDENTICAL (SYS_COMPILE_TIME masked)" if mask else "  IDENTICAL")
        return True
    # Bytes the in-OS compiler takes from uninitialized heap memory (slack
    # after each function's code, unwritten bytes of initialized data).
    und = set()
    for off, cnt in undef:
        und.update(range(off, off + cnt))
    if len(a) == len(b) and und:
        diff = [i for i in range(n) if a[i] != b[i]]
        real = [i for i in diff if i not in und]
        print(f"  {len(diff)} differing bytes: {len(diff) - len(real)} are heap garbage in the "
              f"in-OS build ({len(und)} such bytes in all), {len(real)} are real differences")
        if not real:
            print("  IDENTICAL except for uninitialized (heap garbage) bytes "
                  "(SYS_COMPILE_TIME masked)")
            return True
        for i in und:
            if i < n:
                a[i] = b[i] = 0
    try:
        ours = parse_bin(bytes(b))
    except Exception as e:  # noqa: BLE001
        ours = None
        print(f"  (can't parse our patch table: {e})")
    pto = ob["pto"]
    opto = ours["pto"] if ours else len(b)
    print(f"  code size ours {opto - HDR:#x} / in-OS {pto - HDR:#x}")
    ca, cb = a[HDR:pto], b[HDR:opto]
    first = next((i for i in range(min(len(ca), len(cb))) if ca[i] != cb[i]), None)
    if first is None and len(ca) != len(cb):
        first = min(len(ca), len(cb))
    if first is None:
        print("  code IDENTICAL")
    else:
        same_code = sum(1 for i in range(min(len(ca), len(cb))) if ca[i] == cb[i])
        print(f"  code: first difference at module offset {first:#x} "
              f"(file {first + HDR:#x}): {locate(funs, first)}; "
              f"{same_code}/{len(ca)} code bytes equal at the same offset")
        lo = max(0, first - 16)
        print(f"    in-OS: {ca[lo:first + 24].hex(' ')}")
        print(f"    ours : {cb[lo:first + 24].hex(' ')}")
    if ours:
        ea, eb = ob["entries"], ours["entries"]
        k = next((i for i in range(min(len(ea), len(eb))) if ea[i] != eb[i]), None)
        if k is None and len(ea) == len(eb):
            print(f"  patch table: {len(ea)} entries, identical")
        else:
            print(f"  patch table: ours {len(eb)} / in-OS {len(ea)} entries; first difference at entry {k}:")
            if k is not None:
                for lab, e in (("in-OS", ea[k]), ("ours ", eb[k])):
                    t, v, name, extra = e
                    ex = "" if extra is None else (f" {len(extra)} rips" if isinstance(extra, list) else "")
                    print(f"    {lab}: {IET_NAMES.get(t, t)} {v:#x} {name.decode('latin-1')}{ex}")
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("which", nargs="*", help="compiler and/or kernel (default: both)")
    ap.add_argument("--keep", action="store_true", help="(outputs are always kept in build/terryc)")
    a = ap.parse_args()
    which = a.which or ["compiler", "kernel"]
    for key in which:
        if key not in PROJECTS:
            ap.error(f"unknown project {key!r}")
    ok = True
    for key in which:
        prj, bin_rel, map_rel = PROJECTS[key]
        print(f"{key}: {prj}")
        data, r, dt, log = compile_one(key, a.keep)
        print(f"  terryc exit {r.returncode} in {dt:.1f}s (log: {log})")
        if data is None:
            tail = (r.stdout + r.stderr).strip().splitlines()[-12:]
            print("  no output:\n    " + "\n    ".join(tail))
            ok = False
            continue
        oracle = open(os.path.join(SRC, bin_rel), "rb").read()
        oracle_map = open(os.path.join(SRC, map_rel), "rb").read()
        import json
        und_path = os.path.join(OUT, key + ".undef.json")
        undef = json.load(open(und_path)) if os.path.exists(und_path) else []
        ok = compare(key, data, oracle, oracle_map, undef) and ok
        our_map = os.path.join(OUT, os.path.basename(map_rel))
        if os.path.exists(our_map):
            m = open(our_map, "rb").read()
            if m == oracle_map:
                print(f"  MAP: identical ({len(m)} bytes)")
            else:
                k = next((i for i in range(min(len(m), len(oracle_map))) if m[i] != oracle_map[i]),
                         min(len(m), len(oracle_map)))
                print(f"  MAP: differs at byte {k} (ours {len(m)} / in-OS {len(oracle_map)} bytes)")
                ok = False
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
