"""RARと7zを開く。Macに最初から入っている libarchive を使うので、追加で入れるものはない。

他人が作ったファイルを読むので、アプリ本体とは別のプロセスで動かす(importer が呼ぶ)。
元のファイルは読むだけ。リンクは作らず、保存先の外へ出る名前は飛ばす。

    python3 -m app.unpack list    ファイル
    python3 -m app.unpack extract ファイル 保存先 上限個数 上限バイト 入れ子も残すか(0/1)
"""
import ctypes
import ctypes.util
import json
import locale
import os
import sys
import zlib

EOF, OK, WARN = 1, 0, -20
REG, LINK = 0o100000, 0o120000
PASSWORD = "パスワード付きの%sは開けません。ほかのアプリで展開してから、そのフォルダを取り込んでください。"
SPLIT = "分割された%sは開けません。ほかのアプリで1つに展開してから、そのフォルダを取り込んでください。"
BROKEN = "%sの中身を正しく読めません。壊れているか、Mac標準の機能では開けない作り方です。ほかのアプリで展開できたら、そのフォルダを取り込んでください。"


class Problem(Exception):
    """画面にそのまま出せる、開けなかった理由。"""


def kind_of(path):
    return "7z" if path.lower().endswith((".7z", ".7z.001")) else "RAR"


def _vint(data, at):
    value = shift = 0
    while at < len(data) and shift < 64:
        b = data[at]
        value |= (b & 0x7F) << shift
        at, shift = at + 1, shift + 7
        if not b & 0x80:
            return value, at
    return 0, at


def rar_blocks(path):
    """RARの見出しだけを自分でたどり、ファイルごとの検査値(CRC32)を返す。

    libarchiveは版によって、分割の1つ目だけ・鍵付き・一部が壊れたRAR5でも、成功したと答えることがある。
    見出しは圧縮されていないので、開く前に確かめ、取り出したあとの照合にも使う。
    """
    size = os.path.getsize(path)
    crcs, ended = [], False
    with open(path, "rb") as f:
        magic = f.read(8)
        if magic == b"Rar!\x1a\x07\x01\x00":
            at = 8
            while at < size and not ended:
                f.seek(at)
                head = f.read(16)
                length, p = _vint(head, 4)
                if not length or length > 1 << 21:
                    raise Problem(BROKEN % "RAR")
                f.seek(at + p)
                head = f.read(length)
                at += p + length
                kind, p = _vint(head, 0)
                flags, p = _vint(head, p)
                extra, p = _vint(head, p) if flags & 1 else (0, p)
                data, p = _vint(head, p) if flags & 2 else (0, p)
                if kind == 4:
                    raise Problem(PASSWORD % "RAR")
                if kind == 1 and _vint(head, p)[0] & 1 or kind == 2 and flags & 0x18:
                    raise Problem(SPLIT % "RAR")
                if kind == 2:
                    what, p = _vint(head, p)
                    p = _vint(head, _vint(head, p)[1])[1] + (4 if what & 2 else 0)
                    crcs.append(int.from_bytes(head[p:p + 4], "little") if what & 4 and not what & 1 else None)
                    e = length - extra
                    while extra and e < length:
                        n, e = _vint(head, e)
                        if _vint(head, e)[0] == 1:
                            raise Problem(PASSWORD % "RAR")
                        if not n:
                            break
                        e += n
                ended = kind == 5
                at += data
        elif magic[:7] == b"Rar!\x1a\x07\x00":
            at = 7
            while at < size and not ended:
                f.seek(at)
                head = f.read(40)
                if len(head) < 7:
                    break
                kind, flags, length = head[2], int.from_bytes(head[3:5], "little"), int.from_bytes(head[5:7], "little")
                if length < 7:
                    raise Problem(BROKEN % "RAR")
                if kind == 0x73 and flags & 0x80 or kind == 0x74 and flags & 4:
                    raise Problem(PASSWORD % "RAR")
                if kind == 0x73 and flags & 1 or kind == 0x74 and flags & 3:
                    raise Problem(SPLIT % "RAR")
                data = int.from_bytes(head[7:11], "little") if flags & 0x8000 or kind == 0x74 else 0
                if kind == 0x74:
                    data += int.from_bytes(head[32:36], "little") << 32 if flags & 0x100 else 0
                    crcs.append(int.from_bytes(head[16:20], "little") if flags & 0xE0 != 0xE0 else None)
                ended = kind == 0x7B
                at += length + data
        else:
            return None  # 自己展開型(先頭が別の中身)など。libarchiveの確認だけに任せる。
        if at > size:
            raise Problem(BROKEN % "RAR")
    return crcs


def load():
    # /usr/lib のものは、Macではファイルとして見えなくても読み込める。
    names = ["/usr/lib/libarchive.2.dylib"] if sys.platform == "darwin" else [ctypes.util.find_library("archive"), "libarchive.so.13"]
    for name in filter(None, names):
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise Problem("RARと7zを開くための機能(libarchive)が見つかりません。ほかのアプリで展開してから、そのフォルダを取り込んでください。")
    P, C, I = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    for name, result, args in (
            ("archive_read_new", P, []), ("archive_read_free", I, [P]), ("archive_error_string", C, [P]),
            ("archive_read_support_format_rar", I, [P]), ("archive_read_support_format_rar5", I, [P]),
            ("archive_read_support_format_7zip", I, [P]), ("archive_read_open_filename", I, [P, C, ctypes.c_size_t]),
            ("archive_read_next_header", I, [P, ctypes.POINTER(P)]), ("archive_read_data", ctypes.c_ssize_t, [P, P, ctypes.c_size_t]),
            ("archive_entry_pathname_utf8", C, [P]), ("archive_entry_pathname_w", ctypes.c_wchar_p, [P]), ("archive_entry_pathname", C, [P]),
            ("archive_entry_hardlink_utf8", C, [P]), ("archive_entry_hardlink", C, [P]), ("archive_entry_filetype", ctypes.c_uint, [P]),
            ("archive_entry_size", ctypes.c_int64, [P]), ("archive_entry_size_is_set", I, [P]), ("archive_entry_is_encrypted", I, [P])):
        try:
            fn = getattr(lib, name)
        except AttributeError:
            continue  # 古い版にはない機能。使う側で確かめる。
        fn.restype, fn.argtypes = result, args
    return lib


class Reader:
    def __init__(self, path):
        self.path, self.kind = path, kind_of(path)
        self.lib = load()
        self.a = self.lib.archive_read_new()
        for name in ("rar", "rar5", "7zip"):
            fn = getattr(self.lib, "archive_read_support_format_" + name, None)
            if fn:
                fn(self.a)
        self.check(self.lib.archive_read_open_filename(self.a, os.fsencode(path), 1 << 16))

    def close(self):
        self.lib.archive_read_free(self.a)

    def check(self, code):
        if code < OK:
            text = (self.lib.archive_error_string(self.a) or b"").decode("utf-8", "replace")
            print(text, file=sys.stderr)
            raise Problem((PASSWORD if "ncrypt" in text else BROKEN) % self.kind)

    def _text(self, entry, what):
        fn = getattr(self.lib, "archive_entry_%s_utf8" % what, None)
        raw = fn(entry) if fn else None
        if raw is None and what == "pathname":
            wide = self.lib.archive_entry_pathname_w(entry)
            if wide:
                return wide
        raw = raw if raw is not None else getattr(self.lib, "archive_entry_" + what)(entry)
        if raw is None:
            return None
        for enc in ("utf-8", "cp932"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", "replace")

    def __iter__(self):
        """(名前, 種類, 同じ中身のファイル名, entry) を順に返す。"""
        entry = ctypes.c_void_p()
        while True:
            code = self.lib.archive_read_next_header(self.a, ctypes.byref(entry))
            if code == EOF:
                return
            # 名前の文字コードの警告(WARN)だけなら続ける。
            if code < WARN or (code < OK and not self._text(entry, "pathname")):
                self.check(code)
            if self.lib.archive_entry_is_encrypted(entry) if hasattr(self.lib, "archive_entry_is_encrypted") else False:
                raise Problem(PASSWORD % self.kind)
            link = self._text(entry, "hardlink")
            yield self._text(entry, "pathname") or "", self.lib.archive_entry_filetype(entry) & 0o170000, link, entry

    def data(self):
        buf = ctypes.create_string_buffer(1 << 18)
        while True:
            n = self.lib.archive_read_data(self.a, buf, len(buf))
            if n == 0:
                return
            if n < 0:
                # 検査値の食い違いも、ここで警告として返る。黙って通さない。
                self.check(-1)
            yield buf.raw[:n]

    def declared(self, entry):
        return self.lib.archive_entry_size(entry) if self.lib.archive_entry_size_is_set(entry) else None


def precheck(path):
    if kind_of(path) == "RAR":
        return rar_blocks(path)
    if path.lower().endswith(".001"):
        raise Problem(SPLIT % "7z")
    return None


def names(path):
    precheck(path)
    r = Reader(path)
    try:
        return [n for n, kind, link, _ in r if kind in (REG, 0) or link]
    finally:
        r.close()


def extract(path, dest, max_files, max_bytes, nested):
    from .formats import ARCHIVES, ext_of
    from .importer import is_junk, keep, safe_rel
    crcs = precheck(path)
    r = Reader(path)
    skipped = files = total = 0
    try:
        for at, (name, kind, link, entry) in enumerate(r):
            if kind not in (REG, 0) and not link:
                skipped += kind == LINK
                continue
            rel = safe_rel(name)
            if rel is None or is_junk(rel) or not (keep(rel) or (nested and ext_of(rel) in ARCHIVES)):
                skipped += 1
                continue
            files += 1
            if files > max_files:
                raise Problem("%sの中のファイルが多すぎます(上限%d個)。" % (r.kind, max_files))
            target = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            source = None
            if link:
                # 「前に出てきたファイルと同じ」という書き方。すでに取り出した分からだけ写す。
                same = safe_rel(link)
                source = os.path.join(dest, *same.split("/")) if same else None
                if not source or not os.path.isfile(source) or source == target:
                    skipped += 1
                    continue
            chunks = _read(source) if source else r.data()
            wrote = crc = 0
            with open(target, "wb") as out:
                for chunk in chunks:
                    wrote += len(chunk)
                    total += len(chunk)
                    if total > max_bytes:
                        raise Problem("%sを展開すると大きくなりすぎるため、取り込みを止めました(上限は8GB)。" % r.kind)
                    out.write(chunk)
                    crc = zlib.crc32(chunk, crc)
            want = None if source else r.declared(entry)
            sure = crcs[at] if crcs and at < len(crcs) and not source else None
            if (want is not None and want != wrote) or (sure is not None and sure != crc):
                raise Problem(BROKEN % r.kind)
    finally:
        r.close()
    return {"skipped": skipped, "files": files, "bytes": total}


def _read(path):
    with open(path, "rb") as f:
        yield from iter(lambda: f.read(1 << 18), b"")


def main(argv):
    try:
        locale.setlocale(locale.LC_CTYPE, "")
    except locale.Error:
        pass
    try:
        if argv[0] == "list":
            out = {"names": names(argv[1])}
        else:
            out = extract(argv[1], argv[2], int(argv[3]), int(argv[4]), argv[5] == "1")
    except Problem as e:
        out = {"error": str(e)}
    except OSError as e:
        out = {"error": "ファイルを扱えませんでした: %s" % (e.strerror or e), "errno": e.errno}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
