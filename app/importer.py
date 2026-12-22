"""取り込みの下調べ(plan)と、ライブラリへのコピー。

約束: 取り込み元のファイルは読むだけ。変更・移動・削除はしない。
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from urllib.parse import unquote

from . import licenses, macos, old_name, volumes
from .formats import DOCS, KEEP, MODELS, SIDECARS, TEXTURE_DIRS, TEXTURES, ext_of, stem_of

MAX_FILES = 20000
MAX_BYTES = 8 * 1024 ** 3
MAX_SCAN = 200000
JUNK = {"__macosx", ".ds_store", "thumbs.db", ".git", "node_modules"}
WELL_KNOWN = {"downloads", "desktop", "documents", "ダウンロード", "デスクトップ", "書類"}
INFO_NAME = re.compile(r"licen[sc]e|readme|read_me|credit|copying|attribution|source|ライセンス|利用規約|必読", re.I)
GENERIC = {"scene", "model", "source", "untitled", "mesh", "object", "base", "output", "export", "test"}


class ImportProblem(volumes.Problem):
    """画面にそのまま出せる、取り込めなかった理由。"""


def keep(rel):
    """ライブラリへ入れる種類か。拡張子のないLICENSEなども残す。"""
    ext = ext_of(rel)
    return ext in KEEP or (ext == "" and bool(INFO_NAME.search(rel.rsplit("/", 1)[-1])))


def nfc(s):
    return unicodedata.normalize("NFC", s)


def safe_rel(name):
    """フォルダの外へ出ない相対パスだけを通す。だめなら None。"""
    name = nfc(name).replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or "\0" in name:
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or any(len(p.encode("utf-8")) > 250 for p in parts):
        return None
    return "/".join(parts)


def is_junk(rel):
    return any(p.lower() in JUNK or p.startswith("._") for p in rel.split("/"))


def walk(root):
    """rootの下の通常ファイルを相対パスで返す。リンクはたどらない。"""
    out = []
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d.lower() not in JUNK and not d.startswith("."))
        for name in sorted(files):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if is_junk(rel) or name.startswith("."):
                continue
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            out.append(rel)
            if len(out) > MAX_SCAN:
                raise ImportProblem("ファイルが多すぎます。もう少し下のフォルダを選んでください。")
    return out


# ---------- 参照している別ファイルを調べる ----------

def _read_text(path, limit=4 * 1024 * 1024):
    with open(path, "rb") as f:
        return f.read(limit).decode("utf-8", "replace")


def references(path):
    """そのモデルが名前で参照しているファイル名(分かる範囲)。"""
    ext = ext_of(path)
    refs = []
    try:
        if ext in ("gltf", "glb", "vrm"):
            doc = licenses.gltf_json(path)
            if isinstance(doc, dict):
                for group in ("buffers", "images"):
                    for x in doc.get(group) or []:
                        uri = x.get("uri") if isinstance(x, dict) else None
                        if isinstance(uri, str) and not uri.startswith("data:"):
                            refs.append(unquote(uri))
        elif ext == "obj":
            with open(path, "rb") as f:
                for i, line in enumerate(f):
                    if line[:6].lower() == b"mtllib":
                        refs.append(line[6:].strip().decode("utf-8", "replace"))
                    if i > 5000:
                        break
        elif ext == "mtl":
            for line in _read_text(path).splitlines():
                m = re.match(r"\s*(?:map_\w+|bump|disp|decal|refl|norm)\s+(.+)$", line, re.I)
                if m:
                    value = re.sub(r"(?:^|\s)-(?:bm|blendu|blendv|boost|cc|clamp|imfchan|texres|type)\s+\S+", " ", m.group(1))
                    value = re.sub(r"(?:^|\s)-(?:mm\s+\S+\s+\S+|[ost]\s+\S+(?:\s+[-\d.]+){0,2})", " ", value)
                    refs.append(value.strip())
        elif ext == "dae":
            text = _read_text(path, 64 * 1024 * 1024)
            for block in re.findall(r"<image\b.*?</image>", text, re.S):
                refs += [unquote(x.strip()) for x in re.findall(r"<(?:init_from|ref)>\s*([^<]+?)\s*</", block)]
        elif ext in ("fbx", "3ds"):
            with open(path, "rb") as f:
                data = f.read(256 * 1024 * 1024)
            pat = rb"[^\x00-\x1f\"*<>|]{1,200}\.(?:png|jpe?g|tga|bmp|tiff?|webp|dds|psd|exr)"
            refs += [m.decode("utf-8", "replace") for m in re.findall(pat, data, re.I)[:2000]]
    except OSError:
        pass
    clean = []
    for r in refs:
        r = re.sub(r"^file:/*", "", r).replace("\\", "/")
        if r and not re.match(r"^[a-z]{2,}://", r, re.I) and r not in clean:
            clean.append(r)
    return clean


def _find_near(root, here, ref):
    """参照名を、相対パス→近くの画像フォルダの順に探す。"""
    rel = safe_rel(os.path.normpath(os.path.join(here, ref)).replace(os.sep, "/")) if not ref.startswith("/") else None
    if rel and os.path.isfile(os.path.join(root, rel)):
        return rel
    base = nfc(ref.rsplit("/", 1)[-1]).lower()
    folder = os.path.join(root, here)
    spots = [here]
    try:
        spots += [os.path.join(here, d) for d in os.listdir(folder)
                  if d.lower() in TEXTURE_DIRS and os.path.isdir(os.path.join(folder, d))]
    except OSError:
        return None
    for spot in spots:
        try:
            for name in os.listdir(os.path.join(root, spot)):
                full = os.path.join(root, spot, name)
                if nfc(name).lower() == base and os.path.isfile(full) and not os.path.islink(full):
                    return os.path.normpath(os.path.join(spot, name)).replace(os.sep, "/")
        except OSError:
            continue
    return None


def companions(root, rel):
    """モデル1つに必要なファイル(自分を含む)と、見つからなかった参照。"""
    got, missing, queue = {rel}, [], [rel]
    while queue:
        cur = queue.pop()
        here = os.path.dirname(cur)
        guessy = ext_of(cur) in ("fbx", "3ds")
        for ref in references(os.path.join(root, cur)):
            hit = _find_near(root, here, ref)
            if hit is None:
                # FBX / 3DS は埋め込み画像の名前も混ざるので、欠けているとは言い切れない。
                if not guessy:
                    missing.append(ref)
            elif hit not in got and ext_of(hit) in (TEXTURES | SIDECARS):
                got.add(hit)
                queue.append(hit)
    return sorted(got), missing


# ---------- まとまりに分ける ----------

def group_models(rels):
    """同じ名前で形式だけ違うファイルを1件にまとめる。[(主, [別形式])]"""
    order = {e: i for i, e in enumerate(MODELS)}
    by_stem = {}
    for r in rels:
        by_stem.setdefault(stem_of(r).lower(), []).append(r)
    out = []
    for files in by_stem.values():
        exts = [ext_of(f) for f in files]
        if len(set(exts)) == len(exts):
            files = sorted(files, key=lambda f: order[ext_of(f)])
            out.append((files[0], files[1:]))
        else:
            # 同じ形式で同名のものが複数ある = 別のモデル。フォルダごとに分ける。
            by_dir = {}
            for f in files:
                by_dir.setdefault(os.path.dirname(f), []).append(f)
            for group in by_dir.values():
                group = sorted(group, key=lambda f: order[ext_of(f)])
                out.append((group[0], group[1:]))
    return sorted(out)


def _unit(kind, root, files, title, origin):
    models = [f for f in files if ext_of(f) in MODELS]
    size = sum(os.path.getsize(os.path.join(root, f)) for f in files)
    return {"kind": kind, "root": root, "files": files, "title": title, "origin": origin,
            "models": len(group_models(models)), "formats": sorted({ext_of(f) for f in models}), "bytes": size}


def _single(root, title, origin):
    files = [f for f in walk(root) if keep(f)]
    if not any(ext_of(f) in MODELS for f in files):
        return []
    return [_unit("folder", root, files, title, origin)]


def guess_mode(root):
    base = os.path.basename(os.path.normpath(root))
    if nfc(base).lower() in WELL_KNOWN:
        return "collection"
    try:
        names = [n for n in os.listdir(root) if not n.startswith(".")]
    except OSError:
        return "collection"
    if any(volumes.part_of(n) for n in names):
        return "collection"
    if any(INFO_NAME.search(n) and ext_of(n) in (DOCS | {""}) and os.path.isfile(os.path.join(root, n)) for n in names):
        return "single"
    top = {stem_of(n) for n in names if ext_of(n) in MODELS}
    if len(top) == 1 and not any("/" in f and ext_of(f) in MODELS for f in walk(root)):
        return "single"
    return "collection"


def plan(path, mode="auto"):
    """選んだ場所を読むだけで調べ、取り込み単位の一覧を返す。"""
    path = os.path.realpath(os.path.expanduser(path))
    if not os.path.exists(path):
        raise ImportProblem("見つかりません: " + path)
    if os.path.isfile(path):
        ext = ext_of(path)
        root, name = os.path.dirname(path), os.path.basename(path)
        if volumes.part_of(name):
            unit = _archive_unit(root, volumes.set_for(path))
            if unit.get("problem"):
                raise ImportProblem(unit["problem"])
            return [unit]
        if ext not in MODELS:
            raise ImportProblem("対応していない種類のファイルです: " + name)
        files, _ = companions(root, name)
        return [_unit("file", root, files, stem_of(name), path)]
    if mode == "auto":
        mode = guess_mode(path)
    if mode == "single":
        units = _single(path, os.path.basename(path), path)
    else:
        units = _collection(path)
    if len(units) > 2000:
        raise ImportProblem("一度に扱えるのは2000件までです。もう少し下のフォルダを選んでください。")
    return units


BUNDLE = "figure-box.json"  # 持ち出したファイルの中の、情報の名前


def is_bundle(path):
    """フィギュアボックスから持ち出したファイルか。"""
    try:
        with zipfile.ZipFile(path) as z:
            return z.infolist()[0].filename in (BUNDLE, old_name.BUNDLE)
    except (zipfile.BadZipFile, OSError, ValueError, IndexError):
        return False


def count_bundle(path):
    try:
        with zipfile.ZipFile(path) as z:
            groups = json.loads(z.read(z.infolist()[0]).decode("utf-8"))["packages"]
        items = [i for g in groups.values() for i in g["items"]]
        return {"models": len(items), "formats": sorted({str(i["ext"]) for i in items})}
    except (KeyError, ValueError, AttributeError, TypeError, zipfile.BadZipFile):
        return {"problem": "持ち出したファイルの中身を読めません。壊れているかもしれません。"}


def _archive_unit(folder, s):
    """圧縮ファイル(分割なら組の全体)の中の名前だけを調べる。まだ展開はしない。"""
    parts = [os.path.join(folder, n) for n in s["parts"]]
    size = sum(os.path.getsize(p) for p in parts)
    unit = {"kind": "archive", "root": parts[0], "parts": parts, "pack": s["kind"], "scheme": s["scheme"], "files": [], "title": volumes.title_of(s),
            "origin": parts[0], "models": 0, "nested": False, "formats": [], "bytes": size, "locked": False, "unknown": False}
    try:
        if s["kind"] == "zip" and s["scheme"] == "single" and is_bundle(parts[0]):
            return dict(unit, kind="bundle", **count_bundle(parts[0]))
        if s["missing"]:
            raise volumes.missing(s["missing"])
        if s["kind"] == "zip" and s["scheme"] == "single":
            volumes.check_complete("zip", "single", parts)
            try:
                with zipfile.ZipFile(parts[0]) as z:
                    infos = [i for i in z.infolist() if not i.is_dir()]
            except (zipfile.BadZipFile, OSError, ValueError):
                raise ImportProblem("ZIPを開けません。壊れているかもしれません。")
            names, unit["bytes"] = [_zip_name(i) for i in infos], sum(i.file_size for i in infos)
            unit["locked"] = any(i.flag_bits & 1 for i in infos)
        else:
            got = _unpack({"do": "look", "parts": parts, "kind": s["kind"], "scheme": s["scheme"]}, limit=300)
            names, unit["locked"] = got["names"], got["locked"]
    except volumes.Problem as e:
        # 黙って飛ばすと気づけないので、開けない理由を一覧に出す。
        unit["problem"] = str(e)
        return unit
    if names is None:
        unit["unknown"] = True
        return unit
    models = [n for n in names if ext_of(n) in MODELS and not is_junk(n)]
    unit.update(models=len(group_models(models)), formats=sorted({ext_of(n) for n in models}),
                nested=any(volumes.part_of(n.rsplit("/", 1)[-1]) for n in names))
    return unit


def _collection(root):
    units, used = [], set()
    names = sorted(n for n in os.listdir(root) if not n.startswith(".") and n.lower() not in JUNK)
    plain = [n for n in names if os.path.isfile(os.path.join(root, n)) and not os.path.islink(os.path.join(root, n))]
    for main, alts in group_models([n for n in plain if ext_of(n) in MODELS]):
        files = set()
        for m in [main] + alts:
            files.update(companions(root, m)[0])
        used |= files
        units.append(_unit("file", root, sorted(files), stem_of(main), os.path.join(root, main)))
    for x in volumes.sets(plain):
        u = _archive_unit(root, x)
        if u["models"] or u["nested"] or u["unknown"] or u.get("problem"):
            units.append(u)
    for n in names:
        full = os.path.join(root, n)
        if os.path.islink(full) or not os.path.isdir(full):
            continue
        if n.lower() in TEXTURE_DIRS and any(f.startswith(n + "/") for f in used):
            continue
        try:
            has_archive = any(volumes.part_of(x) for x in os.listdir(full))
        except OSError:
            continue
        units += _collection(full) if has_archive else _single(full, n, full)
    return units


# ---------- 圧縮ファイル ----------

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _unpack(job, limit=1800):
    """圧縮ファイルを、別のプロセスで開く。壊れたファイルで止まっても、アプリは巻き込まれない。"""
    env = dict(os.environ, PYTHONUTF8="1")
    env["LC_ALL"] = "en_US.UTF-8" if macos.IS_MAC else "C.UTF-8"
    name = os.path.basename(job["parts"][0])
    try:
        # パスワードは引数にせず、標準入力で渡す(引数はほかのソフトから見える)。
        r = subprocess.run([sys.executable, "-m", "app.unpack"], input=json.dumps(job).encode("utf-8"),
                           cwd=HOME, env=env, capture_output=True, timeout=limit)
        out = json.loads(r.stdout.decode("utf-8"))
    except subprocess.TimeoutExpired:
        raise ImportProblem("時間がかかりすぎるため、展開を止めました: " + name) from None
    except (OSError, ValueError):
        raise ImportProblem("展開の途中で止まりました。ファイルが壊れているかもしれません: " + name) from None
    if out.get("errno") == 28:
        raise OSError(28, "No space left on device")
    if "error" in out:
        raise ImportProblem(out["error"], out.get("code", ""))
    return out


def extract_archive(parts, kind, scheme, dest, scratch, password=None, depth=0, budget=None):
    """必要な種類だけを安全に展開する。中の圧縮ファイルも2段まで開く。戻り値は飛ばした数。"""
    budget = budget if budget is not None else {"files": 0, "bytes": 0}
    nested = depth < 2
    os.makedirs(dest, exist_ok=True)
    plain = False
    if kind == "zip" and scheme == "single":
        try:
            with zipfile.ZipFile(parts[0]) as z:
                infos = z.infolist()
        except (zipfile.BadZipFile, OSError, ValueError):
            raise ImportProblem("ZIPを開けません。壊れているかもしれません。")
        locked = any(i.flag_bits & 1 for i in infos)
        # Pythonが知らない圧縮(4GBを超えるZIPで使われるDeflate64など)は、別の機能に任せる。
        plain = not locked and all(i.compress_type in (0, 8, 12, 14) for i in infos)
        if locked and password is None:
            raise ImportProblem("パスワードが付いています。", "locked")
    if plain:
        skipped = extract_zip(parts[0], dest, nested, budget)
    else:
        room = tempfile.mkdtemp(dir=scratch)
        try:
            got = _unpack({"do": "extract", "parts": parts, "kind": kind, "scheme": scheme, "dest": dest, "scratch": room, "password": password,
                           "max_files": MAX_FILES - budget["files"], "max_bytes": MAX_BYTES - budget["bytes"], "nested": nested})
        finally:
            shutil.rmtree(room, ignore_errors=True)
        budget["files"] += got["files"]
        budget["bytes"] += got["bytes"]
        skipped = got["skipped"]
    by_dir = {}
    for rel in walk(dest) if nested else []:
        if volumes.part_of(rel.rsplit("/", 1)[-1]):
            by_dir.setdefault(os.path.dirname(rel), []).append(rel.rsplit("/", 1)[-1])
    for rel, names in by_dir.items():
        folder = os.path.join(dest, *rel.split("/")) if rel else dest
        for s in volumes.sets(names):
            inside = "中に入っている %s: " % s["parts"][0]
            if s["missing"]:
                raise ImportProblem(inside + str(volumes.missing(s["missing"])), "missing")
            inner = os.path.join(folder, volumes.title_of(s))
            while os.path.exists(inner):
                inner += "_"
            files = [os.path.join(folder, n) for n in s["parts"]]
            try:
                skipped += extract_archive(files, s["kind"], s["scheme"], inner, scratch, password, depth + 1, budget)
            except ImportProblem as e:
                raise ImportProblem(inside + str(e), e.code) from None
            for f in files:
                os.remove(f)  # 作業用に取り出した内側のもの。元のファイルには触れない。
    return skipped


def _zip_name(info):
    """文字コードの印がないZIPの日本語名を直す。"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        raw = info.filename.encode("cp437")
    except UnicodeEncodeError:
        return info.filename
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return info.filename


def extract_zip(path, dest, nested, budget, everything=False):
    skipped = 0
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise ImportProblem("ZIPを開けません: " + os.path.basename(path))
    with z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = safe_rel(_zip_name(info))
            mode = info.external_attr >> 16
            if rel is None or is_junk(rel) or (mode and stat.S_ISLNK(mode)):
                skipped += 1
                continue
            if not everything and not keep(rel) and not (nested and volumes.part_of(rel.rsplit("/", 1)[-1])):
                skipped += 1
                continue
            target = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            budget["files"] += 1
            if budget["files"] > MAX_FILES:
                raise ImportProblem("ZIPの中のファイルが多すぎます(上限%d個)。" % MAX_FILES)
            try:
                with z.open(info) as src, open(target, "wb") as out:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        budget["bytes"] += len(chunk)
                        if budget["bytes"] > MAX_BYTES:
                            raise ImportProblem("ZIPを展開すると8GBを超えるため、取り込みを止めました。")
                        out.write(chunk)
            except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, RuntimeError) as e:
                if getattr(e, "errno", None) == 28:
                    raise  # 空き容量がない
                raise ImportProblem("ZIPの中身を読めません: %s (%s)" % (rel, e))
            except Exception as e:  # zlib.error など
                if isinstance(e, ImportProblem):
                    raise
                raise ImportProblem("ZIPの中身が壊れています: " + rel)
    return skipped


# ---------- コピーと情報の読み取り ----------

def stage(unit, dest, scratch, password=None):
    """取り込み単位をdestへコピーする。scratchは途中の作業に使う空の場所。戻り値は飛ばした数。"""
    if unit.get("problem"):
        raise ImportProblem(unit["problem"])
    if unit["kind"] == "archive":
        return extract_archive(unit["parts"], unit["pack"], unit["scheme"], dest, scratch, password)
    if unit["bytes"] > MAX_BYTES or len(unit["files"]) > MAX_FILES:
        raise ImportProblem("大きすぎるため取り込めません(上限は8GB、%d個)。" % MAX_FILES)
    for rel in unit["files"]:
        target = os.path.join(dest, *nfc(rel).split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        macos.copy_file(os.path.join(unit["root"], rel), target)
    return 0


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def package_info(root, files):
    """同梱の説明文から、作者・入手元・ライセンスを拾う。"""
    info = {}
    docs = [f for f in files if ext_of(f) in ("txt", "md", "") and INFO_NAME.search(f.rsplit("/", 1)[-1])]
    for rel in sorted(docs, key=lambda f: (f.count("/"), f))[:5]:
        try:
            got = licenses.read_info_text(_read_text(os.path.join(root, rel), 300000))
        except OSError:
            continue
        for k, v in got.items():
            if k == "license_detail" and "license" in info:
                continue
            info.setdefault(k, v)
        if "license" in got and "license_from" not in info:
            info["license_from"] = rel
    return info


def describe(root, unit):
    """コピー済みフォルダから、登録するモデルの一覧を作る。"""
    files = walk(root)
    models = group_models([f for f in files if ext_of(f) in MODELS])
    if not models:
        raise ImportProblem("対応している3Dモデルが入っていません。")
    info = package_info(root, files)
    page, download = macos.where_from(unit["origin"]) if unit.get("origin") else ("", "")
    out = []
    for main, alts in models:
        full = os.path.join(root, main)
        own = {}
        for f in [main] + alts:
            if ext_of(f) in ("glb", "gltf", "vrm"):
                own = licenses.read_gltf_info(licenses.gltf_json(os.path.join(root, f)) or {})
                if own.get("license"):
                    own["license_from"] = f
                break
        parts, missing = companions(root, main)
        digest = sha256(full)
        if len(parts) > 1:
            h = hashlib.sha256(digest.encode())
            for p in parts:
                if p != main:
                    h.update((p + ":" + sha256(os.path.join(root, p))).encode())
            digest = h.hexdigest()
        name = stem_of(main)
        if len(models) == 1:
            title = own.get("title") or info.get("title")
            if title:
                name = title
            elif name.lower() in GENERIC and unit.get("title"):
                name = unit["title"]
        merged = dict(info)
        if own.get("license"):
            for k in ("license", "license_detail", "license_from"):
                merged.pop(k, None)
        merged.update(own)
        out.append({
            "name": nfc(name), "main": main, "alts": alts, "ext": ext_of(main), "digest": digest,
            "size": sum(os.path.getsize(os.path.join(root, p)) for p in parts),
            "missing": missing[:20], "author": merged.get("author", ""),
            "source_url": merged.get("source") or page or download,
            "license": merged.get("license", ""), "license_detail": merged.get("license_detail", ""),
            "license_from": merged.get("license_from", ""),
        })
    return out


def dumps(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))
