"""パスワード付きや分割のRAR・7zを、鍵のない1つのファイルに直す。

中の圧縮はそのままにして、暗号と分割だけを外す。続きの展開は libarchive に任せる。
暗号の計算は、Macに最初から入っている機能(CommonCrypto)を使う。Linuxでは OpenSSL。
パスワードは引数で受け取るだけで、どこにも保存しない。
"""
import ctypes
import ctypes.util
import hashlib
import hmac
import lzma
import os
import struct
import sys
import zlib

from .volumes import Problem, missing, next_name

LOCKED = "パスワードが付いています。"
WRONG = "パスワードが違います。"
WRONG_OR_BROKEN = "パスワードが違うか、ファイルが壊れています。"
BROKEN = "%sの中身を正しく読めません。壊れているようです。もう一度ダウンロードしてみてください。"
OLD = "古い方式で暗号化された%sは開けません。ほかのアプリで展開してから、そのフォルダを取り込んでください。"


# ---------- AES ----------

class _Aes:
    def __init__(self):
        if sys.platform == "darwin":
            self.lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            S, P = ctypes.c_size_t, ctypes.c_char_p
            self.lib.CCCrypt.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, P, S, P, P, S, ctypes.c_void_p, S, ctypes.POINTER(S)]
            self.lib.CCCrypt.restype = ctypes.c_int32
            self.run = self._apple
        else:
            self.lib = ctypes.CDLL(ctypes.util.find_library("crypto") or "libcrypto.so.3")
            V, I = ctypes.c_void_p, ctypes.c_int
            for name, result, args in (("EVP_CIPHER_CTX_new", V, []), ("EVP_CIPHER_CTX_free", None, [V]), ("EVP_aes_128_cbc", V, []), ("EVP_aes_256_cbc", V, []),
                                       ("EVP_DecryptInit_ex", I, [V, V, V, ctypes.c_char_p, ctypes.c_char_p]), ("EVP_CIPHER_CTX_set_padding", I, [V, I]),
                                       ("EVP_DecryptUpdate", I, [V, V, ctypes.POINTER(I), ctypes.c_char_p, I])):
                fn = getattr(self.lib, name)
                fn.restype, fn.argtypes = result, args
            self.run = self._openssl
        # 計算の部品が想定どおりに動くかを、公開されている答え(FIPS 197)で確かめる。
        key = bytes(range(32))
        if self.run(key, b"\0" * 16, bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")) != bytes.fromhex("00112233445566778899aabbccddeeff"):
            raise Problem("暗号を解く機能が、この環境では正しく動きません。")

    def _apple(self, key, iv, data):
        out, moved = ctypes.create_string_buffer(len(data)), ctypes.c_size_t()
        if self.lib.CCCrypt(1, 0, 0, key, len(key), iv, data, len(data), out, len(data), ctypes.byref(moved)) != 0:
            raise Problem("暗号を解く途中で問題が起きました。")
        return out.raw[:moved.value]

    def _openssl(self, key, iv, data):
        lib, n = self.lib, ctypes.c_int()
        out = ctypes.create_string_buffer(len(data) + 16)
        ctx = lib.EVP_CIPHER_CTX_new()
        try:
            cipher = lib.EVP_aes_256_cbc() if len(key) == 32 else lib.EVP_aes_128_cbc()
            if not lib.EVP_DecryptInit_ex(ctx, cipher, None, key, iv):
                raise Problem("暗号を解く途中で問題が起きました。")
            lib.EVP_CIPHER_CTX_set_padding(ctx, 0)
            if not lib.EVP_DecryptUpdate(ctx, out, ctypes.byref(n), data, len(data)):
                raise Problem("暗号を解く途中で問題が起きました。")
            return out.raw[:n.value]
        finally:
            lib.EVP_CIPHER_CTX_free(ctx)


_aes = None


def decrypt(key, iv, data):
    """AES-CBC。途中で切れたファイルの、16に満たない端数は捨てる(Macの部品は、端数があると止まる)。"""
    global _aes
    data = data[:len(data) & ~15]
    _aes = _aes or _Aes()
    return _aes.run(key, iv, data) if data else b""


def _pieces(parts, size=1 << 20):
    """[(パス, 位置, 長さ)] を続けて読む。区切りは必ずsizeの倍数(最後を除く)。"""
    rest = b""
    for path, at, length in parts:
        with open(path, "rb") as f:
            f.seek(at)
            while length:
                chunk = f.read(min(length, size))
                if not chunk:
                    raise EOFError
                length -= len(chunk)
                rest += chunk
                while len(rest) >= size:
                    yield rest[:size]
                    rest = rest[size:]
    if rest:
        yield rest


def _copy(parts, out, limit, key=None, iv=None):
    """partsをつないで(必要なら暗号を解いて)書く。limitまでで止める。"""
    left = limit
    for chunk in _pieces(parts):
        if key:
            chunk = chunk[:len(chunk) & ~15]
            chunk, iv = decrypt(key, iv, chunk), chunk[-16:]
        out.write(chunk[:left])
        left -= min(left, len(chunk))
        if not left:
            break
    if left:
        raise EOFError


# ---------- RAR5 ----------

def vint(data, at):
    value = shift = 0
    while at < len(data) and shift < 64:
        b = data[at]
        value |= (b & 0x7F) << shift
        at, shift = at + 1, shift + 7
        if not b & 0x80:
            return value, at
    raise IndexError


def num(n):
    out = b""
    while True:
        out += bytes([n & 0x7F | (0x80 if n > 0x7F else 0)])
        n >>= 7
        if not n:
            return out


class _Key5:
    def __init__(self, password, salt, lg2, check):
        if lg2 > 24:
            raise Problem(BROKEN % "RAR")
        pw, n = password.encode("utf-8"), 1 << lg2
        self.key = hashlib.pbkdf2_hmac("sha256", pw, salt, n)
        if check and hashlib.sha256(check[:8]).digest()[:4] == check[8:12]:
            v = hashlib.pbkdf2_hmac("sha256", pw, salt, n + 32)
            if bytes(v[i] ^ v[i + 8] ^ v[i + 16] ^ v[i + 24] for i in range(8)) != check[:8]:
                raise Problem(WRONG, "wrong")
        self.hash = (pw, salt, n + 16)

    def tweak(self, crc):
        """鍵付きのRAR5は、検査値も鍵で変えてある。同じ変え方をして比べる。"""
        mac = hmac.new(hashlib.pbkdf2_hmac("sha256", *self.hash), struct.pack("<I", crc), hashlib.sha256).digest()
        out = 0
        for (x,) in struct.iter_unpack("<I", mac):
            out ^= x
        return out


def _end5(f, at, end):
    """圧縮されたかたまりの見出しをたどって、データの本当の終わりを探す。"""
    while at < end:
        f.seek(at)
        head = f.read(5)
        if len(head) < 3 or (head[0] >> 3 & 3) == 3:
            break
        n = (head[0] >> 3 & 3) + 1
        size, check = int.from_bytes(head[2:2 + n], "little"), 0x5A ^ head[0]
        for b in head[2:2 + n]:
            check ^= b
        at += 2 + n + size
        if check != head[1] or at > end:
            break
        if head[0] & 0x40:
            return at
    raise EOFError


def _rar5(paths, password, need):
    files, solid, more, locked, keys = [], 0, False, False, {}

    def key_for(salt, lg2, check):
        if password is None:
            raise Problem(LOCKED, "locked")
        k = (salt, lg2)
        if k not in keys:
            keys[k] = _Key5(password, salt, lg2, check)
        return keys[k]

    for path in paths:
        size, at, head_key, more = os.path.getsize(path), 8, None, False
        ended = False
        with open(path, "rb") as f:
            while at < size and not ended:
                f.seek(at)
                if head_key:
                    iv, first = f.read(16), f.read(16)
                    if len(first) < 16:
                        raise EOFError
                    head = decrypt(head_key, iv, first)
                    length, p = vint(head, 4)
                    total = (p + length + 15) & ~15
                    if not length or length > 1 << 21:
                        raise Problem(WRONG_OR_BROKEN, "wrong")
                    head += decrypt(head_key, first, f.read(total - 16))
                    at += 16 + total
                else:
                    head = f.read(16)
                    length, p = vint(head, 4)
                    if not length or length > 1 << 21:
                        raise Problem(BROKEN % "RAR")
                    f.seek(at)
                    head = f.read(p + length)
                    at += p + length
                if len(head) < p + length or zlib.crc32(head[4:p + length]) != struct.unpack("<I", head[:4])[0]:
                    raise Problem(*((WRONG_OR_BROKEN, "wrong") if head_key else (BROKEN % "RAR",)))
                head = head[p:p + length]
                kind, p = vint(head, 0)
                flags, p = vint(head, p)
                extra, p = vint(head, p) if flags & 1 else (0, p)
                data, p = vint(head, p) if flags & 2 else (0, p)
                if kind == 4:
                    version, p = vint(head, p)
                    cflags, p = vint(head, p)
                    if version:
                        raise Problem(OLD % "RAR")
                    locked = True
                    head_key = key_for(head[p + 1:p + 17], head[p], head[p + 17:p + 29] if cflags & 1 else b"").key
                elif kind == 1:
                    solid |= vint(head, p)[0] & 4
                elif kind == 2:
                    body, e = head[p:length - extra], length - extra
                    crypt, keep, link = None, b"", False
                    while e < length:
                        n, q = vint(head, e)
                        what, r = vint(head, q)
                        if what == 1:
                            crypt = head[r:q + n]
                        elif what in (4, 5):  # 版の番号と、リンク・同じ中身の印
                            link = link or what == 5 and vint(head, r)[0] in (1, 2, 3)
                            keep += head[e:q + n]
                        if not n:
                            break
                        e = q + n
                    piece = (path, at, data)
                    if flags & 8:
                        if not files or not files[-1]["more"]:
                            raise Problem(BROKEN % "RAR")
                        files[-1]["parts"].append(piece)
                    else:
                        files.append({"parts": [piece], "crypt": crypt, "keep": keep, "link": link, "tie": flags & 0x60})
                    files[-1].update(body=body, more=bool(flags & 16))
                    locked = locked or bool(crypt)
                elif kind == 5:
                    more, ended = bool(vint(head, p)[0] & 1), True
                at += data
                if at > size:
                    raise EOFError
    if more or (files and files[-1]["more"]):
        raise missing([next_name(paths)], True)
    for x in files:
        body = x["body"]
        fflags, p = vint(body, 0)
        x["size"], p = vint(body, p)
        attrs, p = vint(body, p)
        x["time"], p = (body[p:p + 4], p + 4) if fflags & 2 else (b"", p)
        x["crc"], p = (struct.unpack("<I", body[p:p + 4])[0], p + 4) if fflags & 4 else (None, p)
        x["stored"] = not vint(body, p)[0] & 0x380 and not fflags & 8
        x["dir"] = bool(fflags & 1)
        x["rest"], x["attrs"], x["fflags"] = body[p:], attrs, fflags
        q = vint(body, vint(body, vint(body, p)[1])[1])
        x["name"] = body[q[1]:q[1] + q[0]].decode("utf-8", "replace")
    info = {"names": [x["name"] for x in files if not x["dir"]], "locked": locked, "crcs": [None if x["dir"] else x["crc"] for x in files], "tweaks": None,
            "links": any(x["link"] for x in files)}
    if not need or (len(paths) == 1 and not locked):
        return info, None

    def write(out):
        out.write(b"Rar!\x1a\x07\x01\x00")

        def block(body):
            body = num(len(body)) + body
            out.write(struct.pack("<I", zlib.crc32(body)) + body)

        block(num(1) + num(0) + num(solid))
        info["tweaks"] = []
        for x in files:
            key = iv = tweak = None
            total = sum(n for _, _, n in x["parts"])
            if x["crypt"] is not None:
                c = x["crypt"]
                version, p = vint(c, 0)
                cflags, p = vint(c, p)
                if version:
                    raise Problem(OLD % "RAR")
                k = key_for(c[p + 1:p + 17], c[p], c[p + 33:p + 45] if cflags & 1 else b"")
                key, iv, tweak = k.key, c[p + 17:p + 33], k.tweak if cflags & 2 else None
                total &= ~15
            if x["stored"]:
                total = min(total, x["size"])
            info["tweaks"].append(tweak)
            # 変えてある検査値は外し、展開したあとに自分で比べる。
            crc = x["crc"] if not tweak else None
            fflags = x["fflags"] & ~4 | (4 if crc is not None else 0)
            body = num(fflags) + num(x["size"]) + num(x["attrs"]) + x["time"] + (struct.pack("<I", crc) if crc is not None else b"") + x["rest"]
            flags = x["tie"] | 2 | (1 if x["keep"] else 0)
            start = out.tell()

            def header(size):
                # 大きさの桁数を固定しておくと、あとから書き直せる。
                wide = bytes(size >> 7 * i & 0x7F | 0x80 for i in range(8)) + bytes([size >> 56])
                block(num(2) + num(flags) + (num(len(x["keep"])) if x["keep"] else b"") + wide + body + x["keep"])

            header(total)
            if total:
                at = out.tell()
                _copy(x["parts"], out, total, key, iv)
                if key and not x["stored"]:
                    # 暗号のための詰め物(最大15バイト)が残ると続きと間違われるので、本当の終わりまで縮める。
                    end = _end5(out, at, at + total)
                    out.seek(start)
                    header(end - at)
                    out.seek(end)
                    out.truncate()
        block(num(5) + num(0) + num(0))

    return info, write


# ---------- RAR3 / RAR4 ----------

def _key3(password, salt, cache):
    if password is None:
        raise Problem(LOCKED, "locked")
    if salt not in cache:
        seed = password.encode("utf-16-le") + salt
        if len(seed) + 3 >= 64:
            raise Problem("このRARは古い形式で、27文字以上のパスワードには対応していません。ほかのアプリで展開してから、そのフォルダを取り込んでください。")
        h, iv = hashlib.sha1(), b""
        for i in range(16):
            h.update(seed + struct.pack("<I", i << 14)[:3])
            iv += h.digest()[19:]
            h.update(b"".join(seed + struct.pack("<I", n)[:3] for n in range((i << 14) + 1, (i + 1) << 14)))
        cache[salt] = struct.pack("<4I", *struct.unpack(">4I", h.digest()[:16])), iv
    return cache[salt]


def _rar3(paths, password, need):
    files, solid, more, locked, keys = [], 0, False, False, {}
    for path in paths:
        size, at, hidden, ended, more = os.path.getsize(path), 7, False, False, False
        with open(path, "rb") as f:
            while at < size and not ended:
                f.seek(at)
                key = None
                if hidden:
                    key, iv = _key3(password, f.read(8), keys)
                    first = f.read(16)
                    if len(first) < 16:
                        break  # 終わりの印のない版
                    head = decrypt(key, iv, first)
                else:
                    head = f.read(7)
                    if len(head) < 7:
                        break
                crc, kind, flags, length = struct.unpack("<HBHH", head[:7])
                if key:
                    total = (length + 15) & ~15
                    if length < 7 or at + 8 + total > size:
                        raise Problem(WRONG_OR_BROKEN, "wrong")
                    head += decrypt(key, first, f.read(total - 16)) if total > 16 else b""
                    at += 8 + total
                else:
                    if length < 7:
                        raise Problem(BROKEN % "RAR")
                    head += f.read(length - 7)
                    at += length
                head = head[:length]
                if key and (not 0x72 <= kind <= 0x7B or zlib.crc32(head[2:]) & 0xFFFF != crc):
                    raise Problem(WRONG_OR_BROKEN, "wrong")  # 鍵が違うと、でたらめな見出しになる
                if len(head) < length or (kind in (0x73, 0x74) and not flags & (2 if kind == 0x73 else 8) and zlib.crc32(head[2:]) & 0xFFFF != crc):
                    raise Problem(*((WRONG_OR_BROKEN, "wrong") if key else (BROKEN % "RAR",)))
                data = struct.unpack("<I", head[7:11])[0] if (flags & 0x8000 or kind == 0x74) and length >= 11 else 0
                if kind == 0x73:
                    solid |= flags & 8
                    hidden = bool(flags & 0x80)
                    locked = locked or hidden
                elif kind == 0x74:
                    _, usize, host, fcrc, ftime, ver, method, nlen, attrs = struct.unpack("<IIBIIBBHI", head[7:32])
                    p, high = 32, 0
                    if flags & 0x100:
                        hp, high = struct.unpack("<II", head[32:40])
                        data, p = data + (hp << 32), 40
                    name, salt = head[p:p + nlen], head[p + nlen:p + nlen + 8] if flags & 0x400 else b""
                    piece = (path, at, data)
                    if flags & 1:
                        if not files or not files[-1]["more"]:
                            raise Problem(BROKEN % "RAR")
                        files[-1]["parts"].append(piece)
                    else:
                        files.append({"parts": [piece], "locked": bool(flags & 4), "salt": salt})
                    files[-1].update(flags=flags, size=usize + (high << 32), host=host, crc=fcrc, time=ftime, ver=ver, method=method, attrs=attrs,
                                     name=name, more=bool(flags & 2), dir=flags & 0xE0 == 0xE0)
                    locked = locked or bool(flags & 4)
                elif kind == 0x7B:
                    more, ended = bool(flags & 1), True
                at += data
                if at > size:
                    raise EOFError
    if more or (files and files[-1]["more"]):
        raise missing([next_name(paths)], True)

    def show(name):
        raw = name.split(b"\0")[0]
        for enc in ("utf-8", "cp932"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("latin-1")
    info = {"names": [show(x["name"]) for x in files if not x["dir"]], "locked": locked, "crcs": [None if x["dir"] else x["crc"] for x in files], "tweaks": None,
            "links": any(x["host"] == 3 and x["attrs"] & 0xF000 == 0xA000 for x in files)}
    if not need or (len(paths) == 1 and not locked):
        return info, None

    def write(out):
        out.write(b"Rar!\x1a\x07\x00")

        def block(kind, flags, body):
            rest = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
            out.write(struct.pack("<H", zlib.crc32(rest) & 0xFFFF) + rest)

        block(0x73, solid, b"\0" * 6)
        for x in files:
            key = iv = None
            total = sum(n for _, _, n in x["parts"])
            if x["locked"]:
                if x["ver"] < 29:
                    raise Problem(OLD % "RAR", "old")
                key, iv = _key3(password, x["salt"], keys)
                total &= ~15
            if x["method"] == 0x30:
                total = min(total, x["size"])
            large = total >> 32 or x["size"] >> 32
            body = struct.pack("<IIBIIBBHI", total & 0xFFFFFFFF, x["size"] & 0xFFFFFFFF, x["host"], x["crc"], x["time"], x["ver"], x["method"], len(x["name"]), x["attrs"])
            body += (struct.pack("<II", total >> 32, x["size"] >> 32) if large else b"") + x["name"]
            block(0x74, x["flags"] & (0x02F0) | 0x8000 | (0x100 if large else 0), body)
            if total:
                _copy(x["parts"], out, total, key, iv)
        block(0x7B, 0x4000, b"")

    return info, write


def rar(paths, password=None, need=True):
    """({"names", "locked", "crcs", "tweaks"}, 書き直す関数)。書き直しがいらなければ None。"""
    with open(paths[0], "rb") as f:
        magic = f.read(8)
    try:
        if magic == b"Rar!\x1a\x07\x01\x00":
            return _rar5(paths, password, need)
        if magic[:7] == b"Rar!\x1a\x07\x00":
            return _rar3(paths, password, need)
    except (IndexError, struct.error, EOFError):
        # 名前にも鍵がかかっていると、違うパスワードではでたらめな長さが読めることがある。
        raise Problem(*((BROKEN % "RAR",) if password is None else (WRONG_OR_BROKEN, "wrong")))
    if len(paths) > 1:
        raise Problem(BROKEN % "RAR")
    return None, None  # 自己展開型(先頭が別の中身)など。libarchiveの確認だけに任せる。


# ---------- 7z ----------

AES7, LZMA1, LZMA2, COPY = b"\x06\xf1\x07\x01", b"\x03\x01\x01", b"\x21", b"\x00"


class _In:
    def __init__(self, data):
        self.d, self.p = data, 0

    def take(self, n):
        if n < 0 or self.p + n > len(self.d):
            raise EOFError
        self.p += n
        return self.d[self.p - n:self.p]

    def byte(self):
        return self.take(1)[0]

    def number(self):
        first, value, mask = self.byte(), 0, 0x80
        for i in range(8):
            if not first & mask:
                return value | (first & (mask - 1)) << (8 * i)
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def small(self, limit=1 << 20):
        n = self.number()
        if n > limit:
            raise EOFError
        return n

    def flags(self, n):
        if self.byte():
            return [True] * n
        raw = self.take((n + 7) // 8)
        return [bool(raw[i // 8] & (0x80 >> i % 8)) for i in range(n)]

    def digests(self, n):
        return [struct.unpack("<I", self.take(4))[0] if on else None for on in self.flags(n)]


def _n7(n):
    if n < 0x80:
        return bytes([n])
    for i in range(1, 8):
        if n < 1 << (7 * i + 7):
            return bytes([(0xFF << (8 - i)) & 0xFF | n >> (8 * i)]) + (n & (1 << 8 * i) - 1).to_bytes(i, "little")
    return b"\xff" + n.to_bytes(8, "little")


def _digests7(values):
    if all(v is not None for v in values):
        return b"\x01" + b"".join(struct.pack("<I", v) for v in values)
    bits = bytearray((len(values) + 7) // 8)
    for i, v in enumerate(values):
        if v is not None:
            bits[i // 8] |= 0x80 >> i % 8
    return b"\x00" + bytes(bits) + b"".join(struct.pack("<I", v) for v in values if v is not None)


def _streams(r):
    """PackInfo と UnpackInfo を読む。戻り値: (位置, [大きさ], [folder])。残り(SubStreamsInfo以降)は読まずに残す。"""
    pos, sizes, folders = 0, [], []
    kind = r.byte()
    if kind == 6:
        pos, n = r.number(), r.small()
        while True:
            what = r.byte()
            if what == 0:
                break
            if what == 9:
                sizes = [r.number() for _ in range(n)]
            elif what == 10:
                r.digests(n)
            else:
                raise EOFError
        kind = r.byte()
    if kind == 7:
        if r.byte() != 11:
            raise EOFError
        n = r.small()
        if r.byte():
            raise EOFError  # 別の場所に置く書き方(使われていない)
        for _ in range(n):
            coders, ins, outs = [], 0, 0
            for _ in range(r.small(32)):
                b = r.byte()
                method = r.take(b & 15)
                i, o = (r.small(32), r.small(32)) if b & 16 else (1, 1)
                props = r.take(r.small(1 << 16)) if b & 32 else b""
                coders.append([method, i, o, props])
                ins, outs = ins + i, outs + o
            binds = [[r.small(64), r.small(64)] for _ in range(outs - 1)]
            packed = ins - len(binds)
            if packed == 1:
                bound = {b[0] for b in binds}
                packs = [next(i for i in range(ins) if i not in bound)]
            else:
                packs = [r.small(64) for _ in range(packed)]
            folders.append({"coders": coders, "binds": binds, "packs": packs, "outs": outs, "crc": None})
        if r.byte() != 12:
            raise EOFError
        for x in folders:
            x["sizes"] = [r.number() for _ in range(x["outs"])]
        what = r.byte()
        if what == 10:
            for x, crc in zip(folders, r.digests(n)):
                x["crc"] = crc
            what = r.byte()
        if what != 0:
            raise EOFError
    else:
        r.p -= 1
    return pos, sizes, folders


def _key7(password, props, cache):
    if password is None:
        raise Problem(LOCKED, "locked")
    b = props[0]
    salt = iv = b""
    if b & 0xC0:
        ns, ni = (b >> 7 & 1) + (props[1] >> 4), (b >> 6 & 1) + (props[1] & 15)
        salt, iv = props[2:2 + ns], props[2 + ns:2 + ns + ni]
    cycles = b & 0x3F
    if (salt, cycles) not in cache:
        seed = salt + password.encode("utf-16-le")
        if cycles == 0x3F:
            key = (seed + b"\0" * 32)[:32]
        elif cycles > 24:
            raise Problem(BROKEN % "7z")
        else:
            h = hashlib.sha256()
            for at in range(0, 1 << cycles, 4096):
                h.update(b"".join(seed + n.to_bytes(8, "little") for n in range(at, min(at + 4096, 1 << cycles))))
            key = h.digest()
        cache[salt, cycles] = key
    return cache[salt, cycles], iv + b"\0" * (16 - len(iv))


def _order(folder):
    """packから順に並べたcoderの番号(1本道のときだけ)。"""
    at, out = folder["packs"][0], []
    for _ in folder["coders"]:
        n = base = 0
        for n, c in enumerate(folder["coders"]):
            if base <= at < base + c[1]:
                break
            base += c[1]
        out.append(n)
        nxt = [b[0] for b in folder["binds"] if b[1] == n]
        if not nxt:
            break
        at = nxt[0]
    return out


def _small_folder(path, folder, at, size, password, cache):
    """目次だけを展開する。"""
    if any(c[1] != 1 or c[2] != 1 for c in folder["coders"]) or max(folder["sizes"] + [size]) > 256 << 20:
        raise EOFError
    with open(path, "rb") as f:
        f.seek(at)
        data = f.read(size)
    for n in _order(folder):
        method, _, _, props = folder["coders"][n]
        want = folder["sizes"][n]
        if method == AES7:
            key, iv = _key7(password, props, cache)
            data = decrypt(key, iv, data[:len(data) & ~15])[:want]
            continue
        if method == COPY:
            continue
        if method == LZMA1:
            d = props[0]
            f = {"id": lzma.FILTER_LZMA1, "lc": d % 9, "lp": d // 9 % 5, "pb": d // 45, "dict_size": max(4096, struct.unpack("<I", props[1:5])[0])}
        elif method == LZMA2:
            b = props[0]
            f = {"id": lzma.FILTER_LZMA2, "dict_size": 0xFFFFFFFF if b >= 40 else (2 | b & 1) << (b // 2 + 11)}
        else:
            raise EOFError
        data = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[f]).decompress(data, want)[:want]
    if folder["crc"] is not None and zlib.crc32(data) != folder["crc"]:
        raise lzma.LZMAError
    return data


def _strip(folder):
    """folderからAESを外す。戻り値は {packの順番: (props, 大きさ)}。"""
    keys = {}
    while True:
        base_in = base_out = 0
        for n, c in enumerate(folder["coders"]):
            if c[0] == AES7:
                break
            base_in, base_out = base_in + c[1], base_out + c[2]
        else:
            return keys
        if base_in not in folder["packs"]:
            raise Problem(OLD % "7z")
        slot = folder["packs"].index(base_in)
        keys[slot] = (c[3], folder["sizes"][base_out])
        bind = next((b for b in folder["binds"] if b[1] == base_out), None)
        if bind is None:
            folder["coders"][n] = [COPY, 1, 1, b""]
            continue
        folder["packs"][slot] = bind[0]
        folder["binds"].remove(bind)
        del folder["coders"][n], folder["sizes"][base_out]
        folder["outs"] -= 1
        shift = lambda x, gone: x - (x > gone)
        folder["packs"] = [shift(x, base_in) for x in folder["packs"]]
        folder["binds"] = [[shift(a, base_in), shift(b, base_out)] for a, b in folder["binds"]]


def seven(path, password=None, need=True):
    """({"locked", "hidden"}, 書き直す関数)。鍵がなければ関数は None。"""
    cache, hidden = {}, False
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(32)
            if head[:6] != b"7z\xbc\xaf\x27\x1c" or len(head) < 32:
                raise EOFError
            offset, length, crc = struct.unpack("<QQI", head[12:32])
            if 32 + offset + length > size or length > 256 << 20:
                raise EOFError
            f.seek(32 + offset)
            header = f.read(length)
        if zlib.crc32(header) != crc:
            raise EOFError
        while header[:1] == b"\x17":
            r = _In(header[1:])
            pos, sizes, folders = _streams(r)
            hidden = hidden or any(c[0] == AES7 for c in folders[0]["coders"])
            if hidden and password is None:
                return {"locked": True, "hidden": True}, None
            try:
                header = _small_folder(path, folders[0], 32 + pos, sizes[0], password, cache)
                if header[:1] not in (b"\x01", b"\x17"):
                    raise lzma.LZMAError
            except (lzma.LZMAError, EOFError):
                if hidden:
                    raise Problem(WRONG_OR_BROKEN, "wrong")
                raise
        if not header:
            return {"locked": hidden, "hidden": hidden}, None
        r = _In(header)
        r.byte()
        what = r.byte()
        if what == 2:  # ArchiveProperties
            while r.byte():
                r.take(r.small())
            what = r.byte()
        if what != 4:
            return {"locked": hidden, "hidden": hidden}, None
        pos, sizes, folders = _streams(r)
        rest = header[r.p:]
        locked = hidden or any(c[0] == AES7 for x in folders for c in x["coders"])
        if not need or not locked:
            return {"locked": locked, "hidden": hidden}, None
        if password is None:
            raise Problem(LOCKED, "locked")
        if sum(len(x["packs"]) for x in folders) != len(sizes):
            raise EOFError
    except (EOFError, IndexError, struct.error, lzma.LZMAError, StopIteration, OverflowError):
        raise Problem(BROKEN % "7z")

    def write(out):
        out.write(b"\0" * 32)
        at, stream, new = 32 + pos, 0, []
        for x in folders:
            keys = _strip(x)
            for slot in range(len(x["packs"])):
                n = sizes[stream]
                if slot in keys:
                    props, want = keys[slot]
                    key, iv = _key7(password, props, cache)
                    _copy([(path, at, n)], out, want, key, iv)
                else:
                    want = n
                    _copy([(path, at, n)], out, n)
                new.append(want)
                at, stream = at + n, stream + 1
        end = out.tell()
        body = b"\x01\x04\x06" + _n7(0) + _n7(len(new)) + b"\x09" + b"".join(map(_n7, new)) + b"\x00"
        body += b"\x07\x0b" + _n7(len(folders)) + b"\x00"
        for x in folders:
            body += _n7(len(x["coders"]))
            for method, i, o, props in x["coders"]:
                many = i != 1 or o != 1
                body += bytes([len(method) | (16 if many else 0) | (32 if props else 0)]) + method
                body += (_n7(i) + _n7(o) if many else b"") + (_n7(len(props)) + props if props else b"")
            body += b"".join(_n7(a) + _n7(b) for a, b in x["binds"])
            body += b"".join(map(_n7, x["packs"])) if len(x["packs"]) > 1 else b""
        body += b"\x0c" + b"".join(_n7(s) for x in folders for s in x["sizes"])
        if any(x["crc"] is not None for x in folders):
            body += b"\x0a" + _digests7([x["crc"] for x in folders])
        body += b"\x00" + rest
        out.write(body)
        start = struct.pack("<QQI", end - 32, len(body), zlib.crc32(body))
        out.seek(0)
        out.write(b"7z\xbc\xaf\x27\x1c\x00\x04" + struct.pack("<I", zlib.crc32(start)) + start)

    return {"locked": True, "hidden": hidden}, write
