"""AArch64 instruction encoders: port of src/Compiler/Arm64Lib.TC.

Shared by the ARM64 code generator (back_arm64.py, BackArm64.TC) and the
ARM64 assembler (asm_arm64.py, AsmArm64.TC).  Also the AOT helpers
A64AOTAlign/A64AOTRead32/A64AOTWrite32, the PC-relative patcher
A64PatchRel (AsmResolve) and A64ImageWrite, which writes an ARM64 boot
image instead of a BIN file (Cmp in CMain.TC).

All encoders return the instruction word as a non-negative int (U32);
A64LSImm returns -1 when the offset doesn't fit, as in TerryC.
"""
import struct

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403

__export__ = [
    "A64_SP", "A64_ZR", "A64_FP", "A64_LR", "A64_IP0", "A64_IP1", "A64_T0", "A64_T1",
    "A64_T2", "A64_T3",
    "A64C_EQ", "A64C_NE", "A64C_HS", "A64C_LO", "A64C_MI", "A64C_PL", "A64C_VS",
    "A64C_VC", "A64C_HI", "A64C_LS", "A64C_GE", "A64C_LT", "A64C_GT", "A64C_LE", "A64C_AL",
    "A64LS_STRB", "A64LS_LDRB", "A64LS_LDRSB", "A64LS_STRH", "A64LS_LDRH", "A64LS_LDRSH",
    "A64LS_STRW", "A64LS_LDRW", "A64LS_LDRSW", "A64LS_STRX", "A64LS_LDRX",
    "A64OP_ADD", "A64OP_SUB", "A64OP_AND", "A64OP_ORR", "A64OP_EOR", "A64OP_ORN",
    "A64OP_BIC", "A64OP_ADDS", "A64OP_SUBS", "A64OP_ANDS", "A64OP_LSLV", "A64OP_LSRV",
    "A64OP_ASRV", "A64OP_RORV", "A64OP_UDIV", "A64OP_SDIV", "A64OP_SBFM", "A64OP_BFM",
    "A64OP_UBFM", "A64OP_FMUL", "A64OP_FDIV", "A64OP_FADD", "A64OP_FSUB", "A64OP_FABS",
    "A64OP_FNEG", "A64OP_FSQRT",
    "A64SR_NZCV", "A64SR_DAIF", "A64SR_TPIDR_EL0", "A64SR_TPIDRRO_EL0", "A64SR_TPIDR_EL1",
    "A64SR_CNTVCT_EL0", "A64SR_CNTFRQ_EL0",
    "A64_NOP", "A64_ISB", "A64_DSB_SY", "A64_DSB_ISH", "A64_DMB_ISH",
    "IET_A64_B26", "IET_A64_B19", "IET_A64_B14", "IET_A64_ADR21", "IET_A64_ADRP",
    "IET_A64_FIRST",
]

# AArch64 register numbers. 31 is SP or XZR depending on the instruction.
A64_SP = 31
A64_ZR = 31
A64_FP = 29
A64_LR = 30
A64_IP0 = 16   # Scratch: addresses
A64_IP1 = 17   # Scratch: addresses, big offsets
A64_T0 = 19    # Scratch: arg1
A64_T1 = 20    # Scratch: arg2
A64_T2 = 21    # Scratch: result
A64_T3 = 22    # Scratch

# Condition codes
A64C_EQ, A64C_NE, A64C_HS, A64C_LO, A64C_MI, A64C_PL, A64C_VS, A64C_VC = range(8)
A64C_HI, A64C_LS, A64C_GE, A64C_LT, A64C_GT, A64C_LE, A64C_AL = range(8, 15)

# Load/store "unscaled immediate" (LDUR/STUR family) opcodes.
A64LS_STRB = 0x38000000
A64LS_LDRB = 0x38400000
A64LS_LDRSB = 0x38800000
A64LS_STRH = 0x78000000
A64LS_LDRH = 0x78400000
A64LS_LDRSH = 0x78800000
A64LS_STRW = 0xB8000000
A64LS_LDRW = 0xB8400000
A64LS_LDRSW = 0xB8800000
A64LS_STRX = 0xF8000000
A64LS_LDRX = 0xF8400000


def A64Reg(r):
    """TerryC/x86 register number to AArch64 register number: X0-X15,
    except RSP->SP and RBP->X29."""
    if r == REG_RSP:
        return A64_SP
    if r == REG_RBP:
        return A64_FP
    return r & 15


def A64LoadOp(raw_type):
    if raw_type == RT_I8:
        return A64LS_LDRSB
    if raw_type == RT_U8:
        return A64LS_LDRB
    if raw_type == RT_I16:
        return A64LS_LDRSH
    if raw_type == RT_U16:
        return A64LS_LDRH
    if raw_type == RT_I32:
        return A64LS_LDRSW
    if raw_type == RT_U32:
        return A64LS_LDRW
    return A64LS_LDRX


def A64StoreOp(raw_type):
    if raw_type in (RT_I8, RT_U8):
        return A64LS_STRB
    if raw_type in (RT_I16, RT_U16):
        return A64LS_STRH
    if raw_type in (RT_I32, RT_U32):
        return A64LS_STRW
    return A64LS_STRX


def A64LSSize(op):
    """log2 of the access size of a load/store opcode."""
    return (op >> 30) & 3


def A64LSImm(op, t, n, d):
    """op t,[n,d] with an offset the instruction can hold, or -1."""
    sz = A64LSSize(op)
    if d >= 0 and not (d & ((1 << sz) - 1)) and (d >> sz) < 4096:   # Scaled unsigned 12 bit
        return op | 0x01000000 | ((d >> sz) << 10) | (n << 5) | t
    if -256 <= d <= 255:   # Unscaled signed 9 bit
        return op | ((d & 0x1FF) << 12) | (n << 5) | t
    return -1


def A64LSReg(op, t, n, m):
    """op t,[n,m]"""
    return U32(op | 0x00206800 | (m << 16) | (n << 5) | t)


def A64LSPre(op, t, n, d):
    """op t,[n,d]!  (d in -256..255)"""
    return U32(op | 0xC00 | ((d & 0x1FF) << 12) | (n << 5) | t)


def A64LSPost(op, t, n, d):
    """op t,[n],d  (d in -256..255)"""
    return U32(op | 0x400 | ((d & 0x1FF) << 12) | (n << 5) | t)


def A64AddImm(d, n, imm12, sub=False, shift12=False):
    """ADD/SUB d,n,imm12{,LSL 12}. d and n may be SP."""
    res = 0x91000000
    if sub:
        res = 0xD1000000
    if shift12:
        res |= 0x400000
    return U32(res | ((imm12 & 0xFFF) << 10) | (n << 5) | d)


def A64AddExt(d, n, m, sub=False):
    """ADD/SUB d,n,m,UXTX. d and n may be SP, m may not."""
    res = 0x8B206000
    if sub:
        res = 0xCB206000
    return U32(res | (m << 16) | (n << 5) | d)


def A64Alu(op, d, n, m, lsl=0):
    """Shifted register ALU forms: op d,n,m,LSL lsl. No SP."""
    return U32(op | (m << 16) | ((lsl & 63) << 10) | (n << 5) | d)


A64OP_ADD = 0x8B000000
A64OP_SUB = 0xCB000000
A64OP_AND = 0x8A000000
A64OP_ORR = 0xAA000000
A64OP_EOR = 0xCA000000
A64OP_ORN = 0xAA200000
A64OP_BIC = 0x8A200000
A64OP_ADDS = 0xAB000000
A64OP_SUBS = 0xEB000000
A64OP_ANDS = 0xEA000000

A64OP_LSLV = 0x9AC02000
A64OP_LSRV = 0x9AC02400
A64OP_ASRV = 0x9AC02800
A64OP_RORV = 0x9AC02C00
A64OP_UDIV = 0x9AC00800
A64OP_SDIV = 0x9AC00C00


def A64DP2(op, d, n, m):
    """Two-source data processing: LSLV LSRV ASRV RORV UDIV SDIV"""
    return U32(op | (m << 16) | (n << 5) | d)


def A64Madd(d, n, m, a, sub=False):
    """d=a+n*m (or a-n*m)"""
    res = 0x9B000000
    if sub:
        res |= 0x8000
    return U32(res | (m << 16) | (a << 10) | (n << 5) | d)


def A64Umulh(d, n, m, is_signed=False):
    res = 0x9BC07C00
    if is_signed:
        res = 0x9B407C00
    return U32(res | (m << 16) | (n << 5) | d)


def A64Bfm(op, d, n, immr, imms):
    """SBFM 0x93400000 BFM 0xB3400000 UBFM 0xD3400000"""
    return U32(op | ((immr & 63) << 16) | ((imms & 63) << 10) | (n << 5) | d)


A64OP_SBFM = 0x93400000
A64OP_BFM = 0xB3400000
A64OP_UBFM = 0xD3400000


def A64LslImm(d, n, s):
    s &= 63
    return A64Bfm(A64OP_UBFM, d, n, (64 - s) & 63, 63 - s)


def A64LsrImm(d, n, s):
    return A64Bfm(A64OP_UBFM, d, n, s & 63, 63)


def A64AsrImm(d, n, s):
    return A64Bfm(A64OP_SBFM, d, n, s & 63, 63)


def A64Movz(d, imm16, hw=0):
    return U32(0xD2800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | d)


def A64Movn(d, imm16, hw=0):
    return U32(0x92800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | d)


def A64Movk(d, imm16, hw=0):
    return U32(0xF2800000 | ((hw & 3) << 21) | ((imm16 & 0xFFFF) << 5) | d)


def A64MovReg(d, n):
    """MOV d,n. Either may be SP (uses ADD #0), otherwise ORR d,XZR,n."""
    if d == A64_SP or n == A64_SP:
        return A64AddImm(d, n, 0)
    return A64Alu(A64OP_ORR, d, A64_ZR, n)


def A64Cset(d, cond):
    """CSINC d,XZR,XZR,!cond"""
    return U32(0x9A9F07E0 | ((cond ^ 1) << 12) | d)


def A64Csel(d, n, m, cond):
    return U32(0x9A800000 | (m << 16) | (cond << 12) | (n << 5) | d)


def A64Csneg(d, n, m, cond):
    return U32(0xDA800400 | (m << 16) | (cond << 12) | (n << 5) | d)


def A64CmpImm(n, imm12):
    """SUBS XZR,n,imm12 (n may be SP)"""
    return U32(0xF1000000 | ((imm12 & 0xFFF) << 10) | (n << 5) | A64_ZR)


def A64CmnImm(n, imm12):
    """ADDS XZR,n,imm12"""
    return U32(0xB1000000 | ((imm12 & 0xFFF) << 10) | (n << 5) | A64_ZR)


def A64Cmp(n, m):
    return A64Alu(A64OP_SUBS, A64_ZR, n, m)


def A64Tst(n, m):
    return A64Alu(A64OP_ANDS, A64_ZR, n, m)


# Branches. Offsets are byte offsets from the branch instruction.
def A64B(off):
    return U32(0x14000000 | ((off >> 2) & 0x3FFFFFF))


def A64Bl(off):
    return U32(0x94000000 | ((off >> 2) & 0x3FFFFFF))


def A64Bcond(cond, off):
    return U32(0x54000000 | (((off >> 2) & 0x7FFFF) << 5) | cond)


def A64Cbz(t, off, nz=False):
    res = 0xB4000000
    if nz:
        res = 0xB5000000
    return U32(res | (((off >> 2) & 0x7FFFF) << 5) | t)


def A64Tbz(t, bit, off, nz=False):
    res = 0x36000000
    if nz:
        res = 0x37000000
    return U32(res | ((bit & 32) << 26) | ((bit & 31) << 19) | (((off >> 2) & 0x3FFF) << 5) | t)


def A64Br(n):
    return U32(0xD61F0000 | (n << 5))


def A64Blr(n):
    return U32(0xD63F0000 | (n << 5))


def A64Ret(n=A64_LR):
    return U32(0xD65F0000 | (n << 5))


def A64Adr(d, off):
    return U32(0x10000000 | ((off & 3) << 29) | (((off >> 2) & 0x7FFFF) << 5) | d)


def A64Adrp(d, page_off):
    """page_off is in 4 KiB pages"""
    return U32(0x90000000 | ((page_off & 3) << 29) | (((page_off >> 2) & 0x7FFFF) << 5) | d)


def A64Sys(is_read, op0, op1, crn, crm, op2, t):
    """MRS (is_read) / MSR (register)"""
    res = 0xD5000000
    if is_read:
        res = 0xD5200000
    return U32(res | ((op0 & 3) << 19) | ((op1 & 7) << 16) | ((crn & 15) << 12) |
               ((crm & 15) << 8) | ((op2 & 7) << 5) | t)


# System register encodings: op0<<16+op1<<12+crn<<8+crm<<4+op2
A64SR_NZCV = 0x33420
A64SR_DAIF = 0x33421
A64SR_TPIDR_EL0 = 0x33D02
A64SR_TPIDRRO_EL0 = 0x33D03
A64SR_TPIDR_EL1 = 0x30D04
A64SR_CNTVCT_EL0 = 0x33E02
A64SR_CNTFRQ_EL0 = 0x33E00


def A64Mrs(t, sr):
    return A64Sys(True, (sr >> 16) & 3, (sr >> 12) & 7, (sr >> 8) & 15, (sr >> 4) & 15, sr & 7, t)


def A64Msr(sr, t):
    return A64Sys(False, (sr >> 16) & 3, (sr >> 12) & 7, (sr >> 8) & 15, (sr >> 4) & 15, sr & 7, t)


A64_NOP = 0xD503201F
A64_ISB = 0xD5033FDF
A64_DSB_SY = 0xD5033F9F
A64_DSB_ISH = 0xD5033B9F
A64_DMB_ISH = 0xD5033BBF


# Floating point (double precision, d0-d31)
def A64FmovDX(d, n):
    """FMOV Dd,Xn"""
    return U32(0x9E670000 | (n << 5) | d)


def A64FmovXD(d, n):
    """FMOV Xd,Dn"""
    return U32(0x9E660000 | (n << 5) | d)


def A64Fop2(op, d, n, m):
    return U32(op | (m << 16) | (n << 5) | d)


A64OP_FMUL = 0x1E600800
A64OP_FDIV = 0x1E601800
A64OP_FADD = 0x1E602800
A64OP_FSUB = 0x1E603800


def A64Fop1(op, d, n):
    return U32(op | (n << 5) | d)


A64OP_FABS = 0x1E60C000
A64OP_FNEG = 0x1E614000
A64OP_FSQRT = 0x1E61C000


def A64Fcmp(n, m):
    return U32(0x1E602000 | (m << 16) | (n << 5))


def A64Scvtf(d, n):
    return U32(0x9E620000 | (n << 5) | d)


def A64Ucvtf(d, n):
    return U32(0x9E630000 | (n << 5) | d)


def A64Fcvtzs(d, n):
    return U32(0x9E780000 | (n << 5) | d)


def A64Clz(d, n):
    return U32(0xDAC01000 | (n << 5) | d)


def A64Rbit(d, n):
    return U32(0xDAC00000 | (n << 5) | d)


def A64Rev(d, n):
    return U32(0xDAC00C00 | (n << 5) | d)


# Exclusive access, for the locked bit ops (LBts etc).
def A64Ldaxr(t, n, is64):
    if is64:
        return U32(0xC85FFC00 | (n << 5) | t)
    return U32(0x885FFC00 | (n << 5) | t)


def A64Stlxr(s, t, n, is64):
    if is64:
        return U32(0xC800FC00 | (s << 16) | (n << 5) | t)
    return U32(0x8800FC00 | (s << 16) | (n << 5) | t)


def A64Ldaxrb(t, n):
    return U32(0x085FFC00 | (n << 5) | t)


def A64Stlxrb(s, t, n):
    return U32(0x0800FC00 | (s << 16) | (n << 5) | t)


def A64ImmCnt(v):
    """Number of instructions A64MovImm uses for v."""
    zeros = ones = 0
    for i in range(4):
        c = (v >> (i * 16)) & 0xFFFF
        if not c:
            zeros += 1
        if c == 0xFFFF:
            ones += 1
    if zeros == 4 or ones == 4:
        return 1
    if ones > zeros:
        return 4 - ones
    return 4 - zeros


def A64MovImm(buf, d, v):
    """Writes the MOVZ/MOVN/MOVK sequence for d=v into buf (a list).
    Returns count.  (v is an I64; >> is arithmetic as in TerryC.)"""
    cnt = zeros = ones = 0
    first = True
    for i in range(4):
        c = (v >> (i * 16)) & 0xFFFF
        if not c:
            zeros += 1
        if c == 0xFFFF:
            ones += 1
    if zeros == 4:
        buf[0] = A64Movz(d, 0)
        return 1
    if ones == 4:
        buf[0] = A64Movn(d, 0)
        return 1
    inv = ones > zeros
    for i in range(4):
        c = (v >> (i * 16)) & 0xFFFF
        if inv and c != 0xFFFF:
            if first:
                buf[cnt] = A64Movn(d, (~c) & 0xFFFF, i)
            else:
                buf[cnt] = A64Movk(d, c, i)
            cnt += 1
            first = False
        elif not inv and c:
            if first:
                buf[cnt] = A64Movz(d, c, i)
            else:
                buf[cnt] = A64Movk(d, c, i)
            cnt += 1
            first = False
    return cnt


def A64AOTRead32(cc, rip):
    """Read back an instruction word already stored in the AOT output
    (bytes never stored read as 0)."""
    b = cc.aotc.bin
    res = 0
    for j in range(4):
        if rip + j < len(b):
            res |= b[rip + j] << (j * 8)
    return res


def A64AOTAlign(cc, align):
    """Pad the AOT output to a multiple of align (ARM64 code must be
    aligned)."""
    while cc.aotc.rip & (align - 1):
        AOTStoreCodeU8(cc, 0)


def A64AOTWrite32(cc, rip, ins):
    AOTStoreCodeU8At(cc, rip, u8_at(ins, 0), u8_at(ins, 1), u8_at(ins, 2), u8_at(ins, 3))


# ARM64 relocation types for asm label references (AsmResolve).  They
# follow IET_MAIN and are never written to BIN files.
IET_A64_B26 = 32     # B, BL
IET_A64_B19 = 34     # B.cond, CBZ, CBNZ, LDR literal
IET_A64_B14 = 36     # TBZ, TBNZ
IET_A64_ADR21 = 38   # ADR
IET_A64_ADRP = 40    # ADRP (page delta)
IET_A64_FIRST = IET_A64_B26


def A64PatchRel(cc, rip, type_, off, label=None):
    """Patch a PC-relative field of the instruction at rip. off is
    target-rip."""
    ins = A64AOTRead32(cc, rip)
    if type_ == IET_A64_B26:
        lim = 1 << 27
        ins = (ins & 0xFC000000) | ((off >> 2) & 0x3FFFFFF)
    elif type_ == IET_A64_B19:
        lim = 1 << 20
        ins = (ins & 0xFF00001F) | (((off >> 2) & 0x7FFFF) << 5)
    elif type_ == IET_A64_B14:
        lim = 1 << 15
        ins = (ins & 0xFFF8001F) | (((off >> 2) & 0x3FFF) << 5)
    elif type_ == IET_A64_ADR21:
        lim = 1 << 20
        ins = (ins & 0x9F00001F) | ((off & 3) << 29) | (((off >> 2) & 0x7FFFF) << 5)
    elif type_ == IET_A64_ADRP:
        off = ((rip + off) >> 12) - (rip >> 12)
        lim = 1 << 20
        ins = (ins & 0x9F00001F) | ((off & 3) << 29) | (((off >> 2) & 0x7FFFF) << 5)
    else:
        return False
    if not (-lim <= off < lim) or (type_ != IET_A64_ADR21 and type_ != IET_A64_ADRP and off & 3):
        if label:
            PrintErr("ARM64 branch out of range or misaligned: %s\n" % StrNew(label).decode("latin-1"))
        else:
            PrintErr("ARM64 branch out of range or misaligned\n")
        LexExcept(cc)
    A64AOTWrite32(cc, rip, ins)
    return True


def _aot_bytes(tmpaot):
    """The module bytes of a CAOT (its buf may be a bytearray or CodeBuf)."""
    b = tmpaot.buf
    if b is None:
        return b""
    if hasattr(b, "data"):
        b = b.data
    return bytes(b)


def A64ImageWrite(tmpaot, filename):
    """A64ImageWrite (Arm64Lib.TC): write an ARM64 boot image instead of a
    TempleOS BIN file.

    Layout:
      [0,aot_U8s)  the module, starting with the boot code's arm64 Image header
      8 aligned    relocation table: I64 cnt, then cnt U32 module offsets of
                   I64 addresses the boot code adds the load address to
      8 aligned    module-level code table: I64 cnt, then cnt U32 offsets of
                   code blocks the boot code runs in order (returns with IC_RET)

    The boot code finds the tables through three exported I64 slots:
    ARM64_RELOCS, ARM64_MAINS and ARM64_IMAGE_SIZE (gets the file size
    added to what it holds).  Imports are not allowed.  Returns the number
    of errors."""
    import cmain
    errs = num_relocs = num_mains = 0
    slot_relocs = slot_mains = slot_size = -1
    tmpa = tmpaot.abss
    while tmpa:
        if tmpa.type == AAT_ADD_U64:
            num_relocs += 1
        else:
            PrintErr("ARM64 image: only 64-bit absolute addresses can be relocated "
                     "(type %d at %X)\n" % (tmpa.type, tmpa.rip))
            errs += 1
        tmpa = tmpa.next
    if tmpaot.heap_glbls:
        PrintErr("ARM64 image: heap globals are not supported\n")
        errs += 1
    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        if tmpie.type == IET_MAIN:
            num_mains += 1
        elif IET_REL32_EXPORT <= tmpie.type <= IET_IMM64_EXPORT:
            if tmpie.str:
                s = StrNew(tmpie.str)
                if s == b"ARM64_RELOCS":
                    slot_relocs = tmpie.rip
                elif s == b"ARM64_MAINS":
                    slot_mains = tmpie.rip
                elif s == b"ARM64_IMAGE_SIZE":
                    slot_size = tmpie.rip
        else:
            PrintErr("ARM64 image: unresolved import '%s'\n"
                     % (StrNew(tmpie.str).decode("latin-1") if tmpie.str else ""))
            errs += 1
        tmpie = tmpie.next
    if slot_relocs < 0 or slot_mains < 0 or slot_size < 0:
        PrintErr("ARM64 image: the boot code must export the I64 slots "
                 "ARM64_RELOCS, ARM64_MAINS and ARM64_IMAGE_SIZE\n")
        errs += 1
    if errs:
        return errs

    aot_U8s = tmpaot.aot_U8s
    relocs_off = (aot_U8s + 7) & ~7
    mains_off = (relocs_off + 8 + num_relocs * 4 + 7) & ~7
    size = (mains_off + 8 + num_mains * 4 + 15) & ~15
    img = bytearray(size)
    code = _aot_bytes(tmpaot)[:aot_U8s]
    img[:len(code)] = code

    struct.pack_into("<q", img, relocs_off, num_relocs)
    i = 0
    tmpa = tmpaot.abss
    while tmpa:
        struct.pack_into("<I", img, relocs_off + 8 + 4 * i, U32(tmpa.rip))
        i += 1
        tmpa = tmpa.next

    struct.pack_into("<q", img, mains_off, num_mains)
    i = 0
    tmpie = tmpaot.next_ie
    while tmpie is not tmpaot.ie:
        if tmpie.type == IET_MAIN:
            struct.pack_into("<I", img, mains_off + 8 + 4 * i, U32(tmpie.rip))
            i += 1
        tmpie = tmpie.next

    struct.pack_into("<q", img, slot_relocs, relocs_off)
    struct.pack_into("<q", img, slot_mains, mains_off)
    v = struct.unpack_from("<q", img, slot_size)[0]
    struct.pack_into("<q", img, slot_size, I64(v + size))

    cmain._FileWrite(filename, bytes(img))
    print("ARM64 image %s: %d bytes, %d relocations, %d module-level blocks"
          % (bytes(filename).decode("latin-1"), size, num_relocs, num_mains))
    return 0
