"""Variable declarations and initializers: port of src/Compiler/PrsVar.TC.

PrsVarInit/PrsVarInit2/PrsGlblInit/PrsStaticInit evaluate initializers into
a data buffer, PrsArrayDims parses `[n][m]`, PrsType parses a type with its
`*`s, function-pointer and array parts, PrsDotDotDot adds argc/argv, and
PrsVarLst parses member/argument/local-variable lists.

Data buffers: the TerryC code writes initial values through `U8 *dst` into
blocks from MAlloc (a JIT global's data, a static local's data, the
temporary copy of an AOT global).  Here those blocks are in the emulated
memory of mem.py, so `dst` and `*_base` are int addresses there.  `_dst`
and `_base` (U8 **) are objects with a `.v` attribute: a Ref, or a
_FieldRef for `&tmpg->data_addr` / `&tmpm->static_data`.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem

# Kernel globals sys_var_init_flag/sys_var_init_val (KGlbls.TC).  The
# stock TempleOS build machine leaves them off.
sys_var_init_flag = 0
sys_var_init_val = 0


class _FieldRef:
    """`&obj->attr` used as an out-parameter (like Ref, but the value lives
    in the object's field)."""
    __slots__ = ("obj", "attr")

    def __init__(self, obj, attr):
        self.obj = obj
        self.attr = attr

    @property
    def v(self):
        return getattr(self.obj, self.attr)

    @v.setter
    def v(self, val):
        setattr(self.obj, self.attr, val)


def _ref_set(r, val):
    if r is not None:
        r.v = val


def _mc_bytes(mc):
    """Bytes of a MachineCode (or bytes) result."""
    if mc is None:
        return b""
    return mc.data if hasattr(mc, "data") else bytes(mc)


def PrsVarInit(cc, _dst, tmpc, tmpad, data_addr_rip, _base, data_heap, pass_):
    """PrsVarInit (PrsVar.TC): one scalar or class initializer at *_dst."""
    dst = _dst.v
    aotc = cc.aotc
    old_flags = cc.flags   # (set below in the scalar path)

    tmpc = OptClassFwd(tmpc)
    tmpm = tmpc.member_lst_and_root
    if tmpm:
        if cc.token != ord("{"):
            LexExcept(cc, "Expecting '{' at ")
        LexPopNoRestore(cc)
        LexPush(cc)
        Lex(cc)
        while tmpm:
            r = Ref(dst)
            PrsVarInit2(cc, r, tmpm.member_class, tmpm.dim, data_addr_rip, _base, data_heap, pass_)
            dst = r.v
            if cc.token == ord(","):
                Lex(cc)
            tmpm = tmpm.next
        LexPopNoRestore(cc)
        if cc.token != ord("}"):
            LexExcept(cc, "Missing '}' at ")
        Lex(cc)
    else:
        if tmpc.ptr_stars_cnt == 1 and \
                (cls_add(tmpc, -1).raw_type == RT_I8 or cls_add(tmpc, -1).raw_type == RT_U8) and \
                not tmpad and cc.token == TK_STR:
            is_str = True
        else:
            is_str = False
        if cc.flags & CCF_AOT_COMPILE and is_str:
            LexPopNoRestore(cc)
            ri = Ref(0)
            machine_code = LexExtStr(cc, ri)
            i = ri.v
            if pass_ == 2:
                tmpa = CAOTAbsAddr()
                tmpa.next = aotc.abss
                tmpa.type = AAT_ADD_U64
                aotc.abss = tmpa
                tmpa.rip = data_addr_rip + dst - _base.v
                mem.write(dst, 8, aotc.rip)
                data = (bytes(machine_code) + bytes(i))[:i]
                for j in range(i):
                    AOTStoreCodeU8(cc, data[j])
        else:
            old_flags = cc.flags
            cc.flags = CCF_NO_ABSS | cc.flags & ~(CCF_AOT_COMPILE | CCF_HAS_MISC_DATA | CCF_NOT_CONST)
            rtype = Ref(0)
            machine_code = LexExpression2Bin(cc, rtype)
            type_ = rtype.v
            if old_flags & CCF_AOT_COMPILE and cc.flags & CCF_NOT_CONST and \
                    not Bt(cc.opts, OPTf_GLBLS_ON_DATA_HEAP):
                cc.flags = cc.flags & ~CCF_NO_ABSS | CCF_AOT_COMPILE
                if pass_ == 2:
                    if tmpc.size > 0:
                        mem.write_bytes(dst, bytes(tmpc.size))
                    LexPopRestore(cc)
                    Lex(cc)
                    COCPush(cc)
                    COCInit(cc)
                    ICAdd(cc, IC_ABS_ADDR, data_addr_rip, cls_add(tmpc, 1))
                    ICAdd(cc, IC_IMM_I64, dst - _base.v, cls_add(tmpc, 1))
                    ICAdd(cc, IC_ADD, 0, cls_add(tmpc, 1))
                    if not PrsExpression(cc, None, True):
                        throw(EXCEPT_COMPILER)
                    tmpi = cc.coc.coc_head.last
                    if tmpi.ic_code == IC_END_EXP:
                        tmpi.ic_code = IC_NOP1
                        tmpi.ic_flags = 0
                    ICAdd(cc, IC_ASSIGN, 0, tmpc)
                    ICAdd(cc, IC_END_EXP, 0, tmpc, ICF_RES_NOT_USED)
                    ICAdd(cc, IC_RET, 0, None)
                    rsize = Ref(0)
                    machine_code = COCCompile(cc, rsize, None, None)
                    if machine_code:
                        size = rsize.v
                        tmpie = CAOTImportExport()
                        tmpie.type = IET_MAIN
                        tmpie.rip = cc.aotc.rip
                        QueIns(tmpie, cc.aot.last_ie)
                        data = _mc_bytes(machine_code)
                        for i in range(size):
                            AOTStoreCodeU8(cc, data[i])
                    COCPop(cc)
                else:
                    LexPopNoRestore(cc)
            else:
                LexPopNoRestore(cc)
                if not machine_code:
                    throw(EXCEPT_COMPILER)
                r = Call(machine_code)
                if type_ == RT_F64 and tmpc.raw_type != RT_F64:
                    r = ToI64(i2f(r))
                elif type_ != RT_F64 and tmpc.raw_type == RT_F64:
                    r = f2i(float(r))
                size = tmpc.size
                if size > 0:
                    if size <= 8:
                        mem.write(dst, size, r)
                    else:
                        mem.write(dst, 8, r)
                        mem.write_bytes(dst + 8, bytes(size - 8))
        dst += tmpc.size
        cc.flags = cc.flags & ~CCF_NO_ABSS | old_flags & (CCF_HAS_MISC_DATA | CCF_AOT_COMPILE)
    _dst.v = dst


def PrsVarInit2(cc, _dst, tmpc, tmpad, data_addr_rip, _base, data_heap, pass_):
    """PrsVarInit2 (PrsVar.TC): an initializer for one (possibly array)
    item, handling `{...}` lists, strings for U8 arrays and `[]` arrays
    whose size comes from the initializer."""
    tmpc = OptClassFwd(tmpc)
    tmpad1 = tmpad.next
    if tmpad1:
        if not tmpc.ptr_stars_cnt and (tmpc.raw_type == RT_I8 or tmpc.raw_type == RT_U8) and \
                cc.token == TK_STR:
            LexPopNoRestore(cc)
            ri = Ref(0)
            st = LexExtStr(cc, ri)
            i = ri.v
            data = (bytes(st) + bytes(i))[:i]
            if tmpad1.cnt < 0:   # []
                tmpad1.cnt = i
                tmpad.total_cnt = i * tmpad1.total_cnt
                _base.v = mem.alloc(i)
                mem.write_bytes(_base.v, data)
                _dst.v = _base.v + i
            else:
                cnt = tmpad1.cnt
                # MemCpy(*_dst,st,cnt) reads past st if cnt>i; pad with 0.
                mem.write_bytes(_dst.v, (data + bytes(cnt))[:cnt]) if cnt > 0 else None
                if cnt > i:
                    mem.mark_undef(_dst.v + i, cnt - i)
                _dst.v += cnt
            LexPush(cc)
        else:
            if cc.token == ord("{"):
                LexPopNoRestore(cc)
                LexPush(cc)
                Lex(cc)
            if tmpad1.cnt < 0:   # []
                bufs = []        # the CVI2 queue
                cnt = 0
                while cc.token != ord("}"):
                    sz = tmpad1.total_cnt * tmpc.size
                    blk = mem.alloc(max(sz, 0), undef=True)   # MAlloc
                    _b = Ref(blk)
                    PrsVarInit2(cc, _b, tmpc, tmpad1, data_addr_rip, _base, data_heap, pass_)
                    bufs.append(blk)
                    if cc.token == ord(","):
                        Lex(cc)
                    cnt += 1
                Lex(cc)   # skip '}'
                tmpad1.cnt = cnt
                tmpad.total_cnt = cnt * tmpad1.total_cnt
                j = tmpad1.total_cnt * tmpc.size
                i = cnt * j
                _b = mem.alloc(i, undef=True)   # MAlloc
                _base.v = _b
                for blk in bufs:
                    if j > 0:
                        mem.copy(_b, blk, j)
                    _b += j
                _dst.v = _b
            else:
                for i in range(tmpad1.cnt):
                    PrsVarInit2(cc, _dst, tmpc, tmpad1, data_addr_rip, _base, data_heap, pass_)
                    if tmpad1.cnt > 1 and cc.token == ord(","):
                        Lex(cc)
                if cc.token == ord("}"):
                    Lex(cc)
    else:
        PrsVarInit(cc, _dst, tmpc, tmpad1, data_addr_rip, _base, data_heap, pass_)
        LexPush(cc)


def PrsGlblInit(cc, tmpg, pass_):
    """PrsGlblInit (PrsVar.TC)."""
    dst = Ref(tmpg.data_addr)
    PrsVarInit2(cc, dst, tmpg.var_class, tmpg.dim, tmpg.data_addr_rip, _FieldRef(tmpg, "data_addr"),
                Bt(cc.opts, OPTf_GLBLS_ON_DATA_HEAP) or Bt(cc.flags, CCf_AOT_COMPILE), pass_)


def PrsStaticInit(cc, tmpm, pass_):
    """PrsStaticInit (PrsVar.TC): a static local's initializer.  In AOT
    code a non-constant part is compiled into an IET_MAIN block."""
    dst = Ref(tmpm.static_data)
    tmpc = tmpm.member_class
    if cc.flags & CCF_AOT_COMPILE and pass_ == 2:
        COCPush(cc)
        COCInit(cc)
    PrsVarInit2(cc, dst, tmpc, tmpm.dim, tmpm.static_data_rip, _FieldRef(tmpm, "static_data"),
                Bt(cc.flags, CCf_AOT_COMPILE), pass_)
    if cc.flags & CCF_AOT_COMPILE and pass_ == 2:
        if cc.coc.coc_head.next is not cc.coc.coc_head:
            ICAdd(cc, IC_RET, 0, None)
            rsize = Ref(0)
            machine_code = COCCompile(cc, rsize, None, None)
            if machine_code:
                if pass_ == 2:
                    size = rsize.v
                    tmpie = CAOTImportExport()
                    tmpie.type = IET_MAIN
                    tmpie.rip = cc.aotc.rip
                    QueIns(tmpie, cc.aot.last_ie)
                    data = _mc_bytes(machine_code)
                    for i in range(size):
                        AOTStoreCodeU8(cc, data[i])
        COCPop(cc)


def PrsArrayDims(cc, mode, dim):
    """PrsArrayDims (PrsVar.TC): dim->next!=0 for an array.  Every
    dimension's total_cnt is multiplied by each later count."""
    dim.next = None
    dim.cnt = 0
    dim.total_cnt = 1
    if cc.token == ord("["):
        if u8_at(mode, 1) == PRS1B_FUN_ARG:
            LexExcept(cc, "No arrays in fun args at ")
        while True:
            if Lex(cc) == ord("]") and not dim.next:
                j = 0
            else:
                j = LexExpressionI64(cc)
                if j < 0:
                    LexExcept(cc, "Invalid array size at ")
            tmpad = CArrayDim()
            tmpad.next = None
            tmpad1 = dim
            while tmpad1:
                tmpad1.total_cnt = I64(tmpad1.total_cnt * j)
                if not tmpad1.next:
                    tmpad1.next = tmpad
                    break
                tmpad1 = tmpad1.next
            tmpad.cnt = j
            tmpad.total_cnt = 1
            if cc.token != ord("]"):
                LexExcept(cc, "Missing ']' at ")
            if Lex(cc) != ord("["):
                break


def PrsType(cc, _tmpc1, _mode, tmpm, _ident, _fun_ptr, _tmpex, tmpad, fsp_flags):
    """PrsType (PrsVar.TC): parse the rest of a type after its class name:
    `*`s, an inline class/union, `(*name)(args)` function pointers, the
    identifier and array dimensions.  `_tmpc1`, `_mode`, `_ident`,
    `_fun_ptr`, `_tmpex` are Refs (or None); `tmpad` is a CArrayDim."""
    mode = _mode.v if _mode is not None else 0
    tmpc1 = _tmpc1.v if _tmpc1 is not None else None
    fun_ptr = None
    tmpex = None

    while True:   # pt_start
        if not tmpc1 or not (tmpc1.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
            LexExcept(cc, "Invalid class at ")

        ptr_stars_cnt = 0
        while cc.token == ord("*"):
            if u8_at(mode, 1):
                LexPopNoRestore(cc)
                LexPush(cc)
            Lex(cc)
            tmpc1 = cls_add(tmpc1, 1)
            ptr_stars_cnt += 1
            if ptr_stars_cnt > PTR_STARS_NUM:
                LexExcept(cc, "Too many *'s at ")

        k = PrsKeyWord(cc)
        if k == KW_UNION or k == KW_CLASS:
            Lex(cc)
            tmpc2 = PrsClass(cc, k, fsp_flags, (mode & 255) == PRS0_EXTERN)
            tmpc2.fwd_class = tmpc1
            tmpc1 = tmpc2
            if _tmpc1 is not None:
                _tmpc1.v = tmpc1
            mode = PRS0_NULL | PRS1_NULL
            continue
        break

    if cc.token == ord("("):
        if Lex(cc) != ord("*"):
            LexExcept(cc, "Expecting '*' at ")
        ptr_stars_cnt = 1   # fun_ptr
        while Lex(cc) == ord("*"):
            ptr_stars_cnt += 1   # fun_ptr
        if ptr_stars_cnt > PTR_STARS_NUM:
            LexExcept(cc, "Too many *'s at ")
    else:
        ptr_stars_cnt = -1   # fun_ptr

    if _ident is not None:
        if cc.token == TK_IDENT:
            tmpex = cc.hash_entry
            _ident.v = cc.cur_str
            cc.cur_str = None
            Lex(cc)
        else:
            if not u8_at(mode, 1):
                _ident.v = None
            elif cc.token == ord(",") or cc.token == ord(";") or cc.token == ord(")"):
                tmpex = None
                _ident.v = b"_anon_"
                tmpm.flags |= MLF_NO_UNUSED_WARN
            else:
                LexExcept(cc, "Expecting identifier at ")

    if ptr_stars_cnt >= 0:   # fun_ptr
        if cc.token != ord(")"):
            LexExcept(cc, "Missing ')' at ")
        if Lex(cc) != ord("("):
            LexExcept(cc, "Expecting '(' at ")
        fun_ptr = cls_add(PrsFunJoin(cc, tmpc1, None, fsp_flags), ptr_stars_cnt)
        tmpc1 = cls_add(cmp.internal_types[RT_PTR], ptr_stars_cnt)
    PrsArrayDims(cc, mode, tmpad)

    tmpc2 = OptClassFwd(tmpc1)
    if tmpc2.ptr_stars_cnt:
        tmpc2 = cls_base(tmpc2)
        if tmpc2.type & HTT_INTERNAL_TYPE and not tmpc2.size:
            LexWarn(cc, "use \"U8 *\" instead of \"U0 *\" at ")

    if _mode is not None:
        _mode.v = mode
    if _fun_ptr is not None:
        _fun_ptr.v = fun_ptr
    if _tmpex is not None:
        _tmpex.v = tmpex
    return tmpc1


def PrsDotDotDot(cc, tmpf, _reg):
    """PrsDotDotDot (PrsVar.TC): `...` adds the argc and argv args."""
    tmpf.flags |= 1 << Ff_DOT_DOT_DOT

    Lex(cc)
    tmpm = MemberLstNew(_reg)
    tmpm.flags = MLF_DOT_DOT_DOT
    tmpm.member_class = cmp.internal_types[RT_I64]
    tmpm.str = b"argc"
    tmpm.offset = tmpf.size
    tmpm.size = 8
    tmpf.size += 8
    MemberAdd(cc, tmpm, tmpf, PRS1B_FUN_ARG)

    tmpm = MemberLstNew(_reg)
    tmpm.flags = MLF_DOT_DOT_DOT
    tmpm.member_class = cmp.internal_types[RT_I64]
    tmpm.str = b"argv"
    tmpm.dim.total_cnt = 127   # arbitrary
    tmpad = CArrayDim()
    tmpm.dim.next = tmpad
    tmpad.next = None
    tmpad.cnt = 127   # arbitrary
    tmpad.total_cnt = 1
    tmpm.offset = tmpf.size
    tmpm.size = 8   # Close enough
    tmpf.size += 8   # Close enough
    MemberAdd(cc, tmpm, tmpf, PRS1B_FUN_ARG)

    if cc.token == ord(")"):
        Lex(cc)


def PrsVarLst(cc, tmpc, mode, union_base=0):
    """PrsVarLst (PrsVar.TC): a list of class members, function args or
    local variables (mode.u8[1] says which), adding them to tmpc."""
    old_flags = cc.flags
    cc.flags |= CCF_DONT_MAKE_RES
    m1 = u8_at(mode, 1)
    if m1 == PRS1B_CLASS:
        cc.flags |= CCF_CLASS_DOL_OFFSET
    if ((m1 != PRS1B_LOCAL_VAR and m1 != PRS1B_STATIC_LOCAL_VAR) or mode & PRSF_UNION) and \
            (cc.token == ord("(") or cc.token == ord("{")):
        Lex(cc)
    done = False
    while not done:
        if mode & PRSF_UNION:
            cc.class_dol_offset = union_base
        else:
            cc.class_dol_offset = tmpc.size
        while cc.token == ord(";"):
            Lex(cc)
        while cc.token == ord("$"):
            if Lex(cc) != ord("="):   # skip $$
                LexExcept(cc, "Expecting '=' at ")
            Lex(cc)   # skip =
            cc.class_dol_offset = LexExpression(cc)
            if -cc.class_dol_offset > tmpc.neg_offset:
                tmpc.neg_offset = -cc.class_dol_offset
            if mode & PRSF_UNION:
                union_base = cc.class_dol_offset
            else:
                tmpc.size = cc.class_dol_offset
            if cc.token != ord(";"):
                LexExcept(cc, "Missing ';' at")
            Lex(cc)   # skip ;
        if cc.token == ord(")") or cc.token == ord("}"):
            Lex(cc)
            break   # pvl_done
        _reg = REG_UNDEF
        while True:   # pvl_restart1
            kw = PrsKeyWord(cc)
            if kw == KW_REG:
                _reg = REG_ALLOC
                if Lex(cc) == TK_IDENT:
                    k = DefineMatch(cc.cur_str, b"ST_U64_REGS")
                    if k >= 0:
                        _reg = k
                        Lex(cc)
                continue
            elif kw == KW_NOREG:
                _reg = REG_NONE
                Lex(cc)
                continue
            break

        if cc.token == TK_ELLIPSIS and m1 == PRS1B_FUN_ARG:
            PrsDotDotDot(cc, tmpc, _reg)
            break   # pvl_done
        if cc.token == TK_IDENT:
            tmph = cc.hash_entry
        else:
            tmph = None
        if not tmph:
            LexExcept(cc, "Expecting type at ")
        k = PrsKeyWord(cc)
        if k == KW_UNION:
            Lex(cc)
            PrsVarLst(cc, tmpc, mode | PRSF_UNION, tmpc.size)
            continue
        if not (tmph.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
            LexExcept(cc, "Expecting type at ")
        first = True
        while True:   # pvl_restart2
            tmpc1 = tmph
            LexPush(cc)
            Lex(cc)   # skip type or ','
            tmpm = MemberLstNew(_reg)
            _reg = REG_UNDEF
            if m1 == PRS1B_STATIC_LOCAL_VAR:
                tmpm.flags |= MLF_STATIC
                tmpm.reg = REG_NONE
            if m1 == PRS1B_FUN_ARG or m1 == PRS1B_LOCAL_VAR:
                while True:   # pvl_restart3
                    kw = PrsKeyWord(cc)
                    if kw == KW_REG:
                        tmpm.reg = REG_ALLOC
                        LexPopNoRestore(cc)
                        LexPush(cc)
                        if Lex(cc) == TK_IDENT:
                            k = DefineMatch(cc.cur_str, b"ST_U64_REGS")
                            if k >= 0:
                                tmpm.reg = k
                                LexPopNoRestore(cc)
                                LexPush(cc)
                                Lex(cc)
                        continue
                    elif kw == KW_NOREG:
                        tmpm.reg = REG_NONE
                        LexPopNoRestore(cc)
                        LexPush(cc)
                        Lex(cc)
                        continue
                    break
            rtmpc1 = Ref(tmpc1)
            rmode = Ref(mode)
            tmpm.member_class = PrsType(cc, rtmpc1, rmode, tmpm, _FieldRef(tmpm, "str"),
                                        _FieldRef(tmpm, "fun_ptr"), None, tmpm.dim, 0)
            tmpc1 = rtmpc1.v
            mode = rmode.v
            m1 = u8_at(mode, 1)
            if tmpm.fun_ptr:
                tmpm.flags |= MLF_FUN
            if first:
                MemberAdd(cc, tmpm, tmpc, m1)
            else:
                MemberAdd(cc, tmpm, tmpc, PRS1B_NULL)
            tmpc.member_cnt += 1

            tmpc2 = tmpm.member_class
            i = I64(tmpc2.size * tmpm.dim.total_cnt)
            if m1 == PRS1B_STATIC_LOCAL_VAR:
                if i < 0:
                    i = 0
                    undef_array_size = True
                else:
                    undef_array_size = False
                if mode & PRSF_UNION:
                    LexExcept(cc, "Static unions are not implemented ")
                k = (i + 7) & ~7
                tmpm.static_data = mem.alloc(k, undef=True)   # MAlloc
                if cc.flags & CCF_AOT_COMPILE:
                    tmpm.static_data_rip = cc.aotc.rip
                    k >>= 3
                    while k:
                        k -= 1
                        AOTStoreCodeU64(cc, 0)
                else:
                    if sys_var_init_flag:
                        mem.write_bytes(tmpm.static_data, bytes([sys_var_init_val]) * k)
                LexPopNoRestore(cc)
                if cc.token == ord("="):
                    cc.flags = cc.flags & ~CCF_DONT_MAKE_RES | old_flags & CCF_DONT_MAKE_RES
                    if undef_array_size:
                        LexPush(cc)
                        LexPush(cc)
                        Lex(cc)   # skip =
                        PrsStaticInit(cc, tmpm, 1)
                        LexPopNoRestore(cc)
                        i = I64(tmpc2.size * tmpm.dim.total_cnt)
                        k = (i + 7) & ~7
                        if cc.flags & CCF_AOT_COMPILE:
                            k >>= 3
                            while k:
                                k -= 1
                                AOTStoreCodeU64(cc, 0)
                        else:
                            if sys_var_init_flag:
                                mem.write_bytes(tmpm.static_data, bytes([sys_var_init_val]) * k)
                        LexPopRestore(cc)
                    LexPush(cc)
                    Lex(cc)   # skip =
                    PrsStaticInit(cc, tmpm, 2)
                    LexPopNoRestore(cc)
                    if cc.flags & CCF_AOT_COMPILE:
                        for k in range(i):
                            AOTStoreCodeU8At(cc, tmpm.static_data_rip + k,
                                             mem.read(tmpm.static_data + k, 1))
                            if mem.is_undef(tmpm.static_data + k):
                                NoteUndefBytes(cc, tmpm.static_data_rip + k, 1)
                    tmpm.use_cnt = 0
                    cc.flags |= CCF_DONT_MAKE_RES
                if cc.flags & CCF_AOT_COMPILE:
                    pass   # Free(tmpm->static_data)
            elif m1 == PRS1B_LOCAL_VAR:
                if mode & PRSF_UNION:
                    if union_base - tmpc.size < i:
                        i = union_base - i - tmpc.size
                    else:
                        i = 0
                if i >= 8:
                    tmpc.size = (tmpc.size - i) & ~7
                elif i >= 4:
                    tmpc.size = (tmpc.size - i) & ~3
                elif i >= 2:
                    tmpc.size = (tmpc.size - i) & ~1
                else:
                    tmpc.size -= i
                tmpm.offset = tmpc.size
                tmpm.size = i
                if cc.token == ord("="):
                    cc.flags = cc.flags & ~CCF_DONT_MAKE_RES | old_flags & CCF_DONT_MAKE_RES
                    LexPopRestore(cc)
                    Lex(cc)
                    if not PrsExpression(cc, None, True):
                        throw(EXCEPT_COMPILER)
                    tmpm.use_cnt = 0
                    cc.flags |= CCF_DONT_MAKE_RES
                else:
                    LexPopNoRestore(cc)
            elif m1 == PRS1B_FUN_ARG:
                if mode & PRSF_UNION:
                    tmpm.offset = union_base
                    if tmpc.size - union_base < 8:
                        tmpc.size = 8 + union_base
                else:
                    tmpm.offset = tmpc.size
                    tmpc.size += 8
                tmpm.size = 8
                if cc.token == ord("="):
                    Lex(cc)
                    if PrsKeyWord(cc) == KW_LASTCLASS:
                        tmpm.flags |= MLF_LASTCLASS
                        Lex(cc)
                    else:
                        old_flags2 = cc.flags
                        cc.flags &= ~CCF_HAS_MISC_DATA
                        rtype = Ref(0)
                        machine_code = LexExpression2Bin(cc, rtype)
                        type_ = rtype.v
                        if not machine_code:
                            throw(EXCEPT_COMPILER)
                        tmpm.dft_val = Call(machine_code)
                        tmpc2 = OptClassFwd(tmpc2)
                        if tmpc2.raw_type == RT_F64:
                            if type_ != RT_F64:
                                tmpm.dft_val = f2i(float(tmpm.dft_val))
                        else:
                            if type_ == RT_F64:
                                tmpm.dft_val = ToI64(i2f(tmpm.dft_val))
                        if cc.flags & CCF_HAS_MISC_DATA:
                            # StrNew(tmpm->dft_val): the string the
                            # compiled code returned, as bytes.
                            tmpm.dft_val = mem.read_str(tmpm.dft_val) if tmpm.dft_val else b""
                            tmpm.flags |= MLF_STR_DFT_AVAILABLE
                        cc.flags |= old_flags2 & CCF_HAS_MISC_DATA
                    tmpm.flags |= MLF_DFT_AVAILABLE
                LexPopNoRestore(cc)
            elif m1 == PRS1B_CLASS:
                if mode & PRSF_UNION:
                    tmpm.offset = union_base
                    if tmpc.size - union_base < i:
                        tmpc.size = i + union_base
                else:
                    tmpm.offset = tmpc.size
                    tmpc.size += i
                tmpm.size = i
                if mode & PRSF_UNION:
                    cc.class_dol_offset = union_base
                else:
                    cc.class_dol_offset = tmpc.size

                while cc.token == TK_IDENT:
                    tmp_meta = CMemberLstMeta()
                    tmp_meta.next = tmpm.meta
                    tmpm.meta = tmp_meta
                    tmp_meta.str = cc.cur_str
                    tmp_meta.flags = 0
                    cc.cur_str = None
                    if Lex(cc) == TK_STR:
                        tmp_meta.user_data = LexExtStr(cc)
                        tmp_meta.flags |= MLMF_IS_STR
                    else:
                        tmp_meta.user_data = LexExpression(cc)
                LexPopNoRestore(cc)

            t = cc.token
            if t == ord(","):
                if m1 == PRS1B_FUN_ARG and not (mode & PRSF_UNION):
                    Lex(cc)
                    break   # back to the outer loop
                else:
                    first = False
                    continue   # pvl_restart2
            elif t == ord(")") or t == ord("}"):
                Lex(cc)
                done = True
                break
            elif t == ord(";"):
                cc.flags = cc.flags & ~CCF_DONT_MAKE_RES | old_flags & CCF_DONT_MAKE_RES
                Lex(cc)
                cc.flags |= CCF_DONT_MAKE_RES
                if (m1 == PRS1B_LOCAL_VAR or m1 == PRS1B_STATIC_LOCAL_VAR) and not (mode & PRSF_UNION):
                    done = True
                break
            else:
                LexExcept(cc, "Missing ';' at")
    # pvl_done
    cc.flags = cc.flags & ~(CCF_CLASS_DOL_OFFSET | CCF_DONT_MAKE_RES) | \
        old_flags & (CCF_CLASS_DOL_OFFSET | CCF_DONT_MAKE_RES)
