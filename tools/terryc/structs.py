"""Python mirrors of the compiler's TerryC classes.

Each class here mirrors a TerryC class of src/Kernel/KernelA.TH or
src/Compiler/CompilerA.TH with the SAME field names, so ported code reads
like the original: `cc->coc.coc_head.next` becomes `cc.coc.coc_head.next`.

Conventions (see README.md, "Porting conventions"):

* Pointers are Python object references; NULL is None.  Integer fields
  default to 0, pointer fields to None.
* An embedded struct (`CICArg arg1`, `CArrayDim dim`) is a sub-object owned
  by its parent.  `MemCpy` of a whole struct is `dst.copy_from(src)`, which
  copies field VALUES and keeps the destination object's identity.  That is
  what keeps queue sentinels such as `cc->coc.coc_head` valid when a
  CCodeCtrl is saved and restored (COCPush/COCPop).
* `CICArg.type` (a U16 CICType) is a plain int: `.type.mode` is
  `(a.type >> 8)`, `.type.raw_type` is `(a.type & 0xFF)`.
* Pointer-to-class levels: PrsClassNew/PrsFunNew allocate PTR_STARS_NUM+1
  consecutive classes; `tmpc+n` in TerryC is `cls_add(tmpc, n)` here (see
  rt.py), which indexes `tmpc.stars`.
* Machine code of one intermediate code (`ic_body`) is a bytearray; the tree
  links (`t.arg1_tree`...) that share its union are separate attributes.
"""
from consts import *  # noqa: F401,F403


class Obj:
    """Base for struct mirrors: field-wise copy like MemCpy of a struct."""
    __slots__ = ()

    def copy_from(self, other):
        for k in self.field_names():
            v = getattr(other, k)
            if isinstance(v, (CICArg, CArrayDim, CICTreeLinks)):
                getattr(self, k).copy_from(v)
            else:
                setattr(self, k, v)

    @classmethod
    def field_names(cls):
        names = []
        for c in reversed(cls.__mro__):
            names.extend(getattr(c, "__slots__", ()))
        return [n for n in names if n != "__weakref__"]

    def __repr__(self):
        s = getattr(self, "str", None)
        return f"<{type(self).__name__} {s!r}>" if s is not None else f"<{type(self).__name__} @{id(self):x}>"


# ---------------------------------------------------------------- hashing

class CHash(Obj):
    __slots__ = ("next", "str", "type", "use_cnt")

    def __init__(self):
        self.next = None
        self.str = None      # bytes, no NUL terminator
        self.type = 0
        self.use_cnt = 0


class CHashTable(Obj):
    __slots__ = ("next", "mask", "locked_flags", "body", "name")

    def __init__(self, size=0):
        self.next = None
        self.mask = size - 1
        self.locked_flags = 0
        self.body = [None] * size
        self.name = None     # debugging aid only


class CHashGeneric(CHash):
    __slots__ = ("user_data0", "user_data1", "user_data2")

    def __init__(self):
        CHash.__init__(self)
        self.user_data0 = 0
        self.user_data1 = 0
        self.user_data2 = 0


class CHashReg(CHash):
    __slots__ = ("reg_num", "reg_type")

    def __init__(self):
        CHash.__init__(self)
        self.reg_num = 0
        self.reg_type = 0


class CHashSrcSym(CHash):
    __slots__ = ("src_link", "idx", "dbg_info", "import_name", "ie_lst")

    def __init__(self):
        CHash.__init__(self)
        self.src_link = None
        self.idx = None
        self.dbg_info = None
        self.import_name = None
        self.ie_lst = None


class CHashExport(CHashSrcSym):
    __slots__ = ("val",)

    def __init__(self):
        CHashSrcSym.__init__(self)
        self.val = 0


class CHashImport(CHashSrcSym):
    __slots__ = ("module_base", "module_header_entry")

    def __init__(self):
        CHashSrcSym.__init__(self)
        self.module_base = None
        self.module_header_entry = None


class CHashDefineStr(CHashSrcSym):
    __slots__ = ("data", "sub_idx", "cnt")

    def __init__(self):
        CHashSrcSym.__init__(self)
        self.data = None     # bytes, no NUL terminator
        self.sub_idx = None
        self.cnt = 0


class CDbgInfo(Obj):
    __slots__ = ("min_line", "max_line", "body")

    def __init__(self, num=1):
        self.min_line = 0
        self.max_line = 0
        self.body = [0] * num   # U32 values


class CArrayDim(Obj):
    __slots__ = ("next", "cnt", "total_cnt")

    def __init__(self):
        self.next = None
        self.cnt = 0
        self.total_cnt = 0


class CMemberLstMeta(Obj):
    __slots__ = ("next", "str", "flags", "user_data")

    def __init__(self):
        self.next = None
        self.str = None
        self.flags = 0
        self.user_data = 0


class CMemberLst(Obj):
    __slots__ = ("next", "left", "right", "left_class_base", "right_class_base",
                 "str", "member_class", "member_class_base", "meta", "use_cnt",
                 "flags", "reg", "pad", "offset", "size", "dim", "static_data",
                 "static_data_rip", "fun_ptr")

    def __init__(self):
        self.next = None
        self.left = None
        self.right = None
        self.left_class_base = None
        self.right_class_base = None
        self.str = None
        self.member_class = None
        self.member_class_base = None
        self.meta = None
        self.use_cnt = 0
        self.flags = 0
        self.reg = 0
        self.pad = 0
        self.offset = 0
        self.size = 0
        self.dim = CArrayDim()
        self.static_data = None
        self.static_data_rip = 0   # union with dft_val
        self.fun_ptr = None

    # union { I64 static_data_rip; I64 dft_val; }
    @property
    def dft_val(self):
        return self.static_data_rip

    @dft_val.setter
    def dft_val(self, v):
        self.static_data_rip = v


class CExternUsage(Obj):
    __slots__ = ("next", "rip")

    def __init__(self):
        self.next = None
        self.rip = 0


class CHashClass(CHashSrcSym):
    """A class.  PrsClassNew makes PTR_STARS_NUM+1 of them; `stars` is that
    shared array and `ptr_stars_cnt` this one's index in it."""
    __slots__ = ("size", "neg_offset", "member_cnt", "ptr_stars_cnt", "raw_type",
                 "flags", "member_lst_and_root", "member_class_base_root",
                 "last_in_member_lst", "base_class", "fwd_class", "stars")

    def __init__(self):
        CHashSrcSym.__init__(self)
        self.size = 0
        self.neg_offset = 0
        self.member_cnt = 0
        self.ptr_stars_cnt = 0
        self.raw_type = 0
        self.flags = 0
        self.member_lst_and_root = None
        self.member_class_base_root = None
        # TerryC: CMemberLst *last_in_member_lst, initially
        # &member_lst_and_root.  Here: either a CMemberLst or the class itself
        # (meaning "the head"); MemberAdd handles both.
        self.last_in_member_lst = None
        self.base_class = None
        self.fwd_class = None
        self.stars = None


class CHashFun(CHashClass):
    __slots__ = ("return_class", "arg_cnt", "pad", "used_reg_mask",
                 "clobbered_reg_mask", "exe_addr", "ext_lst")

    def __init__(self):
        CHashClass.__init__(self)
        self.return_class = None
        self.arg_cnt = 0
        self.pad = 0
        self.used_reg_mask = 0
        self.clobbered_reg_mask = 0
        self.exe_addr = 0
        self.ext_lst = None


class CHashGlblVar(CHashSrcSym):
    __slots__ = ("size", "flags", "var_class", "fun_ptr", "dim", "data_addr",
                 "data_addr_rip")

    def __init__(self):
        CHashSrcSym.__init__(self)
        self.size = 0
        self.flags = 0
        self.var_class = None
        self.fun_ptr = None
        self.dim = CArrayDim()
        self.data_addr = 0
        self.data_addr_rip = 0   # union with heap_glbl

    @property
    def heap_glbl(self):
        return self.data_addr_rip

    @heap_glbl.setter
    def heap_glbl(self, v):
        self.data_addr_rip = v


class CInst(Obj):
    __slots__ = ("ins_entry_num", "opcode_cnt", "opcode", "flags", "slash_val",
                 "uasm_slash_val", "opcode_modifier", "arg1", "arg2", "size1",
                 "size2", "pad")

    def __init__(self):
        self.ins_entry_num = 0
        self.opcode_cnt = 0
        self.opcode = [0, 0, 0, 0]
        self.flags = 0
        self.slash_val = 0
        self.uasm_slash_val = 0
        self.opcode_modifier = 0
        self.arg1 = 0
        self.arg2 = 0
        self.size1 = 0
        self.size2 = 0
        self.pad = 0


class CHashOpcode(CHash):
    __slots__ = ("inst_entry_cnt", "oc_flags", "ins")

    def __init__(self):
        CHash.__init__(self)
        self.inst_entry_cnt = 0
        self.oc_flags = 0
        self.ins = []        # list of CInst


# ---------------------------------------------------------- intermediate code

class CICArg(Obj):
    __slots__ = ("type", "reg", "disp")

    def __init__(self):
        self.type = 0    # U16 CICType: raw_type | mode<<8
        self.reg = 0     # U16: low is reg, high is index_reg+scale<<6
        self.disp = 0


class CICTreeLinks(Obj):
    __slots__ = ("arg1_class", "arg2_class", "arg1_tree", "arg2_tree", "class2")

    def __init__(self):
        self.arg1_class = None
        self.arg2_class = None
        self.arg1_tree = None
        self.arg2_tree = None
        self.class2 = None


class CIntermediateCodeBase(Obj):
    __slots__ = ("next", "last", "ic_code", "ic_precedence", "ic_cnt",
                 "ic_last_start")

    def __init__(self):
        self.next = self
        self.last = self
        self.ic_code = 0
        self.ic_precedence = 0
        self.ic_cnt = 0
        self.ic_last_start = 0


class CIntermediateCode(CIntermediateCodeBase):
    __slots__ = ("ic_flags", "ic_data", "ic_line", "ic_class", "ic_class2",
                 "arg1", "arg2", "res", "arg1_type_pointed_to", "ic_body", "t")

    def __init__(self):
        CIntermediateCodeBase.__init__(self)
        self.ic_flags = 0
        self.ic_data = 0
        self.ic_line = 0
        self.ic_class = None
        self.ic_class2 = None
        self.arg1 = CICArg()
        self.arg2 = CICArg()
        self.res = CICArg()
        self.arg1_type_pointed_to = 0
        self.ic_body = bytearray(IC_BODY_SIZE)
        self.t = CICTreeLinks()

    def copy_from(self, other):
        Obj.copy_from(self, other)
        self.ic_body = bytearray(other.ic_body)


class CPrsStk(Obj):
    __slots__ = ("ptr", "stk", "ptr2", "stk2")

    def __init__(self):
        self.ptr = 0
        self.stk = [0] * 256
        self.ptr2 = 0
        self.stk2 = [0] * 256


class CCodeMisc(Obj):
    __slots__ = ("next", "last", "fwd", "dft", "begin", "str", "type", "flags",
                 "use_cnt", "addr", "st_len", "u2")

    def __init__(self):
        self.next = self
        self.last = self
        self.fwd = None
        self.dft = None
        self.begin = None
        self.str = None
        self.type = 0
        self.flags = 0
        self.use_cnt = 0
        self.addr = 0
        self.st_len = 0     # union: st_len/num_consts/range/rip
        self.u2 = None      # union: jmp_table/float_consts/dim/h

    num_consts = property(lambda s: s.st_len, lambda s, v: setattr(s, "st_len", v))
    range = property(lambda s: s.st_len, lambda s, v: setattr(s, "st_len", v))
    rip = property(lambda s: s.st_len, lambda s, v: setattr(s, "st_len", v))
    jmp_table = property(lambda s: s.u2, lambda s, v: setattr(s, "u2", v))
    float_consts = property(lambda s: s.u2, lambda s, v: setattr(s, "u2", v))
    dim = property(lambda s: s.u2, lambda s, v: setattr(s, "u2", v))
    h = property(lambda s: s.u2, lambda s, v: setattr(s, "u2", v))


class CCodeCtrl(Obj):
    """`coc_next_misc`/`coc_last_misc` are the next/last of the CCodeMisc
    queue whose sentinel is `&coc->coc_next_misc`; that sentinel is the
    `misc` object here."""
    __slots__ = ("coc_next", "misc", "coc_head")

    def __init__(self):
        self.coc_next = None
        self.misc = CCodeMisc()
        self.coc_head = CIntermediateCodeBase()

    coc_next_misc = property(lambda s: s.misc.next, lambda s, v: setattr(s.misc, "next", v))
    coc_last_misc = property(lambda s: s.misc.last, lambda s, v: setattr(s.misc, "last", v))

    def copy_from(self, other):
        """MemCpy(dst,src,sizeof(CCodeCtrl)): copy the sentinels' links."""
        self.coc_next = other.coc_next
        self.misc.next = other.misc.next
        self.misc.last = other.misc.last
        h, o = self.coc_head, other.coc_head
        h.next, h.last = o.next, o.last
        h.ic_code, h.ic_precedence = o.ic_code, o.ic_precedence
        h.ic_cnt, h.ic_last_start = o.ic_cnt, o.ic_last_start


# --------------------------------------------------------------- assembler

class CAbsCntsI64(Obj):
    __slots__ = ("abs_addres", "c_addres", "externs")

    def __init__(self):
        self.abs_addres = 0
        self.c_addres = 0
        self.externs = 0

    def as_i64(self):
        return (self.abs_addres & 0xFFFF) | (self.c_addres & 0xFFFF) << 16 | (self.externs & 0xFFFFFFFF) << 32

    def set_i64(self, v):
        self.abs_addres = v & 0xFFFF
        self.c_addres = v >> 16 & 0xFFFF
        self.externs = v >> 32 & 0xFFFFFFFF


class CAsmUndefHash(Obj):
    __slots__ = ("next", "hash")

    def __init__(self):
        self.next = None
        self.hash = None


class CAsmNum(Obj):
    __slots__ = ("i", "machine_code", "local_asm_undef_hash", "glbl_asm_undef_hash",
                 "abs_cnts")

    def __init__(self):
        self.i = 0
        self.machine_code = None
        self.local_asm_undef_hash = None
        self.glbl_asm_undef_hash = None
        self.abs_cnts = CAbsCntsI64()

    def copy_from(self, other):
        self.i = other.i
        self.machine_code = other.machine_code
        self.local_asm_undef_hash = other.local_asm_undef_hash
        self.glbl_asm_undef_hash = other.glbl_asm_undef_hash
        self.abs_cnts.copy_from(other.abs_cnts)


class CAsmNum2(Obj):
    __slots__ = ("num", "U8_cnt", "rel", "imm_flag")

    def __init__(self):
        self.num = CAsmNum()
        self.U8_cnt = 0
        self.rel = 0
        self.imm_flag = 0

    def copy_from(self, other):
        self.num.copy_from(other.num)
        self.U8_cnt = other.U8_cnt
        self.rel = other.rel
        self.imm_flag = other.imm_flag


class CAsmIns(Obj):
    __slots__ = ("tmpins", "imm", "disp", "U8_cnt", "last_opcode_U8", "REX",
                 "ModrM", "SIB", "has_REX", "has_ModrM", "has_SIB",
                 "has_addr_prefix", "has_operand_prefix", "is_dft")

    def __init__(self):
        self.tmpins = None
        self.imm = CAsmNum2()
        self.disp = CAsmNum2()
        self.U8_cnt = 0
        self.last_opcode_U8 = 0
        self.REX = 0
        self.ModrM = 0
        self.SIB = 0
        self.has_REX = 0
        self.has_ModrM = 0
        self.has_SIB = 0
        self.has_addr_prefix = 0
        self.has_operand_prefix = 0
        self.is_dft = 0

    def copy_from(self, other):
        for k in self.field_names():
            v = getattr(other, k)
            if isinstance(v, CAsmNum2):
                getattr(self, k).copy_from(v)
            else:
                setattr(self, k, v)


class CAsmArg(Obj):
    __slots__ = ("num", "seg", "size", "reg1", "reg2", "reg1_type", "reg2_type",
                 "scale", "indirect", "imm_or_off_present", "just_seg")

    def __init__(self):
        self.num = CAsmNum()
        self.seg = 0
        self.size = 0
        self.reg1 = 0
        self.reg2 = 0
        self.reg1_type = 0
        self.reg2_type = 0
        self.scale = 0
        self.indirect = 0
        self.imm_or_off_present = 0
        self.just_seg = 0

    def copy_from(self, other):
        for k in self.field_names():
            v = getattr(other, k)
            if isinstance(v, CAsmNum):
                getattr(self, k).copy_from(v)
            else:
                setattr(self, k, v)


class CAsmUnresolvedRef(Obj):
    __slots__ = ("next", "type", "line_num", "machine_code", "rip", "rel_rip",
                 "aot", "str", "asm_undef_hash", "U8_avail", "imm_flag")

    def __init__(self):
        self.next = None
        self.type = 0
        self.line_num = 0
        self.machine_code = None
        self.rip = 0
        self.rel_rip = 0
        self.aot = None
        self.str = None
        self.asm_undef_hash = None
        self.U8_avail = 0
        self.imm_flag = 0


# --------------------------------------------------------------- AOT output

class CAOTImportExport(Obj):
    __slots__ = ("next", "last", "rip", "flags", "aot", "str", "src_link", "type")

    def __init__(self):
        self.next = self
        self.last = self
        self.rip = 0
        self.flags = 0
        self.aot = None
        self.str = None
        self.src_link = None
        self.type = 0


class CAOTAbsAddr(Obj):
    __slots__ = ("next", "rip", "type")

    def __init__(self):
        self.next = None
        self.rip = 0
        self.type = 0


class CAOTHeapGlblRef(Obj):
    __slots__ = ("next", "rip")

    def __init__(self):
        self.next = None
        self.rip = 0


class CAOTHeapGlbl(Obj):
    __slots__ = ("next", "str", "size", "references")

    def __init__(self):
        self.next = None
        self.str = None
        self.size = 0
        self.references = None


class IEHead(Obj):
    """Sentinel of a CAOT's import/export queue (`&aot->next_ie`)."""
    __slots__ = ("next", "last")

    def __init__(self):
        self.next = self
        self.last = self


class CAOT(Obj):
    __slots__ = ("next", "last", "buf", "rip", "rip2", "aot_U8s", "max_align_bits",
                 "org", "parent_aot", "ie", "abss", "heap_glbls", "arm64")

    def __init__(self):
        self.next = self
        self.last = self
        self.buf = None
        self.rip = 0
        self.rip2 = 0
        self.aot_U8s = 0
        self.max_align_bits = 0
        self.org = 0
        self.parent_aot = None
        self.ie = IEHead()   # &aot->next_ie
        self.abss = None
        self.heap_glbls = None
        self.arm64 = 0

    next_ie = property(lambda s: s.ie.next, lambda s, v: setattr(s.ie, "next", v))
    last_ie = property(lambda s: s.ie.last, lambda s, v: setattr(s.ie, "last", v))


class CAOTCtrl(Obj):
    """`bin`/`num_bin_U8s`: the module code is one bytearray here instead of
    a list of CAOTBinBlk blocks."""
    __slots__ = ("rip", "arg1", "arg2", "bin", "num_bin_U8s", "max_align_bits",
                 "org", "local_unresolved", "glbl_unresolved", "abss", "heap_glbls",
                 "lst_col", "lst_last_rip", "last_label", "lst_last_line",
                 "lst_last_lfn", "seg_size", "lst")

    def __init__(self):
        self.rip = 0
        self.arg1 = CAsmArg()
        self.arg2 = CAsmArg()
        self.bin = bytearray()
        self.num_bin_U8s = 0
        self.max_align_bits = 0
        self.org = 0
        self.local_unresolved = None
        self.glbl_unresolved = None
        self.abss = None
        self.heap_glbls = None
        self.lst_col = 0
        self.lst_last_rip = 0
        self.last_label = None
        self.lst_last_line = None
        self.lst_last_lfn = None
        self.seg_size = 0
        self.lst = 0


class CStreamBlk(Obj):
    __slots__ = ("next", "last", "body")

    def __init__(self):
        self.next = self
        self.last = self
        self.body = None


class StreamHead(Obj):
    """Sentinel of `cc->next_stream_blk` queue."""
    __slots__ = ("next", "last")

    def __init__(self):
        self.next = self
        self.last = self


# ------------------------------------------------------------------- lexer

class CLexFile(Obj):
    """One input on the include stack.  `buf` is a bytes object and
    `buf_ptr`/`line_start` are indexes into it (None for a NULL pointer).
    For DolDoc input (LFSF_DOC) `doc`/`cur_entry` are doldoc.Doc objects."""
    __slots__ = ("next", "buf", "buf_ptr", "line_num", "flags", "full_name",
                 "line_start", "doc", "cur_entry", "depth", "last_U16")

    def __init__(self):
        self.next = None
        self.buf = None
        self.buf_ptr = None
        self.line_num = 0
        self.flags = 0
        self.full_name = None
        self.line_start = None
        self.doc = None
        self.cur_entry = None
        self.depth = 0
        self.last_U16 = 0


class CLexHashTableContext(Obj):
    __slots__ = ("next", "old_flags", "hash_mask", "local_var_lst", "fun",
                 "hash_table_lst", "define_hash_table", "local_hash_table",
                 "glbl_hash_table")

    def __init__(self):
        self.next = None
        self.old_flags = 0
        self.hash_mask = 0
        self.local_var_lst = None
        self.fun = None
        self.hash_table_lst = None
        self.define_hash_table = None
        self.local_hash_table = None
        self.glbl_hash_table = None


class CCmpCtrl(Obj):
    """One compile (KernelA.TH CCmpCtrl).  The lexer's input pointer
    `cur_buf_ptr` is an index into `lex_include_stk.buf` (None = NULL)."""
    __slots__ = ("next", "last", "token", "flags", "cur_i64", "cur_f64", "cur_str",
                 "cur_str_len", "class_dol_offset", "dollar_buf", "dollar_cnt",
                 "cur_help_idx", "last_U16", "min_line", "max_line", "last_line_num",
                 "lock_cnt", "char_bmp_alpha_numeric", "htc", "hash_entry",
                 "abs_cnts", "asm_undef_hash", "local_var_entry", "lb_leave",
                 "cur_buf_ptr", "cur_buf", "lex_include_stk", "lex_prs_stk",
                 "fun_lex_file", "streams", "aot", "pass_", "opts", "pass_trace",
                 "saved_pass_trace", "error_cnt", "warning_cnt",
                 "cur_ic_float_op_num", "last_ic_float_op_num", "last_float_op_ic",
                 "last_dont_pushable", "last_dont_popable", "last_float_op_pos",
                 "dont_push_float", "coc", "ps", "aotc", "aot_depth", "pmt_line",
                 "ctx")

    def __init__(self):
        self.next = self
        self.last = self
        self.token = 0
        self.flags = 0
        self.cur_i64 = 0
        self.cur_f64 = 0.0
        self.cur_str = None
        self.cur_str_len = 0
        self.class_dol_offset = 0
        self.dollar_buf = None
        self.dollar_cnt = 0
        self.cur_help_idx = None
        self.last_U16 = 0
        self.min_line = 0
        self.max_line = 0
        self.last_line_num = 0
        self.lock_cnt = 0
        self.char_bmp_alpha_numeric = None
        self.htc = CLexHashTableContext()
        self.hash_entry = None
        self.abs_cnts = CAbsCntsI64()
        self.asm_undef_hash = None
        self.local_var_entry = None
        self.lb_leave = None
        self.cur_buf_ptr = None
        self.cur_buf = None
        self.lex_include_stk = None
        self.lex_prs_stk = None
        self.fun_lex_file = None
        self.streams = StreamHead()   # &cc->next_stream_blk
        self.aot = None
        self.pass_ = 0
        self.opts = 0
        self.pass_trace = 0
        self.saved_pass_trace = 0
        self.error_cnt = 0
        self.warning_cnt = 0
        self.cur_ic_float_op_num = 0
        self.last_ic_float_op_num = 0
        self.last_float_op_ic = None
        self.last_dont_pushable = 0
        self.last_dont_popable = 0
        self.last_float_op_pos = 0
        self.dont_push_float = 0
        self.coc = CCodeCtrl()
        self.ps = None
        self.aotc = None
        self.aot_depth = 0
        self.pmt_line = 0
        self.ctx = None      # the Compiler session (rt.Session) this cc belongs to

    # `pass` is a Python keyword: cc->pass is cc.pass_.
    next_stream_blk = property(lambda s: s.streams.next, lambda s, v: setattr(s.streams, "next", v))
    last_stream_blk = property(lambda s: s.streams.last, lambda s, v: setattr(s.streams, "last", v))


class CCmpGlbls(Obj):
    __slots__ = ("asm_hash", "internal_types", "ic_nop", "dual_U16_tokens1",
                 "dual_U16_tokens2", "dual_U16_tokens3", "binary_ops",
                 "num_reg_vars", "num_non_ptr_vars", "stk_tmps_mask", "reg_vars_mask",
                 "non_ptr_vars_mask", "to_reg_vars_map", "non_ptr_vars_map",
                 "size_arg_mask", "compiled_lines")

    def __init__(self):
        self.asm_hash = None
        self.internal_types = [None] * RT_RTS_NUM
        self.ic_nop = CIntermediateCode()
        self.dual_U16_tokens1 = None
        self.dual_U16_tokens2 = None
        self.dual_U16_tokens3 = None
        self.binary_ops = None
        self.num_reg_vars = 0
        self.num_non_ptr_vars = 0
        self.stk_tmps_mask = 0
        self.reg_vars_mask = 0
        self.non_ptr_vars_mask = 0
        self.to_reg_vars_map = None
        self.non_ptr_vars_map = None
        self.size_arg_mask = [0] * 9
        self.compiled_lines = 0


class COptReg(Obj):
    __slots__ = ("offset", "m")

    def __init__(self):
        self.offset = 0
        self.m = None


class CIntermediateStruct(Obj):
    __slots__ = ("arg_cnt", "res_cnt", "type", "fpop", "not_const", "name")

    def __init__(self, arg_cnt, res_cnt, type_, fpop, not_const, name):
        self.arg_cnt = arg_cnt
        self.res_cnt = res_cnt
        self.type = type_
        self.fpop = fpop
        self.not_const = not_const
        self.name = name
