"""Support-library equivalents of the kernel/compiler library functions the
port needs (from KMathB.HC, KExts.HC, OpCodes.DD, Adam libs).

Only the functions the compiler front end actually calls are reimplemented
here, with minimal-but-faithful behavior.
"""
import math
import os

from .constants import (
    AKW_ALIGN, AKW_BINFILE, AKW_DU8, AKW_DU16, AKW_DU32, AKW_DU64,
    AKW_DUP, AKW_USE16, AKW_USE32, AKW_USE64, AKW_IMPORT, AKW_LIST,
    AKW_NOLIST, AKW_ORG, AKW_I0, AKW_I8, AKW_I16, AKW_I32, AKW_I64,
    AKW_U0, AKW_U8, AKW_U16, AKW_U32, AKW_U64, AKW_F64,
    KW_INCLUDE, KW_DEFINE, KW_UNION, KW_CATCH, KW_CLASS, KW_TRY, KW_IF,
    KW_ELSE, KW_FOR, KW_WHILE, KW_EXTERN, KW__EXTERN, KW_RETURN,
    KW_SIZEOF, KW__INTERN, KW_DO, KW_ASM, KW_GOTO, KW_EXE, KW_BREAK,
    KW_SWITCH, KW_START, KW_END, KW_CASE, KW_DFT, KW_PUBLIC,
    KW_OFFSET, KW_IMPORT, KW__IMPORT, KW_IFDEF, KW_IFNDEF, KW_IFAOT,
    KW_IFJIT, KW_ENDIF, KW_ASSERT, KW_REG, KW_NOREG, KW_LASTCLASS,
    KW_NO_WARN, KW_HELP_INDEX, KW_HELP_FILE, KW_STATIC, KW_LOCK,
    KW_DEFINED, KW_INTERRUPT, KW_HASERRCODE, KW_ARGPOP, KW_NOARGPOP,
)

MASK64 = (1 << 64) - 1


def to_upper(ch):
    """ToUpper: ASCII only, matches HolyC's behavior (a-z -> A-Z, others
    unchanged)."""
    if 97 <= ch <= 122:
        return ch - 32
    return ch


def pow10_i64(i):
    """Pow10I64 (KMathB.HC): F64 power of ten. i>308 -> +inf, i<-308 -> 0.0."""
    if i > 308:
        return math.inf
    if i < -308:
        return 0.0
    return 10.0 ** i


def ext_dft(filename, extension):
    """ExtDft (kernel KExts): return filename + '.' + extension if filename
    has no extension, else return it unchanged. Extension is added without
    the leading dot."""
    base = os.path.basename(filename)
    if "." not in base:
        return filename + "." + extension
    return filename


def filename_abs(filename):
    """FileNameAbs (kernel KExts): absolute path of a file. On the real
    kernel this searches drives; here we just make the path absolute.
    Leading '/' paths are kept as-is; relative paths resolve against cwd."""
    if os.path.isabs(filename):
        return os.path.normpath(filename)
    return os.path.normpath(os.path.join(os.getcwd(), filename))


def file_read(filename):
    """FileRead (kernel KExts): read whole file into a bytes object."""
    with open(filename, "rb") as f:
        return f.read()


def cmd_line_pmt(cc):
    """CmdLinePmt: the real kernel asks the console for a command line when
    the compiler runs interactively. The Python port has no console loop;
    raise so callers know it isn't available (the file/CLI path never hits
    this)."""
    raise NotImplementedError("CmdLinePmt: interactive console not ported yet")


# Keyword tables. KW_* spellings and numbers come from Compiler/OpCodes.DD
# lines 140-187 (KEYWORD <name> <num>); ASM_KEYWORD lines 188-215.
KEYWORDS = {
    "include": KW_INCLUDE,
    "define": KW_DEFINE,
    "union": KW_UNION,
    "catch": KW_CATCH,
    "class": KW_CLASS,
    "try": KW_TRY,
    "if": KW_IF,
    "else": KW_ELSE,
    "for": KW_FOR,
    "while": KW_WHILE,
    "extern": KW_EXTERN,
    "_extern": KW__EXTERN,
    "return": KW_RETURN,
    "sizeof": KW_SIZEOF,
    "_intern": KW__INTERN,
    "do": KW_DO,
    "asm": KW_ASM,
    "goto": KW_GOTO,
    "exe": KW_EXE,
    "break": KW_BREAK,
    "switch": KW_SWITCH,
    "start": KW_START,
    "end": KW_END,
    "case": KW_CASE,
    "default": KW_DFT,
    "public": KW_PUBLIC,
    "offset": KW_OFFSET,
    "import": KW_IMPORT,
    "_import": KW__IMPORT,
    "ifdef": KW_IFDEF,
    "ifndef": KW_IFNDEF,
    "ifaot": KW_IFAOT,
    "ifjit": KW_IFJIT,
    "endif": KW_ENDIF,
    "assert": KW_ASSERT,
    "reg": KW_REG,
    "noreg": KW_NOREG,
    "lastclass": KW_LASTCLASS,
    "no_warn": KW_NO_WARN,
    "help_index": KW_HELP_INDEX,
    "help_file": KW_HELP_FILE,
    "static": KW_STATIC,
    "lock": KW_LOCK,
    "defined": KW_DEFINED,
    "interrupt": KW_INTERRUPT,
    "haserrcode": KW_HASERRCODE,
    "argpop": KW_ARGPOP,
    "noargpop": KW_NOARGPOP,
}

# Reverse map for error messages / disassembly.
KEYWORDS_R = {v: k for k, v in KEYWORDS.items()}

ASM_KEYWORDS = {
    "align": AKW_ALIGN,
    "org": AKW_ORG,
    "i0": AKW_I0,
    "i8": AKW_I8,
    "i16": AKW_I16,
    "i32": AKW_I32,
    "i64": AKW_I64,
    "u0": AKW_U0,
    "u8": AKW_U8,
    "u16": AKW_U16,
    "u32": AKW_U32,
    "u64": AKW_U64,
    "f64": AKW_F64,
    "du8": AKW_DU8,
    "du16": AKW_DU16,
    "du32": AKW_DU32,
    "du64": AKW_DU64,
    "dup": AKW_DUP,
    "use16": AKW_USE16,
    "use32": AKW_USE32,
    "use64": AKW_USE64,
    "import": AKW_IMPORT,
    "list": AKW_LIST,
    "nolist": AKW_NOLIST,
    "binfile": AKW_BINFILE,
}

ASM_KEYWORDS_R = {v: k for k, v in ASM_KEYWORDS.items()}