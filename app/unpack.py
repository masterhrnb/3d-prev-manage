"""圧縮ファイルを開く。Macに最初から入っている libarchive を使うので、追加で入れるものはない。

パスワードと分割は、先に unlock.py と volumes.py が外す。
他人が作ったファイルを読むので、アプリ本体とは別のプロセスで動かす(importer が呼ぶ)。
元のファイルは読むだけ。リンクは作らず、保存先の外へ出る名前は飛ばす。

    python3 -m app.unpack        頼みごとは標準入力のJSONで受け取り、答えも標準出力のJSONで返す。

パスワードを引数や環境変数に入れないのは、ほかのソフトから見えてしまうため。
"""
import ctypes
import ctypes.util
import json
import locale
import os
import shutil
import subprocess
import sys
import time
import zlib

from . import unlock, volumes
from .volumes import Problem

EOF, OK, WARN = 1, 0, -20
REG, LINK = 0o100000, 0o120000
BROKEN = unlock.BROKEN
HELP = "Macの標準の機能だけでは開けない作り方の%sです。無料の7-Zipを入れると開けることがあります。「ターミナル」で brew install sevenzip を実行してから、もう一度取り込んでください。"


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
            ("archive_read_support_format_7zip", I, [P]), ("archive_read_support_format_zip", I, [P]), ("archive_read_support_format_lha", I, [P]), ("archive_read_support_format_tar", I, [P]), ("archive_read_support_filter_all", I, [P]), ("archive_read_add_passphrase", I, [P, C]), ("archive_read_set_options", I, [P, C]), ("archive_read_open_filename", I, [P, C, ctypes.c_size_t]),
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


def label_of(kind):
    return {"zip": "ZIP", "rar": "RAR", "7z": "7z", "lzh": "LZH", "unity": "unitypackage"}.get(kind, "TAR")


class Reader:
    def __init__(self, path, kind, password=None):
        self.kind, self.password = kind, password
        self.lib = load()
        self.a = self.lib.archive_read_new()
        for name in {"zip": ["format_zip"], "rar": ["format_rar", "format_rar5"], "7z": ["format_7zip"], "lzh": ["format_lha"]}.get(kind, ["format_tar", "filter_all"]):
            fn = getattr(self.lib, "archive_read_support_" + name, None)
            if fn:
                fn(self.a)
        if kind == "lzh":
            self.lib.archive_read_set_options(self.a, b"hdrcharset=CP932")  # 日本で使われていた形なので、名前はシフトJIS
        if password is not None and kind == "zip":
            # ZIPはパスワードの文字コードが決まっていないので、日本語はUTF-8とシフトJISの両方で渡す。
            for enc in ("utf-8", "cp932"):
                try:
                    self.lib.archive_read_add_passphrase(self.a, password.encode(enc))
                except UnicodeEncodeError:
                    pass
        self.check(self.lib.archive_read_open_filename(self.a, os.fsencode(path), 1 << 16))

    def close(self):
        self.lib.archive_read_free(self.a)

    def check(self, code):
        if code < OK:
            text = (self.lib.archive_error_string(self.a) or b"").decode("utf-8", "replace")
            print(text, file=sys.stderr)
            if self.password is not None:
                raise Problem(unlock.WRONG_OR_BROKEN, "wrong")
            if "ncrypt" in text or "assphrase" in text:
                raise Problem(unlock.LOCKED, "locked")
            raise Problem(BROKEN % label_of(self.kind))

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
            if self.password is None and hasattr(self.lib, "archive_entry_is_encrypted") and self.lib.archive_entry_is_encrypted(entry):
                raise Problem(unlock.LOCKED, "locked")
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


def look(parts, kind, scheme):
    """展開せずに分かることだけを答える。{"names": 名前か None, "locked": 鍵付きか}"""
    volumes.check_complete(kind, scheme, parts)
    joined = scheme in ("bytes", "z") and len(parts) > 1
    if kind == "rar" and not joined:
        try:
            info, _ = unlock.rar(parts, None, need=False)
        except Problem as e:
            if e.code != "locked":
                raise
            return {"names": None, "locked": True}
        if info:
            return {"names": info["names"], "locked": info["locked"]}
    if joined:
        return {"names": None, "locked": False}  # つないでみるまで分からない
    hidden = locked = False
    if kind == "7z":
        info, _ = unlock.seven(parts[0], None, need=False)
        hidden, locked = info["hidden"], info["locked"]
    if hidden:
        return {"names": None, "locked": True}
    if kind == "unity":
        return {"names": list(unity_names(parts[0]).values()), "locked": False}
    found = []
    r = Reader(parts[0], kind)
    try:
        for name, what, link, _ in r:
            if what in (REG, 0) or link:
                found.append(name)
    except Problem as e:
        if not (locked or e.code == "locked"):
            raise
        return {"names": None, "locked": True}
    finally:
        r.close()
    return {"names": found, "locked": locked}


def unity_names(path):
    """unitypackageは番号の付いたフォルダの集まりで、本当の名前は中の pathname に書いてある。{番号: 名前}"""
    out = {}
    r = Reader(path, "unity")
    try:
        for name, what, _, _ in r:
            bits = [x for x in name.split("/") if x not in ("", ".")]
            if what == REG and len(bits) == 2 and bits[1] == "pathname":
                text = b"".join(r.data())[:4000].decode("utf-8", "replace").splitlines()
                if text:
                    out[bits[0]] = text[0].strip()
    finally:
        r.close()
    if not out:
        raise Problem(BROKEN % "unitypackage")
    return out


def ready(parts, kind, scheme, password, scratch):
    """分割とパスワードを外した1つのファイルを用意する。(パス, 照合用の値, 残ったパスワード)"""
    volumes.check_complete(kind, scheme, parts)
    path, plain = parts[0], os.path.join(scratch, "plain." + kind)
    if scheme in ("bytes", "z") and len(parts) > 1:
        path = os.path.join(scratch, "joined." + kind)
        (volumes.join_zip if scheme == "z" else volumes.join)(parts, path)
        parts = [path]
    if kind not in ("rar", "7z"):
        return path, None, password if kind == "zip" else None
    info, write = unlock.rar(parts, password) if kind == "rar" else unlock.seven(path, password)
    if write:
        try:
            with open(plain, "w+b") as out:
                write(out)
        except (EOFError, IndexError, ValueError):
            raise Problem(unlock.WRONG_OR_BROKEN if info["locked"] else BROKEN % kind, "wrong" if info["locked"] else "")
        if path in parts and path.startswith(scratch):
            os.remove(path)  # つないだ作業用のファイル
        path = plain
    return path, info, password if info and info["locked"] else None


def tools():
    """このMacに入っている、別の展開ソフト。勝手には入れない。[(場所, 種類)]"""
    if os.environ.get("FIGURE_BOX_NO_TOOLS"):
        return []
    places = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
    found = []
    for name, kind in (("7zz", "7z"), ("7z", "7z"), ("unar", "unar")):
        hit = next((os.path.join(p, name) for p in places if os.access(os.path.join(p, name), os.X_OK)), None)
        if hit:
            found.append((hit, kind))
    return found


def _run_tool(tool, kind, path, password, out, job):
    """展開ソフトを動かす。大きくなりすぎたら途中で止める。戻り値は、うまくいったか。"""
    args = [tool, "x", "-y", "-bd", "-bso0", "-bsp0", "-o" + out, path] if kind == "7z" else [tool, "-q", "-f", "-D", "-o", out, path]
    # 7-Zipには、パスワードを画面から打つのと同じ形で渡す。引数には書かない。
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        try:
            p.stdin.write((password or "").encode("utf-8") + b"\n")
            p.stdin.close()
        except BrokenPipeError:
            pass
        while p.poll() is None:
            time.sleep(0.1)
            count = size = 0
            for base, _, names in os.walk(out):
                for n in names:
                    try:
                        size += os.lstat(os.path.join(base, n)).st_size
                    except OSError:
                        continue
                    count += 1
            if size > job["max_bytes"] or count > 5 * job["max_files"] + 1000:
                raise Problem("展開すると大きくなりすぎるため、取り込みを止めました(上限は8GB)。", "big")
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
    return p.returncode == 0


def by_tool(path, info, password, job, label):
    """標準の機能で開けなかったものを、入っていれば別の展開ソフトで開く。取り出した中身は同じ検査を通す。"""
    from .importer import is_junk, keep, safe_rel
    if info is None:
        try:
            r = Reader(path, job["kind"], password)
            try:
                links = any(kind == LINK for _, kind, _, _ in r)
            finally:
                r.close()
        except Problem:
            return None
    else:
        links = info.get("links")
    if links:
        # 保存先の外へ書かれるおそれがあるので、ほかのソフトには任せない。
        raise Problem("ほかの場所を指すリンクが入っているため、安全のために展開を止めました。ほかのアプリで展開してから、そのフォルダを取り込んでください。")
    known = {c for c in (info or {}).get("crcs") or [] if c is not None}
    for i, (tool, kind) in enumerate(tools()):
        if password and kind == "unar":
            continue  # 引数でしかパスワードを渡せない
        out = os.path.join(job["scratch"], "tool%d" % i)
        os.makedirs(out)
        if not _run_tool(tool, kind, path, password, out, job):
            continue
        files, skipped, total, good = [], 0, 0, True
        for base, dirs, names in os.walk(out):
            for n in names:
                full = os.path.join(base, n)
                rel = safe_rel(os.path.relpath(full, out))
                if os.path.islink(full) or rel is None or is_junk(rel) or not (keep(rel) or (job["nested"] and volumes.part_of(n))):
                    skipped += 1
                    continue
                crc = size = 0
                for chunk in _read(full):
                    crc, size = zlib.crc32(chunk, crc), size + len(chunk)
                good = good and (not known or None in info["crcs"] or info.get("tweaks") or crc in known)
                files.append((full, rel))
                total += size
        if not good:
            continue
        if len(files) > job["max_files"]:
            raise Problem("%sの中のファイルが多すぎます(上限%d個)。" % (label, job["max_files"]), "big")
        for full, rel in files:
            target = os.path.join(job["dest"], *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(full, target)
        return {"skipped": skipped, "files": len(files), "bytes": total}
    return None


def extract(job):
    label = label_of(job["kind"])
    path, info, password = job["parts"][0], None, job.get("password")
    try:
        try:
            path, info, password = ready(job["parts"], job["kind"], job["scheme"], password, job["scratch"])
        except Problem as e:
            if e.code != "old":
                raise
            info, _ = unlock.rar(job["parts"], password, need=False)
            raise
        return _extract(job, path, info, password, label)
    except Problem as e:
        if e.code in ("locked", "missing", "big") or (e.code == "wrong" and info is None and job["kind"] != "zip"):
            raise
        for name in os.listdir(job["dest"]):
            full = os.path.join(job["dest"], name)
            shutil.rmtree(full) if os.path.isdir(full) else os.remove(full)
        # 鍵を外したあとのファイルなら、パスワードはもういらない。
        got = by_tool(path, info, password if e.code == "old" or job["kind"] == "zip" else None, job, label)
        if got:
            return got
        if e.code == "wrong" or tools():
            raise
        raise Problem(HELP % label if job["kind"] in ("zip", "rar", "7z") else str(e))


def _extract(job, path, info, password, label):
    from .importer import is_junk, keep, safe_rel
    crcs, tweaks = (info or {}).get("crcs"), (info or {}).get("tweaks")
    dest = job["dest"]
    real = unity_names(path) if job["kind"] == "unity" else None
    r = Reader(path, job["kind"], password)
    skipped = files = total = 0
    try:
        for at, (name, kind, link, entry) in enumerate(r):
            if kind not in (REG, 0) and not link:
                skipped += kind == LINK
                continue
            if real is not None:
                bits = [x for x in name.split("/") if x not in ("", ".")]
                if len(bits) != 2 or bits[1] != "asset":
                    continue
                name = real.get(bits[0], "")
            rel = safe_rel(name)
            if rel is None or name.endswith("/") or is_junk(rel) or not (keep(rel) or (job["nested"] and volumes.part_of(os.path.basename(rel)))):
                skipped += not name.endswith("/")
                continue
            files += 1
            if files > job["max_files"]:
                raise Problem("%sの中のファイルが多すぎます(上限%d個)。" % (label, job["max_files"]), "big")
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
                    if total > job["max_bytes"]:
                        raise Problem("%sを展開すると大きくなりすぎるため、取り込みを止めました(上限は8GB)。" % label, "big")
                    out.write(chunk)
                    crc = zlib.crc32(chunk, crc)
            want = None if source else r.declared(entry)
            sure = crcs[at] if crcs and at < len(crcs) and not source else None
            if sure is not None and tweaks and tweaks[at]:
                crc = tweaks[at](crc)
            if (want is not None and want != wrote) or (sure is not None and sure != crc):
                raise Problem(unlock.WRONG_OR_BROKEN if password else BROKEN % label, "wrong" if password else "")
    finally:
        r.close()
    return {"skipped": skipped, "files": files, "bytes": total}


def _read(path):
    with open(path, "rb") as f:
        yield from iter(lambda: f.read(1 << 18), b"")


def main():
    try:
        locale.setlocale(locale.LC_CTYPE, "")
    except locale.Error:
        pass
    job = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        out = look(job["parts"], job["kind"], job["scheme"]) if job["do"] == "look" else extract(job)
    except Problem as e:
        out = {"error": str(e), "code": e.code}
    except OSError as e:
        out = {"error": "ファイルを扱えませんでした: %s" % (e.strerror or e), "errno": e.errno}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
