"""A small x86-64 emulator for the code the compiler runs while compiling.

The in-OS compiler calls the machine code it just generated: constant
expressions (LexExpressionI64), asm operand expressions (AsmResolve) and
`#exe {}` statements and functions (ExeCmdLine).  The port generates the
same machine code (it is a faithful port of the back end) and runs it here,
on the emulated memory of mem.py.  This keeps the semantics of
`Call(machine_code)` exact, including integer widths, signedness and
the x87 floating point the code uses.

Only what the TerryC back end (BackLib/BackA/BackB/BackC/BackFA/BackFB,
Templates.TC) emits is implemented: the integer ALU, moves, shifts,
multiply/divide, bit tests, branches, calls, string moves and the x87
instructions of the float templates.  A CALL to an address registered with
mem.fun_addr() runs a Python function (kernel.py) instead.

x87 registers hold Python floats (64-bit), not 80-bit extended values;
compile-time float code is rare and short.
"""
import math
import struct

from mem import mem, FUN_BASE

M64 = (1 << 64) - 1
MASKS = {1: 0xFF, 2: 0xFFFF, 4: 0xFFFFFFFF, 8: M64}
SIGN = {1: 0x80, 2: 0x8000, 4: 0x80000000, 8: 1 << 63}

RET_SENTINEL = FUN_BASE - 0x100


class EmuError(Exception):
    pass


def _sx(v, size):
    v &= MASKS[size]
    return v - (1 << (8 * size)) if v & SIGN[size] else v


def _parity(v):
    return 1 if bin(v & 0xFF).count("1") % 2 == 0 else 0


class CPU:
    def __init__(self, stack_size=1 << 20):
        self.r = [0] * 16
        self.rip = 0
        self.cf = self.zf = self.sf = self.of = self.pf = 0
        self.df = 0
        self.fs_base = 0
        self.gs_base = 0
        self.st = []          # x87 stack, st[-1] is ST0
        self.fsw_c = 0        # C0..C3 condition bits as in FSW
        self.stack_base = mem.alloc(stack_size)
        self.stack_top = self.stack_base + stack_size - 64
        self.r[4] = self.stack_top
        self.depth = 0
        self.steps = 0

    # ------------------------------------------------------------ memory
    def rd(self, addr, size):
        return mem.read(addr & M64, size)

    def wr(self, addr, size, val):
        mem.write(addr & M64, size, val & MASKS[size])

    def push(self, v):
        self.r[4] = (self.r[4] - 8) & M64
        self.wr(self.r[4], 8, v)

    def pop(self):
        v = self.rd(self.r[4], 8)
        self.r[4] = (self.r[4] + 8) & M64
        return v

    # ---------------------------------------------------------- registers
    def getreg(self, n, size, rex):
        if size == 1 and not rex and 4 <= n <= 7:
            return (self.r[n - 4] >> 8) & 0xFF
        return self.r[n] & MASKS[size]

    def setreg(self, n, size, v, rex):
        if size == 1:
            if not rex and 4 <= n <= 7:
                n -= 4
                self.r[n] = (self.r[n] & ~0xFF00) | ((v & 0xFF) << 8)
            else:
                self.r[n] = (self.r[n] & ~0xFF) | (v & 0xFF)
        elif size == 2:
            self.r[n] = (self.r[n] & ~0xFFFF) | (v & 0xFFFF)
        elif size == 4:
            self.r[n] = v & 0xFFFFFFFF
        else:
            self.r[n] = v & M64

    # -------------------------------------------------------------- flags
    def flags_logic(self, res, size):
        res &= MASKS[size]
        self.cf = 0
        self.of = 0
        self.zf = 1 if res == 0 else 0
        self.sf = 1 if res & SIGN[size] else 0
        self.pf = _parity(res)
        return res

    def flags_add(self, a, b, c, size):
        m = MASKS[size]
        res = a + b + c
        self.cf = 1 if res > m else 0
        res &= m
        s = SIGN[size]
        self.of = 1 if (~(a ^ b) & (a ^ res) & s) else 0
        self.zf = 1 if res == 0 else 0
        self.sf = 1 if res & s else 0
        self.pf = _parity(res)
        return res

    def flags_sub(self, a, b, c, size):
        m = MASKS[size]
        res = a - b - c
        self.cf = 1 if res < 0 else 0
        res &= m
        s = SIGN[size]
        self.of = 1 if ((a ^ b) & (a ^ res) & s) else 0
        self.zf = 1 if res == 0 else 0
        self.sf = 1 if res & s else 0
        self.pf = _parity(res)
        return res

    def cond(self, cc):
        c = cc >> 1
        if c == 0:
            v = self.of
        elif c == 1:
            v = self.cf
        elif c == 2:
            v = self.zf
        elif c == 3:
            v = self.cf or self.zf
        elif c == 4:
            v = self.sf
        elif c == 5:
            v = self.pf
        elif c == 6:
            v = self.sf != self.of
        else:
            v = self.zf or (self.sf != self.of)
        v = 1 if v else 0
        return v ^ (cc & 1)

    def rflags(self):
        return (self.cf | 2 | self.pf << 2 | self.zf << 6 | self.sf << 7 |
                self.df << 10 | self.of << 11 | 0x200)

    def set_rflags(self, v):
        self.cf = v & 1
        self.pf = v >> 2 & 1
        self.zf = v >> 6 & 1
        self.sf = v >> 7 & 1
        self.df = v >> 10 & 1
        self.of = v >> 11 & 1

    # ------------------------------------------------------------- decode
    def fetch(self, n):
        v = mem.read(self.rip, n)
        self.rip += n
        return v

    def modrm(self, rex, addr_size=8):
        """Returns (mod, reg, rm_is_reg, rm_reg_or_addr)."""
        b = self.fetch(1)
        mod = b >> 6
        reg = ((b >> 3) & 7) | ((rex & 4) << 1)
        rm = b & 7
        if mod == 3:
            return mod, reg, True, rm | ((rex & 1) << 3)
        if rm == 4:
            sib = self.fetch(1)
            scale = 1 << (sib >> 6)
            idx = ((sib >> 3) & 7) | ((rex & 2) << 2)
            base = (sib & 7) | ((rex & 1) << 3)
            addr = 0
            if idx != 4:
                addr += self.r[idx] * scale
            if (sib & 7) == 5 and mod == 0:
                addr += _sx(self.fetch(4), 4)
            else:
                addr += self.r[base]
        elif rm == 5 and mod == 0:
            d = _sx(self.fetch(4), 4)
            self._rip_rel = d
            addr = None   # RIP-relative: fixed after the immediate is read
        else:
            addr = self.r[rm | ((rex & 1) << 3)]
        if mod == 1:
            addr += _sx(self.fetch(1), 1)
        elif mod == 2:
            addr += _sx(self.fetch(4), 4)
        return mod, reg, False, addr

    # -------------------------------------------------------------- run
    def call(self, addr, args=()):
        """Call addr like TerryC's Call(): returns RAX."""
        saved = (list(self.r), self.rip)
        sp = self.r[4]
        for a in reversed(args):
            self.push(a)
        self.push(RET_SENTINEL)
        self.rip = addr
        self.depth += 1
        try:
            self.run()
        finally:
            self.depth -= 1
        res = self.r[0]
        regs, rip = saved
        rax = self.r[0]
        self.r = regs
        self.r[0] = rax
        self.r[4] = sp
        self.rip = rip
        return res

    def run(self):
        while True:
            if self.rip == RET_SENTINEL:
                return
            if self.rip >= FUN_BASE and self.rip in mem.funs:
                self.call_builtin(self.rip)
                continue
            self.step()

    def call_builtin(self, addr):
        import kernel
        ret = self.pop()
        res, pop_bytes = kernel.run_builtin(self, addr)
        if res is not None:
            if isinstance(res, float):
                res = struct.unpack("<q", struct.pack("<d", res))[0]
            self.r[0] = res & M64
        self.r[4] = (self.r[4] + pop_bytes) & M64
        self.rip = ret

    def arg(self, i):
        """Argument i of the current builtin call (after the return address
        was popped: [RSP+8*i])."""
        return self.rd(self.r[4] + 8 * i, 8)

    # ------------------------------------------------------------- step
    def ea(self, addr):
        if addr is None:
            return (self.rip + self._rip_rel) & M64
        return addr & M64

    def step(self):
        self.steps += 1
        start = self.rip
        rex = 0
        opsize = 8   # default for 64-bit ops chosen per instruction
        osz16 = False
        rep = 0
        lock = False
        seg = None
        while True:
            b = self.fetch(1)
            if b == 0x66:
                osz16 = True
            elif b in (0xF2, 0xF3):
                rep = b
            elif b == 0xF0:
                lock = True
            elif b in (0x2E, 0x3E, 0x26, 0x36):
                pass
            elif b == 0x64:
                seg = "fs"
            elif b == 0x65:
                seg = "gs"
            elif b == 0x67:
                pass
            else:
                break
        if 0x40 <= b <= 0x4F:
            rex = b
            b = self.fetch(1)
        w = rex & 8
        size = 8 if w else (2 if osz16 else 4)
        segbase = self.fs_base if seg == "fs" else self.gs_base if seg == "gs" else 0
        self._seg = segbase
        try:
            self.exec_op(b, rex, size, osz16, rep, segbase, start)
        except EmuError:
            raise
        except Exception as e:
            raise EmuError(f"at {start:#x}: {mem.read_bytes(start, 12).hex()}: {e}") from e

    def _rm_read(self, isreg, x, size, rex, segbase=0):
        if isreg:
            return self.getreg(x, size, rex)
        return self.rd(self.ea(x) + segbase, size)

    def _rm_write(self, isreg, x, size, v, rex, segbase=0):
        if isreg:
            self.setreg(x, size, v, rex)
        else:
            self.wr(self.ea(x) + segbase, size, v)

    def alu(self, op, a, b, size):
        if op == 0:
            return self.flags_add(a, b, 0, size)
        if op == 1:
            return self.flags_logic(a | b, size)
        if op == 2:
            return self.flags_add(a, b, self.cf, size)
        if op == 3:
            return self.flags_sub(a, b, self.cf, size)
        if op == 4:
            return self.flags_logic(a & b, size)
        if op == 5 or op == 7:
            return self.flags_sub(a, b, 0, size)
        if op == 6:
            return self.flags_logic(a ^ b, size)
        raise EmuError("alu")

    def shift(self, op, v, cnt, size):
        bits = 8 * size
        cnt &= 63 if size == 8 else 31
        if not cnt:
            return v
        m = MASKS[size]
        if op == 4 or op == 6:     # SHL/SAL
            res = (v << cnt) & m
            self.cf = (v >> (bits - cnt)) & 1 if cnt <= bits else 0
            self.of = ((res >> (bits - 1)) & 1) ^ self.cf
        elif op == 5:              # SHR
            res = v >> cnt
            self.cf = (v >> (cnt - 1)) & 1
            self.of = (v >> (bits - 1)) & 1
        elif op == 7:              # SAR
            sv = _sx(v, size)
            res = (sv >> cnt) & m
            self.cf = (sv >> (cnt - 1)) & 1
            self.of = 0
        elif op == 0:              # ROL
            c = cnt % bits
            res = ((v << c) | (v >> (bits - c))) & m if c else v
            self.cf = res & 1
            return res
        elif op == 1:              # ROR
            c = cnt % bits
            res = ((v >> c) | (v << (bits - c))) & m if c else v
            self.cf = (res >> (bits - 1)) & 1
            return res
        else:
            raise EmuError(f"shift op {op}")
        self.zf = 1 if res == 0 else 0
        self.sf = 1 if res & SIGN[size] else 0
        self.pf = _parity(res)
        return res

    def exec_op(self, b, rex, size, osz16, rep, segbase, start):
        r = self.r
        # ALU r/m,r and r,r/m and AL/eAX,imm: 00-3F (except prefixes)
        if b < 0x40 and (b & 7) < 6:
            op = b >> 3
            kind = b & 7
            if kind in (0, 1, 2, 3):
                sz = 1 if kind in (0, 2) else size
                mod, reg, isreg, x = self.modrm(rex)
                a = self._rm_read(isreg, x, sz, rex, segbase)
                g = self.getreg(reg, sz, rex)
                if kind in (0, 1):
                    res = self.alu(op, a, g, sz)
                    if op != 7:
                        self._rm_write(isreg, x, sz, res, rex, segbase)
                else:
                    res = self.alu(op, g, a, sz)
                    if op != 7:
                        self.setreg(reg, sz, res, rex)
                return
            sz = 1 if kind == 4 else size
            imm = self.fetch(1) if sz == 1 else (self.fetch(2) if sz == 2 else _sx(self.fetch(4), 4) & MASKS[sz])
            res = self.alu(op, self.getreg(0, sz, rex), imm, sz)
            if op != 7:
                self.setreg(0, sz, res, rex)
            return
        if 0x50 <= b <= 0x57:
            self.push(r[(b & 7) | ((rex & 1) << 3)])
            return
        if 0x58 <= b <= 0x5F:
            v = self.pop()
            r[(b & 7) | ((rex & 1) << 3)] = v
            return
        if b == 0x63:   # MOVSXD
            mod, reg, isreg, x = self.modrm(rex)
            v = self._rm_read(isreg, x, 4, rex, segbase)
            self.setreg(reg, 8, _sx(v, 4), rex)
            return
        if b == 0x68:
            self.push(_sx(self.fetch(4), 4))
            return
        if b == 0x6A:
            self.push(_sx(self.fetch(1), 1))
            return
        if b in (0x69, 0x6B):
            mod, reg, isreg, x = self.modrm(rex)
            a = _sx(self._rm_read(isreg, x, size, rex, segbase), size)
            imm = _sx(self.fetch(4), 4) if b == 0x69 else _sx(self.fetch(1), 1)
            res = a * imm
            self.setreg(reg, size, res, rex)
            self.cf = self.of = 0 if res == _sx(res, size) else 1
            return
        if 0x70 <= b <= 0x7F:
            d = _sx(self.fetch(1), 1)
            if self.cond(b & 15):
                self.rip += d
            return
        if b in (0x80, 0x81, 0x83):
            sz = 1 if b == 0x80 else size
            mod, reg, isreg, x = self.modrm(rex)
            if b == 0x81:
                imm = self.fetch(2) if sz == 2 else _sx(self.fetch(4), 4) & MASKS[sz]
            else:
                imm = _sx(self.fetch(1), 1) & MASKS[sz]
            a = self._rm_read(isreg, x, sz, rex, segbase)
            res = self.alu(reg & 7, a, imm, sz)
            if (reg & 7) != 7:
                self._rm_write(isreg, x, sz, res, rex, segbase)
            return
        if b in (0x84, 0x85):
            sz = 1 if b == 0x84 else size
            mod, reg, isreg, x = self.modrm(rex)
            self.flags_logic(self._rm_read(isreg, x, sz, rex, segbase) & self.getreg(reg, sz, rex), sz)
            return
        if b in (0x86, 0x87):
            sz = 1 if b == 0x86 else size
            mod, reg, isreg, x = self.modrm(rex)
            a = self._rm_read(isreg, x, sz, rex, segbase)
            g = self.getreg(reg, sz, rex)
            self._rm_write(isreg, x, sz, g, rex, segbase)
            self.setreg(reg, sz, a, rex)
            return
        if 0x88 <= b <= 0x8B:
            sz = 1 if b in (0x88, 0x8A) else size
            mod, reg, isreg, x = self.modrm(rex)
            if b in (0x88, 0x89):
                self._rm_write(isreg, x, sz, self.getreg(reg, sz, rex), rex, segbase)
            else:
                self.setreg(reg, sz, self._rm_read(isreg, x, sz, rex, segbase), rex)
            return
        if b == 0x8D:
            mod, reg, isreg, x = self.modrm(rex)
            self.setreg(reg, size, self.ea(x), rex)
            return
        if b == 0x8F:
            mod, reg, isreg, x = self.modrm(rex)
            v = self.pop()
            self._rm_write(isreg, x, 8, v, rex, segbase)
            return
        if b == 0x90 and not (rex & 1):
            return
        if 0x90 <= b <= 0x97:
            n = (b & 7) | ((rex & 1) << 3)
            a, c = self.getreg(0, size, rex), self.getreg(n, size, rex)
            self.setreg(0, size, c, rex)
            self.setreg(n, size, a, rex)
            return
        if b == 0x98:
            if size == 8:
                r[0] = _sx(r[0], 4) & M64
            elif size == 4:
                r[0] = _sx(r[0], 2) & 0xFFFFFFFF
            else:
                self.setreg(0, 2, _sx(r[0], 1), rex)
            return
        if b == 0x99:
            if size == 8:
                r[2] = M64 if r[0] >> 63 else 0
            elif size == 4:
                r[2] = 0xFFFFFFFF if r[0] & 0x80000000 else 0
            else:
                self.setreg(2, 2, 0xFFFF if r[0] & 0x8000 else 0, rex)
            return
        if b == 0x9C:
            self.push(self.rflags())
            return
        if b == 0x9D:
            self.set_rflags(self.pop())
            return
        if b in (0xA8, 0xA9):
            sz = 1 if b == 0xA8 else size
            imm = self.fetch(1) if sz == 1 else (self.fetch(2) if sz == 2 else _sx(self.fetch(4), 4) & MASKS[sz])
            self.flags_logic(self.getreg(0, sz, rex) & imm, sz)
            return
        if b in (0xA4, 0xA5, 0xAA, 0xAB, 0xAC, 0xAD):
            sz = 1 if b in (0xA4, 0xAA, 0xAC) else size
            cnt = r[1] if rep else 1
            step = -sz if self.df else sz
            while cnt:
                if b in (0xA4, 0xA5):
                    self.wr(r[7], sz, self.rd(r[6], sz))
                    r[6] = (r[6] + step) & M64
                    r[7] = (r[7] + step) & M64
                elif b in (0xAA, 0xAB):
                    self.wr(r[7], sz, self.getreg(0, sz, rex))
                    r[7] = (r[7] + step) & M64
                else:
                    self.setreg(0, sz, self.rd(r[6], sz), rex)
                    r[6] = (r[6] + step) & M64
                cnt -= 1
                if rep:
                    r[1] = cnt
            return
        if 0xB0 <= b <= 0xB7:
            self.setreg((b & 7) | ((rex & 1) << 3), 1, self.fetch(1), rex)
            return
        if 0xB8 <= b <= 0xBF:
            n = (b & 7) | ((rex & 1) << 3)
            if size == 8:
                r[n] = self.fetch(8)
            elif size == 4:
                r[n] = self.fetch(4)
            else:
                self.setreg(n, 2, self.fetch(2), rex)
            return
        if b in (0xC0, 0xC1, 0xD0, 0xD1, 0xD2, 0xD3):
            sz = 1 if b in (0xC0, 0xD0, 0xD2) else size
            mod, reg, isreg, x = self.modrm(rex)
            if b in (0xC0, 0xC1):
                cnt = self.fetch(1)
            elif b in (0xD0, 0xD1):
                cnt = 1
            else:
                cnt = r[1] & 0xFF
            v = self._rm_read(isreg, x, sz, rex, segbase)
            self._rm_write(isreg, x, sz, self.shift(reg & 7, v, cnt, sz), rex, segbase)
            return
        if b == 0xC2:
            n = self.fetch(2)
            self.rip = self.pop()
            r[4] = (r[4] + n) & M64
            return
        if b == 0xC3:
            self.rip = self.pop()
            return
        if b in (0xC6, 0xC7):
            sz = 1 if b == 0xC6 else size
            mod, reg, isreg, x = self.modrm(rex)
            imm = self.fetch(1) if sz == 1 else (self.fetch(2) if sz == 2 else _sx(self.fetch(4), 4) & MASKS[sz])
            self._rm_write(isreg, x, sz, imm, rex, segbase)
            return
        if b == 0xC8:   # ENTER
            n = self.fetch(2)
            self.fetch(1)
            self.push(r[5])
            r[5] = r[4]
            r[4] = (r[4] - n) & M64
            return
        if b == 0xC9:   # LEAVE
            r[4] = r[5]
            r[5] = self.pop()
            return
        if b == 0xCC:
            raise EmuError("INT3 (breakpoint) reached")
        if b == 0xE8:
            d = _sx(self.fetch(4), 4)
            self.push(self.rip)
            self.rip = (self.rip + d) & M64
            return
        if b == 0xE9:
            d = _sx(self.fetch(4), 4)
            self.rip = (self.rip + d) & M64
            return
        if b == 0xEB:
            d = _sx(self.fetch(1), 1)
            self.rip = (self.rip + d) & M64
            return
        if b in (0xF6, 0xF7):
            sz = 1 if b == 0xF6 else size
            mod, reg, isreg, x = self.modrm(rex)
            op = reg & 7
            if op in (0, 1):
                imm = self.fetch(1) if sz == 1 else (self.fetch(2) if sz == 2 else _sx(self.fetch(4), 4) & MASKS[sz])
                self.flags_logic(self._rm_read(isreg, x, sz, rex, segbase) & imm, sz)
                return
            v = self._rm_read(isreg, x, sz, rex, segbase)
            if op == 2:
                self._rm_write(isreg, x, sz, ~v, rex, segbase)
                return
            if op == 3:
                res = self.flags_sub(0, v, 0, sz)
                self.cf = 1 if v else 0
                self._rm_write(isreg, x, sz, res, rex, segbase)
                return
            bits = 8 * sz
            if op in (4, 5):
                if sz == 1:
                    a = r[0] & 0xFF
                else:
                    a = self.getreg(0, sz, rex)
                if op == 4:
                    res = a * v
                else:
                    res = _sx(a, sz) * _sx(v, sz)
                lo = res & MASKS[sz]
                hi = (res >> bits) & MASKS[sz]
                if sz == 1:
                    self.setreg(0, 2, res & 0xFFFF, rex)
                else:
                    self.setreg(0, sz, lo, rex)
                    self.setreg(2, sz, hi, rex)
                if op == 4:
                    self.cf = self.of = 1 if hi else 0
                else:
                    self.cf = self.of = 0 if res == _sx(lo, sz) else 1
                return
            # DIV / IDIV
            if sz == 1:
                dividend = r[0] & 0xFFFF
                if op == 7:
                    dividend = _sx(dividend, 2)
            else:
                dividend = (self.getreg(2, sz, rex) << bits) | self.getreg(0, sz, rex)
                if op == 7:
                    dividend = _sx(dividend, 2 * sz) if 2 * sz in MASKS else (dividend - (1 << (2 * bits)) if dividend >> (2 * bits - 1) else dividend)
            divisor = v if op == 6 else _sx(v, sz)
            if divisor == 0:
                raise EmuError("divide by zero")
            q = abs(dividend) // abs(divisor)
            if (dividend < 0) != (divisor < 0):
                q = -q
            rem = dividend - q * divisor
            if sz == 1:
                self.setreg(0, 2, (q & 0xFF) | ((rem & 0xFF) << 8), rex)
            else:
                self.setreg(0, sz, q, rex)
                self.setreg(2, sz, rem, rex)
            return
        if b in (0xFA, 0xFB, 0xF4, 0xFC):
            if b == 0xFC:
                self.df = 0
            return
        if b == 0xFD:
            self.df = 1
            return
        if b in (0xFE, 0xFF):
            sz = 1 if b == 0xFE else size
            mod, reg, isreg, x = self.modrm(rex)
            op = reg & 7
            if op in (0, 1):
                v = self._rm_read(isreg, x, sz, rex, segbase)
                cf = self.cf
                res = self.flags_add(v, 1, 0, sz) if op == 0 else self.flags_sub(v, 1, 0, sz)
                self.cf = cf
                self._rm_write(isreg, x, sz, res, rex, segbase)
                return
            if op == 2:
                t = self._rm_read(isreg, x, 8, rex, segbase)
                self.push(self.rip)
                self.rip = t
                return
            if op == 4:
                self.rip = self._rm_read(isreg, x, 8, rex, segbase)
                return
            if op == 6:
                self.push(self._rm_read(isreg, x, 8, rex, segbase))
                return
            raise EmuError(f"FF /{op}")
        if b == 0x0F:
            return self.exec_0f(rex, size, osz16, segbase)
        if 0xD8 <= b <= 0xDF:
            return self.exec_x87(b, rex, segbase)
        raise EmuError(f"unimplemented opcode {b:#x}")

    def exec_0f(self, rex, size, osz16, segbase):
        r = self.r
        b = self.fetch(1)
        if 0x80 <= b <= 0x8F:
            d = _sx(self.fetch(4), 4)
            if self.cond(b & 15):
                self.rip = (self.rip + d) & M64
            return
        if 0x90 <= b <= 0x9F:
            mod, reg, isreg, x = self.modrm(rex)
            self._rm_write(isreg, x, 1, self.cond(b & 15), rex, segbase)
            return
        if 0x40 <= b <= 0x4F:
            mod, reg, isreg, x = self.modrm(rex)
            v = self._rm_read(isreg, x, size, rex, segbase)
            if self.cond(b & 15):
                self.setreg(reg, size, v, rex)
            elif size == 4:
                self.setreg(reg, 4, self.getreg(reg, 4, rex), rex)
            return
        if b in (0xB6, 0xB7, 0xBE, 0xBF):
            sz = 1 if b in (0xB6, 0xBE) else 2
            mod, reg, isreg, x = self.modrm(rex)
            v = self._rm_read(isreg, x, sz, rex, segbase)
            if b >= 0xBE:
                v = _sx(v, sz)
            self.setreg(reg, size, v, rex)
            return
        if b == 0xAF:
            mod, reg, isreg, x = self.modrm(rex)
            a = _sx(self.getreg(reg, size, rex), size)
            c = _sx(self._rm_read(isreg, x, size, rex, segbase), size)
            res = a * c
            self.setreg(reg, size, res, rex)
            self.cf = self.of = 0 if res == _sx(res, size) else 1
            return
        if b in (0xA3, 0xAB, 0xB3, 0xBB, 0xBA):
            mod, reg, isreg, x = self.modrm(rex)
            if b == 0xBA:
                op = reg & 7
                bit = self.fetch(1)
                kind = op - 4
            else:
                kind = {0xA3: 0, 0xAB: 1, 0xB3: 2, 0xBB: 3}[b]
                bit = _sx(self.getreg(reg, size, rex), size)
            if isreg:
                bit &= 8 * size - 1
                v = self.getreg(x, size, rex)
                self.cf = (v >> bit) & 1
                if kind == 1:
                    v |= 1 << bit
                elif kind == 2:
                    v &= ~(1 << bit)
                elif kind == 3:
                    v ^= 1 << bit
                if kind:
                    self.setreg(x, size, v, rex)
            else:
                addr = self.ea(x) + segbase
                if b == 0xBA:
                    bit &= 8 * size - 1
                addr += (bit >> 3)
                bit &= 7
                v = self.rd(addr, 1)
                self.cf = (v >> bit) & 1
                if kind == 1:
                    v |= 1 << bit
                elif kind == 2:
                    v &= ~(1 << bit)
                elif kind == 3:
                    v ^= 1 << bit
                if kind:
                    self.wr(addr, 1, v)
            return
        if b in (0xBC, 0xBD):
            mod, reg, isreg, x = self.modrm(rex)
            v = self._rm_read(isreg, x, size, rex, segbase)
            if not v:
                self.zf = 1
                return
            self.zf = 0
            if b == 0xBC:
                self.setreg(reg, size, (v & -v).bit_length() - 1, rex)
            else:
                self.setreg(reg, size, v.bit_length() - 1, rex)
            return
        if 0xC8 <= b <= 0xCF:
            n = (b & 7) | ((rex & 1) << 3)
            v = self.getreg(n, size, rex)
            self.setreg(n, size, int.from_bytes(v.to_bytes(size, "little"), "big"), rex)
            return
        if b == 0x31:   # RDTSC
            r[0] = self.steps & 0xFFFFFFFF
            r[2] = 0
            return
        if b == 0x1F:   # NOP r/m
            self.modrm(rex)
            return
        if b == 0xA2:   # CPUID
            r[0] = r[3] = r[1] = r[2] = 0
            return
        raise EmuError(f"unimplemented opcode 0F {b:#x}")

    # --------------------------------------------------------------- x87
    def fpush(self, v):
        self.st.append(float(v))

    def fpop(self):
        return self.st.pop()

    def sti(self, i):
        return self.st[-1 - i]

    def set_sti(self, i, v):
        self.st[-1 - i] = v

    def rd_f64(self, addr):
        return struct.unpack("<d", struct.pack("<Q", self.rd(addr, 8)))[0]

    def wr_f64(self, addr, v):
        self.wr(addr, 8, struct.unpack("<Q", struct.pack("<d", v))[0])

    def fcom_flags(self, a, b):
        """FCOMI-style: sets ZF,PF,CF."""
        if math.isnan(a) or math.isnan(b):
            self.zf = self.pf = self.cf = 1
        elif a > b:
            self.zf = self.pf = self.cf = 0
        elif a < b:
            self.zf = self.pf = 0
            self.cf = 1
        else:
            self.zf = 1
            self.pf = self.cf = 0
        self.of = self.sf = 0

    def fcom_sw(self, a, b):
        if math.isnan(a) or math.isnan(b):
            self.fsw_c = 0x4500
        elif a > b:
            self.fsw_c = 0
        elif a < b:
            self.fsw_c = 0x0100
        else:
            self.fsw_c = 0x4000

    def exec_x87(self, b, rex, segbase):
        mod, reg, isreg, x = self.modrm(rex)
        op = reg & 7
        if not isreg:
            addr = self.ea(x) + segbase
            if b == 0xDD:
                if op == 0:
                    self.fpush(self.rd_f64(addr))
                    return
                if op in (2, 3):
                    self.wr_f64(addr, self.st[-1])
                    if op == 3:
                        self.fpop()
                    return
                if op == 1:   # FISTTP m64
                    v = self.fpop()
                    self.wr(addr, 8, int(v) if not (math.isnan(v) or math.isinf(v)) else 1 << 63)
                    return
            if b == 0xDF:
                if op == 5:   # FILD m64
                    self.fpush(float(_sx(self.rd(addr, 8), 8)))
                    return
                if op == 7:   # FISTP m64
                    v = self.fpop()
                    self.wr(addr, 8, _fist(v))
                    return
                if op == 0:   # FILD m16
                    self.fpush(float(_sx(self.rd(addr, 2), 2)))
                    return
                if op in (2, 3):   # FIST/FISTP m16
                    v = self.st[-1]
                    self.wr(addr, 2, _fist(v))
                    if op == 3:
                        self.fpop()
                    return
            if b == 0xDB:
                if op == 0:   # FILD m32
                    self.fpush(float(_sx(self.rd(addr, 4), 4)))
                    return
                if op in (2, 3):
                    v = self.st[-1]
                    self.wr(addr, 4, _fist(v))
                    if op == 3:
                        self.fpop()
                    return
                if op == 5:   # FLD m80
                    self.fpush(_f80(self.rd(addr, 8), self.rd(addr + 8, 2)))
                    return
                if op == 7:   # FSTP m80
                    m, e = _to_f80(self.fpop())
                    self.wr(addr, 8, m)
                    self.wr(addr + 8, 2, e)
                    return
            if b == 0xD9:
                if op == 0:   # FLD m32
                    self.fpush(struct.unpack("<f", struct.pack("<I", self.rd(addr, 4)))[0])
                    return
                if op in (2, 3):
                    self.wr(addr, 4, struct.unpack("<I", struct.pack("<f", self.st[-1]))[0])
                    if op == 3:
                        self.fpop()
                    return
                if op == 5:   # FLDCW
                    return
                if op == 7:   # FNSTCW
                    self.wr(addr, 2, 0x037F)
                    return
            if b == 0xDC or b == 0xD8:
                if b == 0xDC:
                    v = self.rd_f64(addr)
                else:
                    v = struct.unpack("<f", struct.pack("<I", self.rd(addr, 4)))[0]
                self.farith(op, 0, v, False)
                return
            if b == 0xDA or b == 0xDE:
                sz = 4 if b == 0xDA else 2
                v = float(_sx(self.rd(addr, sz), sz))
                self.farith(op, 0, v, False)
                return
            if b == 0xDD and op == 7:   # FNSTSW m16
                self.wr(addr, 2, self.fsw())
                return
            raise EmuError(f"x87 {b:#x} /{op} mem")
        i = x & 7
        if b == 0xD9:
            if op == 0:   # FLD ST(i)
                self.fpush(self.sti(i))
                return
            if op == 1:   # FXCH
                a, c = self.sti(0), self.sti(i)
                self.set_sti(0, c)
                self.set_sti(i, a)
                return
            if op == 4:
                if i == 0:
                    self.st[-1] = -self.st[-1]
                    return
                if i == 1:
                    self.st[-1] = abs(self.st[-1])
                    return
                if i == 4:   # FTST
                    self.fcom_sw(self.st[-1], 0.0)
                    return
                if i == 5:   # FXAM
                    return
            if op == 5:
                consts = {0: 1.0, 1: math.log2(10), 2: math.log2(math.e), 3: math.pi,
                          4: math.log10(2), 5: math.log(2), 6: 0.0}
                self.fpush(consts[i])
                return
            if op == 6:
                if i == 7:   # FINCSTP
                    if self.st:
                        self.st.insert(0, self.st.pop())
                    return
                if i == 6:   # FDECSTP
                    return
                if i == 0:   # F2XM1
                    self.st[-1] = 2.0 ** self.st[-1] - 1.0
                    return
                if i == 1:   # FYL2X
                    xx = self.fpop()
                    self.st[-1] = self.st[-1] * math.log2(xx)
                    return
                if i == 2:   # FPTAN
                    self.st[-1] = math.tan(self.st[-1])
                    self.fpush(1.0)
                    return
                if i == 3:   # FPATAN
                    xx = self.fpop()
                    self.st[-1] = math.atan2(self.st[-1], xx)
                    return
                if i == 5:   # FPREM1
                    self.st[-1] = math.remainder(self.st[-1], self.sti(1))
                    self.fsw_c &= ~0x400
                    return
            if op == 7:
                if i == 0:   # FPREM
                    a, c = self.st[-1], self.sti(1)
                    self.st[-1] = math.fmod(a, c)
                    self.fsw_c &= ~0x400
                    return
                if i == 2:
                    self.st[-1] = math.sqrt(self.st[-1])
                    return
                if i == 4:   # FRNDINT
                    self.st[-1] = float(round(self.st[-1]))
                    return
                if i == 5:   # FSCALE
                    self.st[-1] = math.ldexp(self.st[-1], int(self.sti(1)))
                    return
                if i == 6:
                    self.st[-1] = math.sin(self.st[-1])
                    return
                if i == 7:
                    self.st[-1] = math.cos(self.st[-1])
                    return
                if i == 3:   # FSINCOS
                    v = self.st[-1]
                    self.st[-1] = math.sin(v)
                    self.fpush(math.cos(v))
                    return
                if i == 1:   # FYL2XP1
                    xx = self.fpop()
                    self.st[-1] = self.st[-1] * math.log2(xx + 1)
                    return
        if b == 0xDD:
            if op == 0:   # FFREE
                return
            if op in (2, 3):   # FST/FSTP ST(i)
                self.set_sti(i, self.st[-1])
                if op == 3:
                    self.fpop()
                return
        if b == 0xDF and op == 4 and i == 0:   # FNSTSW AX
            self.setreg(0, 2, self.fsw(), 0)
            return
        if b in (0xDB, 0xDF) and op in (5, 6):   # FUCOMI/FCOMI(P)
            self.fcom_flags(self.st[-1], self.sti(i))
            if b == 0xDF:
                self.fpop()
            return
        if b == 0xD8:
            if op in (2, 3):
                self.fcom_sw(self.st[-1], self.sti(i))
                if op == 3:
                    self.fpop()
                return
            self.farith(op, 0, self.sti(i), False)
            return
        if b == 0xDC:
            self.farith(op, i, self.sti(i), True)
            return
        if b == 0xDE:
            if op == 3 and i == 1:   # FCOMPP
                self.fcom_sw(self.st[-1], self.sti(1))
                self.fpop()
                self.fpop()
                return
            self.farith(op, i, self.sti(i), True)
            self.fpop()
            return
        if b == 0xDA and op == 5 and i == 1:   # FUCOMPP
            self.fcom_sw(self.st[-1], self.sti(1))
            self.fpop()
            self.fpop()
            return
        raise EmuError(f"x87 {b:#x} /{op} st{i}")

    def fsw(self):
        top = (8 - len(self.st)) & 7
        return self.fsw_c | (top << 11)

    def farith(self, op, i, v, to_sti):
        """D8/DC arithmetic.  With to_sti the destination is ST(i) and the
        reversed forms swap (Intel's DC encoding quirk)."""
        if to_sti:
            dst = self.sti(i)
            src = self.st[-1]
            # DC: /4 is FSUBR?  Intel: DC E8+i = FSUB ST(i),ST0 ; DC E0+i = FSUBR ST(i),ST0
            o = {0: "add", 1: "mul", 4: "subr", 5: "sub", 6: "divr", 7: "div"}[op]
            res = _fop(o, dst, src)
            self.set_sti(i, res)
            return
        dst = self.st[-1]
        o = {0: "add", 1: "mul", 4: "sub", 5: "subr", 6: "div", 7: "divr"}.get(op)
        if o is None:
            if op in (2, 3):
                self.fcom_sw(dst, v)
                if op == 3:
                    self.fpop()
                return
            raise EmuError("farith")
        self.st[-1] = _fop(o, dst, v)


def _fop(o, a, b):
    if o == "add":
        return a + b
    if o == "mul":
        return a * b
    if o == "sub":
        return a - b
    if o == "subr":
        return b - a
    if o == "div":
        return _fdiv(a, b)
    if o == "divr":
        return _fdiv(b, a)
    raise EmuError(o)


def _fdiv(a, b):
    if b == 0.0:
        if a == 0.0 or math.isnan(a):
            return float("nan")
        return math.copysign(float("inf"), a) * math.copysign(1.0, b)
    return a / b


def _fist(v):
    if math.isnan(v) or math.isinf(v):
        return 1 << 63
    r = round(v)   # round to nearest even, the default x87 mode
    if not (-(1 << 63) <= r < (1 << 63)):
        return 1 << 63
    return int(r)


def _f80(mant, se):
    if mant == 0:
        return 0.0
    e = (se & 0x7FFF) - 16383 - 63
    v = math.ldexp(float(mant), e)
    return -v if se & 0x8000 else v


def _to_f80(v):
    if v == 0.0:
        return 0, 0x8000 if math.copysign(1.0, v) < 0 else 0
    m, e = math.frexp(abs(v))
    mant = int(m * (1 << 64)) & M64
    exp = e - 1 + 16383
    return mant, exp | (0x8000 if v < 0 else 0)


cpu = None


def get_cpu():
    global cpu
    if cpu is None:
        cpu = CPU()
    return cpu
