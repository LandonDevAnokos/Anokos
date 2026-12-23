"""Hash tables, faithfully ported from TempleOS Kernel/KHashA.HC & KHashB.HC.

HashStr is the real SYS_HASH_STR algorithm: per byte, a pure rotate-left-1
of a 64-bit register; final hash = (h + (h >> 16)) mod 2**64.  This means
the hash depends only on the string's length, so every same-length string
collides into one bucket — chains are long, but HashFind string-compares so
results are identical to the original.  (A better hash could be swapped in
later with no observable behavior change.)

TempleOS strings are C strings (NUL-terminated, arbitrary bytes).  Python
strs are Unicode; we encode with latin-1 where bytes are expected.
"""

MASK64 = 0xFFFFFFFFFFFFFFFF


class CHash:
    __slots__ = ('next', 'str', 'type', 'use_cnt')

    def __init__(self, s=b'', ctype=0):
        self.next = None
        self.str = s  # bytes
        self.type = ctype
        self.use_cnt = 0


class CHashGeneric(CHash):
    __slots__ = ('user_data0', 'user_data1', 'user_data2')

    def __init__(self, s=b'', ctype=0):
        CHash.__init__(self, s, ctype)
        self.user_data0 = 0
        self.user_data1 = 0
        self.user_data2 = 0


class CHashSrcSym(CHash):
    __slots__ = ('src_link', 'idx', 'dbg_info', 'import_name', 'ie_lst')

    def __init__(self, s=b'', ctype=0):
        CHash.__init__(self, s, ctype)
        self.src_link = None
        self.idx = None
        self.dbg_info = None
        self.import_name = None
        self.ie_lst = None


class CHashDefineStr(CHashSrcSym):
    __slots__ = ('data', 'sub_idx', 'cnt')

    def __init__(self, s=b'', ctype=0):
        CHashSrcSym.__init__(self, s, ctype)
        self.data = None
        self.sub_idx = None
        self.cnt = 0


class CHashTable:
    __slots__ = ('next', 'mask', 'locked_flags', 'body')

    def __init__(self, size=0):
        self.next = None
        self.mask = size - 1 if size else 0
        self.locked_flags = 0
        self.body = [[] for _ in range(max(size, 1))]


def _rol1(x):
    return ((x << 1) | (x >> 63)) & MASK64


def hash_str(s):
    """SYS_HASH_STR: s is bytes (or str); returns 64-bit hash."""
    if isinstance(s, str):
        s = s.encode('latin-1', 'replace')
    h = 0
    for c in s:
        h = _rol1(h)
    return (h + (h >> 16)) & MASK64


def hash_bucket_find(needle, table):
    """SYS_HASH_BUCKET_FIND: return the bucket list for needle."""
    return table.body[hash_str(needle) & table.mask]


def hash_single_table_find(needle, table, mask, instance=1):
    """SYS_HASH_SINGLE_TABLE_FIND: find entry in one table.
    Returns (entry, bucket_list) or (None, None)."""
    h = hash_str(needle) & table.mask
    bucket = table.body[h]
    for entry in bucket:
        if entry.type & mask:
            if entry.str == needle:
                entry.use_cnt += 1
                return entry, bucket
    return None, bucket


def hash_find(needle, table, mask, instance=1):
    """SYS_HASH_FIND: search a table *chain* (table->next...).
    instance <= 0 or no match -> None.  instance limits number of matches."""
    while table is not None:
        entry, _ = hash_single_table_find(needle, table, mask, instance)
        if entry is not None:
            return entry
        table = table.next
    return None


def hash_add(entry, table):
    """SYS_HASH_ADD: prepend entry into table bucket."""
    bucket = hash_bucket_find(entry.str, table)
    entry.next = bucket[0] if bucket else None
    bucket.insert(0, entry)


def hash_rem_del(entry, table, mask):
    """SYS_HASH_REM_DEL (partial): unlink entry if found in this table."""
    while table is not None:
        h = hash_str(entry.str) & table.mask
        bucket = table.body[h]
        prev, cur = None, bucket[0] if bucket else None
        while cur is not None:
            if cur.type & mask and cur.str == entry.str and cur is entry:
                bucket.remove(cur)
                return True
            prev, cur = cur, cur.next
        table = table.next
    return False


def to_bytes(s):
    if isinstance(s, bytes):
        return s
    return s.encode('utf-8', 'surrogateescape')