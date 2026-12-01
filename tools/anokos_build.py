"""Anokos build driver.

  stage 1  Compile src/Compiler/Compiler.PRJ and src/Kernel/Kernel.PRJ.
           By default with terryc, the TerryC compiler ported to Python
           (tools/terryc/), which produces the same binaries as the
           compiler inside the OS.  With --compiler vm: boot stock TempleOS
           (from TempleOS/TempleOS.ISO) in an x86-64 virtual machine, QEMU
           (any host, including Apple Silicon Macs) or VirtualBox (x86
           hosts), with the Anokos compiler and kernel sources added (under
           TempleOS's .HC/.HH names); it compiles them and sends both
           binaries back over the VM's serial port.
  stage 2  Build Anokos.ISO from src/ with the new compiler and kernel, and
           the boot loaders in src/Boot (BIOS disk MBR, UEFI BOOTX64.EFI,
           compiled with terryc). The image is hybrid: Anokos.img holds the
           same bytes, to write to a USB drive or disk.

Usage (from the repository root):
  python tools/anokos_build.py kernel      # stage 1 (terryc; --compiler vm: QEMU or VirtualBox)
  python tools/anokos_build.py iso         # stage 2: build/Anokos.ISO
  python tools/anokos_build.py image       # stage 2: build/Anokos.ISO and build/Anokos.img
  python tools/anokos_build.py all         # kernel + image
  python tools/anokos_build.py run [iso]   # boot an ISO in the test VM and screenshot it
  python tools/anokos_build.py run --firmware efi --medium img --vm AnokosEfi
  python tools/anokos_build.py arm64       # compile the ARM64 kernel (terryc; --compiler vm: in Anokos)
  python tools/anokos_build.py run-arm64   # boot build/arm64/kernel8.img in qemu-system-aarch64
  python tools/anokos_build.py selfcheck   # in-OS compiler vs terryc, byte for byte

ARM64 (stage 3): terryc compiles src/Kernel/KernelArm64.PRJ with its ARM64
back end into build/arm64/kernel8.img.  With --compiler vm: boots x86-64
Anokos (with the compiler and kernel from stage 1) in QEMU, runs
tools/stage3/Arm64Build.TC there, which compiles the same project with the
Anokos compiler, and receives the image over the serial port.

terryc compiles independent projects in parallel, one process each (-j N,
default: the CPU count): the compiler, the kernel and the boot loaders.
Each project's output is in build/terryc-logs/.

Self-hosted check (selfcheck): compiles the compiler and kernel with
terryc (stage 1), builds an ISO with them, boots it (VirtualBox or QEMU)
and runs tools/stage1/SelfCheck.TC there: Anokos's own compiler, the one
terryc just built, compiles src/Compiler, src/Kernel and the ARM64 kernel
(src/Kernel/KernelArm64.PRJ) again and sends the binaries back over the
serial port (build/selfcheck/).  They must equal terryc's byte for byte
(SYS_COMPILE_TIME masked), MAP files included.

Options:
  --compiler     stage 1 compiler: python (default, tools/terryc) or vm
                 (the compiler inside TempleOS, in a VM)
  --update-src   after `kernel`, copy the new kernel binary and map into src/
  --vm-backend   qemu or vbox (default: VirtualBox on x86 hosts that have it,
                 otherwise QEMU)
  --vm NAME      VirtualBox VM to use (created if missing, default AnokosBuild)
  --headless     `run`/`run-arm64` without a display window (QEMU)
  --firmware     `run`: bios (default) or efi (VirtualBox EFI; QEMU: its OVMF or --ovmf)
  --medium       `run`: iso (CD drive, default) or img (hard disk)
  --disk-ctl     `run --medium img` (QEMU or VirtualBox): sata (default), ide or usb
  --keys         `run`: after --wait seconds type this (a CR is Enter), wait
                 --wait2 seconds and take the screenshot
  --board NAME   `run-arm64` machine: virt (default), rpi3 or rpi4
  --timeout SEC  stage-1 time limit (default 900)
  --de LIST      `iso`/`image`/`all`: desktop environments to build in, from
                 src/DesktopEnvironments: names separated by commas, all
                 (default) or none
  --de-default NAME   the one Desktop; starts (default FdeFa, else the first)
  --no-de-autostart   boot to the terminal; Desktop; starts the desktop

The image (drive A:) is laid out as /System (Kernel, Compiler, Anokos,
Drivers, Boot, 0000Boot, DesktopEnvironments, StartOS.TC) and /Home (Apps,
Misc, Downloads, Desktop); vfs.IMAGE_DIRS in tools/terryc/vfs.py maps the
src/ folders there.
"""
import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
BUILD = os.path.join(ROOT, "build")
REF_ISO = os.path.join(ROOT, "TempleOS", "TempleOS.ISO")
KERNEL_REL = os.path.join("0000Boot", "0000Kernel.BIN.C")            # in src/ and stock TempleOS
KERNEL_IMG_REL = os.path.join("System", "0000Boot", "0000Kernel.BIN.C")  # in the Anokos image
BOOT_DIR = os.path.join(BUILD, "boot")
RAMDSK_SLACK_BLKS = 8192   # 4 MiB free in the RedSea file system, for RAM disk boots

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "terryc"))
import vfs                # noqa: E402  IMAGE_DIRS: where each src/ folder goes in the image
import build_iso          # noqa: E402
import mkefi              # noqa: E402
import redsea_extract     # noqa: E402
import qemu_util          # noqa: E402

QEMU_SOCK = os.path.join(BUILD, "qemu-x86_64.sock")


def pick_backend(choice):
    if choice != "auto":
        return choice
    has_vbox = shutil.which("VBoxManage") or os.path.exists(
        r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe")
    if has_vbox and platform.machine().lower() in ("x86_64", "amd64"):
        return "vbox"
    return "qemu"


def qemu_x86_args(iso, serial_log, mem=2048):
    """An x86-64 PC that TempleOS/Anokos is happy with: i440FX + PIIX IDE
    (the CD on the secondary master, like the VirtualBox VM), PS/2 input and
    a standard VGA with VBE modes up to 1920x1080."""
    args = ["-machine", "pc", "-cpu", "qemu64", "-m", str(mem), "-smp", "2",
            "-cdrom", os.path.abspath(iso), "-boot", "d", "-no-reboot",
            "-device", "VGA,vgamem_mb=32,xres=1920,yres=1080",
            "-serial", f"file:{serial_log}"]
    if platform.system() == "Linux" and os.access("/dev/kvm", os.R_OK | os.W_OK) and \
            platform.machine().lower() in ("x86_64", "amd64"):
        args += ["-accel", "kvm"]
    return args


def wait_serial(serial_log, marker, timeout, alive=lambda: True, fail_marker=None):
    """Poll a serial log until `marker` (or `fail_marker`) shows up.
    Returns the log text, or None on timeout."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(3)
        if os.path.exists(serial_log):
            data = open(serial_log, "rb").read().decode("latin-1")
            if marker in data or (fail_marker and fail_marker in data):
                return data
        if not alive():
            break
    return None


def vboxmanage():
    for p in (shutil.which("VBoxManage"),
              r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"):
        if p and os.path.exists(p):
            return p
    raise SystemExit("VBoxManage not found; install VirtualBox")


def vbox(*args, check=True):
    r = subprocess.run([vboxmanage(), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"VBoxManage {' '.join(args)} failed:\n{r.stderr}")
    return r


def vm_running(vm):
    r = vbox("showvminfo", vm, "--machinereadable", check=False)
    return 'VMState="running"' in r.stdout


def ensure_vm(vm, serial_log, firmware="bios", boot1="dvd", usb=False):
    if vbox("showvminfo", vm, check=False).returncode:
        vbox("createvm", "--name", vm, "--ostype", "Other_64",
             "--basefolder", os.path.join(BUILD, "vm"), "--register")
        vbox("storagectl", vm, "--name", "IDE", "--add", "ide", "--controller", "PIIX4")
    if vm_running(vm):
        vbox("controlvm", vm, "poweroff", check=False)
        time.sleep(3)
    vbox("modifyvm", vm, "--memory", "2048", "--cpus", "2", "--ioapic", "on",
         "--vram", "64", "--graphicscontroller", "vboxvga", "--firmware", firmware,
         "--boot1", boot1, "--boot2", "none", "--boot3", "none", "--boot4", "none",
         "--audio-enabled", "off", "--usb-ohci", "off", "--usb-xhci", "on" if usb else "off",
         "--mouse", "ps2", "--keyboard", "ps2",
         "--uart1", "0x3F8", "4", "--uart-mode1", "file", serial_log)


def attach_iso(vm, iso):
    vbox("storageattach", vm, "--storagectl", "IDE", "--port", "1", "--device", "0",
         "--type", "dvddrive", "--medium", os.path.abspath(iso) if iso else "emptydrive")


DISK_CTLS = {  # --disk-ctl: (controller name, storagectl args, port, device)
    "ide": ("IDE", ["--add", "ide", "--controller", "PIIX4"], "0", "0"),
    "sata": ("SATA", ["--add", "sata", "--controller", "IntelAhci", "--portcount", "1"], "0", "0"),
    "usb": ("USB", ["--add", "usb", "--controller", "USB"], "0", "0"),
}


def detach_disks(vm):
    """Take the hard disks made from Anokos.img off the VM."""
    info = vbox("showvminfo", vm, "--machinereadable", check=False).stdout
    for name, _, port, dev in DISK_CTLS.values():
        if f'"{name}-{port}-{dev}"=' in info:
            vbox("storageattach", vm, "--storagectl", name, "--port", port, "--device", dev,
                 "--medium", "none", check=False)
    if re.search(r'storagecontrollername\d+="USB"', info):
        # A USB storage controller won't start without the VM's USB controller.
        vbox("storagectl", vm, "--name", "USB", "--remove", check=False)


def attach_img(vm, img, ctl):
    """Convert the raw image to a VDI (VirtualBox doesn't attach raw files)
    and attach it as the first disk of controller `ctl`."""
    name, args, port, dev = DISK_CTLS[ctl]
    vdi = os.path.join(BUILD, f"{vm}.vdi")
    detach_disks(vm)
    if os.path.exists(vdi):
        vbox("closemedium", "disk", vdi, "--delete", check=False)
    if os.path.exists(vdi):
        os.remove(vdi)
    vbox("convertfromraw", os.path.abspath(img), vdi, "--format", "VDI")
    info = vbox("showvminfo", vm, "--machinereadable", check=False).stdout
    if f'storagecontrollername0="{name}"' not in info and \
            not re.search(rf'storagecontrollername\d+="{name}"', info):
        vbox("storagectl", vm, "--name", name, *args)
    vbox("storageattach", vm, "--storagectl", name, "--port", port, "--device", dev,
         "--type", "hdd", "--medium", vdi)


def stock_tree():
    """The original TempleOS tree, extracted (raw) from the reference ISO."""
    out = os.path.join(BUILD, "stock")
    if not os.path.isdir(out):
        img = open(REF_ISO, "rb").read()
        boot = redsea_extract.find_boot(img)
        root = boot["root_clus"]
        size = next(redsea_extract.read_dir(img, root, 64))[3]
        os.makedirs(out)
        log = []
        redsea_extract.walk(img, root, size, "", out, False, log)
    return out


def copytree(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".gitkeep"), dirs_exist_ok=True)


# ---------------------------------------------------------------------------
# The image layout and desktop environments
#
# src/ is laid out for people working on Anokos; the image (drive A:) keeps
# the system under /System and the user's files under /Home.  vfs.IMAGE_DIRS
# (tools/terryc/vfs.py, which terryc uses too) says where each src/ folder
# goes.  Desktop environments are folders in src/DesktopEnvironments; only
# the ones chosen with --de go in the image.

DESKTOPS_SRC = os.path.join(SRC, "DesktopEnvironments")
DESKTOPS = {"names": None, "default": None, "autostart": True}  # set by main()


def desktop_envs():
    """The desktop environments in src/DesktopEnvironments (folders with a Load.TC)."""
    if not os.path.isdir(DESKTOPS_SRC):
        return []
    return sorted(d for d in os.listdir(DESKTOPS_SRC)
                  if os.path.isfile(os.path.join(DESKTOPS_SRC, d, "Load.TC")))


def desktops_chosen(spec):
    """--de value -> list of desktop environment names (case as on disk)."""
    have = desktop_envs()
    if spec is None or spec.lower() == "all":
        return have
    if spec.lower() == "none":
        return []
    out = []
    for name in [s.strip() for s in spec.split(",") if s.strip()]:
        match = [d for d in have if d.lower() == name.lower()]
        if not match:
            raise SystemExit(f"--de: no desktop environment {name!r} in src/DesktopEnvironments "
                             f"(there are: {', '.join(have) or 'none'})")
        if match[0] not in out:
            out.append(match[0])
    return out


def write_desktops(tree, names, default, autostart):
    """Copy the chosen desktop environments into the image and write the
    /System/DesktopEnvironments/Load.TC that StartOS.TC includes."""
    dst = os.path.join(tree, "System", "DesktopEnvironments")
    os.makedirs(dst, exist_ok=True)
    for n in names:
        copytree(os.path.join(DESKTOPS_SRC, n), os.path.join(dst, n))
    if names and default not in names:
        default = names[0]
    lines = ["//Written by tools/anokos_build.py (--de): the desktop environments",
             "//in this image. Each one's Load.TC registers it with DeskEnvAdd().",
             "Cd(__DIR__);;"]
    lines += [f'#include "{n}/Load"' for n in names]
    lines.append('Cd("..");;')
    if names:
        lines.append(f'StrCpy(desk_env_dft,"{default}");')
    lines.append(f"desk_env_autostart={'TRUE' if autostart and names else 'FALSE'};")
    with open(os.path.join(dst, "Load.TC"), "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return default if names else None


def stage_tree(tree, desktops=None):
    """Lay out src/ as the Anokos image in `tree`: /System and /Home.
    desktops: desktop environment names (default: the --de choice)."""
    shutil.rmtree(tree, ignore_errors=True)
    os.makedirs(tree)
    for name in sorted(os.listdir(SRC)):
        if name in (".gitkeep", "DesktopEnvironments"):
            continue
        rel = vfs.IMAGE_DIRS.get(name)
        if rel is None:
            raise SystemExit(f"src/{name} has no place in the image: add it to IMAGE_DIRS "
                             "in tools/terryc/vfs.py")
        src, dst = os.path.join(SRC, name), os.path.join(tree, *rel.split("/"))
        if os.path.isdir(src):
            copytree(src, dst)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(src, dst)
    if desktops is None:
        desktops = DESKTOPS["names"] if DESKTOPS["names"] is not None else desktops_chosen(None)
    default = write_desktops(tree, desktops, DESKTOPS["default"] or "FdeFa", DESKTOPS["autostart"])
    return desktops, default


def tree_file(tree, src_rel):
    """Where src/<src_rel> is in a staged tree."""
    return os.path.join(tree, *vfs.image_rel(src_rel.replace(os.sep, "/")).split("/"))


# Stock TempleOS (stage 1) only knows .HC/.HH source files.
LEGACY_EXT = {".TC": ".HC", ".TH": ".HH"}
LEGACY_INCLUDE = re.compile(rb'(#include\s+"[^"\n]*?)\.(TC|TH)"')
TC_PATH = re.compile(r"(?<=[A-Za-z0-9_*~])\.(HC|HH)(?![A-Za-z0-9_])")


def copy_as_legacy(src, dst):
    """Copy TerryC sources under TempleOS names: .TC/.TH files become .HC/.HH and
    #include lines that name a .TC/.TH file are pointed at the renamed file."""
    for dp, dn, fn in os.walk(src):
        for f in fn:
            if f == ".gitkeep":
                continue
            base, ext = os.path.splitext(f)
            rel = os.path.relpath(os.path.join(dp, base + LEGACY_EXT.get(ext, ext)), src)
            out = os.path.join(dst, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            data = open(os.path.join(dp, f), "rb").read()
            if ext in LEGACY_EXT or ext == ".PRJ":
                data = LEGACY_INCLUDE.sub(lambda m: m.group(1) + (b".HC\"" if m.group(2) == b"TC" else b".HH\""), data)
            open(out, "wb").write(data)


def map_to_terryc(raw):
    """Maps built in stage 1 point at the legacy .HC/.HH copies; point them at .TC/.TH."""
    text = raw.decode("latin-1")
    return TC_PATH.sub(lambda m: ".TC" if m.group(1) == "HC" else ".TH", text).encode("latin-1")


TERRYC = os.path.join(HERE, "terryc", "terryc.py")
JOBS = os.cpu_count() or 1   # set by --jobs


def terryc_job(name, prj, *args):
    """A terryc compile for run_terryc(): (name, command line)."""
    return name, [sys.executable, TERRYC, os.path.join(SRC, *prj.split("/")), *args]


def run_terryc(jobs):
    """Run terryc compiles, up to JOBS at a time. Each project is one compile
    that can't be split (TerryC compiles a project as a single stream, and its
    #exe blocks run as they're reached), but separate projects don't depend on
    each other, so they run as separate processes side by side. Their output
    is printed in order once each finishes; any failure stops the build."""
    t0 = time.time()
    logdir = os.path.join(BUILD, "terryc-logs")
    os.makedirs(logdir, exist_ok=True)
    pending, running, done = list(jobs), [], {}
    while pending or running:
        while pending and len(running) < JOBS:
            name, cmd = pending.pop(0)
            # Output goes to a file, not a pipe, so a chatty compile can't
            # block on a full pipe while another one is being waited for.
            log = os.path.join(logdir, re.sub(r"[^\w.]+", "_", name) + ".log")
            f = open(log, "wb")
            running.append((name, subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT), f, log))
        for job in list(running):
            name, proc, f, log = job
            if proc.poll() is not None:
                f.close()
                running.remove(job)
                done[name] = (proc.returncode, log)
        if running and (len(running) >= JOBS or not pending):
            time.sleep(0.05)   # every slot busy, or nothing left to start
    failed = []
    for name, _ in jobs:
        code, log = done[name]
        out = open(log, "rb").read().decode("utf-8", "replace")
        if out.strip():
            print(out.rstrip())
        if code:
            failed.append(f"{name}: terryc failed (exit {code}); log {log}")
    if failed:
        raise SystemExit("\n".join(failed))
    if len(jobs) > 1:
        print(f"terryc: {len(jobs)} projects in {time.time() - t0:.1f}s "
              f"({min(JOBS, len(jobs))} at a time)")


STAGE1_OUTPUTS = [  # project, BIN name, MAP name, BIN path in src/, MAP path in src/
    ("Compiler/Compiler.PRJ", "Compiler.BIN", "Compiler.MAP",
     os.path.join("Compiler", "Compiler.BIN"), os.path.join("Compiler", "Compiler.MAP")),
    ("Kernel/Kernel.PRJ", "Kernel.BIN.C", "Kernel.MAP",
     KERNEL_REL, os.path.join("Kernel", "Kernel.MAP")),
]


def stage1_python(update_src, extra_jobs=()):
    """Stage 1 with terryc (tools/terryc), the compiler ported to Python.
    `extra_jobs` (more terryc compiles, e.g. the boot loaders) run alongside."""
    outdir = os.path.join(BUILD, "kernel")
    os.makedirs(outdir, exist_ok=True)
    print("stage 1: compiling the compiler and kernel with terryc (Python)...")
    t0 = time.time()
    jobs = [terryc_job(prj, prj, "-o", os.path.join(outdir, bin_name),
                       "--map", os.path.join(outdir, map_name))
            for prj, bin_name, map_name, _, _ in STAGE1_OUTPUTS]
    run_terryc(jobs + list(extra_jobs))
    for prj, bin_name, map_name, bin_src, map_src in STAGE1_OUTPUTS:
        out = os.path.join(outdir, bin_name)
        mp = os.path.join(outdir, map_name)
        for name, path in ((bin_name, out), (map_name, mp)):
            print(f"{name}: {path} ({os.path.getsize(path)} bytes)")
        if update_src:
            shutil.copy(out, os.path.join(SRC, bin_src))
            shutil.copy(mp, os.path.join(SRC, map_src))
    print(f"stage 1 finished in {time.time() - t0:.1f}s")
    if update_src:
        print("updated the kernel and compiler binaries and maps in src/")


def stage1(vm, timeout, update_src, backend):
    tree = os.path.join(BUILD, "stage1_tree")
    shutil.rmtree(tree, ignore_errors=True)
    copytree(stock_tree(), tree)
    copy_as_legacy(os.path.join(SRC, "Kernel"), os.path.join(tree, "AnokosSrc", "Kernel"))
    copy_as_legacy(os.path.join(SRC, "Compiler"), os.path.join(tree, "AnokosSrc", "Compiler"))
    copy_as_legacy(os.path.join(SRC, "Drivers"), os.path.join(tree, "AnokosSrc", "Drivers"))
    shutil.copy(os.path.join(HERE, "stage1", "AnokosBuild.HC"), tree)
    shutil.copy(os.path.join(HERE, "stage1", "HomeSys.HC"), tree)
    iso = os.path.join(BUILD, "stage1.iso")
    # This disc boots stock TempleOS, which looks for its own publisher string.
    build_iso.build(tree, iso, REF_ISO, KERNEL_REL.replace(os.sep, "/"), publisher=build_iso.STOCK_PUBLISHER)

    serial_log = os.path.join(BUILD, "stage1_serial.log")
    if os.path.exists(serial_log):
        os.remove(serial_log)
    print(f"stage 1: compiling the compiler and kernel inside TempleOS ({backend})...")
    t0 = time.time()
    if backend == "qemu":
        vm_ = qemu_util.QemuVM(qemu_util.require_qemu("x86_64"),
                               qemu_x86_args(iso, serial_log), QEMU_SOCK,
                               log=os.path.join(BUILD, "stage1_qemu.log"))
        try:
            data = wait_serial(serial_log, "@@STAGE1 DONE", timeout, vm_.running)
            if data is None:
                shot = os.path.join(BUILD, "stage1_timeout.png")
                if vm_.running():
                    vm_.screenshot_png(shot)
                raise SystemExit(f"stage 1 timed out; see {serial_log} and {shot}")
        finally:
            vm_.quit()
    else:
        ensure_vm(vm, serial_log)
        attach_iso(vm, iso)
        vbox("startvm", vm, "--type", "headless")
        try:
            data = wait_serial(serial_log, "@@STAGE1 DONE", timeout)
            if data is None:
                shot = os.path.join(BUILD, "stage1_timeout.png")
                vbox("controlvm", vm, "screenshotpng", shot, check=False)
                raise SystemExit(f"stage 1 timed out; see {serial_log} and {shot}")
        finally:
            vbox("controlvm", vm, "poweroff", check=False)
    print(f"stage 1 finished in {time.time() - t0:.0f}s")

    m = re.search(r"@@ERRORS (-?\d+)", data)
    errs = int(m.group(1)) if m else -1
    if errs:
        raise SystemExit(f"kernel compile failed ({errs} errors); see {serial_log}")

    outdir = os.path.join(BUILD, "kernel")
    os.makedirs(outdir, exist_ok=True)
    files = {}
    for tag, size, body in re.findall(r"@@BEGIN (\w+) (\d+)\n(.*?)\n@@END \1", data, re.S):
        raw = bytes.fromhex(re.sub(r"\s", "", body))
        if len(raw) != int(size):
            raise SystemExit(f"{tag}: got {len(raw)} bytes, expected {size}")
        files[tag] = raw
    for tag in ("KERNEL", "COMPILER"):
        if tag not in files:
            raise SystemExit(f"{tag.lower()} binary missing from serial log")
    outputs = {  # serial tag -> (build/kernel name, path in src/)
        "KERNEL": ("Kernel.BIN.C", KERNEL_REL),
        "MAP": ("Kernel.MAP", os.path.join("Kernel", "Kernel.MAP")),
        "COMPILER": ("Compiler.BIN", os.path.join("Compiler", "Compiler.BIN")),
        "CMAP": ("Compiler.MAP", os.path.join("Compiler", "Compiler.MAP")),
    }
    for tag, (name, src_rel) in outputs.items():
        if tag not in files:
            continue
        raw = map_to_terryc(files[tag]) if name.endswith(".MAP") else files[tag]
        out = os.path.join(outdir, name)
        open(out, "wb").write(raw)
        print(f"{name}: {out} ({len(raw)} bytes)")
        if update_src:
            open(os.path.join(SRC, src_rel), "wb").write(raw)
    if update_src:
        print("updated the kernel and compiler binaries and maps in src/")


BOOT_PRJS = ("BootDisk", "BootEFI")
boot_loaders_built = False   # set once this run has compiled them (e.g. alongside stage 1)


def boot_loader_jobs():
    """terryc compiles of the boot loaders, for run_terryc()."""
    global boot_loaders_built
    os.makedirs(BOOT_DIR, exist_ok=True)
    boot_loaders_built = True
    return [terryc_job(f"Boot/{prj}.PRJ", f"Boot/{prj}.PRJ", "-o", os.path.join(BOOT_DIR, prj + ".BIN"))
            for prj in BOOT_PRJS]


def boot_loaders():
    """Compile the BIOS disk loader and the UEFI loader (src/Boot) with terryc
    (unless that already ran alongside stage 1) and wrap the UEFI one in a
    PE32+ application. Returns their paths."""
    if not boot_loaders_built:
        run_terryc(boot_loader_jobs())
    out = {prj: os.path.join(BOOT_DIR, prj + ".BIN") for prj in BOOT_PRJS}
    efi = os.path.join(BOOT_DIR, "BOOTX64.EFI")
    with open(efi, "wb") as f:
        f.write(mkefi.make_efi(open(out["BootEFI"], "rb").read()))
    print(f"boot loaders: {out['BootDisk']}, {efi}")
    return out["BootDisk"], efi


def stage2(out_iso, tree=None, extra=None, img=None, desktops=None):
    tree = tree or os.path.join(BUILD, "stage2_tree")
    names, default = stage_tree(tree, desktops)
    if extra is None:
        auto = ", starts at boot" if DESKTOPS["autostart"] else ""
        print("desktop environments: " +
              (", ".join(names) + f" (default {default}{auto})" if names else "none"))
    built = os.path.join(BUILD, "kernel")
    for name, rel in (("Kernel.BIN.C", "0000Boot/0000Kernel.BIN.C"), ("Kernel.MAP", "Kernel/Kernel.MAP"),
                      ("Compiler.BIN", "Compiler/Compiler.BIN"),
                      ("Compiler.MAP", "Compiler/Compiler.MAP")):
        if os.path.exists(os.path.join(built, name)):
            shutil.copy(os.path.join(built, name), tree_file(tree, rel))
        else:
            print(f"note: no build/kernel/{name}, using src/{rel}")
    if extra:
        extra(tree)
    boot_disk, efi = boot_loaders()
    build_iso.build(tree, out_iso, REF_ISO, KERNEL_IMG_REL.replace(os.sep, "/"),
                    boot_disk=boot_disk, efi=efi, slack_blks=RAMDSK_SLACK_BLKS, img_out=img)


ARM64_DIR = os.path.join(BUILD, "arm64")


def startos_hook(tree, script):
    """Copy a TerryC file to the image's root and make the end of start-up
    (System/StartOS.TC, before the terminal starts) include it."""
    shutil.copy(script, tree)
    name = os.path.splitext(os.path.basename(script))[0]
    start_os = tree_file(tree, "StartOS.TC")
    data = open(start_os, "rb").read()
    anchor = b"\nAnoTermStart;"
    if data.count(anchor) != 1:
        raise SystemExit("StartOS.TC: can't find where the terminal starts")
    data = data.replace(anchor, b"\n#include \"::/" + name.encode() + b"\"" + anchor)
    open(start_os, "wb").write(data)


def arm64_hook(tree):
    """Make the ISO run the ARM64 cross build at the end of start-up."""
    startos_hook(tree, os.path.join(HERE, "stage3", "Arm64Build.TC"))


def serial_files(data):
    files = {}
    for tag, size, body in re.findall(r"@@BEGIN (\w+) (\d+)\n(.*?)\n@@END \1", data, re.S):
        raw = bytes.fromhex(re.sub(r"\s", "", body))
        if len(raw) != int(size):
            raise SystemExit(f"{tag}: got {len(raw)} bytes, expected {size}")
        files[tag] = raw
    return files


def arm64_python():
    """Stage 3 with terryc: the same kernel8.img as the in-OS cross build
    (selfcheck compares the two), in seconds and without a VM."""
    os.makedirs(ARM64_DIR, exist_ok=True)
    img = os.path.join(ARM64_DIR, "kernel8.img")
    print("stage 3: compiling the ARM64 kernel with terryc (Python)...")
    t0 = time.time()
    run_terryc([terryc_job("Kernel/KernelArm64.PRJ", "Kernel/KernelArm64.PRJ",
                           "--arch", "arm64", "-o", img)])
    print(f"stage 3 finished in {time.time() - t0:.1f}s")
    print(f"ARM64 image: {img} ({os.path.getsize(img)} bytes)")


def arm64(timeout):
    """Stage 3: compile the ARM64 kernel inside x86-64 Anokos."""
    os.makedirs(ARM64_DIR, exist_ok=True)
    iso = os.path.join(BUILD, "arm64build.ISO")
    stage2(iso, os.path.join(BUILD, "stage3_tree"), arm64_hook, desktops=[])
    serial_log = os.path.join(BUILD, "arm64_serial.log")
    if os.path.exists(serial_log):
        os.remove(serial_log)
    print("stage 3: compiling the ARM64 kernel inside Anokos (qemu)...")
    t0 = time.time()
    vm_ = qemu_util.QemuVM(qemu_util.require_qemu("x86_64"),
                           qemu_x86_args(iso, serial_log), QEMU_SOCK,
                           log=os.path.join(BUILD, "arm64build_qemu.log"))
    try:
        data = wait_serial(serial_log, "@@ARM64 DONE", timeout, vm_.running,
                           fail_marker="Anokos Debugger")
        if data is not None and "@@ARM64 DONE" not in data:
            time.sleep(2)
            vm_.quit()
            raise SystemExit(f"ARM64 build stopped in the debugger; see {serial_log}")
        if data is None:
            shot = os.path.join(BUILD, "arm64build_timeout.png")
            if vm_.running():
                vm_.screenshot_png(shot)
            raise SystemExit(f"ARM64 build timed out; see {serial_log} and {shot}")
    finally:
        vm_.quit()
    print(f"stage 3 finished in {time.time() - t0:.0f}s")
    m = re.search(r"@@ERRORS (-?\d+)", data)
    errs = int(m.group(1)) if m else -1
    if errs:
        raise SystemExit(f"ARM64 kernel compile failed ({errs} errors); see {serial_log}")
    files = serial_files(data)
    if "IMAGE" not in files:
        raise SystemExit(f"ARM64 image missing from {serial_log}")
    img = os.path.join(ARM64_DIR, "kernel8.img")
    open(img, "wb").write(files["IMAGE"])
    print(f"ARM64 image: {img} ({len(files['IMAGE'])} bytes)")
    if "MAP" in files:
        open(os.path.join(ARM64_DIR, "KernelArm64.MAP.Z"), "wb").write(files["MAP"])


ARM64_MACHINES = {
    # name: (QEMU machine args, RAM)
    "virt": (["-machine", "virt", "-cpu", "cortex-a72"], "1G"),
    "rpi3": (["-machine", "raspi3b"], "1G"),
    "rpi4": (["-machine", "raspi4b"], "2G"),
}


def send_serial_keys(ser_addr, keys):
    """Type `keys` on the ARM64 serial console (the kernel's keyboard)."""
    s = qemu_util.connect_endpoint(ser_addr)
    s.setblocking(False)
    for ch in keys.encode("latin-1"):
        s.send(bytes([ch]))
        time.sleep(0.12 if ch == 13 else 0.03)
        try:
            while s.recv(4096):
                pass
        except BlockingIOError:
            pass
    time.sleep(1.5)
    s.close()


def run_arm64(board, headless, wait, img=None, keys=None):
    img = img or os.path.join(ARM64_DIR, "kernel8.img")
    if not os.path.exists(img):
        raise SystemExit(f"{img} not found; run `python tools/anokos_build.py arm64` first")
    mach, mem = ARM64_MACHINES[board]
    serial_log = os.path.join(ARM64_DIR, f"run_{board}_serial.log")
    shot = os.path.join(ARM64_DIR, f"run_{board}.png")
    # The serial port is a socket (type into it: it's the keyboard) that
    # also logs everything to serial_log.
    if os.path.exists(serial_log):
        os.remove(serial_log)
    ser = qemu_util.local_endpoint(os.path.join(BUILD, f"arm64-{board}-serial.sock"))
    args = [*mach, "-m", mem, "-kernel", os.path.abspath(img),
            "-chardev", f"socket,id=ser0,{ser.chardev},server=on,wait=off,logfile={serial_log}",
            "-serial", "chardev:ser0"]
    if board == "virt":
        args += ["-device", "ramfb"]
    sock = os.path.join(BUILD, "qemu-aarch64.sock")
    vm_ = qemu_util.QemuVM(qemu_util.require_qemu("aarch64"), args, sock,
                           log=os.path.join(ARM64_DIR, "run_qemu.log"), display=not headless)
    data = wait_serial(serial_log, "@@ARM64 BOOT OK", wait, vm_.running) or ""
    if data and vm_.running():
        time.sleep(1.5)  # terminal start
        if keys:
            send_serial_keys(ser.addr, keys.encode().decode("unicode_escape"))
        vm_.screenshot_png(shot)
        print(f"screenshot: {shot}")
    if os.path.exists(serial_log):
        data = open(serial_log, "rb").read().decode("latin-1")
    print(data.replace("\r", ""))
    if headless:
        vm_.quit()
    else:
        con = (f"{ser.addr} (e.g. `nc -U {ser.addr}`)" if isinstance(ser.addr, str)
               else f"tcp {ser.addr[0]}:{ser.addr[1]}")
        print(f"QEMU left running; serial console: {con}, log {serial_log}")
    if "@@ARM64 BOOT OK" not in data:
        raise SystemExit("ARM64 kernel did not report a successful boot")


def vbox_keys(vm, keys):
    """Type `keys` in a VirtualBox VM; a carriage return is Enter."""
    parts = keys.split("\r")
    for i, part in enumerate(parts):
        if part:
            vbox("controlvm", vm, "keyboardputstring", part)
        if i < len(parts) - 1:
            vbox("controlvm", vm, "keyboardputscancode", "1c", "9c")
        time.sleep(0.5)


QEMU_KEYS = {" ": "spc", ";": "semicolon", ":": "shift-semicolon", "(": "shift-9",
             ")": "shift-0", '"': "shift-apostrophe", "'": "apostrophe", ",": "comma",
             ".": "dot", "/": "slash", "\\": "backslash", "=": "equal", "+": "shift-equal",
             "-": "minus", "_": "shift-minus", "%": "shift-5", "<": "shift-comma",
             ">": "shift-dot", "{": "shift-bracket_left", "}": "shift-bracket_right",
             "[": "bracket_left", "]": "bracket_right", "!": "shift-1", "&": "shift-7",
             "*": "shift-8", "$": "shift-4", "#": "shift-3", "|": "shift-backslash",
             "\r": "ret", "\n": "ret"}


def qemu_keys(vm_, keys):
    """Type `keys` in QEMU with the monitor's sendkey."""
    for ch in keys:
        if ch.isalpha():
            key = ("shift-" if ch.isupper() else "") + ch.lower()
        elif ch.isdigit():
            key = ch
        else:
            key = QEMU_KEYS[ch]
        vm_.monitor(f"sendkey {key}", wait=0.05)


def qemu_run_args(iso, img, serial_log, firmware, medium, disk_ctl, ovmf=None):
    """QEMU arguments for `run`: the i440FX PC of qemu_x86_args, booting the
    ISO from the IDE CD drive or the image from an IDE, SATA (AHCI) or USB
    (xHCI) disk, with SeaBIOS or OVMF (UEFI)."""
    args = qemu_x86_args(iso, serial_log)
    if medium == "img":
        i = args.index("-cdrom")
        del args[i:i + 2]
        del args[args.index("-boot"):args.index("-boot") + 2]
        drive = f"id=disk,file={os.path.abspath(img)},format=raw,if=none,snapshot=on"
        if disk_ctl == "ide":
            args += ["-drive", drive, "-device", "ide-hd,drive=disk,bus=ide.0,bootindex=0"]
        elif disk_ctl == "sata":
            args += ["-device", "ahci,id=ahci", "-drive", drive,
                     "-device", "ide-hd,drive=disk,bus=ahci.0,bootindex=0"]
        else:
            args += ["-device", "qemu-xhci,id=xhci", "-drive", drive,
                     "-device", "usb-storage,bus=xhci.0,drive=disk,bootindex=0"]
    if firmware == "efi":
        code = ovmf or qemu_util.firmware_path("edk2-x86_64-code.fd")
        vars_src = qemu_util.firmware_path("edk2-i386-vars.fd")
        if not code or not vars_src:
            raise SystemExit("--firmware efi with QEMU: OVMF (edk2-x86_64-code.fd) not found; "
                             "give it with --ovmf")
        vars_ = os.path.join(BUILD, "run_ovmf_vars.fd")
        shutil.copy(vars_src, vars_)
        args += ["-drive", f"if=pflash,format=raw,readonly=on,file={code}",
                 "-drive", f"if=pflash,format=raw,file={vars_}"]
    return args


def run_qemu(iso, img, wait, headless, firmware, medium, disk_ctl, keys, wait2, ovmf):
    serial_log = os.path.join(BUILD, "run_qemu_serial.log")
    shot = os.path.join(BUILD, "run.png")
    if os.path.exists(serial_log):
        os.remove(serial_log)
    vm_ = qemu_util.QemuVM(qemu_util.require_qemu("x86_64"),
                           qemu_run_args(iso, img, serial_log, firmware, medium, disk_ctl, ovmf),
                           QEMU_SOCK, log=os.path.join(BUILD, "run_qemu.log"),
                           display=not headless)
    time.sleep(wait)
    if not vm_.running():
        print("QEMU exited; see build/run_qemu.log")
        return
    if keys:
        qemu_keys(vm_, keys.encode().decode("unicode_escape"))
        time.sleep(wait2)
    vm_.screenshot_png(shot)
    print(f"screenshot: {shot}, serial log {serial_log}")
    if headless:
        vm_.quit()
    else:
        print("QEMU left running; close its window to stop it")


def run(vm, iso, wait, backend, headless, firmware="bios", medium="iso", disk_ctl="sata",
        img=None, keys=None, wait2=10, ovmf=None):
    shot = os.path.join(BUILD, "run.png")
    img = img or os.path.join(BUILD, "Anokos.img")
    if backend == "qemu":
        run_qemu(iso, img, wait, headless, firmware, medium, disk_ctl, keys, wait2, ovmf)
        return
    serial_log = os.path.join(BUILD, f"run_{vm}_serial.log")   # one per VM: a running VM keeps it open
    ensure_vm(vm, serial_log, firmware, "dvd" if medium == "iso" else "disk",
              usb=medium == "img" and disk_ctl == "usb")
    if os.path.exists(serial_log):
        os.remove(serial_log)
    if medium == "iso":
        detach_disks(vm)
        attach_iso(vm, iso)
    else:
        attach_iso(vm, None)
        attach_img(vm, img, disk_ctl)
    vbox("startvm", vm, "--type", "headless")
    time.sleep(wait)
    if keys:
        vbox_keys(vm, keys.encode().decode("unicode_escape"))
        time.sleep(wait2)
    vbox("controlvm", vm, "screenshotpng", shot)
    print(f"screenshot: {shot} (VM '{vm}' left running; serial log {serial_log})")


def selfcheck_hook(tree):
    """Make the ISO run the self-hosted build at the end of start-up."""
    startos_hook(tree, os.path.join(HERE, "stage1", "SelfCheck.TC"))


def selfcheck(vm, timeout, backend):
    """Compile the compiler and kernel with terryc, then again inside Anokos
    with the in-OS compiler terryc built, and compare the results."""
    outdir = os.path.join(BUILD, "selfcheck")
    os.makedirs(outdir, exist_ok=True)
    # The ARM64 image has no patch table to find SYS_COMPILE_TIME by, so
    # terryc builds it with a recognizable compile time.
    arm_img = os.path.join(outdir, "terryc_kernel8.img")
    arm_time = 0x0123456789ABCDEF
    # The ARM64 kernel and the boot loaders compile alongside stage 1.
    stage1_python(False, [terryc_job("Kernel/KernelArm64.PRJ", "Kernel/KernelArm64.PRJ",
                                     "--arch", "arm64", "-o", arm_img,
                                     "--compile-time", hex(arm_time))] + boot_loader_jobs())
    iso = os.path.join(BUILD, "selfcheck.ISO")
    stage2(iso, os.path.join(BUILD, "selfcheck_tree"), selfcheck_hook, desktops=[])
    serial_log = os.path.join(BUILD, "selfcheck_serial.log")
    if os.path.exists(serial_log):
        os.remove(serial_log)
    print(f"selfcheck: compiling the compiler and kernel inside Anokos ({backend})...")
    t0 = time.time()
    shot = os.path.join(BUILD, "selfcheck_timeout.png")
    if backend == "qemu":
        vm_ = qemu_util.QemuVM(qemu_util.require_qemu("x86_64"),
                               qemu_x86_args(iso, serial_log), QEMU_SOCK,
                               log=os.path.join(BUILD, "selfcheck_qemu.log"))
        try:
            data = wait_serial(serial_log, "@@SELFCHECK DONE", timeout, vm_.running,
                               fail_marker="Anokos Debugger")
            if data is None and vm_.running():
                vm_.screenshot_png(shot)
        finally:
            vm_.quit()
    else:
        ensure_vm(vm, serial_log)
        attach_iso(vm, iso)
        vbox("startvm", vm, "--type", "headless")
        try:
            data = wait_serial(serial_log, "@@SELFCHECK DONE", timeout,
                               fail_marker="Anokos Debugger")
            if data is None or "@@SELFCHECK DONE" not in data:
                vbox("controlvm", vm, "screenshotpng", shot, check=False)
        finally:
            vbox("controlvm", vm, "poweroff", check=False)
    if data is None:
        raise SystemExit(f"selfcheck timed out; see {serial_log} and {shot}")
    if "@@SELFCHECK DONE" not in data:
        raise SystemExit(f"selfcheck stopped in the debugger; see {serial_log} and {shot}")
    print(f"in-OS build finished in {time.time() - t0:.0f}s")
    m = re.search(r"@@ERRORS (-?\d+)", data)
    errs = int(m.group(1)) if m else -1
    if errs:
        raise SystemExit(f"in-OS compile failed ({errs} errors); see {serial_log}")
    files = serial_files(data)
    sys.path.insert(0, os.path.join(HERE, "terryc"))
    import verify
    ok = True
    # F64 compares (SelfCheck.TC SCFCmp, SCFCmp2) run by the new compiler:
    # -0.0, 0.0, 1.0, -1.0, NaN, -NaN against 0.0, then NaN?1, 1?NaN,
    # -0.0?0.0 and -1?1.
    want = "6761 6761 7346 910 4226 4226 32 32 26 35"
    m = re.search(r"@@FCMP ([-\d ]+)", data)
    got = m.group(1).strip() if m else "missing"
    print(f"F64 compare test: {'ok' if got == want else 'FAILED'} ({got}; want {want})")
    if got != want:
        ok = False
    # A constant address read by an AOT module (SelfCheck.TC SCRipTest)
    # must give what JIT code reads there.
    aot = re.search(r"@@RIPAOT (\w+)", data)
    jit = re.search(r"@@RIPJIT (\w+)", data)
    rip_ok = bool(aot and jit and aot.group(1) == jit.group(1))
    print(f"AOT constant-address test: {'ok' if rip_ok else 'FAILED'} "
          f"(AOT {aot.group(1) if aot else 'missing'}, JIT {jit.group(1) if jit else 'missing'})")
    if not rip_ok:
        ok = False
    built = os.path.join(BUILD, "kernel")
    for tag, mtag, name, map_name in (("COMPILER", "CMAP", "Compiler.BIN", "Compiler.MAP"),
                                      ("KERNEL", "MAP", "Kernel.BIN.C", "Kernel.MAP")):
        if tag not in files or mtag not in files:
            print(f"{name}: missing from {serial_log}")
            ok = False
            continue
        for t, n in ((tag, name), (mtag, map_name)):
            open(os.path.join(outdir, n), "wb").write(files[t])
        ours = open(os.path.join(built, name), "rb").read()
        ours_map = open(os.path.join(built, map_name), "rb").read()
        print(f"{name}: terryc (build/kernel) vs in-OS (build/selfcheck)")
        ok = verify.compare(name, ours, files[tag], files[mtag]) and ok
        if ours_map == files[mtag]:
            print(f"  MAP: identical ({len(ours_map)} bytes)")
        else:
            print(f"  MAP: differs (terryc {len(ours_map)} / in-OS {len(files[mtag])} bytes)")
            ok = False
    print("kernel8.img (ARM64): terryc vs in-OS")
    if "IMAGE" not in files:
        m = re.search(r"@@ARM64 ERRORS (-?\d+)", data)
        print(f"  missing from {serial_log} (ARM64 errors: {m.group(1) if m else '?'})")
        ok = False
    else:
        img = files["IMAGE"]
        open(os.path.join(outdir, "kernel8.img"), "wb").write(img)
        ours = bytearray(open(arm_img, "rb").read())
        theirs = bytearray(img)
        k = ours.find(arm_time.to_bytes(8, "little"))
        if k >= 0 and k + 8 <= len(theirs):
            ours[k:k + 8] = theirs[k:k + 8] = bytes(8)
        diff = [i for i in range(min(len(ours), len(theirs))) if ours[i] != theirs[i]]
        print(f"  size: terryc {len(ours)} / in-OS {len(theirs)} bytes; "
              f"{len(diff)} differing bytes (SYS_COMPILE_TIME at {k:#x} masked)")
        if diff or len(ours) != len(theirs):
            ok = False
            for i in diff[:8]:
                print(f"    {i:#x}: terryc {ours[i]:02x} in-OS {theirs[i]:02x}")
        else:
            print("  IDENTICAL")
    if not ok:
        raise SystemExit("selfcheck: the in-OS compiler and terryc disagree")
    print("selfcheck: the in-OS compiler and terryc produce identical binaries")


def main():
    global JOBS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["kernel", "iso", "image", "all", "run", "arm64", "run-arm64",
                                    "selfcheck"])
    ap.add_argument("iso", nargs="?", default=os.path.join(BUILD, "Anokos.ISO"))
    ap.add_argument("--vm", default="AnokosBuild")
    ap.add_argument("--timeout", type=int, default=2400)
    ap.add_argument("--wait", type=int, default=40, help="seconds before the `run` screenshot")
    ap.add_argument("--update-src", action="store_true")
    ap.add_argument("--vm-backend", choices=["auto", "qemu", "vbox"], default="auto")
    ap.add_argument("--compiler", choices=["python", "vm"], default="python",
                    help="kernel/all: terryc (Python, default) or the compiler inside TempleOS "
                    "in a VM; arm64: terryc (default) or the cross compiler inside Anokos in QEMU")
    ap.add_argument("-j", "--jobs", type=int, default=JOBS,
                    help=f"terryc compiles to run at once (default: the CPU count, {JOBS}); "
                    "1 compiles one project at a time")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--de", metavar="LIST",
                    help="desktop environments to put in the image, from src/DesktopEnvironments: "
                    "comma-separated names, 'all' (default) or 'none'")
    ap.add_argument("--de-default", metavar="NAME",
                    help="the desktop environment Desktop; starts (default: FdeFa, else the first)")
    ap.add_argument("--no-de-autostart", action="store_true",
                    help="boot to the terminal instead of starting the default desktop")
    ap.add_argument("--board", choices=sorted(ARM64_MACHINES), default="virt")
    ap.add_argument("--firmware", choices=["bios", "efi"], default="bios",
                    help="run: the VM's firmware")
    ap.add_argument("--medium", choices=["iso", "img"], default="iso",
                    help="run: boot build/Anokos.ISO from a CD drive or build/Anokos.img "
                    "from a hard disk")
    ap.add_argument("--disk-ctl", choices=sorted(DISK_CTLS), default="sata",
                    help="run --medium img (QEMU or VirtualBox): the disk's controller")
    ap.add_argument("--img", default=os.path.join(BUILD, "Anokos.img"), help="run: the disk image")
    ap.add_argument("--ovmf", help="run --firmware efi with QEMU: the OVMF firmware file")
    ap.add_argument("--wait2", type=int, default=10,
                    help="run --keys: seconds between typing and the screenshot")
    ap.add_argument("--keys", help="run-arm64: type this on the serial console after boot; "
                    "run: type it in the VM (VirtualBox) after --wait seconds. Python escapes, "
                    "e.g. 'Dir;\\r'. Then take the screenshot")
    a = ap.parse_args()
    JOBS = max(1, a.jobs)
    DESKTOPS["names"] = desktops_chosen(a.de)
    if a.de_default:
        DESKTOPS["default"] = (desktops_chosen(a.de_default) or [None])[0]
        if DESKTOPS["default"] not in DESKTOPS["names"]:
            raise SystemExit(f"--de-default {a.de_default}: not in the --de list")
    DESKTOPS["autostart"] = not a.no_de_autostart
    os.makedirs(BUILD, exist_ok=True)
    uses_vm = a.cmd in ("run", "selfcheck") or (a.cmd in ("kernel", "all") and a.compiler == "vm")
    backend = pick_backend(a.vm_backend) if uses_vm else None
    if a.cmd in ("kernel", "all"):
        if a.compiler == "python":
            # `all` also needs the boot loaders: compile them alongside.
            stage1_python(a.update_src, boot_loader_jobs() if a.cmd == "all" else ())
        else:
            stage1(a.vm, a.timeout, a.update_src, backend)
    if a.cmd == "iso":
        stage2(a.iso)
    if a.cmd in ("image", "all"):
        stage2(a.iso, img=os.path.join(BUILD, "Anokos.img"))
    if a.cmd == "run":
        run(a.vm, a.iso, a.wait, backend, a.headless, a.firmware, a.medium, a.disk_ctl,
            a.img, a.keys, a.wait2, a.ovmf)
    if a.cmd == "arm64":
        if a.compiler == "python":
            arm64_python()
        else:
            arm64(a.timeout)
    if a.cmd == "run-arm64":
        run_arm64(a.board, a.headless, a.wait, keys=a.keys)
    if a.cmd == "selfcheck":
        selfcheck(a.vm, a.timeout, backend)


if __name__ == "__main__":
    main()
