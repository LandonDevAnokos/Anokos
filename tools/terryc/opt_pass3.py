"""Optimizer pass 3: port of src/Compiler/OptPass3.TC.

Gives every operand its raw type (still as a stack operand), merges
address-plus-deref pairs into IC_MOV with a displacement, turns constant
adds into IC_ADD_CONST/IC_LEA, scores how each [RBP] offset is used, and at
the end picks register variables (sorted with the kernel's QSort, which is
not stable, so its exact algorithm is ported too).
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import cinit


class _COptMemberVar:
    """COptMemberVar (OptLib.TC): one candidate register variable."""
    __slots__ = ("score", "offset_start", "offset_end", "lea_balance", "m")

    def __init__(self):
        self.score = 0
        self.offset_start = 0
        self.offset_end = 0
        self.lea_balance = 0
        self.m = None

    def copy(self):
        c = _COptMemberVar()
        c.score = self.score
        c.offset_start = self.offset_start
        c.offset_end = self.offset_end
        c.lea_balance = self.lea_balance
        c.m = self.m
        return c


def _QSort2b(base, start, num, fp_compare):
    """QSort2b (QSort.TC): the kernel's quick sort for width!=8, on a list
    of structs `base[start:start+num]`.  The pivot is a copy, elements are
    swapped by value (here: list slots)."""
    left = start
    right = start + num - 1
    pivot = base[start + num // 2].copy()
    while True:
        while fp_compare(base[left], pivot) < 0:
            left += 1
        while fp_compare(base[right], pivot) > 0:
            right -= 1
        if left <= right:
            if left != right:
                base[left], base[right] = base[right], base[left]
            left += 1
            right -= 1
        if not (left <= right):
            break
    i = 1 + (right - start)
    if 1 < i < num:
        _QSort2b(base, start, i, fp_compare)
    i = num + (start - left)
    if 1 < i < num:
        _QSort2b(base, left, i, fp_compare)


def _QSort(base, num, fp_compare):
    """QSort (QSort.TC) for an array of structs wider than 8 bytes."""
    if num > 1:
        _QSort2b(base, 0, num, fp_compare)


def _mv_cmp(mv1, mv2):
    """OptMVCompare (OptLib.TC): descending score."""
    return I64(mv2.score - mv1.score)


def _str_imatch(needle, haystack):
    """StrIMatch: case-insensitive substring search."""
    return haystack is not None and needle.upper() in haystack.upper()


def _warn_reg(cc, what, m):
    f = cc.lex_include_stk
    PrintWarn("%s\n $LK,\"FL:%s,%d\"$'%s' in '%s'\n" % (
        what, f.full_name.decode("latin-1"), f.line_num,
        m.str.decode("latin-1"), cc.htc.fun.str.decode("latin-1")))


def _score_lea(mv, member_cnt, tmpi1):
    """`if (tmpi1->ic_code==IC_LEA && ...RBP) for (...) lea_balance--...`"""
    if tmpi1.ic_code == IC_LEA and tmpi1.arg1.type & MDF_DISP and tmpi1.arg1.reg == REG_RBP:
        for i in range(member_cnt):
            if mv[i].offset_start == tmpi1.arg1.disp:
                mv[i].lea_balance -= 1
                mv[i].score += 1
                break


def OptPass3(cc, reg_offsets):
    """OptPass3 (OptPass3.TC)."""
    ict = cinit.intermediate_code_table
    used_reg_mask = 0
    mv = None
    tmpi1 = tmpi2 = None
    tmpc1 = tmpc2 = None
    ps = cc.ps
    ps.ptr = 0
    ps.ptr2 = 0

    for i in range(REG_REGS_NUM):
        reg_offsets[i].offset = I64_MAX
        reg_offsets[i].m = None
    if cc.htc.fun:
        member_cnt = cc.htc.fun.member_cnt
        if Bt(cc.htc.fun.flags, Ff_DOT_DOT_DOT):
            member_cnt += 2
        mv = [_COptMemberVar() for _ in range(member_cnt)]
        member_cnt = 0
        tmpm = cc.htc.fun.member_lst_and_root
        while tmpm:
            tmpc = OptClassFwd(tmpm.member_class)
            if 0 <= tmpm.reg < REG_REGS_NUM:
                if (used_reg_mask >> tmpm.reg) & 1:
                    _warn_reg(cc, "Reg in use", tmpm)
                used_reg_mask |= 1 << tmpm.reg
                reg_offsets[tmpm.reg].offset = tmpm.offset
                reg_offsets[tmpm.reg].m = tmpm
            elif (tmpc.raw_type != RT_F64 and tmpm.reg != REG_NONE) or tmpm.reg == REG_ALLOC:
                if tmpm.reg == REG_ALLOC:
                    mv[member_cnt].score = I64_MAX // 2   # big but not too big
                mv[member_cnt].offset_start = tmpm.offset
                mv[member_cnt].offset_end = tmpm.offset + MaxI64(1, tmpm.size)
                mv[member_cnt].m = tmpm
                member_cnt += 1
            elif tmpm.reg == REG_ALLOC:
                _warn_reg(cc, "Can't reg var", tmpm)
            tmpm = tmpm.next
    else:
        member_cnt = 0

    nop = cmp.ic_nop
    tmpi = cc.coc.coc_head.next
    while True:
        code = tmpi.ic_code
        if not code:
            break
        tmpi_next = tmpi.next
        if code == IC_NOP1:
            OptFree(tmpi)
            tmpi = tmpi_next
            continue
        tmpil1 = OptLag(tmpi)
        if tmpil1:
            tmpil2 = OptLag(tmpil1)
            if not tmpil2:
                tmpil2 = nop
        else:
            tmpil1 = tmpil2 = nop
        tmpc = tmpi.ic_class
        ac = ict[code].arg_cnt
        if ac == IS_V_ARG:
            ps.ptr -= tmpi.ic_data >> 3
        elif ac == IS_2_ARG or ac == IS_1_ARG:
            if ac == IS_2_ARG:
                tmpi2 = PrsPop(ps)
                if tmpi2.ic_flags & ICF_RES_TO_F64:
                    tmpc2 = cmp.internal_types[RT_F64]
                elif tmpi2.ic_flags & ICF_RES_TO_INT:
                    tmpc2 = cmp.internal_types[RT_I64]
                else:
                    tmpc2 = tmpi.t.arg2_class
                tmpi.arg2.type = MDF_STK + CmpRawType(tmpc2)
                tmpi.ic_flags |= ICF_ARG2_WAS_STK
            tmpi1 = PrsPop(ps)
            if tmpi1.ic_flags & ICF_RES_TO_F64:
                tmpc1 = cmp.internal_types[RT_F64]
            elif tmpi1.ic_flags & ICF_RES_TO_INT:
                tmpc1 = cmp.internal_types[RT_I64]
            else:
                tmpc1 = tmpi.t.arg1_class
            tmpi.arg1.type = MDF_STK + CmpRawType(tmpc1)
            tmpi.arg1_type_pointed_to = CmpRawTypePointed(tmpc1)
            tmpi.ic_flags |= ICF_ARG1_WAS_STK
        if ict[code].res_cnt:
            tmpi.res.type = MDF_STK + CmpRawType(tmpc)
            tmpi.ic_flags |= ICF_RES_WAS_STK
            PrsPush(ps, tmpi)

        here1 = False
        if code == IC_IMM_F64:
            tmpi.ic_flags &= ~ICF_RES_TO_F64
            if tmpi.ic_flags & ICF_RES_TO_INT:
                tmpi.ic_data = ToI64(i2f(tmpi.ic_data))
                tmpi.ic_flags &= ~ICF_RES_TO_INT
                tmpi.ic_code = IC_IMM_I64
        elif code == IC_IMM_I64:
            tmpi.ic_flags &= ~ICF_RES_TO_INT
            if tmpi.ic_flags & ICF_RES_TO_F64:
                tmpi.ic_data = f2i(ToF64(tmpi.ic_data))
                tmpi.ic_flags &= ~ICF_RES_TO_F64
                tmpi.ic_code = IC_IMM_F64
        elif code == IC_RBP:
            tmpi.ic_code = IC_REG
            tmpi.arg1.reg = REG_RBP
        elif code == IC_DEREF:
            tmpi.arg1_type_pointed_to = tmpi.res.type & 0xFF
            if tmpi1.ic_code == IC_LEA:
                tmpi.ic_flags |= tmpi1.ic_flags
                tmpi.arg1.reg = tmpi1.arg1.reg
                tmpi.arg1.disp = tmpi1.arg1.disp
                tmpi.arg1.type = MDF_DISP + (tmpi.res.type & 0xFF)
                tmpi.arg1_type_pointed_to = CmpRawTypePointed(tmpc)
                tmpi.ic_code = IC_MOV
                OptFree(tmpi1)
                if tmpi.arg1.reg == REG_RBP:
                    for i in range(member_cnt):
                        if mv[i].offset_start == tmpi.arg1.disp:
                            mv[i].lea_balance -= 1
                            mv[i].score += 1
                            break
            elif tmpil1.ic_code == IC_ADD_CONST:
                if tmpil2.ic_code == IC_REG:
                    tmpi.ic_flags |= tmpil2.ic_flags | tmpil1.ic_flags
                    tmpi.arg1.reg = tmpil2.arg1.reg
                    tmpi.arg1.disp = tmpi.ic_data
                    tmpi.arg1.type = MDF_DISP + (tmpi.res.type & 0xFF)
                    tmpi.arg1_type_pointed_to = CmpRawTypePointed(tmpc)
                    tmpi.ic_code = IC_MOV
                    OptFree(tmpil2)
                    OptFree(tmpil1)
        elif code in (IC__PP, IC__MM, IC_PP_, IC_MM_, IC_DEREF_PP, IC_DEREF_MM):
            if code in (IC__PP, IC__MM, IC_PP_, IC_MM_):
                CmpMinTypePointed(tmpi, CmpRawTypePointed(tmpi.t.arg1_class))
            _score_lea(mv, member_cnt, tmpi1)
            tmpi.arg1_type_pointed_to = tmpi.res.type & 0xFF
        elif code == IC_MUL or code == IC_DIV:
            if tmpc.raw_type == RT_F64:
                CmpF2PushPop(tmpi, tmpi1, tmpi2)
        elif code == IC_ADD:
            if tmpc.raw_type == RT_F64:
                CmpF2PushPop(tmpi, tmpi1, tmpi2)
            else:
                r1 = Ref(tmpi1)
                r2 = Ref(tmpi2)
                ok = OptFixupBinaryOp2(r1, r2)
                tmpi1 = r1.v
                tmpi2 = r2.v
                if ok:
                    tmpi.ic_flags |= tmpi1.ic_flags
                    if tmpi.t.arg1_tree is not tmpi2:
                        tmpi.t.arg1_class = tmpi.t.arg2_class
                    tmpi.ic_data = tmpi1.ic_data
                    tmpi.ic_code = IC_ADD_CONST
                    tmpi.arg1_type_pointed_to = tmpi.res.type & 0xFF
                    tmpi.arg2.type = MDF_NULL
                    OptFree(tmpi1)
                    if tmpil2.ic_code == IC_REG and tmpil2.arg1.reg == REG_RBP:
                        tmpi.ic_flags |= tmpil2.ic_flags
                        tmpi.ic_code = IC_LEA
                        tmpi.arg1.reg = REG_RBP
                        tmpi.arg1.type = MDF_DISP + (tmpi.arg1.type & 0xFF)
                        tmpi.arg1.disp = tmpi.ic_data
                        for i in range(member_cnt):
                            if mv[i].offset_start <= tmpi.ic_data < mv[i].offset_end:
                                mv[i].lea_balance += 1
                                mv[i].score += 1
                                break
                        OptFree(tmpil2)
        elif code == IC_SUB:
            if tmpc.raw_type == RT_F64:
                CmpF2PushPop(tmpi, tmpi1, tmpi2)
            elif tmpi2.ic_code == IC_IMM_I64:
                tmpi.ic_flags |= tmpi2.ic_flags
                tmpi.ic_data = tmpi2.ic_data
                tmpi.ic_code = IC_SUB_CONST
                tmpi.arg2.type = MDF_NULL
                OptFree(tmpi2)
        elif code in (IC_LESS, IC_GREATER_EQU, IC_GREATER, IC_LESS_EQU):
            if tmpi.ic_flags & ICF_USE_F64:
                CmpF2PushPop(tmpi, tmpi1, tmpi2)
        elif code in (IC_MUL_EQU, IC_DIV_EQU, IC_ADD_EQU, IC_SUB_EQU, IC_ASSIGN_PP,
                      IC_ASSIGN_MM, IC_ASSIGN, IC_SHL_EQU, IC_SHR_EQU, IC_MOD_EQU,
                      IC_AND_EQU, IC_OR_EQU, IC_XOR_EQU):
            if code in (IC_MUL_EQU, IC_DIV_EQU, IC_ADD_EQU, IC_SUB_EQU):
                if tmpc.raw_type == RT_F64:
                    CmpF1PushPop(tmpi, tmpi2)
            _score_lea(mv, member_cnt, tmpi1)
            tmpi.arg1_type_pointed_to = tmpi.res.type & 0xFF
            CmpMinTypePointed(tmpi, CmpRawTypePointed(tmpi.t.arg1_class))
        elif code == IC_RETURN_VAL or code == IC_RETURN_VAL2:
            if tmpc:
                if tmpc.raw_type == RT_F64 and tmpil1.ic_class.raw_type != RT_F64:
                    tmpil1.ic_flags |= ICF_RES_TO_F64
                elif tmpc.raw_type != RT_F64 and tmpil1.ic_class.raw_type == RT_F64:
                    tmpil1.ic_flags |= ICF_RES_TO_INT
        elif code in (IC_SQR, IC_ABS, IC_SQRT, IC_SIN, IC_COS, IC_TAN, IC_ATAN):
            if tmpc.raw_type == RT_F64:
                CmpF1PushPop(tmpi, tmpi1)
        elif code == IC_NOBOUND_SWITCH or code == IC_SWITCH:
            lb = OptLabelFwd(tmpi.ic_data.dft)
            lb.use_cnt += 1
        elif code == IC_ASM:
            tmpaot = tmpi.ic_data
            tmpie = tmpaot.next_ie
            while tmpie is not tmpaot.ie:
                if IET_REL_I0 <= tmpie.type <= IET_IMM_I64 and tmpie.str and \
                        tmpie.flags & IEF_GOTO_LABEL:
                    lb = COCGoToLabelFind(cc, tmpie.str)
                    if lb:
                        lb.use_cnt += 1   # Prevent deadcode elimination.
                tmpie = tmpie.next
        elif code in (IC_BR_NOT_EQU, IC_BR_EQU_EQU, IC_BR_ZERO, IC_BR_NOT_ZERO):
            fall = True
            if code in (IC_BR_NOT_EQU, IC_BR_EQU_EQU):
                if (tmpi1.ic_code == IC_IMM_I64 or tmpi1.ic_code == IC_IMM_F64) and not tmpi1.ic_data:
                    OptFree(tmpi1)
                    tmpi.arg1.copy_from(tmpi.arg2)
                    tmpi.arg2.type = MDF_NULL
                    if code == IC_BR_EQU_EQU:
                        code = tmpi.ic_code = IC_BR_ZERO
                    else:
                        code = tmpi.ic_code = IC_BR_NOT_ZERO
                    tmpi1 = tmpi2
                    tmpc1 = tmpc2
                elif (tmpi2.ic_code == IC_IMM_I64 or tmpi2.ic_code == IC_IMM_F64) and not tmpi2.ic_data:
                    OptFree(tmpi2)
                    tmpi.arg2.type = MDF_NULL
                    if code == IC_BR_EQU_EQU:
                        code = tmpi.ic_code = IC_BR_ZERO
                    else:
                        code = tmpi.ic_code = IC_BR_NOT_ZERO
                else:
                    fall = False
                    here1 = True
            if fall:
                # case IC_BR_ZERO: case IC_BR_NOT_ZERO:
                if tmpi1.ic_code == IC_IMM_I64 or tmpi1.ic_code == IC_IMM_F64:
                    if (code == IC_BR_ZERO) != bool(tmpi1.ic_data):
                        OptFree(tmpi1)
                        tmpi.arg1.type = MDF_NULL
                        tmpi.ic_code = IC_JMP
                        here1 = True
                    else:
                        OptFree(tmpi1)
                        tmpi = OptFree(tmpi)
                else:
                    here1 = True
        elif code == IC_BR_AND_ZERO or code == IC_BR_AND_NOT_ZERO:
            new = IC_BR_NOT_BT if code == IC_BR_AND_ZERO else IC_BR_BT
            done = False
            if tmpi1.ic_code == IC_IMM_I64:
                i = Bsr(tmpi1.ic_data)
                if 0 <= i == Bsf(tmpi1.ic_data):
                    tmpi1.ic_data = i
                    tmpi.ic_flags |= ICF_BY_VAL
                    tmpi.ic_code = new
                    done = True
            if not done and tmpi2.ic_code == IC_IMM_I64:
                i = Bsr(tmpi2.ic_data)
                if 0 <= i == Bsf(tmpi2.ic_data):
                    tmpi2.ic_data = i
                    tmpi.ic_flags |= ICF_SWAP | ICF_BY_VAL
                    tmpi.ic_code = new
            here1 = True
        elif code == IC_BR_MM_ZERO or code == IC_BR_MM_NOT_ZERO:
            _score_lea(mv, member_cnt, tmpi1)
            tmpi.arg1_type_pointed_to = CmpRawType(tmpc)
            here1 = True
        elif code in (IC_BR_LESS, IC_BR_GREATER_EQU, IC_BR_GREATER, IC_BR_LESS_EQU) or \
                IC_BR_EQU_EQU2 <= code <= IC_BR_LESS_EQU2 or \
                code in (IC_BR_CARRY, IC_BR_NOT_CARRY, IC_GET_LABEL, IC_BR_BT, IC_BR_BTS,
                         IC_BR_BTR, IC_BR_BTC, IC_BR_NOT_BT, IC_BR_NOT_BTS, IC_BR_NOT_BTR,
                         IC_BR_NOT_BTC, IC_JMP, IC_SUB_CALL):
            if code in (IC_BR_LESS, IC_BR_GREATER_EQU, IC_BR_GREATER, IC_BR_LESS_EQU):
                if tmpi.ic_flags & ICF_USE_F64:
                    CmpF2PushPop(tmpi, tmpi1, tmpi2)
            here1 = True
        elif code == IC_NOP2:
            ps.ptr += tmpi.ic_data
        elif code in _P3_NOTHING:
            pass
        else:
            PrintErr("Pass:%d Missing IC hndlr\n" % cc.pass_)
            LexExcept(cc, "Compiler Optimization Error at ")
        if here1:
            if tmpi.ic_flags & ICF_PUSH_CMP:
                lb = tmpi.ic_data
            else:
                lb = OptLabelFwd(tmpi.ic_data)
            lb.use_cnt += 1
        tmpi = tmpi_next

    # REGISTER VARIABLE ASSIGNMENT
    #
    # We just scored num occurrences of each [RBP] offset in the code to help
    # decide which variables should be assigned to register variables.  We
    # counted the times each offset was added to RBP as a plus LEA and we
    # subtract the times the offset is dereferenced.  If the address was
    # calculated more times than the offset was dereferenced, the variable's
    # address was passed or assigned and we cannot use a register.
    #
    # RAX,RBX,RCX,RDX,R8 are free to be clobbered by each intermediate code.
    # R9 is used for stack machine temporaries.  RSI,RDI,R10-R15 are used for
    # reg vars; R12 and R13 only as non-pointer register variables.
    fun = cc.htc.fun
    if fun:
        fun.used_reg_mask = (fun.used_reg_mask & ~(REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS)) | \
            used_reg_mask
        if not Bt(cc.opts, OPTf_NO_REG_VAR) and not (cc.flags & CCF_NO_REG_OPT):
            _QSort(mv, member_cnt, _mv_cmp)
            while member_cnt and not mv[member_cnt - 1].score:
                member_cnt -= 1
            j = 0
            for i in range(member_cnt):
                if not mv[i].lea_balance and mv[i].offset_start:   # addr operator cancels
                    mv[j].m = mv[i].m
                    mv[j].offset_start = mv[i].offset_start
                    mv[j].offset_end = mv[i].offset_end
                    j += 1
                else:
                    if mv[i].m.reg == REG_ALLOC:
                        _warn_reg(cc, "Can't reg var", mv[i].m)
            if j > 0:
                if j > cmp.num_reg_vars:
                    l_ = 0
                    i = 0
                    while i < j and l_ < cmp.num_non_ptr_vars:
                        tmpm = mv[i].m
                        tmpc = OptClassFwd(tmpm.member_class)
                        if not tmpc.ptr_stars_cnt and not tmpm.dim.next:
                            while l_ < cmp.num_non_ptr_vars and \
                                    Bts(fun, "used_reg_mask", cmp.non_ptr_vars_map[l_]):
                                l_ += 1
                            if l_ < cmp.num_non_ptr_vars:
                                tmpm.reg = cmp.non_ptr_vars_map[l_]
                                l_ += 1
                                reg_offsets[tmpm.reg].offset = mv[i].offset_start
                                reg_offsets[tmpm.reg].m = tmpm
                                mv[i].offset_start = 0   # flag as reg var
                                if tmpm.size < 8 and not _str_imatch(b"Bool", tmpm.member_class.str) and \
                                        tmpm.member_class.type & HTT_INTERNAL_TYPE:
                                    _warn_reg(cc, "Using 64-bit reg var.", tmpm)
                        i += 1
                l_ = 0
                i = 0
                while i < j and l_ < cmp.num_reg_vars:
                    tmpm = mv[i].m
                    # if not just flagged as reg var
                    if mv[i].offset_start and (not mv[i].m.dim.next or
                                               (tmpm.offset > 0 and StrCmp(tmpm.str, b"argv"))):
                        while l_ < cmp.num_reg_vars and \
                                Bts(fun, "used_reg_mask", cmp.to_reg_vars_map[l_]):
                            l_ += 1
                        if l_ < cmp.num_reg_vars:
                            tmpm.reg = cmp.to_reg_vars_map[l_]
                            l_ += 1
                            reg_offsets[tmpm.reg].offset = mv[i].offset_start
                            reg_offsets[tmpm.reg].m = tmpm
                            if tmpm.size < 8 and not _str_imatch(b"Bool", tmpm.member_class.str) and \
                                    tmpm.member_class.type & HTT_INTERNAL_TYPE:
                                _warn_reg(cc, "Using 64-bit reg var.", tmpm)
                    i += 1
    if ps.ptr > 2:
        PrintErr("Pass:%d Stk:%08X\n" % (cc.pass_, ps.ptr & 0xFFFFFFFF))
        LexExcept(cc, "Compiler Optimization Error at ")


_P3_NOTHING = frozenset([
    IC_SHL_CONST, IC_SHR_CONST, IC_ENTER, IC_ADD_RSP, IC_ADD_RSP1, IC_CALL,
    IC_CALL_INDIRECT, IC_CALL_INDIRECT2, IC_CALL_EXTERN, IC_CALL_IMPORT, IC_PUSH, IC_POP,
    IC_INVLPG, IC_CLFLUSH, IC_GET_RFLAGS, IC_CARRY, IC_RDTSC, IC_SET_RFLAGS, IC_GET_RBP,
    IC_SET_RBP, IC_GET_RSP, IC_GET_RAX, IC_SET_RSP, IC_SET_RAX, IC_ABS_ADDR, IC_HEAP_GLBL,
    IC_ADDR_IMPORT, IC_TYPE, IC_BT, IC_BTS, IC_BTR, IC_BTC, IC_LBTS, IC_LBTR, IC_LBTC,
    IC_BSF, IC_BSR, IC_SIGN_I64, IC_TOUPPER, IC_TO_I64, IC_TO_F64, IC_TO_BOOL, IC_ABS_I64,
    IC_MIN_I64, IC_MAX_I64, IC_MIN_U64, IC_MAX_U64, IC_MOD_U64, IC_SQR_I64, IC_SQR_U64,
    IC_SWAP_U8, IC_SWAP_U16, IC_SWAP_U32, IC_SWAP_I64, IC_QUE_INIT, IC_QUE_INS,
    IC_QUE_INS_REV, IC_QUE_REM, IC_IN_U32, IC_IN_U16, IC_IN_U8, IC_STRLEN, IC_OUT_U32,
    IC_OUT_U16, IC_OUT_U8, IC_STR_CONST, IC_FS, IC_GS, IC_MOV_FS, IC_MOV_GS, IC_RIP,
    IC_PUSH_CMP, IC_REG, IC_COM, IC_HOLYC_TYPECAST, IC_NOT, IC_UNARY_MINUS, IC_POWER,
    IC_SHL, IC_SHR, IC_MOD, IC_AND, IC_OR, IC_XOR, IC_EQU_EQU, IC_NOT_EQU, IC_AND_AND,
    IC_OR_OR, IC_XOR_XOR, IC_LEAVE, IC_RET, IC_ADDR, IC_END, IC_END_EXP, IC_CALL_END,
    IC_CALL_END2, IC_CALL_START, IC_PUSH_REGS, IC_POP_REGS, IC_LABEL,
])
