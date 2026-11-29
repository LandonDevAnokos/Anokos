"""Compiler options and stream output: port of src/Compiler/CMisc.TC.

Option(), StreamPrint() and friends act on `Fs->last_cc`, the innermost
compile on the task's queue (inside `#exe {}` that is the compile running
the block).  These are the compiler-side versions with Python arguments
(bytes for %s); the `#exe` interpreter binds its own wrappers in kernel.py.
LastFun (asm) and CmdLinePmt (the interactive prompt) are not ported.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403
import vfs


def Option(num, val):
    """Option (CMisc.TC): set compiler option num to val, return old."""
    return BEqu(Fs.last_cc, "opts", num, val)


def GetOption(num):
    """GetOption (CMisc.TC)."""
    return Bt(Fs.last_cc.opts, num)


def PassTrace(i=0b10001111101):
    """PassTrace (CMisc.TC): which optimizer passes are displayed."""
    old = Fs.last_cc.pass_trace
    if i:
        Fs.last_cc.saved_pass_trace = i
    Fs.last_cc.pass_trace = i
    return old


def Trace(val=1):
    """Trace (CMisc.TC)."""
    return Option(OPTf_TRACE, val)


def Echo(val):
    """Echo (CMisc.TC)."""
    return Option(OPTf_ECHO, val)


def StreamPrint(fmt, *args):
    """StreamPrint (CMisc.TC): inject text into the compile stream of the
    current #exe{} block (appended to the last CStreamBlk)."""
    buf = MStrPrint(fmt, *args)
    cc = Fs.last_cc
    tmpe = cc.last_stream_blk
    if tmpe is not cc.streams:
        tmpe.body = (tmpe.body or b"") + buf
    else:
        PrintErr("No exe{} blk\n")


def StreamDir():
    """StreamDir (CMisc.TC): stream the current file's directory as a
    string literal (what __DIR__ expands to)."""
    dirname = vfs.DirFile(Fs.last_cc.lex_include_stk.full_name)
    if dirname:
        StreamPrint(b'"%s"', dirname)


def LexD2I32(cc, p):
    """LexD2I32 (CMisc.TC): Not TerryC. Sprite-like lex 2D point."""
    if cc.token != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)   # Skip (
    p.x = I32(LexExpressionI64(cc))
    if cc.token != ord(","):
        LexExcept(cc, "Expecting ',' at ")
    Lex(cc)   # Skip ,
    p.y = I32(LexExpressionI64(cc))
    if cc.token != ord(")"):
        LexExcept(cc, "Expecting ')' at ")
    Lex(cc)   # Skip )
    return p


def LexD3I32(cc, p):
    """LexD3I32 (CMisc.TC): Not TerryC. Sprite-like lex 3D point."""
    if cc.token != ord("("):
        LexExcept(cc, "Expecting '(' at ")
    Lex(cc)   # Skip (
    p.x = I32(LexExpressionI64(cc))
    if cc.token != ord(","):
        LexExcept(cc, "Expecting ',' at ")
    Lex(cc)   # Skip ,
    p.y = I32(LexExpressionI64(cc))
    if cc.token != ord(","):
        LexExcept(cc, "Expecting ',' at ")
    Lex(cc)   # Skip ,
    p.z = I32(LexExpressionI64(cc))
    if cc.token != ord(")"):
        LexExcept(cc, "Expecting ')' at ")
    Lex(cc)   # Skip )
    return p
