"""x86-64 final passes: port of src/Compiler/OptPass789A.TC.

OptPass789A(cc, reg_offsets, buf, _dbg) runs as pass 7, 8, 9 (repeated
while the code shrinks) and 10 (see COCCompile in prs_lib.py):

* cc.pass_==7 is the first time (float ops get linked, CmpNoteFloatOp),
* 8 and 9 size the code (jumps become short when they can),
* 10 is the final pass: `buf` is a prs_lib.CodeBuf and each intermediate
  code's machine code (ic_body) and the misc data (string constants, jump
  tables, F64 constants) are copied into buf.data.

Addresses: `rip` is the offset in this function's code; `rip2` is where it
runs: cc.aotc.rip+rip for AOT code, buf.addr+rip for JIT code (0+rip in the
sizing passes, when buf is NULL).

Returns the code size.  With `_dbg` (a Ref) it makes the CDbgInfo line table.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from back_fa import (CN_A1, CN_A2, CN_INST, CN_RES, SLASH_OP_INC, SLASH_OP_DEC,
                     SLASH_OP_NOT, SLASH_OP_NEG, SLASH_OP_MUL, SLASH_OP_IMUL,
                     SLASH_OP_FADD, SLASH_OP_FSUB, SLASH_OP_FMUL, SLASH_OP_FDIV,
                     _bufaddr)

# The kernel's sys_var_init_flag (CFG_VAR_INIT) of the system running the
# compiler.  The stage-1 build runs stock TempleOS with VarInit off.
sys_var_init_flag = 0

_NEXT = 1        # goto op789A_next
_SKIP_COPY = 2   # goto op789A_skip_copy


# ------------------------------------------------------------ IC handlers
# Each handler is one `case` of the big switch in OptPass789A.  `g` is the
# per-call state (cc, buf, rip, rip2, aotc, reg_offsets).  Handlers in the
# start:/end: group from IC_ABS_ADDR to IC_CALL_IMPORT are wrapped so the
# group's end code runs after them.

class _State:
    __slots__ = ("cc", "buf", "rip", "rip2", "aotc", "reg_offsets", "aot")


def _res_from_rax(tmpi, g):
    """The inner group's end: code: move RAX to the result."""
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, g.rip2)


def _h_abs_addr(tmpi, g):
    cc = g.cc
    ICU16(tmpi, 0xB848)
    ICU64(tmpi, U64(ptr_int(tmpi.ic_data)))
    if g.buf and cc.flags & CCF_AOT_COMPILE and not (cc.flags & (CCF_NO_ABSS | CCF_ASM_EXPRESSIONS)):
        tmpa = CAOTAbsAddr()
        tmpa.next = g.aotc.abss
        tmpa.type = AAT_ADD_U64
        g.aotc.abss = tmpa
        tmpa.rip = g.rip2 + tmpi.ic_cnt - 8


def _h_heap_glbl(tmpi, g):
    cc = g.cc
    ICU16(tmpi, 0xB848)
    ICU64(tmpi, 0)
    tmphg = tmpi.ic_data
    # TODO:is this necessary--flags?
    if g.buf and cc.flags & CCF_AOT_COMPILE and not (cc.flags & (CCF_NO_ABSS | CCF_ASM_EXPRESSIONS)):
        tmphgr = CAOTHeapGlblRef()
        tmphgr.next = tmphg.references
        tmphg.references = tmphgr
        tmphgr.rip = g.rip2 + tmpi.ic_cnt - 8


def _h_addr_import(tmpi, g):
    cc = g.cc
    ICU8(tmpi, 0xB8)
    ICU32(tmpi, 0)
    if g.buf and not (cc.flags & CCF_NO_ABSS):
        tmpg = tmpi.ic_data
        tmpie = CAOTImportExport()
        tmpie.type = IET_IMM_U32
        tmpie.rip = g.rip2 + tmpi.ic_cnt - 4
        tmpie.next = tmpg.ie_lst
        tmpg.ie_lst = tmpie
    ICU24(tmpi, 0xC06348)


def _h_rip(tmpi, g):
    cc = g.cc
    ICU16(tmpi, 0xB848)
    ICU64(tmpi, U64(g.rip2 + tmpi.ic_cnt - 2))
    if cc.flags & CCF_AOT_COMPILE and g.buf and not (cc.flags & CCF_NO_ABSS):
        tmpa = CAOTAbsAddr()
        tmpa.next = g.aotc.abss
        tmpa.type = AAT_ADD_U64
        g.aotc.abss = tmpa
        tmpa.rip = g.rip2 + tmpi.ic_cnt - 8


def _br_flag(code):
    return lambda tmpi, g: ICFlagBranch(tmpi, g.rip, code, g.buf)


def _br_test(code):
    return lambda tmpi, g: ICTestAndBranch(tmpi, g.rip, code, g.buf, g.rip2)


def _br_mm(code):
    def h(tmpi, g):
        ICPreIncDec(tmpi, SLASH_OP_DEC, g.rip2)
        ICFlagBranch(tmpi, g.rip, code, g.buf)
    return h


def _br_cmp(is2, a, b, c, d):
    return lambda tmpi, g: ICCmpAndBranch(tmpi, is2, g.rip, a, b, c, d, g.buf, g.rip2)


def _br_cmp_f(fa, fb, a, b, c, d):
    """IC_BR_LESS & co: F64 or integer compare-and-branch."""
    def h(tmpi, g):
        if tmpi.ic_flags & ICF_USE_F64:
            ICFCmpAndBranch(g.cc, tmpi, g.rip, fa, fb, g.buf, g.rip2)
        else:
            ICCmpAndBranch(tmpi, False, g.rip, a, b, c, d, g.buf, g.rip2)
    return h


def _br_bit(op, op_imm, jcc):
    return lambda tmpi, g: ICBrBitOps(tmpi, g.rip, op, op_imm, jcc, g.buf, g.rip2)


def _br_and(code):
    return lambda tmpi, g: ICAndBranch(tmpi, g.rip, code, g.buf, g.rip2)


def _h_sub_call(tmpi, g):
    lb = OptLabelFwd(tmpi.ic_data)
    ICU8(tmpi, 0xE8)
    ICU32(tmpi, U32(lb.addr - (g.rip + 5)))


def _h_jmp(tmpi, g):
    rip = g.rip
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = bool(tmpi.ic_flags & ICF_SHORT_JMP)
    if not g.buf and lb.addr != INVALID_PTR and I8_MIN + 5 < lb.addr - rip < I8_MAX - 5:
        short_jmp = True
    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if g.buf or i:
            ICU16(tmpi, U16((i << 8) + 0xEB))
        else:
            tmpi.ic_code = IC_NOP1
    else:
        i = lb.addr - (rip + 5)
        ICU8(tmpi, 0xE9)
        ICU32(tmpi, U32(i))


def _h_label(tmpi, g):
    lb = tmpi.ic_data
    lb.addr = g.rip
    if lb.flags & CMF_POP_CMP:
        ICAddRSP(tmpi, -8, False)
        ICAddRSP(tmpi, 8, False)
    if lb.type == CMT_ASM_LABEL:
        lb.addr += lb.rip


def _h_str_const(tmpi, g):
    cc = g.cc
    lb = tmpi.ic_data
    if cc.flags & CCF_AOT_COMPILE:
        i = I64(lb.addr + g.aotc.rip)
    else:
        i = I64(lb.addr + _bufaddr(g.buf))
    ICLea(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_RIP_DISP32 + RT_PTR, 0, i, cc, g.buf, g.rip2)


def _h_asm(tmpi, g):
    cc = g.cc
    buf = g.buf
    tmpaot = tmpi.ic_data
    tmpi.ic_cnt += tmpaot.aot_U8s
    if buf:
        src = tmpaot.buf
        if src is not None and tmpaot.aot_U8s:
            data = src.data if hasattr(src, "data") else src
            buf.data[g.rip:g.rip + tmpaot.aot_U8s] = bytes(data[:tmpaot.aot_U8s])
        # Free(tmpaot->buf); tmpaot->buf=buf: the CAOT now points into the
        # function's code buffer (a CodeBuf); CmpFixUp*Asm patch it there.
        tmpaot.buf = buf
        tmpaot.rip = g.rip
        tmpaot.rip2 = g.rip2
        if cc.flags & CCF_AOT_COMPILE:
            CmpFixUpAOTAsm(cc, tmpaot)
        else:
            CmpFixUpJITAsm(cc, tmpaot)
        return _SKIP_COPY
    return None


def _h_call(tmpi, g):
    cc = g.cc
    d = ptr_int(tmpi.ic_data)
    i = d - (g.rip2 + 5)
    if not (I32_MIN <= i <= I32_MAX) and not (cc.flags & CCF_AOT_COMPILE):
        ICU16(tmpi, 0xBB48)
        ICU64(tmpi, U64(d))
        ICU16(tmpi, 0xD3FF)
    else:
        ICU8(tmpi, 0xE8)
        ICU32(tmpi, U32(i))


def _h_call_extern(tmpi, g):
    """Only for static modules."""
    ICU8(tmpi, 0xE8)
    ICU32(tmpi, 0)
    if g.buf:
        tmpf = tmpi.ic_data
        tmpeu = CExternUsage()
        tmpeu.next = tmpf.ext_lst
        tmpf.ext_lst = tmpeu
        tmpeu.rip = g.rip2 + 1


def _h_call_indirect2(tmpi, g):
    cc = g.cc
    i = 0
    ICU16(tmpi, 0xBB48)
    if cc.flags & CCF_AOT_COMPILE:
        i = g.rip2 + tmpi.ic_cnt
    ICU64(tmpi, U64(ptr_int(tmpi.ic_data)))
    ICU16(tmpi, 0x13FF)
    if g.buf and cc.flags & CCF_AOT_COMPILE and not (cc.flags & CCF_NO_ABSS):
        tmpa = CAOTAbsAddr()
        tmpa.next = g.aotc.abss
        tmpa.type = AAT_ADD_U64
        g.aotc.abss = tmpa
        tmpa.rip = i


def _h_call_import(tmpi, g):
    if GetOption(OPTf_USE_IMM64):
        ICU16(tmpi, 0xBB48)
        ICU64(tmpi, 0)
        if g.buf:
            tmpf = tmpi.ic_data
            tmpie = CAOTImportExport()
            tmpie.type = IET_IMM_I64
            tmpie.rip = g.rip2 + tmpi.ic_cnt - 8
            tmpie.next = tmpf.ie_lst
            tmpf.ie_lst = tmpie
        ICU16(tmpi, 0xD3FF)
    else:
        ICU8(tmpi, 0xE8)
        ICU32(tmpi, 0)
        if g.buf:
            tmpf = tmpi.ic_data
            tmpie = CAOTImportExport()
            tmpie.type = IET_REL_I32
            tmpie.rip = g.rip2 + tmpi.ic_cnt - 4
            tmpie.next = tmpf.ie_lst
            tmpf.ie_lst = tmpie


def _h_leave(tmpi, g):
    cc = g.cc
    fun = cc.htc.fun
    if fun:
        if Bt(fun.flags, Ff_INTERRUPT):
            ICPopRegs(tmpi, REGG_CLOBBERED | fun.used_reg_mask &
                      (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS | REGG_STK_TMP))
        else:
            ICPopRegs(tmpi, fun.used_reg_mask & (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS))
    if tmpi.ic_data <= I16_MAX:
        if tmpi.ic_data:
            ICU8(tmpi, 0xC9)   # LEAVE
        else:
            ICU8(tmpi, 0x5D)   # POP RBP
    else:
        ICAddRSP(tmpi, tmpi.ic_data)
        ICU8(tmpi, 0x5D)   # POP RBP
    if fun and Bt(fun.flags, Ff_INTERRUPT):
        if Bt(fun.flags, Ff_HASERRCODE):
            ICAddRSP(tmpi, 8)
        ICU16(tmpi, 0xCF48)
    elif fun and fun.arg_cnt and (Bt(fun.flags, Ff_RET1) or Bt(fun.flags, Ff_ARGPOP)) and \
            not Bt(fun.flags, Ff_NOARGPOP):
        ICU8(tmpi, 0xC2)
        ICU16(tmpi, U16(fun.arg_cnt << 3))
    else:
        ICU8(tmpi, 0xC3)


def _h_ret(tmpi, g):
    ICU8(tmpi, 0xC3)


def _h_fs(tmpi, g):
    ICZero(tmpi, REG_RAX)
    ICU32(tmpi, 0x8B4864)


def _h_gs(tmpi, g):
    ICZero(tmpi, REG_RAX)
    ICU32(tmpi, 0x8B4865)


def _h_mov_fs(tmpi, g):
    ICZero(tmpi, REG_RAX)
    ICU8(tmpi, 0x64)
    # It's ugly to use ic_class here
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_DISP + CmpRawType(tmpi.ic_class), REG_RAX, tmpi.ic_data, g.rip2)


def _h_mov_gs(tmpi, g):
    ICZero(tmpi, REG_RAX)
    ICU8(tmpi, 0x65)
    # It's ugly to use ic_class here
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_DISP + CmpRawType(tmpi.ic_class), REG_RAX, tmpi.ic_data, g.rip2)


def _mov_res_arg1(tmpi, g):
    """IC_HOLYC_TYPECAST, IC_ADDR, IC_MOV."""
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)


def _h_unary_minus(tmpi, g):
    if (tmpi.res.type & 0xFF) == RT_F64:
        ICFUnaryMinus(g.cc, tmpi, g.buf, g.rip2)
    else:
        ICUnaries(tmpi, SLASH_OP_NEG, g.rip2)


def _int_or_f(int_fn, int_op, f_fn, f_op):
    """`if (tmpi->ic_flags&ICF_USE_INT) int_fn(tmpi,int_op,rip2) else
    f_fn(cc,tmpi,f_op,rip2)` (the IC__PP/IC_PP_ family)."""
    def h(tmpi, g):
        if tmpi.ic_flags & ICF_USE_INT:
            int_fn(tmpi, int_op, g.rip2)
        else:
            f_fn(g.cc, tmpi, f_op, g.rip2)
    return h


def _h_lea(tmpi, g):
    ICLea(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.cc, g.buf, g.rip2)


def _shift(op_u, op_s):
    def h(tmpi, g):
        ICShift(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, op_u, op_s, g.rip2)
    return h


def _shift_const(op_u, op_s):
    def h(tmpi, g):
        ICShift(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                MDF_IMM + RT_I64, 0, tmpi.ic_data, op_u, op_s, g.rip2)
    return h


def _h_mul(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICMul(tmpi, g.rip2)
    else:
        ICFMul(g.cc, tmpi, g.buf, g.rip2)


def _h_div(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICDiv(tmpi, g.rip2)
    else:
        ICFDiv(g.cc, tmpi, g.buf, g.rip2)


def _h_mod(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICMod(tmpi, g.rip2)
    else:
        ICFMod(g.cc, tmpi, g.rip2)


def _add_ect(op):
    def h(tmpi, g):
        ICAddEct(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                 tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                 tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, op, g.rip2)
    return h


def _h_add(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICAddEct(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                 tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                 tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, 0x03, g.rip2)
    else:
        ICFAdd(g.cc, tmpi, g.buf, g.rip2)


def _h_sub(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICSub(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, g.rip2)
    else:
        ICFSub(g.cc, tmpi, g.buf, g.rip2)


def _cmp(us, s, tpl):
    """IC_LESS & co: integer ICCmp or F64 ICFCmp template.  tpl None means
    EQU_EQU/NOT_EQU: ICFCmpEqu for F64."""
    def h(tmpi, g):
        if tpl is None:
            if tmpi.ic_flags & ICF_USE_F64 and not (tmpi.ic_flags & ICF_USE_INT):
                ICFCmpEqu(tmpi, us == 0x74, g.rip2)
            else:
                ICCmp(tmpi, us, s, g.rip2)
        elif tmpi.ic_flags & ICF_USE_INT:
            ICCmp(tmpi, us, s, g.rip2)
        else:
            ICFCmp(g.cc, tmpi, tpl, g.rip2)
    return h


def _shift_equ(op_u, op_s):
    def h(tmpi, g):
        ICShiftEqu(tmpi, tmpi.arg1_type_pointed_to,
                   tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                   tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                   tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, op_u, op_s, g.rip2)
    return h


def _h_mul_equ(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICMulEqu(tmpi, g.rip2)
    else:
        ICFOpEqu(g.cc, tmpi, SLASH_OP_FMUL, g.buf, g.rip2)


def _h_div_equ(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICDivEqu(tmpi, False, g.rip2)
    else:
        ICFOpEqu(g.cc, tmpi, SLASH_OP_FDIV, g.buf, g.rip2)


def _h_mod_equ(tmpi, g):
    if tmpi.ic_flags & ICF_USE_INT:
        ICDivEqu(tmpi, True, g.rip2)
    else:
        ICFModEqu(g.cc, tmpi, g.rip2)


def _add_sub_equ(op, fop):
    def h(tmpi, g):
        if tmpi.ic_flags & ICF_USE_INT:
            ICAddSubEctEqu(tmpi, tmpi.arg1_type_pointed_to,
                           tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                           tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                           tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, op, g.rip2)
        else:
            ICFOpEqu(g.cc, tmpi, fop, g.buf, g.rip2)
    return h


def _add_sub_const(op):
    def h(tmpi, g):
        ICAddSubEctImm(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                       tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, tmpi.ic_data, op, g.rip2)
    return h


def _h_enter(tmpi, g):
    cc = g.cc
    ICU32(tmpi, 0xEC8B4855)
    if tmpi.ic_data:
        ICAddRSP(tmpi, -tmpi.ic_data, False)
    fun = cc.htc.fun
    if fun:
        if Bt(fun.flags, Ff_INTERRUPT):
            ICPushRegs(tmpi, REGG_CLOBBERED | fun.used_reg_mask &
                       (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS | REGG_STK_TMP))
        else:
            # TerryC: `if (sys_var_init_flag && i) ICLocalVarInit(tmpi);`
            # with OptPass789A's local i (left over); the flag is off.
            if sys_var_init_flag:
                ICLocalVarInit(tmpi)
            ICPushRegs(tmpi, fun.used_reg_mask & (REGG_LOCAL_VARS | REGG_LOCAL_NON_PTR_VARS))
        for i in range(REG_REGS_NUM):
            # reg_offsets[i]>0 compares the struct's first member, offset.
            ro = g.reg_offsets[i]
            if ro.offset > 0 and ro.offset != I64_MAX:
                tmpc = OptClassFwd(ro.m.member_class)
                ICMov(tmpi, MDF_REG + RT_I64, i, 0, MDF_DISP + tmpc.raw_type,
                      REG_RBP, ro.offset, g.rip2)


def _h_add_rsp(tmpi, g):
    ICAddRSP(tmpi, tmpi.ic_data)


def _h_call_indirect(tmpi, g):
    if I8_MIN <= tmpi.ic_data <= I8_MAX:
        ICU24(tmpi, 0x2454FF)   # CALL disp[RSP]
        ICU8(tmpi, U8(tmpi.ic_data))
    else:
        ICU24(tmpi, 0x2494FF)   # CALL disp[RSP]
        ICU32(tmpi, U32(tmpi.ic_data))


def _h_push(tmpi, g):
    ICPush(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)


def _h_pop(tmpi, g):
    ICU8(tmpi, 0x58)


def _rax_arg1_then(*codes):
    """MOV RAX,arg1 then fixed bytes (INVLPG, CLFLUSH, BSF, BSR, ABS_I64)."""
    def h(tmpi, g):
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        for fn, v in codes:
            fn(tmpi, v)
    return h


def _h_get_rflags(tmpi, g):
    ICU8(tmpi, 0x9C)
    ICPop(tmpi, MDF_REG + RT_I64, REG_RAX, 0, g.rip2)


def _h_carry(tmpi, g):
    ICU24(tmpi, 0xC0920F)   # SETC AL
    ICU24(tmpi, 0x01E083)   # AND EAX,1


def _h_rdtsc(tmpi, g):
    ICCopyTemplate(g.cc, tmpi, CMP_TEMPLATE_RDTSC, True, False, False, CN_INST)


def _h_set_rflags(tmpi, g):
    ICPush(tmpi, tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
    ICU8(tmpi, 0x9D)


def _h_get_rbp(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_REG + RT_I64, REG_RBP, 0, g.rip2)


def _h_set_rbp(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RBP, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)


def _h_get_rsp(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_REG + RT_I64, REG_RSP, 0, g.rip2)


def _h_set_rsp(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RSP, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)


def _h_rax_arg1(tmpi, g):
    """IC_RETURN_VAL, IC_SET_RAX."""
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)


def _h_nothing(tmpi, g):
    """IC_RETURN_VAL2, IC_GET_RAX, IC_PUSH_CMP, IC_CALL_END2, IC_END,
    IC_ADD_RSP1."""
    pass


def _bit_ops(op, op_imm):
    def h(tmpi, g):
        ICBitOps(tmpi, tmpi.arg1, tmpi.arg2, tmpi.next, op, op_imm, g.rip2)
    return h


def _h_sign_i64(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
    ICCopyTemplate(g.cc, tmpi, CMP_TEMPLATE_SIGN_I64, True, False, False, CN_INST)


def _cc_fn(fn):
    """ICToI64(cc,tmpi,rip2) and friends."""
    return lambda tmpi, g: fn(g.cc, tmpi, g.rip2)


def _t_fn(fn):
    """ICNot(tmpi,rip2) and friends.  `fn` is a name looked up at call
    time (the integer back end is in another module)."""
    return lambda tmpi, g: globals()[fn](tmpi, g.rip2)


def _f_template(op):
    return lambda tmpi, g: ICFTemplateFun(g.cc, tmpi, op, g.rip2)


def _h_strlen(tmpi, g):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
    ICCopyTemplate(g.cc, tmpi, CMP_TEMPLATE_STRLEN, True, False, False, CN_INST)


def _h_in_u32(tmpi, g):
    if tmpi.arg1.type & MDF_IMM:
        ICU16(tmpi, 0xC033)
        if tmpi.arg1.disp <= U8_MAX:
            ICU16(tmpi, U16(0xE5 + (tmpi.arg1.disp << 8)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg1.disp << 16)))
            ICU8(tmpi, 0xED)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU16(tmpi, 0xC033)
        ICU8(tmpi, 0xED)


def _h_in_u16(tmpi, g):
    if tmpi.arg1.type & MDF_IMM:
        ICU16(tmpi, 0xC033)
        if tmpi.arg1.disp <= U8_MAX:
            ICU24(tmpi, U32(0xE500 + OC_OP_SIZE_PREFIX + (tmpi.arg1.disp << 16)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg1.disp << 16)))
            ICU16(tmpi, 0xED00 + OC_OP_SIZE_PREFIX)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU16(tmpi, 0xC033)
        ICU16(tmpi, 0xED00 + OC_OP_SIZE_PREFIX)


def _h_in_u8(tmpi, g):
    if tmpi.arg1.type & MDF_IMM:
        ICU16(tmpi, 0xC033)
        if tmpi.arg1.disp <= U8_MAX:
            ICU16(tmpi, U16(0xE4 + (tmpi.arg1.disp << 8)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg1.disp << 16)))
            ICU8(tmpi, 0xEC)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU16(tmpi, 0xC033)
        ICU8(tmpi, 0xEC)


def _h_out_u32(tmpi, g):
    if tmpi.arg2.type & MDF_IMM:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        if tmpi.arg2.disp <= U8_MAX:
            ICU16(tmpi, U16(0xE7 + (tmpi.arg2.disp << 8)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg2.disp << 16)))
            ICU8(tmpi, 0xEF)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, g.rip2)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU8(tmpi, 0xEF)


def _h_out_u16(tmpi, g):
    if tmpi.arg2.type & MDF_IMM:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        if tmpi.arg2.disp <= U8_MAX:
            ICU24(tmpi, U32(0xE700 + OC_OP_SIZE_PREFIX + (tmpi.arg2.disp << 16)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg2.disp << 16)))
            ICU16(tmpi, 0xEF00 + OC_OP_SIZE_PREFIX)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, g.rip2)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU16(tmpi, 0xEF00 + OC_OP_SIZE_PREFIX)


def _h_out_u8(tmpi, g):
    if tmpi.arg2.type & MDF_IMM:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        if tmpi.arg2.disp <= U8_MAX:
            ICU16(tmpi, U16(0xE6 + (tmpi.arg2.disp << 8)))
        else:
            ICU32(tmpi, U32(0xBA00 + OC_OP_SIZE_PREFIX + (tmpi.arg2.disp << 16)))
            ICU8(tmpi, 0xEE)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, g.rip2)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, g.rip2)
        ICU8(tmpi, 0xEE)


def _h_switch(nobound):
    return lambda tmpi, g: ICSwitch(tmpi, g.rip, nobound, g.cc, g.buf, g.rip2)


def _h_nop(tmpi, g):
    OptFree(tmpi)
    return _NEXT


def _h_push_regs(tmpi, g):
    """IC_CALL_START, IC_PUSH_REGS."""
    ICPushRegs(tmpi, tmpi.ic_data)


def _h_call_end(tmpi, g):
    ICPopRegs(tmpi, tmpi.ic_data)
    if tmpi.res.type >> 8:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, REG_RAX, 0, g.rip2)


def _h_pop_regs(tmpi, g):
    ICPopRegs(tmpi, tmpi.ic_data)


def _u(fn_name, v):
    """(emitter, value) pair for _rax_arg1_then; emitter looked up late."""
    return (lambda tmpi, x: globals()[fn_name](tmpi, x), v)


def _inner_group(h):
    """start: start: ... end: ICMov(res,RAX) end: clear ICF_CODE_FINAL."""
    def w(tmpi, g):
        h(tmpi, g)
        _res_from_rax(tmpi, g)
        tmpi.ic_flags &= ~ICF_CODE_FINAL
    return w


def _outer_group(h):
    """The outer start:/end: group: `tmpi->ic_flags&=~ICF_CODE_FINAL` after
    the case code (also after `break` in a case, which jumps to end:)."""
    def w(tmpi, g):
        r = h(tmpi, g)
        if r is not None:
            return r
        tmpi.ic_flags &= ~ICF_CODE_FINAL
    return w


_HANDLERS = None


def _build_handlers():
    H = {}
    for c, h in ((IC_ABS_ADDR, _h_abs_addr), (IC_HEAP_GLBL, _h_heap_glbl),
                 (IC_ADDR_IMPORT, _h_addr_import), (IC_RIP, _h_rip)):
        H[c] = _inner_group(h)
    outer = {
        IC_BR_CARRY: _br_flag(0x72820F),
        IC_BR_NOT_CARRY: _br_flag(0x73830F),
        IC_BR_ZERO: _br_test(0x74840F),
        IC_BR_NOT_ZERO: _br_test(0x75850F),
        IC_BR_MM_ZERO: _br_mm(0x74840F),
        IC_BR_MM_NOT_ZERO: _br_mm(0x75850F),
        IC_BR_EQU_EQU: _br_cmp(False, 0x74840F, 0x74840F, 0x74840F, 0x74840F),
        IC_BR_EQU_EQU2: _br_cmp(True, 0x74840F, 0x74840F, 0x74840F, 0x74840F),
        IC_BR_NOT_EQU: _br_cmp(False, 0x75850F, 0x75850F, 0x75850F, 0x75850F),
        IC_BR_NOT_EQU2: _br_cmp(True, 0x75850F, 0x75850F, 0x75850F, 0x75850F),
        IC_BR_LESS: _br_cmp_f(0x72820F, 0x77870F, 0x72820F, 0x7C8C0F, 0x77870F, 0x7F8F0F),
        IC_BR_LESS2: _br_cmp(True, 0x72820F, 0x7C8C0F, 0x77870F, 0x7F8F0F),
        IC_BR_GREATER_EQU: _br_cmp_f(0x73830F, 0x76860F, 0x73830F, 0x7D8D0F, 0x76860F, 0x7E8E0F),
        IC_BR_GREATER_EQU2: _br_cmp(True, 0x73830F, 0x7D8D0F, 0x76860F, 0x7E8E0F),
        IC_BR_GREATER: _br_cmp_f(0x77870F, 0x72820F, 0x77870F, 0x7F8F0F, 0x72820F, 0x7C8C0F),
        IC_BR_GREATER2: _br_cmp(True, 0x77870F, 0x7F8F0F, 0x72820F, 0x7C8C0F),
        IC_BR_LESS_EQU: _br_cmp_f(0x76860F, 0x73830F, 0x76860F, 0x7E8E0F, 0x73830F, 0x7D8D0F),
        IC_BR_LESS_EQU2: _br_cmp(True, 0x76860F, 0x7E8E0F, 0x73830F, 0x7D8D0F),
        IC_BR_BT: _br_bit(0xA30F, 0x20BA0F, 0x72820F),
        IC_BR_BTS: _br_bit(0xAB0F, 0x28BA0F, 0x72820F),
        IC_BR_BTR: _br_bit(0xB30F, 0x30BA0F, 0x72820F),
        IC_BR_BTC: _br_bit(0xBB0F, 0x38BA0F, 0x72820F),
        IC_BR_NOT_BT: _br_bit(0xA30F, 0x20BA0F, 0x73830F),
        IC_BR_NOT_BTS: _br_bit(0xAB0F, 0x28BA0F, 0x73830F),
        IC_BR_NOT_BTR: _br_bit(0xB30F, 0x30BA0F, 0x73830F),
        IC_BR_NOT_BTC: _br_bit(0xBB0F, 0x38BA0F, 0x73830F),
        IC_BR_AND_ZERO: _br_and(0x74840F),
        IC_BR_AND_NOT_ZERO: _br_and(0x75850F),
        IC_SUB_CALL: _h_sub_call,
        IC_JMP: _h_jmp,
        IC_LABEL: _h_label,
        IC_STR_CONST: _h_str_const,
        IC_GET_LABEL: _h_str_const,
        IC_ASM: _h_asm,
        IC_CALL: _h_call,
        IC_CALL_EXTERN: _h_call_extern,
        IC_CALL_INDIRECT2: _h_call_indirect2,
        IC_CALL_IMPORT: _h_call_import,
    }
    for c, h in outer.items():
        H[c] = _outer_group(h)
    SHL = (0xE0D1E0D3E0C1, 0xE0D1E0D3E0C1)
    SHR = (0xE8D1E8D3E8C1, 0xF8D1F8D3F8C1)
    H.update({
        IC_LEAVE: _h_leave,
        IC_RET: _h_ret,
        IC_FS: _h_fs,
        IC_GS: _h_gs,
        IC_MOV_FS: _h_mov_fs,
        IC_MOV_GS: _h_mov_gs,
        IC_HOLYC_TYPECAST: _mov_res_arg1,
        IC_COM: lambda tmpi, g: ICUnaries(tmpi, SLASH_OP_NOT, g.rip2),
        IC_NOT: _t_fn("ICNot"),
        IC_UNARY_MINUS: _h_unary_minus,
        IC_ADDR: _mov_res_arg1,
        IC_MOV: _mov_res_arg1,
        IC_DEREF: _t_fn("ICDeref"),
        IC_DEREF_PP: lambda tmpi, g: ICDerefPostIncDec(tmpi, SLASH_OP_INC, g.rip2),
        IC_DEREF_MM: lambda tmpi, g: ICDerefPostIncDec(tmpi, SLASH_OP_DEC, g.rip2),
        IC__PP: lambda tmpi, g: (ICPostIncDec(tmpi, SLASH_OP_INC, g.rip2) if tmpi.ic_flags & ICF_USE_INT
                                 else ICFPostIncDec(g.cc, tmpi, CMP_TEMPLATE_INC, g.rip2)),
        IC__MM: lambda tmpi, g: (ICPostIncDec(tmpi, SLASH_OP_DEC, g.rip2) if tmpi.ic_flags & ICF_USE_INT
                                 else ICFPostIncDec(g.cc, tmpi, CMP_TEMPLATE_DEC, g.rip2)),
        IC_PP_: lambda tmpi, g: (ICPreIncDec(tmpi, SLASH_OP_INC, g.rip2) if tmpi.ic_flags & ICF_USE_INT
                                 else ICFPreIncDec(g.cc, tmpi, CMP_TEMPLATE_INC, g.rip2)),
        IC_MM_: lambda tmpi, g: (ICPreIncDec(tmpi, SLASH_OP_DEC, g.rip2) if tmpi.ic_flags & ICF_USE_INT
                                 else ICFPreIncDec(g.cc, tmpi, CMP_TEMPLATE_DEC, g.rip2)),
        IC_LEA: _h_lea,
        IC_POWER: lambda tmpi, g: ICFPow(g.cc, tmpi, g.buf, g.rip2),
        IC_SHL: _shift(*SHL),
        IC_SHR: _shift(*SHR),
        IC_MUL: _h_mul,
        IC_DIV: _h_div,
        IC_MOD: _h_mod,
        IC_AND: _add_ect(0x23),
        IC_OR: _add_ect(0x0B),
        IC_XOR: _add_ect(0x33),
        IC_ADD: _h_add,
        IC_SUB: _h_sub,
        IC_EQU_EQU: _cmp(0x75, 0x75, None),
        IC_NOT_EQU: _cmp(0x74, 0x74, None),
        IC_LESS: _cmp(0x73, 0x7D, CMP_TEMPLATE_LESS),
        IC_GREATER_EQU: _cmp(0x72, 0x7C, CMP_TEMPLATE_GREATER_EQU),
        IC_GREATER: _cmp(0x76, 0x7E, CMP_TEMPLATE_GREATER),
        IC_LESS_EQU: _cmp(0x77, 0x7F, CMP_TEMPLATE_LESS_EQU),
        IC_AND_AND: _t_fn("ICAndAnd"),
        IC_OR_OR: _t_fn("ICOrOr"),
        IC_XOR_XOR: _t_fn("ICXorXor"),
        IC_ASSIGN: _t_fn("ICAssign"),
        IC_ASSIGN_PP: lambda tmpi, g: ICAssignPostIncDec(tmpi, SLASH_OP_INC, g.rip2),
        IC_ASSIGN_MM: lambda tmpi, g: ICAssignPostIncDec(tmpi, SLASH_OP_DEC, g.rip2),
        IC_SHL_EQU: _shift_equ(*SHL),
        IC_SHR_EQU: _shift_equ(*SHR),
        IC_MUL_EQU: _h_mul_equ,
        IC_DIV_EQU: _h_div_equ,
        IC_MOD_EQU: _h_mod_equ,
        IC_AND_EQU: _t_fn("ICAndEqu"),
        IC_OR_EQU: _t_fn("ICOrEqu"),
        IC_XOR_EQU: _t_fn("ICXorEqu"),
        IC_ADD_EQU: _add_sub_equ(0x010000000003, SLASH_OP_FADD),
        IC_SUB_EQU: _add_sub_equ(0x29000000052B, SLASH_OP_FSUB),
        IC_SHL_CONST: _shift_const(*SHL),
        IC_SHR_CONST: _shift_const(*SHR),
        IC_ADD_CONST: _add_sub_const(0x0003),
        IC_SUB_CONST: _add_sub_const(0x052B),
        IC_ENTER: _h_enter,
        IC_ADD_RSP: _h_add_rsp,
        IC_CALL_INDIRECT: _h_call_indirect,
        IC_PUSH: _h_push,
        IC_POP: _h_pop,
        IC_INVLPG: _rax_arg1_then(_u("ICU24", 0x38010F)),
        IC_CLFLUSH: _rax_arg1_then(_u("ICU24", 0x38AE0F)),
        IC_GET_RFLAGS: _h_get_rflags,
        IC_CARRY: _h_carry,
        IC_RDTSC: _h_rdtsc,
        IC_SET_RFLAGS: _h_set_rflags,
        IC_GET_RBP: _h_get_rbp,
        IC_SET_RBP: _h_set_rbp,
        IC_GET_RSP: _h_get_rsp,
        IC_SET_RSP: _h_set_rsp,
        IC_RETURN_VAL: _h_rax_arg1,
        IC_SET_RAX: _h_rax_arg1,
        IC_RETURN_VAL2: _h_nothing,
        IC_GET_RAX: _h_nothing,
        IC_BT: _bit_ops(0xA30F, 0x20BA0F),
        IC_BTS: _bit_ops(0xAB0F, 0x28BA0F),
        IC_LBTS: _bit_ops(0xAB0F, 0x28BA0F),
        IC_BTR: _bit_ops(0xB30F, 0x30BA0F),
        IC_LBTR: _bit_ops(0xB30F, 0x30BA0F),
        IC_BTC: _bit_ops(0xBB0F, 0x38BA0F),
        IC_LBTC: _bit_ops(0xBB0F, 0x38BA0F),
        IC_BSF: _rax_arg1_then(_u("ICU32", 0xC0BC0F48), _u("ICU16", 0x0375), _u("ICU24", 0xD0F748)),
        IC_BSR: _rax_arg1_then(_u("ICU32", 0xC0BD0F48), _u("ICU16", 0x0375), _u("ICU24", 0xD0F748)),
        IC_SIGN_I64: _h_sign_i64,
        IC_TOUPPER: _t_fn("ICToUpper"),
        IC_TO_I64: _cc_fn(lambda cc, tmpi, rip2: ICToI64(cc, tmpi, rip2)),
        IC_TO_F64: _cc_fn(lambda cc, tmpi, rip2: ICToF64(cc, tmpi, rip2)),
        IC_TO_BOOL: _cc_fn(lambda cc, tmpi, rip2: ICToBool(cc, tmpi, rip2)),
        IC_SQR: _f_template(CMP_TEMPLATE_SQR),
        IC_ABS: _f_template(CMP_TEMPLATE_ABS),
        IC_SQRT: _f_template(CMP_TEMPLATE_SQRT),
        IC_SIN: _f_template(CMP_TEMPLATE_SIN),
        IC_COS: _f_template(CMP_TEMPLATE_COS),
        IC_TAN: _f_template(CMP_TEMPLATE_TAN),
        IC_ATAN: _f_template(CMP_TEMPLATE_ATAN),
        IC_ABS_I64: _rax_arg1_then(_u("ICU24", 0xC08548), _u("ICU16", 0x0379), _u("ICU24", 0xD8F748)),
        IC_MIN_I64: lambda tmpi, g: ICMinMax(tmpi, 0x4F, g.rip2),
        IC_MAX_I64: lambda tmpi, g: ICMinMax(tmpi, 0x4C, g.rip2),
        IC_MIN_U64: lambda tmpi, g: ICMinMax(tmpi, 0x47, g.rip2),
        IC_MAX_U64: lambda tmpi, g: ICMinMax(tmpi, 0x42, g.rip2),
        IC_MOD_U64: _t_fn("ICModU64"),
        IC_SQR_I64: lambda tmpi, g: ICSqr(tmpi, SLASH_OP_IMUL, g.rip2),
        IC_SQR_U64: lambda tmpi, g: ICSqr(tmpi, SLASH_OP_MUL, g.rip2),
        IC_SWAP_U8: _t_fn("ICSwap"),
        IC_SWAP_U16: _t_fn("ICSwap"),
        IC_SWAP_U32: _t_fn("ICSwap"),
        IC_SWAP_I64: _t_fn("ICSwap"),
        IC_QUE_INIT: _t_fn("ICQueInit"),
        IC_QUE_INS: _t_fn("ICQueIns"),
        IC_QUE_INS_REV: _t_fn("ICQueInsRev"),
        IC_QUE_REM: _t_fn("ICQueRem"),
        IC_STRLEN: _h_strlen,
        IC_IN_U32: _h_in_u32,
        IC_IN_U16: _h_in_u16,
        IC_IN_U8: _h_in_u8,
        IC_OUT_U32: _h_out_u32,
        IC_OUT_U16: _h_out_u16,
        IC_OUT_U8: _h_out_u8,
        IC_NOBOUND_SWITCH: _h_switch(True),
        IC_SWITCH: _h_switch(False),
        IC_NOP1: _h_nop,
        IC_NOP2: _h_nop,
        IC_CALL_START: _h_push_regs,
        IC_PUSH_REGS: _h_push_regs,
        IC_CALL_END: _h_call_end,
        IC_POP_REGS: _h_pop_regs,
        IC_PUSH_CMP: _h_nothing,
        IC_CALL_END2: _h_nothing,
        IC_END: _h_nothing,
        IC_ADD_RSP1: _h_nothing,
    })
    return H


def OptPass789A(cc, reg_offsets, buf, _dbg):
    """OptPass789A (OptPass789A.TC).

    cc->pass==7 is first time
    cc->pass==8 is second time
    cc->pass==9 is third time
    cc->pass==9 is fourth time and repeated until size stops shrinking
    size is now known
    cc->pass==10 is final pass, code is placed into buf.
    """
    global _HANDLERS
    if _HANDLERS is None:
        _HANDLERS = _build_handlers()
    H = _HANDLERS
    num_lines = cc.max_line + 1 - cc.min_line
    rip = 0
    aotc = cc.aotc
    aot = cc.flags & CCF_AOT_COMPILE
    bufaddr = _bufaddr(buf)
    # U8 saved_arg1_arg2_r[3*sizeof(CICArg)]: lives across loop iterations.
    saved = (CICArg(), CICArg(), CICArg())

    if _dbg is not None:
        dbg_info = CDbgInfo(num_lines + 1)
        _dbg.v = dbg_info
        dbg_info.min_line = cc.min_line
        dbg_info.max_line = cc.max_line
        if aot:
            dbg_info.body[0] = U32(aotc.rip)
        else:
            dbg_info.body[0] = U32(bufaddr)
    else:
        dbg_info = None

    g = _State()
    g.cc = cc
    g.buf = buf
    g.aotc = aotc
    g.reg_offsets = reg_offsets
    g.aot = aot

    cc.last_float_op_ic = None
    head = cc.coc.coc_head
    head.ic_last_start = -1
    head.ic_cnt = 0
    tmpi = head.next
    while tmpi.ic_code:
        tmpi_next = tmpi.next
        rip2 = rip + (aotc.rip if aot else bufaddr)
        g.rip = rip
        g.rip2 = rip2
        cc.cur_ic_float_op_num = 0
        skip_copy = False
        if not (tmpi.ic_flags & ICF_CODE_FINAL):
            tmpi.ic_flags = tmpi.ic_flags & ~(ICF_PREV_DELETED | ICF_DONT_RESTORE) | ICF_CODE_FINAL
            if cc.pass_ == 7:
                cc.dont_push_float = Btr(tmpi, "ic_flags", ICf_DONT_PUSH_FLOAT0)
            saved[0].copy_from(tmpi.arg1)
            saved[1].copy_from(tmpi.arg2)
            saved[2].copy_from(tmpi.res)
            tmpi.ic_cnt = 0
            tmpi.ic_last_start = -1
            if tmpi.arg2.type >> 8:
                if tmpi.ic_flags & ICF_ARG2_TO_F64:
                    ICFCvt(cc, tmpi, REG_RAX, tmpi.arg2.type,
                           tmpi.arg2.reg, tmpi.arg2.disp, False, CN_A2, rip2)
                    tmpi.arg2.type = MDF_REG + RT_I64
                    tmpi.arg2.reg = REG_RAX
                    tmpi.arg2.disp = 0
                elif tmpi.ic_flags & ICF_ARG2_TO_INT:
                    ICFCvt(cc, tmpi, REG_RAX, tmpi.arg2.type,
                           tmpi.arg2.reg, tmpi.arg2.disp, True, CN_A2, rip2)
                    tmpi.arg2.type = MDF_REG + RT_I64
                    tmpi.arg2.reg = REG_RAX
                    tmpi.arg2.disp = 0
            if tmpi.arg1.type >> 8:
                if tmpi.ic_flags & ICF_ARG1_TO_F64:
                    ICFCvt(cc, tmpi, REG_RDX, tmpi.arg1.type,
                           tmpi.arg1.reg, tmpi.arg1.disp, False, CN_A1, rip2)
                    tmpi.arg1.type = MDF_REG + RT_I64
                    tmpi.arg1.reg = REG_RDX
                    tmpi.arg1.disp = 0
                elif tmpi.ic_flags & ICF_ARG1_TO_INT:
                    ICFCvt(cc, tmpi, REG_RDX, tmpi.arg1.type,
                           tmpi.arg1.reg, tmpi.arg1.disp, True, CN_A1, rip2)
                    tmpi.arg1.type = MDF_REG + RT_I64
                    tmpi.arg1.reg = REG_RDX
                    tmpi.arg1.disp = 0

            h = H.get(tmpi.ic_code)
            if h is None:
                PrintErr("Pass:%d Missing IC hndlr\n" % cc.pass_)
                LexExcept(cc, "Compiler Optimization Error at ")
            r = h(tmpi, g)
            if r == _NEXT:
                tmpi = tmpi_next
                continue
            if r == _SKIP_COPY:
                cnt = tmpi.ic_cnt
                skip_copy = True
            else:
                if tmpi.res.type >> 8:
                    if tmpi.ic_flags & ICF_RES_TO_F64:
                        if tmpi.ic_code == IC_PUSH_CMP:
                            ICU24(tmpi, 0x242CDF)   # FILD U64 [RSP]
                            ICU24(tmpi, 0x241CDD)   # FSTP U64 [RSP]
                        else:
                            ICFCvt(cc, tmpi, REG_RAX, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                                   False, CN_RES, rip2)
                            if not Bt(tmpi.ic_flags, ICf_DONT_POP_FLOAT0 + cc.cur_ic_float_op_num - 1):
                                ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                                      MDF_REG + RT_I64, REG_RAX, 0, rip2)
                    elif tmpi.ic_flags & ICF_RES_TO_INT:
                        ICFCvt(cc, tmpi, REG_RAX, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                               True, CN_RES, rip2)
                        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                              MDF_REG + RT_I64, REG_RAX, 0, rip2)
        if not skip_copy:
            cnt = tmpi.ic_cnt
            if tmpi.ic_flags & ICF_DEL_PREV_INS:
                if cc.pass_ > 8:
                    cnt = tmpi.ic_last_start
                tmpi.ic_flags &= ~ICF_DEL_PREV_INS
            if cnt and buf:
                buf.data[rip:rip + cnt] = tmpi.ic_body[:cnt]
        # op789A_skip_copy:
        if dbg_info is not None and cc.min_line <= tmpi.ic_line <= cc.max_line:
            i = tmpi.ic_line - cc.min_line
            if not dbg_info.body[i]:
                dbg_info.body[i] = U32(rip2)
        if not (tmpi.ic_flags & (ICF_CODE_FINAL | ICF_DONT_RESTORE)):
            tmpi.arg1.copy_from(saved[0])
            tmpi.arg2.copy_from(saved[1])
            tmpi.res.copy_from(saved[2])
        rip += cnt
        if tmpi.ic_cnt >= IC_BODY_SIZE and tmpi.ic_code != IC_ASM:
            throw(EXCEPT_COMPILER)
        # op789A_next:
        tmpi = tmpi_next

    lb = cc.coc.misc.next
    while lb is not cc.coc.misc:
        if lb.type == CMT_STR_CONST:
            lb.addr = rip
            if buf:
                s = bytes(lb.str or b"")[:lb.st_len]
                buf.data[rip:rip + lb.st_len] = s + bytes(lb.st_len - len(s))
            rip += lb.st_len
        elif lb.type == CMT_JMP_TABLE:
            lb.addr = rip
            ptr = lb.addr
            if lb.flags & (CMF_I8_JMP_TABLE | CMF_U8_JMP_TABLE):
                if buf:
                    for i in range(lb.range):
                        buf.data[ptr] = U8(lb.jmp_table[i].addr - lb.begin.addr)
                        ptr += 1
                rip += lb.range
            elif lb.flags & (CMF_I16_JMP_TABLE | CMF_U16_JMP_TABLE):
                if buf:
                    for i in range(lb.range):
                        buf.data[ptr:ptr + 2] = U16(lb.jmp_table[i].addr - lb.begin.addr).to_bytes(2, "little")
                        ptr += 2
                rip += lb.range << 1
            else:
                if buf:
                    for i in range(lb.range):
                        if cc.flags & CCF_AOT_COMPILE and not (cc.flags & CCF_NO_ABSS):
                            tmpa = CAOTAbsAddr()
                            tmpa.next = aotc.abss
                            tmpa.type = AAT_ADD_U32
                            aotc.abss = tmpa
                            tmpa.rip = aotc.rip + lb.addr + (i << 2)
                            v = lb.jmp_table[i].addr + aotc.rip
                        else:
                            v = lb.jmp_table[i].addr + bufaddr
                        buf.data[ptr:ptr + 4] = U32(v).to_bytes(4, "little")
                        ptr += 4
                rip += lb.range << 2
        elif lb.type == CMT_FLOAT_CONSTS:
            lb.addr = rip
            if buf:
                import struct as _struct
                for k in range(lb.num_consts):
                    v = lb.float_consts[k]
                    b = _struct.pack("<d", v) if isinstance(v, float) else U64(v).to_bytes(8, "little")
                    buf.data[lb.addr + 8 * k:lb.addr + 8 * k + 8] = b
            rip += lb.num_consts * 8
        lb = lb.next
    if dbg_info is not None:
        if aot:
            dbg_info.body[num_lines] = U32(rip + aotc.rip)
        else:
            dbg_info.body[num_lines] = U32(rip + bufaddr)
    return rip
