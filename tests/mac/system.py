"""Macでしか確かめられない部分。GitHubの試験用のMacで動かす(手元で動かしても、作業場所の外は変えない)。

    python3 -m tests.mac.system
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

from app import convert, importer, macos, old_name, unlock, unpack
from app.library import Library
from tests import samples as S

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def wait_for(port, limit=30):
    end = time.time() + limit
    while time.time() < end:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port, timeout=2) as r:
                return json.loads(r.read().decode("utf-8"))
        except OSError:
            time.sleep(0.2)
    raise AssertionError("起動しませんでした")


def quit_app(port):
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/api/quit" % port, b"{}", {"X-Figure-Box": "1"}), timeout=5).read()


class TestMac(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_parts_of_the_system(self):
        lib = unpack.load()
        print("libarchive", lib.archive_version_number())
        self.assertEqual(unlock._Aes().run.__name__, "_apple")

    def test_where_from(self):
        path = os.path.join(self.tmp, "椅子.stl")
        S.write(self.tmp, {"椅子.stl": S.stl()})
        data = plistlib.dumps(["https://cdn.example.com/chair.stl?token=1", "https://example.com/chair"], fmt=plistlib.FMT_BINARY)
        subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.metadata:kMDItemWhereFroms", data.hex(), path], check=True, timeout=60)
        self.assertEqual(macos.where_from(path), ("https://example.com/chair", "https://cdn.example.com/chair.stl"))
        lib = Library(os.path.join(self.tmp, "lib"))
        self.addCleanup(lib.close)
        lib.add_unit(importer.plan(path)[0])
        self.assertEqual(lib.state()["items"][0]["source_url"], "https://example.com/chair")

    def test_copy(self):
        S.write(self.tmp, {"a.stl": S.stl()})
        a, b = os.path.join(self.tmp, "a.stl"), os.path.join(self.tmp, "箱 b.stl")
        self.assertEqual(subprocess.run(["/bin/cp", "-c", a, b]).returncode, 0, "容量を増やさない複製")
        os.remove(b)
        macos.copy_file(a, b)
        with open(b, "rb") as f:
            self.assertEqual(f.read(), S.stl())

    def test_scripts_for_the_picker(self):
        with open(os.path.join(HERE, "app", "macos.py"), encoding="utf-8") as f:
            text = re.search(r"script = '(.+?)' % what", f.read()).group(1)
        for what in ("choose folder", "choose file"):
            r = subprocess.run(["/usr/bin/osacompile", "-o", os.path.join(self.tmp, "x.scpt"), "-e", text % what], capture_output=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_look(self):
        # 写っているものを当てるところまでは求めず、答えが返ることだけを確かめる。
        S.write(self.tmp, {"a.png": S.png(256, 256)})
        got = macos.look(os.path.join(self.tmp, "a.png"))
        print("画像認識", got)
        self.assertIsInstance(got, list)

    def test_real_apps(self):
        """入っていれば、本物のBlenderとOpenSCADに形を作ってもらう。"""
        have = convert.available()
        if not any(have.values()):
            self.skipTest("BlenderもOpenSCADも入っていない")
        S.write(self.tmp, {"in/a.blend": S.made("box.blend"), "in/b.scad": S.scad()})
        lib = Library(os.path.join(self.tmp, "lib"))
        self.addCleanup(lib.close)
        for unit in importer.plan(os.path.join(self.tmp, "in")):
            lib.add_unit(unit)
        for item in lib.state()["items"]:
            if have[item["ext"]]:
                start, kind = time.time(), lib.convert(item["id"])
                size = os.path.getsize(os.path.join(lib.root, "converted", item["id"] + "." + kind))
                print(item["ext"], "->", kind, size, "バイト %.1f秒" % (time.time() - start))
                self.assertGreater(size, 300)

    def test_start_command(self):
        p = subprocess.Popen([os.path.join(HERE, "start.command"), "--no-open", "--port", "47911", "--library", os.path.join(self.tmp, "lib")], cwd="/")
        try:
            self.assertTrue(wait_for(47911)["mac"])
            quit_app(47911)
            self.assertEqual(p.wait(10), 0)
        finally:
            p.poll() is None and p.kill()

    @unittest.skipUnless(os.environ.get("CI"), "本番のライブラリを使うので、試験用のMacでだけ")
    def test_app_bundle(self):
        old = os.path.expanduser(old_name.LIBRARY)
        lib = Library(old)  # 前の名前の保存先が、中身ごと引き継がれること
        S.write(self.tmp, {"box.stl": S.stl()})
        lib.add_unit(importer.plan(os.path.join(self.tmp, "box.stl"))[0])
        lib.close()
        subprocess.run([os.path.join(HERE, "scripts", "make-app.sh")], check=True, timeout=60)
        app = os.path.join(HERE, "フィギュアボックス.app")
        subprocess.run(["/usr/bin/plutil", "-lint", os.path.join(app, "Contents", "Info.plist")], check=True, timeout=60)
        subprocess.run(["/usr/bin/open", app], check=True, timeout=60)
        state = wait_for(47830)
        self.assertEqual([i["name"] for i in state["items"]], ["box"])
        self.assertEqual(state["library"], os.path.realpath(os.path.expanduser("~/FigureBoxLibrary")))
        self.assertFalse(os.path.exists(old))
        quit_app(47830)


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("Macでだけ動きます。")
    unittest.main(verbosity=2)
