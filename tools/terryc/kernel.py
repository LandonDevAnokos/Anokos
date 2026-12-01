"""The kernel and the Anokos task functions that compile-time code calls.

`#exe {}` blocks and constant expressions are compiled with the port's
own compiler (JIT mode) and run on the x86 emulator (x86emu.py).  When
that code calls a kernel function (StreamPrint, Option, StrNew, GetStr,
Mount2...), the call lands here, in Python.

`init()` builds the environment the in-OS build compiles in: the Anokos task
task's hash table with the compiler's tables (CInit), the kernel's classes
and #defines (src/Kernel/KernelA.TH, JIT-compiled) and the declarations of
prelude.TC, whose functions are bound to the Python builtins below.

The answers to the kernel configuration questions (KCfg.TC) come from
`stdin`, like In() in tools/stage1/AnokosBuild.HC.
"""
import os
import struct
import sys
import time

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem, MemError
import vfs
import x86emu

HERE = os.path.dirname(os.path.abspath(__file__))

# What AnokosBuild.HC types for the kernel configuration (In()).
DISTRO_CFG_ANSWERS = b"TB\nScale2Mem(2048,0x40000)\nT\n\n\n\n\n"


class Env:
    stdin = bytearray()
    out = []            # Print output (for debugging)
    verbose = False
    handles = {}        # address -> Python object (CDoc...)
    fs_block = 0
    builtins_bound = {}
    compile_time = None  # CDate for Now(); None = current time
    # blkdev.ins_base0, ins_base1, ins_unit of the VM that built the checked-in
    # kernel (its CD drive: secondary IDE, unit 0).
    blkdev_ins = (0x170, 0, 0)


# ------------------------------------------------------------- Call()

def Call(x, args=()):
    """Call(machine_code) (KernelB.TH _CALL): run compiled code, return RAX."""
    cpu = x86emu.get_cpu()
    if x is None:
        return 0
    if isinstance(x, int):
        addr = x
    else:
        addr = x.addr
        if addr is None:
            # AOT-mode code compiled for the compiler itself (LexExpression
            # while CCF_AOT_COMPILE): copy it somewhere it can run.
            addr = mem.alloc_bytes(x.data)
            x.addr = addr
    return I64(cpu.call(addr, args))   # RAX as an I64


def run_builtin(cpu, addr):
    """Called by the emulator for a CALL into a Python builtin.  Returns
    (RAX value or None, bytes the callee pops)."""
    entry = mem.funs[addr]
    if not isinstance(entry, tuple):
        res = entry(cpu)
        return res, 0
    fn, f = entry
    n = f.arg_cnt
    args = [I64(cpu.arg(i)) for i in range(n)]
    argv = None
    if Bt(f.flags, Ff_DOT_DOT_DOT):
        argc = cpu.arg(n)
        argv = [I64(cpu.arg(n + 1 + i)) for i in range(argc)]
    res = fn(*args, argv=argv) if argv is not None else fn(*args)
    pop = 0
    if (Bt(f.flags, Ff_RET1) or Bt(f.flags, Ff_ARGPOP)) and not Bt(f.flags, Ff_NOARGPOP):
        pop = n * 8
    return res, pop


def SysSymImportsResolve(st, ld_flags=0):
    """SysSymImportsResolve (KLoad.TC): patch modules that import st.  No
    module imports from the JIT environment here."""
    return 0


def UndefinedExtern(cpu=None):
    raise TerryCExcept(char_const("UndefExt"), "Undefined Extern")


# ------------------------------------------------------------ strings

def rs(addr):
    """C string at an emulated address (None for NULL)."""
    if not addr:
        return None
    return mem.read_str(addr)


def new_str(b):
    return mem.alloc_str(b)


def _f64(v):
    return struct.unpack("<d", struct.pack("<Q", v & M64))[0]


def _out_str(s, ln, flags):
    s = s or b""
    i = len(s)
    if flags & PRTF_TRUNCATE and i > ln:
        i = ln
        s = s[:i]
    pad = b" " * max(0, ln - i)
    return s + pad if flags & PRTF_LEFT_JUSTIFY else pad + s


def _num_out(digits, ln, flags):
    """sp_out_num of StrPrintJoin: digits (most significant first)."""
    k = len(digits)
    i = 1 if flags & PRTF_NEG else 0
    if ln < 0:
        ln = 0
    if flags & PRTF_TRUNCATE and k + i > ln:
        k = ln - i
    if k < 0:
        k = 0
    digits = digits[len(digits) - k:] if k < len(digits) else digits
    out = bytearray()
    if flags & PRTF_PAD_ZERO:
        if flags & PRTF_NEG:
            out += b"-"
        out += b"0" * max(0, ln - k - i)
    else:
        out += b" " * max(0, ln - k - i)
        if flags & PRTF_NEG:
            out += b"-"
    out += digits
    return bytes(out)


def StrPrintJoin(fmt, argv):
    """StrPrintJoin (StrPrint.TC) for the formats compile-time code uses:
    d u X x s c C z Z q Q D T f and %.  argv are I64 values (strings are
    emulated addresses)."""
    out = bytearray()
    i = 0
    cur = 0
    n = len(fmt)

    def nxt():
        nonlocal cur
        if cur >= len(argv):
            raise TerryCExcept(char_const("StrPrint"))
        v = argv[cur]
        cur += 1
        return v

    while i < n:
        ch = fmt[i]
        i += 1
        if ch != 0x25:
            out.append(ch)
            continue
        flags = 0
        if i < n and fmt[i] == ord("-"):
            flags |= PRTF_LEFT_JUSTIFY
            i += 1
        if i < n and fmt[i] == ord("0"):
            flags |= PRTF_PAD_ZERO
            i += 1
        ln = 0
        while i < n and 0x30 <= fmt[i] <= 0x39:
            ln = ln * 10 + fmt[i] - 0x30
            i += 1
        if i < n and fmt[i] == ord("*"):
            i += 1
            ln = nxt()
        dec_len = 0
        if i < n and fmt[i] == ord("."):
            i += 1
            while i < n and 0x30 <= fmt[i] <= 0x39:
                dec_len = dec_len * 10 + fmt[i] - 0x30
                i += 1
            if i < n and fmt[i] == ord("*"):
                i += 1
                dec_len = nxt()
            flags |= PRTF_DECIMAL
        aux = 0
        while i < n:
            c = fmt[i]
            if c == ord("$"):
                flags |= PRTF_DOLLAR
            elif c == ord("/"):
                flags |= PRTF_SLASH
            elif c == ord(","):
                flags |= PRTF_COMMA
            elif c == ord("t"):
                flags |= PRTF_TRUNCATE
            elif c == ord("l"):
                pass
            elif c == ord("h"):
                i += 1
                flags |= PRTF_AUX_FMT_NUM
                if i < n and fmt[i] == ord("*"):
                    i += 1
                    aux = nxt()
                    continue
                neg = False
                if i < n and fmt[i] == ord("-"):
                    neg = True
                    i += 1
                while i < n and 0x30 <= fmt[i] <= 0x39:
                    aux = aux * 10 + fmt[i] - 0x30
                    i += 1
                if neg:
                    aux = -aux
                continue
            else:
                break
            i += 1
        if i >= n:
            break
        c = chr(fmt[i])
        i += 1
        if c in "sSzZ":
            if c == "s":
                p = rs(nxt())
            elif c == "S":
                p = rs(nxt())
            elif c == "z":
                sub = I64(nxt())
                lst = nxt()
                items = _list_items(lst)
                p = items[sub] if 0 <= sub < len(items) else None
            else:
                sub = I64(nxt())
                name = rs(nxt())
                import cinit
                p = cinit.DefineSub(sub, name)
            out += _out_str(p, ln, flags)
        elif c in "cC":
            v = nxt() & M64
            b = bytearray()
            for k in range(8):
                x = (v >> (8 * k)) & 0xFF
                if not x:
                    break
                b.append(x)
            if c == "C":
                b = bytearray(ToUpper(x) for x in b)
            cnt = aux if flags & PRTF_AUX_FMT_NUM else 1
            for _ in range(max(0, cnt)):
                out += _out_str(bytes(b), ln, flags)
        elif c in "du":
            m = nxt() & M64
            if c == "d" and m >> 63:
                flags |= PRTF_NEG
                m = (-m) & M64
            out += _num_out(str(m).encode(), ln, flags)
        elif c in "Xx":
            m = nxt() & M64
            d = ("%X" % m).encode()
            if c == "x":
                d = d.lower()
            out += _num_out(d, ln, flags)
        elif c == "b":
            m = nxt() & M64
            out += _num_out(bin(m)[2:].encode(), ln, flags)
        elif c in "qQ":
            p = rs(nxt()) or b""
            if c == "Q":
                p = p.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n").replace(b"\t", b"\\t")
            out += _out_str(p, ln, flags)
        elif c in "DT":
            v = nxt()
            t = _cdate_to_struct(v)
            if c == "D":
                p = b"%02d/%02d/%02d" % (t.tm_mon, t.tm_mday, t.tm_year % 100)
            else:
                p = b"%02d:%02d:%02d" % (t.tm_hour, t.tm_min, t.tm_sec)
            out += _out_str(p, ln, flags)
        elif c in "fegn":
            d = _f64(nxt())
            if c == "f":
                p = (b"%." + str(dec_len).encode() + b"f") % d
            else:
                p = (b"%" + c.encode()) % d
            out += _out_str(p, ln, flags)
        elif c == "%":
            out.append(0x25)
        elif c in "pP":
            out += ("%X" % (nxt() & M64)).encode()
        else:
            pass
    return bytes(out)


def _list_items(addr):
    """A "\\0"-separated list ending with an empty string, in memory."""
    items = []
    p = addr
    while True:
        s = mem.read_str(p)
        if not s:
            break
        items.append(s)
        p += len(s) + 1
    return items


def _cdate_to_struct(v):
    return time.gmtime(0)


def MStrPrint(fmt, *args):
    """MStrPrint for compiler code that passes Python values: bytes for %s,
    ints otherwise."""
    if isinstance(fmt, str):
        fmt = fmt.encode("latin-1")
    argv = []
    for a in args:
        if isinstance(a, (bytes, bytearray)):
            argv.append(new_str(bytes(a)))
        elif isinstance(a, float):
            argv.append(struct.unpack("<q", struct.pack("<d", a))[0])
        elif a is None:
            argv.append(0)
        else:
            argv.append(int(a))
    return StrPrintJoin(bytes(fmt), argv)


# ------------------------------------------------------------ input

def _getc():
    if not Env.stdin:
        return 0
    c = Env.stdin[0]
    del Env.stdin[0]
    return c


def _getline():
    line = bytearray()
    while Env.stdin:
        c = _getc()
        if c == 10:
            break
        if c != 13:
            line.append(c)
    return bytes(line)


def _print(b):
    Env.out.append(b)
    if Env.verbose:
        sys.stdout.write(b.decode("latin-1"))


# ------------------------------------------------------------ builtins

def b_Print(fmt, argv=()):
    _print(StrPrintJoin(rs(fmt) or b"", argv))
    return 0


def b_PutChars(ch):
    b = bytearray()
    for k in range(8):
        x = (ch >> (8 * k)) & 0xFF
        if not x:
            break
        b.append(x)
    _print(bytes(b))
    return 0


def b_StreamPrint(fmt, argv=()):
    StreamPrint(StrPrintJoin(rs(fmt) or b"", argv))
    return 0


def b_StreamDir():
    StreamDir()
    return 0


def b_StreamDoc(doc):
    d = Env.handles[doc]
    for kind, text in d:
        if kind == "t":
            StreamPrint(text)
        elif kind == "n":
            StreamPrint(b"\n")
        elif kind == "\t":
            StreamPrint(b"\t")
    return 0


def b_Option(num, val):
    return Option(num, val & 0xFF)


def b_GetOption(num):
    return GetOption(num)


def b_Cd(dirname=0, make_dirs=0):
    d = rs(dirname)
    return 1 if vfs.Cd(d) else 0


def b_Now():
    if Env.compile_time is not None:
        return Env.compile_time
    return now_cdate()


def now_cdate():
    """CDate (KDate.TC): days since the TempleOS epoch in the high 32 bits,
    time of day in units of 1/CDATE_FREQ s in the low 32 bits."""
    t = time.time()
    days = int(t // 86400) + 719528   # days from year 0 (mktime epoch offset)
    frac = int((t % 86400) * CDATE_FREQ)
    return (days << 32) | (frac & 0xFFFFFFFF)


def b_MAlloc(size, mem_task=0):
    return mem.alloc(size)


def b_CAlloc(size, mem_task=0):
    return mem.alloc(size)


def b_Free(addr):
    return 0


def b_StrNew(buf, mem_task=0):
    return new_str(rs(buf) or b"")


def b_MStrPrint(fmt, argv=()):
    return new_str(StrPrintJoin(rs(fmt) or b"", argv))


def b_StrPrint(dst, fmt, argv=()):
    s = StrPrintJoin(rs(fmt) or b"", argv)
    mem.write_bytes(dst, s + b"\0")
    return dst


def b_StrCmp(a, b):
    return I64(StrCmp(rs(a) or b"", rs(b) or b""))


def b_StrCpy(dst, src):
    mem.write_bytes(dst, (rs(src) or b"") + b"\0")
    return dst


def b_MemSet(dst, val, cnt):
    if cnt > 0:
        mem.write_bytes(dst, bytes([val & 0xFF]) * cnt)
    return dst


def b_MemCpy(dst, src, cnt):
    if cnt > 0:
        mem.write_bytes(dst, mem.read_bytes(src, cnt))
    return dst


def b_LstMatch(needle, lst, flags=0):
    n = rs(needle) or b""
    for i, it in enumerate(_list_items(lst)):
        if (it.upper() == n.upper()) if flags & LMF_IGNORE_CASE else it == n:
            return i
    return -1 & M64


def b_Str2I64(st, radix=10, _end_ptr=0):
    s = (rs(st) or b"").strip()
    try:
        if s[:2].lower() == b"0x":
            return int(s[2:], 16) & M64
        return int(s or b"0", radix) & M64
    except ValueError:
        return 0


def _let2let(ch):
    """Let2Let (DskDrv.HC): 0 is the current drive (the build runs on B:),
    ':' the boot drive (the build VM boots from its CD, T:)."""
    ch &= 0xFF
    if ch == 0:
        return ord("B")
    if ch == ord(":"):
        return ord("T")
    if ch == ord("~"):
        return ord("C")
    return ToUpper(ch)


def b_Let2Let(drv_let=0):
    return _let2let(drv_let)


def b_Drv2Let(dv=0):
    return ord("B")


def b_GetChar(_scan_code=0, echo=1, raw_cursor=0):
    return _getc()


def b_GetS(buf, size, allow_ext=1):
    s = _getline()[:max(0, size - 1)]
    mem.write_bytes(buf, s + b"\0")
    return len(s)


def b_GetStr(msg=0, dft=0, flags=0):
    s = _getline()
    if not s and dft:
        s = rs(dft)
    return new_str(s)


def b_GetI64(msg=0, dft=0, lo=I64_MIN, hi=I64_MAX):
    s = _getline().strip()
    if not s:
        return dft
    v = I64(b_Str2I64(new_str(s)))
    return min(max(v, I64(lo)), I64(hi)) & M64


def _doc_new():
    a = mem.alloc(16)
    Env.handles[a] = []
    return a


def _doc_print(doc, text):
    """DocPrint -> DocPutS: text, new line and tab entries (no $ cmds)."""
    d = Env.handles[doc]
    cur = bytearray()
    for c in text:
        if c in (10, 9):
            if cur:
                d.append(("t", bytes(cur)))
                cur = bytearray()
            d.append(("n" if c == 10 else "\t", None))
        elif c == 13:
            continue
        else:
            cur.append(c)
    if cur:
        d.append(("t", bytes(cur)))


def b_DocNew(filename=0, task=0):
    return _doc_new()


def b_DocPrint(doc=0, fmt=0, argv=()):
    _doc_print(doc, StrPrintJoin(rs(fmt) or b"", argv))
    return 0


def b_DocDel(doc):
    Env.handles.pop(doc, None)
    return 0


BDT_RAM_ = 1


def _let2blkdevtype(drv_let):
    """Let2BlkDevType (DskDrv.HC) for the stock drive letter layout."""
    if ord("A") <= drv_let <= ord("B"):
        return BDT_RAM
    if ord("C") <= drv_let <= ord("L"):
        return BDT_ATA
    if ord("M") <= drv_let <= ord("P"):
        return BDT_ISO_FILE_READ
    if ord("Q") <= drv_let <= ord("S"):
        return BDT_ISO_FILE_WRITE
    if ord("T") <= drv_let <= ord("Z"):
        return BDT_ATAPI
    return 0


def b_Mount2(boot_drv_let, _doc, _caller_is_prtdsk):
    """Mount2 (stock Adam/ABlkDev/Mount.HC), as called by KCfgAddDev: asks
    for drives and writes BlkDevAdd() calls into _doc.  ATARep() probes
    the hardware; here it only takes its one key press."""
    boot_drv_let &= 0xFF
    if boot_drv_let:
        boot_drv_let = _let2let(boot_drv_let)
    total = 0
    while True:
        cnt = 0
        drv_let = _let2let(_getc())
        typ = _let2blkdevtype(drv_let)
        if typ:
            whole_drv = 0
            doc = _doc
            make_free = 0
            unit = 0
            prt_num = I64_MIN
            addr_buf = blks_buf = base0_buf = base1_buf = b""
            filename = None
            if typ == BDT_RAM:
                addr_buf = _getline()
            if typ in (BDT_RAM, BDT_ISO_FILE_WRITE):
                blks_buf = _getline()
            elif typ == BDT_ISO_FILE_READ:
                filename = _getline()
            elif typ in (BDT_ATA, BDT_ATAPI):
                if typ == BDT_ATA:
                    s = _getline().strip()
                    if s:
                        prt_num = I64(b_Str2I64(new_str(s)))
                num_hints = 0
                _getc()   # ATARep: the "exit all applications" prompt
                while True:
                    base0_buf = _getline()
                    if I64(b_Str2I64(new_str(base0_buf))) or (typ == BDT_ATAPI and boot_drv_let):
                        break
                if typ != BDT_ATAPI or base0_buf:
                    if typ == BDT_ATAPI:
                        base1_buf = b"0"
                    else:
                        while True:
                            base1_buf = _getline()
                            if I64(b_Str2I64(new_str(base1_buf))):
                                break
                    while True:
                        unit = _getc() - ord("0")
                        if 0 <= unit <= 1:
                            break
            dp = lambda s: _doc_print(doc, s)  # noqa: E731
            dp(b"bd=BlkDevNextFreeSlot('%c',%d);bd->unit=%d;\n" % (drv_let, typ, unit))
            if typ == BDT_RAM:
                if not addr_buf:
                    addr_buf = b"0"
                dp(b"bd->RAM_dsk=%s;\n" % addr_buf)
            if typ in (BDT_RAM, BDT_ISO_FILE_WRITE):
                if not blks_buf:
                    blks_buf = b"0"
                dp(b"bd->max_blk=(%s)-1;\n" % blks_buf)
                dp(b"bd->drv_offset=19<<2+(DVD_BLK_SIZE*2+DVD_BOOT_LOADER_SIZE)/BLK_SIZE;\n")
            elif typ == BDT_ISO_FILE_READ:
                dp(b'bd->file_dsk_name=AStrNew("%s");\n' % vfs.FileNameAbs(filename))
                dp(b"bd->drv_offset=19<<2+(DVD_BLK_SIZE*2+DVD_BOOT_LOADER_SIZE)/BLK_SIZE;\n")
            elif typ in (BDT_ATA, BDT_ATAPI):
                if typ == BDT_ATAPI and not base0_buf:
                    dp(b"GetBaseUnit(bd);\n")
                    if drv_let == boot_drv_let:
                        make_free = 1
                else:
                    dp(b"bd->base0=%s;bd->base1=%s;\n" % (base0_buf, base1_buf))
            dp(b"BlkDevAdd(bd,%d,%d,%d);\n" % (prt_num, whole_drv, make_free))
            cnt += 1
        total += cnt
        if not ((cnt and not _caller_is_prtdsk) or (not total and _doc)):
            break
    return 0


BUILTINS = {
    "Print": b_Print, "PutChars": b_PutChars, "StreamPrint": b_StreamPrint,
    "StreamDir": b_StreamDir, "StreamDoc": b_StreamDoc, "Option": b_Option,
    "GetOption": b_GetOption, "Cd": b_Cd, "Now": b_Now, "MAlloc": b_MAlloc,
    "CAlloc": b_CAlloc, "Free": b_Free, "StrNew": b_StrNew, "MStrPrint": b_MStrPrint,
    "StrPrint": b_StrPrint, "StrCmp": b_StrCmp, "StrCpy": b_StrCpy, "MemSet": b_MemSet,
    "MemCpy": b_MemCpy, "LstMatch": b_LstMatch, "Str2I64": b_Str2I64,
    "Let2Let": b_Let2Let, "Drv2Let": b_Drv2Let, "GetChar": b_GetChar, "GetS": b_GetS,
    "GetStr": b_GetStr, "GetI64": b_GetI64, "Mount2": b_Mount2, "DocNew": b_DocNew,
    "DocPrint": b_DocPrint, "DocDel": b_DocDel,
}


def export_builtins():
    """An export symbol _TC_<name> per builtin, at the builtin's address, for
    prelude.TC's `_extern TC_<name>` declarations."""
    for name, fn in BUILTINS.items():
        a = mem.fun_addr(fn)
        tmpex = CHashExport()
        tmpex.str = b"_TC_" + name.encode()
        tmpex.type = HTT_EXPORT_SYS_SYM | HTF_IMM
        tmpex.val = a
        HashAdd(tmpex, Fs.hash_table)
        Env.builtins_bound[name] = a


def bind_builtins():
    """Pair each builtin's address with its CHashFun (for its args)."""
    for name, fn in BUILTINS.items():
        f = HashFind(name.encode(), Fs.hash_table, HTT_FUN)
        if not f:
            raise RuntimeError(f"prelude has no declaration of {name}")
        a = Env.builtins_bound[name]
        mem.funs[a] = (fn, f)


def _class_member(cls_name, member):
    c = HashFind(cls_name, Fs.hash_table, HTT_CLASS)
    m = MemberFind(member, c) if c else None
    return c, m


def init(root, opcodes=None, quiet=True):
    """Set up the compile environment (see the module docstring)."""
    import link
    link.link()
    import cinit
    import lexer
    lexer.Glbl.quiet = quiet
    Fs.hash_table = HashTableNew(2048)
    Fs.hash_table.name = "anokos"
    QueInit(Fs.cc_head)
    vfs.mount(root)
    UndefinedExtern_addr = mem.fun_addr(UndefinedExtern)  # noqa: F841
    cinit.CInit(opcodes or os.path.join(root, "Compiler", "OpCodes.DD"))
    cpu = x86emu.get_cpu()
    # JIT-compile the kernel's classes and #defines, then the prelude.
    ExePutS2(b'#include "::/Kernel/KernelA.TH";', b"B:/Home/Prelude.TC")
    ExePutS2(b'#include "::/Compiler/CompilerA.TH";', b"B:/Home/Prelude.TC")
    export_builtins()
    with open(os.path.join(HERE, "prelude.TC"), "rb") as f:
        ExePutS2(f.read(), b"B:/Home/Prelude.TC")
    bind_builtins()
    # FS: a CTask for the code that reads Fs->...
    c = HashFind(b"CTask", Fs.hash_table, HTT_CLASS)
    Env.fs_block = mem.alloc(c.size if c else 0x1000)
    cpu.fs_base = Env.fs_block
    m = MemberFind(b"addr", c) if c else None
    if m:
        mem.write(Env.fs_block + m.offset, 8, Env.fs_block)
    cpu.gs_base = mem.alloc(0x1000)
    # blkdev.ins_base0... of the machine the in-OS build ran on.
    g = HashFind(b"blkdev", Fs.hash_table, HTT_GLBL_VAR)
    if g:
        bc = g.var_class
        for name, v in zip((b"ins_base0", b"ins_base1", b"ins_unit"), Env.blkdev_ins):
            m = MemberFind(name, bc)
            if m:
                mem.write(g.data_addr + m.offset, m.member_class.size or 8, v)
    vfs.Cd(b"B:/")
