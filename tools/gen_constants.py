#!/usr/bin/env python3
"""Generate pycompiler/constants.py from the .th headers in src/.

Parses every `#define NAME value` line from the header files and emits a
Python module with the same constants, so the port can never drift from
the headers' numeric values.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PREFIXES = ("TK_", "CCF_", "OPTf_", "HTT_", "IC_", "REG_", "PREC_", "ASSOCF_",
            "ST_", "OP_", "FLG_", "CCF", "CH_", "KW_", "AKW_", "HTF_", "HTG_")


def parse_defines(path):
    out = []
    with open(path, "rb") as f:
        text = f.read().decode("latin-1")
    for line in text.splitlines():
        line = line.split("//", 1)[0].rstrip()
        m = re.match(r"\s*#define\s+(\w+)\s+(.+)$", line)
        if m and m.group(1).startswith(PREFIXES):
            out.append((m.group(1), m.group(2).strip()))
    return out


def parse_defines_continued(path):
    """Like parse_defines but joins backslash-continued #define lines."""
    out = []
    with open(path, "rb") as f:
        text = f.read().decode("latin-1")
    lines = [l.split("//", 1)[0].rstrip() for l in text.splitlines()]
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"\s*#define\s+(\w+)\s+(.+)$", line)
        if m:
            val = m.group(2)
            while val.endswith("\\") and i + 1 < len(lines):
                i += 1
                val = val[:-1].rstrip() + " " + lines[i].strip()
            if m.group(1).startswith(PREFIXES):
                out.append((m.group(1), val.strip()))
        i += 1
    return out


def eval_value(value, env):
    """Convert a HolyC #define value expression to a Python expression."""
    v = value
    # HolyC integer suffixes / types that are not Python syntax
    v = re.sub(r"\bU(\d+)\b", "", v)
    v = re.sub(r"\b(I\d+)\b", "", v)
    v = v.replace("LL", "").replace("UL", "")
    v = v.replace("~0", "-1")
    try:
        result = eval(v, env)
    except Exception:
        return None
    if not isinstance(result, int):
        return None
    return result


def main():
    files = [
        "src/Kernel/KernelA.th",
        "src/Kernel/KernelB.th",
        "src/Kernel/KernelC.th",
        "src/Compiler/CompilerA.th",
        "src/Compiler/CompilerB.th",
    ]
    # Two passes: first collect raw values, then evaluate expressions that
    # reference other constants (PREC_* + ASSOCF_* etc.).
    raw = {}
    for rel in files:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            print("missing:", rel)
            continue
        for name, val in parse_defines_continued(path):
            if name not in raw:
                raw[name] = (val, rel)

    lines = ['"""Compiler constants, generated from src/**/*.th by',
             'tools/gen_constants.py. Do not edit by hand."""', '']
    env = {}
    unresolved = []
    for name in sorted(raw):
        val, rel = raw[name]
        if re.match(r"^[+-]?[0-9][0-9a-fA-FxXbB_]*$", val) or re.match(r"^0[xX][0-9a-fA-F_]+", val):
            try:
                num = eval(val, {})
            except Exception:
                unresolved.append((name, val))
                continue
            env[name] = num
            lines.append("%s = %s  # %s" % (name, hex(num), rel))
        else:
            resolved = eval_value(val, env)
            if resolved is None:
                unresolved.append((name, val))
                continue
            env[name] = resolved
            lines.append("%s = %s  # %s = %s" % (name, hex(resolved), rel, val))

    if unresolved:
        # Retry: some expressions reference constants defined later
        # alphabetically (e.g. HTG_SRC_SYM before HTT_DEFINE_STR).
        still = []
        for name, val in unresolved:
            if name in env:
                continue
            resolved = eval_value(val, env)
            if resolved is None:
                still.append((name, val))
                continue
            env[name] = resolved
            lines.append("%s = %s  # %s = %s" % (name, hex(resolved), rel, val))
        unresolved = still

    if unresolved:
        lines.append("")
        lines.append("# Constants the generator could not resolve (kept as")
        lines.append("# comments so nothing silently goes missing):")
        for name, val in unresolved:
            lines.append("# %s = %s" % (name, val))

    with open(os.path.join(ROOT, "pycompiler", "constants.py"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote", len(env), "constants,", len(unresolved), "unresolved")
    for name, val in unresolved[:20]:
        print("  unresolved:", name, "=", val)


if __name__ == "__main__":
    main()