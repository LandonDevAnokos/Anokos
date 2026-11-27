"""x86-64 assignment, bit-test branches, queues, min/max, swaps and switch
jump tables: port of src/Compiler/BackC.TC.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from back_lib import SLASH_OP_DIV

sys_var_init_val = 0   # KernelB.TH sys_var_init_val (VarInit off in the build)


def _buf_addr(buf):
    """`buf` used as a number (U8 *): NULL is 0."""
    return buf.addr if buf else 0


def ICAndBranch(tmpi, rip, is_, buf, rip2):
    """ICAndBranch (BackC.TC): TEST and branch.

    `i` is a U64 in the original, so `I8_MIN<=i<=I8_MAX` is an unsigned
    compare that is never true: this branch never picks a short jump on
    its own (TempleOS bug, reproduced)."""
    if tmpi.arg1.type & MDF_IMM:
        swap = True
        arg1 = tmpi.arg2
        arg2 = tmpi.arg1
    else:
        swap = False
        arg1 = tmpi.arg1
        arg2 = tmpi.arg2

    if arg2.type & MDF_IMM and arg2.disp > U32_MAX:
        override = True
    else:
        override = False

    if (arg1.type & 0xFF) < (arg2.type & 0xFF):
        it = arg1.type & 0xFF
    else:
        it = arg2.type & 0xFF

    i = arg2.disp & M64
    if arg2.type & MDF_IMM and i <= U32_MAX:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg1.type, arg1.reg, arg1.disp, rip2)
        if i <= U8_MAX:
            ICU16(tmpi, (i << 8) + 0xA8)
        elif i <= U16_MAX:
            ICU32(tmpi, (i << 16) + 0xA900 + OC_OP_SIZE_PREFIX)
        else:
            ICU8(tmpi, 0xA9)
            ICU32(tmpi, i)
    else:
        t1 = MDF_REG + it
        d1 = 0
        if swap and not override:
            if arg1.type & MDF_REG:
                r1 = arg1.reg
                swap = True
            else:
                r1 = REG_RCX
                swap = False
            if arg2.type & MDF_REG:
                r2 = arg2.reg
                swap = False
            else:
                r2 = REG_RDX
            if swap:
                if not (arg1.type & MDF_REG) or r1 != arg1.reg:
                    ICMov(tmpi, MDF_REG + RT_I64, r1, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                if arg2.type & MDG_REG_DISP_SIB_RIP:
                    t1 = (arg2.type & MDG_MASK) + it
                    r2 = arg2.reg
                    d1 = arg2.disp
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, r2, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                i = ICModr1(r1, t1, r2, d1)
            else:
                if arg1.type & MDG_REG_DISP_SIB_RIP:
                    t1 = (arg1.type & MDG_MASK) + it
                    r1 = arg1.reg
                    d1 = arg1.disp
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, r1, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                if not (arg2.type & MDF_REG) or r2 != arg2.reg:
                    ICMov(tmpi, MDF_REG + RT_I64, r2, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                i = ICModr1(r2, t1, r1, d1)
        else:
            if arg2.type & MDF_REG:
                r2 = arg2.reg
                swap = False
            else:
                r2 = REG_RDX
                swap = True
            if arg1.type & MDF_REG:
                r1 = arg1.reg
                swap = True
            else:
                r1 = REG_RCX
            if override:
                swap = False
            if swap:
                if arg2.type & MDG_REG_DISP_SIB_RIP:
                    t1 = (arg2.type & MDG_MASK) + it
                    r2 = arg2.reg
                    d1 = arg2.disp
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, r2, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                if not (arg1.type & MDF_REG) or r1 != arg1.reg:
                    ICMov(tmpi, MDF_REG + RT_I64, r1, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                i = ICModr1(r1, t1, r2, d1)
            else:
                if not (arg2.type & MDF_REG) or r2 != arg2.reg:
                    ICMov(tmpi, MDF_REG + RT_I64, r2, 0, arg2.type, arg2.reg, arg2.disp, rip2)
                if arg1.type & MDG_REG_DISP_SIB_RIP:
                    t1 = (arg1.type & MDG_MASK) + it
                    r1 = arg1.reg
                    d1 = arg1.disp
                else:
                    ICMov(tmpi, MDF_REG + RT_I64, r1, 0, arg1.type, arg1.reg, arg1.disp, rip2)
                i = ICModr1(r2, t1, r1, d1)
        if it in (RT_I8, RT_U8):
            ICRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0x84)
        elif it in (RT_U16, RT_I16):
            ICOpSizeRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0x85)
        else:
            ICRex(tmpi, u8_at(i, 1))
            ICU16(tmpi, (u8_at(i, 2) << 8) + 0x85)
        ICModr2(tmpi, i, 0, d1, rip2)

    rip += tmpi.ic_cnt
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = ToBool(tmpi.ic_flags & ICF_SHORT_JMP)
    if not buf and lb.addr != INVALID_PTR:
        i = (lb.addr - (rip + 2)) & M64
        if lb.flags & CMF_POP_CMP:
            i = (i + 8) & M64
        if (I8_MIN & M64) <= i <= I8_MAX:   # U64 compare: never true
            short_jmp = True
    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += 8
        ICU16(tmpi, (i << 8) + u8_at(is_, 2))
    else:
        tmpi.ic_flags &= ~ICF_SHORT_JMP
        i = lb.addr - (rip + 6)
        if lb.flags & CMF_POP_CMP:
            i += 8
        ICU16(tmpi, u16_at(is_, 0))
        ICU32(tmpi, i)


def ICAssign(tmpi, rip):
    """ICAssign (BackC.TC).  Folds a preceding ADD_CONST of the pointer
    register into the store's displacement."""
    a1t = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        ICMov(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        if tmpi.res.type >> 8:
            ICMov(tmpi, (tmpi.res.type & MDG_MASK) + tmpi.arg1_type_pointed_to,
                  tmpi.res.reg, tmpi.res.disp,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        if tmpi.arg1.type & MDF_REG:
            tmpi1 = OptLag1(tmpi)
            if (not tmpi1 or tmpi1.ic_code != IC_ADD_CONST or
                    tmpi1.res.type != MDF_REG + RT_I64 or tmpi1.res.reg != tmpi.arg1.reg or
                    tmpi1.arg1.type != MDF_REG + RT_I64 or
                    tmpi1.arg1.reg != tmpi.arg1.reg or
                    ((tmpi.arg2.type & MDF_REG or tmpi.arg2.type & MDF_DISP) and
                     tmpi.arg2.reg == tmpi.arg1.reg) or
                    tmpi.res.type >> 8 or tmpi1.ic_flags & ~ICG_NO_CVT_MASK):
                ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to,
                      tmpi.arg1.reg, tmpi.arg1.disp,
                      tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
                if tmpi.res.type >> 8:
                    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            else:
                tmpi.ic_flags = ((tmpi.ic_flags | tmpi1.ic_flags) & ~ICF_CODE_FINAL) | ICF_DONT_RESTORE
                tmpi.arg1.disp = tmpi1.ic_data
                OptSetNOP1(tmpi1)   # This better not be last pass!
                ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to,
                      tmpi.arg1.reg, tmpi.arg1.disp,
                      tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            if tmpi.res.type >> 8:
                ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                      tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)


def ICBrBitOps(tmpi, rip, op, op_imm, is_, buf, rip2):
    """ICBrBitOps (BackC.TC): BT/BTS/BTR/BTC and branch on carry."""
    arg1 = tmpi.arg1
    arg2 = tmpi.arg2
    swapf = tmpi.ic_flags & ICF_SWAP
    if tmpi.ic_flags & ICF_BY_VAL:
        if (swapf and not (arg2.type & MDF_REG) and
                (not (arg2.type & MDF_IMM) or arg2.disp > 63)) or \
                (not swapf and arg2.type & MDF_IMM and arg2.disp < 64) or \
                arg2.type & MDF_STK:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg2.type, arg2.reg, arg2.disp, rip2)
            t2 = MDF_REG + RT_I64
            r2 = REG_RCX
            d2 = 0
        else:
            t2 = arg2.type
            if t2 & MDF_IMM and arg2.disp < 64:
                r2 = 0
            else:
                r2 = arg2.reg
            d2 = arg2.disp
        if (not swapf and not (arg1.type & MDF_REG) and
                (not (arg1.type & MDF_IMM) or arg1.disp > 63)) or \
                (swapf and arg1.type & MDF_IMM and arg1.disp < 64) or \
                arg1.type & MDF_STK:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip2)
            t1 = MDF_REG + RT_I64
            r1 = REG_RDX
            d1 = 0
        else:
            t1 = arg1.type
            if t1 & MDF_IMM and arg1.disp < 64:
                r1 = 0
            else:
                r1 = arg1.reg
            d1 = arg1.disp
    else:
        t1 = MDF_DISP + RT_I64
        t2 = MDF_DISP + RT_I64
        d1 = 0
        d2 = 0
        if arg2.type & MDF_REG:
            r2 = arg2.reg
        elif not swapf or not (arg2.type & MDF_IMM) or arg2.disp > 63:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg2.type, arg2.reg, arg2.disp, rip2)
            r2 = REG_RCX
        else:
            r2 = 0
        if arg1.type & MDF_REG:
            r1 = arg1.reg
        elif swapf or not (arg1.type & MDF_IMM) or arg1.disp > 63:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, arg1.type, arg1.reg, arg1.disp, rip2)
            r1 = REG_RDX
        else:
            r1 = 0
    if tmpi.ic_flags & ICF_LOCK and op != 0xA30F:
        ICU8(tmpi, OC_LOCK_PREFIX)
    if tmpi.ic_flags & ICF_SWAP:
        if arg2.type & MDF_IMM and arg2.disp < 32:
            if op == 0xA30F and arg2.disp < 8:
                t = (t1 & MDG_MASK) + RT_U8
                op_imm = 0xF6   # TEST
            else:
                t = (t1 & MDG_MASK) + RT_U32
        else:
            t = t1
        i = ICModr1(r2, t, r1, d1)
        arg1, arg2 = arg2, arg1
    else:
        if arg1.type & MDF_IMM and arg1.disp < 32:
            if op == 0xA30F and arg1.disp < 8:
                t = (t2 & MDG_MASK) + RT_U8
                op_imm = 0xF6   # TEST
            else:
                t = (t2 & MDG_MASK) + RT_U32
        else:
            t = t2
        i = ICModr1(r1, t, r2, d2)
    ICRex(tmpi, u8_at(i, 1))
    if op_imm == 0xF6:   # TEST
        ICU16(tmpi, (u8_at(i, 2) << 8) + op_imm)
        ICModr2(tmpi, i, 0, arg2.disp, rip2 + 1)
        ICU8(tmpi, 1 << arg1.disp)
        if is_ == 0x72820F:
            is_ = 0x75850F
        else:
            is_ = 0x74840F
    elif arg1.type & MDF_IMM and arg1.disp < 64:
        ICU24(tmpi, (u8_at(i, 2) << 16) + op_imm)
        ICModr2(tmpi, i, 0, arg2.disp, rip2 + 1)
        ICU8(tmpi, arg1.disp)
    else:
        ICU24(tmpi, (u8_at(i, 2) << 16) + op)
        ICModr2(tmpi, i, 0, arg2.disp, rip2)

    rip += tmpi.ic_cnt
    lb = OptLabelFwd(tmpi.ic_data)
    short_jmp = ToBool(tmpi.ic_flags & ICF_SHORT_JMP)
    if not buf and lb.addr != INVALID_PTR:
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += 8
        if I8_MIN <= i <= I8_MAX:
            short_jmp = True
    if short_jmp:
        tmpi.ic_flags |= ICF_SHORT_JMP
        i = lb.addr - (rip + 2)
        if lb.flags & CMF_POP_CMP:
            i += 8
        ICU16(tmpi, (i << 8) + u8_at(is_, 2))
    else:
        tmpi.ic_flags &= ~ICF_SHORT_JMP
        i = lb.addr - (rip + 6)
        if lb.flags & CMF_POP_CMP:
            i += 8
        ICU16(tmpi, u16_at(is_, 0))
        ICU32(tmpi, i)


def ICQueInit(tmpi, rip2):
    if tmpi.arg1.type == MDF_REG + RT_I64:
        r1 = tmpi.arg1.reg
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
        r1 = REG_RAX
    ICMov(tmpi, MDF_DISP + RT_I64, r1, 0, MDF_REG + RT_I64, r1, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r1, 8, MDF_REG + RT_I64, r1, 0, rip2)


def _que_args(tmpi, rip2):
    if tmpi.arg2.type == MDF_REG + RT_I64 and tmpi.arg2.reg != REG_RDX:
        r2 = tmpi.arg2.reg
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
        r2 = REG_RAX
    if tmpi.arg1.type == MDF_REG + RT_I64:
        r1 = tmpi.arg1.reg
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
        r1 = REG_RDX
    return r1, r2


def ICQueIns(tmpi, rip2):
    r1, r2 = _que_args(tmpi, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, MDF_DISP + RT_I64, r1, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r1, 0, MDF_REG + RT_I64, r2, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r2, 0, MDF_REG + RT_I64, REG_RBX, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r2, 8, MDF_REG + RT_I64, r1, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, REG_RBX, 8, MDF_REG + RT_I64, r2, 0, rip2)


def ICQueInsRev(tmpi, rip2):
    r1, r2 = _que_args(tmpi, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, MDF_DISP + RT_I64, r1, 8, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, REG_RBX, 0, MDF_REG + RT_I64, r2, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r2, 0, MDF_REG + RT_I64, r1, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r2, 8, MDF_REG + RT_I64, REG_RBX, 0, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, r1, 8, MDF_REG + RT_I64, r2, 0, rip2)


def ICQueRem(tmpi, rip2):
    if tmpi.arg1.type == MDF_REG + RT_I64:
        r1 = tmpi.arg1.reg
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
        r1 = REG_RAX
    ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, MDF_DISP + RT_I64, r1, 0, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_DISP + RT_I64, r1, 8, rip2)
    ICU24(tmpi, 0x1A8948)
    ICU32(tmpi, (8 << 24) + 0x538948)


def ICMinMax(tmpi, op, rip2):
    """ICMinMax (BackC.TC): CMP then CMOVcc (op is the CMOV opcode byte)."""
    i1 = 0x48
    if tmpi.arg2.type == MDF_REG + RT_I64 and tmpi.arg2.reg != REG_RAX:
        r1 = tmpi.arg2.reg
        if r1 > 7:
            i1 += 1
            r1 &= 7
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    else:
        if tmpi.arg1.reg == REG_RAX and tmpi.arg1.type & MDG_REG_DISP_SIB:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
            r1 = REG_RDX
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
            if tmpi.arg1.type == MDF_REG + RT_I64:
                r1 = tmpi.arg1.reg
                if r1 > 7:
                    i1 += 1
                    r1 &= 7
            else:
                r1 = REG_RDX
                ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0,
                      tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    ICU24(tmpi, 0xC03B00 + (r1 << 16) + i1)
    ICU32(tmpi, 0xC0000F00 + (op << 16) + (r1 << 24) + i1)


def ICSqr(tmpi, op, rip2):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    ICSlashOp(tmpi, MDF_REG + RT_I64, REG_RAX, 0, op, rip2)


def ICModU64(tmpi, rip2):
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
    if tmpi.arg1.reg != REG_RAX and tmpi.arg1.reg != REG_RDX and \
            tmpi.arg1.type & MDG_REG_DISP_SIB and (tmpi.arg1.type & 0xFF) >= RT_I64:
        t1 = tmpi.arg1.type
        r1 = tmpi.arg1.reg
        d1 = tmpi.arg1.disp
    else:
        t1 = MDF_REG + RT_I64
        r1 = REG_RBX
        d1 = 0
        ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + RT_I64, REG_RCX, 0, rip2)
    ICZero(tmpi, REG_RDX)
    ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_DIV, rip2)
    ICMov(tmpi, MDF_DISP + RT_I64, REG_RCX, 0, MDF_REG + RT_I64, REG_RAX, 0, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_REG + RT_I64, REG_RDX, 0, rip2)


def ICSwap(tmpi, rip2):
    if tmpi.arg1.type & MDF_REG:
        r1 = tmpi.arg1.reg
    else:
        r1 = REG_RAX
    if tmpi.arg2.type & MDF_REG:
        r2 = tmpi.arg2.reg
    else:
        r2 = REG_RAX
    if r1 == r2:
        if r1 == REG_RAX:
            r1 = REG_RBX
        else:
            r2 = REG_RAX
    ICMov(tmpi, MDF_REG + RT_I64, r2, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
    ICMov(tmpi, MDF_REG + RT_I64, r1, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    rt_ = {IC_SWAP_U8: RT_U8, IC_SWAP_U16: RT_U16, IC_SWAP_U32: RT_U32,
           IC_SWAP_I64: RT_U64}.get(tmpi.ic_code)
    if rt_ is not None:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, MDF_DISP + rt_, r1, 0, rip2)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, MDF_DISP + rt_, r2, 0, rip2)
        ICMov(tmpi, MDF_DISP + rt_, r2, 0, MDF_REG + RT_I64, REG_RCX, 0, rip2)
        ICMov(tmpi, MDF_DISP + rt_, r1, 0, MDF_REG + RT_I64, REG_RDX, 0, rip2)


def _single_bit(i):
    """`0<=bit==Bsr(i)` with bit=Bsf(i)."""
    bit = Bsf(i)
    return bit, (0 <= bit and bit == Bsr(i))


def ICAndEqu(tmpi, rip2):
    if tmpi.arg2.type & MDF_IMM and not (tmpi.arg1.type & MDF_STK) and \
            tmpi.ic_flags & ICF_RES_NOT_USED:
        i = ~tmpi.arg2.disp
        bit, ok = _single_bit(i)
        if ok:
            tmpi.arg2.disp = bit
            tmpi.arg2.reg = 0
            tmpi.arg1.type = (tmpi.arg1.type & MDG_MASK) + RT_I64
            ICBitOps(tmpi, tmpi.arg2, tmpi.arg1, tmpi, 0xB30F, 0x30BA0F, rip2)
            return
    ICAddSubEctEqu(tmpi, tmpi.arg1_type_pointed_to,
                   tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                   tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                   tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, 0x210425240423, rip2)


def ICOrEqu(tmpi, rip2):
    if tmpi.arg2.type & MDF_IMM and not (tmpi.arg1.type & MDF_STK) and \
            tmpi.ic_flags & ICF_RES_NOT_USED:
        i = tmpi.arg2.disp
        bit, ok = _single_bit(i)
        if ok and i > I8_MAX:
            tmpi.arg2.disp = bit
            tmpi.arg2.reg = 0
            tmpi.arg1.type = (tmpi.arg1.type & MDG_MASK) + RT_I64
            ICBitOps(tmpi, tmpi.arg2, tmpi.arg1, tmpi, 0xAB0F, 0x28BA0F, rip2)
            return
    ICAddSubEctEqu(tmpi, tmpi.arg1_type_pointed_to,
                   tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                   tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                   tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, 0x09010D0C010B, rip2)


def ICXorEqu(tmpi, rip2):
    if tmpi.arg2.type & MDF_IMM and not (tmpi.arg1.type & MDF_STK) and \
            tmpi.ic_flags & ICF_RES_NOT_USED:
        i = tmpi.arg2.disp
        bit, ok = _single_bit(i)
        if ok:
            tmpi.arg2.disp = bit
            tmpi.arg2.reg = 0
            tmpi.arg1.type = (tmpi.arg1.type & MDG_MASK) + RT_I64
            ICBitOps(tmpi, tmpi.arg2, tmpi.arg1, tmpi, 0xBB0F, 0x38BA0F, rip2)
            return
    ICAddSubEctEqu(tmpi, tmpi.arg1_type_pointed_to,
                   tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                   tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp,
                   tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, 0x310635340633, rip2)


def ICSwitch(tmpi, rip, nobound, cc, buf, rip2):
    """ICSwitch (BackC.TC): bound check, then an indirect jump through a
    jump table of 8/16/32-bit entries (ic_data is the CMT_JMP_TABLE
    CCodeMisc)."""
    if not (tmpi.arg1.type & MDF_REG) or (tmpi.arg1.reg & 7) == REG_RSP:
        r = REG_RDX
    else:
        r = tmpi.arg1.reg
    if nobound:
        ICMov(tmpi, MDF_REG + RT_I64, r, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
    else:
        if tmpi.arg2.type & MDF_IMM:
            j = tmpi.arg2.disp
            ICMov(tmpi, MDF_REG + RT_I64, r, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
            if I8_MIN <= j <= I8_MAX:
                i = 0xF88348 + ((r & 7) << 16)
                if r > 7:
                    i += 1
                ICU24(tmpi, i)
                ICU8(tmpi, j)
            elif I32_MIN <= j <= I32_MAX:
                i = 0xF88148 + ((r & 7) << 16)
                if r > 7:
                    i += 1
                ICU24(tmpi, i)
                ICU32(tmpi, j)
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                      tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
                i = 0xC13B48 + ((r & 7) << 19)
                if r > 7:
                    i += 4
                ICU24(tmpi, i)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip2)
            ICMov(tmpi, MDF_REG + RT_I64, r, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip2)
            i = 0xC13B48 + ((r & 7) << 19)
            if r > 7:
                i += 4
            ICU24(tmpi, i)

        rip += tmpi.ic_cnt
        lb = tmpi.ic_data.dft
        short_jmp = ToBool(tmpi.ic_flags & ICF_SHORT_JMP)
        if not buf and lb.addr != INVALID_PTR:
            i = lb.addr - (rip + 2)
            if I8_MIN <= i <= I8_MAX:
                short_jmp = True
        if short_jmp:
            tmpi.ic_flags |= ICF_SHORT_JMP
            ICU16(tmpi, ((lb.addr - (rip + 2)) << 8) + 0x73)
        else:
            tmpi.ic_flags &= ~ICF_SHORT_JMP
            ICU16(tmpi, 0x830F)
            ICU32(tmpi, lb.addr - (rip + 6))

    lb = tmpi.ic_data
    begin = lb.begin.addr
    if not buf and begin != INVALID_PTR:
        mn = I64_MAX
        mx = I64_MIN
        for i in range(lb.range):
            if lb.jmp_table[i].addr == INVALID_PTR:
                mn = I64_MIN
                mx = I64_MAX
                break
            else:
                j = lb.jmp_table[i].addr - begin
                mn = MinI64(mn, j)
                mx = MaxI64(mx, j)
        if I8_MIN <= mn <= mx <= I8_MAX:
            lb.flags |= CMF_I8_JMP_TABLE
        elif U8_MIN <= mn <= mx <= U8_MAX:
            lb.flags |= CMF_U8_JMP_TABLE
        elif I16_MIN <= mn <= mx <= I16_MAX:
            lb.flags |= CMF_I16_JMP_TABLE
        elif U16_MIN <= mn <= mx <= U16_MAX:
            lb.flags |= CMF_U16_JMP_TABLE

    if lb.flags & CMF_I8_JMP_TABLE:
        if r < 8:
            ICU8(tmpi, 0x48)
        else:
            ICU8(tmpi, 0x49)
        ICU24(tmpi, 0x98BE0F + ((r & 7) << 16))
        cnt = 1
    elif lb.flags & CMF_U8_JMP_TABLE:
        if r < 8:
            cnt = 2
        else:
            ICU8(tmpi, 0x49)
            cnt = 1
        ICU24(tmpi, 0x98B60F + ((r & 7) << 16))
    elif lb.flags & CMF_I16_JMP_TABLE:
        if r < 8:
            ICU8(tmpi, 0x48)
        else:
            ICU8(tmpi, 0x4A)
        ICU32(tmpi, 0x451CBF0F + ((r & 7) << 27))
        cnt = 0
    elif lb.flags & CMF_U16_JMP_TABLE:
        if r < 8:
            cnt = 1
        else:
            ICU8(tmpi, 0x4A)
            cnt = 0
        ICU32(tmpi, 0x451CB70F + ((r & 7) << 27))
    else:
        if r < 8:
            cnt = 2
        else:
            ICU8(tmpi, 0x42)
            cnt = 1
        ICU24(tmpi, 0x851C8B + ((r & 7) << 19))
    if buf and cc.flags & CCF_AOT_COMPILE:
        tmpa = CAOTAbsAddr()
        tmpa.next = cc.aotc.abss
        tmpa.type = AAT_ADD_U32
        cc.aotc.abss = tmpa
        tmpa.rip = rip2 + tmpi.ic_cnt
        ICU32(tmpi, lb.addr + cc.aotc.rip)
    else:
        ICU32(tmpi, lb.addr + _buf_addr(buf))

    if lb.flags & (CMF_I8_JMP_TABLE | CMF_U8_JMP_TABLE | CMF_I16_JMP_TABLE | CMF_U16_JMP_TABLE):
        ICU16(tmpi, 0xC381)   # ADD EBX,0x12345678
        if buf and cc.flags & CCF_AOT_COMPILE:
            tmpa = CAOTAbsAddr()
            tmpa.next = cc.aotc.abss
            tmpa.type = AAT_ADD_U32
            cc.aotc.abss = tmpa
            tmpa.rip = rip2 + tmpi.ic_cnt
            ICU32(tmpi, begin + cc.aotc.rip)
        else:
            ICU32(tmpi, begin + _buf_addr(buf))
    else:
        cnt += 6
    ICU16(tmpi, 0xE3FF)   # JMP EBX
    for i in range(cnt):   # Code must always shrink, not expand
        ICU8(tmpi, OC_NOP)
    tmpi.ic_flags &= ~ICF_CODE_FINAL


def ICLocalVarInit(tmpi):
    ICU24(tmpi, 0xC48B48)
    ICU16(tmpi, 0x5748)
    ICU24(tmpi, 0xF88B48)
    ICU24(tmpi, 0xC1C748)
    ICU32(tmpi, tmpi.ic_data)
    ICU16(tmpi, (sys_var_init_val << 8) + 0xB0)
    ICU24(tmpi, 0xAA48F3)
    ICU16(tmpi, 0x5F48)
