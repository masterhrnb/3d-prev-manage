"""中身を表示できない形式(SketchUp、3ds Maxなど)から、作ったソフトが入れておいた小さな見本画像を取り出す。

形のデータは読まない。見つからなければ None を返すだけで、取り込みは止めない。
"""
import os
import re
import struct
import subprocess
import tempfile
import zipfile
import zlib

from . import macos

PNG, JPG = b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"
LIMIT = 256 * 1024 * 1024


def size_of(data):
    """PNGかJPEGの縦横。分からなければ (0, 0)。"""
    if data[:8] == PNG and len(data) > 24:
        return struct.unpack(">II", data[16:24])
    at = 2
    while data[:3] == JPG and at + 9 < len(data):
        if data[at] != 0xFF:
            break
        kind = data[at + 1]
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[at + 5:at + 9])
            return w, h
        at += 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
    return 0, 0


def scan(data):
    """ファイルの中にそのまま入っているPNGとJPEGを探す。"""
    out, at = [], 0
    while len(out) < 60:
        at = data.find(PNG, at)
        if at < 0:
            break
        end = data.find(b"IEND\xaeB`\x82", at)
        if end < 0:
            break
        out.append(data[at:end + 8])
        at = end + 8
    at = 0
    while len(out) < 120:
        at = data.find(JPG, at)
        if at < 0:
            break
        end = data.find(b"\xff\xd9", at + 200)
        if end < 0:
            break
        out.append(data[at:end + 2])
        at = end + 2
    return out


def png(width, height, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows))) + chunk(b"IEND", b"")


def dib(data):
    """Windowsの画像の形(DIB)をPNGにする。"""
    if len(data) < 40:
        return None
    head, w, h, _, bits, how, _, _, _, colors, _ = struct.unpack("<IiiHHIIiiII", data[:40])
    if head < 40 or how not in (0, 3) or bits not in (8, 16, 24, 32) or not 0 < w <= 4096 or not 0 < abs(h) <= 4096:
        return None
    at = head + (12 if how == 3 and head == 40 else 0)
    palette = b""
    if bits == 8:
        n = colors or 256
        palette = data[at:at + n * 4]
        at += n * 4
    step = (w * bits + 31) // 32 * 4
    if len(data) < at + step * abs(h):
        return None
    rows = []
    for y in range(abs(h)):
        r = data[at + y * step:at + (y + 1) * step]
        if bits == 8:
            line = b"".join(palette[i * 4 + 2:i * 4 + 3] + palette[i * 4 + 1:i * 4 + 2] + palette[i * 4:i * 4 + 1] for i in r[:w])
        elif bits == 16:
            line = b"".join(bytes(((v >> 10 & 31) << 3, (v >> 5 & 31) << 3, (v & 31) << 3)) for (v,) in struct.iter_unpack("<H", r[:w * 2]))
        else:
            n, line = bits // 8, bytearray(w * 3)
            for c in range(3):
                line[2 - c::3] = r[c:w * n:n]
        if len(line) != w * 3:
            return None
        rows.append(bytes(line))
    return png(w, abs(h), rows[::-1] if h > 0 else rows)


def metafile(d):
    """描き方の手順(WMF)の中から、画像を貼る手順を探す。"""
    at = 18
    while at + 6 <= len(d):
        size, what = struct.unpack("<IH", d[at:at + 6])
        if size < 3:
            break
        skip = {0x0F43: 28, 0x0B41: 26, 0x0940: 24}.get(what)
        got = dib(d[at + skip:at + size * 2]) if skip else None
        if got:
            return got
        at += size * 2
    return None


class Ole:
    """3ds MaxやSolidWorksが使う、1つのファイルに小さなファイルを詰めた形(複合ドキュメント)を読む。"""

    def __init__(self, path):
        with open(path, "rb") as f:
            d = self.d = f.read(LIMIT)
        if d[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise ValueError
        self.sector, small = 1 << struct.unpack("<H", d[30:32])[0], 1 << struct.unpack("<H", d[32:34])[0]
        nfat, first_dir, _, self.cut, first_mini, _, first_di, ndi = struct.unpack("<I", d[44:48]) + struct.unpack("<IIIIIII", d[48:76])
        di = list(struct.unpack("<109I", d[76:512]))
        while first_di < 0xFFFFFFFA and ndi > 0:
            block = struct.unpack("<%dI" % (self.sector // 4), self.at(first_di))
            di += block[:-1]
            first_di, ndi = block[-1], ndi - 1
        self.fat = [x for s in di[:nfat] if s < 0xFFFFFFFA for x in struct.unpack("<%dI" % (self.sector // 4), self.at(s))]
        raw = self.chain(first_dir)
        self.dirs = []
        for i in range(0, len(raw) - 127, 128):
            e = raw[i:i + 128]
            n = struct.unpack("<H", e[64:66])[0]
            self.dirs.append((e[:max(0, n - 2)].decode("utf-16-le", "replace"), e[66], *struct.unpack("<II", e[116:124])))
        self.small, root = small, next(x for x in self.dirs if x[1] == 5)
        self.mini = self.chain(root[2])
        mf = self.chain(first_mini) if first_mini < 0xFFFFFFFA else b""
        self.minifat = struct.unpack("<%dI" % (len(mf) // 4), mf)

    def at(self, s):
        block = self.d[(s + 1) * self.sector:(s + 2) * self.sector]
        if len(block) < self.sector:
            block += b"\0" * (self.sector - len(block))
        return block

    def chain(self, s):
        out, seen = [], 0
        while s < 0xFFFFFFFA and seen <= len(self.fat):
            out.append(self.at(s))
            s, seen = self.fat[s], seen + 1
        return b"".join(out)

    def read(self, entry):
        _, _, s, size = entry
        if size >= self.cut:
            return self.chain(s)[:size]
        out, seen = [], 0
        while s < 0xFFFFFFFA and seen <= len(self.minifat):
            out.append(self.mini[s * self.small:(s + 1) * self.small])
            s, seen = self.minifat[s], seen + 1
        return b"".join(out)[:size]

    def pictures(self):
        out = []
        for e in self.dirs:
            if e[1] != 2 or e[3] > 32 * 1024 * 1024:
                continue
            if e[0] == "\x05SummaryInformation":
                out += self.summary(self.read(e))
            elif re.search(r"preview|thumb", e[0], re.I):
                data = self.read(e)
                out += scan(data)
                got = dib(data) or (dib(data[4:]) if len(data) > 44 else None)
                out += [got] if got else []
        return out

    @staticmethod
    def summary(d):
        """文書の情報に入っている縮小画像(17番)。"""
        if len(d) < 48:
            return []
        base = struct.unpack("<I", d[44:48])[0]
        count = struct.unpack("<I", d[base + 4:base + 8])[0]
        for i in range(min(count, 200)):
            pid, at = struct.unpack("<II", d[base + 8 + i * 8:base + 16 + i * 8])
            if pid == 17:
                kind, size, tag, fmt = struct.unpack("<IIiI", d[base + at:base + at + 16])
                if kind != 71:
                    return []
                data = d[base + at + 16:base + at + 8 + size]
                if tag == -1 and fmt == 8:
                    got = dib(data)
                    return [got] if got else []
                return scan(data) + [x for x in [metafile(data[8:]), dib(data)] if x]
        return []


def embedded(path):
    """いちばん見本らしい画像(大きすぎず、正方形に近いもの)を1つ選ぶ。"""
    found = []
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                for i in z.infolist():
                    if re.search(r"\.(png|jpe?g)$", i.filename, re.I) and i.file_size < 32 * 1024 * 1024:
                        good = bool(re.search(r"thumb|preview", i.filename, re.I))
                        found.append((good, z.read(i)))
        else:
            with open(path, "rb") as f:
                head = f.read(8)
            if head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                found += [(True, x) for x in Ole(path).pictures()]
        if not found:
            with open(path, "rb") as f:
                found += [(False, x) for x in scan(f.read(LIMIT))[:100]]
    except Exception:  # 壊れた作りのものは、画像なしとして扱う
        pass
    best = None
    for good, data in found:
        w, h = size_of(data)
        if min(w, h) < 48 or max(w, h) > 8192 or max(w, h) > 4 * min(w, h):
            continue
        # 画面の写しや見本は、模様の画像より前に置かれることが多い。名前で分かるものを優先する。
        score = (good, min(w * h, 512 * 512))
        if best is None or score > best[0]:
            best = (score, data)
    return best[1] if best else None


slow = []


def quick_look(path):
    """そのソフトがMacに入っていれば、Finderで見えるのと同じ見本をMacに作ってもらう。"""
    if not macos.IS_MAC or os.environ.get("FIGURE_BOX_NO_TOOLS") or len(slow) > 1:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(["/usr/bin/qlmanage", "-t", "-s", "512", "-o", tmp, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            slow.append(path)  # 返事のないMacで何度も待たせない
            return None
        for n in os.listdir(tmp):
            if n.endswith(".png"):
                with open(os.path.join(tmp, n), "rb") as f:
                    return f.read()
    return None


def find(path):
    return embedded(path) or quick_look(path)
