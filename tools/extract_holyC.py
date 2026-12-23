#!/usr/bin/env python3
"""Extract readable HolyC source from TempleOS/ into /src as .tc files.

Only .HC.Z files are processed (HolyC source). Everything else under
TempleOS/ is ignored. Each /TempleOS/<rel>.HC.Z becomes /src/<rel>.tc
("TerryC"). Decompressed text is kept exactly as it comes out of the
ARC decoder (no ASCII remapping).
"""
import os, sys, glob

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
import extract_redsea as ex


def main():
    root = 'TempleOS'
    out_root = 'src'
    files = sorted(glob.glob(os.path.join(root, '**', '*'), recursive=True))
    src = [p for p in files if os.path.isfile(p) and p.lower().endswith('.hc.z')]
    ok = fail = 0
    for p in src:
        rel = p[len(root) + 1:]          # e.g. Adam/AutoComplete/ACInit.HC.Z
        dst = os.path.join(out_root, rel[:-5] + '.tc')  # strip ".HC.Z" -> ".tc"
        d = os.path.dirname(dst)
        if d:
            os.makedirs(d, exist_ok=True)
        try:
            data = ex.arc_decompress(open(p, 'rb').read())
            open(dst, 'wb').write(data)
            ok += 1
        except (ValueError, struct_error()) as e:
            print("FAILED: %s: %s" % (p, e))
            fail += 1
    print("Extracted %d HolyC files to %s (%d failed)" % (ok, out_root, fail))


def struct_error():
    import struct
    return struct.error


if __name__ == '__main__':
    main()