"""Runtime helpers: the kernel services the compiler code calls.

The TerryC compiler calls many kernel routines (queues, hash tables, bit
ops, strings).  This module ports the ones the compiler needs, with their
TerryC names, so ported code can call them as in the original.

Sources ported here:
  src/Kernel/KHashA.TC  SYS_HASH_STR, HashAdd, HashAddAfter, HashFind...
  src/Kernel/KHashB.TC  HashTableNew, HashTypeNum, HashSrcFileSet (CMisc)
  src/Kernel/StrA.TC    char_bmp_* tables, StrCmp, StrNew...
  src/Kernel/KDataTypes.TC / KUtils.TC  queues, Bt/Bts...

Integer conventions: Python ints are unbounded, TerryC's are 64-bit.  Use
I64()/U64()/I32()... where TerryC would wrap or truncate (stores into
narrow fields, shifts, multiplies that may overflow).
"""
import math
import struct

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403

M64 = (1 << 64) - 1


# ------------------------------------------------------------------ integers

def I64(v):
    v &= M64
    return v - (1 << 64) if v >> 63 else v


def U64(v):
    return v & M64


def I32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >> 31 else v


def U32(v):
    return v & 0xFFFFFFFF


def I16(v):
    v &= 0xFFFF
    return v - (1 << 16) if v >> 15 else v


def U16(v):
    return v & 0xFFFF


def I8(v):
    v &= 0xFF
    return v - (1 << 8) if v >> 7 else v


def U8(v):
    return v & 0xFF


def f2i(d):
    """F64 bits as I64: `d(I64)` on an F64 value."""
    return struct.unpack("<q", struct.pack("<d", d))[0]


def i2f(i):
    """I64 bits as F64: `i(F64)` on an I64 value."""
    return struct.unpack("<d", struct.pack("<Q", i & M64))[0]


def ToI64(d):
    """F64 to I64 the way x87 FISTP with the default rounding (round to
    nearest even) does it.  TerryC's ToI64() uses the current rounding mode,
    which TempleOS leaves at round-to-nearest."""
    if math.isnan(d) or math.isinf(d):
        return I64_MIN
    r = round(d)
    if not (I64_MIN <= r <= I64_MAX):
        return I64_MIN
    return int(r)


def ToF64(i):
    return float(i)


def ToBool(v):
    return 1 if v else 0


def SignI64(v):
    return (v > 0) - (v < 0)


def AbsI64(v):
    return -v if v < 0 else v


def MinI64(a, b):
    return a if a < b else b


def MaxI64(a, b):
    return a if a > b else b


def ClampI64(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def u8_at(v, i):
    """`v.u8[i]`"""
    return (v >> (8 * i)) & 0xFF


def u16_at(v, i):
    """`v.u16[i]`"""
    return (v >> (16 * i)) & 0xFFFF


def i32_at(v, i):
    """`v.i32[i]`"""
    return I32(v >> (32 * i))


def u32_at(v, i):
    return (v >> (32 * i)) & 0xFFFFFFFF


# ------------------------------------------------------------------ bit ops
# Bt(&x,bit) on a value is Bt(x,bit).  The modifying ones take an object and
# attribute name: Bts(&cc->flags,b) is Bts(cc,"flags",b).

def Bt(v, bit):
    if isinstance(v, (list, tuple, bytes, bytearray)):
        return 1 if v[bit >> 5] >> (bit & 31) & 1 else 0 if not isinstance(v, (bytes, bytearray)) else (v[bit >> 3] >> (bit & 7) & 1)
    return (v >> bit) & 1


def Bts(obj, attr, bit):
    v = getattr(obj, attr)
    setattr(obj, attr, v | (1 << bit))
    return (v >> bit) & 1


def Btr(obj, attr, bit):
    v = getattr(obj, attr)
    setattr(obj, attr, v & ~(1 << bit))
    return (v >> bit) & 1


def Btc(obj, attr, bit):
    v = getattr(obj, attr)
    setattr(obj, attr, v ^ (1 << bit))
    return (v >> bit) & 1


def BEqu(obj, attr, bit, val):
    v = getattr(obj, attr)
    if val:
        setattr(obj, attr, v | (1 << bit))
    else:
        setattr(obj, attr, v & ~(1 << bit))
    return (v >> bit) & 1


LBts = Bts
LBtr = Btr
LBtc = Btc


def Bsf(v):
    """Lowest set bit number, -1 if none."""
    v &= M64
    if not v:
        return -1
    return (v & -v).bit_length() - 1


def Bsr(v):
    v &= M64
    if not v:
        return -1
    return v.bit_length() - 1


def BCnt(v):
    return bin(v & M64).count("1")


# ------------------------------------------------------------- char bitmaps

def _bmp(words):
    return [w & 0xFFFFFFFF for w in words]


char_bmp_alpha = _bmp([0x0000000, 0x00000000, 0x87FFFFFF, 0x07FFFFFE,
                       0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_alpha_numeric = _bmp([0x0000000, 0x03FF0000, 0x87FFFFFF, 0x07FFFFFE,
                               0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_alpha_numeric_no_at = _bmp([0x0000000, 0x03FF0000, 0x87FFFFFE, 0x07FFFFFE,
                                     0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_word = _bmp([0x0000000, 0x03FF0080, 0x87FFFFFE, 0x07FFFFFE,
                      0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_filename = _bmp([0x0000000, 0x03FF73FB, 0xEFFFFFFF, 0x6FFFFFFF,
                          0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_dec_numeric = _bmp([0x0000000, 0x03FF0000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_hex_numeric = _bmp([0x0000000, 0x03FF0000, 0x7E, 0x7E, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_white_space = _bmp([0x80002600, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_non_eol_white_space = _bmp([0x80000200, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_zero_cr_nl_cursor = _bmp([0x00002421, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_zero_tab_cr_nl_cursor = _bmp([0x00002621, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_zero_tab_cr_nl_cursor_dollar = _bmp([0x00002621, 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_printable = _bmp([0x80002600, 0xFFFFFFFF, 0xFFFFFFFF, 0x7FFFFFFF,
                           0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_displayable = _bmp([0x80000000, 0xFFFFFFFF, 0xFFFFFFFF, 0x7FFFFFFF,
                             0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0, 0, 0, 0, 0])
char_bmp_non_eol = _bmp([0xFFFFDBFE] + [0xFFFFFFFF] * 15)


def BtBmp(bmp, ch):
    """Bt(char_bmp_xxx,ch) for a 512-bit U32[16] bitmap."""
    if ch < 0 or ch >= 512:
        return 0
    return (bmp[ch >> 5] >> (ch & 31)) & 1


# ------------------------------------------------------------------ strings
# C strings are Python bytes WITHOUT the terminating NUL.

def StrLen(s):
    if s is None:
        return 0
    z = s.find(b"\0")
    return len(s) if z < 0 else z


def StrNew(s):
    if s is None:
        return b""
    z = s.find(b"\0")
    return bytes(s if z < 0 else s[:z])


def StrCmp(a, b):
    """Kernel StrCmp: difference of the first differing chars."""
    a = StrNew(a)
    b = StrNew(b)
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return a[i] - b[i]
    if len(a) == len(b):
        return 0
    return (a[n] if n < len(a) else 0) - (b[n] if n < len(b) else 0)


def StrICmp(a, b):
    return StrCmp(a.upper(), b.upper())


def StrOcc(s, ch):
    return StrNew(s).count(bytes([ch & 0xFF])) if ch else 0


def ToUpper(ch):
    if ord("a") <= ch <= ord("z"):
        return ch - 0x20
    return ch


def LstMatch(needle, lst, flags=0):
    """LstMatch(needle,"a\\0b\\0") -> index or -1 (exact match only)."""
    items = lst.split(b"\0")
    if items and items[-1] == b"":
        items.pop()
    n = StrNew(needle)
    for i, it in enumerate(items):
        if (it.upper() == n.upper()) if flags & 1 else it == n:
            return i
    return -1


def LstSub(sub, lst):
    items = lst.split(b"\0")
    if 0 <= sub < len(items):
        return items[sub]
    return None


# ------------------------------------------------------------------- queues
# Queue nodes have .next/.last; a head (sentinel) points to itself when empty.

def QueInit(head):
    head.next = head
    head.last = head


def QueIns(entry, pred):
    """Insert entry after pred."""
    nxt = pred.next
    entry.next = nxt
    entry.last = pred
    pred.next = entry
    nxt.last = entry


def QueInsRev(entry, succ):
    """Insert entry before succ."""
    prv = succ.last
    entry.last = prv
    entry.next = succ
    succ.last = entry
    prv.next = entry


def QueRem(entry):
    nxt = entry.next
    prv = entry.last
    prv.next = nxt
    nxt.last = prv


def QueDel(head, querem=False):
    """Free all entries of a queue (they are just dropped here)."""
    QueInit(head)


def QueCnt(head):
    n = 0
    e = head.next
    while e is not head:
        n += 1
        e = e.next
    return n


def LinkedLstDel(lst):
    pass


def Free(p):
    pass


# -------------------------------------------------------------- exceptions

class TerryCExcept(Exception):
    """A TerryC `throw(ch)`.  `ch` is the I64 exception code, for example
    'Compiler' as a char constant."""

    def __init__(self, ch, msg=None):
        Exception.__init__(self, msg or char_const_str(ch))
        self.ch = ch


def char_const(s):
    """'Compiler' -> the I64 a TerryC char constant has."""
    if isinstance(s, str):
        s = s.encode("latin-1")
    v = 0
    for i, b in enumerate(s[:8]):
        v |= b << (8 * i)
    return v


def char_const_str(v):
    if isinstance(v, int):
        out = bytearray()
        for i in range(8):
            b = (v >> (8 * i)) & 0xFF
            if not b:
                break
            out.append(b)
        return out.decode("latin-1")
    return str(v)


EXCEPT_COMPILER = char_const("Compiler")


def throw(ch=0, msg=None):
    raise TerryCExcept(ch, msg)


# -------------------------------------------------------------------- hash

def HashStr(s):
    """SYS_HASH_STR (KHashA.TC): RBX=RBX*2+carry+ch per char, then
    RAX=RBX+(RBX>>16)+CF."""
    if s is None:
        return 0
    rbx = 0
    for ch in s:
        if not ch:
            break
        cf = rbx >> 63
        rbx = ((rbx << 1) & M64)
        rbx = (rbx + ch + cf) & M64
    cf = (rbx >> 15) & 1
    return (rbx + (rbx >> 16) + cf) & M64


def HashTableNew(size, mem_task=None):
    """HashTableNew (KHashB.TC): power-of-two sized table."""
    return CHashTable(size)


def HashBucketIdx(s, table):
    return HashStr(s) & table.mask


def HashAdd(tmph, table):
    """HashAdd: insert at the head of its bucket."""
    i = HashStr(tmph.str) & table.mask
    tmph.next = table.body[i]
    table.body[i] = tmph


def HashAddAfter(tmph, pred, table):
    """HashAddAfter: tmph->next=pred->next; pred->next=tmph."""
    tmph.next = pred.next
    pred.next = tmph


def HashSingleTableFind(s, table, mask, instance=1):
    if not instance:
        return None
    s = StrNew(s)
    tmph = table.body[HashStr(s) & table.mask]
    while tmph:
        if tmph.type & mask and tmph.str == s:
            instance -= 1
            if not instance:
                tmph.use_cnt = (tmph.use_cnt + 1) & 0xFFFFFFFF
                return tmph
        tmph = tmph.next
    return None


def HashFind(s, table, mask, instance=1):
    """HashFind (SYS_HASH_FIND): search a table and the tables chained by
    ->next.  `instance` counts matches across all tables."""
    s = StrNew(s)
    h = HashStr(s)
    while table:
        tmph = table.body[h & table.mask]
        while tmph:
            if tmph.type & mask and tmph.str == s:
                instance -= 1
                if not instance:
                    tmph.use_cnt = (tmph.use_cnt + 1) & 0xFFFFFFFF
                    return tmph
            tmph = tmph.next
        table = table.next
    return None


def HashRemDel(tmph, table, instance=1):
    """Remove an entry from its bucket (and drop it)."""
    if not tmph:
        return False
    i = HashStr(tmph.str) & table.mask
    prev = None
    e = table.body[i]
    while e:
        if e is tmph:
            if prev is None:
                table.body[i] = e.next
            else:
                prev.next = e.next
            return True
        prev = e
        e = e.next
    return False


def HashTypeNum(tmph):
    """HashTypeNum (KHashB.TC): HTt_ number of the type bits."""
    if tmph:
        return Bsf(tmph.type & HTG_TYPE_MASK)
    return -1


def HashDel(tmph):
    pass


def HashTableIter(table):
    """Entries in bucket order, as `for (i=0;i<=h->mask;i++)` loops visit them."""
    for i in range(table.mask + 1):
        e = table.body[i]
        while e:
            yield e
            e = e.next


# ----------------------------------------------------------- class pointers

def cls_add(c, n):
    """`tmpc+n` on a CHashClass*: the class with n more pointer stars."""
    if c is None:
        raise ValueError("pointer arithmetic on NULL class")
    if n == 0:
        return c
    return c.stars[c.ptr_stars_cnt + n]


def cls_base(c):
    """`tmpc-tmpc->ptr_stars_cnt`: the class with no stars."""
    return c.stars[0] if c.stars else c


def cls_lt(a, b):
    """`a<b` on class pointers (MemberClassBaseFind/MemberAdd tree order).
    Any consistent total order works: the tree is only searched for equality."""
    ka = (id(a.stars[0]) if a.stars else id(a), a.ptr_stars_cnt)
    kb = (id(b.stars[0]) if b.stars else id(b), b.ptr_stars_cnt)
    return ka < kb


# ------------------------------------------------------------ out-params

class Ref:
    """A pointer to a local, for TerryC out-parameters: `I64 *_size` is
    passed as a Ref and written with `_size.v = ...`."""
    __slots__ = ("v",)

    def __init__(self, v=None):
        self.v = v

    def __repr__(self):
        return f"Ref({self.v!r})"


# ---------------------------------------------------------------- globals

class CTask:
    """The parts of CTask (KernelA.TH) the compiler uses.  `Fs` is the
    task running the compiler (the Anokos task in the in-OS build)."""

    def __init__(self):
        self.hash_table = None
        self.cc_head = IEHead()     # &Fs->next_cc: queue of CCmpCtrl
        self.code_heap = None
        self.last_fun = None
        self.answer = 0
        self.answer_type = 0
        self.new_answer = 0
        self.except_ch = 0
        self.catch_except = 0

    next_cc = property(lambda s: s.cc_head.next, lambda s, v: setattr(s.cc_head, "next", v))
    last_cc = property(lambda s: s.cc_head.last, lambda s, v: setattr(s.cc_head, "last", v))


cmp = CCmpGlbls()      # the compiler's globals (CCmpGlbls cmp in Compiler.PRJ)
Fs = CTask()           # the current task


def ptr_int(x):
    """A pointer as an integer, for code bytes: ints pass through, None is
    0, a Python object gets a stable fake address (mem.py)."""
    if x is None:
        return 0
    if isinstance(x, int):
        return x
    from mem import mem
    return mem.to_int(x)
