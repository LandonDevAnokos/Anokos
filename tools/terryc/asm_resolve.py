"""Resolving asm label references: port of src/Compiler/AsmResolve.TC.

An asm operand that names a label not yet defined is compiled to code and
recorded as a CAsmUnresolvedRef (AsmUnresolvedAdd).  AOTLocalsResolve
patches `@@` labels at the next `::` label; AOTGlblsResolve patches the
rest at the end of the module, patches calls to functions that were
extern when called (CExternUsage), and makes the import/export entries.
"""
from consts import *  # noqa: F401,F403
from structs import *  # noqa: F401,F403
from rt import *  # noqa: F401,F403

IET_A64_B26 = 32      # Arm64Lib.TC
IET_A64_FIRST = IET_A64_B26


def AsmResolve(cc, tmpu, label, undefined):
    """AsmResolve (AsmResolve.TC): run the operand's code and patch it in,
    or make import entries for undefined (imported) symbols."""
    res = Call(tmpu.machine_code)
    if undefined:
        if tmpu.type >= IET_A64_FIRST:
            PrintErr("ARM64 asm can't reference undefined/imported symbol at line:%04d\n" % tmpu.line_num)
            LexExcept(cc)
        tmpauh = tmpu.asm_undef_hash
        while tmpauh:
            if tmpauh.hash.type & HTF_UNRESOLVED:
                tmpie = CAOTImportExport()
                tmpie.next = tmpauh.hash.ie_lst
                tmpauh.hash.ie_lst = tmpie
                tmpie.rip = tmpu.rip
                tmpie.aot = cc.aot
                tmpie.type = tmpu.type
            tmpauh = tmpauh.next   # Technically, more than one won't work.
    elif tmpu.type >= IET_A64_FIRST:
        A64PatchRel(cc, tmpu.rip, tmpu.type, res - tmpu.rel_rip, label)
        return
    elif not (tmpu.type & IEF_IMM_NOT_REL):
        res = I64(res - tmpu.rel_rip)
        if (tmpu.type == IET_REL_I8 and not (I8_MIN <= res <= I8_MAX)) or \
                (tmpu.type == IET_REL_I16 and not (I16_MIN <= res <= I16_MAX)):
            PrintErr("Branch out of range at line:%04d %s\n" % (
                tmpu.line_num, (label or b"").decode("latin-1")))
            LexExcept(cc)
        if tmpu.U8_avail and tmpu.type > IET_IMM_U8 and -124 <= res <= 123:
            PrintWarn("could use I8 displacement at line:%04d %s %s\n" % (
                tmpu.line_num, (cc.aotc.last_label or b"").decode("latin-1"),
                (label or b"").decode("latin-1")))
    AOTStoreCodeU8At(cc, tmpu.rip, u8_at(res, 0))
    if tmpu.type >= IET_REL_I16:
        AOTStoreCodeU8At(cc, tmpu.rip + 1, u8_at(res, 1))
        if tmpu.type >= IET_REL_I32:
            AOTStoreCodeU8At(cc, tmpu.rip + 2, u8_at(res, 2), u8_at(res, 3))
            if tmpu.type >= IET_REL_I64:
                AOTStoreCodeU8At(cc, tmpu.rip + 4, u8_at(res, 4), u8_at(res, 5),
                                 u8_at(res, 6), u8_at(res, 7))


def AOTLocalsResolve(cc):
    """AOTLocalsResolve (AsmResolve.TC): resolve `@@` local labels, then
    start a new local label table."""
    aotc = cc.aotc
    tmpu = aotc.local_unresolved
    label = None
    while tmpu:
        undefined = False
        tmpu1 = tmpu.next
        tmpauh = tmpu.asm_undef_hash
        while tmpauh:
            if tmpauh.hash.type & HTF_UNRESOLVED:
                PrintErr("Undefined sym at line:%04d %s %s\n" % (
                    tmpu.line_num, (aotc.last_label or b"").decode("latin-1"),
                    tmpauh.hash.str.decode("latin-1")))
                LexExcept(cc)
            label = tmpauh.hash.str
            tmpauh = tmpauh.next
        if not undefined:
            AsmResolve(cc, tmpu, label, False)
        tmpu = tmpu1
    cc.htc.hash_table_lst = cc.htc.local_hash_table = HashTableNew(16)
    cc.htc.local_hash_table.next = cc.htc.glbl_hash_table
    aotc.local_unresolved = None


def AOTGlblsResolve(cc, tmpaot):
    """AOTGlblsResolve (AsmResolve.TC): resolve global asm references,
    patch extern calls, queue import and export entries on tmpaot."""
    aotc = cc.aotc
    tmpf = None
    tmpu = aotc.glbl_unresolved
    while tmpu:
        label = None
        undefined = False
        tmpu1 = tmpu.next
        tmpauh = tmpu.asm_undef_hash
        while tmpauh:
            if tmpauh.hash.type & HTF_UNRESOLVED:
                tmpex = tmpauh.hash
                ok = False
                if tmpex.type & HTT_EXPORT_SYS_SYM and tmpex.type & HTF_UNRESOLVED and \
                        not (tmpex.type & HTF_IMPORT):
                    tmpf = HashFind(tmpex.str, cc.htc.hash_table_lst, HTT_FUN)
                    if tmpf and not Bt(tmpf.flags, Cf_EXTERN):
                        ok = True
                if ok:
                    tmpex.val = tmpf.exe_addr
                    tmpex.type &= ~HTF_UNRESOLVED
                    label = tmpauh.hash.str
                else:
                    if not (tmpex.type & HTF_IMPORT):
                        if cc.htc.local_var_lst:
                            tmpex.type |= HTF_GOTO_LABEL
                            tmpex.use_cnt += 1
                        else:
                            PrintErr("Undefined sym at line:%04d %s\n" % (
                                tmpu.line_num, tmpex.str.decode("latin-1")))
                            LexExcept(cc)
                    elif undefined:
                        PrintErr("Two imports in same expression not allowed at line:%04d %s\n" % (
                            tmpu.line_num, tmpex.str.decode("latin-1")))
                        LexExcept(cc)
                    undefined = True
            else:
                label = tmpauh.hash.str
            tmpauh = tmpauh.next
        AsmResolve(cc, tmpu, label, undefined)
        tmpu = tmpu1

    table = cc.htc.glbl_hash_table
    for i in range(table.mask + 1):
        tmpex = table.body[i]
        while tmpex:
            if tmpex.type & (HTF_IMPORT | HTF_GOTO_LABEL):
                tmpie = tmpex.ie_lst
                if tmpex.use_cnt and tmpie:
                    if tmpex.type & HTF_GOTO_LABEL:
                        tmpie.flags |= IEF_GOTO_LABEL
                    if tmpex.import_name:
                        tmpie.str = StrNew(tmpex.import_name)
                    else:
                        tmpie.str = StrNew(tmpex.str)
                    while True:
                        tmpie1 = tmpie.next
                        QueIns(tmpie, tmpaot.last_ie)
                        tmpie = tmpie1
                        if not tmpie:
                            break
                    tmpex.ie_lst = None
            elif tmpex.type & (HTF_EXPORT | HTF_RESOLVE):
                if tmpex.type & HTF_UNRESOLVED:
                    PrintErr("Undefined sym at %s\n" % tmpex.str.decode("latin-1"))
                    LexExcept(cc)
                if tmpex.type & HTF_RESOLVE:
                    tmpf = tmpex
                    tmpeu = tmpf.ext_lst
                    while tmpeu:
                        tmpeu8 = tmpeu.next
                        if Bt(cc.opts, OPTf_ARM64):
                            A64PatchRel(cc, tmpeu.rip, IET_A64_B26,
                                        tmpf.exe_addr - tmpeu.rip, tmpf.str)
                        else:
                            j = tmpf.exe_addr - (tmpeu.rip + 4)
                            AOTStoreCodeU8At(cc, tmpeu.rip, u8_at(j, 0), u8_at(j, 1),
                                             u8_at(j, 2), u8_at(j, 3))
                        tmpeu = tmpeu8
                if tmpex.type & HTF_EXPORT:
                    tmpie = CAOTImportExport()
                    tmpie.type = IET_REL32_EXPORT
                    if tmpex.type & HTT_FUN:
                        tmpie.rip = tmpf.exe_addr    # (sic) tmpf, set above
                    elif tmpex.type & HTT_GLBL_VAR:
                        tmpie.rip = tmpex.data_addr_rip
                    else:
                        tmpie.rip = tmpex.val
                    tmpie.aot = cc.aot
                    if tmpex.type & HTF_IMM:
                        tmpie.type += 1
                    tmpie.str = StrNew(tmpex.str)
                    tmpie.src_link = StrNew(tmpex.src_link) if tmpex.src_link is not None else None
                    QueIns(tmpie, tmpaot.last_ie)
            tmpex = tmpex.next


def AsmUnresolvedAdd(cc, machine_code, type_, rip, rel_rip, local_asm_undef_hash,
                     glbl_asm_undef_hash, line_num, U8_avail):
    """AsmUnresolvedAdd (AsmResolve.TC)."""
    tmpu = CAsmUnresolvedRef()
    tmpu.machine_code = machine_code
    tmpu.type = type_
    tmpu.rip = rip
    tmpu.rel_rip = rel_rip
    tmpu.aot = cc.aot
    tmpu.imm_flag = False
    tmpu.line_num = line_num
    tmpu.U8_avail = U8_avail
    tmpu.str = None
    if local_asm_undef_hash:
        tmpu.asm_undef_hash = local_asm_undef_hash
        tmpu.next = cc.aotc.local_unresolved
        cc.aotc.local_unresolved = tmpu
    else:
        tmpu.asm_undef_hash = glbl_asm_undef_hash
        tmpu.next = cc.aotc.glbl_unresolved
        cc.aotc.glbl_unresolved = tmpu
        if glbl_asm_undef_hash.hash.type & HTF_IMPORT:
            tmpu.str = StrNew(glbl_asm_undef_hash.hash.str)
            if glbl_asm_undef_hash.hash.type & HTF_IMM:
                tmpu.imm_flag = True
