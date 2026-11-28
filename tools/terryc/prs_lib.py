"""Parser support: port of src/Compiler/PrsLib.TC.

The parse stack, keyword lookup, class/function allocation, ICAdd, the
code-control stack (COCPush/COCPop/COCAppend), misc data, and COCCompile,
which runs the optimizer passes and the back end over one function or
statement.
"""
import struct

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem


def PrsPush(ps, val):
    ps.ptr += 1
    ps.stk[ps.ptr] = val


def PrsPop(ps):
    v = ps.stk[ps.ptr]
    ps.ptr -= 1
    return v


def PrsPush2(ps, val):
    ps.ptr2 += 1
    ps.stk2[ps.ptr2] = val


def PrsPop2(ps):
    v = ps.stk2[ps.ptr2]
    ps.ptr2 -= 1
    return v


def PrsPopDeref(ps):
    i = PrsPop(ps)
    tmpc = PrsPop(ps)
    if (i & 0xFFFF) != IC_DEREF:
        PrsPush(ps, tmpc)
        PrsPush(ps, i)


def PrsKeyWord(cc):
    """Cvt cur token to KEYWORD or -1."""
    tmph = cc.hash_entry
    if cc.token == TK_IDENT and tmph and tmph.type & HTT_KEYWORD:
        return tmph.user_data0
    return -1


def PrsClassNew():
    """Ptrs to classes are handled by allocating 5 structures for each new
    class and representing a pointer to a class by advancing 1 struct fwd
    for one * and two fwd for two **.  Here: `stars` is that array."""
    stars = []
    for i in range(PTR_STARS_NUM + 1):
        tmpc = CHashClass()
        tmpc.type = HTT_CLASS
        tmpc.raw_type = RT_PTR
        tmpc.size = 8
        tmpc.ptr_stars_cnt = i
        tmpc.stars = stars
        stars.append(tmpc)
    res = stars[0]
    res.last_in_member_lst = res   # &res->member_lst_and_root
    res.size = 0
    return res


def PrsFunNew():
    stars = []
    for i in range(PTR_STARS_NUM + 1):
        tmpf = CHashFun()
        tmpf.type = HTT_FUN
        tmpf.raw_type = RT_PTR
        tmpf.size = 8
        tmpf.ptr_stars_cnt = i
        tmpf.stars = stars
        stars.append(tmpf)
    res = stars[0]
    res.last_in_member_lst = res
    res.size = 0
    return res


def ICAdd(cc, opcode_and_precedence, arg, c, flags=0):
    """ICAdd: append an intermediate code to cc->coc."""
    tmpi = CIntermediateCode()
    tmpi.ic_code = opcode_and_precedence & 0xFFFF
    tmpi.ic_precedence = (opcode_and_precedence >> 16) & 0xFFFF
    tmpi.ic_data = arg
    tmpi.ic_class = c
    if cc.pass_trace:
        cc.flags |= 1 << CCf_PASS_TRACE_PRESENT
        flags |= ICF_PASS_TRACE
    if cc.lock_cnt:
        flags |= ICF_LOCK
    tmpi.ic_flags = flags
    tmpi.ic_line = cc.last_line_num
    QueIns(tmpi, cc.coc.coc_head.last)
    return tmpi


def COCInit(cc):
    tmpcbh = cc.coc
    QueInit(tmpcbh.coc_head)
    QueInit(tmpcbh.misc)
    tmpcbh.coc_head.ic_code = IC_END


def COCPush(cc):
    tmpcbh = CCodeCtrl()
    tmpcbh.copy_from(cc.coc)
    cc.coc.coc_next = tmpcbh


def COCPopNoFree(cc):
    tmpcbh = cc.coc.coc_next
    cc.coc.copy_from(tmpcbh)
    return tmpcbh


def COCPop(cc):
    COCPopNoFree(cc)


def COCAppend(cc, tmpcbh):
    """Append a saved code list (and its misc list) to cc->coc."""
    head = cc.coc.coc_head
    if tmpcbh.coc_head.next is not head:
        head.last.next = tmpcbh.coc_head.next
        tmpcbh.coc_head.next.last = head.last
        head.last = tmpcbh.coc_head.last
        tmpcbh.coc_head.last.next = head
    misc = cc.coc.misc
    if tmpcbh.misc.next is not misc:
        misc.last.next = tmpcbh.misc.next
        tmpcbh.misc.next.last = misc.last
        misc.last = tmpcbh.misc.last
        tmpcbh.misc.last.next = misc


def COCMiscNew(cc, ty):
    res = CCodeMisc()
    res.addr = INVALID_PTR
    res.type = ty
    QueIns(res, cc.coc.misc.last)
    return res


def COCGoToLabelFind(cc, name):
    cm = cc.coc.misc.next
    while cm is not cc.coc.misc:
        if (cm.type == CMT_GOTO_LABEL or cm.type == CMT_ASM_LABEL) and cm.str == StrNew(name):
            return cm
        cm = cm.next
    return None


def _bits(d):
    return struct.unpack("<q", struct.pack("<d", d))[0]


def COCFloatConstFind(cc, d):
    """Address (misc-relative, see OptPass789A) of an F64 constant slot.
    Returns the CCodeMisc and index as cm.addr+i*8 once addresses are set;
    callers use the value like the TerryC code does."""
    cm = cc.coc.misc.next
    while cm is not cc.coc.misc:
        if cm.type == CMT_FLOAT_CONSTS:
            for i in range(cm.num_consts):
                if _bits(cm.float_consts[i]) == _bits(d):   # same bits: -0.0 isn't 0.0
                    return cm.addr + i * 8
            if cm.num_consts < CM_CONSTS_NUM:
                i = cm.num_consts
                cm.float_consts[cm.num_consts] = d
                cm.num_consts += 1
                return cm.addr + i * 8
        cm = cm.next
    cm = COCMiscNew(cc, CMT_FLOAT_CONSTS)
    cm.float_consts = [0.0] * CM_CONSTS_NUM
    cm.float_consts[cm.num_consts] = d
    cm.num_consts += 1
    return cm.addr


def COCDel(cc, coc):
    undef = None
    QueInit(coc.coc_head)
    cm = coc.misc.next
    while cm is not coc.misc:
        cm1 = cm.next
        if cm.type in (CMT_GOTO_LABEL, CMT_ASM_LABEL):
            if not (cm.flags & CMF_DEFINED):
                undef = cm.str
                cm.str = None
            elif not cm.use_cnt:
                PrintWarn("Unused label %s\n" % cm.str.decode("latin-1"))
                LexWarn(cc, "Unused label at ")
        cm = cm1
    if undef:
        PrintErr("Undefined goto label %s\n" % undef.decode("latin-1"))
        LexExcept(cc, "Undefined goto label at ")


def COCHeaderPut(cc, pass_, put):
    cc.pass_ = pass_


class MachineCode:
    """What COCCompile returns: the code bytes and the JIT address they were
    placed at in emulated memory (None for AOT code).  Call() (kernel.py)
    runs it on the x86 emulator."""
    __slots__ = ("data", "addr", "interp")

    def __init__(self, data, addr=None, interp=None):
        self.data = data
        self.addr = addr
        self.interp = interp


class CodeBuf:
    """The `U8 *buf` OptPass789A writes into on its last pass: `addr` is
    the address the code runs at (JIT) and `data` the bytes."""
    __slots__ = ("addr", "data")

    def __init__(self, addr, size):
        self.addr = addr
        self.data = bytearray(size)


def COCCompile(cc, _code_size=None, _dbg=None, _type=None, target=False):
    """COCCompile (PrsLib.TC): passes 0-6, then OptPass789A (x86-64) until
    the size is stable, then the final pass into a buffer.

    `_code_size`, `_dbg`, `_type` are Refs (or None).  Returns a
    MachineCode.  For JIT code the bytes are also placed in emulated memory
    and the interpreter snapshot is registered at that address."""
    if _dbg is not None:
        _dbg.v = None
    reg_offsets = [COptReg() for _ in range(REG_REGS_NUM)]
    cc.pass_ = 0
    COCHeaderPut(cc, 1, True)
    OptPass012(cc)
    COCHeaderPut(cc, 2, True)
    OptPass012(cc)
    snap = None
    COCHeaderPut(cc, 3, True)
    OptPass3(cc, reg_offsets)
    COCHeaderPut(cc, 4, True)
    OptPass4(cc, reg_offsets, _type)
    COCHeaderPut(cc, 5, True)
    OptPass5(cc)
    COCHeaderPut(cc, 6, True)
    OptPass6(cc)
    COCHeaderPut(cc, 7, True)

    lb = cc.coc.misc.next
    while lb is not cc.coc.misc:
        if lb.type == CMT_JMP_TABLE:
            for i in range(lb.range):
                lb.jmp_table[i] = OptLabelFwd(lb.jmp_table[i])
            lb.dft = OptLabelFwd(lb.dft)
        lb = lb.next

    if target and cc.flags & CCF_AOT_COMPILE and Bt(cc.opts, OPTf_ARM64):
        COCHeaderPut(cc, 7, False)
        A64Pass(cc, reg_offsets, None, None)
        code_size = A64Pass(cc, reg_offsets, None, None)
        buf = CodeBuf(0, code_size)
        COCHeaderPut(cc, 10, False)
        if A64Pass(cc, reg_offsets, buf, _dbg) != code_size:
            LexExcept(cc, "ARM64 code size changed between passes at ")
        COCDel(cc, cc.coc)
        if _code_size is not None:
            _code_size.v = code_size
        cc.saved_pass_trace = cc.pass_trace
        return MachineCode(bytes(buf.data), None, snap)

    COCHeaderPut(cc, 7, False)
    OptPass789A(cc, reg_offsets, None, None)
    COCHeaderPut(cc, 8, False)
    OptPass789A(cc, reg_offsets, None, None)
    COCHeaderPut(cc, 9, False)
    code_size = OptPass789A(cc, reg_offsets, None, None)
    while True:
        last_code_size = code_size
        COCHeaderPut(cc, 9, False)
        code_size = OptPass789A(cc, reg_offsets, None, None)
        if code_size > last_code_size:
            PrintErr("Pass:9 Code Size\n")
            LexExcept(cc, "Compiler Optimization Error at ")
        if not (code_size < last_code_size):
            break

    if cc.flags & CCF_AOT_COMPILE:
        buf = CodeBuf(0, code_size)
    else:
        buf = CodeBuf(mem.alloc(code_size), code_size)
        if cc.htc.fun:
            Fs.last_fun = cc.htc.fun
    COCHeaderPut(cc, 10, False)
    code_size = OptPass789A(cc, reg_offsets, buf, _dbg)

    COCDel(cc, cc.coc)
    if _code_size is not None:
        _code_size.v = code_size
    cc.saved_pass_trace = cc.pass_trace
    data = bytes(buf.data[:code_size])
    if cc.flags & CCF_AOT_COMPILE:
        return MachineCode(data, None, snap)
    if code_size:
        mem.write_bytes(buf.addr, bytes(buf.data))
    return MachineCode(data, buf.addr, snap)
