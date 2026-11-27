"""Link the port's modules into one namespace, like TerryC's.

In TerryC every function of the compiler is global: PrsExp.TC calls
OptPass012 of OptPass012.TC without importing anything.  The port keeps
one Python module per TerryC file and keeps the TerryC names, so a
function body can be translated line by line.  `link()` then makes every
function and class defined in any module visible in every other module,
the way the TerryC compiler's single hash table does.

Names a module defines itself are never overwritten.  Only names that
start with an uppercase letter (TerryC functions such as PrsExpression)
or that a module lists in `__export__` are shared.
"""
import importlib
import sys

# One module per TerryC source file (src/Compiler), in Compiler.PRJ order,
# plus the port's own support modules.
MODULES = [
    "rt", "mem", "vfs", "doldoc", "cinit", "lexer", "asm_init",
    "prs_lib", "asm_lib", "asm_resolve", "asm",
    "opt_lib", "prs_exp", "prs_var", "cmisc", "cmain", "prs_stmt",
    "opt_pass012", "opt_pass3", "opt_pass4", "opt_pass5", "opt_pass6",
    "back_lib", "back_fa", "back_fb", "back_a", "back_b", "back_c", "templates",
    "opt_pass789a", "back_arm64", "arm64_lib", "asm_arm64",
    "interp", "kernel", "binfile",
]

_linked = False


def link():
    global _linked
    if _linked:
        return
    mods = []
    for name in MODULES:
        try:
            mods.append(importlib.import_module(name))
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
    shared = {}
    for m in mods:
        exp = set(getattr(m, "__export__", ()))
        for k, v in vars(m).items():
            if k.startswith("__"):
                continue
            own = getattr(v, "__module__", None) == m.__name__
            if (own and (k[:1].isupper() or k in exp)) or k in exp:
                if k in shared and shared[k] is not v:
                    other = getattr(shared[k], "__module__", "?")
                    sys.stderr.write(f"link: {k} defined in {other} and {m.__name__}\n")
                shared[k] = v
    for m in mods:
        g = vars(m)
        for k, v in shared.items():
            if k not in g:
                g[k] = v
    _linked = True
    return mods
