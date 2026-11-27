"""Emulated memory for code the compiler runs while compiling.

The in-OS compiler runs code during an AOT compile: constant expressions
(LexExpressionI64), asm operand expressions (AsmResolve), `#exe {}` blocks
and the functions they define (KCfg.TC).  That code works on real memory:
JIT globals (`CKCfg *kernel_cfg;`), heap blocks, string constants, and the
compiler's own data (`&tmpex->val` for unresolved asm labels,
`&tmpf->exe_addr` for extern calls).

Here that memory is a flat 64-bit address space:

* heap blocks (MAlloc/CAlloc, JIT globals, JIT code) are bytearrays at
  addresses from HEAP_BASE up, found with a sorted index;
* `addr_of(obj, "field")` gives a stable fake address for a field of a
  Python object (a compiler structure); loads/stores at that address read
  or write the attribute;
* `fun_addr(callable)` gives an address for a Python builtin (a kernel
  function the JIT code calls, see kernel.py) or for interpreted JIT code.

The compiler port uses this only where TerryC would use a real address;
everything else stays a Python object.
"""
import bisect
import struct

# Everything stays below 2GB: TempleOS's code heap is in the low 4GB and the
# back end encodes JIT addresses as sign-extended 32-bit values.
HEAP_BASE = 0x0100_0000
FUN_BASE = 0x6000_0000
FIELD_BASE = 0x7000_0000
ALIGN = 16


class MemError(Exception):
    pass


class FieldRef:
    __slots__ = ("obj", "attr", "index")

    def __init__(self, obj, attr, index=None):
        self.obj = obj
        self.attr = attr
        self.index = index

    def get(self):
        v = getattr(self.obj, self.attr)
        if self.index is not None:
            v = v[self.index]
        return v

    def set(self, v):
        if self.index is not None:
            getattr(self.obj, self.attr)[self.index] = v
        else:
            setattr(self.obj, self.attr, v)


class Memory:
    def __init__(self):
        self.starts = []          # sorted block start addresses
        self.blocks = {}          # start -> bytearray
        self.next_addr = HEAP_BASE
        self.fields = {}          # addr -> FieldRef
        self.field_keys = {}      # (id(obj), attr, index) -> addr
        self.next_field = FIELD_BASE
        self.funs = {}            # addr -> callable / code object
        self.fun_keys = {}        # id(obj) -> addr
        self.next_fun = FUN_BASE
        self.undef = {}           # block start -> bytearray, 1 = never written

    # -------------------------------------------------------------- heap
    def alloc(self, size, zero=True, undef=False):
        """A new block.  Its bytes read as 0; with undef=True (TerryC's
        MAlloc, which does not clear memory) they are also marked as
        "uninitialized" until written, see is_undef()."""
        size = max(int(size), 0)
        addr = self.next_addr
        self.next_addr += (size + ALIGN - 1) // ALIGN * ALIGN + ALIGN
        self.blocks[addr] = bytearray(size)
        self.starts.append(addr)   # addresses only grow: stays sorted
        if undef and size:
            self.undef[addr] = bytearray(b"" * size)
        return addr

    def mark_undef(self, addr, n):
        """Mark n bytes at addr as holding whatever the heap held."""
        if n <= 0:
            return
        blk, off = self.find(addr, n)
        start = addr - off
        m = self.undef.setdefault(start, bytearray(len(blk)))
        m[off:off + n] = b"" * n

    def is_undef(self, addr):
        try:
            blk, off = self.find(addr, 1)
        except MemError:
            return False
        m = self.undef.get(addr - off)
        return bool(m and m[off])

    def _defined(self, addr, off, n):
        m = self.undef.get(addr - off)
        if m:
            m[off:off + n] = bytes(n)

    def alloc_bytes(self, data):
        a = self.alloc(len(data))
        self.blocks[a][:] = data
        return a

    def alloc_str(self, s):
        """A NUL-terminated copy of bytes s; returns its address."""
        return self.alloc_bytes(bytes(s) + b"\0")

    def free(self, addr):
        pass

    def msize(self, addr):
        b = self.blocks.get(addr)
        return len(b) if b is not None else 0

    def find(self, addr, size):
        i = bisect.bisect_right(self.starts, addr) - 1
        if i >= 0:
            start = self.starts[i]
            blk = self.blocks[start]
            off = addr - start
            if off + size <= len(blk):
                return blk, off
        raise MemError(f"bad memory access at {addr:#x} size {size}")

    # ------------------------------------------------------------ fields
    def addr_of(self, obj, attr, index=None):
        key = (id(obj), attr, index)
        a = self.field_keys.get(key)
        if a is None:
            a = self.next_field
            self.next_field += 16
            self.field_keys[key] = a
            self.fields[a] = FieldRef(obj, attr, index)
        return a

    def fun_addr(self, f):
        a = self.fun_keys.get(id(f))
        if a is None:
            a = self.next_fun
            self.next_fun += 16
            self.fun_keys[id(f)] = a
            self.funs[a] = f
        return a

    # ------------------------------------------------------- load/store
    def read(self, addr, size, signed=False):
        addr &= (1 << 64) - 1
        if FIELD_BASE <= addr and addr in self.fields:
            v = self.fields[addr].get()
            if v is None:
                return 0
            if not isinstance(v, int):
                v = self.to_int(v)
            return v
        blk, off = self.find(addr, size)
        return int.from_bytes(blk[off:off + size], "little", signed=signed)

    def write(self, addr, size, val):
        addr &= (1 << 64) - 1
        if addr >= FIELD_BASE and addr in self.fields:
            self.fields[addr].set(val)
            return
        blk, off = self.find(addr, size)
        blk[off:off + size] = (val & ((1 << (8 * size)) - 1)).to_bytes(size, "little")
        if self.undef:
            self._defined(addr, off, size)

    def copy(self, dst, src, n):
        """MemCpy, carrying the uninitialized marks along."""
        self.write_bytes(dst, self.read_bytes(src, n))
        for k in range(n):
            if self.is_undef(src + k):
                self.mark_undef(dst + k, 1)

    def read_bytes(self, addr, n):
        blk, off = self.find(addr, n)
        return bytes(blk[off:off + n])

    def write_bytes(self, addr, data):
        blk, off = self.find(addr, len(data))
        blk[off:off + len(data)] = data
        if self.undef:
            self._defined(addr, off, len(data))

    def read_str(self, addr):
        """C string at addr, without the NUL."""
        if not addr:
            return None
        blk, off = self.find(addr, 1)
        z = blk.find(b"\0", off)
        if z < 0:
            raise MemError(f"unterminated string at {addr:#x}")
        return bytes(blk[off:z])

    def read_f64(self, addr):
        return struct.unpack("<d", struct.pack("<Q", self.read(addr, 8)))[0]

    def to_int(self, v):
        """An object stored where TerryC would store a pointer."""
        return self.fun_addr(v)


mem = Memory()


def addr_of(obj, attr, index=None):
    """`&obj->attr` as an address JIT code can load/store through."""
    return mem.addr_of(obj, attr, index)
