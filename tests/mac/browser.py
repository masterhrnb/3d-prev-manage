"""本物のSafariとChromeで、このアプリの画面だけを開いて最初から最後まで操作する。GitHubの試験用のMacで動かす。

    python3 -m tests.mac.browser safari     (または chrome)

結果の画像は tests/out/mac/ に入る。
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from tests import samples as S

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(HERE, "tests", "out", "mac")
WATCH = """if (!window.__bad) { window.__bad = [];
  addEventListener('error', e => __bad.push(String(e.message || e.target?.src || e.target?.href || 'error')), true);
  addEventListener('unhandledrejection', e => __bad.push('promise: ' + (e.reason?.message || e.reason)));
  document.addEventListener('securitypolicyviolation', e => __bad.push('CSP ' + e.violatedDirective + ' ' + e.blockedURI)); }"""
# 圧縮されたglTFの公開見本(three.js、版を固定)。リポジトリには入れず、試験のたびに取り寄せる。
PACKED = "https://raw.githubusercontent.com/mrdoob/three.js/4ce9a10145779c844d6c25c65c9c02a2e5fb81ea/examples/models/gltf/"
KEY = "element-6066-11e4-a52e-4f735466cecf"


class Browser:
    """WebDriver(ブラウザーを外から動かす、標準の決まり)の小さな使い手。"""

    def __init__(self, kind):
        self.kind, port = kind, 4555
        where = os.environ.get("CHROMEWEBDRIVER", "")
        tool = "/usr/bin/safaridriver" if kind == "safari" else os.path.join(where, "chromedriver") if where else shutil.which("chromedriver")
        self.p = subprocess.Popen([tool, "--port" if kind == "safari" else "--port=%d" % port] + ([str(port)] if kind == "safari" else []), stdout=subprocess.DEVNULL)
        self.url = "http://127.0.0.1:%d" % port
        always = {"browserName": kind}
        if kind == "chrome":
            always["goog:chromeOptions"] = {"args": ["--no-first-run", "--window-size=1280,860", "--lang=ja", "--enable-unsafe-swiftshader"]}
        end = time.time() + 30
        while True:
            try:
                got = self.call("POST", "/session", {"capabilities": {"alwaysMatch": always}})
                break
            except (OSError, RuntimeError) as e:
                if time.time() > end:
                    raise
                time.sleep(1)
        self.url += "/session/" + got["sessionId"]
        self.version = got["capabilities"].get("browserVersion", "?")
        self.call("POST", "/timeouts", {"script": 120000})
        try:
            self.call("POST", "/window/rect", {"x": 0, "y": 25, "width": 1280, "height": 860})
        except RuntimeError:
            pass

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode("utf-8"))["value"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(e.read().decode("utf-8", "replace")[:600])

    def go(self, url):
        self.collect()
        self.call("POST", "/url", {"url": url})
        self.run(WATCH)

    def collect(self):
        """画面で起きたエラーを、ページを移る前に集めておく。"""
        self.bad = getattr(self, "bad", []) + (self.run("return window.__bad?.splice(0) ?? []"))
        return self.bad

    def run(self, code, *args):
        return self.call("POST", "/execute/sync", {"script": code, "args": list(args)})

    def wait(self, code, *args):
        """終わるまで待つ処理(async)を、画面の中で動かす。"""
        got = self.call("POST", "/execute/async", {"script": "const done = arguments[arguments.length - 1]; (async (...args) => {" + code + "})(...arguments).then(v => done({ v }), e => done({ e: String(e?.message ?? e) }))", "args": list(args)})
        if got.get("e"):
            raise AssertionError(got["e"])
        return got.get("v")

    def until(self, code, what, limit=60, *args):
        end = time.time() + limit
        while time.time() < end:
            v = self.run("return (" + code + ")", *args)
            if v:
                return v
            time.sleep(0.2)
        raise AssertionError("待っても終わりませんでした: " + what)

    def find(self, css):
        self.until("document.querySelector(arguments[0])", css, 15, css)
        return self.call("POST", "/element", {"using": "css selector", "value": css})[KEY]

    def button(self, label, scope="document"):
        got = self.run("return [...%s.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent && b.textContent.trim().startsWith(arguments[0]))" % scope, label)
        if not got:
            raise AssertionError("ボタンが見つかりません: " + label)
        return got[KEY]

    def click(self, element):
        if self.kind == "safari":
            # 試験用のMacのSafariは、窓が前に出ていないとマウスの操作が届かないことがある。
            self.run("arguments[0].click()", {KEY: element})
        else:
            self.call("POST", "/element/%s/click" % element, {})

    def type(self, element, text):
        if self.kind == "safari":
            self.run("arguments[0].value = arguments[1]; for (const t of ['input', 'change']) arguments[0].dispatchEvent(new Event(t, { bubbles: true }))", {KEY: element}, text)
        else:
            self.call("POST", "/element/%s/value" % element, {"text": text})

    def shot(self, name):
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, "%s-%s.png" % (self.kind, name)), "wb") as f:
            f.write(base64.b64decode(self.call("GET", "/screenshot")))
        if os.environ.get("PICTURES"):
            # 見た目を記録からも確かめられるように、小さくして書き出す。
            small = "/tmp/small.jpg"
            subprocess.run(["/usr/bin/sips", "-Z", "1000", "-s", "format", "jpeg", "-s", "formatOptions", "55", f.name, "--out", small], stdout=subprocess.DEVNULL, timeout=60)
            with open(small, "rb") as s:
                print("PICTURE %s %s" % (os.path.basename(f.name), base64.b64encode(s.read()).decode()), flush=True)

    def close(self):
        try:
            self.call("DELETE", "", None)
        except (OSError, RuntimeError):
            pass
        self.p.kill()


def main(kind):
    tmp = os.path.realpath(tempfile.mkdtemp())
    files = os.path.join(tmp, "Downloads")
    for name, one in S.every_format().items():
        S.write(os.path.join(files, name), one)
    S.write(os.path.join(tmp, "locked"), {"locked.rar": S.rar5([("鍵の箱.stl", S.stl() + b"\0")], "ひみつ", hide=True)})
    server = subprocess.Popen([sys.executable, "-m", "app", "--no-open", "--port", "47920", "--library", os.path.join(tmp, "lib")], cwd=HERE, stdout=subprocess.PIPE)
    base = "http://127.0.0.1:47920/"
    b = None
    results, bad, draws, paints = [], [], True, {}

    def step(name, run):
        try:
            results.append((name, "ok", run() or ""))
            print("ok", name, flush=True)
        except Exception as e:  # 1つだめでも、残りを続けて調べる
            results.append((name, "NG", "%s: %s" % (type(e).__name__, str(e)[:400])))
            print(*results[-1], flush=True)
            try:
                b.shot("NG-" + name)
            except Exception:
                pass

    def take(path, count):
        b.click(b.button("取り込む"))
        b.type(b.find("dialog input[type=text]"), path)
        b.click(b.button("調べる", "document.querySelector('dialog')"))
        b.until("document.querySelector('dialog .list')", "一覧")
        b.shot("plan-%d" % count)

    def import_all():
        b.until("!document.querySelector('#empty').hidden", "最初の画面")
        b.shot("empty")
        take(files, 17)
        b.click(b.button("取り込む", "document.querySelector('dialog')"))
        b.until("/17件を取り込みました/.test(document.querySelector('dialog').textContent)", "取り込み")
        b.shot("done")
        b.click(b.button("保存して閉じる", "document.querySelector('dialog')"))

    def state():
        with urllib.request.urlopen(base + "api/state") as r:
            return json.loads(r.read().decode("utf-8"))["items"]

    def thumbs(count=17):
        if not draws:
            # 3D表示の使えない環境でも、理由が出て、モデルに失敗の印が付かないこと。
            b.until("/WebGL/.test(document.querySelector('#work').textContent)", "理由の表示")
            b.shot("no-3d")
            if any(i["stats"].get("failed") for i in state()):
                raise AssertionError("モデルのせいになっています")
            return "3D表示のない環境での案内"
        try:
            b.until("document.querySelectorAll('#shelf img').length === arguments[0] || (document.querySelectorAll('#shelf .blank').length && document.querySelector('#work').hidden)", "見本画像", 120, count)
            if b.run("return document.querySelectorAll('#shelf img').length") != count:
                raise AssertionError
        except AssertionError:
            raise AssertionError("画像 %d件 / %s / 作業: %s" % (b.run("return document.querySelectorAll('#shelf img').length"),
                sorted({"%s: %s" % (i["name"], i["stats"].get("failed", "結果なし")) for i in state() if not i["thumb"]}), b.run("return document.querySelector('#work').textContent")))
        b.until("document.querySelector('#work').hidden", "作業の終わり", 240)
        b.shot("shelf-%d" % count)

    def details(only=None, shots=("glb-box", "ply-points", "gltf")):
        names = [n for n in b.run("return [...document.querySelectorAll('#shelf .name')].map(x => x.textContent)") if only is None or n in only]
        wrong = []
        for n in names:
            card = b.run("return [...document.querySelectorAll('#shelf .card')].find(c => c.querySelector('.name').textContent === arguments[0]).querySelector('.open')", n)
            b.click(card[KEY])
            try:
                b.until("document.querySelector('#detail .tools')?.children.length > 3 || /できません/.test(document.querySelector('#detail .wait')?.textContent)", n, 30)
                note = b.run("return document.querySelector('#detail .wait').textContent")
                if note:
                    wrong.append(n + ": " + note)
                if n in shots:
                    time.sleep(0.5)
                    b.shot("detail-" + "".join(c for c in n if c.isalnum() or c == "-"))
            except AssertionError as e:
                wrong.append(str(e))
            b.click(b.button("← 棚に戻る"))
        if wrong:
            raise AssertionError(" / ".join(wrong))
        return "%d件" % len(names)

    def finish(count):
        b.click(b.button("取り込む", "document.querySelector('dialog')"))
        b.until("new RegExp('^' + arguments[0] + '件を取り込みました').test(document.querySelector('dialog h2')?.textContent)", "取り込み", 60, count)
        b.click(b.button("保存して閉じる", "document.querySelector('dialog')"))

    def more():
        kinds = S.more_formats()
        for name, one in kinds.items():
            S.write(os.path.join(tmp, "more", name), one)
        take(os.path.join(tmp, "more"), len(kinds))
        finish(len(kinds))
        thumbs(17 + len(kinds))
        bad = {i["name"]: i["stats"].get("triangles") for i in state() if i["name"][:-4] in kinds and not (i["stats"].get("splats") == 400 or i["stats"].get("triangles") in (12, 24) or i["ext"] in ("gcode", "bvh"))}
        if bad:
            raise AssertionError("形が違います: %s" % bad)
        return details(["step-box", "ifc-box", "blend-box", "splat-box", "bvh-box"], ("step-box", "splat-box"))

    shown = {}

    def packed():
        os.makedirs(os.path.join(tmp, "packed"))
        names = ["coffeemat", "facecap", "LittlestTokyo"]
        for n in names:
            with urllib.request.urlopen(PACKED + n + ".glb", timeout=60) as r, open(os.path.join(tmp, "packed", n + ".glb"), "wb") as f:
                shutil.copyfileobj(r, f)
        take(os.path.join(tmp, "packed"), len(names))
        finish(len(names))
        b.until("document.querySelectorAll('#shelf .blank').length === 0 && document.querySelector('#work').hidden", "見本画像", 180)
        print("画像認識", {i["name"]: i["stats"].get("seen") for i in state() if i["main"].endswith(tuple(n + ".glb" for n in names))}, flush=True)
        shown.update({n: i["name"] for i in state() for n in names if os.path.basename(i["main"]) == n + ".glb"})
        failed = {i["name"]: i["stats"] for i in state() if i["name"] in shown.values() and (i["stats"].get("failed") or not i["stats"].get("triangles") or not i["stats"].get("textures"))}
        if failed:
            raise AssertionError(str(failed)[:300])
        return details(list(shown.values()), list(shown.values()))

    def written():
        ids = {i["name"]: i["id"] for i in state()}
        ids["coffeemat"] = ids[shown["coffeemat"]]
        out = []
        for name, kind in (("coffeemat", "glb"), ("coffeemat", "usdz"), ("step-box", "stl"), ("gltf", "obj"), ("gltf", "ply"), ("blend-box", "usdz")):
            if name == "coffeemat" and not paints.get("image/png"):
                out.append("画像付きの書き出しは、この環境のSafariが画像を作れないので飛ばした")
                continue
            r = b.wait("""const { convertModel } = await import('/js/output.js'), THREE = await import('three');
                const item = (await (await fetch('/api/state')).json()).items.find(i => i.id === args[0]), renderer = new THREE.WebGLRenderer();
                try { const r = await convertModel(item, { kind: args[1], ratio: 0.5 }, renderer); return [r.triangles, r.data.byteLength ?? r.data.length]; } finally { renderer.dispose(); }""", ids[name], kind)
            if not r[0] or r[1] < 200:
                raise AssertionError("%s %s %s" % (name, kind, r))
            out.append("%s→%s %d面 %dバイト" % (name, kind, *r))
        return " / ".join(out)

    def compare():
        for n in ("gltf", "step-box"):
            # 後ろのほうのカードは、近くまで送ると出てくる
            b.until("[...document.querySelectorAll('#shelf .card .name')].some(x => x.textContent === arguments[0]) || (document.querySelector('#shelf').parentElement.scrollTo(0, 1e6), false)", n, 20, n)
            b.click(b.run("return [...document.querySelectorAll('#shelf .card')].find(c => c.querySelector('.name').textContent === arguments[0]).querySelector('.pick')", n)[KEY])
        b.click(b.button("並べて比べる"))
        b.until("document.querySelectorAll('dialog.compare .facts dt').length >= 8", "2つの表示")
        time.sleep(0.5)
        b.shot("compare")
        b.click(b.button("閉じる", "document.querySelector('dialog.compare')"))
        b.click(b.button("別の形式で書き出す"))
        b.shot("output")
        b.click(b.button("やめる", "document.querySelector('dialog')"))

    def shelves():
        """棚の入れ子、似た形、持ち出し。"""
        b.wait("const { post } = await import('/js/api.js'); const s = await (await fetch('/api/state')).json(); const a = await post('shelves/add', { name: 'ゲーム用' }), c = await post('shelves/add', { name: '背景', parent: a.id }); await post('items/update', { ids: s.items.slice(0, 5).map(i => i.id), add_shelves: [c.id] });")
        b.go(base)
        b.until("document.querySelector('#rail .fold[aria-expanded]')", "入れ子の棚")
        b.click(b.button("ゲーム用", "document.querySelector('#rail')"))
        b.until("document.querySelectorAll('#shelf .card').length === 5", "中の棚の分")
        b.shot("nested")
        b.click(b.button("すべて", "document.querySelector('#rail')"))
        if draws:
            b.click(b.button("形がほぼ同じ", "document.querySelector('#rail')"))
            b.until("document.querySelectorAll('#shelf .card').length >= 20", "同じ形")
            b.click(b.button("すべて", "document.querySelector('#rail')"))
        r = b.wait("const { post } = await import('/js/api.js'); const s = await (await fetch('/api/state')).json(); const r = await post('items/pack', { ids: s.items.map(i => i.id) }); const f = await fetch('/pack/' + r.file); return [r.count, (await f.blob()).size]")
        return "持ち出し %d件 %dバイト" % tuple(r)

    def locked():
        take(os.path.join(tmp, "locked"), 1)
        b.type(b.find("dialog .unlock input"), "ちがう")
        b.shot("password")
        b.click(b.button("取り込む", "document.querySelector('dialog')"))
        b.until("/確認してください/.test(document.querySelector('dialog').textContent)", "入れ直し")
        b.type(b.find("dialog .unlock input"), "ひみつ")
        b.click(b.button("もう一度開く", "document.querySelector('dialog')"))
        b.until("/1件を取り込みました/.test(document.querySelector('dialog').textContent)", "取り込み")
        b.click(b.button("保存して閉じる", "document.querySelector('dialog')"))
        return b.run("return CSS.supports('-webkit-text-security', 'disc')")

    def small():
        b.call("POST", "/window/rect", {"x": 0, "y": 25, "width": 760, "height": 700})
        time.sleep(0.5)
        b.click(b.button("絞り込み"))
        b.shot("small")
        b.click(b.button("絞り込み"))
        b.click(b.button("棚とタグ"))
        b.shot("small-rail")
        b.click(b.button("すべて", "document.querySelector('#rail')"))
        wide = b.run("return document.documentElement.scrollWidth - innerWidth")
        if wide > 1:
            raise AssertionError("横にはみ出しています: %d" % wide)

    try:
        server.stdout.readline(), server.stdout.readline()
        b = Browser(kind)
        b.go(base)
        draws = b.run("const g = document.createElement('canvas').getContext('webgl2'); return Boolean(g?.getShaderPrecisionFormat(g.VERTEX_SHADER, g.HIGH_FLOAT) && g.getParameter(g.VERSION))")
        print("3D表示:", draws, flush=True)
        paints = b.wait("""const out = {}; try { const c = document.createElement('canvas'); c.width = c.height = 64; const g = c.getContext('2d'); g.fillStyle = 'red'; g.fillRect(8, 8, 9, 9);
            for (const k of ['image/webp', 'image/png', 'image/jpeg']) { out[k] = await new Promise(r => c.toBlob(b => r(b && b.type + ' ' + b.size), k)); out['url ' + k] = c.toDataURL(k).slice(0, 30); }
            out.gl = Boolean(document.createElement('canvas').getContext('webgl2'));
            out.pixel = [...g.getImageData(10, 10, 1, 1).data].join();
            } catch (e) { out.error = String(e); }
            const { png } = await import('/js/picture.js'), own = await png({ width: 8, height: 8, data: new Uint8ClampedArray(256).fill(200) }), i = new Image(); i.src = URL.createObjectURL(own); await i.decode(); out.own = own.size + ' ' + i.naturalWidth; return out;""")
        print("画像作り:", paints, flush=True)
        step("import", import_all)
        step("thumbs", thumbs)
        if draws:
            for name, run in (("details", details), ("more", more), ("packed", packed), ("written", written), ("compare", compare)):
                step(name, run)
        for name, run in (("locked", locked), ("shelves", shelves), ("small", small)):
            step(name, run)
        bad = b.collect()
    finally:
        if b:
            b.close()
        server.kill()
        shutil.rmtree(tmp, True)
    print("%s %s" % (kind, b.version), flush=True)
    for r in results:
        print(*r)
    print("画面のエラー:", bad)
    failed = [r for r in results if r[1] == "NG"]
    if os.environ.get("GITHUB_ACTIONS"):
        for r in failed:
            print("::error title=%s %s::%s" % (kind, r[0], r[2].replace("\n", " ")))
        for x in bad[:8]:
            print("::error title=%s 画面のエラー::%s" % (kind, x))
        print("::notice title=%s %s::%s" % (kind, b.version, " ".join("%s=%s" % (r[0], r[1]) for r in results)))
    return 1 if failed or bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "safari"))
