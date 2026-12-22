"""自分のMacの中だけで動く小さなサーバー。外からはつながらない。"""
import argparse
import json
import mimetypes
import os
import re
import shutil
import socketserver
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, convert, importer, macos, old_name, polyhaven
from .importer import ImportProblem
from .library import Library

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
PORT = 47830
HOME = "~/FigureBoxLibrary"
MAX_JSON = 4 * 1024 * 1024
MAX_THUMB = 8 * 1024 * 1024
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".css": "text/css",
         ".html": "text/html", ".json": "application/json", ".svg": "image/svg+xml", ".webp": "image/webp"}
PAGE_CSP = ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval' %s; worker-src 'self' blob:; style-src 'self' 'unsafe-inline';"
            " img-src 'self' blob: data: https://cdn.polyhaven.com; connect-src 'self' blob: data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


WORKER_CSP = "default-src 'none'; script-src 'self' 'unsafe-eval'; connect-src 'self'"


def import_map_hash():
    """index.html の中の import map だけを許可するための値。"""
    import base64
    import hashlib
    import re
    with open(os.path.join(WEB, "index.html"), encoding="utf-8", newline="") as f:
        m = re.search(r'<script type="importmap">(.*?)</script>', f.read(), re.S)
    return "'sha256-%s'" % base64.b64encode(hashlib.sha256(m.group(1).encode("utf-8")).digest()).decode()


class App:
    def __init__(self, library_path):
        self.lib = Library(library_path)
        self.uploads = {}
        self.plans = {}
        self.lock = threading.Lock()
        self.csp = PAGE_CSP % import_map_hash()

    # ---------- 取り込み ----------

    def begin(self, _):
        token = os.urandom(12).hex()
        with self.lock:
            self.uploads[token] = self.lib.work_dir()
        return {"session": token}

    def upload(self, token, rel, stream, length):
        base = self.uploads.get(token)
        rel = importer.safe_rel(rel)
        if not base or not rel:
            raise ImportProblem("送られたファイル名が正しくありません。")
        if length > importer.MAX_BYTES:
            raise ImportProblem("1つのファイルは8GBまでです。")
        target = os.path.join(base, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        left = length
        with open(target, "wb") as f:
            while left:
                chunk = stream.read(min(left, 1024 * 1024))
                if not chunk:
                    raise ImportProblem("途中で送信が切れました。")
                f.write(chunk)
                left -= len(chunk)
        return {"ok": True}

    def finish(self, body):
        with self.lock:
            base = self.uploads.pop(body.get("session"), None)
        if not base:
            raise ImportProblem("取り込みの途中の情報が見つかりません。")
        kept = False
        try:
            tops = os.listdir(base)
            # フォルダを1つだけ落としたときは、パスで選んだときと同じ見分け方をする。
            if len(tops) == 1 and os.path.isdir(os.path.join(base, tops[0])):
                units = importer.plan(os.path.join(base, tops[0]))
            else:
                units = importer.plan(base, "collection")
            for u in units:
                u["origin"] = os.path.basename(u["origin"])
            if any(u.get("locked") or u.get("problem") for u in units):
                # パスワードなどを聞く必要があるので、一覧を見せる。送られた分は、終わるまで置いておく。
                kept = True
                return self._offer(units, "送られたファイル", base)
            return self._commit(units)
        finally:
            if not kept:
                shutil.rmtree(base, ignore_errors=True)

    def _offer(self, units, path, base=None):
        token = os.urandom(12).hex()
        self.forget({})
        with self.lock:
            self.plans = {token: {"units": units, "base": base}}
        return {"plan": token, "path": path, "units": [
            {"title": u["title"], "kind": u["kind"], "models": u["models"], "formats": u["formats"], "bytes": u["bytes"], "pack": u.get("pack", ""),
             "parts": len(u.get("parts", [])), "locked": u.get("locked", False), "unknown": u.get("unknown", False), "problem": u.get("problem", "")} for u in units]}

    def forget(self, _):
        """一覧をやめる。送られて置いてあったファイルも片づける。"""
        with self.lock:
            old, self.plans = self.plans, {}
        for x in old.values():
            if x["base"]:
                shutil.rmtree(x["base"], ignore_errors=True)
        return {"ok": True}

    def plan(self, body):
        path = str(body.get("path", "")).strip().strip("'\"")
        if not path:
            raise ImportProblem("場所を入れてください。")
        path = os.path.realpath(os.path.expanduser(path))
        if path == self.lib.root or path.startswith(self.lib.root + os.sep):
            raise ImportProblem("ライブラリ自身は取り込めません。")
        mode = body.get("mode") if body.get("mode") in ("auto", "single", "collection") else "auto"
        return self._offer(importer.plan(path, mode), path)

    def commit(self, body):
        plan = self.plans.get(body.get("plan"))
        if plan is None:
            raise ImportProblem("もう一度、場所を選び直してください。")
        units, passwords = plan["units"], body.get("passwords") or {}
        pick = [i for i in body.get("pick", []) if isinstance(i, int) and 0 <= i < len(units)]
        out = self._commit([units[i] for i in pick], [str(passwords[str(i)]) if passwords.get(str(i)) else None for i in pick], pick)
        # パスワードを入れ直せるように、開けなかったものがあるあいだは一覧を残す。
        if not any(r.get("code") in ("locked", "wrong") for r in out["results"]):
            self.forget({})
        return out

    def _commit(self, units, passwords=None, indexes=None):
        if not units:
            raise ImportProblem("取り込める3Dモデルが見つかりませんでした。")
        out = []
        for i, u, password in zip(indexes or range(len(units)), units, passwords or [None] * len(units)):
            bad = {"index": i, "title": u["title"], "added": [], "same": [], "skipped": 0}
            try:
                if u["kind"] == "bundle":
                    out += [dict(r, index=i) for r in self.lib.add_bundle(u["root"])]
                    continue
                out.append(dict(self.lib.add_unit(u, password=password), index=i))
            except ImportProblem as e:
                out.append(dict(bad, error=str(e), code=e.code))
            except OSError as e:
                out.append(dict(bad, error=explain(e), code=""))
        return {"results": out}

    def pack(self, ids):
        """持ち出し用のファイルを作る。画面が受け取るまでのあいだ、作業場所に置く。"""
        name = "pack-%s.zip" % os.urandom(12).hex()
        count = self.lib.pack(ids, os.path.join(self.lib.work, name))
        return {"file": name, "count": count}

    # ---------- Poly Haven ----------

    def ph_ready(self):
        if self.lib.setting("polyhaven") != "on":
            raise ImportProblem("Poly Havenを使う設定になっていません。")

    def ph_import(self, body):
        self.ph_ready()
        tmp = self.lib.work_dir()
        try:
            info = polyhaven.download(body.get("id", ""), str(body.get("res", "")), tmp)
            unit = importer.plan(tmp, "single")[0]
            unit.update(title=info["name"], origin="")
            return {"results": [self.lib.add_unit(unit, info)]}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------- 受付表 ----------

    def post(self, path, body):
        lib = self.lib
        ids = [str(i) for i in body.get("ids", [])]
        ok = {"ok": True}
        if path == "import/begin":
            return self.begin(body)
        if path == "import/finish":
            return self.finish(body)
        if path == "import/plan":
            return self.plan(body)
        if path == "import/commit":
            return self.commit(body)
        if path == "import/forget":
            return self.forget(body)
        if path == "import/pick":
            picked, error = macos.pick("folder" if body.get("kind") == "folder" else "file")
            return {"path": picked, "error": error}
        if path == "items/update":
            lib.update(ids, body)
        elif path == "items/trash":
            lib.trash(ids, bool(body.get("trashed", True)))
        elif path == "items/purge":
            return {"purged": lib.purge(ids)}
        elif path == "items/stats":
            lib.set_stats(str(body.get("id")), body.get("stats"))
        elif path == "items/reveal":
            r = lib.item(str(body.get("id")))
            full = lib.file_path(r["package_id"], r["main"])
            if not full:
                raise ImportProblem("ライブラリの中にファイルが見つかりません。")
            return {"shown": macos.reveal(full), "path": full}
        elif path == "items/convert":
            return {"kind": lib.convert(str(body.get("id")))}
        elif path == "items/pack":
            return self.pack(ids)
        elif path == "tags/rename":
            lib.rename_tag(str(body.get("from", "")), str(body.get("to", "")))
        elif path == "tags/delete":
            lib.delete_tag(str(body.get("name", "")))
        elif path == "shelves/add":
            return {"id": lib.add_shelf(body.get("name", ""), int(body.get("parent") or 0))}
        elif path == "shelves/change":
            lib.change_shelf(int(body["id"]), body.get("name"), int(body["parent"]) if body.get("parent") is not None else None, body.get("auto_tags"))
        elif path == "shelves/delete":
            lib.delete_shelf(int(body["id"]))
        elif path == "searches/save":
            lib.save_search(body.get("name", ""), body.get("query") or {})
        elif path == "searches/delete":
            lib.delete_search(int(body["id"]))
        elif path == "polyhaven/enable":
            lib.set_setting("polyhaven", "on" if body.get("on") else "")
        elif path == "polyhaven/import":
            return self.ph_import(body)
        else:
            return None
        return ok


def explain(e):
    if isinstance(e, PermissionError):
        return ("この場所を読む許可がありません。Macの「システム設定」→「プライバシーとセキュリティ」→"
                "「ファイルとフォルダ」で、ターミナルに許可を出してください。")
    if getattr(e, "errno", None) == 28:
        return "ディスクの空きが足りません。"
    return "ファイルを扱えませんでした: %s" % (e.strerror or e)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FigureBox"
    sys_version = ""
    app = None

    def log_message(self, fmt, *args):
        pass

    # ほかのサイトやほかの端末から操作されないための確認。
    def allowed(self):
        port = self.server.server_address[1]
        hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if self.headers.get("Host", "") not in hosts:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {"http://" + h for h in hosts}:
            return False
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return False
        return self.command in ("GET", "HEAD") or self.headers.get("X-Figure-Box") == "1"

    def reply(self, status, data=b"", ctype="application/json", headers=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("json") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.common(headers or {"Cache-Control": "no-store"})
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def common(self, headers):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in headers.items():
            self.send_header(k, v)

    def send_file(self, path, headers, ctype=None):
        ctype = ctype or TYPES.get(os.path.splitext(path)[1].lower()) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            self.send_response(200)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.common(headers)
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(f, self.wfile, 1024 * 1024)

    def guard(self, work):
        try:
            if not self.allowed():
                self.close_connection = True
                return self.reply(403, {"error": "この画面からの操作だけを受け付けます。"})
            work()
        except ImportProblem as e:
            self.close_connection = self.command != "GET"
            self.reply(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except OSError as e:
            self.close_connection = True
            self.reply(400, {"error": explain(e)})
        except Exception:
            traceback.print_exc()
            self.close_connection = True
            self.reply(500, {"error": "アプリの中で問題が起きました。ターミナルの表示を確認してください。"})

    def do_GET(self):
        self.guard(self.get)

    do_HEAD = do_GET

    def get(self):
        u = urlsplit(self.path)
        path, q = unquote(u.path), {k: v[0] for k, v in parse_qs(u.query).items()}
        lib = self.app.lib
        if path == "/api/ping":
            return self.reply(200, {"app": "figure-box", "version": __version__, "library": lib.root})
        if path == "/api/state":
            st = lib.state()
            st.update(library=lib.root, version=__version__, mac=macos.IS_MAC, can_look=macos.IS_MAC, can_convert=convert.available())
            return self.reply(200, st)
        if path == "/api/export.csv":
            return self.reply(200, lib.export_csv(), "text/csv", {"Content-Disposition": 'attachment; filename="figure-box.csv"'})
        if path == "/api/export.json":
            return self.reply(200, json.dumps(lib.state(), ensure_ascii=False, indent=1).encode("utf-8"), "application/json",
                              {"Content-Disposition": 'attachment; filename="figure-box.json"'})
        if path == "/api/polyhaven/search":
            self.app.ph_ready()
            return self.reply(200, polyhaven.search(q.get("q", "")))
        if path == "/api/polyhaven/options":
            self.app.ph_ready()
            return self.reply(200, polyhaven.options(q.get("id", "")))
        if re.match(r"^/pack/pack-[0-9a-f]{24}\.zip$", path):
            full = os.path.join(lib.work, path[6:])
            if not os.path.isfile(full):
                return self.reply(404)
            day = time.strftime("%Y%m%d")
            self.send_file(full, {"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="figure-box-%s.zip"' % day})
            os.remove(full)
            return
        if re.match(r"^/converted/[0-9a-f]{16}\.(glb|stl)$", path):
            full = os.path.join(lib.converted, path[11:])
            return self.send_file(full, {"Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "no-store"}, "application/octet-stream") if os.path.isfile(full) else self.reply(404)
        if path.startswith("/thumb/"):
            name = path[7:]
            full = os.path.join(lib.thumbs, name)
            if name.isalnum() and os.path.isfile(full):
                with open(full, "rb") as f:
                    head = f.read(4)
                kind = {b"\x89PNG": "image/png", b"RIFF": "image/webp"}.get(head, "image/jpeg")
                return self.send_file(full, {"Cache-Control": "private, max-age=31536000, immutable"}, kind)
            return self.reply(404)
        if path.startswith("/files/"):
            pid, _, rel = path[7:].partition("/")
            full = lib.file_path(pid, rel)
            if not full:
                return self.reply(404, {"error": "ファイルがありません。"})
            # 取り込んだファイルは他人が作ったもの。開いても何も動かない形で渡す。
            return self.send_file(full, {"Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "private, max-age=3600"},
                                  None if full.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")) else "application/octet-stream")
        rel = importer.safe_rel(path) if path != "/" else "index.html"
        rel = rel or importer.safe_rel(path.lstrip("/"))
        full = os.path.realpath(os.path.join(WEB, *(rel or "x").split("/")))
        if full.startswith(os.path.realpath(WEB) + os.sep) and os.path.isfile(full):
            # CADや圧縮画像の読み込み部品は、動くときに自分の一部を組み立てる。画面には許さず、切り離した作業場でだけ許す。
            csp = WORKER_CSP if os.path.basename(full) in ("convert-worker.js", "basis-worker.js") else self.app.csp
            return self.send_file(full, {"Cache-Control": "no-cache", "Content-Security-Policy": csp})
        self.reply(404, {"error": "ありません。"})

    def length(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > limit:
            raise ImportProblem("大きすぎます。")
        return n

    def do_POST(self):
        self.guard(self.post)

    def post(self):
        path = urlsplit(self.path).path
        raw = self.rfile.read(self.length(MAX_JSON))
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            raise ImportProblem("送られた内容を読めませんでした。")
        if path == "/api/quit":
            self.reply(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        out = self.app.post(path[5:], body) if path.startswith("/api/") else None
        self.reply(200 if out is not None else 404, out if out is not None else {"error": "ありません。"})

    def do_PUT(self):
        self.guard(self.put)

    def put(self):
        u = urlsplit(self.path)
        parts = u.path.strip("/").split("/")
        if parts[:2] == ["api", "upload"] and len(parts) == 3:
            rel = parse_qs(u.query).get("path", [""])[0]
            return self.reply(200, self.app.upload(parts[2], rel, self.rfile, self.length(importer.MAX_BYTES)))
        if parts[:2] == ["api", "thumb"] and len(parts) == 3:
            data = self.rfile.read(self.length(MAX_THUMB))
            return self.reply(200, {"thumb": self.app.lib.set_thumb(parts[2], data)})
        if parts == ["api", "look"]:
            data = self.rfile.read(self.length(MAX_THUMB))
            with tempfile.TemporaryDirectory() as tmp:
                name = os.path.join(tmp, "look.png" if data[:4] == b"\x89PNG" else "look.jpg")
                with open(name, "wb") as f:
                    f.write(data)
                return self.reply(200, {"labels": macos.look(name) if data[:3] == b"\xff\xd8\xff" or data[:4] == b"\x89PNG" else None})
        self.close_connection = True
        self.reply(404, {"error": "ありません。"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        # 標準の動きは自分の名前をネットワークに問い合わせるので、Macでは起動が30秒以上遅れることがある。ここでは要らない。
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        # ブラウザーが先に接続を切るのは普通のことなので、騒がない。
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def make_server(library_path, port=0):
    handler = type("BoundHandler", (Handler,), {"app": App(library_path)})
    return Server(("127.0.0.1", port), handler)


def running(port):
    """同じアプリがもう動いていれば、その情報を返す。"""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:%d/api/ping" % port, timeout=2) as r:
            info = json.loads(r.read())
            return info if info.get("app") in ("figure-box", old_name.APP) else None
    except Exception:
        return None


def stop(why, a):
    """始められない理由を伝える。アプリの形で開いたときはターミナルがないので、Macの小窓でも出す。"""
    print(why, file=sys.stderr)
    if not a.no_open:
        macos.tell(str(why))
    return 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="figure-box", description="手元の3Dモデルを整理するアプリ")
    p.add_argument("--library", default=os.environ.get("FIGURE_BOX_LIBRARY") or os.environ.get(old_name.LIBRARY_ENV), help="ライブラリの場所(既定: %s)" % HOME)
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--no-open", action="store_true", help="画面を自動で開かない")
    a = p.parse_args(argv)
    others = [(port, running(port)) for port in range(a.port, a.port + 10)]
    try:
        old = {i.get("library") for _, i in others if i and i["app"] == old_name.APP}
        path, note = (a.library, "") if a.library else old_name.library(HOME, open_now=old)
    except RuntimeError as e:
        return stop(e, a)
    root = os.path.realpath(os.path.expanduser(path))
    for port, info in others:
        if info and info["app"] == "figure-box" and info.get("library") == root:
            print("もう動いているので、画面だけを開きます。")
            if not a.no_open:
                macos.open_window("http://127.0.0.1:%d/" % port)
            return 0
    server = None
    for port in range(a.port, a.port + 10):
        try:
            # 先に受付口を確保する。だめならライブラリには触らない。
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if server is None:
        return stop("使える受付口が見つかりません。--port で別の番号を指定してください。", a)
    try:
        Handler.app = App(root)
    except RuntimeError as e:
        server.server_close()
        return stop(e, a)
    if note:
        print(note, flush=True)
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    print("フィギュアボックス %s\n画面: %s\nライブラリ: %s\n終わるときは、画面の「終了」か、ここで Control + C を押してください。" % (__version__, url, root), flush=True)
    if not a.no_open:
        threading.Timer(0.5, macos.open_window, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    Handler.app.lib.close()
    return 0
