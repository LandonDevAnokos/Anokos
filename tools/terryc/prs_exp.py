"""Expression parser: port of src/Compiler/PrsExp.TC.

An operator-precedence parser with an explicit stack (CPrsStk) that emits
stack-machine intermediate codes with ICAdd.  PrsExpression2 is the state
machine (PE_ states; TerryC jumps between them with goto, here a loop over
`state`), PrsUnaryTerm parses a term, PrsUnaryModifier the postfix part
(`.`, `->`, `(`, `[`, `++`, `--`), PrsFunCall a call.

LexExpression2Bin and friends compile an expression and run it at compile
time (constant expressions, #if, array sizes): COCCompile returns a
MachineCode and Call() runs it (interp.py).

Out-parameters (`CMemberLst **_local_var`, `I64 *max_prec`...) are Refs.
What the ICs carry in ic_data:
  IC_IMM_I64     an int; for an extern/unresolved symbol the address of a
                 field (addr_of(tmpex,"val"), addr_of(tmpf,"exe_addr"),
                 addr_of(tmpg,"data_addr")) followed by IC_DEREF
  IC_IMM_F64     the F64 bits as an int
  IC_STR_CONST   the CCodeMisc (CMT_STR_CONST: .str bytes, .st_len)
  IC_ABS_ADDR    an int (module offset / label value)
  IC_ADDR_IMPORT the CHashGlblVar; IC_HEAP_GLBL its heap_glbl
  IC_CALL        tmpf.exe_addr (int); IC_CALL_INDIRECT2 addr_of(tmpf,"exe_addr")
  IC_CALL_IMPORT/IC_CALL_EXTERN/IC_CALL_START/IC_CALL_END  the CHashFun
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from mem import mem, addr_of
from cinit import intermediate_code_table

PE_UNARY_TERM1 = 0
PE_UNARY_TERM2 = 1
PE_MAYBE_MODIFIERS = 2
PE_UNARY_MODIFIERS = 3
PE_DEREFERENCE = 4
PE_CHECK_BINARY_OPS1 = 5
PE_CHECK_BINARY_OPS2 = 6
PE_DO_UNARY_OP = 7
PE_DO_BINARY_OP = 8
PE_POP_HIGHER = 9
PE_PUSH_LOWER = 10
PE_POP_ALL1 = 11
PE_POP_ALL2 = 12

_O = ord


def _u8_2(v):
    """`v.u8[2]`"""
    return (v >> 16) & 0xFF


def _set_u8_2(v, b):
    """`v.u8[2]=b`"""
    return (v & ~0xFF0000) | ((b & 0xFF) << 16)


def _inc16(v):
    return (v + 1) & 0xFFFF


def _inc_c_addres(cc):
    cc.abs_cnts.c_addres = _inc16(cc.abs_cnts.c_addres)


def _inc_abs_addres(cc):
    cc.abs_cnts.abs_addres = _inc16(cc.abs_cnts.abs_addres)


def _inc_externs(cc):
    cc.abs_cnts.externs = (cc.abs_cnts.externs + 1) & 0xFFFFFFFF


def PrsAddOp(cc, stk_op, tmpc):
    """PrsAddOp: emit a popped binary operator, adding the sizeof scaling
    of pointer arithmetic and the extra codes of chained compares."""
    tmpi = cc.coc.coc_head.last
    div_sizeof = False
    op = stk_op & 0xFFFF
    if op == IC_ADD:
        if tmpc.ptr_stars_cnt and not tmpi.ic_class.ptr_stars_cnt and \
                tmpi.ic_class.raw_type != RT_F64:
            ICAdd(cc, IC_SIZEOF, 1, cmp.internal_types[RT_I64])
            ICAdd(cc, IC_MUL, 0, cmp.internal_types[RT_I64])
    elif op == IC_SUB:
        if tmpc.ptr_stars_cnt and tmpi.ic_class.raw_type != RT_F64:
            if not tmpi.ic_class.ptr_stars_cnt:
                ICAdd(cc, IC_SIZEOF, 1, cmp.internal_types[RT_I64])
                ICAdd(cc, IC_MUL, 0, cmp.internal_types[RT_I64])
            else:
                div_sizeof = True
    elif op in (IC_AND_AND, IC_OR_OR):
        ICAdd(cc, IC_NOP1, 0, cmp.internal_types[RT_I64])
    elif op in (IC_ADD_EQU, IC_SUB_EQU):
        if tmpc.ptr_stars_cnt:
            ICAdd(cc, IC_SIZEOF, 1, cmp.internal_types[RT_I64])
            ICAdd(cc, IC_MUL, 0, cmp.internal_types[RT_I64])
    tmpi = ICAdd(cc, stk_op, 0, tmpc)
    if ((stk_op >> 24) & 0xFF) & ECF_HAS_PUSH_CMP:
        tmpi.ic_flags |= ICF_POP_CMP
        ICAdd(cc, IC_NOP1, 0, cmp.internal_types[RT_I64])
        ICAdd(cc, IC_AND_AND, 0, cmp.internal_types[RT_I64], ICF_POP_CMP)
    if div_sizeof:
        tmpc = cls_add(tmpc, -1)
        if tmpc.size != 1:
            ICAdd(cc, IC_IMM_I64, tmpc.size, cmp.internal_types[RT_I64])
            ICAdd(cc, IC_DIV, 0, cmp.internal_types[RT_I64])
            tmpc = cmp.internal_types[RT_I64]
    return tmpi


def PrsExpression2(cc, _max_prec, ps):
    """PrsExpression2 (PrsExp.TC): the expression state machine.
    `_max_prec` is a Ref or None."""
    cur_op = 0
    stk_op = 0
    max_prec = Ref(PREC_NULL)
    unary_pre_prec = Ref(0)
    paren_prec = Ref(0)
    unary_post_prec = Ref(0)
    left_prec = PREC_MAX
    tmpc = None
    local_var = Ref(None)
    tmpad = Ref(None)

    state = PE_UNARY_TERM1   # goto pe_unary_term1
    while True:
        if state == PE_UNARY_TERM1:
            unary_pre_prec.v = PREC_NULL
            unary_post_prec.v = PREC_NULL
            cc.flags &= ~(CCF_PAREN + CCF_PREINC + CCF_PREDEC + CCF_POSTINC + CCF_POSTDEC + CCF_FUN_EXP)
            state = PE_UNARY_TERM2
            continue
        if state == PE_UNARY_TERM2:
            state = PrsUnaryTerm(cc, ps, local_var, tmpad, max_prec, unary_pre_prec, paren_prec)
            continue
        if state == PE_UNARY_MODIFIERS:
            state = PrsUnaryModifier(cc, ps, local_var, tmpad, unary_post_prec)
            continue
        if state == PE_MAYBE_MODIFIERS:
            if cc.token == _O("("):   # Typecast or fun_ptr
                cc.flags |= CCF_RAX
                state = PrsUnaryModifier(cc, ps, local_var, tmpad, unary_post_prec)
                continue
            state = PE_CHECK_BINARY_OPS1
            continue
        if state == PE_DEREFERENCE:
            if not (cc.flags & (CCF_PREINC | CCF_PREDEC | CCF_POSTINC | CCF_POSTDEC)):
                i = IC_DEREF + (PREC_UNARY_PRE << 16)
            else:
                if cc.flags & CCF_POSTINC:
                    i = IC__PP + (PREC_UNARY_POST << 16)
                elif cc.flags & CCF_POSTDEC:
                    i = IC__MM + (PREC_UNARY_POST << 16)
                elif cc.flags & CCF_PREDEC:
                    i = IC_MM_ + (PREC_UNARY_PRE << 16)
                else:
                    i = IC_PP_ + (PREC_UNARY_PRE << 16)
                cc.flags &= ~(CCF_PREINC | CCF_PREDEC | CCF_POSTINC | CCF_POSTDEC)
            tmpi = cc.coc.coc_head.last
            if cc.flags & (CCF_RAX | CCF_ARRAY):
                if tmpi.ic_code == IC_DEREF:
                    tmpi.ic_code = i
            else:
                tmpc = OptClassFwd(cls_add(tmpi.ic_class, -1))
                ICAdd(cc, i, 0, tmpc)
            state = PE_CHECK_BINARY_OPS1
            continue
        if state == PE_CHECK_BINARY_OPS1:
            if paren_prec.v:
                if unary_pre_prec.v or unary_post_prec.v:
                    if paren_prec.v <= unary_pre_prec.v and not unary_post_prec.v:
                        ParenWarning(cc)
                    paren_prec.v = PREC_NULL
                elif paren_prec.v <= PREC_UNARY_PRE + ASSOC_MASK:
                    ParenWarning(cc)
            cur_op = cmp.binary_ops[cc.token] if 0 <= cc.token < TK_TKS_NUM else 0
            state = PE_CHECK_BINARY_OPS2
            continue
        if state == PE_CHECK_BINARY_OPS2:
            stk_op = PrsPop(ps)
            tmpc = PrsPop(ps)
            if not (0 < _u8_2(stk_op) <= PREC_UNARY_PRE + ASSOC_MASK):
                state = PE_DO_BINARY_OP
                continue
            state = PE_DO_UNARY_OP
            continue
        if state == PE_DO_UNARY_OP:
            if (cur_op & 0xFFFF) == IC_POWER and (stk_op & 0xFFFF) == IC_UNARY_MINUS:
                Lex(cc)   # skip ` op
                left_prec = I8(_u8_2(cur_op))
                PrsPush(ps, tmpc)
                PrsPush(ps, stk_op)
                PrsPush(ps, cc.coc.coc_head.last.ic_class)
                PrsPush(ps, cur_op)
                state = PE_UNARY_TERM1
                continue
            tmpi = cc.coc.coc_head.last
            tmpc = tmpi.ic_class
            if (stk_op & 0xFFFF) == IC_DEREF and tmpc.ptr_stars_cnt:
                tmpc = cls_add(tmpc, -1)
            elif (stk_op & 0xFFFF) == IC_ADDR:
                _inc_c_addres(cc)
                if intermediate_code_table[tmpi.ic_code].type == IST_DEREF:
                    OptFree(tmpi)
                tmpc = cls_add(tmpc, 1)
            tmpc = OptClassFwd(tmpc)
            if stk_op:
                ICAdd(cc, stk_op, 0, tmpc)
            state = PE_CHECK_BINARY_OPS2
            continue
        if state == PE_DO_BINARY_OP:
            PrsPush(ps, tmpc)
            PrsPush(ps, stk_op)
            if not cur_op:
                state = PE_POP_ALL1
                continue
            op = cur_op & 0xFFFF
            if op in (IC_ADD, IC_SUB):
                tmpi = cc.coc.coc_head.last
                if not tmpi.ic_class.ptr_stars_cnt and tmpi.ic_class.raw_type != RT_F64:
                    ICAdd(cc, IC_SIZEOF, 1, cmp.internal_types[RT_I64])
                    ICAdd(cc, IC_MUL, 0, cmp.internal_types[RT_I64])
            elif op in (IC_AND_AND, IC_OR_OR):
                ICAdd(cc, IC_NOP1, 0, cmp.internal_types[RT_I64])
            if cc.flags & CCF_FUN_EXP:
                ps.ptr2 -= 1
                cc.flags &= ~CCF_FUN_EXP
            Lex(cc)   # skip op
            pp = paren_prec.v
            cp = _u8_2(cur_op)
            if pp > PREC_UNARY_PRE + ASSOC_MASK and \
                    (pp & ~ASSOC_MASK) < (left_prec & ~ASSOC_MASK) + (pp & ASSOCF_RIGHT) and \
                    (pp & ~ASSOC_MASK) < (cp & ~ASSOC_MASK) + (0 if pp & ASSOCF_RIGHT else 1):
                ParenWarning(cc)
            if cp > max_prec.v:
                max_prec.v = cp
            left_prec = cp
            if intermediate_code_table[op].type == IST_ASSIGN:
                tmpi = cc.coc.coc_head.last
                tmpc = OptClassFwd(tmpi.ic_class)
                if intermediate_code_table[tmpi.ic_code].type != IST_DEREF or \
                        (not tmpc.ptr_stars_cnt and not Bt(tmpc.flags, Cf_INTERNAL_TYPE)):
                    LexExcept(cc, "Invalid lval at ")
                tmpi.ic_code = IC_NOP1   # Important for setting class (pretty sure)
                cur_op = _set_u8_2(cur_op, PREC_ASSIGN | ASSOCF_RIGHT)
            state = PE_POP_HIGHER
            continue
        if state == PE_POP_HIGHER:
            stk_op = PrsPop(ps)   # pop ops of higher prec
            tmpc = PrsPop(ps)
            cp = _u8_2(cur_op)
            sp = _u8_2(stk_op)
            if not stk_op:
                state = PE_PUSH_LOWER
                continue
            elif (cp & ~ASSOC_MASK) == (sp & ~ASSOC_MASK):
                if cp & ASSOCF_RIGHT:
                    state = PE_PUSH_LOWER
                    continue
            elif (cp & ~ASSOC_MASK) <= (sp & ~ASSOC_MASK):
                state = PE_PUSH_LOWER
                continue
            tmpi = PrsAddOp(cc, stk_op, tmpc)
            if intermediate_code_table[cur_op & 0xFFFF].type == IST_CMP and \
                    intermediate_code_table[stk_op & 0xFFFF].type == IST_CMP:
                tmpi.ic_flags |= ICF_PUSH_CMP
                ICAdd(cc, IC_NOP1, 0, cmp.internal_types[RT_I64])
                ICAdd(cc, IC_PUSH_CMP, 0, tmpc)
                cur_op |= ECF_HAS_PUSH_CMP << 24
            elif (cur_op & 0xFFFF) == IC_AND_AND or (cur_op & 0xFFFF) == IC_OR_OR:
                ICAdd(cc, IC_NOP1, 0, cmp.internal_types[RT_I64])
            state = PE_POP_HIGHER
            continue
        if state == PE_PUSH_LOWER:
            PrsPush(ps, tmpc)
            PrsPush(ps, stk_op)
            PrsPush(ps, cc.coc.coc_head.last.ic_class)
            PrsPush(ps, cur_op)
            state = PE_UNARY_TERM1
            continue
        if state == PE_POP_ALL1:
            pp = paren_prec.v
            if pp > PREC_UNARY_PRE + ASSOC_MASK and \
                    (pp & ~ASSOC_MASK) <= (left_prec & ~ASSOC_MASK) - (pp & ASSOCF_LEFT) - (left_prec & ASSOCF_LEFT):
                ParenWarning(cc)
            state = PE_POP_ALL2
            continue
        if state == PE_POP_ALL2:
            stk_op = PrsPop(ps)
            tmpc = PrsPop(ps)
            if not (stk_op & 0xFFFF):
                break   # pe_done
            PrsAddOp(cc, stk_op, tmpc)
            continue
        raise AssertionError("PrsExpression2: bad state %r" % state)
    if _max_prec is not None:
        _max_prec.v = max_prec.v


def PrsExpression(cc, _max_prec, end_exp, _ps=None):
    """PrsExpression (PrsExp.TC): parse an expression into cc->coc.
    Returns False after a compile error (already reported)."""
    res = True
    old_flags = cc.flags
    if _ps:
        ps = _ps
    else:
        ps = CPrsStk()
        ps.ptr = 0
        ps.ptr2 = 0
    PrsPush(ps, 0)   # terminate
    PrsPush(ps, 0)   # terminate
    try:
        PrsExpression2(cc, _max_prec, ps)
    except TerryCExcept as e:
        if e.ch == EXCEPT_COMPILER:
            res = False
        else:
            raise
    if not _ps:
        if ps.ptr:
            LexExcept(cc, "Compiler Parse Error at ")
    if res:
        if end_exp:
            ICAdd(cc, IC_END_EXP, 0, None, ICF_RES_NOT_USED)
        if getattr(cc.coc.coc_head.last, "ic_class", None) is cmp.internal_types[RT_U0]:
            LexWarn(cc, "U0 Expression ")
    cc.flags |= old_flags & (CCF_PREINC | CCF_PREDEC)
    return res


def PrsSizeOf(cc):
    """PrsSizeOf: sizeof(class/var/member/fun) as an IC_IMM_I64."""
    if cc.token != TK_IDENT:
        LexExcept(cc, "Invalid class at ")
    in_member = False
    tmpm = cc.local_var_entry
    if tmpm:
        tmpc = tmpm.member_class
        i = tmpc.size * tmpm.dim.total_cnt
        in_member = Lex(cc) == _O(".")
    else:
        tmpc = cc.hash_entry
        if not tmpc or not (tmpc.type & (HTT_CLASS | HTT_INTERNAL_TYPE | HTT_GLBL_VAR |
                                         HTT_FUN | HTT_EXPORT_SYS_SYM)):
            LexExcept(cc, "Invalid class at ")
        if tmpc.type & (HTT_FUN | HTT_EXPORT_SYS_SYM):
            dbg_info = tmpc.dbg_info
            if not dbg_info:
                LexExcept(cc, "Size not defined at ")
            i = dbg_info.body[dbg_info.max_line + 1 - dbg_info.min_line] - dbg_info.body[0]
            Lex(cc)
        else:
            i = tmpc.size
            in_member = Lex(cc) == _O(".")
    while in_member:
        # pu_sizeof_member:
        if not (tmpc.type & (HTT_CLASS | HTT_GLBL_VAR)):
            LexExcept(cc, "Invalid class at ")
        elif tmpc.type & HTT_GLBL_VAR:
            tmpc = tmpc.var_class
        tmpm = None
        if Lex(cc) != TK_IDENT:
            LexExcept(cc, "Invalid member at ")
        tmpm = MemberFind(cc.cur_str, tmpc)
        if not tmpm:
            LexExcept(cc, "Invalid member at ")
        elif cc.local_var_entry:
            cc.local_var_entry.use_cnt -= 1
        tmpc = tmpm.member_class
        i = tmpc.size * tmpm.dim.total_cnt
        in_member = Lex(cc) == _O(".")
    if cc.token == _O("*"):
        while Lex(cc) == _O("*"):
            pass
        i = 8   # sizeof(U8 *)
    ICAdd(cc, IC_IMM_I64, I64(i), cmp.internal_types[RT_I64])


def PrsOffsetOf(cc):
    """PrsOffsetOf: offset(class.member.member...) as an IC_IMM_I64."""
    if cc.token != TK_IDENT:
        LexExcept(cc, "Invalid class at ")
    tmpm = cc.local_var_entry
    if tmpm:
        tmpc = tmpm.member_class
    else:
        tmpc = cc.hash_entry
        if not tmpc or not (tmpc.type & (HTT_CLASS | HTT_GLBL_VAR)):
            LexExcept(cc, "Invalid class at ")
        elif tmpc.type & HTT_GLBL_VAR:
            tmpc = tmpc.var_class
    if Lex(cc) != _O("."):
        LexExcept(cc, "Expecting '.' at ")
    i = 0
    while True:
        if Lex(cc) != TK_IDENT:
            LexExcept(cc, "Invalid member at ")
        tmpm = MemberFind(cc.cur_str, tmpc)
        if not tmpm:
            LexExcept(cc, "Invalid member at ")
        elif cc.local_var_entry:
            cc.local_var_entry.use_cnt -= 1
        i += tmpm.offset
        tmpc = tmpm.member_class
        if Lex(cc) != _O("."):
            break
    ICAdd(cc, IC_IMM_I64, I64(i), cmp.internal_types[RT_I64])


def _dft_val_imm(v):
    """A default argument value as the IC_IMM_I64 data of JIT code: a
    string default (bytes) becomes the address of a copy in emulated
    memory, as the TerryC pointer would be."""
    if isinstance(v, (bytes, bytearray)):
        return mem.alloc_str(v)
    return ptr_int(v)


def PrsFunCall(cc, ps, indirect, tmpf):
    """PrsFunCall (PrsExp.TC): parse the arguments of a call and emit the
    call codes.  With tmpf NULL it is the implicit Print()/PutChars() of a
    string or char constant statement."""
    last_class = None
    is_first_arg = True
    if not tmpf:
        if cc.token == TK_CHAR_CONST:
            tmpf = HashFind(b"PutChars", cc.htc.hash_table_lst, HTT_FUN)
            if not tmpf:
                LexExcept(cc, "Missing header for Print() and PutChars() at ")
            if not cc.cur_i64:   # empty char signals PutChars with variable
                Lex(cc)
            is_print = False
            is_putchars = True
        else:
            tmpf = HashFind(b"Print", cc.htc.hash_table_lst, HTT_FUN)
            if not tmpf:
                LexExcept(cc, "Missing header for Print() and PutChars() at ")
            if not cc.cur_str or cc.cur_str[0] == 0:   # empty string signals Print with variable fmt_str
                Lex(cc)
            is_putchars = False
            is_print = True
    else:
        is_print = False
        is_putchars = False

    if Bt(tmpf.flags, Ff_INTERNAL) and isinstance(tmpf.exe_addr, int) and IC_SQR <= tmpf.exe_addr <= IC_ATAN:
        is_template_fun = True
    else:
        is_template_fun = False

    if indirect:
        if not (cc.flags & (CCF_RAX | CCF_ARRAY)):
            ICAdd(cc, IC_DEREF, 0, cmp.internal_types[RT_PTR])
        cc.coc.coc_head.last.ic_class = cmp.internal_types[RT_PTR]
        ICAdd(cc, IC_SET_RAX, 0, cmp.internal_types[RT_PTR])
        ICAdd(cc, IC_NOP2, 1, cmp.internal_types[RT_PTR])   # balance the books
    COCPush(cc)
    tmpcbh = cc.coc.coc_next
    cc.coc.coc_next = None
    i = tmpf.arg_cnt
    tmpm = tmpf.member_lst_and_root
    argc_cnt = 0
    if cc.token == _O("("):
        Lex(cc)
        needs_right_paren = True
    else:
        needs_right_paren = False
    while i:
        i -= 1
        COCInit(cc)
        if not is_first_arg:
            if is_print:
                if cc.token == _O(","):
                    Lex(cc)
                elif cc.token != _O(";"):
                    LexExcept(cc, "Expecting ',' at ")
            else:
                if needs_right_paren:
                    if cc.token == _O(","):
                        Lex(cc)
                    elif cc.token != _O(")"):
                        LexExcept(cc, "Expecting ',' at ")
        if tmpm.flags & MLF_DFT_AVAILABLE and \
                (cc.token == _O(")") or cc.token == _O(",") or not needs_right_paren):
            dft_val = tmpm.dft_val
            if tmpm.flags & MLF_LASTCLASS and last_class:
                dft_val = cls_base(last_class).str
            if tmpm.flags & (MLF_STR_DFT_AVAILABLE | MLF_LASTCLASS) and cc.flags & CCF_AOT_COMPILE:
                cm = COCMiscNew(cc, CMT_STR_CONST)
                ICAdd(cc, IC_STR_CONST, cm, cls_add(cmp.internal_types[RT_U8], 1))
                cm.st_len = StrLen(dft_val) + 1
                cm.str = StrNew(dft_val)
                cc.flags |= CCF_HAS_MISC_DATA
            else:
                ICAdd(cc, IC_IMM_I64, _dft_val_imm(dft_val), tmpm.member_class)
        else:
            if not PrsExpression(cc, None, False, ps):
                throw(EXCEPT_COMPILER)
            else:
                COCPush(cc)
                cc.pass_ = 0
                OptPass012(cc)
                cc.pass_ = 1
                tmpi = OptPass012(cc)
                COCPop(cc)
                last_class = OptClassFwd(tmpi.ic_class)
                tmpc2 = OptClassFwd(tmpm.member_class)
                if tmpc2.raw_type == RT_F64 and not tmpm.dim.next and last_class.raw_type != RT_F64:
                    tmpi.ic_flags |= ICF_RES_TO_F64
                elif tmpc2.raw_type != RT_F64 and last_class.raw_type == RT_F64:
                    tmpi.ic_flags |= ICF_RES_TO_INT
        COCPush(cc)
        is_first_arg = False
        tmpm = tmpm.next
    if tmpm and tmpm.flags & MLF_DOT_DOT_DOT:
        COCInit(cc)
        tmpi = ICAdd(cc, IC_IMM_I64, 0, tmpm.member_class)
        COCPush(cc)
        if is_print:
            if cc.token != _O(";"):
                while True:
                    if not is_first_arg:
                        if cc.token == _O(","):
                            Lex(cc)
                        else:
                            LexExcept(cc, "Expecting ',' at ")
                    COCInit(cc)
                    if not PrsExpression(cc, None, False, ps):
                        throw(EXCEPT_COMPILER)
                    COCPush(cc)
                    is_first_arg = False
                    argc_cnt += 1
                    if cc.token != _O(","):
                        break
        elif needs_right_paren:
            if cc.token != _O(")"):
                while True:
                    if not is_first_arg:
                        if cc.token == _O(","):
                            Lex(cc)
                        else:
                            LexExcept(cc, "Expecting ',' at ")
                    COCInit(cc)
                    if not PrsExpression(cc, None, False, ps):
                        throw(EXCEPT_COMPILER)
                    COCPush(cc)
                    is_first_arg = False
                    argc_cnt += 1
                    if cc.token != _O(","):
                        break
        tmpi.ic_data = argc_cnt   # ++ so add_esp latter works
        argc_cnt += 1
    if needs_right_paren:
        if cc.token == _O(")"):
            Lex(cc)
        else:
            LexExcept(cc, "Missing ')' at ")
    tmpcbh1 = tmpcbh.coc_next
    tmpcbh.coc_next = cc.coc.coc_next
    cc.coc.coc_next = tmpcbh
    COCPop(cc)
    tmpcbh = cc.coc.coc_next
    cc.coc.coc_next = tmpcbh1
    if not is_template_fun:
        ICAdd(cc, IC_CALL_START, tmpf, None)
    if indirect:
        ICAdd(cc, IC_PUSH_REGS, 1 << REG_RAX, tmpf.return_class)
    while tmpcbh:
        tmpcbh1 = tmpcbh.coc_next
        COCAppend(cc, tmpcbh)
        if not Bt(tmpf.flags, Ff_INTERNAL):
            cc.coc.coc_head.last.ic_flags |= ICF_PUSH_RES
        tmpcbh = tmpcbh1
    if Bt(tmpf.flags, Ff_INTERNAL):
        ICAdd(cc, tmpf.exe_addr, 0, tmpf.return_class)
    else:
        if indirect:
            ICAdd(cc, IC_CALL_INDIRECT, (argc_cnt + tmpf.arg_cnt) << 3, tmpf.return_class)
        elif Bt(tmpf.flags, Cf_EXTERN):
            _inc_externs(cc)
            if cc.flags & CCF_AOT_COMPILE:
                if tmpf.type & HTF_IMPORT:
                    ICAdd(cc, IC_CALL_IMPORT, tmpf, tmpf.return_class)
                else:
                    ICAdd(cc, IC_CALL_EXTERN, tmpf, tmpf.return_class)
            else:
                ICAdd(cc, IC_CALL_INDIRECT2, addr_of(tmpf, "exe_addr"), tmpf.return_class)
        else:
            ICAdd(cc, IC_CALL, tmpf.exe_addr, tmpf.return_class)
        if (Bt(tmpf.flags, Ff_RET1) or Bt(tmpf.flags, Ff_ARGPOP)) and not Bt(tmpf.flags, Ff_NOARGPOP):
            if indirect:
                ICAdd(cc, IC_ADD_RSP1, (argc_cnt + tmpf.arg_cnt) << 3, tmpf.return_class)
                ICAdd(cc, IC_ADD_RSP, 8, tmpf.return_class)
            else:
                ICAdd(cc, IC_ADD_RSP1, (argc_cnt + tmpf.arg_cnt) << 3, tmpf.return_class)
        else:
            if indirect:
                argc_cnt += 1
            ICAdd(cc, IC_ADD_RSP, (argc_cnt + tmpf.arg_cnt) << 3, tmpf.return_class)
    if not is_template_fun:
        ICAdd(cc, IC_CALL_END, tmpf, tmpf.return_class)
    if is_print or is_putchars:
        ICAdd(cc, IC_END_EXP, 0, None, ICF_RES_NOT_USED)
    cc.flags = (cc.flags | CCF_RAX) & ~(CCF_ARRAY | CCF_FUN_EXP)
    return PE_UNARY_MODIFIERS


def _max_term(max_prec):
    if PREC_TERM > max_prec.v:
        max_prec.v = PREC_TERM


# Entry points into the TK_IDENT part of PrsUnaryTerm (TerryC labels).
_PU_LOCAL = 0                 # case TK_IDENT:
_PU_IDENT_NOT_LOCAL = 1       # pu_ident_but_not_local_var:
_PU_NEW_SYS_SYM = 2           # pu_new_sys_sym:
_PU_EXPORT_SYS_SYM = 3        # pu_export_sys_sym:


def PrsUnaryTerm(cc, ps, _local_var, _tmpad, max_prec, unary_pre_prec, paren_prec):
    """PrsUnaryTerm (PrsExp.TC): one term: prefix operators, constants,
    parentheses, variables, function calls, sizeof/offset/defined.
    All pointer params except cc/ps are Refs.  Returns the next PE_
    state."""
    _local_var.v = None
    paren_prec.v = PREC_NULL
    t = cc.token
    if t in (_O("~"), _O("!"), _O("-"), _O("*"), _O("&")):
        if PREC_UNARY_PRE > max_prec.v:
            max_prec.v = PREC_UNARY_PRE
        unary_pre_prec.v = PREC_UNARY_PRE
        tmpc = None
        if t != _O("&"):
            if t == _O("~"):
                i = IC_COM
            elif t == _O("!"):
                i = IC_NOT
            elif t == _O("-"):
                i = IC_UNARY_MINUS
            else:
                i = IC_DEREF
            Lex(cc)   # Skip op
        else:
            if Lex(cc) == TK_IDENT:
                tmpc = cc.hash_entry
                if tmpc:
                    if tmpc.type & HTT_FUN:
                        tmpf = tmpc
                        if not Bt(tmpf.flags, Ff_INTERNAL):
                            if Bt(tmpf.flags, Cf_EXTERN):
                                if cc.flags & CCF_AOT_COMPILE:
                                    if cc.flags & CCF_ASM_EXPRESSIONS:
                                        tmpex = HashFind(tmpf.str, cc.htc.hash_table_lst, HTT_EXPORT_SYS_SYM)
                                        if tmpex:
                                            return _pu_ident(cc, ps, _local_var, _tmpad, max_prec,
                                                             _PU_EXPORT_SYS_SYM, tmpc, tmpex)
                                        else:
                                            return _pu_ident(cc, ps, _local_var, _tmpad, max_prec,
                                                             _PU_NEW_SYS_SYM, tmpc, None)
                                    LexExcept(cc, "Can't take addr of extern fun")
                                _inc_externs(cc)
                                ICAdd(cc, IC_IMM_I64, addr_of(tmpf, "exe_addr"), cmp.internal_types[RT_PTR])
                                ICAdd(cc, IC_DEREF, 0, cmp.internal_types[RT_PTR])
                            else:
                                if cc.flags & CCF_AOT_COMPILE:
                                    ICAdd(cc, IC_ABS_ADDR, tmpf.exe_addr, cmp.internal_types[RT_PTR])
                                    if cc.flags & CCF_ASM_EXPRESSIONS:
                                        _inc_abs_addres(cc)
                                else:
                                    ICAdd(cc, IC_IMM_I64, tmpf.exe_addr, cmp.internal_types[RT_PTR])
                            _inc_c_addres(cc)
                            Lex(cc)
                            return PE_MAYBE_MODIFIERS
                    elif tmpc.type & HTT_EXPORT_SYS_SYM:
                        tmpex = tmpc
                        if cc.flags & CCF_ASM_EXPRESSIONS and not (cc.flags & CCF_AOT_COMPILE) and \
                                tmpex.type & HTF_IMM:
                            _inc_c_addres(cc)
                            ICAdd(cc, IC_IMM_I64, tmpex.val, cmp.internal_types[RT_PTR])
                            Lex(cc)
                            return PE_MAYBE_MODIFIERS
                        else:
                            return _pu_ident(cc, ps, _local_var, _tmpad, max_prec,
                                             _PU_EXPORT_SYS_SYM, tmpc, tmpex)
                elif cc.flags & CCF_ASM_EXPRESSIONS and not cc.local_var_entry:
                    return _pu_ident(cc, ps, _local_var, _tmpad, max_prec,
                                     _PU_IDENT_NOT_LOCAL, tmpc, None)
            i = IC_ADDR
        PrsPush(ps, tmpc)
        PrsPush(ps, (PREC_UNARY_PRE << 16) + i)
        return PE_UNARY_TERM2

    if t in (TK_I64, TK_CHAR_CONST, TK_INS_BIN_SIZE, TK_F64, TK_STR, TK_INS_BIN, _O("$")):
        if t in (TK_I64, TK_CHAR_CONST, TK_INS_BIN_SIZE):
            if cc.cur_i64 < 0:
                ICAdd(cc, IC_IMM_I64, cc.cur_i64, cmp.internal_types[RT_U64])
            else:
                ICAdd(cc, IC_IMM_I64, cc.cur_i64, cmp.internal_types[RT_I64])
            Lex(cc)
        elif t == TK_F64:
            ICAdd(cc, IC_IMM_F64, f2i(cc.cur_f64), cmp.internal_types[RT_F64])
            Lex(cc)
        elif t == TK_STR:
            cm = COCMiscNew(cc, CMT_STR_CONST)
            ICAdd(cc, IC_STR_CONST, cm, cls_add(cmp.internal_types[RT_U8], 1))
            r = Ref(0)
            cm.str = LexExtStr(cc, r)
            cm.st_len = r.v
            cc.flags |= CCF_HAS_MISC_DATA
        elif t == TK_INS_BIN:
            cm = COCMiscNew(cc, CMT_STR_CONST)
            ICAdd(cc, IC_STR_CONST, cm, cls_add(cmp.internal_types[RT_U8], 1))
            cm.str = cc.cur_str
            cm.st_len = cc.cur_str_len
            cc.cur_str = None
            cc.flags |= CCF_HAS_MISC_DATA
            Lex(cc)
        else:   # '$'
            if cc.flags & CCF_ASM_EXPRESSIONS:
                _inc_abs_addres(cc)
                if cc.flags & CCF_AOT_COMPILE:
                    ICAdd(cc, IC_ABS_ADDR, cc.aotc.rip, cmp.internal_types[RT_PTR])
                else:
                    ICAdd(cc, IC_IMM_I64, cc.aotc.rip, cmp.internal_types[RT_PTR])
            else:
                if cc.flags & CCF_CLASS_DOL_OFFSET:
                    ICAdd(cc, IC_IMM_I64, cc.class_dol_offset, cmp.internal_types[RT_I64])
                else:
                    ICAdd(cc, IC_RIP, 0, cmp.internal_types[RT_PTR])
            Lex(cc)
        _max_term(max_prec)
        return PE_MAYBE_MODIFIERS

    if t == _O("("):
        if Lex(cc) == TK_IDENT and cc.hash_entry and \
                cc.hash_entry.type & (HTT_CLASS | HTT_INTERNAL_TYPE):
            LexExcept(cc, "Use TempleOS postfix typecasting at ")
        else:
            _max_term(max_prec)
            if cc.lex_include_stk.flags & LFSF_DEFINE:
                paren_warn = False
            else:
                paren_warn = True
            if not PrsExpression(cc, paren_prec, False, ps):
                throw(EXCEPT_COMPILER)
            if not paren_warn:
                paren_prec.v = PREC_NULL
            if cc.token != _O(")"):
                LexExcept(cc, "Missing ')' at ")
            Lex(cc)   # skip )
            cc.flags = (cc.flags & ~CCF_ARRAY) | CCF_RAX | CCF_PAREN
            return PE_UNARY_MODIFIERS

    if t in (_O("+"), TK_PLUS_PLUS, TK_MINUS_MINUS):
        if t == TK_PLUS_PLUS:
            cc.flags |= CCF_PREINC
        elif t == TK_MINUS_MINUS:
            cc.flags |= CCF_PREDEC
        if PREC_UNARY_PRE > max_prec.v:
            max_prec.v = PREC_UNARY_PRE
        unary_pre_prec.v = PREC_UNARY_PRE
        Lex(cc)
        return PE_UNARY_TERM2

    if t == TK_IDENT:
        return _pu_ident(cc, ps, _local_var, _tmpad, max_prec, _PU_LOCAL, None, None)

    LexExcept(cc, "Missing expression at ")


def _pu_ident(cc, ps, _local_var, _tmpad, max_prec, entry, tmpc, tmpex):
    """The `case TK_IDENT:` part of PrsUnaryTerm, entered at one of its
    labels (`entry`, see _PU_*): local variables, then hash entries
    (exported symbols/asm labels, functions, globals, classes, keywords)."""
    if entry == _PU_LOCAL:
        tmpm = cc.local_var_entry
        if tmpm:
            _max_term(max_prec)
            cc.flags &= ~(CCF_RAX | CCF_ARRAY | CCF_FUN_EXP)
            tmpc = cls_add(tmpm.member_class, 1)
            if tmpm.flags & MLF_FUN and not (cc.flags & CCF_ASM_EXPRESSIONS):
                PrsPopDeref(ps)
                cc.flags |= CCF_FUN_EXP
                PrsPush2(ps, cls_base(tmpm.fun_ptr))
            if tmpm.dim.next:
                _tmpad.v = tmpm.dim.next
                cc.flags |= CCF_ARRAY
            if tmpm.flags & MLF_STATIC:
                if cc.flags & CCF_AOT_COMPILE:
                    ICAdd(cc, IC_ABS_ADDR, tmpm.static_data_rip, tmpc)
                else:
                    ICAdd(cc, IC_IMM_I64, tmpm.static_data, tmpc)
            else:
                if cc.flags & CCF_ASM_EXPRESSIONS:
                    i = PrsPop(ps)
                    ps.ptr -= 1
                    if (i & 0xFFFF) != IC_ADDR:
                        LexExcept(cc, "Expecting '&' at ")
                    ICAdd(cc, IC_IMM_I64, tmpm.offset, cmp.internal_types[RT_PTR])
                    _local_var.v = tmpm
                    Lex(cc)
                    return PE_MAYBE_MODIFIERS
                else:
                    if tmpm.dim.next and tmpm.offset > 0 and StrCmp(tmpm.str, b"argv"):
                        tmpc = cls_add(tmpc, 1)
                        cc.flags &= ~CCF_ARRAY
                    ICAdd(cc, IC_RBP, 0, tmpc)
                    ICAdd(cc, IC_IMM_I64, tmpm.offset, tmpc)
                    ICAdd(cc, IC_ADD, 0, tmpc)
            Lex(cc)   # skip var name
            _local_var.v = tmpm
            return PE_UNARY_MODIFIERS
        entry = _PU_IDENT_NOT_LOCAL
    if entry == _PU_IDENT_NOT_LOCAL:
        tmpex = cc.hash_entry
        if not tmpex:
            if not (cc.flags & CCF_ASM_EXPRESSIONS):
                LexExcept(cc, "Invalid lval at ")
            tmpc = None
            entry = _PU_NEW_SYS_SYM
    if entry == _PU_NEW_SYS_SYM:
        tmpex = CHashExport()
        tmpex.str = cc.cur_str
        cc.cur_str = None
        if not cc.htc.local_var_lst and tmpex.str[:2] == b"@@":
            tmpex.type = HTT_EXPORT_SYS_SYM | HTF_UNRESOLVED | HTF_LOCAL
            HashAdd(tmpex, cc.htc.local_hash_table)
        else:
            tmpex.type = HTT_EXPORT_SYS_SYM | HTF_UNRESOLVED
            if tmpc:
                HashAddAfter(tmpex, tmpc, cc.htc.glbl_hash_table)
            else:
                HashAdd(tmpex, cc.htc.glbl_hash_table)
    if entry == _PU_EXPORT_SYS_SYM:
        kind = HTt_EXPORT_SYS_SYM
    else:
        kind = Bsf(tmpex.type)
    if kind == HTt_EXPORT_SYS_SYM:
        # pu_export_sys_sym:
        _max_term(max_prec)
        if not (tmpex.type & (HTF_IMM | HTF_IMPORT)):
            _inc_abs_addres(cc)
        if tmpex.type & HTF_UNRESOLVED:
            if not (cc.flags & CCF_ASM_EXPRESSIONS):
                LexExcept(cc, "Illegal fwd ref at ")
            tmpauh = CAsmUndefHash()
            tmpauh.hash = tmpex
            tmpauh.next = cc.asm_undef_hash
            cc.asm_undef_hash = tmpauh
            if tmpex.type & HTF_LOCAL:
                cc.flags |= CCF_UNRESOLVED | CCF_LOCAL
            else:
                cc.flags |= CCF_UNRESOLVED
            ICAdd(cc, IC_IMM_I64, addr_of(tmpex, "val"), cmp.internal_types[RT_PTR], ICF_NO_RIP)
            ICAdd(cc, IC_DEREF, 0, cmp.internal_types[RT_PTR])
        else:
            if cc.flags & CCF_AOT_COMPILE and not (tmpex.type & HTF_IMM):
                ICAdd(cc, IC_ABS_ADDR, tmpex.val, cmp.internal_types[RT_PTR])
            else:
                if tmpex.type & HTF_IMM:
                    _inc_c_addres(cc)
                ICAdd(cc, IC_IMM_I64, tmpex.val, cmp.internal_types[RT_PTR])
        Lex(cc)
        return PE_MAYBE_MODIFIERS
    if kind == HTt_FUN:
        _max_term(max_prec)
        Lex(cc)   # skip fun name
        return PrsFunCall(cc, ps, False, tmpex)
    if kind == HTt_GLBL_VAR:
        _max_term(max_prec)
        tmpg = tmpex
        tmpc = cls_add(tmpg.var_class, 1)
        cc.flags &= ~(CCF_RAX | CCF_ARRAY | CCF_FUN_EXP)
        if tmpg.flags & GVF_ARRAY:
            _tmpad.v = tmpg.dim.next
            cc.flags |= CCF_ARRAY
        if cc.flags & CCF_AOT_COMPILE:
            if tmpg.flags & GVF_EXTERN:   # TODO
                LexExcept(cc, "Feature not implemented ")
            else:
                if tmpg.flags & GVF_IMPORT:
                    ICAdd(cc, IC_ADDR_IMPORT, tmpg, tmpc)
                else:
                    if tmpg.flags & GVF_DATA_HEAP:
                        ICAdd(cc, IC_HEAP_GLBL, tmpg.heap_glbl, tmpc)
                    else:
                        ICAdd(cc, IC_ABS_ADDR, tmpg.data_addr_rip, tmpc)
        else:
            if tmpg.flags & GVF_EXTERN:
                _inc_externs(cc)
                ICAdd(cc, IC_IMM_I64, addr_of(tmpg, "data_addr"), tmpc)
                ICAdd(cc, IC_DEREF, 0, tmpc)
            else:
                ICAdd(cc, IC_IMM_I64, tmpg.data_addr, tmpc)
        Lex(cc)
        if tmpg.flags & GVF_FUN:
            PrsPopDeref(ps)
            cc.flags |= CCF_FUN_EXP
            PrsPush2(ps, cls_base(tmpg.fun_ptr))
        return PE_UNARY_MODIFIERS
    if kind == HTt_CLASS:
        PrsOffsetOf(cc)
        return PE_MAYBE_MODIFIERS
    if kind == HTt_KEYWORD:
        kw = tmpex.user_data0
        if kw in (KW_SIZEOF, KW_OFFSET, KW_DEFINED):
            _max_term(max_prec)
            j = 0
            while Lex(cc) == _O("("):
                j += 1
            if kw == KW_SIZEOF:
                PrsSizeOf(cc)
            elif kw == KW_OFFSET:
                PrsOffsetOf(cc)
            else:
                if cc.token == TK_IDENT and (cc.hash_entry or cc.local_var_entry):
                    ICAdd(cc, IC_IMM_I64, 1, cmp.internal_types[RT_I64])
                else:
                    ICAdd(cc, IC_IMM_I64, 0, cmp.internal_types[RT_I64])
                Lex(cc)
            while j:
                j -= 1
                if cc.token != _O(")"):
                    LexExcept(cc, "Missing ')' at ")
                Lex(cc)
            return PE_MAYBE_MODIFIERS
    LexExcept(cc, "Missing expression at ")


def PrsUnaryModifier(cc, ps, _local_var, _tmpad, unary_post_prec):
    """PrsUnaryModifier (PrsExp.TC): postfix operators.  _local_var,
    _tmpad and unary_post_prec are Refs."""
    tmpm = _local_var.v
    was_paren = Btr(cc, "flags", CCf_PAREN)
    _local_var.v = None
    t = cc.token
    if t in (_O("."), TK_DEREFERENCE):
        if t == _O("."):
            if tmpm:
                tmpm.reg = REG_NONE
        else:
            tmpi = cc.coc.coc_head.last
            if not (cc.flags & (CCF_RAX | CCF_ARRAY)):
                ICAdd(cc, IC_DEREF + (PREC_UNARY_PRE << 16), 0, cls_add(tmpi.ic_class, -1))
            else:
                tmpi.ic_class = cls_add(tmpi.ic_class, -1)
        # um_join:
        if not unary_post_prec.v:
            unary_post_prec.v = PREC_TERM
        tmpc = cc.coc.coc_head.last.ic_class
        if (not tmpc.ptr_stars_cnt or cc.flags & CCF_ARRAY) and cc.token == _O("."):
            LexExcept(cc, "Must be address, not value ")
        if not (cc.flags & CCF_RAX):
            tmpc = cls_add(tmpc, -1)
        if not (tmpc.type & HTT_CLASS):
            LexExcept(cc, "Invalid class at ")
        tmpm = None
        if Lex(cc) == TK_IDENT:
            tmpm = MemberFind(cc.cur_str, tmpc)
        if not tmpm:
            LexExcept(cc, "Invalid member at ")
        elif cc.local_var_entry:
            cc.local_var_entry.use_cnt -= 1
        Lex(cc)   # skip member name
        tmpc1 = cls_add(tmpm.member_class, 1)
        ICAdd(cc, IC_IMM_I64, tmpm.offset, tmpc1)
        cc.flags &= ~(CCF_RAX | CCF_ARRAY | CCF_FUN_EXP)
        if tmpm.dim.next:
            _tmpad.v = tmpm.dim.next
            cc.flags |= CCF_ARRAY
        if tmpm.flags & MLF_FUN:
            PrsPopDeref(ps)
            PrsPush2(ps, cls_base(tmpm.fun_ptr))
            cc.flags |= CCF_FUN_EXP
        ICAdd(cc, IC_ADD, 0, tmpc1)
        return PE_UNARY_MODIFIERS
    if t == _O("("):
        if cc.flags & CCF_FUN_EXP:
            if not unary_post_prec.v:
                unary_post_prec.v = PREC_TERM
            return PrsFunCall(cc, ps, True, PrsPop2(ps))
        if not unary_post_prec.v:
            unary_post_prec.v = PREC_TERM
        if Lex(cc) != TK_IDENT:
            LexExcept(cc, "Invalid class at ")
        if Btr(cc, "flags", CCf_FUN_EXP):
            ps.ptr2 -= 1
        cc.flags &= ~CCF_ARRAY
        r_tmpc = Ref(cc.hash_entry)
        Lex(cc)
        r_mode = Ref(PRS0_TYPECAST | PRS1_NULL)
        r_fun_ptr = Ref(None)
        tmpad2 = CArrayDim()
        tmpc = PrsType(cc, r_tmpc, r_mode, None, None, r_fun_ptr, None, tmpad2, 0)
        fun_ptr = r_fun_ptr.v
        if fun_ptr:
            PrsPopDeref(ps)
            cc.flags |= 1 << CCf_FUN_EXP
            PrsPush2(ps, fun_ptr)
            cm = COCMiscNew(cc, CMT_HASH_ENTRY)
            cm.h = fun_ptr
        _tmpad.v = tmpad2.next
        if _tmpad.v:
            cc.flags |= CCF_ARRAY
            tmpc = cls_add(tmpc, 1)
            cm = COCMiscNew(cc, CMT_ARRAY_DIM)
            cm.dim = _tmpad.v
        if not (cc.flags & (CCF_RAX | CCF_ARRAY)):
            tmpc = cls_add(tmpc, 1)
        tmpi = cc.coc.coc_head.last
        tmpi.ic_class = tmpc
        ICAdd(cc, IC_HOLYC_TYPECAST, was_paren, tmpc)
        if cc.token != _O(")"):
            LexExcept(cc, "Missing ')' at ")
        Lex(cc)
        return PE_UNARY_MODIFIERS
    if t == _O("["):
        if not unary_post_prec.v:
            unary_post_prec.v = PREC_TERM
        Lex(cc)
        tmpc = OptClassFwd(cc.coc.coc_head.last.ic_class)
        if not tmpc.ptr_stars_cnt:
            LexExcept(cc, "Not array or ptr ")
        if not (cc.flags & (CCF_ARRAY | CCF_RAX)):
            tmpc = OptClassFwd(cls_add(tmpc, -1))
            if not tmpc.ptr_stars_cnt:
                LexExcept(cc, "Not array or ptr ")
            ICAdd(cc, IC_DEREF + (PREC_UNARY_PRE << 16), 0, tmpc)
        tmpc1 = cls_add(tmpc, -1)
        tmpad1 = _tmpad.v
        if tmpad1:
            ICAdd(cc, IC_IMM_I64, I64(tmpad1.total_cnt * tmpc1.size), tmpc)
            _tmpad.v = tmpad1.next
            if _tmpad.v:
                old_flags = cc.flags
                if not PrsExpression(cc, None, False, ps):
                    throw(EXCEPT_COMPILER)
                cc.flags = (cc.flags & ~CCF_FUN_EXP) | (old_flags & CCF_FUN_EXP)
                if cc.token != _O("]"):
                    LexExcept(cc, "Missing ']' at ")
                Lex(cc)   # skip ]
                tmpi1 = cc.coc.coc_head.last
                tmpi1.ic_flags |= ICF_RES_TO_INT
                ICAdd(cc, IC_MUL, 0, tmpc)
                ICAdd(cc, IC_ADD, 0, tmpc)
                cc.flags |= CCF_RAX
                return PE_UNARY_MODIFIERS
        else:
            ICAdd(cc, IC_IMM_I64, tmpc1.size, tmpc)
        old_flags = cc.flags
        if not PrsExpression(cc, None, False, ps):
            throw(EXCEPT_COMPILER)
        cc.flags = (cc.flags & ~CCF_FUN_EXP) | (old_flags & CCF_FUN_EXP)
        if cc.token != _O("]"):
            LexExcept(cc, "Missing ']' at ")
        Lex(cc)   # skip ]
        tmpi1 = cc.coc.coc_head.last
        tmpi1.ic_flags |= ICF_RES_TO_INT
        ICAdd(cc, IC_MUL, 0, tmpc)
        ICAdd(cc, IC_ADD, 0, tmpc)
        cc.flags &= ~(CCF_RAX | CCF_ARRAY)
        return PE_UNARY_MODIFIERS
    if t in (TK_PLUS_PLUS, TK_MINUS_MINUS):
        if t == TK_PLUS_PLUS:
            cc.flags |= CCF_POSTINC
        else:
            cc.flags |= CCF_POSTDEC
        if not unary_post_prec.v:
            unary_post_prec.v = PREC_UNARY_POST
        Lex(cc)
        return PE_DEREFERENCE
    return PE_DEREFERENCE


def LexExpression2Bin(cc, _type=None):
    """LexExpression2Bin: compile the expression at cc; returns a
    MachineCode (or None) for the caller to Call().  `_type` is a Ref."""
    old_trace = Btr(cc, "flags", CCf_PASS_TRACE_PRESENT)
    COCPush(cc)
    COCInit(cc)
    if PrsExpression(cc, None, False):
        ICAdd(cc, IC_RETURN_VAL, 0, None)
        ICAdd(cc, IC_RET, 0, None)
        size = Ref(0)
        res = COCCompile(cc, size, None, _type)
    else:
        res = None
    COCPop(cc)
    BEqu(cc, "flags", CCf_PASS_TRACE_PRESENT, old_trace)
    return res


def IsLexExpression2Bin(cc, _machine_code):
    """Compile cc expression to bin.  `_machine_code` is a Ref."""
    _machine_code.v = LexExpression2Bin(cc)
    return ToBool(_machine_code.v)


def LexExpressionI64(cc):
    """Compile cc expression, forcing to I64 and eval."""
    t = Ref(RT_I64)
    machine_code = LexExpression2Bin(cc, t)
    if machine_code:
        res = Call(machine_code)
        if t.v == RT_F64:
            res = ToI64(i2f(res))
    else:
        res = 0
    return res


def LexExpressionF64(cc):
    """Compile cc expression, forcing to F64 and eval.  Returns a float."""
    t = Ref(RT_I64)
    machine_code = LexExpression2Bin(cc, t)
    if machine_code:
        res = Call(machine_code)
        if t.v != RT_F64:
            return ToF64(res)
        return i2f(res)
    return i2f(0)


def LexExpression(cc):
    """Compile cc expression and eval.  Might be I64 or F64 (bits)."""
    machine_code = LexExpression2Bin(cc)
    if machine_code:
        return Call(machine_code)
    return 0
