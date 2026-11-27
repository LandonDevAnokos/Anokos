"""Compile drivers and the BIN writer: port of src/Compiler/CMain.TC, plus
ExeCmdLine (src/Kernel/KTask.TC) and MapFileWrite/HashEntrySize
(src/Compiler/CHash.TC).

AOT:  Cmp(prj) -> CmpBuf("#include \\"prj\\"") -> CmpJoin
        loop: LexStmt2Bin -> code appended to the module, IET_MAIN entry
      -> patch table -> CBinFile header -> the .BIN bytes
JIT:  ExePutS(text) -> ExeCmdLine: LexStmt2Bin one statement, Call it.

Files the compiler writes (the .BIN.Z and .MAP.Z of Cmp) are kept in
`written_files` (TempleOS name -> bytes) instead of being written into the
B: tree; Cmp's `host_out`/`host_map` arguments also write them to host
paths.  `last_bin`/`last_map` hold the latest outputs for verify.py.

The CAOT of a module keeps its code in `aot.buf`, which is one of:
  * a bytearray (CmpJoin result of an AOT compile),
  * a prs_lib.CodeBuf (after OptPass789A copied an IC_ASM block into a
    function's code buffer; patched there),
  * an int address in mem.py (JIT asm).
"""
import struct
import sys

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem
import vfs
import lexer

written_files = {}    # TempleOS file name (bytes) -> bytes
last_bin = None
last_map = None

SIZEOF_CBINFILE = 32


def _FileWrite(name, data):
    """FileWrite: keep the file in written_files."""
    written_files[bytes(name)] = bytes(data)
    return True


# ------------------------------------------------------------ buffers

def _bbase(buf):
    """The address a CAOT buffer's first byte is at (0 for AOT buffers)."""
    if isinstance(buf, int):
        return buf
    a = getattr(buf, "addr", None)
    return a if isinstance(a, int) else 0


def _bread(buf, off, size):
    if isinstance(buf, int):
        return mem.read(buf + off, size)
    data = buf if isinstance(buf, (bytearray, bytes)) else buf.data
    return int.from_bytes(data[off:off + size], "little")


def _bwrite(buf, off, size, val):
    val &= (1 << (8 * size)) - 1
    if isinstance(buf, int):
        mem.write(buf + off, size, val)
        return
    data = buf if isinstance(buf, bytearray) else buf.data
    data[off:off + size] = val.to_bytes(size, "little")


def _bbytes(buf, off, n):
    if isinstance(buf, int):
        return mem.read_bytes(buf + off, n)
    data = buf if isinstance(buf, (bytearray, bytes)) else buf.data
    return bytes(data[off:off + n])


_AAT_SIZE = {AAT_ADD_U8: 1, AAT_SUB_U8: 1, AAT_ADD_U16: 2, AAT_SUB_U16: 2,
             AAT_ADD_U32: 4, AAT_SUB_U32: 4, AAT_ADD_U64: 8, AAT_SUB_U64: 8}


def _aat_patch(buf, off, typ, rip2):
    """`*ptr(Ux *)+=rip2` / `-=rip2` for an AAT_ type."""
    size = _AAT_SIZE.get(typ)
    if size is None:
        return
    v = _bread(buf, off, size)
    if typ & 1:
        v -= rip2
    else:
        v += rip2
    _bwrite(buf, off, size, v)


# ------------------------------------------------------------- CMain.TC

def LexStmt2Bin(cc, _type, cmp_flags=0):
    """LexStmt2Bin (CMain.TC): compile one statement.  AOT: the code is
    appended to the module and its offset returned.  JIT: returns the
    MachineCode.  INVALID_PTR if there was no code."""
    res = INVALID_PTR
    if _type is not None:
        _type.v = RT_I64
    Btr(cc, "flags", CCf_PASS_TRACE_PRESENT)
    if cc.aot_depth == 2:
        COCPush(cc)
    COCInit(cc)
    if not PrsStmt(cc, 0, None, cmp_flags):
        if cc.coc.coc_head.next is not cc.coc.coc_head:
            cc.coc.coc_head.last.ic_flags &= ~ICF_RES_NOT_USED
            ICAdd(cc, IC_RETURN_VAL2, 0, None)
            ICAdd(cc, IC_RET, 0, None)
            size = Ref(0)
            res = COCCompile(cc, size, None, _type, True)
            if res:
                if cc.flags & CCF_AOT_COMPILE:
                    if Bt(cc.opts, OPTf_ARM64):
                        A64AOTAlign(cc, 8)
                    j = cc.aotc.rip
                    k = (size.v + 7) >> 3
                    data = bytes(res.data[:size.v])
                    data += bytes(k * 8 - len(data))   # MAlloc slack; zero here
                    for i in range(k):
                        AOTStoreCodeU64(cc, int.from_bytes(data[i * 8:i * 8 + 8], "little"))
                    NoteUndefBytes(cc, j + size.v, k * 8 - size.v)
                    res = j
            else:
                res = INVALID_PTR
    else:
        QueDel(cc.coc.coc_head)
    if cc.aot_depth == 2:
        tmpcbh = COCPopNoFree(cc)
        COCAppend(cc, tmpcbh)
    return res


def CmpJoin(cc, cmp_flags, map_name=None, mapfile_drv_let=0):
    """CmpJoin (CMain.TC): compile into a new CAOT (a module, or a nested
    asm block) with its own global hash table."""
    old_aot = cc.aotc
    okay = True
    htc = CLexHashTableContext()
    res = CAOT()
    parent = cc.aot
    if parent:
        res.parent_aot = parent
        QueIns(res, parent.last)
    else:
        QueInit(res)
    cc.aot = res

    QueInit(res.ie)
    cc.aotc = aotc = CAOTCtrl()
    cc.aot_depth += 1

    aotc.bin = bytearray()
    aotc.max_align_bits = 0
    aotc.org = INVALID_PTR

    htc.copy_from(cc.htc)
    if cc.htc.fun:
        cc.htc.glbl_hash_table = HashTableNew(128)
    else:
        cc.htc.glbl_hash_table = HashTableNew(1024)
    if cc.flags & CCF_AOT_COMPILE:
        cc.htc.define_hash_table = cc.htc.glbl_hash_table
        if cc.aot_depth <= 1:
            cc.htc.glbl_hash_table.next = cmp.asm_hash
        else:
            cc.htc.glbl_hash_table.next = htc.glbl_hash_table
    else:
        cc.htc.glbl_hash_table.next = Fs.hash_table
    cc.htc.hash_table_lst = cc.htc.local_hash_table = HashTableNew(16)
    cc.htc.local_hash_table.next = cc.htc.glbl_hash_table
    cc.htc.local_var_lst = cc.htc.fun   # TerryC local vars
    cc.htc.fun = None
    try:
        if cmp_flags & CMPF_LEX_FIRST:
            Lex(cc)
        if not (cmp_flags & CMPF_ONE_ASM_INS):
            cmp_flags |= CMPF_PRS_SEMICOLON
        if cc.flags & CCF_AOT_COMPILE:
            while cc.token != TK_EOF:
                buf = LexStmt2Bin(cc, None, cmp_flags)
                if buf != INVALID_PTR:
                    tmpie = CAOTImportExport()
                    tmpie.type = IET_MAIN
                    tmpie.rip = buf
                    QueIns(tmpie, res.last_ie)
                if cmp_flags & CMPF_ASM_BLK:
                    break
        else:
            PrsStmt(cc, 0, None, cmp_flags)
        AOTGlblsResolve(cc, res)
    except TerryCExcept as e:
        if e.ch == EXCEPT_COMPILER and not (cmp_flags & CMPF_ASM_BLK):
            okay = False
        else:
            # The catch block runs, then the exception goes on (TempleOS
            # re-throws when catch_except isn't set).
            raise
    if not okay:
        if cc.error_cnt < 1:
            cc.error_cnt = 1
        cc.aot = res.parent_aot
        res = None
    else:
        if map_name:
            MapFileWrite(cc.htc.glbl_hash_table, map_name, mapfile_drv_let)
        n = aotc.num_bin_U8s
        if not n:
            res.buf = None
        else:
            data = bytes(aotc.bin[:n])
            if len(data) < n:
                data += bytes(n - len(data))
            if cc.flags & CCF_AOT_COMPILE:
                res.buf = bytearray(data)
            else:
                if aotc.org == INVALID_PTR:
                    res.buf = mem.alloc(n)
                else:
                    res.buf = aotc.org
                mem.write_bytes(res.buf, data)
        res.aot_U8s = n
        res.abss = aotc.abss
        res.heap_glbls = aotc.heap_glbls
        res.max_align_bits = aotc.max_align_bits
        res.org = aotc.org
    cc.aot = parent
    cc.htc.copy_from(htc)
    cc.aotc = old_aot
    cc.aot_depth -= 1
    return res


def CmpBuf(buf, map_name=None, error_cnt=None, warning_cnt=None, mapfile_drv_let=0):
    """CmpBuf (CMain.TC): AOT compile a text.  error_cnt/warning_cnt are
    Refs."""
    cc = CmpCtrlNew(buf, CCF_DONT_FREE_BUF)
    cc.flags |= CCF_AOT_COMPILE
    QueIns(cc, Fs.last_cc)
    try:
        res = CmpJoin(cc, CMPF_LEX_FIRST, map_name, mapfile_drv_let)
    finally:
        QueRem(cc)
    if res:
        res.arm64 = Bt(cc.opts, OPTf_ARM64)
    if error_cnt is not None:
        error_cnt.v = cc.error_cnt
    if warning_cnt is not None:
        warning_cnt.v = cc.warning_cnt
    return res


def _patch_ie(cc, buf, off, typ, i, ptr):
    """The `switch [tmpie->type]` patch of CmpFixUpJITAsm/AOTAsm: store
    target i at buffer offset off, whose address is ptr."""
    if typ in (IET_REL_I0, IET_IMM_U0):
        return
    if typ == IET_REL_I8:
        if not (I8_MIN <= i - ptr - 1 <= I8_MAX):
            LexExcept(cc, "Branch out of range at ")
        _bwrite(buf, off, 1, i - ptr - 1)
    elif typ == IET_IMM_U8:
        _bwrite(buf, off, 1, i)
    elif typ == IET_REL_I16:
        if not (I16_MIN <= i - ptr - 2 <= I16_MAX):
            LexExcept(cc, "Branch out of range at ")
        _bwrite(buf, off, 2, i - ptr - 2)
    elif typ == IET_IMM_U16:
        _bwrite(buf, off, 2, i)
    elif typ == IET_REL_I32:
        if not (I32_MIN <= i - ptr - 4 <= I32_MAX):
            LexExcept(cc, "Branch out of range at ")
        _bwrite(buf, off, 4, i - ptr - 4)
    elif typ == IET_IMM_U32:
        _bwrite(buf, off, 4, i)
    elif typ == IET_REL_I64:
        _bwrite(buf, off, 8, i - ptr - 8)
    elif typ == IET_IMM_I64:
        _bwrite(buf, off, 8, i)


def CmpFixUpJITAsm(cc, tmpaot):
    """CmpFixUpJITAsm (CMain.TC): relocate a JIT asm block in place and
    add its `::` labels to Fs->hash_table."""
    base = _bbase(tmpaot.buf)
    rip2 = base + tmpaot.rip
    s = None
    tmpa = tmpaot.abss
    while tmpa:
        tmpa1 = tmpa.next
        _aat_patch(tmpaot.buf, tmpaot.rip + tmpa.rip, tmpa.type, rip2)
        tmpa = tmpa1
    tmpex = None
    g_lb = None
    i = 0
    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        tmpie1 = tmpie.next
        if tmpie.str:
            s = tmpie.str
        t = tmpie.type
        if IET_REL32_EXPORT <= t <= IET_IMM64_EXPORT:
            tmpex = CHashExport()
            tmpex.str = s
            s = None
            tmpex.type = HTT_EXPORT_SYS_SYM | HTF_IMM
            if t == IET_IMM32_EXPORT or t == IET_IMM64_EXPORT:
                tmpex.val = tmpie.rip
            else:
                tmpex.val = tmpie.rip + rip2
            tmpex.src_link = tmpie.src_link
            tmpie.src_link = None
            HashAdd(tmpex, Fs.hash_table)
            f = globals().get("SysSymImportsResolve")
            if f:
                f(tmpex.str)
        elif IET_REL_I0 <= t <= IET_IMM_I64:
            if tmpie.str:
                if tmpie.flags & IEF_GOTO_LABEL:
                    g_lb = COCGoToLabelFind(cc, s)
                    if not g_lb:
                        print("Unresolved Reference:%s" % s.decode("latin-1"))
                    else:
                        g_lb.use_cnt += 1
                        g_lb = OptLabelFwd(g_lb)
                        i = g_lb.addr + base
                    tmpex = None
                else:
                    tmpex = HashFind(s, Fs.hash_table, HTG_ALL - HTT_IMPORT_SYS_SYM)
                    if not tmpex:
                        print("Unresolved Reference:%s" % s.decode("latin-1"))
                    else:
                        if tmpex.type & HTT_FUN:
                            i = tmpex.exe_addr
                        elif tmpex.type & HTT_GLBL_VAR:
                            i = tmpex.data_addr
                        else:
                            i = tmpex.val
                    g_lb = None
            if tmpex or g_lb:
                off = tmpaot.rip + tmpie.rip
                _patch_ie(cc, tmpaot.buf, off, t, i, base + off)
        tmpie = tmpie1
    QueRem(tmpaot)


def CmpFixUpAOTAsm(cc, tmpaot):
    """CmpFixUpAOTAsm (CMain.TC): an asm block inside an AOT function:
    move its relocations and imports/exports to the module."""
    aotc = cc.aotc
    rip2 = tmpaot.rip + cc.aotc.rip
    base = _bbase(tmpaot.buf)
    g_lb = None

    tmpa = tmpaot.abss
    while tmpa:
        tmpa1 = tmpa.next
        tmpa.next = aotc.abss
        _aat_patch(tmpaot.buf, tmpaot.rip + tmpa.rip, tmpa.type, rip2)
        aotc.abss = tmpa
        tmpa.rip += rip2
        tmpa = tmpa1

    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        tmpie1 = tmpie.next
        QueRem(tmpie)
        if IET_REL_I0 <= tmpie.type <= IET_IMM_I64:
            if tmpie.str:
                if tmpie.flags & IEF_GOTO_LABEL:
                    g_lb = COCGoToLabelFind(cc, tmpie.str)
                    if not g_lb:
                        print("Unresolved Reference:%s" % tmpie.str.decode("latin-1"))
                    else:
                        g_lb.use_cnt += 1
                        g_lb = OptLabelFwd(g_lb)
                else:
                    g_lb = None
        else:
            g_lb = None

        off = tmpaot.rip + tmpie.rip
        if g_lb:
            i = g_lb.addr + base
            _patch_ie(cc, tmpaot.buf, off, tmpie.type, i, base + off)
        else:
            t = tmpie.type
            if t in (IET_REL32_EXPORT, IET_IMM32_EXPORT, IET_REL64_EXPORT, IET_IMM64_EXPORT,
                     IET_IMM_U0, IET_IMM_U8, IET_IMM_U16, IET_IMM_U32, IET_IMM_I64, IET_REL_I0,
                     IET_REL_I8, IET_REL_I16, IET_REL_I32, IET_REL_I64):
                # sub-switch start:/end: -- every case runs the end: code
                if t == IET_REL_I8:
                    _bwrite(tmpaot.buf, off, 1, _bread(tmpaot.buf, off, 1) - rip2)
                elif t == IET_REL_I16:
                    _bwrite(tmpaot.buf, off, 2, _bread(tmpaot.buf, off, 2) - rip2)
                elif t == IET_REL_I32:
                    _bwrite(tmpaot.buf, off, 4, _bread(tmpaot.buf, off, 4) - rip2)
                elif t == IET_REL_I64:
                    _bwrite(tmpaot.buf, off, 8, _bread(tmpaot.buf, off, 8) - rip2)
                tmpie.rip += rip2
            tmpie.aot = None
            QueIns(tmpie, tmpaot.parent_aot.last_ie)
        tmpie = tmpie1


def _patch_table(tmpaot):
    """The patch table Cmp() writes after the module code (see Load() in
    KLoad.TC).  Returns the bytes up to and including IET_END."""
    out = bytearray()
    # IET_ABS_ADDR
    cnt = 0
    tmpa = tmpaot.abss
    while tmpa:
        if not (tmpa.type & IEF_IMM_NOT_REL):
            cnt += 1
        tmpa = tmpa.next
    if cnt:
        out.append(IET_ABS_ADDR)
        out += struct.pack("<I", cnt & 0xFFFFFFFF)
        out.append(0)
        tmpa = tmpaot.abss
        while tmpa:
            if not (tmpa.type & IEF_IMM_NOT_REL):
                out += struct.pack("<I", tmpa.rip & 0xFFFFFFFF)
            tmpa = tmpa.next
    # IET_DATA_HEAP
    tmphg = tmpaot.heap_glbls
    while tmphg:
        cnt = 0
        tmphgr = tmphg.references
        while tmphgr:
            cnt += 1
            tmphgr = tmphgr.next
        if cnt:
            out.append(IET_DATA_HEAP)
            out += struct.pack("<I", cnt & 0xFFFFFFFF)
            if tmphg.str:
                out += StrNew(tmphg.str) + b"\0"
            else:
                out.append(0)
            out += struct.pack("<Q", tmphg.size & M64)
            tmphgr = tmphg.references
            while tmphgr:
                out += struct.pack("<I", tmphgr.rip & 0xFFFFFFFF)
                tmphgr = tmphgr.next
        tmphg = tmphg.next
    # Do exports first
    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        tmpie1 = tmpie.next
        if not tmpie.type or IET_REL32_EXPORT <= tmpie.type <= IET_IMM64_EXPORT:
            QueRem(tmpie)
            out.append(tmpie.type & 0xFF)
            out += struct.pack("<I", tmpie.rip & 0xFFFFFFFF)
            if tmpie.str:
                out += StrNew(tmpie.str) + b"\0"
            else:
                out.append(0)
        tmpie = tmpie1
    # Do imports second
    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        tmpie1 = tmpie.next
        QueRem(tmpie)
        out.append(tmpie.type & 0xFF)
        if tmpie.aot:
            tmpie.rip += tmpie.aot.rip2
        out += struct.pack("<I", tmpie.rip & 0xFFFFFFFF)
        if tmpie.str:
            out += StrNew(tmpie.str) + b"\0"
        else:
            out.append(0)
        tmpie = tmpie1
    out.append(IET_END)
    return out


last_undef = []   # [(file offset, count)] of bytes uninitialized in the original


def Cmp(filename, map_name=None, out_name=None, mapfile_drv_let=0, host_out=None, host_map=None):
    """Cmp (CMain.TC): AOT compile a .PRJ/.TC file and write the BIN file.
    Returns the error count.  The BIN goes to written_files (and host_out
    if given); the MAP likewise (host_map)."""
    global last_bin, last_map, last_undef
    import asm_lib
    del asm_lib.UNDEF_BYTES[:]
    error_cnt = Ref(0)
    warning_cnt = Ref(0)
    aot_U8s = 0
    size = 0
    fbuf = vfs.ExtDft(filename, b"PRJ.Z")
    fbuf2 = b'#include "' + fbuf + b'"'
    fbuf3 = vfs.ExtDft(map_name, b"MAP.Z") if map_name else None

    tmpaot = CmpBuf(fbuf2, fbuf3, error_cnt, warning_cnt, mapfile_drv_let)
    if fbuf3 and fbuf3 in written_files:
        last_map = written_files[fbuf3]
        if host_map:
            with open(host_map, "wb") as f:
                f.write(last_map)
    if tmpaot and tmpaot.arm64:
        aot_U8s = tmpaot.aot_U8s
        if out_name:
            fbuf2 = vfs.ExtDft(out_name, b"IMG")
        else:
            fbuf2 = vfs.ExtChg(fbuf, b"IMG")
        error_cnt.v += A64ImageWrite(tmpaot, fbuf2)
        size = aot_U8s
        if fbuf2 in written_files:
            last_bin = written_files[fbuf2]
            if host_out:
                with open(host_out, "wb") as f:
                    f.write(last_bin)
    elif tmpaot:
        aot_U8s = tmpaot.aot_U8s
        patch = _patch_table(tmpaot)
        i = len(patch)
        patch += bytes(16)   # MemSet(ptr,0,16)
        # Needs 16 ALIGN
        size = (SIZEOF_CBINFILE + aot_U8s + i + 15) & -16
        hdr = struct.pack("<HBBIqqq",
                          0xEB + 256 * (SIZEOF_CBINFILE - 2),   # jmp
                          tmpaot.max_align_bits & 0xFF,         # module_align_bits
                          0,                                    # reserved
                          BIN_SIGNATURE_VAL,
                          I64(tmpaot.org),
                          SIZEOF_CBINFILE + aot_U8s,            # patch_table_offset
                          size)                                 # file_size
        code = bytes(tmpaot.buf) if tmpaot.buf is not None else b""
        code = code[:aot_U8s] + bytes(max(0, aot_U8s - len(code)))
        bfh = hdr + code + bytes(patch[:size - aot_U8s - SIZEOF_CBINFILE])
        assert len(bfh) == size
        if out_name:
            fbuf2 = vfs.ExtDft(out_name, b"BIN.Z")
        else:
            fbuf2 = vfs.ExtChg(fbuf, b"BIN.Z")
        _FileWrite(fbuf2, bfh)
        last_bin = bfh
        if host_out:
            with open(host_out, "wb") as f:
                f.write(bfh)
    last_undef = sorted((SIZEOF_CBINFILE + rip, n) for rip, n in asm_lib.UNDEF_BYTES)
    print("Errs:%d Warns:%d Code:%X Size:%X" % (error_cnt.v, warning_cnt.v, aot_U8s, size))
    return error_cnt.v


def ExePutS(buf, filename=None, ccf_flags=0, htc=None):
    """ExePutS (CMain.TC): JIT compile and execute text."""
    res = 0
    okay = True
    if not filename:
        filename = lexer.Glbl.tmp_filename
    cc = CmpCtrlNew(buf, ccf_flags | CCF_DONT_FREE_BUF, filename)
    if Fs.last_cc is not Fs.cc_head:
        cc.opts = Fs.last_cc.opts
        if htc:
            cc.flags = (cc.flags & ~CCF_ASM_EXPRESSIONS) | (htc.old_flags & CCF_ASM_EXPRESSIONS)
            cc.htc.copy_from(htc)
    QueIns(cc, Fs.last_cc)
    try:
        Lex(cc)
        res = ExeCmdLine(cc)
    except TerryCExcept as e:
        if e.ch == EXCEPT_COMPILER or e.ch == char_const("Break"):
            okay = False
            res = 0
        else:
            raise
    QueRem(cc)
    return res


def ExePrint(fmt, *args):
    """ExePrint (CMain.TC)."""
    return ExePutS(MStrPrint(fmt, *args))


def ExeFile(name, ccf_flags=0):
    """ExeFile (CMain.TC): JIT compile and execute a file."""
    name2 = SrcFileDft(name)
    st = b'#include "' + name2 + b'";'
    return ExePutS(st, name, ccf_flags)


def ExePutS2(buf, filename=None, ccf_flags=0):
    """ExePutS2 (CMain.TC): like ExePutS, but lets exceptions through."""
    if not filename:
        filename = lexer.Glbl.tmp_filename
    cc = CmpCtrlNew(buf, ccf_flags | CCF_DONT_FREE_BUF, filename)
    if Fs.last_cc is not Fs.cc_head:
        cc.opts = Fs.last_cc.opts
    QueIns(cc, Fs.last_cc)
    Lex(cc)
    res = ExeCmdLine(cc)
    QueRem(cc)
    return res


def ExePrint2(fmt, *args):
    return ExePutS2(MStrPrint(fmt, *args))


def ExeFile2(name, ccf_flags=0):
    name2 = SrcFileDft(name)
    st = b'#include "' + name2 + b'";'
    return ExePutS2(st, name, ccf_flags)


def StreamExePrint(fmt, *args):
    """StreamExePrint (CMain.TC): run text in the context of the code
    around the current AOT #exe{} block."""
    buf = MStrPrint(fmt, *args)
    res = 0
    cc = Fs.last_cc
    if cc is Fs.cc_head:
        PrintErr("Not Compiling\n")
    else:
        if not (cc.flags & CCF_EXE_BLK):
            LexExcept(cc, "StreamExePrint only allowed in AOT compiled #exe{} mode.")
        htc = cc.htc.next
        if htc:
            res = ExePutS(buf, None, 0, htc)
    return res


# ------------------------------------------------------------ KTask.TC

def ExeCmdLine(cc):
    """ExeCmdLine (KTask.TC): JIT compile-and-execute loop: compile one
    statement, run it, store the answer, repeat.  (The task title update
    is not ported.)"""
    res = 0
    while cc.token and (cc.token != ord("}") or not (cc.flags & CCF_EXE_BLK)):
        cc.flags &= ~CCF_HAS_MISC_DATA
        typ = Ref(RT_I64)
        # The kernel calls LexStmt2Bin through CompilerB.TH's declaration,
        # whose default cmp_flags is CMPF_PRS_SEMICOLON (the definition's
        # default in CMain.TC is 0).
        machine_code = LexStmt2Bin(cc, typ, CMPF_PRS_SEMICOLON)
        if machine_code != INVALID_PTR:
            if not (cc.flags & CCF_JUST_LOAD):
                res = Call(machine_code)
                Fs.answer = res
                Fs.answer_type = typ.v
                Fs.new_answer = True
                cc.pmt_line = 0
    if cc.flags & CCF_JUST_LOAD:
        return 0 if cc.error_cnt else 1
    return res


# ------------------------------------------------------------- CHash.TC

def HashEntrySize(tmph):
    """HashEntrySize (CHash.TC): logical size of a hash entry."""
    t = HashTypeNum(tmph)
    if t == HTt_DEFINE_STR:
        return len(tmph.data or b"") + 1
    if t in (HTt_GLBL_VAR, HTt_CLASS, HTt_INTERNAL_TYPE):
        return tmph.size
    if t == HTt_FUN:
        dbg_info = tmph.dbg_info
        if dbg_info:
            return dbg_info.body[dbg_info.max_line + 1 - dbg_info.min_line] - dbg_info.body[0]
        return -1
    if t == HTt_WORD:
        return StrLen(tmph.str)
    return -1


def _dbg_info_bytes(dbg_info):
    n = dbg_info.max_line + 2 - dbg_info.min_line
    body = list(dbg_info.body[:n]) + [0] * max(0, n - len(dbg_info.body))
    return struct.pack("<II", dbg_info.min_line & 0xFFFFFFFF, dbg_info.max_line & 0xFFFFFFFF) + \
        b"".join(struct.pack("<I", (v or 0) & 0xFFFFFFFF) for v in body)


def MapFileWrite(h, map_name, drv_let):
    """MapFileWrite (CHash.TC): one $LK$ link per source symbol, in hash
    bucket order, each with its CDbgInfo line table as a DolDoc bin.  The
    document is saved like DocWrite does: the text, a NUL, then each bin
    as {U32 num,flags,size,use_cnt} and its data."""
    text = bytearray()
    bins = bytearray()
    cur_bin_num = 1
    for i in range(h.mask + 1):
        tmph = h.body[i]
        while tmph:
            if getattr(tmph, "src_link", None) and not (tmph.type & (HTF_IMPORT | HTF_PRIVATE)):
                src_link = bytearray(tmph.src_link)
                if drv_let and len(src_link) >= 4:
                    src_link[3] = drv_let if isinstance(drv_let, int) else ord(drv_let)
                dbg_info = tmph.dbg_info
                num = None
                if dbg_info:
                    if dbg_info.min_line <= dbg_info.max_line:
                        data = _dbg_info_bytes(dbg_info)
                        num = cur_bin_num
                        cur_bin_num += 1
                        bins += struct.pack("<IIII", num, 0, len(data), 1) + data
                    else:
                        dbg_info = None
                if dbg_info:
                    text += b'$LK,"' + tmph.str + b'",A="' + bytes(src_link) + b'",BI=' + \
                        str(num).encode() + b"$\n"
                else:
                    text += b'$LK,"' + tmph.str + b'",A="' + bytes(src_link) + b'"$\n'
            tmph = tmph.next
    data = bytes(text) + b"\0" + bytes(bins)
    _FileWrite(map_name, data)
    return data
