"""Generate consts.py from the TerryC headers.

The compiler port needs the numeric #define constants of the TerryC headers
(IC_ opcodes, CCF_ flags, HTT_ hash types, RT_ raw types, ...) as Python
names.  This script reads src/Kernel/KernelA.TH and src/Compiler/CompilerA.TH,
evaluates each `#define NAME <integer expression>` with TerryC operator
precedence and writes tools/terryc/consts.py.

Run it after changing those headers:

    python tools/terryc/gen_consts.py
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
HEADERS = [
    os.path.join(ROOT, "src", "Kernel", "KernelA.TH"),
    os.path.join(ROOT, "src", "Compiler", "CompilerA.TH"),
]
OUT = os.path.join(HERE, "consts.py")

# TerryC precedence, tightest first (see PREC_ in CompilerA.TH):
#   ` << >>   then * / %   then &   then ^   then |   then + -   then compares
#   then && ^^ ||
BIN_PREC = {
    "`": 1, "<<": 1, ">>": 1,
    "*": 2, "/": 2, "%": 2,
    "&": 3, "^": 4, "|": 5,
    "+": 6, "-": 6,
    "<": 7, ">": 7, "<=": 7, ">=": 7,
    "==": 8, "!=": 8,
    "&&": 9, "^^": 10, "||": 11,
}
TOKEN = re.compile(r"\s*(0[xX][0-9A-Fa-f]+|0[bB][01]+|\d+|'(?:[^'\\]|\\.)*'|[A-Za-z_][A-Za-z0-9_]*|<<|>>|<=|>=|==|!=|&&|\|\||\^\^|[-+*/%&|^~!()`<>])")


class EvalError(Exception):
    pass


def char_const(s):
    body = s[1:-1]
    out = []
    i = 0
    while i < len(body):
        c = body[i]
        if c == "\\":
            i += 1
            c = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(body[i], body[i])
        out.append(ord(c))
        i += 1
    v = 0
    for k, b in enumerate(out):
        v |= b << (8 * k)
    return v


def to_i64(v):
    v &= (1 << 64) - 1
    return v - (1 << 64) if v >> 63 else v


def evaluate(expr, env):
    toks = []
    pos = 0
    expr = expr.strip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m:
            raise EvalError(expr)
        toks.append(m.group(1))
        pos = m.end()
    i = [0]

    def peek():
        return toks[i[0]] if i[0] < len(toks) else None

    def unary():
        t = peek()
        if t is None:
            raise EvalError(expr)
        i[0] += 1
        if t == "(":
            v = binary(99)
            if peek() != ")":
                raise EvalError(expr)
            i[0] += 1
            return v
        if t == "-":
            return -unary()
        if t == "~":
            return ~unary()
        if t == "!":
            return int(not unary())
        if t == "+":
            return unary()
        if t[0] == "'":
            return char_const(t)
        if t[0].isdigit():
            if t[:2] in ("0x", "0X"):
                return int(t, 16)
            if t[:2] in ("0b", "0B"):
                return int(t[2:], 2)
            return int(t)
        if t in env:
            return env[t]
        raise EvalError(t)

    def binary(maxp):
        v = unary()
        while True:
            op = peek()
            if op not in BIN_PREC or BIN_PREC[op] > maxp:
                return v
            p = BIN_PREC[op]
            i[0] += 1
            # left assoc for all but `
            r = binary(p - 1) if op != "`" else binary(p)
            if op == "<<":
                v = v << r
            elif op == ">>":
                v = v >> r
            elif op == "*":
                v = v * r
            elif op == "/":
                v = int(v / r)
            elif op == "%":
                v = v - int(v / r) * r
            elif op == "&":
                v &= r
            elif op == "^":
                v ^= r
            elif op == "|":
                v |= r
            elif op == "+":
                v += r
            elif op == "-":
                v -= r
            elif op == "`":
                v = v ** r
            elif op == "<":
                v = int(v < r)
            elif op == ">":
                v = int(v > r)
            elif op == "<=":
                v = int(v <= r)
            elif op == ">=":
                v = int(v >= r)
            elif op == "==":
                v = int(v == r)
            elif op == "!=":
                v = int(v != r)
            elif op == "&&":
                v = int(bool(v) and bool(r))
            elif op == "||":
                v = int(bool(v) or bool(r))
            elif op == "^^":
                v = int(bool(v) != bool(r))
            v = to_i64(v)

    v = binary(99)
    if i[0] != len(toks):
        raise EvalError(expr)
    return to_i64(v)


BASE_ENV = {
    # Values of builtin/kernel names some header #defines use.
    "TRUE": 1, "FALSE": 0, "NULL": 0, "ON": 1, "OFF": 0,
}


def strip_comment(line):
    out = []
    in_str = False
    i = 0
    while i < len(line):
        c = line[i]
        if c == '"':
            in_str = not in_str
        if not in_str and line.startswith("//", i):
            break
        out.append(c)
        i += 1
    return "".join(out)


def main():
    env = dict(BASE_ENV)
    lines_out = []
    for hdr in HEADERS:
        text = open(hdr, "rb").read()
        z = text.find(b"\0")
        if z >= 0:
            text = text[:z]
        text = text.decode("latin-1").replace("$$", "$")
        # join continued lines
        text = re.sub(r"\\\r?\n", " ", text)
        rel = os.path.relpath(hdr, ROOT).replace(os.sep, "/")
        lines_out.append(f"\n# ---- {rel} ----")
        for line in text.split("\n"):
            m = re.match(r"\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)\s+(.*)$", line)
            if not m:
                continue
            name, body = m.group(1), strip_comment(m.group(2)).strip()
            if not body:
                continue
            try:
                v = evaluate(body, env)
            except (EvalError, ZeroDivisionError, IndexError):
                continue
            env[name] = v
            lines_out.append(f"{name} = {v:#x}" if abs(v) > 255 else f"{name} = {v}")
    header = ('"""Numeric #define constants of the TerryC headers.\n\n'
              'GENERATED by gen_consts.py from src/Kernel/KernelA.TH and\n'
              'src/Compiler/CompilerA.TH.  Do not edit by hand.\n"""\n'
              "# flake8: noqa\n")
    with open(OUT, "w", newline="\n") as f:
        f.write(header)
        f.write("\n".join(lines_out) + "\n")
    print(f"wrote {OUT}: {len(env) - len(BASE_ENV)} constants")


if __name__ == "__main__":
    main()
