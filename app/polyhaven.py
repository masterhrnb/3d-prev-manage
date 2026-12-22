"""Poly Haven の公開APIから、モデルを探して取り込む。

Poly Haven のAPIはログインもキーも不要で、素材はすべてCC0。
利用規約: https://github.com/Poly-Haven/Public-API/blob/master/ToS.md
- 送信時に、このアプリの名前を名乗る(User-Agent)
- 画面に、素材がPoly Havenのものだと表示する
"""
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request

from . import __version__
from .importer import ImportProblem, safe_rel

API = os.environ.get("FIGURE_BOX_POLYHAVEN_API", "https://api.polyhaven.com")
SITE = "https://polyhaven.com/a/"
AGENT = "FigureBox/%s (https://github.com/masterhrnb/3d-prev-manage; personal 3D model shelf)" % __version__
MAX_BYTES = 2 * 1024 ** 3
_cache = {}


def _context():
    ctx = ssl.create_default_context()
    # python.org版のPythonは証明書の一覧を持たないことがあるので、Mac標準のものを足す。
    if not ctx.cert_store_stats().get("x509_ca") and os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def _open(url):
    allowed = url.startswith("https://") and re.match(r"^https://([a-z0-9\-]+\.)*(polyhaven\.com|polyhaven\.org)/", url)
    if not allowed and not url.startswith(API + "/"):
        raise ImportProblem("Poly Haven以外のアドレスが返ってきたため、止めました。")
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        return urllib.request.urlopen(req, timeout=60, context=_context() if url.startswith("https") else None)
    except urllib.error.HTTPError as e:
        raise ImportProblem("Poly Havenがエラーを返しました(%d)。" % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise ImportProblem("Poly Havenにつながりません: %s" % getattr(e, "reason", e))


def _json(path):
    hit = _cache.get(path)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    with _open(API + path) as r:
        try:
            data = json.loads(r.read(64 * 1024 * 1024).decode("utf-8"))
        except ValueError:
            raise ImportProblem("Poly Havenの返事を読めませんでした。")
    if not isinstance(data, dict):
        raise ImportProblem("Poly Havenの返事が想定と違います。")
    _cache[path] = (time.time(), data)
    return data


def check_id(asset_id):
    if not re.match(r"^[A-Za-z0-9_\-]{1,100}$", str(asset_id)):
        raise ImportProblem("素材の番号が正しくありません。")
    return asset_id


def search(query, limit=60):
    words = [w for w in re.split(r"\s+", query.lower()) if w]
    out = []
    for aid, a in _json("/assets?type=models").items():
        if not isinstance(a, dict):
            continue
        text = " ".join([aid, str(a.get("name", "")), str(a.get("category", ""))] + [str(t) for t in a.get("tags") or []]).lower()
        if all(w in text for w in words):
            thumb = str(a.get("thumbnail_url") or "")
            out.append({"id": aid, "name": a.get("name") or aid, "authors": list((a.get("authors") or {}).keys()),
                        "tags": (a.get("tags") or [])[:20], "category": a.get("category") or "",
                        "thumb": thumb if thumb.startswith("https://cdn.polyhaven.com/") else "",
                        "downloads": a.get("download_count") or 0})
    out.sort(key=lambda x: (-x["downloads"], x["name"]))
    return {"total": len(out), "assets": out[:limit]}


def options(asset_id):
    """glTF形式の解像度ごとの合計サイズ。"""
    tree = _json("/files/" + check_id(asset_id)).get("gltf") or {}
    out = []
    for res, x in tree.items():
        f = (x or {}).get("gltf")
        if f and f.get("url"):
            inc = f.get("include") or {}
            out.append({"res": res, "bytes": int(f.get("size") or 0) + sum(int(i.get("size") or 0) for i in inc.values())})
    out.sort(key=lambda x: int(re.sub(r"\D", "", x["res"]) or 0))
    return out


def download(asset_id, res, dest):
    """destへ保存し、登録に使う情報を返す。中身はMD5で確かめる。"""
    f = ((_json("/files/" + check_id(asset_id)).get("gltf") or {}).get(res) or {}).get("gltf")
    if not f:
        raise ImportProblem("その解像度は見つかりません。")
    meta = _json("/assets?type=models").get(asset_id) or {}
    files = {asset_id + ".gltf": f}
    for rel, x in (f.get("include") or {}).items():
        rel = safe_rel(rel)
        if not rel:
            raise ImportProblem("Poly Havenの返事に正しくないファイル名がありました。")
        files[rel] = x
    if sum(int(x.get("size") or 0) for x in files.values()) > MAX_BYTES:
        raise ImportProblem("2GBを超えるため、取り込みを止めました。")
    total = 0
    for rel, x in files.items():
        target = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        h = hashlib.md5()
        with _open(x["url"]) as r, open(target, "wb") as out:
            for chunk in iter(lambda: r.read(256 * 1024), b""):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ImportProblem("2GBを超えるため、取り込みを止めました。")
                h.update(chunk)
                out.write(chunk)
        if x.get("md5") and h.hexdigest() != x["md5"]:
            raise ImportProblem("ダウンロードしたファイルが壊れています。もう一度試してください: " + rel)
    return {"name": meta.get("name") or asset_id, "author": ", ".join((meta.get("authors") or {}).keys()),
            "source_url": SITE + asset_id, "license": "cc0", "license_detail": "CC0", "tags": ["Poly Haven"]}
