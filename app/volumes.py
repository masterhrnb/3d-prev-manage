"""分割された圧縮ファイルの、部分を見つけて、足りないものを名前で示し、1つにつなぐ。"""
import os
import re
import shutil
import struct

_PART = re.compile(r"^(.+)\.part(\d{1,5})\.rar$", re.I)
_BYTES = re.compile(r"^(.+\.(?:7z|zip|rar))\.(\d{3,4})$", re.I)
_OLD_RAR = re.compile(r"^(.+)\.([r-y])(\d\d)$", re.I)
_OLD_ZIP = re.compile(r"^(.+)\.z(\d\d)$", re.I)
_SINGLE = re.compile(r"^(.+)\.(zip|rar|7z|lzh|lha|unitypackage|tar|tgz|tbz2?|txz|tar\.(?:gz|bz2|xz))$", re.I)


def kind_of(name):
    """組の名前から、開き方を決める。"""
    ext = _SINGLE.match(name).group(2).lower()
    return {"lha": "lzh", "unitypackage": "unity"}.get(ext, ext if ext in ("zip", "rar", "7z", "lzh") else "tar")


class Problem(Exception):
    """画面にそのまま出せる理由。codeは locked(パスワードが要る) / wrong(違う) / missing(部分が足りない)。"""

    def __init__(self, text, code=""):
        super().__init__(text)
        self.code = code


def part_of(name):
    """(組の名前, 分け方, 番号) を返す。圧縮ファイルでなければ None。"""
    m = _PART.match(name)
    if m:
        return m.group(1).lower() + ".rar", "part", int(m.group(2))
    m = _BYTES.match(name)
    if m:
        return m.group(1).lower(), "bytes", int(m.group(2))
    m = _OLD_RAR.match(name)
    if m:
        return m.group(1).lower() + ".rar", "old", (ord(m.group(2).lower()) - ord("r")) * 100 + int(m.group(3)) + 2
    m = _OLD_ZIP.match(name)
    if m and int(m.group(2)):
        return m.group(1).lower() + ".zip", "z", int(m.group(2))
    m = _SINGLE.match(name)
    if m:
        return name.lower(), "single", 0
    return None


def name_for(sample, scheme, number):
    """同じ組の、番号numberの部分の名前。"""
    if scheme == "part":
        m = _PART.match(sample)
        return "%s.part%s.rar" % (m.group(1), str(number).zfill(len(m.group(2))))
    if scheme == "bytes":
        m = _BYTES.match(sample)
        return "%s.%s" % (m.group(1), str(number).zfill(len(m.group(2))))
    base = sample.rsplit(".", 1)[0]
    if scheme == "z":
        return "%s.z%02d" % (base, number)
    return base + ".rar" if number == 1 else "%s.%s%02d" % (base, chr(ord("r") + (number - 2) // 100), (number - 2) % 100)


def sets(names):
    """1つの場所にある名前を組に分ける。[{"kind", "scheme", "parts", "missing"}]。partsは読む順。"""
    groups = {}
    for name in names:
        p = part_of(name)
        if p:
            groups.setdefault(p[0], {}).setdefault(p[1], {}).setdefault(p[2], name)
    out = []
    for key, by in sorted(groups.items()):
        kind = kind_of(key)
        single = by.pop("single", {}).get(0)
        for scheme, found in by.items():
            found = dict(found)
            if scheme == "old" and single:
                found[1] = single
            sample, last = next(iter(found.values())), max(found)
            missing = [name_for(sample, scheme, n) for n in range(1, last + 1) if n not in found]
            parts = [found[n] for n in sorted(found)]
            if scheme == "z":
                parts += [single] if single else []
                missing += [] if single else [sample.rsplit(".", 1)[0] + ".zip"]
            out.append({"kind": kind, "scheme": scheme, "parts": parts, "missing": missing})
        if single and not ({"old", "z"} & set(by)):
            out.append({"kind": kind, "scheme": "single", "parts": [single], "missing": []})
    return out


def set_for(path):
    """選ばれた1つのファイルから、同じ場所にある組の全体を探す。"""
    folder, name = os.path.split(path)
    try:
        around = [n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)) and not os.path.islink(os.path.join(folder, n))]
    except OSError:
        around = [name]
    return next((s for s in sets(around) if name in s["parts"]), None)


def title_of(s):
    """一覧に出す、組の名前(拡張子なし)。"""
    first = s["parts"][0]
    m = _PART.match(first) or _BYTES.match(first)
    base = m.group(1) if m else first
    whole = _SINGLE.match(base)
    return whole.group(1) if whole and not _PART.match(first) else base


def missing(names, more=False):
    shown = "、".join(names[:5]) + (" ほか%d個" % (len(names) - 5) if len(names) > 5 else "") + (" 以降" if more else "")
    return Problem("分割された圧縮ファイルの一部が足りません: %s。同じフォルダにそろえてから、もう一度取り込んでください。" % shown, "missing")


def next_name(paths):
    """最後の部分の、次の名前。"""
    name = os.path.basename(paths[-1])
    key = part_of(name)
    if key and key[1] in ("part", "bytes", "old"):
        return name_for(name, key[1], key[2] + 1)
    return name.rsplit(".", 1)[0] + ".r00"


def _tail(paths, size):
    data = b""
    for p in reversed(paths):
        with open(p, "rb") as f:
            n = os.path.getsize(p)
            f.seek(max(0, n - (size - len(data))))
            data = f.read() + data
        if len(data) >= size:
            break
    return data


def check_complete(kind, scheme, paths):
    """中を読まずに分かる範囲で、続きが足りないことを見つける(7zとZIP)。"""
    if scheme == "bytes" and kind == "7z":
        with open(paths[0], "rb") as f:
            head = f.read(32)
        if head[:6] == b"7z\xbc\xaf\x27\x1c" and len(head) == 32:
            offset, size = struct.unpack("<QQ", head[12:28])
            if sum(os.path.getsize(p) for p in paths) < 32 + offset + size:
                raise missing([next_name(paths)], True)
    if scheme == "bytes" and kind == "zip" and _tail(paths, 66000).rfind(b"PK\x05\x06") < 0:
        raise missing([next_name(paths)], True)
    if kind == "zip" and scheme in ("z", "single"):
        tail = _tail(paths[-1:], 66000)
        at = tail.rfind(b"PK\x05\x06")
        if at >= 0 and len(tail) >= at + 22:
            disks = struct.unpack("<H", tail[at + 4:at + 6])[0]
            if disks != 0xFFFF and disks > len(paths) - 1:
                last = os.path.basename(paths[-1])
                have = {os.path.basename(p).lower() for p in paths}
                lost = [n for n in (name_for(last, "z", i) for i in range(1, disks + 1)) if n.lower() not in have]
                raise missing(lost)


def join(paths, dest):
    """順番につなぐだけ。元のファイルは読むだけ。戻り値は、各部分の始まる位置。"""
    starts, at = [], 0
    with open(dest, "wb") as out:
        for p in paths:
            starts.append(at)
            with open(p, "rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)
            at = out.tell()
    return starts


def join_zip(paths, dest):
    """.z01 と .zip に分かれたZIPをつなぎ、目次の位置を1つのファイル用に直す。"""
    starts = join(paths, dest)
    bad = Problem("分割されたZIPの目次を読めません。壊れているか、このアプリが対応していない作り方です。")
    with open(dest, "r+b") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - 66000))
        base, tail = f.tell(), f.read()
        at = tail.rfind(b"PK\x05\x06")
        if at < 0 or len(tail) < at + 22:
            raise bad
        _, _, cd_disk, _, count, cd_size, cd_at, _ = struct.unpack("<4sHHHHIIH", tail[at:at + 22])
        if 0xFFFFFFFF in (cd_size, cd_at) or cd_disk >= len(starts):
            raise Problem("4GBを超える分割ZIPには対応していません。ほかのアプリで展開してから、そのフォルダを取り込んでください。")
        cd_start = starts[cd_disk] + cd_at
        f.seek(cd_start)
        cd, p = bytearray(f.read(cd_size)), 0
        for _ in range(count):
            if cd[p:p + 4] != b"PK\x01\x02" or len(cd) < p + 46:
                raise bad
            n, e, c, disk = struct.unpack("<HHHH", cd[p + 28:p + 36])
            offset = struct.unpack("<I", cd[p + 42:p + 46])[0]
            if disk >= len(starts) or starts[disk] + offset >= 0xFFFFFFFF:
                raise bad
            cd[p + 34:p + 36] = b"\0\0"
            cd[p + 42:p + 46] = struct.pack("<I", starts[disk] + offset)
            p += 46 + n + e + c
        f.seek(cd_start)
        f.write(cd)
        f.seek(base + at)
        f.write(struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, count, count, cd_size, cd_start, 0))
        f.truncate()
