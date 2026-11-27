"""Statements and declarations: port of src/Compiler/PrsStmt.TC.

PrsClass, PrsFunJoin/PrsFun (functions), PrsGlblVarLst (globals,
extern/_extern/import/_import/_intern), the control statements (if, while,
do, for, switch with start:/end: sub-switches, try/catch), `#exe {}`
stream blocks (PrsStreamBlk) and PrsStmt, the statement dispatcher.

`goto`s of the TerryC code are kept as loops and small state variables;
the TerryC label names are in comments.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem, addr_of
import prs_var


def PrsClass(cc, keyword, fsp_flags, is_extern):
    """PrsClass (PrsStmt.TC): `class Name : Base { members };`"""
    if cc.token != TK_IDENT:
        LexExcept(cc, "Expecting identifier at ")
    if is_extern:
        tmpc = PrsClassNew()
        tmpc.str = cc.cur_str
        cc.cur_str = None
        HashAdd(tmpc, cc.htc.glbl_hash_table)
        tmpc.flags |= 1 << Cf_EXTERN
        HashSrcFileSet(cc, tmpc)
        Lex(cc)
    else:
        if cc.flags & CCF_AOT_COMPILE:
            tmpc = HashFind(cc.cur_str, cc.htc.glbl_hash_table, HTT_CLASS)
        else:
            tmpc = HashSingleTableFind(cc.cur_str, cc.htc.glbl_hash_table, HTT_CLASS)
        if tmpc:
            if not Bt(tmpc.flags, Cf_EXTERN):
                tmpc = None
            elif tmpc.use_cnt < 3:
                UnusedExternWarning(cc, tmpc)
        if tmpc:
            tmpc.src_link = None
            tmpc.idx = None
        else:
            tmpc = PrsClassNew()
            tmpc.str = cc.cur_str
            cc.cur_str = None
            HashAdd(tmpc, cc.htc.glbl_hash_table)
        tmpc.flags &= ~(1 << Cf_EXTERN)
        if fsp_flags & FSF_PUBLIC:
            tmpc.type |= HTF_PUBLIC
        tmpc.use_cnt = 0
        if cc.last_U16 == ord("\n"):
            HashSrcFileSet(cc, tmpc, -1)
        else:
            HashSrcFileSet(cc, tmpc, 0)
        if Lex(cc) == ord(":"):
            base_class = None
            if Lex(cc) != TK_IDENT or not cc.hash_entry or not (cc.hash_entry.type & HTT_CLASS):
                LexExcept(cc, "Invalid class at ")
            base_class = cc.hash_entry
            if Lex(cc) == ord(","):
                LexExcept(cc, "Only one base class allowed at this time at ")
            tmpc.base_class = base_class
            tmpc.size += base_class.size
        if keyword == KW_UNION:
            PrsVarLst(cc, tmpc, PRS0_NULL | PRS1_CLASS | PRSF_UNION)
        else:
            PrsVarLst(cc, tmpc, PRS0_NULL | PRS1_CLASS)
        tmpc.size += tmpc.neg_offset
    return tmpc


def PrsFunJoin(cc, tmp_return, name, fsp_flags):
    """PrsFunJoin (PrsStmt.TC): parse a function's argument list, joining
    it with an earlier header (extern) of the same name.  name is None for
    a function pointer type."""
    aotc = cc.aotc
    if name:   # if not fun_ptr
        if cc.flags & CCF_AOT_COMPILE:
            tmpf = HashFind(name, cc.htc.glbl_hash_table, HTT_FUN)
            if tmpf and tmpf.type & HTF_IMPORT:
                tmpf = None
        else:
            tmpf = HashSingleTableFind(name, cc.htc.glbl_hash_table, HTT_FUN)
            if tmpf and not Bt(tmpf.flags, Cf_EXTERN):
                tmpf = None
        if tmpf and tmpf.use_cnt < 3:
            UnusedExternWarning(cc, tmpf)
    else:
        tmpf = None
    if tmpf:
        tmpf.used_reg_mask = REGG_CLOBBERED + REGG_SAVED + REGG_STK_TMP
        tmpf.src_link = None
        tmpf.idx = None
        header_arg_cnt = tmpf.arg_cnt
        header_lst = tmpf.member_lst_and_root
        header_return = tmpf.return_class
        tmpf.member_lst_and_root = None
        ClassMemberLstDel(tmpf)
    else:
        tmpf = PrsFunNew()
        header_return = None
        header_lst = None
        header_arg_cnt = 0
        tmpf.used_reg_mask = REGG_CLOBBERED + REGG_SAVED + REGG_STK_TMP
        tmpf.clobbered_reg_mask = REGG_CLOBBERED + REGG_STK_TMP
        tmpf.str = name
        if cc.flags & CCF_AOT_COMPILE:
            tmpf.exe_addr = aotc.rip
        else:
            tmpf.exe_addr = mem.fun_addr(UndefinedExtern)
        tmpf.flags |= 1 << Cf_EXTERN
        tmpf.flags |= fsp_flags & FSG_FUN_FLAGS1
        if name:   # if not fun_ptr
            HashAdd(tmpf, cc.htc.glbl_hash_table)
    BEqu(tmpf, "type", HTf_PUBLIC, fsp_flags & FSF_PUBLIC)
    tmpf.return_class = tmp_return
    tmpf.use_cnt = 0
    HashSrcFileSet(cc, tmpf)
    PrsVarLst(cc, tmpf, PRS0_NULL | PRS1_FUN_ARG)
    tmpf.arg_cnt = tmpf.member_cnt
    if 0 < (tmpf.arg_cnt << 3) <= I16_MAX and not Bt(tmpf.flags, Ff_DOT_DOT_DOT):
        tmpf.flags |= 1 << Ff_RET1
    tmpm = tmpf.member_lst_and_root
    while tmpm:
        tmpm.offset += 16   # RBP+RETURN
        tmpm = tmpm.next
    tmpf.size = 0
    if header_return:
        if GetOption(OPTf_WARN_HEADER_MISMATCH):
            if tmpf.return_class is not header_return:
                PrintWarn("Fun Header return mismatch '%s'\n" % tmpf.str.decode("latin-1"))
                cc.warning_cnt += 1
            if not MemberLstCmp(tmpf.member_lst_and_root, header_lst, header_arg_cnt):
                PrintWarn("Fun header args mismatch '%s'\n" % tmpf.str.decode("latin-1"))
                cc.warning_cnt += 1
    return tmpf


def PrsFun(cc, tmp_return, name, fsp_flags):
    """PrsFun (PrsStmt.TC): a function definition, compiled right away (AOT:
    into the module at aotc->rip; JIT: into the code heap)."""
    cc.fun_lex_file = cc.lex_include_stk
    cc.min_line = cc.max_line = cc.lex_include_stk.line_num

    cc.flags &= ~CCF_NO_REG_OPT
    cc.htc.local_var_lst = cc.htc.fun = PrsFunJoin(cc, tmp_return, name, fsp_flags)

    COCPush(cc)
    Btr(cc, "flags", CCf_PASS_TRACE_PRESENT)
    COCInit(cc)
    ICAdd(cc, IC_ENTER, 0, None)
    saved_leave_label = cc.lb_leave
    cc.lb_leave = COCMiscNew(cc, CMT_LABEL)
    cc.flags &= ~CCF_HAS_RETURN
    PrsStmt(cc, 0, None, 0)

    if cc.max_line < cc.min_line:
        cc.max_line = cc.min_line

    if cc.htc.fun.return_class.size and not (cc.flags & CCF_HAS_RETURN):
        LexWarn(cc, "Function should return val ")
    ICAdd(cc, IC_LABEL, cc.lb_leave, None)
    cc.lb_leave = saved_leave_label
    ICAdd(cc, IC_LEAVE, 0, cc.htc.fun.return_class)
    cc.htc.fun.size &= ~7
    fun = cc.htc.fun
    if cc.flags & CCF_AOT_COMPILE:
        if Bt(cc.opts, OPTf_ARM64):
            A64AOTAlign(cc, 8)   # Globals and strings sit between functions
        fun.exe_addr = cc.aotc.rip
        fun.type |= HTF_EXPORT | HTF_RESOLVE
        rsize = Ref(0)
        r = COCCompile(cc, rsize, prs_var._FieldRef(fun, "dbg_info"), None, True)
        if r:
            size = rsize.v
            data = r.data
            j = (size + 7) >> 3
            # AOTStoreCodeU64(cc,r[i]): r is MAlloc(size); the bytes past
            # `size` up to the next multiple of 8 are whatever the heap held.
            padded = bytes(data[:size]) + bytes(j * 8 - size)
            for i in range(j):
                AOTStoreCodeU64(cc, int.from_bytes(padded[8 * i:8 * i + 8], "little"))
            NoteUndefBytes(cc, fun.exe_addr + size, j * 8 - size)
    else:
        old_trace = Btr(cc, "opts", OPTf_TRACE)
        rsize = Ref(0)
        r = COCCompile(cc, rsize, prs_var._FieldRef(fun, "dbg_info"), None)
        fun.exe_addr = r.addr if r is not None else 0
        if old_trace:
            Bts(cc, "opts", OPTf_TRACE)
        SysSymImportsResolve(fun.str)
    fun.flags &= ~(1 << Cf_EXTERN)
    COCPop(cc)
    tmpm = fun.member_lst_and_root
    while tmpm:
        if tmpm.flags & MLF_NO_UNUSED_WARN:
            if tmpm.use_cnt > 1 and StrCmp(tmpm.str, b"_anon_"):
                PrintWarn("Unneeded no_warn '%s' in '%s'\n" % (
                    tmpm.str.decode("latin-1"), fun.str.decode("latin-1")))
        elif not tmpm.use_cnt and GetOption(OPTf_WARN_UNUSED_VAR):
            PrintWarn("Unused var '%s' in '%s'\n" % (tmpm.str.decode("latin-1"), fun.str.decode("latin-1")))
        tmpm = tmpm.next
    cc.htc.local_var_lst = cc.htc.fun = cc.fun_lex_file = None


def PrsGlblVarLst(cc, saved_mode, saved_tmpc, saved_val, fsp_flags):
    """PrsGlblVarLst (PrsStmt.TC): global declarations after the type:
    functions (definitions, headers, imports, _extern/_intern) and global
    variables with their initializers."""
    aotc = cc.aotc
    r_saved_tmpc = Ref(saved_tmpc)
    r_saved_mode = Ref(saved_mode)
    tmpad = CArrayDim()
    while True:
        r_st = Ref(None)
        r_fun_ptr = Ref(None)
        r_tmpex = Ref(None)
        tmpc = PrsType(cc, r_saved_tmpc, r_saved_mode, None, r_st, r_fun_ptr, r_tmpex, tmpad, fsp_flags)
        saved_mode = r_saved_mode.v
        st = r_st.v
        tmpf_fun_ptr = r_fun_ptr.v
        tmpex = r_tmpex.v

        if not st:
            return
        if tmpad.next:
            is_array = True
        elif tmpad.total_cnt < 0:
            is_array = True
            tmpc = cls_add(tmpc, -1)
        else:
            is_array = False

        val = saved_val
        mode = saved_mode
        if tmpex and (mode & 255) == PRS0_EXTERN and not (cc.flags & CCF_AOT_COMPILE) and \
                tmpex.type & HTT_EXPORT_SYS_SYM:
            val = tmpex.val
            mode = PRS0__EXTERN | PRS1_NOT_REALLY__EXTERN
        if cc.token == ord("("):
            m = mode & 255
            if m == PRS0__INTERN:
                tmpf = PrsFunJoin(cc, tmpc, st, fsp_flags)
                tmpf.exe_addr = val
                tmpf.flags |= 1 << Ff_INTERNAL
                tmpf.flags &= ~(1 << Cf_EXTERN)
                return
            elif m == PRS0__EXTERN:
                if not (fsp_flags & FSF__) and not (mode & PRS1_NOT_REALLY__EXTERN):
                    LexExcept(cc, "Expecting label with underscore at ")
                tmpf = PrsFunJoin(cc, tmpc, st, fsp_flags)
                tmpf.exe_addr = val
                SysSymImportsResolve(tmpf.str)
                tmpf.flags &= ~(1 << Cf_EXTERN)
                if (saved_mode & 255) == PRS0__EXTERN:
                    tmpf.flags |= 1 << Ff__EXTERN
                if cc.flags & CCF_AOT_COMPILE:
                    tmpf.type |= HTF_RESOLVE
                return
            elif m == PRS0_EXTERN:
                PrsFunJoin(cc, tmpc, st, fsp_flags)
                return
            elif m == PRS0__IMPORT or m == PRS0_IMPORT:
                if m == PRS0__IMPORT and not (fsp_flags & FSF__):
                    LexExcept(cc, "Expecting label with underscore at ")
                if not (cc.flags & CCF_AOT_COMPILE):
                    LexExcept(cc, "import not needed at ")
                else:
                    tmpf = PrsFunJoin(cc, tmpc, st, fsp_flags)
                    tmpf.type |= HTF_IMPORT
                    if m == PRS0__IMPORT:
                        tmpf.import_name = StrNew(val)
                    else:
                        tmpf.import_name = StrNew(st)
                return
            else:
                PrsFun(cc, tmpc, st, fsp_flags)
                return
        else:
            if tmpad.total_cnt < 0:
                i = 0
                undef_array_size = True
            else:
                i = tmpad.total_cnt
                undef_array_size = False
            if tmpf_fun_ptr:
                j = 8
            else:
                j = tmpc.size
            j = I64(j * i)
            has_alias = False
            tmphg = None
            m = mode & 255
            if m == PRS0__EXTERN:
                tmpg = CHashGlblVar()
                if cc.flags & CCF_AOT_COMPILE:
                    tmpg.data_addr_rip = val
                    tmpg.type = HTT_GLBL_VAR | HTF_EXPORT
                else:
                    tmpg.data_addr = val
                    tmpg.type = HTT_GLBL_VAR
                tmpg.flags |= GVF_ALIAS
            elif m == PRS0__IMPORT or m == PRS0_IMPORT:
                if not (cc.flags & CCF_AOT_COMPILE):
                    LexExcept(cc, "import not needed at ")
                else:
                    tmpg = CHashGlblVar()
                    tmpg.type = HTT_GLBL_VAR | HTF_IMPORT
                    if m == PRS0__IMPORT:
                        tmpg.import_name = StrNew(val)
                    else:
                        tmpg.import_name = StrNew(st)
            elif m == PRS0_EXTERN:
                tmpg = CHashGlblVar()
                if cc.flags & CCF_AOT_COMPILE:
                    tmpg.type = HTT_GLBL_VAR
                else:
                    tmpg.type = HTT_GLBL_VAR | HTF_UNRESOLVED
            else:
                if cc.flags & CCF_AOT_COMPILE:
                    if Bt(cc.opts, OPTf_GLBLS_ON_DATA_HEAP):
                        if cc.token == ord("="):
                            LexExcept(cc, "Can't init glbl var on data heap in AOT module ")
                        tmpg = CHashGlblVar()
                        tmphg = CAOTHeapGlbl()
                        tmpg.heap_glbl = tmphg
                        tmphg.size = j
                        tmphg.str = StrNew(st)
                        tmphg.next = aotc.heap_glbls
                        aotc.heap_glbls = tmphg
                        tmpg.flags = GVF_DATA_HEAP
                        tmpg.type = HTT_GLBL_VAR   # TODO: HTF_EXPORT
                        if tmpex and tmpex.type & HTT_GLBL_VAR:   # TODO!! extern
                            LexExcept(cc, "Feature not implemented ")
                    else:
                        tmpg = CHashGlblVar()
                        if cc.token == ord("="):
                            tmpg.data_addr = mem.alloc(j)   # CAlloc
                        if tmpc.size >= 8:   # align
                            while aotc.rip & 7:
                                AOTStoreCodeU8(cc, 0)
                        elif tmpc.size == 4:
                            while aotc.rip & 3:
                                AOTStoreCodeU8(cc, 0)
                        elif tmpc.size == 2:
                            while aotc.rip & 1:
                                AOTStoreCodeU8(cc, 0)
                        tmpg.data_addr_rip = aotc.rip
                        tmpg.type = HTT_GLBL_VAR | HTF_EXPORT
                        if tmpex and tmpex.type & HTT_GLBL_VAR:
                            has_alias = True
                        for k in range(j):
                            AOTStoreCodeU8(cc, 0)   # Init AOT glbl to zero.
                else:
                    tmpg = CHashGlblVar()
                    tmpg.data_addr = mem.alloc(j)
                    if Bt(cc.opts, OPTf_GLBLS_ON_DATA_HEAP):
                        tmpg.flags = GVF_DATA_HEAP
                    tmpg.type = HTT_GLBL_VAR
                    # MHeapCtrl(tmpex)==MHeapCtrl(tmpg): both JIT glbl
                    # entries are on the code heap.
                    if tmpex and tmpex.type & HTT_GLBL_VAR and tmpex.type & HTF_UNRESOLVED:
                        has_alias = True
                    if prs_var.sys_var_init_flag:
                        mem.write_bytes(tmpg.data_addr, bytes([prs_var.sys_var_init_val]) * j)
            tmpg.dim.next = tmpad.next
            if fsp_flags & FSF_PUBLIC:
                tmpg.type |= HTF_PUBLIC
            tmpg.var_class = tmpc
            tmpg.str = st
            tmpg.size = j
            tmpg.dim.total_cnt = i
            tmpg.use_cnt = 0
            if cc.last_U16 == ord("\n"):
                HashSrcFileSet(cc, tmpg, -1)
            else:
                HashSrcFileSet(cc, tmpg, 0)
            if m == PRS0_IMPORT or m == PRS0__IMPORT:
                tmpg.flags |= GVF_IMPORT
            if m == PRS0_EXTERN:
                tmpg.flags |= GVF_EXTERN
            if tmpf_fun_ptr:
                tmpg.fun_ptr = tmpf_fun_ptr
                tmpg.flags |= GVF_FUN
            if is_array:
                tmpg.flags |= GVF_ARRAY
            HashAdd(tmpg, cc.htc.glbl_hash_table)
            if not (cc.flags & CCF_AOT_COMPILE) and not (tmpg.flags & GVF_EXTERN):
                SysSymImportsResolve(tmpg.str)
            if cc.token == ord("="):
                if undef_array_size:
                    LexPush(cc)
                    LexPush(cc)
                    Lex(cc)
                    PrsGlblInit(cc, tmpg, 1)
                    LexPopNoRestore(cc)
                    tmpg.size = I64(tmpg.dim.total_cnt * tmpc.size)
                    if tmphg:
                        tmphg.size = tmpg.size
                    if cc.flags & CCF_AOT_COMPILE:
                        for k in range(tmpg.size):
                            AOTStoreCodeU8(cc, 0)
                    elif prs_var.sys_var_init_flag:
                        mem.write_bytes(tmpg.data_addr,
                                        bytes([prs_var.sys_var_init_val]) * tmpg.size)
                    LexPopRestore(cc)
                LexPush(cc)
                Lex(cc)
                PrsGlblInit(cc, tmpg, 2)
                if cc.flags & CCF_AOT_COMPILE:
                    for k in range(tmpg.size):
                        AOTStoreCodeU8At(cc, tmpg.data_addr_rip + k, mem.read(tmpg.data_addr + k, 1))
                        if mem.is_undef(tmpg.data_addr + k):
                            NoteUndefBytes(cc, tmpg.data_addr_rip + k, 1)
                LexPopNoRestore(cc)
            if has_alias:
                if tmpex.use_cnt < 2:
                    PrintWarn("Unused extern '%s'\n" % tmpex.str.decode("latin-1"))
                    cc.warning_cnt += 1
                tmpex.flags |= GVF_ALIAS
                tmpex.data_addr = tmpg.data_addr
                tmpex.data_addr_rip = tmpg.data_addr_rip
            if cc.token == ord(","):
                Lex(cc)
            else:
                if cc.token != ord(";"):
                    LexExcept(cc, "Missing ';' at")
                Lex(cc)
                return


def PrsIf(cc, try_cnt, lb_break):
    """PrsIf (PrsStmt.TC)."""
    if cc.token != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)
    if not PrsExpression(cc, None, False):
        throw(EXCEPT_COMPILER)
    if cc.token != ord(")"):
        LexExcept(cc, "Missing ')' at ")
    Lex(cc)
    lb = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_BR_ZERO, lb, None)
    PrsStmt(cc, try_cnt, lb_break)
    k = PrsKeyWord(cc)
    if k == KW_ELSE:
        Lex(cc)
        lb1 = COCMiscNew(cc, CMT_LABEL)
        ICAdd(cc, IC_JMP, lb1, None)
        ICAdd(cc, IC_LABEL, lb, None)
        PrsStmt(cc, try_cnt, lb_break)
        ICAdd(cc, IC_LABEL, lb1, None)
    else:
        ICAdd(cc, IC_LABEL, lb, None)


def PrsWhile(cc, try_cnt):
    """PrsWhile (PrsStmt.TC)."""
    if cc.token != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)
    lb = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_LABEL, lb, None)
    if not PrsExpression(cc, None, False):
        throw(EXCEPT_COMPILER)
    if cc.token != ord(")"):
        LexExcept(cc, "Missing ')' at ")
    Lex(cc)
    lb_done = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_BR_ZERO, lb_done, None)
    PrsStmt(cc, try_cnt, lb_done)
    ICAdd(cc, IC_JMP, lb, None)
    ICAdd(cc, IC_LABEL, lb_done, None)


def PrsDoWhile(cc, try_cnt):
    """PrsDoWhile (PrsStmt.TC)."""
    lb = COCMiscNew(cc, CMT_LABEL)
    lb_done = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_LABEL, lb, None)
    PrsStmt(cc, try_cnt, lb_done)
    if PrsKeyWord(cc) != KW_WHILE:
        LexExcept(cc, "Missing 'while' at")
    if Lex(cc) != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)
    if not PrsExpression(cc, None, False):
        throw(EXCEPT_COMPILER)
    if cc.token != ord(")"):
        LexExcept(cc, "Missing ')' at ")
    ICAdd(cc, IC_BR_NOT_ZERO, lb, None)
    ICAdd(cc, IC_LABEL, lb_done, None)
    if Lex(cc) != ord(";"):
        LexExcept(cc, "Missing ';' at")
    Lex(cc)


def PrsFor(cc, try_cnt):
    """PrsFor (PrsStmt.TC): the step statement is compiled separately and
    appended after the body."""
    if cc.token != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)
    PrsStmt(cc, try_cnt)

    lb = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_LABEL, lb, None)
    if not PrsExpression(cc, None, False):
        throw(EXCEPT_COMPILER)
    lb_done = COCMiscNew(cc, CMT_LABEL)
    ICAdd(cc, IC_BR_ZERO, lb_done, None)
    if cc.token != ord(";"):
        LexExcept(cc, "Missing ';' at")
    Lex(cc)

    COCPush(cc)
    COCInit(cc)
    if cc.token != ord(")"):
        PrsStmt(cc, try_cnt, None, 0)
    COCPush(cc)
    tmpcbh = COCPopNoFree(cc)
    COCPop(cc)
    if cc.token != ord(")"):
        LexExcept(cc, "Missing ')' at ")
    Lex(cc)

    PrsStmt(cc, try_cnt, lb_done)
    COCAppend(cc, tmpcbh)
    ICAdd(cc, IC_JMP, lb, None)
    ICAdd(cc, IC_LABEL, lb_done, None)


class CSubSwitch:
    """CSubSwitch (PrsStmt.TC); the local `head` is also one (its lb_break
    is the whole switch's break label)."""
    __slots__ = ("next", "last", "lb_start", "lb_break")

    def __init__(self):
        self.next = self
        self.last = self
        self.lb_start = None
        self.lb_break = None


class CSwitchCase:
    __slots__ = ("next", "label", "val", "ss")

    def __init__(self):
        self.next = None
        self.label = None
        self.val = 0
        self.ss = None


def PrsSwitch(cc, try_cnt):
    """PrsSwitch (PrsStmt.TC): switch with a jump table; `[...]` is the
    nobound form; start:/end: make sub-switches whose start code is called
    (IC_SUB_CALL) before each case in the group."""
    header = None
    lo = I64_MAX
    hi = I64_MIN
    k_start = I64_MIN
    dft_found = False
    tmpi_jmp = None
    lb_fwd_case = None

    if cc.token == ord("("):
        nobound = False
    elif cc.token == ord("["):
        nobound = True
    else:
        LexExcept(cc, "Expecting '(' or '[' at ")
    Lex(cc)
    head = CSubSwitch()
    QueInit(head)

    head.last.lb_break = COCMiscNew(cc, CMT_LABEL)
    head.last.lb_break.use_cnt += 1
    lb_dft = COCMiscNew(cc, CMT_LABEL)
    lb_dft.use_cnt += 1
    mc_jt = COCMiscNew(cc, CMT_JMP_TABLE)
    mc_jt.begin = COCMiscNew(cc, CMT_LABEL)
    mc_jt.begin.use_cnt += 1
    if not PrsExpression(cc, None, False):
        throw(EXCEPT_COMPILER)
    tmpi_sub = ICAdd(cc, IC_IMM_I64, 0, cmp.internal_types[RT_I64])
    ICAdd(cc, IC_SUB, 0, cmp.internal_types[RT_I64])
    tmpi_cmp = ICAdd(cc, IC_IMM_I64, 0, cmp.internal_types[RT_I64])
    if nobound:
        ICAdd(cc, IC_NOBOUND_SWITCH, mc_jt, None)
        if cc.token != ord("]"):
            LexExcept(cc, "Missing ']' at ")
    else:
        ICAdd(cc, IC_SWITCH, mc_jt, None)
        if cc.token != ord(")"):
            LexExcept(cc, "Missing ')' at ")
    if Lex(cc) != ord("{"):
        LexExcept(cc, "Expecting '{' at ")
    Lex(cc)
    ICAdd(cc, IC_LABEL, mc_jt.begin, None)
    while True:
        sub_end = False
        while cc.token and cc.token != ord("}"):
            # sw_cont:
            kw = PrsKeyWord(cc)
            if kw == KW_END:
                sub_end = True
                break   # goto sw_sub_end
            elif kw == KW_START:
                if Lex(cc) == ord(":"):
                    Lex(cc)
                else:
                    LexExcept(cc, "Expecting ':' at ")
                tmpss = CSubSwitch()
                QueIns(tmpss, head.last)
                head.last.lb_break = COCMiscNew(cc, CMT_LABEL)
                head.last.lb_break.use_cnt += 1
                lb_fwd_case = COCMiscNew(cc, CMT_LABEL)
                tmpi_jmp = ICAdd(cc, IC_JMP, lb_fwd_case, None)

                tmpss.lb_start = COCMiscNew(cc, CMT_LABEL)
                tmpi_start = ICAdd(cc, IC_LABEL, tmpss.lb_start, None)
                while cc.token and cc.token != ord("}"):
                    kw2 = PrsKeyWord(cc)
                    if kw2 == KW_END:
                        OptFree(tmpi_jmp)
                        sub_end = True
                        break   # goto sw_sub_end
                    elif kw2 in (KW_START, KW_CASE, KW_DFT):
                        if cc.coc.coc_head.last is tmpi_start:
                            OptFree(tmpi_jmp)
                            tmpss.lb_start = None
                        else:
                            ICAdd(cc, IC_RET, 0, None)
                            ICAdd(cc, IC_LABEL, lb_fwd_case, None)
                            ICAdd(cc, IC_SUB_CALL, tmpss.lb_start, None)   # In case fall-thru
                        break   # goto sw_cont
                    else:
                        PrsStmt(cc, try_cnt)
                if sub_end:
                    break
            elif kw == KW_CASE:
                if head.next is not head:
                    lb_fwd_case = COCMiscNew(cc, CMT_LABEL)
                    tmpi_jmp = ICAdd(cc, IC_JMP, lb_fwd_case, None)   # In case fall-thru
                Lex(cc)
                lb_entry = COCMiscNew(cc, CMT_LABEL)
                ICAdd(cc, IC_LABEL, lb_entry, None)
                lb_entry.use_cnt += 1
                if head.next is not head:
                    tmpss = head.next
                    while tmpss is not head:
                        if tmpss.lb_start:
                            ICAdd(cc, IC_SUB_CALL, tmpss.lb_start, None)
                        tmpss = tmpss.next
                    ICAdd(cc, IC_LABEL, lb_fwd_case, None)
                if cc.token == ord(":"):
                    if k_start == I64_MIN:
                        k_start = 0
                    else:
                        k_start += 1
                else:
                    k_start = LexExpressionI64(cc)
                if k_start < lo:
                    lo = k_start
                if k_start > hi:
                    hi = k_start
                if cc.token == ord(":"):
                    Lex(cc)
                    tmps = CSwitchCase()
                    tmps.label = lb_entry
                    tmps.val = k_start
                    tmps.next = header
                    header = tmps
                elif cc.token == TK_ELLIPSIS:
                    Lex(cc)
                    k_end = LexExpressionI64(cc)
                    if cc.token == ord(":"):
                        Lex(cc)
                        if k_end < lo:
                            lo = k_end
                        if k_end > hi:
                            hi = k_end
                        if k_start > k_end:
                            k_start, k_end = k_end, k_start
                        for i in range(k_start, k_end + 1):
                            tmps = CSwitchCase()
                            tmps.label = lb_entry
                            tmps.val = i
                            tmps.next = header
                            header = tmps
                        k_start = k_end
                    else:
                        LexExcept(cc, "Expecting ':' at ")
                else:
                    LexExcept(cc, "Expecting ':' at ")
            elif kw == KW_DFT:
                if head.next is not head:
                    lb_fwd_case = COCMiscNew(cc, CMT_LABEL)
                    tmpi_jmp = ICAdd(cc, IC_JMP, lb_fwd_case, None)   # In case fall-thru
                Lex(cc)
                ICAdd(cc, IC_LABEL, lb_dft, None)
                if cc.token == ord(":"):
                    Lex(cc)
                else:
                    LexExcept(cc, "Expecting ':' at ")
                if head.next is not head:
                    tmpss = head.next
                    while tmpss is not head:
                        if tmpss.lb_start:
                            ICAdd(cc, IC_SUB_CALL, tmpss.lb_start, None)
                        tmpss = tmpss.next
                    ICAdd(cc, IC_LABEL, lb_fwd_case, None)
                dft_found = True
            else:
                PrsStmt(cc, try_cnt, head.last.lb_break)
        # sw_sub_end:
        tmpss = head.last
        ICAdd(cc, IC_LABEL, tmpss.lb_break, None)
        if tmpss is head:
            if cc.token != ord("}"):
                LexExcept(cc, "Missing '}' at ")
            Lex(cc)
            break
        else:
            QueRem(tmpss)
            if PrsKeyWord(cc) != KW_END:
                LexExcept(cc, "Missing 'end' at ")
            if Lex(cc) == ord(":"):
                Lex(cc)
            else:
                LexExcept(cc, "Expecting ':' at ")
    if not dft_found:
        ICAdd(cc, IC_LABEL, lb_dft, None)

    if 0 < lo <= 16:
        lo = 0
    range_ = I64(hi - lo + 1)
    if lo > hi or not (0 < range_ <= 0xFFFF):
        LexExcept(cc, "switch range error at ")
    jmp_table = [lb_dft] * range_
    tmpi_sub.ic_data = lo
    tmpi_cmp.ic_data = range_
    tmps = header
    while tmps:
        tmps1 = tmps.next
        if jmp_table[tmps.val - lo] is not lb_dft:
            LexExcept(cc, "Duplicate case at ")
        else:
            jmp_table[tmps.val - lo] = tmps.label
        tmps = tmps1
    mc_jt.dft = lb_dft
    mc_jt.jmp_table = jmp_table
    mc_jt.range = range_


def PrsNoWarn(cc):
    """PrsNoWarn (PrsStmt.TC): `no_warn a,b;`"""
    while cc.token == TK_IDENT:
        tmpm = cc.local_var_entry
        if not tmpm:
            LexExcept(cc, "Expecting local var at ")
        tmpm.flags |= MLF_NO_UNUSED_WARN
        if Lex(cc) == ord(","):
            Lex(cc)
        elif cc.token != ord(";"):
            LexExcept(cc, "Expecting ',' at ")


def PrsStreamBlk(cc):
    """PrsStreamBlk (PrsStmt.TC): `#exe {...}`.  The block is JIT compiled
    and run statement by statement (ExeCmdLine) against Fs->hash_table;
    text it StreamPrint()s is then lexed in its place."""
    htc = CLexHashTableContext()
    tmpe = CStreamBlk()
    tmpe.body = b""
    QueIns(tmpe, cc.streams.last)
    COCPush(cc)
    QueInit(cc.coc.misc)

    htc.copy_from(cc.htc)
    htc.old_flags = cc.flags
    cc.htc.next = htc
    cc.htc.fun = cc.htc.local_var_lst = None
    cc.htc.define_hash_table = cc.htc.hash_table_lst = \
        cc.htc.glbl_hash_table = cc.htc.local_hash_table = Fs.hash_table
    cc.flags = cc.flags & ~(CCF_ASM_EXPRESSIONS | CCF_AOT_COMPILE) | CCF_EXE_BLK
    if cc.token == ord("{"):
        Lex(cc)
    else:
        LexExcept(cc, "Missing '}' at ")
    while cc.token and cc.token != ord("}"):
        ExeCmdLine(cc)

    cc.htc.copy_from(htc)
    cc.flags = cc.flags & ~CCF_EXE_BLK | htc.old_flags & (CCF_ASM_EXPRESSIONS | CCF_EXE_BLK | CCF_AOT_COMPILE)
    COCPop(cc)
    QueRem(tmpe)
    if tmpe.body:
        LexIncludeStr(cc, b"StreamBlk", tmpe.body, False)
    Lex(cc)   # Skip '}'


def _call_fun(cc, tmpf, tmpc):
    """The call of SysTry/SysUntry in PrsTryBlk and `return` (same code)."""
    if Bt(tmpf.flags, Cf_EXTERN):
        cc.abs_cnts.externs += 1
        if cc.flags & CCF_AOT_COMPILE:
            ICAdd(cc, IC_CALL_IMPORT, tmpf, tmpc)
        else:
            ICAdd(cc, IC_CALL_INDIRECT2, addr_of(tmpf, "exe_addr"), tmpc)
    else:
        ICAdd(cc, IC_CALL, tmpf.exe_addr, tmpc)


def PrsTryBlk(cc, try_cnt):
    """PrsTryBlk (PrsStmt.TC): try {} catch {} with SysTry/SysUntry."""
    tmpc = cmp.internal_types[RT_PTR]
    tmp_try = HashFind(b"SysTry", cc.htc.hash_table_lst, HTT_FUN)
    tmp_untry = HashFind(b"SysUntry", cc.htc.hash_table_lst, HTT_FUN)

    if not tmp_try or not tmp_untry:
        LexExcept(cc, "Missing header for SysTry() and SysUntry() at ")

    cc.flags |= CCF_NO_REG_OPT   # TODO:Currently no reg vars in funs with try/catch

    lb_catch = COCMiscNew(cc, CMT_LABEL)
    lb_done = COCMiscNew(cc, CMT_LABEL)
    lb_untry = COCMiscNew(cc, CMT_LABEL)

    ICAdd(cc, IC_CALL_START, 0, None)
    ICAdd(cc, IC_GET_LABEL, lb_untry, tmpc, ICF_PUSH_RES)
    ICAdd(cc, IC_GET_LABEL, lb_catch, tmpc, ICF_PUSH_RES)
    _call_fun(cc, tmp_try, tmpc)
    if (Bt(tmp_try.flags, Ff_RET1) or Bt(tmp_try.flags, Ff_ARGPOP)) and not Bt(tmp_try.flags, Ff_NOARGPOP):
        ICAdd(cc, IC_ADD_RSP1, 16, tmpc)
    else:
        ICAdd(cc, IC_ADD_RSP, 16, tmpc)
    ICAdd(cc, IC_CALL_END, 0, tmpc)
    ICAdd(cc, IC_END_EXP, 0, None, ICF_RES_NOT_USED)

    PrsStmt(cc, try_cnt + 1)

    ICAdd(cc, IC_LABEL, lb_untry, None)
    ICAdd(cc, IC_CALL_START, 0, None)
    _call_fun(cc, tmp_untry, tmpc)
    ICAdd(cc, IC_CALL_END, 0, tmpc)
    ICAdd(cc, IC_END_EXP, 0, None, ICF_RES_NOT_USED)

    ICAdd(cc, IC_JMP, lb_done, None)

    if PrsKeyWord(cc) != KW_CATCH:
        LexExcept(cc, "Missing 'catch' at")

    Lex(cc)
    ICAdd(cc, IC_LABEL, lb_catch, None)
    PrsStmt(cc, try_cnt + 1)
    ICAdd(cc, IC_RET, 0, tmpc)
    ICAdd(cc, IC_LABEL, lb_done, None)


# Keyword groups of PrsStmt's `switch [i]` (start:/end: sub-switches).
_KW_GROUP_FLOW = (KW_LOCK, KW_TRY, KW_IF, KW_FOR, KW_WHILE, KW_DO, KW_SWITCH)
_KW_GROUP_EXTERN = (KW__EXTERN, KW__IMPORT, KW_EXTERN, KW_IMPORT, KW__INTERN)
_KW_GROUP_FLAGS = (KW_STATIC, KW_INTERRUPT, KW_HASERRCODE, KW_ARGPOP, KW_NOARGPOP, KW_PUBLIC)


def PrsStmt(cc, try_cnt=0, lb_break=None, cmp_flags=CMPF_PRS_SEMICOLON):
    """PrsStmt (PrsStmt.TC): parse one statement (or declaration), emitting
    intermediate code.  Returns TRUE if it was asm (FSF_ASM)."""
    fsp_flags = 0
    if cmp_flags & CMPF_ONE_ASM_INS:
        if cc.flags & CCF_AOT_COMPILE or cc.aot_depth:
            PrsAsmBlk(cc, CMPF_ONE_ASM_INS)
        else:
            tmpaot = CmpJoin(cc, CMPF_ASM_BLK | CMPF_ONE_ASM_INS)
            if tmpaot:
                CmpFixUpJITAsm(cc, tmpaot)
        fsp_flags = FSF_ASM
        return fsp_flags & FSF_ASM
    while True:
        while cc.token == ord(","):
            Lex(cc)
        if cc.token == ord("{"):
            Lex(cc)
            while cc.token != ord("}") and cc.token != TK_EOF:
                PrsStmt(cc, try_cnt, lb_break)
            if cc.lex_include_stk is cc.fun_lex_file:
                cc.max_line = cc.lex_include_stk.line_num
            if Lex(cc) != ord(","):
                break   # sm_done
            continue
        if cc.token == ord(";"):
            if cmp_flags & CMPF_PRS_SEMICOLON:
                Lex(cc)
            if cc.token != ord(","):
                break   # sm_done
            continue
        # action: None (loop again), "done", "semicolon", "prs_exp", "nkw"
        action = None
        if cc.token == TK_IDENT:
            tmpex = cc.hash_entry
            if tmpex:
                if tmpex.type & HTT_KEYWORD:
                    i = tmpex.user_data0
                    if i in _KW_GROUP_FLOW or i == KW_ASM:
                        if i == KW_ASM:
                            if cc.htc.fun:
                                tmpaot = CmpJoin(cc, CMPF_ASM_BLK)
                                if tmpaot:
                                    ICAdd(cc, IC_ASM, tmpaot, None)
                                Lex(cc)   # Skip '}' of asm{}
                            else:
                                if cc.flags & CCF_AOT_COMPILE or cc.aot_depth:
                                    Lex(cc)
                                    PrsAsmBlk(cc, 0)
                                    if cc.flags & CCF_AOT_COMPILE and cc.aot_depth == 1:
                                        Lex(cc)   # Skip '}' of asm{}
                                else:
                                    tmpaot = CmpJoin(cc, CMPF_ASM_BLK)
                                    if tmpaot:
                                        CmpFixUpJITAsm(cc, tmpaot)
                                    Lex(cc)   # Skip '}' of asm{}
                                fsp_flags = FSF_ASM
                        else:
                            Lex(cc)
                            if i == KW_LOCK:
                                cc.lock_cnt += 1
                                PrsStmt(cc, try_cnt)
                                cc.lock_cnt -= 1
                            elif i == KW_TRY:
                                PrsTryBlk(cc, try_cnt)
                            elif i == KW_IF:
                                PrsIf(cc, try_cnt, lb_break)
                            elif i == KW_FOR:
                                PrsFor(cc, try_cnt)
                            elif i == KW_WHILE:
                                PrsWhile(cc, try_cnt)
                            elif i == KW_DO:
                                PrsDoWhile(cc, try_cnt)
                            elif i == KW_SWITCH:
                                PrsSwitch(cc, try_cnt)
                        if cc.token != ord(","):
                            action = "done"
                    elif i in _KW_GROUP_EXTERN:
                        if cc.htc.fun:
                            LexExcept(cc, "Not allowed in fun")
                        Lex(cc)
                        sub = i
                        if sub == KW__EXTERN and Bt(cc.opts, OPTf_EXTERNS_TO_IMPORTS):
                            sub = KW__IMPORT   # goto sm_underscore_import
                        if sub == KW__EXTERN:
                            if cc.token != TK_IDENT or not cc.hash_entry or \
                                    not (cc.hash_entry.type & HTT_EXPORT_SYS_SYM):
                                LexExcept(cc, "Expecting system sym at ")
                            tmpex = cc.hash_entry
                            if cc.cur_str[:1] == b"_":
                                fsp_flags |= FSF__
                            i = tmpex.val
                            Lex(cc)
                            if cc.token != TK_IDENT or not cc.hash_entry or \
                                    not (cc.hash_entry.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
                                LexExcept(cc, "Expecting type at ")
                            tmpex = cc.hash_entry
                            Lex(cc)
                            PrsGlblVarLst(cc, PRS0__EXTERN | PRS1_NULL, tmpex, i, fsp_flags)
                            fsp_flags &= FSF_ASM
                        elif sub == KW__IMPORT:
                            # sm_underscore_import:
                            if cc.token != TK_IDENT:
                                LexExcept(cc, "Expecting system sym at ")
                            if cc.cur_str[:1] == b"_":
                                fsp_flags |= FSF__
                            import_name = cc.cur_str
                            cc.cur_str = None
                            if Lex(cc) != TK_IDENT or not cc.hash_entry or \
                                    not (cc.hash_entry.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
                                LexExcept(cc, "Expecting type at ")
                            tmpex = cc.hash_entry
                            Lex(cc)
                            PrsGlblVarLst(cc, PRS0__IMPORT | PRS1_NULL, tmpex, import_name, fsp_flags)
                            fsp_flags &= FSF_ASM
                        elif sub == KW_EXTERN:
                            if cc.token != TK_IDENT:
                                LexExcept(cc, "Expecting type at ")
                            tmpex = cc.hash_entry
                            k = PrsKeyWord(cc)
                            if k == KW_CLASS or k == KW_UNION:
                                Lex(cc)
                                PrsClass(cc, k, fsp_flags, True)
                                fsp_flags &= FSF_ASM
                                action = "semicolon"   # goto sm_semicolon
                            else:
                                if not tmpex or not (tmpex.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
                                    LexExcept(cc, "Expecting type at ")
                                Lex(cc)   # (sm_import's Lex too)
                                if Bt(cc.opts, OPTf_EXTERNS_TO_IMPORTS):
                                    PrsGlblVarLst(cc, PRS0_IMPORT | PRS1_NULL, tmpex, 0, fsp_flags)
                                else:
                                    PrsGlblVarLst(cc, PRS0_EXTERN | PRS1_NULL, tmpex, 0, fsp_flags)
                                fsp_flags &= FSF_ASM
                        elif sub == KW_IMPORT:
                            if cc.token != TK_IDENT or not cc.hash_entry or \
                                    not (cc.hash_entry.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
                                LexExcept(cc, "Expecting type at ")
                            tmpex = cc.hash_entry
                            # sm_import:
                            Lex(cc)
                            PrsGlblVarLst(cc, PRS0_IMPORT | PRS1_NULL, tmpex, 0, fsp_flags)
                            fsp_flags &= FSF_ASM
                        elif sub == KW__INTERN:
                            i = LexExpressionI64(cc)
                            if cc.token != TK_IDENT or not cc.hash_entry or \
                                    not (cc.hash_entry.type & (HTT_CLASS | HTT_INTERNAL_TYPE)):
                                LexExcept(cc, "Expecting type at ")
                            tmpex = cc.hash_entry
                            Lex(cc)
                            PrsGlblVarLst(cc, PRS0__INTERN | PRS1_NULL, tmpex, i, fsp_flags)
                            fsp_flags &= FSF_ASM
                    elif i in _KW_GROUP_FLAGS:
                        if i == KW_STATIC:
                            fsp_flags = FSF_STATIC | fsp_flags & FSF_ASM
                        elif i == KW_INTERRUPT:
                            fsp_flags = FSF_INTERRUPT | FSF_NOARGPOP | fsp_flags & (FSG_FUN_FLAGS2 | FSF_ASM)
                        elif i == KW_HASERRCODE:
                            fsp_flags = FSF_HASERRCODE | fsp_flags & (FSG_FUN_FLAGS2 | FSF_ASM)
                        elif i == KW_ARGPOP:
                            fsp_flags = FSF_ARGPOP | fsp_flags & (FSG_FUN_FLAGS2 | FSF_ASM)
                        elif i == KW_NOARGPOP:
                            fsp_flags = FSF_NOARGPOP | fsp_flags & (FSG_FUN_FLAGS2 | FSF_ASM)
                        elif i == KW_PUBLIC:
                            fsp_flags = FSF_PUBLIC | fsp_flags & (FSG_FUN_FLAGS2 | FSF_ASM)
                        Lex(cc)
                    elif i == KW_RETURN:
                        if not cc.htc.fun:
                            LexExcept(cc, "Not in fun.  Can't return a val ")
                        if try_cnt:
                            tmp_untry = HashFind(b"SysUntry", cc.htc.hash_table_lst, HTT_FUN)
                            for _ in range(try_cnt):
                                _call_fun(cc, tmp_untry, cmp.internal_types[RT_PTR])
                        if Lex(cc) != ord(";"):
                            if not cc.htc.fun.return_class.size:
                                LexWarn(cc, "Function should NOT return val ")
                            if not PrsExpression(cc, None, False):
                                throw(EXCEPT_COMPILER)
                            ICAdd(cc, IC_RETURN_VAL, 0, cc.htc.fun.return_class)
                            cc.flags |= CCF_HAS_RETURN
                        elif cc.htc.fun.return_class.size:
                            LexWarn(cc, "Function should return val ")
                        ICAdd(cc, IC_JMP, cc.lb_leave, None)
                        action = "semicolon"
                    elif i == KW_GOTO:
                        if Lex(cc) != TK_IDENT:
                            LexExcept(cc, "Expecting identifier at ")
                        g_lb = COCGoToLabelFind(cc, cc.cur_str)
                        if not g_lb:
                            g_lb = COCMiscNew(cc, CMT_GOTO_LABEL)
                            g_lb.str = cc.cur_str
                            cc.cur_str = None
                        g_lb.use_cnt += 1
                        ICAdd(cc, IC_JMP, g_lb, None)
                        Lex(cc)
                        action = "semicolon"
                    elif i == KW_BREAK:
                        Lex(cc)
                        if not lb_break:
                            LexExcept(cc, "'break' not allowed\n")
                        ICAdd(cc, IC_JMP, lb_break, None)
                        action = "semicolon"
                    elif i == KW_NO_WARN:
                        Lex(cc)
                        PrsNoWarn(cc)
                        action = "semicolon"
                    elif i == KW_UNION or i == KW_CLASS:
                        Lex(cc)
                        tmpex = PrsClass(cc, i, fsp_flags, False)
                        if not cc.htc.fun and cc.token != ord(";"):
                            PrsGlblVarLst(cc, PRS0_NULL | PRS1_NULL, tmpex, 0, fsp_flags)
                            fsp_flags &= FSF_ASM
                        else:
                            fsp_flags &= FSF_ASM
                            action = "semicolon"
                    else:
                        # A keyword that is not valid here is just a symbol.
                        action = "nkw"
                else:
                    action = "nkw"
                if action == "nkw":
                    # sm_not_keyword_afterall:
                    action = None
                    if tmpex.type & (HTT_CLASS | HTT_INTERNAL_TYPE):
                        if cc.htc.fun:
                            if fsp_flags & FSF_STATIC:
                                PrsVarLst(cc, cc.htc.fun, PRS0_NULL | PRS1_STATIC_LOCAL_VAR)
                            else:
                                PrsVarLst(cc, cc.htc.fun, PRS0_NULL | PRS1_LOCAL_VAR)
                            if cc.token == ord("}"):
                                action = "done"
                        else:
                            Lex(cc)
                            PrsGlblVarLst(cc, PRS0_NULL | PRS1_NULL, tmpex, 0, fsp_flags)
                    else:
                        if tmpex.type & (HTT_OPCODE | HTT_ASM_KEYWORD):
                            if cc.htc.fun:
                                tmpaot = CmpJoin(cc, CMPF_ASM_BLK | CMPF_ONE_ASM_INS)
                                if tmpaot:
                                    ICAdd(cc, IC_ASM, tmpaot, None)
                            else:
                                LexExcept(cc, "Use Asm Blk at ")
                            if cc.token != ord(","):
                                action = "done"
                        else:
                            action = "prs_exp"
                    if action is None:
                        fsp_flags &= FSF_ASM
            else:   # Ident, not in hash table
                if cc.local_var_entry:
                    action = "prs_exp"
                else:
                    g_lb = COCGoToLabelFind(cc, cc.cur_str)
                    if not g_lb:
                        g_lb = COCMiscNew(cc, CMT_GOTO_LABEL)
                        g_lb.str = cc.cur_str
                        cc.cur_str = None
                    elif g_lb.flags & CMF_DEFINED:
                        LexExcept(cc, "Duplicate goto label at ")
                    g_lb.flags |= CMF_DEFINED
                    ICAdd(cc, IC_LABEL, g_lb, None)
                    if Lex(cc) == ord(":"):   # skip cur_str
                        Lex(cc)   # skip colon
                    else:
                        LexExcept(cc, "Undefined identifier at ")
                    if not cc.htc.fun:
                        LexExcept(cc, "No global labels at ")
                    if cc.token != ord(","):
                        action = "done"
        elif cc.token == TK_STR or cc.token == TK_CHAR_CONST:
            PrsFunCall(cc, None, False, None)
            action = "semicolon"
        elif cc.token != TK_EOF:   # Non-cur_str symbol, num or something
            action = "prs_exp"
        else:
            action = "done"   # TK_EOF

        if action == "prs_exp":
            # sm_prs_exp:
            if not PrsExpression(cc, None, True):
                throw(EXCEPT_COMPILER)
            action = "semicolon"
        if action == "semicolon":
            # sm_semicolon:
            if cmp_flags & CMPF_PRS_SEMICOLON:
                if cc.token == ord(";"):
                    Lex(cc)
                elif cc.token != ord(","):
                    LexExcept(cc, "Missing ';' at")
            if cc.token != ord(","):
                action = "done"
            else:
                action = None
        if action == "done":
            break
    # sm_done:
    return fsp_flags & FSF_ASM
