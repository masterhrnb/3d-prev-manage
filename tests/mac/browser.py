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
            always["goog:chromeOptions"] = {"args": ["--no-first-run", "--window-size=1280,860", "--lang=ja"]}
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
        self.call("POST", "/url", {"url": url})
        self.run(WATCH)

    def run(self, code, *args):
        return self.call("POST", "/execute/sync", {"script": code, "args": list(args)})

    def until(self, code, what, limit=60, *args):
        end = time.time() + limit
        while time.time() < end:
            v = self.run("return (" + code + ")", *args)
            if v:
                return v
            time.sleep(0.2)
        raise AssertionError("待っても終わりませんでした: " + what)

    def find(self, css):
        return self.call("POST", "/element", {"using": "css selector", "value": css})[KEY]

    def button(self, label, scope="document"):
        got = self.run("return [...%s.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent && b.textContent.trim().startsWith(arguments[0]))" % scope, label)
        if not got:
            raise AssertionError("ボタンが見つかりません: " + label)
        return got[KEY]

    def click(self, element):
        self.call("POST", "/element/%s/click" % element, {})

    def type(self, element, text):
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
    results, bad = [], []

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

    def thumbs():
        try:
            b.until("document.querySelectorAll('#shelf img').length === 17", "見本画像", 90)
        except AssertionError:
            with urllib.request.urlopen(base + "api/state") as r:
                items = json.loads(r.read().decode("utf-8"))["items"]
            raise AssertionError("画像 %d件 / %s / 作業: %s / WebGL: %s" % (b.run("return document.querySelectorAll('#shelf img').length"),
                sorted({i["stats"].get("failed", "結果なし") for i in items if not i["thumb"]}), b.run("return document.querySelector('#work').textContent"),
                b.run("const c = document.createElement('canvas').getContext('webgl2'); return c ? c.getParameter(c.VERSION) : 'なし'")))
        b.until("document.querySelector('#work').hidden", "作業の終わり")
        b.shot("shelf")
        return b.run("return [...document.querySelectorAll('#shelf .blank')].map(x => x.textContent).join()")

    def details():
        names = b.run("return [...document.querySelectorAll('#shelf .name')].map(x => x.textContent)")
        wrong = []
        for n in names:
            card = b.run("return [...document.querySelectorAll('#shelf .card')].find(c => c.querySelector('.name').textContent === arguments[0]).querySelector('.open')", n)
            b.click(card[KEY])
            try:
                b.until("document.querySelector('#detail .tools')?.children.length > 3 || /できません/.test(document.querySelector('#detail .wait')?.textContent)", n, 30)
                note = b.run("return document.querySelector('#detail .wait').textContent")
                if note:
                    wrong.append(n + ": " + note)
                if n in ("glb-box", "ply-points", "gltf-box"):
                    time.sleep(0.5)
                    b.shot("detail-" + n)
            except AssertionError as e:
                wrong.append(str(e))
            b.click(b.button("← 棚に戻る"))
        if wrong:
            raise AssertionError(" / ".join(wrong))
        return "%d件" % len(names)

    def password():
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
        wide = b.run("return document.documentElement.scrollWidth - innerWidth")
        if wide > 1:
            raise AssertionError("横にはみ出しています: %d" % wide)

    try:
        server.stdout.readline(), server.stdout.readline()
        b = Browser(kind)
        b.go(base)
        for name, run in (("import", import_all), ("thumbs", thumbs), ("details", details), ("password", password), ("small", small)):
            step(name, run)
        bad = b.run("return window.__bad ?? ['__badがない']")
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
