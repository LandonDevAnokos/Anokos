"""Build a bootable Anokos image: a RedSea ISO (TempleOS/Anokos format) from a
directory tree, optionally hybrid so the same bytes also boot from a hard disk
or USB drive, with a BIOS or UEFI.

Usage:
  python tools/build_iso.py <tree_dir> <out.iso> [--base TempleOS/TempleOS.ISO]
                            [--kernel System/0000Boot/0000Kernel.BIN.C]
                            [--boot-disk BootDisk.BIN --efi BOOTX64.EFI]
                            [--slack BLKS] [--img out.img]

The first 88 blocks (ISO9660 descriptors, El Torito catalog and the DVD stage-1
boot loader) are taken from the reference ISO and patched for the new layout.
The rest of the image is a RedSea file system written from <tree_dir>.

With --boot-disk and --efi (tools/anokos_build.py builds both from src/Boot
with terryc) the image also gets, see src/Boot/Boot.TH:
  block 0      MBR: BootDisk stage 1 and a partition table (EFI system
               partition, type 0xEF; RedSea, type 0x88, active)
  block 1..    BootDisk stage 2, which starts with the CBootDiskDesc
  after RedSea a 4 MiB FAT16 EFI system partition with /EFI/BOOT/BOOTX64.EFI,
               also the El Torito EFI boot entry for CDs

Files whose type TempleOS stores compressed (TC, DD, ...) are written as
"<name>.Z" with a CT_NONE (stored, uncompressed) archive header, which the
kernel's ExpandBuf() reads like any other .Z file.
"""
import argparse
import os
import struct
import sys

BLK = 512
DVD_BLK = 2048
DRV_OFFSET = 88            # 19<<2 + (2*2048 + 2048)/512, same as RedSeaISO()
STAGE1_BLK = 84            # 20<<2 + 1<<2: DVD stage-1 boot loader
STAGE1_PATCH = 136         # BDVD_BLK_LO offset inside the stage-1 loader
DIRENT = 64
NAME_MAX = 37              # CDIR_FILENAME_LEN-1

ATTR_DIR = 0x10
ATTR_COMPRESSED = 0x400
ATTR_CONTIGUOUS = 0x800
CT_NONE = 1
DATETIME = 0x000B3F0FF1362161  # CDate copied from the reference ISO

COMPRESS_EXTS = {"TC", "TH", "HC", "HH", "DD", "IN", "PRJ", "MAP", "BIN", "DATA", "TXT", "GR"}


def wants_z(rel_path):
    parts = rel_path.replace("\\", "/").split("/")
    if parts[0] == "Downloads" or parts[:2] == ["Home", "Downloads"]:
        return False
    if parts[:2] == ["System", "Firmware"]:  # device firmware: kept byte for byte
        return False
    name = parts[-1]
    ext = name.rsplit(".", 1)[-1].upper() if "." in name else ""
    return ext in COMPRESS_EXTS


def z_wrap(data):
    return struct.pack("<qqB", 17 + len(data), len(data), CT_NONE) + data


class Node:
    def __init__(self, name, path, is_dir):
        self.name, self.path, self.is_dir = name, path, is_dir
        self.children = []
        self.data = b""
        self.clus = 0
        self.blks = 0


def scan(root, rel=""):
    node = Node(os.path.basename(rel) if rel else ".", rel, True)
    for name in sorted(os.listdir(os.path.join(root, rel) if rel else root)):
        if name in (".gitkeep",):
            continue
        child_rel = f"{rel}/{name}" if rel else name
        full = os.path.join(root, child_rel)
        if os.path.isdir(full):
            node.children.append(scan(root, child_rel))
        else:
            with open(full, "rb") as f:
                data = f.read()
            disk_name = name
            if wants_z(child_rel):
                data = z_wrap(data)
                disk_name += ".Z"
            if len(disk_name) > NAME_MAX:
                raise SystemExit(f"name too long for RedSea: {child_rel}")
            n = Node(disk_name, child_rel, False)
            n.data = data
            node.children.append(n)
    return node


def layout(node, next_clus):
    """Assign contiguous clusters depth-first; directories before their contents."""
    if node.is_dir:
        node.blks = max(1, -(-(len(node.children) + 3) * DIRENT // BLK))
    else:
        node.blks = -(-len(node.data) // BLK)
    node.clus = next_clus
    next_clus += node.blks
    if node.is_dir:
        for c in node.children:
            next_clus = layout(c, next_clus)
    return next_clus


def dirent(attr, name, clus, size):
    nb = name.encode("latin-1")
    return struct.pack("<H38sqqQ", attr, nb, clus, size, DATETIME)


def write_tree(img, node, parent):
    if node.is_dir:
        buf = bytearray(node.blks * BLK)
        self_name = "." if parent is None else node.name
        par = parent if parent is not None else node
        ents = [dirent(ATTR_DIR | ATTR_CONTIGUOUS, self_name, node.clus, node.blks * BLK),
                dirent(ATTR_DIR | ATTR_CONTIGUOUS, "..", par.clus, 0)]
        for c in node.children:
            if c.is_dir:
                ents.append(dirent(ATTR_DIR | ATTR_CONTIGUOUS, c.name, c.clus, c.blks * BLK))
            else:
                attr = ATTR_CONTIGUOUS | (ATTR_COMPRESSED if c.name.endswith(".Z") else 0)
                ents.append(dirent(attr, c.name, c.clus, len(c.data)))
        for i, e in enumerate(ents):
            buf[i * DIRENT:(i + 1) * DIRENT] = e
        img[node.clus * BLK:node.clus * BLK + len(buf)] = buf
        for c in node.children:
            write_tree(img, c, node)
    else:
        img[node.clus * BLK:node.clus * BLK + len(node.data)] = node.data


def find(node, rel):
    for part in rel.split("/"):
        names = {c.name: c for c in node.children}
        node = names.get(part) or names.get(part + ".Z")
        if node is None:
            return None
    return node


PUBLISHER_OFF = 314       # CISOPriDesc.publisher_id in the OS's ISO descriptor layout
ANOKOS_PUBLISHER = "Anokos RedSea"      # what the Anokos kernel looks for (DskCDDVD.TC)
STOCK_PUBLISHER = "TempleOS RedSea"     # what stock TempleOS looks for (stage-1 build disc)

# Hybrid image (see src/Boot/Boot.TH): MBR + BootDisk stage 2 in the ISO system area,
# a FAT EFI system partition after the RedSea file system.
SYSTEM_AREA_BLKS = 64      # 32 KiB before the ISO volume descriptors
CATALOG_BLK = 80           # 2K block 20: El Torito boot catalog
ESP_ALIGN = 2048           # 1 MiB
ESP_BLKS = 8192            # 4 MiB FAT16 EFI system partition
MBR_PT_REDSEA = 0x88
MBR_PT_ESP = 0xEF
BOOT_DESC_SIGNATURE = b"AnokosBD"
BOOT_RAM_BASE = 0x7C00
BOOT_DISK_KERNEL_LIMIT = 0x80000


def bin_module(path):
    """A TerryC BIN file: (code, exported labels). The code starts at module offset 0."""
    data = open(path, "rb").read()
    if data[4:8] != b"TOSB":
        raise SystemExit(f"{path}: not a TerryC BIN file")
    pt = struct.unpack_from("<q", data, 16)[0]
    cnt = struct.unpack_from("<I", data, pt + 1)[0]
    p = pt + 6 + 4 * cnt
    exports = {}
    while data[p]:
        val = struct.unpack_from("<I", data, p + 1)[0]
        end = data.index(b"\0", p + 5)
        exports[data[p + 5:end].decode("latin-1")] = val
        p = end + 1
    return data[32:pt], exports


def fat16(files, total_blks, hidden, label=b"ANOKOS EFI "):
    """A FAT16 file system image (512-byte clusters) holding `files`
    ({"EFI/BOOT/BOOTX64.EFI": bytes}). Directories get one cluster each."""
    root_ents, reserved, spc = 512, 1, 1
    root_blks = root_ents * 32 // BLK
    fat_blks = 1
    while True:
        clusters = (total_blks - reserved - root_blks - 2 * fat_blks) // spc
        need = -(-(clusters + 2) * 2 // BLK)
        if need <= fat_blks:
            break
        fat_blks = need
    if not 4085 <= clusters < 65525:
        raise SystemExit("bad FAT16 size")
    data_blk = reserved + 2 * fat_blks + root_blks
    img = bytearray(total_blks * BLK)
    fat = [0xFFF8, 0xFFFF]
    date = (2026 - 1980) << 9 | 1 << 5 | 1

    def ent(name, attr, clus, size):
        return struct.pack("<11sBBBHHHHHHHI", name, attr, 0, 0, 0, date, date, 0, 0, date,
                           clus, size)

    def alloc(nbytes):
        n = max(1, -(-nbytes // BLK))
        first = len(fat)
        for i in range(n):
            fat.append(first + i + 1 if i < n - 1 else 0xFFFF)
        return first

    def put(clus, data):
        o = (data_blk + (clus - 2) * spc) * BLK
        img[o:o + len(data)] = data

    def short(name):
        base, _, ext = name.upper().partition(".")
        return base.ljust(8).encode() + ext.ljust(3).encode()

    tree = {}
    for path, data in files.items():
        node = tree
        parts = path.split("/")
        for d in parts[:-1]:
            node = node.setdefault(d, {})
        node[parts[-1]] = data

    def write_dir(node, clus, parent):
        ents = []
        if clus:
            ents += [ent(b".          ", 0x10, clus, 0), ent(b"..         ", 0x10, parent, 0)]
        else:
            ents.append(ent(label, 0x08, 0, 0))
        for name, sub in node.items():
            if isinstance(sub, dict):
                c = alloc(BLK)
                ents.append(ent(short(name), 0x10, c, 0))
                write_dir(sub, c, clus)
            else:
                c = alloc(len(sub))
                put(c, sub)
                ents.append(ent(short(name), 0x20, c, len(sub)))
        raw = b"".join(ents)
        if clus:
            put(clus, raw)
        else:
            o = (reserved + 2 * fat_blks) * BLK
            img[o:o + len(raw)] = raw

    write_dir(tree, 0, 0)
    if len(fat) > clusters + 2:
        raise SystemExit("EFI system partition too small")
    bs = bytearray(BLK)
    bs[0:3] = b"\xEB\x3C\x90"
    bs[3:11] = b"ANOKOS  "
    struct.pack_into("<HBHBHHBHHHII", bs, 11, BLK, spc, reserved, 2, root_ents,
                     total_blks if total_blks < 0x10000 else 0, 0xF8, fat_blks, 63, 255,
                     hidden, total_blks if total_blks >= 0x10000 else 0)
    struct.pack_into("<BBBI11s8s", bs, 36, 0x80, 0, 0x29,
                     int.from_bytes(os.urandom(4), "little"), label, b"FAT16   ")
    bs[510:512] = b"\x55\xAA"
    img[0:BLK] = bs
    fat_raw = struct.pack(f"<{len(fat)}H", *fat)
    for i in range(2):
        o = (reserved + i * fat_blks) * BLK
        img[o:o + len(fat_raw)] = fat_raw
    return img


def el_torito_catalog(ref_catalog, esp_blk, esp_blks):
    """Boot catalog: the BIOS entry from the reference ISO (stage-1 BootDVD,
    no emulation) and an EFI section whose entry is the FAT EFI system
    partition (BOOTX64.EFI). Sector counts are in 512-byte units."""
    cat = bytearray(DVD_BLK)
    ve = bytearray(32)
    ve[0] = 1                                   # validation entry, platform 0 (x86)
    ve[4:28] = b"Anokos".ljust(24, b"\0")
    ve[30:32] = b"\x55\xAA"
    s = sum(struct.unpack("<16H", bytes(ve))) & 0xFFFF
    struct.pack_into("<H", ve, 28, (-s) & 0xFFFF)
    cat[0:32] = ve
    cat[32:64] = ref_catalog[32:64]             # default entry: BIOS, BootDVD at 2K block 21
    struct.pack_into("<BBH28s", cat, 64, 0x91, 0xEF, 1, b"UEFI")   # final section header
    if esp_blks > 0xFFFF:
        raise SystemExit("EFI system partition too big for El Torito")
    struct.pack_into("<BBHBBHI", cat, 96, 0x88, 0, 0, 0, 0, esp_blks, esp_blk // 4)
    return cat


def mbr_entry(boot, typ, lba, blks):
    chs = b"\xFE\xFF\xFF"                       # LBA only
    return struct.pack("<B3sB3sII", boot, chs, typ, chs, lba, blks)


def build(tree, out, base, kernel_rel, publisher=ANOKOS_PUBLISHER, boot_disk=None,
          efi=None, slack_blks=0, img_out=None):
    """Write a RedSea ISO from `tree`. With `boot_disk` (BootDisk.BIN) and `efi`
    (BOOTX64.EFI) the image is hybrid: it also boots from a hard disk or USB
    drive with a BIOS (MBR) and with UEFI (CD or disk). `slack_blks` free
    blocks are left in the file system for when it's a RAM disk."""
    with open(base, "rb") as f:
        ref = f.read((DRV_OFFSET + 1) * BLK)
    root = scan(tree)

    # Size the bitmap: data_area = DRV_OFFSET + bitmap_blks, root at data_area+1.
    bitmap_blks = 1
    while True:
        data_area = DRV_OFFSET + bitmap_blks
        end = layout(root, data_area + 1)
        total = -(-(end + slack_blks) // 4) * 4     # whole 2048-byte DVD blocks
        sects = total - DRV_OFFSET
        need = -(-sects // (BLK * 8))
        if need <= bitmap_blks:
            break
        bitmap_blks = need
    rs_end = total
    hybrid = boot_disk is not None and efi is not None
    if hybrid:
        esp_blk = -(-rs_end // ESP_ALIGN) * ESP_ALIGN
        total = esp_blk + ESP_BLKS

    img = bytearray(total * BLK)
    img[:DRV_OFFSET * BLK] = ref[:DRV_OFFSET * BLK]

    # RedSea boot record
    br = bytearray(ref[DRV_OFFSET * BLK:(DRV_OFFSET + 1) * BLK])
    struct.pack_into("<qqqqq", br, 8, DRV_OFFSET, sects, root.clus, bitmap_blks,
                     int.from_bytes(os.urandom(8), "little") >> 1)
    img[DRV_OFFSET * BLK:(DRV_OFFSET + 1) * BLK] = br

    # Allocation bitmap: bit i <-> cluster data_area+i
    bm = bytearray(bitmap_blks * BLK)
    for i in range(end - data_area):
        bm[i >> 3] |= 1 << (i & 7)
    img[(DRV_OFFSET + 1) * BLK:(DRV_OFFSET + 1 + bitmap_blks) * BLK] = bm

    write_tree(img, root, None)

    # ISO9660 primary + supplementary descriptors: volume size and root pointer
    for d in (16, 18):
        o = d * DVD_BLK
        struct.pack_into("<I", img, o + 80, total // 4)
        struct.pack_into(">I", img, o + 84, total // 4)
        struct.pack_into("<I", img, o + 152, root.clus)
        struct.pack_into(">I", img, o + 156, root.clus)
        # The kernel recognizes a RedSea disc by this publisher string.
        img[o + PUBLISHER_OFF:o + PUBLISHER_OFF + 128] = publisher.encode("ascii").ljust(128, b"\0")

    # Stage-1 DVD loader: where the kernel lives
    k = find(root, kernel_rel)
    if k is None or k.is_dir:
        raise SystemExit(f"kernel not found in tree: {kernel_rel}")
    cnt = (len(k.data) + DVD_BLK - 1) // DVD_BLK + (1 if k.clus & 3 else 0)
    struct.pack_into("<IHH", img, STAGE1_BLK * BLK + STAGE1_PATCH, k.clus >> 2, cnt, k.clus & 3)

    if hybrid:
        kernel_blks = -(-len(k.data) // BLK)
        if BOOT_RAM_BASE + kernel_blks * BLK > BOOT_DISK_KERNEL_LIMIT:
            raise SystemExit("kernel too big for the BIOS disk loader (BOOT_DISK_KERNEL_LIMIT)")
        # MBR and BootDisk stage 2 (its start is the CBootDiskDesc)
        code, ex = bin_module(boot_disk)
        if ex["BD_STAGE2"] != BLK or ex["BD_DESC_SIGNATURE"] != BLK + 4 or \
                code[BLK + 4:BLK + 12] != BOOT_DESC_SIGNATURE:
            raise SystemExit("BootDisk.BIN: unexpected layout")
        stage2_blks = -(-(len(code) - BLK) // BLK)
        if 1 + stage2_blks > SYSTEM_AREA_BLKS:
            raise SystemExit("BootDisk stage 2 doesn't fit in the ISO system area")
        code = bytearray(code.ljust((1 + stage2_blks) * BLK, b"\0"))
        struct.pack_into("<H", code, ex["BD_MBR_DAP_CNT"], stage2_blks)
        for name, val in (("BD_KERNEL_BLK", k.clus), ("BD_KERNEL_BLKS", kernel_blks),
                          ("BD_RAMDSK_BLKS", rs_end), ("BD_DRV_OFFSET", DRV_OFFSET)):
            struct.pack_into("<I", code, ex[name], val)
        mbr = bytearray(code[:BLK])
        if any(mbr[440:]):
            raise SystemExit("BootDisk MBR code is too long")
        mbr[440:444] = os.urandom(4)                         # disk signature
        mbr[446:462] = mbr_entry(0x00, MBR_PT_ESP, esp_blk, ESP_BLKS)
        mbr[462:478] = mbr_entry(0x80, MBR_PT_REDSEA, DRV_OFFSET, rs_end - DRV_OFFSET)
        mbr[510:512] = b"\x55\xAA"
        img[:BLK] = mbr
        img[BLK:(1 + stage2_blks) * BLK] = code[BLK:]

        # El Torito: BIOS entry plus an EFI entry for the ESP; the ESP itself
        img[CATALOG_BLK * BLK:CATALOG_BLK * BLK + DVD_BLK] = el_torito_catalog(
            ref[CATALOG_BLK * BLK:(CATALOG_BLK + 4) * BLK], esp_blk, ESP_BLKS)
        img[esp_blk * BLK:] = fat16({"EFI/BOOT/BOOTX64.EFI": open(efi, "rb").read()},
                                    ESP_BLKS, esp_blk)

    with open(out, "wb") as f:
        f.write(img)
    if img_out:
        with open(img_out, "wb") as f:
            f.write(img)
    print(f"{out}: {len(img)} bytes, root_clus={root.clus}, bitmap={bitmap_blks}, "
          f"kernel clus={k.clus} size={len(k.data)}" +
          (f", RedSea end={rs_end}, ESP at {esp_blk}" if hybrid else ""))
    if img_out:
        print(f"{img_out}: the same image, to write to a USB drive or disk")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--base", default=os.path.join(here, "..", "TempleOS", "TempleOS.ISO"))
    ap.add_argument("--kernel", default="System/0000Boot/0000Kernel.BIN.C")
    ap.add_argument("--boot-disk", help="BootDisk.BIN (MBR and BIOS stage 2) for a hybrid image")
    ap.add_argument("--efi", help="BOOTX64.EFI for a hybrid image")
    ap.add_argument("--slack", type=int, default=0,
                    help="free 512-byte blocks in the RedSea file system")
    ap.add_argument("--img", help="also write the image here")
    a = ap.parse_args()
    build(a.tree, a.out, a.base, a.kernel, boot_disk=a.boot_disk, efi=a.efi,
          slack_blks=a.slack, img_out=a.img)


if __name__ == "__main__":
    sys.exit(main())
