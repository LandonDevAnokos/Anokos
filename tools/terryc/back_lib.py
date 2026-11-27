"""x86-64 code generation helpers: port of src/Compiler/BackLib.TC.

Machine code for one intermediate code is appended to `tmpi.ic_body` (a
bytearray) at `tmpi.ic_cnt`.  `tmpi.ic_last_start` marks the start of the
last instruction, which ICMov and ICAddRSP use to drop redundant moves and
merge stack adjustments.

TerryC precedence note: `<<` binds tighter than `+` and `&` tighter than
`+`, so `0xC0+r<<3+r2` is `0xC0+(r<<3)+r2`; the Python here is
parenthesized accordingly.
"""
import struct

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403

MODR_REG = 0
MODR_INDIRECT_REG = 1
MODR_D8_INDIRECT_REG = 2
MODR_D32_INDIRECT_REG = 3
MODR_SIB_INDIRECT_REG = 4
MODR_SIB_D8_INDIRECT_REG = 5
MODR_SIB_D32_INDIRECT_REG = 6
MODR_RIP_REL = 7
MODR_RIP_REL_IMM_U32 = 8

SLASH_OP_INC = 0x0003000000FFFE00
SLASH_OP_DEC = 0x052B000000FFFE01
SLASH_OP_NOT = 0x0000000000F7F602
SLASH_OP_NEG = 0x0000000000F7F603
SLASH_OP_IMM_U8 = 0x0000000000838000
SLASH_OP_IMM_U32 = 0x0000000000818300
SLASH_OP_MUL = 0x0000000000F7F604
SLASH_OP_IMUL = 0x0000000000F7F605
SLASH_OP_DIV = 0x0000000000F7F606
SLASH_OP_MOV = 0x0000000000898800
SLASH_OP_MOV_IMM = 0x0000000000C7C600
SLASH_OP_PUSH = 0x0000000000FFFF06
SLASH_OP_POP = 0x00000000008F8F00
SLASH_OP_FADD = 0x0000C1DE01DCDC00
SLASH_OP_FSUB = 0x0000E9DE01DCDC04
SLASH_OP_FSUBR = 0x0000E1DE01DCDC05
SLASH_OP_FMUL = 0x0000C9DE01DCDC01
SLASH_OP_FDIV = 0x0000F9DE01DCDC06
SLASH_OP_FDIVR = 0x0000F1DE01DCDC07
SLASH_OP_FLD = 0x0000000001DDDD00
SLASH_OP_FSTP = 0x0000000001DDDD03
SLASH_OP_FISTTP = 0x0000000001DDDD01
SLASH_OP_FILD = 0x0000000001DFDF05

# Kernel F64 constants (KernelA.TH: pi, log2_10, ...) compared by
# ICBuiltInFloatConst.
_F_PI = i2f(0x400921FB54442D18)
_F_LOG2_10 = i2f(0x400A934F0979A371)
_F_LOG2_E = i2f(0x3FF71547652B82FE)
_F_LOG10_2 = i2f(0x3FD34413509F79FF)
_F_LOGE_2 = i2f(0x3FE62E42FEFA39EF)

# A pointer passed where a register number is expected (ICNot and
# ICTestAndBranch call ICModr1(tmpi,...)): heap pointers are 8-aligned and
# >7, so ICModr1 sees "reg 8": REX.R set, reg field 0.
_PTR_AS_REG = 8

__export__ = [n for n in list(globals()) if n.startswith(("MODR_", "SLASH_OP_"))]


def _set_u8(v, k, b):
    """`v.u8[k]=b`"""
    return (v & ~(0xFF << (8 * k))) | ((b & 0xFF) << (8 * k))


def _icw(tmpi, val, nwrite, nadv):
    """Write `nwrite` little-endian bytes of val at ic_cnt, advance nadv."""
    body = tmpi.ic_body
    c = tmpi.ic_cnt
    b = (val & ((1 << (8 * nwrite)) - 1)).to_bytes(nwrite, "little")
    end = min(c + nwrite, len(body))
    body[c:end] = b[:end - c]
    tmpi.ic_cnt = c + nadv


def ICU8(tmpi, b):
    tmpi.ic_body[tmpi.ic_cnt] = b & 0xFF
    tmpi.ic_cnt += 1


def ICRex(tmpi, b):
    b &= 0xFF
    if b:
        tmpi.ic_body[tmpi.ic_cnt] = b
        tmpi.ic_cnt += 1


def ICOpSizeRex(tmpi, b):
    tmpi.ic_body[tmpi.ic_cnt] = OC_OP_SIZE_PREFIX
    tmpi.ic_cnt += 1
    b &= 0xFF
    if b:
        tmpi.ic_body[tmpi.ic_cnt] = b
        tmpi.ic_cnt += 1


def ICU16(tmpi, w):
    _icw(tmpi, w, 2, 2)


def ICU24(tmpi, d):
    """Writes extra harmless overhanging byte."""
    _icw(tmpi, d, 4, 3)


def ICU32(tmpi, d):
    _icw(tmpi, d, 4, 4)


def ICU64(tmpi, q):
    _icw(tmpi, q, 8, 8)


class _BodyView:
    """ic_body indexed like TerryC memory: index -1 is the byte before
    ic_body in CIntermediateCode (arg1_type_pointed_to)."""
    __slots__ = ("t",)

    def __init__(self, t):
        self.t = t

    def __getitem__(self, k):
        if k < 0:
            return self.t.arg1_type_pointed_to & 0xFF if k == -1 else 0
        return self.t.ic_body[k]


def _body_i8(tmpi, k):
    return I8(tmpi.ic_body[k])


def _body_i32(tmpi, k):
    """`tmpi->ic_body[k](I32)`: a typecast lvalue reads 4 bytes."""
    b = bytes(tmpi.ic_body[k:k + 4]).ljust(4, b"\0")
    return struct.unpack("<i", b)[0]


def ICAddRSP(tmpi, i, optimize=True):
    """ICAddRSP (BackLib.TC): ADD/SUB RSP,imm, merged with a previous
    adjustment when possible."""
    if optimize:
        tmpil1 = tmpi
        if tmpi.ic_last_start < 0 and not tmpi.ic_cnt:
            tmpil1 = OptLag1(tmpi)
            if tmpil1 and tmpil1.ic_last_start < 0:
                tmpil1 = None
        if tmpil1:
            j = tmpil1.ic_cnt
            body = _BodyView(tmpil1)
            if tmpil1.ic_last_start == j - 4 and body[j - 3] == 0x83 and body[j - 4] == 0x48:
                if body[j - 2] == 0xEC:
                    j = -_body_i8(tmpil1, j - 1)
                elif body[j - 2] == 0xC4:
                    j = _body_i8(tmpil1, j - 1)
                else:
                    j = 0
            elif tmpil1.ic_last_start == j - 7 and body[j - 6] == 0x81 and body[j - 7] == 0x48:
                if body[j - 5] == 0xEC:
                    j = -_body_i32(tmpil1, j - 4)
                elif body[j - 5] == 0xC4:
                    j = _body_i32(tmpil1, j - 4)
                else:
                    j = 0
            else:
                j = 0
            if j:
                if tmpi is tmpil1:
                    tmpi.ic_cnt = tmpi.ic_last_start
                    i += j
                elif not (tmpi.ic_flags & ICF_PREV_DELETED):
                    tmpil1.ic_flags |= ICF_DEL_PREV_INS
                    tmpi.ic_flags = (tmpi.ic_flags & ~ICF_CODE_FINAL) | ICF_PREV_DELETED
                    i += j
    last_start = tmpi.ic_cnt
    if i > 0:
        if i <= I8_MAX:
            ICU32(tmpi, 0xC48348 + (i << 24))
        elif i <= I32_MAX:
            ICU24(tmpi, 0xC48148)
            ICU32(tmpi, i)
        else:
            throw(EXCEPT_COMPILER)
    elif i < 0:
        i = -i
        if i <= I8_MAX:
            ICU32(tmpi, 0xEC8348 + (i << 24))
        elif i <= I32_MAX:
            ICU24(tmpi, 0xEC8148)
            ICU32(tmpi, i)
        else:
            throw(EXCEPT_COMPILER)
    if optimize and tmpi.ic_cnt > last_start:
        tmpi.ic_last_start = last_start


def ICModr1(r, t2, r2, d2):
    """ICModr1 (BackLib.TC): res.u8[0] is the MODR_ type, u8[1] REX,
    u8[2] ModR/M, u8[3] SIB."""
    typ = 0
    sib = 0
    modr = 0
    raw = t2 & 0xFF
    rex = 0x40 if raw < RT_I64 else 0x48
    if r > 7:
        rex += 4
        r &= 7
    m = Bsr(t2)
    if m == MDf_REG:
        if r2 > 7:
            rex += 1
            r2 &= 7
        modr = 0xC0 + (r << 3) + r2
        typ = MODR_REG
        if rex == 0x40 and (raw >= RT_I16 or (r < 4 and r2 < 4)):
            rex = 0
    elif m == MDf_DISP:
        if r2 > 7:
            rex += 1
            r2 &= 7
        if not d2 and r2 != REG_RBP:
            modr = (r << 3) + r2
            typ = MODR_INDIRECT_REG
        elif I8_MIN <= d2 <= I8_MAX:
            modr = 0x40 + (r << 3) + r2
            typ = MODR_D8_INDIRECT_REG
        else:
            modr = 0x80 + (r << 3) + r2
            typ = MODR_D32_INDIRECT_REG
        if rex == 0x40 and (raw >= RT_I16 or r < 4):
            rex = 0
    elif m == MDf_SIB:
        b0 = r2 & 0xFF
        b1 = (r2 >> 8) & 0xFF
        if 7 < b0 < REG_NONE:
            rex += 1
        if (b1 & 15) > 7:
            rex += 2
        if b0 == REG_NONE:
            sib = 5 + ((b1 & 7) << 3) + (b1 & 0xC0)
            modr = 4 + (r << 3)
            typ = MODR_SIB_D32_INDIRECT_REG
        else:
            sib = (b0 & 7) + ((b1 & 7) << 3) + (b1 & 0xC0)
            if not d2 and (b0 & 7) != REG_RBP:
                modr = 4 + (r << 3)
                typ = MODR_SIB_INDIRECT_REG
            elif I8_MIN <= d2 <= I8_MAX:
                modr = 0x44 + (r << 3)
                typ = MODR_SIB_D8_INDIRECT_REG
            else:
                modr = 0x84 + (r << 3)
                typ = MODR_SIB_D32_INDIRECT_REG
        if rex == 0x40 and (raw >= RT_I16 or r < 4):
            rex = 0
    elif m == MDf_RIP_DISP32:
        modr = 0x05 + (r << 3)
        typ = MODR_RIP_REL
        if rex == 0x40 and (raw >= RT_I16 or r < 4):
            rex = 0
    return (typ & 0xFF) | (rex & 0xFF) << 8 | (modr & 0xFF) << 16 | (sib & 0xFF) << 24


def ICModr2(tmpi, i, t=0, d=0, rip=0):
    """ICModr2 (BackLib.TC): the SIB byte and displacement after ModR/M."""
    typ = i & 0xFF
    if typ == MODR_REG or typ == MODR_INDIRECT_REG:
        pass
    elif typ == MODR_D8_INDIRECT_REG:
        ICU8(tmpi, d)
    elif typ == MODR_D32_INDIRECT_REG:
        ICU32(tmpi, d)
    elif typ == MODR_SIB_INDIRECT_REG:
        ICU8(tmpi, u8_at(i, 3))
    elif typ == MODR_SIB_D8_INDIRECT_REG:
        ICU8(tmpi, u8_at(i, 3))
        ICU8(tmpi, d)
    elif typ == MODR_SIB_D32_INDIRECT_REG:
        ICU8(tmpi, u8_at(i, 3))
        ICU32(tmpi, d)
    elif typ == MODR_RIP_REL_IMM_U32 or typ == MODR_RIP_REL:
        if typ == MODR_RIP_REL_IMM_U32:
            raw = t & 0xFF
            if raw in (RT_I8, RT_U8):
                d -= 1
            elif raw in (RT_I16, RT_U16):
                d -= 2
            else:
                d -= 4
        ICU32(tmpi, d - (rip + 4 + tmpi.ic_cnt))
        tmpi.ic_flags &= ~ICF_CODE_FINAL


def ICSlashOp(tmpi, t1, r1, d1, op, rip):
    """ICSlashOp (BackLib.TC): an instruction with a /digit opcode."""
    if t1 & MDF_REG and not u8_at(op, 3):
        t1 = (t1 & (MDG_MASK | RTF_UNSIGNED)) + RT_I64  # Set to 64 bit,preserving unsigned
    i = ICModr1(u8_at(op, 0), t1, r1, d1)
    if tmpi.ic_flags & ICF_LOCK and not (t1 & MDF_REG) and \
            (op & ~7) != SLASH_OP_MOV and op != SLASH_OP_MOV_IMM:
        ICU8(tmpi, OC_LOCK_PREFIX)
    raw = t1 & 0xFF
    if raw in (RT_I8, RT_U8):
        ICRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + u8_at(op, 1))
    elif raw in (RT_I16, RT_U16):
        ICOpSizeRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + u8_at(op, 2))
    else:
        if u8_at(i, 1) != 0x48 or not u8_at(op, 3):
            ICRex(tmpi, u8_at(i, 1))
        ICU16(tmpi, (u8_at(i, 2) << 8) + u8_at(op, 2))
    if (i & 0xFF) == MODR_RIP_REL and (op == SLASH_OP_MOV_IMM or (op & ~7) == SLASH_OP_IMM_U32):
        i = _set_u8(i, 0, MODR_RIP_REL_IMM_U32)
    ICModr2(tmpi, i, t1, d1, rip)


def ICPush(tmpi, t1, r1, d1, rip):
    """ICPush (BackLib.TC)."""
    m = Bsr(t1)
    if m == MDf_REG:
        if r1 > 7:
            ICU16(tmpi, 0x5049 + ((r1 & 7) << 8))
        else:
            ICU8(tmpi, 0x50 + r1)
        return
    elif m == MDf_IMM:
        if I8_MIN <= d1 <= I8_MAX:
            ICU16(tmpi, 0x6A + (d1 << 8))
        elif I32_MIN <= d1 <= I32_MAX:
            ICU8(tmpi, 0x68)
            ICU32(tmpi, d1)
        else:
            ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, t1, r1, d1, rip)
            ICU8(tmpi, 0x50 + REG_RBX)
        return
    elif m == MDf_STK:
        return
    elif m in (MDf_DISP, MDf_SIB, MDf_RIP_DISP32):
        if (t1 & 0xFF) in (RT_I64, RT_U64, RT_F64):
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_PUSH, rip)
            return
    ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, t1, r1, d1, rip)
    ICU16(tmpi, 0x5048 + (REG_RBX << 8))


def ICPushRegs(tmpi, mask):
    for i in range(REG_REGS_NUM):
        if Bt(mask, i):
            if i > 7:
                ICU16(tmpi, 0x5049 + ((i & 7) << 8))
            else:
                ICU8(tmpi, 0x50 + i)


def ICPop(tmpi, t1, r1, d1, rip):
    """ICPop (BackLib.TC)."""
    m = Bsr(t1)
    if m == MDf_REG:
        if r1 > 7:
            ICU16(tmpi, 0x5849 + ((r1 & 7) << 8))
        else:
            ICU8(tmpi, 0x58 + r1)
    elif m in (MDf_DISP, MDf_RIP_DISP32, MDf_SIB):
        if (t1 & 0xFF) < RT_I64:
            ICU8(tmpi, 0x58 + REG_RBX)
            ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, REG_RBX, 0, rip)
        else:
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_POP, rip)
    elif m in (MDf_STK, MDf_IMM):
        ICU8(tmpi, 0x58 + REG_RBX)
        ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, REG_RBX, 0, rip)
    else:
        ICAddRSP(tmpi, 8)


def ICPopRegs(tmpi, mask):
    for i in range(REG_REGS_NUM - 1, -1, -1):
        if Bt(mask, i):
            if i > 7:
                ICU16(tmpi, 0x5849 + ((i & 7) << 8))
            else:
                ICU8(tmpi, 0x58 + i)


def ICZero(tmpi, r):
    """XOR r,r"""
    if r > 7:
        r &= 7
        ICU24(tmpi, 0xC0334D + (r << 16) + (r << 19))
    else:
        ICU16(tmpi, 0xC033 + (r << 8) + (r << 11))


def ICTest(tmpi, r):
    """TEST r,r"""
    i = 0xC08548
    if r > 7:
        i += 5
        r &= 7
    ICU24(tmpi, i + (r << 16) + (r << 19))


def ICBuiltInFloatConst(d):
    """Returns 2-byte opcode for FLD const or zero."""
    if not d:
        return 0xEED9
    elif d == 1.0:
        return 0xE8D9
    elif GetOption(OPTf_NO_BUILTIN_CONST):
        return 0
    elif d == _F_PI:
        return 0xEBD9
    elif d == _F_LOG2_10:
        return 0xE9D9
    elif d == _F_LOG2_E:
        return 0xEAD9
    elif d == _F_LOG10_2:
        return 0xECD9
    elif d == _F_LOGE_2:
        return 0xEDD9
    return 0


def _mov_redundant(tmpi, tmpil1, cnt1, last_start, t1, t2):
    """The redundant-move check at ICMov's move_done.  True means
    `goto move_redundant`."""
    s1 = tmpil1.ic_last_start
    b1_rex = tmpil1.ic_body[s1]
    b2_rex = tmpi.ic_body[last_start]
    if not ((b1_rex & 0x48) == 0x48 and (b2_rex & 0x48) == 0x48):
        return False
    i = 1
    while i < cnt1:
        b1 = tmpil1.ic_body[s1 + i]
        b2 = tmpi.ic_body[last_start + i]
        if b1 == b2:
            if i == 1 and (b2 == 0x89 or b2 == 0x8B):
                b1_modr = tmpil1.ic_body[s1 + 2]
                b1_r1 = (b1_modr & 7) + (Bt(b1_rex, 0) << 3)
                b1_r2 = ((b1_modr >> 3) & 7) + (Bt(b1_rex, 2) << 3)
                b2_modr = tmpi.ic_body[last_start + 2]
                b2_r1 = (b2_modr & 7) + (Bt(b2_rex, 0) << 3)
                b2_r2 = ((b2_modr >> 3) & 7) + (Bt(b2_rex, 2) << 3)
                if cnt1 == 3 and (b2_modr & 0xC0) == 0xC0:
                    if b2_r1 == b2_r2:
                        return True
                    if (b1_modr & 0xC0) == 0xC0:
                        if b1_r1 == b2_r2 and b2_r1 == b1_r2:
                            return True
                elif b1_rex != b2_rex or b1_r1 == b1_r2 or (t1 | t2) & MDF_SIB:
                    break
            elif b1_rex != b2_rex:
                break
        elif i != 1:
            break
        elif b2 != 0x89 and b2 != 0x8B:
            break
        else:
            b1_modr = tmpil1.ic_body[s1 + 2]
            b1_r1 = (b1_modr & 7) + (Bt(b1_rex, 0) << 3)
            b1_r2 = ((b1_modr >> 3) & 7) + (Bt(b1_rex, 2) << 3)
            b2_modr = tmpi.ic_body[last_start + 2]
            b2_r1 = (b2_modr & 7) + (Bt(b2_rex, 0) << 3)
            b2_r2 = ((b2_modr >> 3) & 7) + (Bt(b2_rex, 2) << 3)
            if cnt1 == 3 and (b2_modr & 0xC0) == 0xC0:
                if b2_r1 == b2_r2:
                    return True
                if (b1 == 0x89 and b2 == 0x8B) or (b1 == 0x8B and b2 == 0x89):
                    if (b1_modr & 0xC0) == 0xC0:
                        if (b1_r1 == b2_r1 and b1_r2 == b2_r2) or (b1_r1 == b2_r2 and b2_r1 == b1_r2):
                            return True
                    if b1_rex != b2_rex:
                        break
                else:
                    break
            elif b1_r1 == b1_r2 or (t1 | t2) & MDF_SIB or b1_rex != b2_rex or \
                    not ((b1 == 0x89 and b2 == 0x8B) or (b1 == 0x8B and b2 == 0x89)):
                break
        i += 1
    return i == cnt1


def ICMov(tmpi, t1, r1, d1, t2, r2, d2, rip):
    """ICMov (BackLib.TC): move between any two operands, dropping the move
    if it repeats or undoes the previous instruction."""
    last_start = tmpi.ic_cnt
    old_lock = Btr(tmpi, "ic_flags", ICf_LOCK)
    m = Bsr(t1)
    if m == MDf_REG:
        if t2 & MDF_IMM:
            if not d2:
                ICZero(tmpi, r1)
            elif 0 <= d2 <= U8_MAX:
                ICZero(tmpi, r1)
                if r1 > 7:
                    ICU24(tmpi, (d2 << 16) + ((0xB0 + (r1 & 7)) << 8) + 0x41)
                elif r1 > 3:
                    ICU24(tmpi, (d2 << 16) + ((0xB0 + r1) << 8) + 0x40)
                else:
                    ICU16(tmpi, (d2 << 8) + 0xB0 + r1)
            elif I8_MIN <= d2 < 0:
                if r1 > 7:
                    r1 &= 7
                    ICU24(tmpi, (d2 << 16) + ((0xB0 + r1) << 8) + 0x41)
                    ICU32(tmpi, 0xC0BE0F4D + (r1 << 24) + (r1 << 27))
                else:
                    if r1 > 3:
                        ICU24(tmpi, (d2 << 16) + ((0xB0 + r1) << 8) + 0x40)
                    else:
                        ICU16(tmpi, (d2 << 8) + 0xB0 + r1)
                    ICU32(tmpi, 0xC0BE0F48 + (r1 << 24) + (r1 << 27))
            elif 0 <= d2 <= U32_MAX:
                if r1 > 7:
                    r1 &= 7
                    ICU16(tmpi, ((0xB8 + r1) << 8) + 0x41)
                    ICU32(tmpi, d2)
                else:
                    ICU8(tmpi, 0xB8 + r1)
                    ICU32(tmpi, d2)
            elif I32_MIN <= d2 < 0:
                if r1 > 7:
                    r1 &= 7
                    ICU16(tmpi, ((0xB8 + r1) << 8) + 0x41)
                    ICU32(tmpi, d2)
                    ICU24(tmpi, 0xC0634D + (r1 << 16) + (r1 << 19))
                else:
                    ICU8(tmpi, 0xB8 + r1)
                    ICU32(tmpi, d2)
                    ICU24(tmpi, 0xC06348 + (r1 << 16) + (r1 << 19))
            else:
                i = 0xB848
                if r1 > 7:
                    i += 1
                    r1 &= 7
                ICU16(tmpi, i + (r1 << 8))
                ICU64(tmpi, d2)
        elif t2 & MDF_STK:
            ICPop(tmpi, t1, r1, d1, rip)
        elif not (r1 == r2 and t2 & MDF_REG):   # else goto move_done
            if t2 & MDF_REG:
                t2 = MDF_REG + RT_I64
            i = ICModr1(r1, t2, r2, d2)
            if (t2 & 0xFF) != RT_U32:
                i |= 0x4800
            ICRex(tmpi, u8_at(i, 1))
            raw = t2 & 0xFF
            if raw == RT_I8:
                ICU24(tmpi, (u8_at(i, 2) << 16) + 0xBE0F)
            elif raw == RT_I16:
                ICU24(tmpi, (u8_at(i, 2) << 16) + 0xBF0F)
            elif raw == RT_I32:
                ICU16(tmpi, (u8_at(i, 2) << 8) + 0x63)
            elif raw == RT_U8:
                ICU24(tmpi, (u8_at(i, 2) << 16) + 0xB60F)
            elif raw == RT_U16:
                ICU24(tmpi, (u8_at(i, 2) << 16) + 0xB70F)
            else:
                ICU16(tmpi, (u8_at(i, 2) << 8) + 0x8B)
            ICModr2(tmpi, i, 0, d2, rip)
    elif m == MDf_STK:
        if tmpi.ic_flags & ICF_PUSH_CMP:
            ICPopRegs(tmpi, 1 << REG_RBX)
        if (t1 & 0xFF) < (t2 & 0xFF):
            ICPush(tmpi, (t2 & MDG_MASK) + (t1 & 0xFF), r2, d2, rip)
        else:
            ICPush(tmpi, t2, r2, d2, rip)
        if tmpi.ic_flags & ICF_PUSH_CMP:
            ICPushRegs(tmpi, 1 << REG_RBX)
    elif m in (MDf_DISP, MDf_RIP_DISP32, MDf_SIB):
        if t2 & MDF_IMM and ((t1 & 0xFF) < RT_I64 or (I32_MIN <= d2 <= I32_MAX)):
            ICSlashOp(tmpi, t1, r1, d1, SLASH_OP_MOV_IMM, rip)
            raw = t1 & 0xFF
            if raw in (RT_I8, RT_U8):
                ICU8(tmpi, d2)
            elif raw in (RT_I16, RT_U16):
                ICU16(tmpi, d2)
            else:
                ICU32(tmpi, d2)
        else:
            if t2 & MDF_REG:
                ICSlashOp(tmpi, t1, r1, d1, r2 + SLASH_OP_MOV, rip)
            else:
                ICMov(tmpi, MDF_REG + RT_I64, REG_RBX, 0, t2, r2, d2, rip)
                ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, REG_RBX, 0, rip)
    # move_done:
    if not ((t1 | t2) & (MDF_STK | MDF_RIP_DISP32)):
        tmpil1 = tmpi
        if tmpi.ic_last_start < 0:
            tmpil1 = OptLag1(tmpi)
            if tmpil1 and tmpil1.ic_last_start < 0:
                tmpil1 = None
        if tmpil1:
            if tmpil1 is tmpi:
                cnt1 = last_start - tmpil1.ic_last_start
            else:
                if not (tmpil1.ic_flags & ICF_CODE_FINAL):
                    tmpi.ic_flags &= ~ICF_CODE_FINAL
                if last_start:
                    cnt1 = 0
                else:
                    cnt1 = tmpil1.ic_cnt - tmpil1.ic_last_start
            cnt2 = tmpi.ic_cnt - last_start
            if cnt1 and cnt1 == cnt2:
                if _mov_redundant(tmpi, tmpil1, cnt1, last_start, t1, t2):
                    tmpi.ic_cnt = last_start   # move_redundant
    if tmpi.ic_cnt > last_start > tmpi.ic_last_start:
        tmpi.ic_last_start = last_start
    BEqu(tmpi, "ic_flags", ICf_LOCK, old_lock)


def ICLea(tmpi, t1, r1, d1, t2, r2, d2, cc, buf, rip):
    """ICLea (BackLib.TC)."""
    m = Bsr(t1)
    if m == MDf_REG:
        i = ICModr1(r1, t2, r2, d2)
        i = _set_u8(i, 1, u8_at(i, 1) | 0x48)
        ICU24(tmpi, (u8_at(i, 2) << 16) + 0x8D00 + u8_at(i, 1))
        ICModr2(tmpi, i, 0, d2, rip)
        return
    if m == MDf_STK and t2 & MDF_RIP_DISP32:
        ICU8(tmpi, 0x68)
        ICU32(tmpi, d2)
        if cc.flags & CCF_AOT_COMPILE and buf and not (cc.flags & CCF_NO_ABSS):
            tmpa = CAOTAbsAddr()
            tmpa.next = cc.aotc.abss
            tmpa.type = AAT_ADD_U32
            cc.aotc.abss = tmpa
            tmpa.rip = rip + tmpi.ic_cnt - 4
        tmpi.ic_flags &= ~ICF_CODE_FINAL
        return
    # default (and MDf_STK falling through)
    ICLea(tmpi, MDF_REG + RT_I64, REG_RCX, 0, t2, r2, d2, cc, buf, rip)
    ICMov(tmpi, t1, r1, d1, MDF_REG + RT_I64, REG_RCX, 0, rip)


def ICDeref(tmpi, rip):
    """ICDeref (BackLib.TC)."""
    t = tmpi.res.type & 0xFF
    if t > tmpi.arg1_type_pointed_to:
        t = tmpi.arg1_type_pointed_to
    if tmpi.arg1.type & MDF_REG:
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_DISP + t, tmpi.arg1.reg, tmpi.arg1.disp, rip)
    else:
        ICMov(tmpi, MDF_REG + RT_I64, REG_RCX, 0,
              tmpi.arg1.type, tmpi.arg1.reg, tmpi.arg1.disp, rip)
        ICMov(tmpi, tmpi.res.type, tmpi.res.reg, tmpi.res.disp,
              MDF_DISP + t, REG_RCX, 0, rip)
