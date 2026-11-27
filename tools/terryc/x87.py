"""Bit-exact models of the x87 arithmetic TempleOS uses for float literals.

The lexer turns "0.03" into `i*Pow10I64(-k)` (Lex.TC), where Pow10I64 reads
a table the kernel fills at boot with Pow10(i) (KMain), and Pow10 is the
x87 routine _POW10 in Kernel/KMathA: with the rounding control set to
"chop" it computes 2^(x*log2(10)) through FLDL2T, FMUL, FRNDINT, F2XM1 and
FSCALE.  The results are often 1 ulp away from the correctly rounded
power of ten, and the in-OS compiler bakes those exact bits into the
binaries, so the port has to reproduce them.

Values are computed exactly with Fractions and rounded to the 64-bit
(extended) or 53-bit (double) significand with the x87 rounding mode in
effect.  F2XM1 is modeled as correctly rounded.
"""
from decimal import Decimal, getcontext
from fractions import Fraction
import math

getcontext().prec = 80


def _round(v, bits, mode):
    """Round Fraction v to `bits` significant bits: mode "chop" (toward
    zero) or "near" (to nearest, ties to even)."""
    if v == 0:
        return Fraction(0)
    neg = v < 0
    a = -v if neg else v
    # exponent e with 2^e <= a < 2^(e+1)
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if Fraction(2) ** e > a:
        e -= 1
    scale = bits - 1 - e
    x = a * (Fraction(2) ** scale)
    q, r = divmod(x.numerator, x.denominator)
    if mode == "near":
        twice = 2 * r
        if twice > x.denominator or (twice == x.denominator and q & 1):
            q += 1
    res = Fraction(q) / (Fraction(2) ** scale)
    return -res if neg else res


def _dec(fr):
    return Decimal(fr.numerator) / Decimal(fr.denominator)


def _frac(d):
    return Fraction(d)


_L2T = None


def _log2_10():
    global _L2T
    if _L2T is None:
        exact = Decimal(10).ln() / Decimal(2).ln()
        _L2T = _round(Fraction(exact), 64, "chop")   # FLDL2T with RC=chop
    return _L2T


def _exp2(f):
    """2^f for a Fraction f, to ~80 decimal digits."""
    return Fraction((_dec(f) * Decimal(2).ln()).exp())


_pow10_cache = {}


def Pow10(x):
    """_POW10 (KMathA.TC) for an integer x: the F64 the kernel's table
    pow10_I64[] holds."""
    if x in _pow10_cache:
        return _pow10_cache[x]
    if x == 0:
        # 2^0: F2XM1(0)=0, +1 = 1, FSCALE by 0.
        _pow10_cache[x] = 1.0
        return 1.0
    xf = Fraction(x)
    t80 = _round(xf * _log2_10(), 64, "chop")          # FMULP
    t_d = _round(t80, 53, "chop")                        # FST U64 (chop)
    n = int(t80)                                          # FRNDINT (chop)
    f = t_d - n                                           # FSUBRP (exact)
    r1 = _round(_exp2(f) - 1, 64, "chop")               # F2XM1
    r2 = _round(1 + r1, 64, "chop")                     # FLD1 FADDP
    m = _round(r2, 53, "chop")                          # FSTP U64
    nt = int(t_d)                                         # FSCALE truncates ST1
    try:
        res = math.ldexp(float(m), nt)
    except OverflowError:
        res = float("inf")
    _pow10_cache[x] = res
    return res


def Pow10I64(i):
    """Pow10I64 (KMathB.TC)."""
    if i > 308:
        return float("inf")
    if i < -308:
        return 0.0
    return Pow10(i)


def mul_i64_f64(i, d):
    """`i*d` for an I64 i and an F64 d as TerryC compiles it: FILD, FMUL in
    extended precision (round to nearest), then stored as F64."""
    if d == 0 or i == 0 or math.isinf(d) or math.isnan(d):
        return float(i) * d
    p = _round(Fraction(i) * Fraction(d), 64, "near")
    p = _round(p, 53, "near")
    try:
        return float(p)
    except OverflowError:
        return math.copysign(float("inf"), float(i) * d)
