"""Float code templates: Templates.TC, assembled by the port's assembler.

src/Compiler/Templates.TC is an `asm {}` block that is part of the compiler
module.  It defines five tables of U32 addresses,

    CMP_TEMPLATES, CMP_TEMPLATES_DONT_POP, CMP_TEMPLATES_DONT_PUSH,
    CMP_TEMPLATES_DONT_PUSH_POP, CMP_TEMPLATES_DONT_PUSH2

(`_extern`ed in CExts.TC as cmp_templates[], cmp_templates_dont_pop[]...),
and template op i of a table is the code from tbl[i] to tbl[i+1].
ICCopyTemplate (BackFA.TC) copies those bytes into an intermediate code.

The port doesn't keep a copy of those bytes: on first use it assembles
Templates.TC with its own assembler, as an AOT module through CmpBuf
(CMain.TC), and reads the tables from the result.  The tables' labels are
`::` labels, so they are exports of that module; their DU32 entries hold
offsets in the module (it is assembled at rip 0).

`load_templates()` can be called once after CInit() to do this up front.
"""
import os

from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import vfs

TABLES = {
    "cmp_templates": b"CMP_TEMPLATES",
    "cmp_templates_dont_pop": b"CMP_TEMPLATES_DONT_POP",
    "cmp_templates_dont_push": b"CMP_TEMPLATES_DONT_PUSH",
    "cmp_templates_dont_push_pop": b"CMP_TEMPLATES_DONT_PUSH_POP",
    "cmp_templates_dont_push2": b"CMP_TEMPLATES_DONT_PUSH2",
}
TEMPLATES_NUM = CMP_TEMPLATE_ATAN + 1     # ops; each table has one more entry

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(os.path.dirname(_HERE)), "src")

_templates = None    # table name -> list of TEMPLATES_NUM bytes objects


def _aot_exports(aot):
    """name -> rip of the export entries of a compiled CAOT."""
    res = {}
    head = aot.ie
    e = head.next
    name = None
    while e is not head:
        if e.str:
            name = StrNew(e.str)
        if IET_REL32_EXPORT <= e.type <= IET_IMM64_EXPORT and name is not None:
            res[name] = e.rip
        e = e.next
    return res


def load_templates():
    """Assemble Templates.TC (CmpBuf of `#include "::/Compiler/Templates.TC"`)
    and split its tables into byte strings."""
    global _templates
    if _templates is not None:
        return _templates
    if getattr(vfs, "_root", None) is None:
        vfs.mount(_SRC)
    aot = CmpBuf(b'#include "::/Compiler/Templates.TC"')
    if aot is None:
        raise RuntimeError("templates.py: assembling Templates.TC failed")
    code = aot.buf
    if code is not None and not isinstance(code, (bytes, bytearray)):
        code = code.data      # a CodeBuf
    code = bytes(code or b"")
    exports = _aot_exports(aot)
    res = {}
    for tbl, label in TABLES.items():
        if label not in exports:
            raise RuntimeError(f"templates.py: no {label.decode()} in Templates.TC")
        off = exports[label]
        ents = [int.from_bytes(code[off + 4 * k:off + 4 * k + 4], "little")
                for k in range(TEMPLATES_NUM + 1)]
        res[tbl] = [code[ents[k]:ents[k + 1]] if ents[k + 1] >= ents[k] else b""
                    for k in range(TEMPLATES_NUM)]
    _templates = res
    return res


def template_bytes(table, op):
    """The bytes of template `op` (CMP_TEMPLATE_xxx) of a table:
    table[op]..table[op+1] in TerryC.  `table` is one of TABLES' keys."""
    t = _templates if _templates is not None else load_templates()
    return t[table][op]
