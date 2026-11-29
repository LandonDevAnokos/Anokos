"""x86-64 add, subtract, multiply, divide and shifts: port of
src/Compiler/BackA.TC.

TerryC precedence: `<<` and `&` bind tighter than `+`; the Python is
parenthesized to match.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
from back_lib import _set_u8


def ICAddEct(tmpi, t1, r1, d1, t2, r2, d2, t3, r3, d3, op, rip):
    """ICAddEct (BackA.TC): reg/mem binary op (ADD, OR, AND, XOR...) with
    `op` the r,r/m opcode byte."""
    res_reg = REG_RAX
    swap = False
    if r3 != res_reg:
        swap = not swap
        t2, t3 = t3, t2
        r2, r3 = r3, r2
        d2, d3 = d3, d2
    if (t2 & 0xFF) >= RT_I64 and r2 != res_reg and t2 & MDG_REG_DISP_SIB_RIP:
        if t1 & MDF_REG and not (r2 == r1 and t2 & MDG_REG_DISP_SIB):
            res_reg = r1
        ICMov(tmpi, MDF_REG + RT_I64, res_reg, 0, t3, r3, d3, rip)
        i = ICModr1(res_reg, t2, r2, d2)
        if tmpi.ic_flags & ICF_LOCK:
            ICU8(tmpi, OC_LOCK_PREFIX)
        ICRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + op)
        ICModr2(tmpi, i, 0, d2, rip)
    else:
        if t2 & MDF_REG:
            tmp = r2
        else:
            tmp = REG_RCX
        if t1 & MDF_REG:
            res_reg = r1
        if tmp == res_reg:
            res_reg = REG_RDX
        if swap:
            if r3 == tmp and t3 & MDG_REG_DISP_SIB:
                tmp = REG_RCX
            ICMov(tmpi, MDF_REG + RT_I64, tmp, 0, t2, r2, d2, rip)
            ICMov(tmpi, MDF_REG + RT_I64, res_reg, 0, t3, r3, d3, rip)
        else:
            if r2 == res_reg and t2 & MDG_REG_DISP_SIB:
                res_reg = REG_RDX
            ICMov(tmpi, MDF_REG + RT_I64, res_reg, 0, t3, r3, d3, rip)
            ICMov(tmpi, MDF_REG + RT_I64, tmp, 0, t2, r2, d2, rip)
        i = 0x48
        if res_reg > 7:
            i += 4
        if tmp > 7:
            i += 1
        if tmpi.ic_flags & ICF_LOCK:
            ICU8(tmpi, OC_LOCK_PREFIX)
        ICU24(tmpi, 0xC00000 + i + ((tmp & 7) << 16) + ((res_reg & 7) << 19) + (op << 8))
    ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, res_reg, 0, rip)


def ICAddSubEctImm(tmpi, t1, r1, d1, t2, r2, d2, d, op, rip):
    """ICAddSubEctImm (BackA.TC): op with an immediate.  op.u8[0] is the
    r,r/m opcode, op.u8[1] the /digit of the imm form."""
    if u8_at(op, 0) == 0x2B:
        op = 0x0003
        d = -d
    if t1 & MDF_REG:
        if not (t2 & MDF_REG):
            ICMov(tmpi, t1, r1, d1, t2, r2, d2, rip)
            t2 = t1
            r2 = r1
            d2 = d1
        if r1 == r2:
            if r1 > 7:
                i = 0x49
            else:
                i = 0x48
            o0 = u8_at(op, 0)
            if not d and o0 in (0x03, 0x2B, 0x33, 0x0B):
                return
            elif d == 1 and o0 == 0x03:
                ICU24(tmpi, 0xC0FF00 + (u8_at(op, 1) << 19) + i + ((r1 & 7) << 16))
                return
            elif d == -1 and o0 == 0x03:
                ICU24(tmpi, 0xC8FF00 + i + ((r1 & 7) << 16))
                return
            elif I8_MIN <= d <= I8_MAX:
                ICU24(tmpi, 0xC08300 + (u8_at(op, 1) << 19) + i + ((r1 & 7) << 16))
                ICU8(tmpi, d)
                return
            elif I32_MIN <= d <= I32_MAX:
                ICU24(tmpi, 0xC08100 + (u8_at(op, 1) << 19) + i + ((r1 & 7) << 16))
                ICU32(tmpi, d)
                return
        if u8_at(op, 0) == 0x03 and I32_MIN <= d <= I32_MAX and \
                not Bt(cmp.non_ptr_vars_mask, r2):
            i = ICModr1(r1, MDF_DISP + RT_I64, r2, d)
            i = _set_u8(i, 1, u8_at(i, 1) | 0x48)
            ICU24(tmpi, (u8_at(i, 2) << 16) + 0x8D00 + u8_at(i, 1))
            ICModr2(tmpi, i, 0, d, rip)
            return
    m = Bsr(t1)
    if m in (MDf_REG, MDf_DISP, MDf_SIB, MDf_RIP_DISP32):
        if t1 != t2 or r1 != r2 or d1 != d2:
            ICMov(tmpi, t1, r1, d1, t2, r2, d2, rip)
            t2 = t1
            r2 = r1
            d2 = d1
        o0 = u8_at(op, 0)
        if not d and o0 in (0x03, 0x2B, 0x33, 0x0B):
            return
        if o0 == 0x03 and d == -1:   # add -1
            op = _set_u8(op, 1, 1)   # Decrement slash val
        if o0 == 0x03 and (d == 1 or d == -1):   # Add
            i = ICModr1(u8_at(op, 1), t1, r1, d1)
            if not (t1 & MDF_REG) and tmpi.ic_flags & ICF_LOCK:
                ICU8(tmpi, OC_LOCK_PREFIX)
            raw = t1 & 0xFF
            if raw in (RT_I8, RT_U8):
                ICRex(tmpi, u8_at(i, 1))
                ICU16(tmpi, (u8_at(i, 2) << 8) + 0xFE)
            elif raw in (RT_I16, RT_U16):
                ICOpSizeRex(tmpi, u8_at(i, 1))
                ICU16(tmpi, (u8_at(i, 2) << 8) + 0xFF)
            else:
                ICRex(tmpi, u8_at(i, 1))
                ICU16(tmpi, (u8_at(i, 2) << 8) + 0xFF)
            ICModr2(tmpi, i, 0, d1, rip)
            return
        if I8_MIN <= d <= I8_MAX or (t1 & (RTG_MASK - RTF_UNSIGNED)) == RT_I8:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_IMM_U8 + u8_at(op, 1), rip + 1)
            ICU8(tmpi, d)
            return
        if I32_MIN <= d <= I32_MAX or (t1 & 0xFF) < RT_I64:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_IMM_U32 + u8_at(op, 1), rip)
            if (t1 & (RTG_MASK - RTF_UNSIGNED)) == RT_I16:
                ICU16(tmpi, d)
            else:
                ICU32(tmpi, d)
            return
    elif m == MDf_STK:
        ICAddSubEctImm(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t2, r2, d2, d, op, rip)
        ICPushRegs(tmpi, 1 << REG_RAX)
        return
    ICAddEct(tmpi, t1, r1, d1, MDF_IMM + RT_I64, 0, d, t2, r2, d2, u8_at(op, 0), rip)


def ICSub(tmpi, t1, r1, d1, t2, r2, d2, t3, r3, d3, rip):
    """ICSub (BackA.TC)."""
    i = 0x48
    op = 0x2B
    swap = False
    if r3 != REG_RAX:
        swap = True
        t2, t3 = t3, t2
        r2, r3 = r3, r2
        d2, d3 = d3, d2
    if (t2 & 0xFF) >= RT_I64 and (r2 & 0xFF) != REG_RAX and \
            (not (t2 & MDF_SIB) or (u8_at(r2, 1) & 15) != REG_RAX) and t2 & MDG_REG_DISP_SIB_RIP:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t3, r3, d3, rip)
        if not swap:
            op = 0x03
            ICU24(tmpi, 0xD8F748)
        i = ICModr1(REG_RAX, t2, r2, d2)
        if tmpi.ic_flags & ICF_LOCK:
            ICU8(tmpi, OC_LOCK_PREFIX)
        ICRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + op)
        ICModr2(tmpi, i, 0, d2, rip)
        ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, REG_RAX, 0, rip)
    else:
        if not (t3 & MDF_REG) or (t3 & 0xFF) < RT_I64:
            if swap:
                swap = False
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t3, r3, d3, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
                r2 = REG_RAX
                r3 = REG_RCX
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t3, r3, d3, rip)
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
                r3 = REG_RAX
                r2 = REG_RCX
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
            r2 = REG_RCX
        if swap:
            op = 0x03
            ICU24(tmpi, 0xD9F748)
        if r3 > 7:
            i += 1
        if r2 > 7:
            i += 4
        if tmpi.ic_flags & ICF_LOCK:
            ICU8(tmpi, OC_LOCK_PREFIX)
        ICU24(tmpi, 0xC00000 + i + ((r3 & 7) << 16) + ((r2 & 7) << 19) + (op << 8))
        ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, r2, 0, rip)


def _imul_imm(tmpi, i, j, r):
    if I8_MIN <= i <= I8_MAX:
        ICU32(tmpi, (i << 24) + 0x6B00 + j + ((r & 7) << 16) + ((r & 7) << 19))
    else:
        ICU24(tmpi, 0x6900 + j + ((r & 7) << 16) + ((r & 7) << 19))
        ICU32(tmpi, i)


def ICMul(tmpi, rip):
    """ICMul (BackA.TC)."""
    r = REG_RAX
    r2 = 0
    if tmpi.arg1.type & MDF_IMM:
        arg1 = tmpi.arg2
        arg2 = tmpi.arg1
        alt = True
    else:
        arg1 = tmpi.arg1
        arg2 = tmpi.arg2
        alt = False
    i = arg2.disp
    if not (tmpi.ic_class.raw_type & RTF_UNSIGNED) and \
            arg2.type & MDF_IMM and I32_MIN <= i <= I32_MAX:
        if tmpi.res.type == MDF_REG + RT_I64:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  arg1.type, arg1.reg, arg1.disp, rip)
            r = tmpi.res.reg
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg1.type, arg1.reg, arg1.disp, rip)
        if r > 7:
            j = 0xC0004D
        else:
            j = 0xC00048
        _imul_imm(tmpi, i, j, r)
    else:
        if tmpi.ic_class.raw_type & RTF_UNSIGNED:
            i = 0xE0F748
        else:
            i = 0xE8F748
        if alt:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, arg1.type, arg1.reg, arg1.disp, rip)
            r2 = REG_RCX
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, arg2.type, arg2.reg, arg2.disp, rip)
            if not (arg1.type & MDF_REG) or (arg1.type & 0xFF) < RT_I64:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                      arg1.type, arg1.reg, arg1.disp, rip)
                r2 = REG_RCX
            else:
                r2 = arg1.reg
        if r2 > 7:
            i += 1
            r2 &= 7
        ICU24(tmpi, i + (r2 << 16))
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, r, 0, rip)


def ICMulEqu(tmpi, rip):
    """ICMulEqu (BackA.TC)."""
    i = tmpi.arg2.disp
    r = REG_RAX
    a1t = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if not (tmpi.ic_class.raw_type & RTF_UNSIGNED) and \
            tmpi.arg2.type & MDF_IMM and I32_MIN <= i <= I32_MAX:
        if tmpi.ic_flags & ICF_BY_VAL:
            if tmpi.arg1.type == MDF_REG + RT_I64:
                r = tmpi.arg1.reg
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                      a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            if r > 7:
                j = 0xC0004D
            else:
                j = 0xC00048
            _imul_imm(tmpi, i, j, r)
            ICMov(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, MDF_REG + RT_I64, r, 0, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
                  MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0, rip)
            r = REG_RBX
            if I8_MIN <= i <= I8_MAX:
                ICU32(tmpi, (i << 24) + 0xDB6B48)
            else:
                ICU24(tmpi, 0xDB6948)
                ICU32(tmpi, i)
            ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0,
                  MDF_REG + RT_I64, REG_RBX, 0, rip)
    else:
        if tmpi.ic_class.raw_type & RTF_UNSIGNED:
            i = 0xE3F748
        else:
            i = 0xEBF748
        if tmpi.ic_flags & ICF_BY_VAL:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
                  a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICU24(tmpi, i)
            ICMov(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, MDF_REG + RT_I64, REG_RAX, 0, rip)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                  tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
                  tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
                  MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0, rip)
            ICU24(tmpi, i)
            ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RCX, 0,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
    if tmpi.res.type >> 8:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_REG + RT_I64, r, 0, rip)


def _div_core(tmpi):
    if tmpi.ic_class.raw_type & RTF_UNSIGNED:
        ICZero(tmpi, REG_RDX)
        ICU24(tmpi, 0xF1F748)
    else:
        ICU16(tmpi, 0x9948)
        ICU24(tmpi, 0xF9F748)


def ICDiv(tmpi, rip):
    """ICDiv (BackA.TC)."""
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    _div_core(tmpi)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICDivEqu(tmpi, is_mod, rip):
    """ICDivEqu (BackA.TC)."""
    a1t = (tmpi.arg1.type & MDG_MASK) + tmpi.arg1_type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
              a1t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        _div_core(tmpi)
        if is_mod:
            ICMov(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, MDF_REG + RT_I64, REG_RDX, 0, rip)
        else:
            ICMov(tmpi, a1t, tmpi.arg1.reg, tmpi.arg1.disp, MDF_REG + RT_I64, REG_RAX, 0, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
              tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        # dangerous might clobber RBX in Mov, but it doesn't
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + tmpi.arg1_type_pointed_to,
              REG_RBX, 0, rip)
        _div_core(tmpi)
        if is_mod:
            ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RBX, 0,
                  MDF_REG + RT_I64, REG_RDX, 0, rip)
        else:
            ICMov(tmpi, MDF_DISP + tmpi.arg1_type_pointed_to, REG_RBX, 0,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)
    if tmpi.res.type >> 8:
        if is_mod:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RDX, 0, rip)
        else:
            ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
                  MDF_REG + RT_I64, REG_RAX, 0, rip)


def ICMod(tmpi, rip):
    """ICMod (BackA.TC)."""
    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
          tmpi.arg2.type, tmpi.arg2.reg, tmpi.arg2.disp, rip)
    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
          tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    _div_core(tmpi)
    ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
          MDF_REG + RT_I64, REG_RDX, 0, rip)


def ICAddSubEctEqu(tmpi, type_pointed_to, t1, r1, d1, t2, r2, d2, t3, r3, d3, op, rip):
    """ICAddSubEctEqu (BackA.TC): `x op= y`.  op packs opcode bytes:
    u8[0] r,r/m form, u8[2]/u8[3] AL/EAX-imm forms, u8[4] /digit,
    u8[5] r/m,r form."""
    res_reg = 0
    tp = (t2 & MDG_MASK) + type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        if t3 & MDF_IMM:
            ICAddSubEctImm(tmpi, tp, r2, d2, tp, r2, d2, d3, op, rip)
            if t1 >> 8:
                ICMov(tmpi, t1, r1, d1, tp, r2, d2, rip)
            return
        else:
            done = False
            if type_pointed_to >= RT_I64:
                if not (t1 >> 8) and t2 & MDG_REG_DISP_SIB_RIP:
                    if t3 & MDF_REG:
                        tmp = r3
                    else:
                        tmp = REG_RCX
                        ICMov(tmpi, MDF_REG + RT_I64, tmp, 0, t3, r3, d3, rip)
                    i = ICModr1(tmp, tp, r2, d2)
                    if tmpi.ic_flags & ICF_LOCK:
                        ICU8(tmpi, OC_LOCK_PREFIX)
                    ICRex(tmpi, u8_at(i, 1))
                    ICU16(tmpi, (u8_at(i, 2) << 8) + u8_at(op, 5))
                    ICModr2(tmpi, i, 0, d2, rip)
                    return
                if (t3 & 0xFF) >= RT_I64 and t3 & MDG_REG_DISP_SIB_RIP:
                    if t2 & MDF_REG:
                        res_reg = r2
                    else:
                        res_reg = REG_RCX
                        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
                    i = ICModr1(res_reg, (t3 & MDG_MASK) + type_pointed_to, r3, d3)
                    if tmpi.ic_flags & ICF_LOCK:
                        ICU8(tmpi, OC_LOCK_PREFIX)
                    ICRex(tmpi, u8_at(i, 1))
                    ICU16(tmpi, (u8_at(i, 2) << 8) + u8_at(op, 0))
                    ICModr2(tmpi, i, 0, d3, rip)
                    ICMov(tmpi, tp, r2, d2, MDF_REG + RT_I64, res_reg, 0, rip)
                    done = True
            if not done:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t3, r3, d3, rip)
                if t2 & MDF_REG and r2 != REG_RAX:
                    res_reg = r2
                else:
                    res_reg = REG_RCX
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, tp, r2, d2, rip)
                if tmpi.ic_flags & ICF_LOCK:
                    ICU8(tmpi, OC_LOCK_PREFIX)
                if res_reg > 7:
                    ICU8(tmpi, 0x4C)
                else:
                    ICU8(tmpi, 0x48)
                ICU16(tmpi, 0xC000 + u8_at(op, 0) + ((res_reg & 7) << 11))
                ICMov(tmpi, tp, r2, d2, MDF_REG + RT_I64, res_reg, 0, rip)
    else:
        done = False
        if t3 & MDF_IMM and u8_at(op, 2):
            if not u32_at(d3, 1):
                if tmpi.ic_flags & ICF_RES_NOT_USED and t2 & MDF_REG and (d3 & M64) <= I8_MAX:
                    ICSlashOp(tmpi, MDF_DISP + type_pointed_to, r2, 0, 0x838000 + u8_at(op, 4), rip)
                    ICU8(tmpi, d3)
                    done = True
                elif u8_at(op, 2) == 0x24:   # AND
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                          MDF_DISP + type_pointed_to, REG_RCX, 0, rip)
                    res_reg = REG_RAX
                    if tmpi.ic_flags & ICF_LOCK:
                        ICU8(tmpi, OC_LOCK_PREFIX)
                    ICU16(tmpi, (u8_at(op, 3) << 8) + 0x40)
                    ICU32(tmpi, d3)
                    ICMov(tmpi, MDF_DISP + type_pointed_to, REG_RCX, 0,
                          MDF_REG + RT_I64, res_reg, 0, rip)
                    done = True
                elif type_pointed_to < RT_I64:   # OR/XOR
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
                    ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0,
                          MDF_DISP + type_pointed_to, REG_RCX, 0, rip)
                    res_reg = REG_RAX
                    if tmpi.ic_flags & ICF_LOCK:
                        ICU8(tmpi, OC_LOCK_PREFIX)
                    if u16_at(d3, 1):
                        ICU16(tmpi, (u8_at(op, 3) << 8) + 0x40)
                        ICU32(tmpi, d3)
                    elif u8_at(d3, 1):
                        ICU24(tmpi, (u8_at(op, 3) << 16) + 0x4000 + OC_OP_SIZE_PREFIX)
                        ICU16(tmpi, d3)
                    else:
                        ICU16(tmpi, (u8_at(op, 2) << 8) + 0x40)
                        ICU8(tmpi, d3)
                    ICMov(tmpi, MDF_DISP + type_pointed_to, REG_RCX, 0,
                          MDF_REG + RT_I64, res_reg, 0, rip)
                    done = True
        if not done:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, t3, r3, d3, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, rip)
            ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0,
                  MDF_DISP + type_pointed_to, REG_RCX, 0, rip)
            res_reg = REG_RBX
            if tmpi.ic_flags & ICF_LOCK:
                ICU8(tmpi, OC_LOCK_PREFIX)
            ICU8(tmpi, 0x48)
            ICU16(tmpi, 0xC000 + u8_at(op, 0) + ((res_reg & 7) << 11))
            ICMov(tmpi, MDF_DISP + type_pointed_to, REG_RCX, 0,
                  MDF_REG + RT_I64, res_reg, 0, rip)
    if t1 >> 8:
        ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, res_reg, 0, rip)


def ICShift(tmpi, t1, r1, d1, t2, r2, d2, t3, r3, d3, us, is_, rip):
    """ICShift (BackA.TC).  us/is: u16[0] imm8 form, u16[1] CL form,
    u16[2] by-1 form (unsigned/signed)."""
    i = 0x48
    if tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED:
        is_ = us
    if t1 & MDF_REG:
        res_reg = r1
        if res_reg > 7:
            i += 1
    else:
        res_reg = REG_RAX
    if t3 & MDF_IMM:
        ICMov(tmpi, MDF_REG + RT_I64, res_reg, 0, t2, r2, d2, rip)
        if d3 == 1:
            ICU24(tmpi, i + (u16_at(is_, 2) << 8) + ((res_reg & 7) << 16))
        else:
            ICU24(tmpi, i + (u16_at(is_, 0) << 8) + ((res_reg & 7) << 16))
            ICU8(tmpi, d3)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t3, r3, d3, rip)
        ICMov(tmpi, MDF_REG + RT_I64, res_reg, 0, t2, r2, d2, rip)
        ICU24(tmpi, i + (u16_at(is_, 1) << 8) + ((res_reg & 7) << 16))
    ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, res_reg, 0, rip)


def ICShiftEqu(tmpi, type_pointed_to, t1, r1, d1, t2, r2, d2, t3, r3, d3, us, is_, rip):
    """ICShiftEqu (BackA.TC)."""
    if tmpi.ic_class.raw_type & RTF_UNSIGNED or tmpi.ic_flags & ICF_USE_UNSIGNED:
        is_ = us
    tp = (t2 & MDG_MASK) + type_pointed_to
    if tmpi.ic_flags & ICF_BY_VAL:
        if not (t3 & MDF_IMM):
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t3, r3, d3, rip)
        if t2 & MDF_REG:
            res_reg = r2
        else:
            res_reg = REG_RAX
            ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, tp, r2, d2, rip)
        if res_reg > 7:
            ICU8(tmpi, 0x49)
        else:
            ICU8(tmpi, 0x48)
        if t3 & MDF_IMM:
            if d3 == 1:
                ICU16(tmpi, u16_at(is_, 2) + ((res_reg & 7) << 8))
            else:
                ICU16(tmpi, u16_at(is_, 0) + ((res_reg & 7) << 8))
                ICU8(tmpi, d3)
        else:
            ICU16(tmpi, u16_at(is_, 1) + ((res_reg & 7) << 8))
        ICMov(tmpi, tp, r2, d2, MDF_REG + RT_I64, res_reg, 0, rip)
    else:
        if not (t3 & MDF_IMM):
            ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t3, r3, d3, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RDX, 0, t2, r2, d2, rip)
        ICMov(tmpi, MDF_REG + RT_I64, REG_RAX, 0, MDF_DISP + type_pointed_to, REG_RDX, 0, rip)
        res_reg = REG_RAX
        ICU8(tmpi, 0x48)
        if t3 & MDF_IMM:
            if d3 == 1:
                ICU16(tmpi, u16_at(is_, 2) + ((res_reg & 7) << 8))
            else:
                ICU16(tmpi, u16_at(is_, 0) + ((res_reg & 7) << 8))
                ICU8(tmpi, d3)
        else:
            ICU16(tmpi, u16_at(is_, 1) + ((res_reg & 7) << 8))
        ICMov(tmpi, MDF_DISP + type_pointed_to, REG_RDX, 0, MDF_REG + RT_I64, res_reg, 0, rip)
    if t1 >> 8:
        ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, res_reg, 0, rip)
