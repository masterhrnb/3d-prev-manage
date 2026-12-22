"""python3 -m unittest discover -s tests -t . で動く。追加の道具はいらない。"""
import hashlib
import http.client
import json
import os
import plistlib
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

from app import convert, importer, licenses, macos, old_name, pictures, polyhaven, unpack, volumes
from app.formats import PREVIEW, STORE_ONLY
from app.importer import ImportProblem
from app.library import Library
from app.server import make_server
from tests import samples as S

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def snapshot(root):
    """中身・更新日時まで含めた、フォルダの写し。"""
    out = {}
    for base, _, files in os.walk(root):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = (hashlib.sha256(fh.read()).hexdigest(), os.stat(p).st_mtime_ns, os.stat(p).st_mode)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(self.src)

    def lib(self, name="lib"):
        path = os.path.join(self.tmp, name)
        self.opened = getattr(self, "opened", {})
        if path in self.opened:
            self.opened[path].close()  # 同じライブラリは、同時に2つ開けない
        lib = self.opened[path] = Library(path)
        self.addCleanup(lib.close)
        return lib

    def put(self, files, under=""):
        root = os.path.join(self.src, under)
        S.write(root, files)
        return root

    def take(self, lib, path, mode="auto"):
        return [lib.add_unit(u) for u in importer.plan(path, mode)]


class TestFormats(unittest.TestCase):
    def test_same_as_screen(self):
        with open(os.path.join(HERE, "web/js/formats.js"), encoding="utf-8") as f:
            js = f.read()
        for name, want in (("PREVIEW", PREVIEW), ("STORE_ONLY", STORE_ONLY)):
            got = json.loads(re.search(r"export const %s = (\[.*?\]);" % name, js).group(1).replace("'", '"'))
            self.assertEqual(got, want)


class TestLicenses(unittest.TestCase):
    def test_detect(self):
        cases = {
            "CC-BY-4.0 (http://creativecommons.org/licenses/by/4.0/)": "cc-by",
            "License: (Creative Commons Zero, CC0)\nhttp://creativecommons.org/publicdomain/zero/1.0/": "cc0",
            "CC BY-NC-SA 4.0": "cc-by-nc-sa", "Creative Commons Attribution-NonCommercial 4.0": "cc-by-nc",
            "Creative Commons - Attribution - Share Alike": "cc-by-sa", "Creative Commons Attribution 4.0 International": "cc-by",
            "This work is licensed under CC0.": "cc0", "MIT License\n\nPermission is hereby granted": "mit",
            "https://creativecommons.org/licenses/by-nd/4.0/": "cc-by-nd",
            "All rights reserved.": "", "": "", "the accuracy by hand": "",
        }
        for text, want in cases.items():
            self.assertEqual(licenses.detect(text)[0], want, text)

    def test_two_licenses_are_not_guessed(self):
        self.assertEqual(licenses.detect("Models are CC0. Music is CC BY 4.0."), ("", ""))

    def test_sketchfab_text(self):
        got = licenses.read_info_text(S.SKETCHFAB_TEXT)
        self.assertEqual(got, {"title": "Wooden Crate", "source": "https://sketchfab.com/3d-models/wooden-crate-0123456789abcdef",
                               "author": "Sample Author", "license": "cc-by-nc", "license_detail": "CC BY-NC 4.0"})


class TestImport(Base):
    def test_originals_never_change(self):
        for files in S.every_format().values():
            self.put(files)
        self.put({"pack.zip": S.zipped({"a.glb": S.glb(image=False)})})
        before = snapshot(self.src)
        lib = self.lib()
        out = self.take(lib, self.src, "collection")
        ids = [a["id"] for r in out for a in r["added"]]
        self.assertGreaterEqual(len(ids), 17)
        lib.update(ids, {"set": {"rating": 3, "name": "変えた"}, "add_tags": ["x"]})
        lib.trash(ids, True)
        self.assertEqual(lib.purge(ids), len(ids))
        self.assertEqual(snapshot(self.src), before)
        self.assertEqual(os.listdir(lib.packages), [])
        self.assertEqual(os.listdir(lib.work), [])

    def test_downloads_like_folder(self):
        g, b = S.gltf(image_uri="textures/check.png")
        root = self.put({
            "chair.fbx": S.fbx(), "check.png": S.png(), "photo.png": S.png(rgb=(1, 2, 3)), "invoice.pdf": b"%PDF", "scene.gltf": g, "scene.bin": b,
            "textures/check.png": S.png(), "pack.zip": S.zipped({"Models/a.stl": S.stl()}), "work.zip": S.zipped({"memo.txt": "x"}),
            "lamp/lamp.obj": S.obj("lamp.mtl"), "lamp/lamp.mtl": S.mtl(), "lamp/textures/check.png": S.png(), "taxes/2026.xlsx": b"x"}, "Downloads")
        units = {u["title"]: u for u in importer.plan(root)}
        self.assertEqual(set(units), {"chair", "scene", "pack", "lamp"})
        self.assertEqual(units["chair"]["files"], ["chair.fbx", "check.png"])
        self.assertEqual(units["scene"]["files"], ["scene.bin", "scene.gltf", "textures/check.png"])
        self.assertNotIn("invoice.pdf", str(units))

    def test_model_folder_is_one_unit_with_license(self):
        g, b = S.gltf()
        root = self.put({"scene.gltf": g, "scene.bin": b, "textures/check.png": S.png(), "license.txt": S.SKETCHFAB_TEXT}, "wooden_crate")
        lib = self.lib()
        (r,) = self.take(lib, root)
        item = lib.state()["items"][0]
        self.assertEqual(len(r["added"]), 1)
        self.assertEqual((item["name"], item["author"], item["license"], item["license_from"]), ("Wooden Crate", "Sample Author", "cc-by-nc", "license.txt"))
        self.assertEqual(item["missing"], [])

    def test_glb_carries_its_own_info(self):
        root = self.put({"scene.glb": S.glb(extras={"title": "Lamp", "author": "Someone (https://sketchfab.com/x)", "license": "CC-BY-4.0 (http://creativecommons.org/licenses/by/4.0/)", "source": "https://sketchfab.com/3d-models/lamp"})})
        lib = self.lib()
        self.take(lib, os.path.join(root, "scene.glb"))
        i = lib.state()["items"][0]
        self.assertEqual((i["name"], i["author"], i["license"], i["source_url"]), ("Lamp", "Someone", "cc-by", "https://sketchfab.com/3d-models/lamp"))

    def test_generic_name_uses_folder(self):
        lib = self.lib()
        self.take(lib, self.put({"scene.glb": S.glb()}, "赤い椅子"), "single")
        self.assertEqual(lib.state()["items"][0]["name"], "赤い椅子")

    def test_same_model_in_three_formats(self):
        files = {"License.txt": "License: (Creative Commons Zero, CC0)\nhttp://creativecommons.org/publicdomain/zero/1.0/"}
        for n in ("chair", "table"):
            files.update({"Models/GLB format/%s.glb" % n: S.glb(copyright=n), "Models/FBX format/%s.fbx" % n: S.fbx(n + ".png"), "Models/OBJ format/%s.obj" % n: S.obj(n + ".mtl")})
        root = self.put({"kit.zip": S.zipped(files)})
        lib = self.lib()
        (r,) = self.take(lib, os.path.join(root, "kit.zip"))
        items = {i["name"]: i for i in lib.state()["items"]}
        self.assertEqual(set(items), {"chair", "table"})
        self.assertEqual(items["chair"]["ext"], "glb")
        self.assertEqual(len(items["chair"]["alts"]), 2)
        self.assertEqual(items["chair"]["license"], "cc0")

    def test_same_name_same_format_stays_separate(self):
        got = importer.group_models(["red/car.glb", "blue/car.glb", "blue/car.fbx"])
        self.assertEqual(got, [("blue/car.glb", ["blue/car.fbx"]), ("red/car.glb", [])])

    def test_duplicates(self):
        lib = self.lib()
        root = self.put({"a.stl": S.stl(), "b.stl": S.stl()})
        out = self.take(lib, root, "collection")
        self.assertEqual([len(r["added"]) for r in out], [1, 0])
        self.assertEqual(out[1]["same"][0]["existing"], "a")
        # 同じ形でも、画像が違えば別のものとして扱う
        for n, c in (("x", (1, 2, 3)), ("y", (9, 9, 9))):
            r = self.take(lib, self.put({"box.obj": S.obj(), "box.mtl": S.mtl(), "textures/check.png": S.png(rgb=c)}, n), "single")
            self.assertEqual(len(r[0]["added"]), 1)

    def test_missing_reference_is_reported(self):
        lib = self.lib()
        self.take(lib, os.path.join(self.put({"scene.gltf": S.gltf()[0]}), "scene.gltf"))
        self.assertEqual(lib.state()["items"][0]["missing"], ["scene.bin", "textures/check.png"])

    def test_nested_zip_and_japanese_names(self):
        inner = S.zipped({"椅子.obj": S.obj()})
        root = self.put({"outer.zip": S.zipped({"source/model.zip": inner, "__MACOSX/._x.obj": b"x", "setup.exe": b"MZ"})})
        lib = self.lib()
        (r,) = self.take(lib, os.path.join(root, "outer.zip"))
        i = lib.state()["items"][0]
        self.assertEqual((i["name"], i["main"]), ("椅子", "source/model/椅子.obj"))
        self.assertEqual(r["skipped"], 2)

    def test_cp932_zip_name(self):
        info = zipfile.ZipInfo("x")
        info.filename = "椅子.stl".encode("cp932").decode("cp437")
        info.flag_bits = 0
        self.assertEqual(importer._zip_name(info), "椅子.stl")

    def test_zip_cannot_escape(self):
        evil = S.zipped({"../../evil.stl": S.stl(), "/abs.stl": S.stl(), "C:/win.stl": S.stl(), "ok.stl": S.stl()})
        root = self.put({"evil.zip": evil})
        with zipfile.ZipFile(os.path.join(root, "evil.zip"), "a") as z:
            link = zipfile.ZipInfo("link.stl")
            link.external_attr = 0o120777 << 16
            z.writestr(link, "/etc/passwd")
        lib = self.lib()
        (r,) = self.take(lib, os.path.join(root, "evil.zip"))
        self.assertEqual((len(r["added"]), r["skipped"]), (1, 4))
        found = [os.path.join(b, f) for b, _, fs in os.walk(self.tmp) for f in fs if f.endswith(".stl")]
        self.assertEqual([os.path.basename(f) for f in found], ["ok.stl"])

    def test_zip_bomb_stops(self):
        root = self.put({"big.zip": S.zipped({"a.stl": b"\0" * 5000000})})
        lib = self.lib()
        with mock.patch.object(importer, "MAX_BYTES", 1000000), self.assertRaises(ImportProblem):
            self.take(lib, os.path.join(root, "big.zip"))
        self.assertEqual((lib.state()["items"], os.listdir(lib.work), os.listdir(lib.packages)), ([], [], []))

    def test_broken_and_unsupported(self):
        root = self.put({"bad.zip": b"not a zip", "note.docx": b"x", "empty/readme.txt": "x"})
        for name in ("bad.zip", "note.docx", "nothing"):
            with self.assertRaises(ImportProblem):
                importer.plan(os.path.join(root, name))
        self.assertEqual(importer.plan(os.path.join(root, "empty")), [])

    def test_links_are_not_followed(self):
        self.put({"secret/s.stl": S.stl()})
        root = self.put({"a.glb": S.glb()}, "pick")
        os.symlink(os.path.join(self.src, "secret"), os.path.join(root, "link"))
        os.symlink(os.path.join(self.src, "secret/s.stl"), os.path.join(root, "s.stl"))
        self.assertEqual([u["title"] for u in importer.plan(root, "collection")], ["a"])
        self.assertEqual(importer.plan(root, "single")[0]["files"], ["a.glb"])

    def test_where_from(self):
        urls = ["https://cdn.example.com/f.zip?token=SECRET", "https://example.com/models/chair?x=1#top"]
        raw = plistlib.dumps(urls, fmt=plistlib.FMT_BINARY).hex()
        run = lambda *a, **k: SimpleNamespace(returncode=0, stdout=raw.encode())
        self.assertEqual(macos.where_from("/x", run=run), ("https://example.com/models/chair", "https://cdn.example.com/f.zip"))
        bad = lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"zz")
        self.assertEqual(macos.where_from("/x", run=bad), ("", ""))

    def test_look(self):
        says = lambda text, code=0: lambda *a, **k: SimpleNamespace(returncode=code, stdout=text.encode())
        self.assertEqual(macos.look("/x", run=says('[["chair", 0.9], ["wood", 0.2]]')), [["chair", 0.9], ["wood", 0.2]])
        for bad in (says('"使えません"'), says("", 1), says("{")):
            self.assertIsNone(macos.look("/x", run=bad))


def has_libarchive():
    try:
        return bool(unpack.load())
    except unpack.Problem:
        return False


@unittest.skipUnless(has_libarchive(), "libarchive がない環境")
class TestRarAnd7z(Base):
    def one(self, name, data):
        """(ライブラリ, 結果) を返す。元のファイルが変わらないことも毎回確かめる。"""
        root = self.put({name: data})
        before = snapshot(self.src)
        lib = self.lib()
        try:
            return lib, self.take(lib, os.path.join(root, name))[0]
        finally:
            self.assertEqual(snapshot(self.src), before)
            self.assertEqual(os.listdir(lib.work), [])

    def refused(self, name, data, word):
        with self.assertRaises(ImportProblem) as e:
            self.one(name, data)
        self.assertIn(word, str(e.exception))

    def test_7z(self):
        lib, r = self.one("chair.7z", S.SEVENZIP)
        i = lib.state()["items"][0]
        self.assertEqual((i["name"], i["main"], i["license"], i["missing"], r["skipped"]), ("Wooden Crate", "椅子/椅子.obj", "cc-by-nc", [], 1))
        with open(lib.file_path(i["package_id"], "椅子/椅子.obj"), "rb") as f:
            self.assertEqual(f.read(), S.obj())

    def test_rar(self):
        lib, r = self.one("chair.RAR", S.rar5([("椅子/椅子.obj", S.obj()), ("椅子/box.mtl", S.mtl()), ("椅子/textures/check.png", S.png()), ("椅子/setup.exe", b"MZ")]))
        i = lib.state()["items"][0]
        self.assertEqual((i["name"], i["missing"], r["skipped"]), ("椅子", [], 1))

    def test_cannot_escape(self):
        lib, r = self.one("evil.rar", S.rar5([("../../evil.stl", S.stl()), ("/abs.stl", S.stl()), ("C:/win.stl", S.stl()), ("link.stl", ("link", "/etc/passwd")),
                                              ("dir", ("link", "/tmp")), ("same.stl", ("same", "../../../x.stl")), ("ok.stl", S.stl())]))
        found = [os.path.relpath(os.path.join(b, f), self.tmp) for b, _, fs in os.walk(self.tmp) for f in fs if f.endswith(".stl")]
        self.assertTrue(all(f.startswith("lib/packages/") for f in found), found)
        self.assertIn("ok", [i["name"] for i in lib.state()["items"]] + [s["name"] for s in r["same"]])
        self.assertFalse([p for b, ds, fs in os.walk(lib.packages) for p in ds + fs if os.path.islink(os.path.join(b, p))])
        self.assertFalse(os.path.exists("/abs.stl"))

    def test_same_content_entry_is_copied(self):
        lib, _ = self.one("a.rar", S.rar5([("a/box.obj", S.obj()), ("a/box.mtl", S.mtl("check.png")), ("a/check.png", S.png()), ("a/copy.png", ("same", "a/check.png"))]))
        with open(lib.file_path(lib.state()["items"][0]["package_id"], "a/copy.png"), "rb") as f:
            self.assertEqual(f.read(), S.png())

    def boxes(self, name, files, password=None):
        """同じ場所に置いたファイルのうち name を取り込み、箱のSTLがそのまま取り出せたかを確かめる。"""
        root = self.put(files, name.split(".")[0])
        before = snapshot(self.src)
        lib = Library(os.path.join(self.tmp, "lib-" + os.urandom(4).hex()))
        self.addCleanup(lib.close)
        try:
            units = importer.plan(os.path.join(root, name))
            self.assertEqual(len(units), 1)
            r = lib.add_unit(units[0], password=password)
            for x in r["added"]:
                item = next(i for i in lib.state()["items"] if i["id"] == x["id"])
                with open(lib.file_path(item["package_id"], item["main"]), "rb") as f:
                    self.assertEqual(f.read(), S.stl())
            self.assertTrue(r["added"])
            return units[0]
        finally:
            self.assertEqual(snapshot(self.src), before)
            self.assertEqual(os.listdir(lib.work), [])

    def test_password(self):
        one = [("箱.stl", S.stl())]
        ascii_one = [("box.stl", S.stl())]
        cases = {"old.zip": (S.ZIP_OLD_LOCK, "ひみつ", True), "aes.zip": (S.ZIP_AES_LOCK, "secret", True), "a.7z": (S.SEVENZIP_LOCKED, "secret", None),
                 "b.7z": (S.SEVENZIP_LOCKED_NAMES, "secret", None), "five.rar": (S.rar5(one, "ひみつ"), "ひみつ", True), "five-names.rar": (S.rar5(one, "ひみつ", hide=True), "ひみつ", False),
                 "three.rar": (S.rar3(ascii_one, "ひみつ"), "ひみつ", True), "three-names.rar": (S.rar3(ascii_one, "ひみつ", hide=True), "ひみつ", False)}
        for name, (data, password, seen) in cases.items():
            with self.subTest(name):
                unit = self.boxes(name, {name: data}, password)
                self.assertTrue(unit["locked"])
                if seen is not None:
                    self.assertEqual((unit["unknown"], unit["formats"]), (not seen, ["stl"] if seen else []))
                for bad, code in ((None, "locked"), ("ちがう", "wrong")):
                    with self.assertRaises(ImportProblem) as e:
                        self.boxes(name, {name: data}, bad)
                    self.assertEqual(e.exception.code, code)
                    self.assertNotIn(password, str(e.exception))

    def test_password_is_not_in_the_command(self):
        root, seen = self.put({"a.zip": S.ZIP_OLD_LOCK}), []
        real = importer.subprocess.run
        with mock.patch.object(importer.subprocess, "run", side_effect=lambda *a, **k: seen.append((a, k.get("env"))) or real(*a, **k)):
            lib = self.lib()
            lib.add_unit(importer.plan(os.path.join(root, "a.zip"))[0], password="ひみつ")
        self.assertTrue(seen)
        self.assertFalse("ひみつ" in repr(seen))  # 失敗しても、環境変数を画面に出さない
        lib.db.commit()
        for base, _, files in os.walk(os.path.join(self.tmp, "lib")):
            for f in files:
                with open(os.path.join(base, f), "rb") as fh:
                    self.assertFalse("ひみつ".encode() in fh.read(), f)

    def test_split(self):
        stl = [("box.stl", S.stl())]
        named = lambda parts, form: {form % (i + 1): p for i, p in enumerate(parts)}
        old = lambda parts: dict(zip(["x.rar"] + ["x.r%02d" % i for i in range(99)], parts))
        z = S.split_zip({"box.stl": S.stl(), "note.txt": b"x" * 500}, 70)
        cases = [
            ("x.part1.rar", named(S.rar5(stl, split=300), "x.part%d.rar"), None),
            ("x.part2.rar", named(S.rar5(stl, split=300), "x.part%d.rar"), None),  # 途中の部分を選んでもよい
            ("x.part01.rar", named(S.rar5(stl, "secret", split=300), "x.part%02d.rar"), "secret"),
            ("x.part1.rar", named(S.rar5(stl, "secret", hide=True, split=300), "x.part%d.rar"), "secret"),
            ("x.part1.rar", named(S.rar3(stl, split=300), "x.part%d.rar"), None),
            ("x.part1.rar", named(S.rar3(stl, "secret", split=304), "x.part%d.rar"), "secret"),
            ("x.rar", old(S.rar3(stl, split=300)), None),
            ("x.7z.001", named(S.cut(S.SEVENZIP_LOCKED_NAMES, 100), "x.7z.%03d"), "secret"),
            ("x.zip.001", named(S.cut(S.zipped({"box.stl": S.stl()}), 100), "x.zip.%03d"), None),
            ("x.zip.001", named(S.cut(S.ZIP_AES_LOCK, 100), "x.zip.%03d"), "secret"),
            ("x.rar.001", named(S.cut(S.rar5(stl), 300), "x.rar.%03d"), None),
            ("x.zip", dict(named(z[:-1], "x.z%02d"), **{"x.zip": z[-1]}), None),
        ]
        for i, (name, files, password) in enumerate(cases):
            with self.subTest("%d %s" % (i, name)):
                self.assertGreater(len(files), 1)
                shutil.rmtree(os.path.join(self.src, "x"), True)
                self.boxes(name, files, password)

    def test_missing_parts_are_named(self):
        five = {"y.part%d.rar" % (i + 1): p for i, p in enumerate(S.rar5([("box.stl", S.stl())], split=200))}
        z = S.split_zip({"box.stl": S.stl()}, 100)
        cases = [({k: v for k, v in five.items() if k != "y.part2.rar"}, "y.part1.rar", "y.part2.rar"),
                 ({k: v for k, v in five.items() if k != "y.part1.rar"}, "y.part2.rar", "y.part1.rar"),
                 ({k: five[k] for k in ("y.part1.rar", "y.part2.rar")}, "y.part1.rar", "y.part3.rar"),
                 ({"renamed.rar": five["y.part1.rar"]}, "renamed.rar", "足りません"),
                 ({"y.7z.001": S.SEVENZIP[:300]}, "y.7z.001", "y.7z.002"),
                 ({"y.7z.002": b"x"}, "y.7z.002", "y.7z.001"),
                 ({"y.zip.001": S.zipped({"box.stl": S.stl()})[:120]}, "y.zip.001", "y.zip.002"),
                 ({"y.zip": z[-1]}, "y.zip", "y.z01"),
                 ({"y.z01": z[0]}, "y.z01", "y.zip")]
        for files, pick, word in cases:
            with self.subTest(pick + " " + word):
                root = self.put(files, os.urandom(4).hex())
                with self.assertRaises(ImportProblem) as e:
                    importer.plan(os.path.join(root, pick))
                self.assertIn(word, str(e.exception))

    def test_sets(self):
        got = volumes.sets(["a.part1.rar", "a.part2.rar", "a.rar", "b.rar", "b.r00", "b.r01", "c.7z.001", "c.7z.003", "d.zip", "d.z01", "part2.rar", "x.stl", "B2.R00"])
        self.assertEqual([(s["scheme"], s["parts"], s["missing"]) for s in got], [
            ("part", ["a.part1.rar", "a.part2.rar"], []), ("single", ["a.rar"], []), ("old", ["b.rar", "b.r00", "b.r01"], []), ("old", ["B2.R00"], ["B2.rar"]),
            ("bytes", ["c.7z.001", "c.7z.003"], ["c.7z.002"]), ("z", ["d.z01", "d.zip"], []), ("single", ["part2.rar"], [])])

    def test_other_kinds(self):
        """TAR・LZH・unitypackage。"""
        files = {"Assets/箱/箱.stl": S.stl(), "Assets/箱/memo.exe": b"MZ", "Assets/../../out.stl": S.stl()}
        for name, data in {"a.tar.gz": S.tarred(files), "b.txz": S.tarred(files, "xz"), "c.tar": S.tarred(files, ""), "d.lzh": S.lzh(files), "e.unitypackage": S.unitypackage(files)}.items():
            with self.subTest(name):
                unit = self.boxes(name, {name: data})
                self.assertEqual((unit["title"], unit["formats"], unit["models"]), (name.split(".")[0], ["stl"], 2))
        lib, r = self.one("v.unitypackage", S.unitypackage(files))
        self.assertEqual(lib.state()["items"][0]["main"], "Assets/箱/箱.stl")
        self.refused("broken.unitypackage", b"\x1f\x8b" + b"0" * 50, "読めません")
        self.refused("broken.lzh", S.lzh({"a.stl": S.stl()})[:200], "")

    def test_other_tools(self):
        """標準の機能で開けないときだけ、入っている展開ソフトを使う。中身は同じ検査を通す。"""
        data = S.rar3([("sub/box.stl", S.stl()), ("setup.exe", b"MZ")])
        script = os.path.join(self.tmp, "7zz")
        with open(script, "w") as f:
            f.write("#!/bin/sh\nout=${6#-o}\nmkdir -p \"$out/sub\"\ncp %s/box.stl \"$out/sub/box.stl\"\nln -s /etc/passwd \"$out/l.stl\"\nprintf MZ > \"$out/setup.exe\"\n" % self.tmp)
        os.chmod(script, 0o755)
        root = self.put({"a.rar": data})
        dest, scratch = os.path.join(self.tmp, "d"), os.path.join(self.tmp, "s")
        job = {"parts": [os.path.join(root, "a.rar")], "kind": "rar", "scheme": "single", "dest": dest, "scratch": scratch, "password": None, "max_files": 10, "max_bytes": 1 << 20, "nested": False}

        def go(content, tools):
            for d in (dest, scratch):
                shutil.rmtree(d, True)
                os.makedirs(d)
            S.write(self.tmp, {"box.stl": content})
            with mock.patch.object(unpack, "tools", return_value=tools), mock.patch.object(unpack, "_extract", side_effect=volumes.Problem("x")):
                return unpack.extract(job)
        self.assertEqual((go(S.stl(), [(script, "7z")])["files"], os.listdir(dest)), (1, ["sub"]))
        with self.assertRaises(volumes.Problem):
            go(b"changed", [(script, "7z")])  # 検査値が合わない
        with self.assertRaises(volumes.Problem) as e:
            go(S.stl(), [])
        self.assertIn("brew install sevenzip", str(e.exception))

    def test_broken(self):
        good = S.rar5([("x.stl", S.stl())])
        at = good.index(S.stl()) + 100
        flipped = good[:at] + bytes([good[at] ^ 255]) + good[at + 1:]
        for name, data in {"a.rar": b"Rar!", "b.rar": flipped, "c.rar": good[:200], "d.7z": S.SEVENZIP[:-40], "e.7z": S.SEVENZIP[:60] + b"\0" * 8 + S.SEVENZIP[68:], "f.7z": b""}.items():
            with self.subTest(name), mock.patch.dict(os.environ, {"FIGURE_BOX_NO_TOOLS": "1"}):
                self.refused(name, data, "")

    def test_too_big_or_too_many(self):
        data = S.rar5([("a.stl", b"\0" * 3000000), ("b.stl", S.stl())])
        with mock.patch.object(importer, "MAX_BYTES", 1000000):
            self.refused("big.rar", data, "大きくなりすぎる")
        with mock.patch.object(importer, "MAX_FILES", 1):
            self.refused("many.rar", data, "多すぎます")

    def test_nested(self):
        inner = S.zipped({"deep/箱.stl": S.stl(), "x.7z": S.SEVENZIP})
        lib, r = self.one("outer.rar", S.rar5([("source/model.zip", inner)]))
        self.assertEqual({i["main"] for i in lib.state()["items"]}, {"source/model/deep/箱.stl", "source/model/x/椅子/椅子.obj"})
        # 内側も合わせて上限を数える
        with mock.patch.object(importer, "MAX_BYTES", len(inner) + 100):
            self.refused("outer2.rar", S.rar5([("source/model.zip", inner)]), "8GB")

    def test_folder_shows_what_cannot_be_opened(self):
        root = self.put({"ok.rar": S.rar5([("ok.stl", S.stl())]), "memo.rar": S.rar5([("memo.txt", b"x")]), "locked.7z": S.SEVENZIP_LOCKED_NAMES,
                         "big.part1.rar": S.rar5([("a.stl", S.stl())], split=300)[0], "bad.zip": b"x"}, "Downloads")
        units = {u["title"]: u for u in importer.plan(root)}
        self.assertEqual({t: (u["locked"], "problem" in u) for t, u in units.items()}, {"ok": (False, False), "locked": (True, False), "big": (False, True), "bad": (False, True)})
        self.assertIn("big.part2.rar", units["big"]["problem"])

    def test_stuck_or_crashed_helper(self):
        root = self.put({"a.rar": S.rar5([("a.stl", S.stl())])})
        for result in (importer.subprocess.TimeoutExpired("x", 1), None):
            fake = mock.Mock(side_effect=result, return_value=SimpleNamespace(stdout=b"", returncode=-11))
            with mock.patch.object(importer.subprocess, "run", fake), self.assertRaises(ImportProblem):
                importer.plan(os.path.join(root, "a.rar"))


class TestLibrary(Base):
    def one(self, **files):
        lib = self.lib()
        self.take(lib, self.put(files.get("files") or {"a.glb": S.glb()}, "one"), "single")
        return lib, lib.state()["items"][0]["id"]

    def test_tags(self):
        lib, i = self.one()
        lib.update([i], {"add_tags": ["家具", " 木 ", "家具", ""]})
        self.assertEqual(sorted(lib.state()["items"][0]["tags"]), ["家具", "木"])
        lib.rename_tag("木", "木製")
        lib.update([i], {"add_tags": ["Wood"]})
        lib.rename_tag("木製", "wood")  # もうあるタグへ変えると1つになる
        self.assertEqual(sorted(lib.state()["tags"]), ["Wood", "家具"])
        lib.rename_tag("Wood", "wood")
        self.assertIn("wood", lib.state()["tags"])
        lib.update([i], {"remove_tags": ["wood"]})
        lib.delete_tag("家具")
        self.assertEqual(lib.state()["tags"], [])

    def test_shelves_and_searches(self):
        lib, i = self.one()
        s = lib.add_shelf("ゲーム用")
        lib.update([i], {"add_shelves": [s]})
        self.assertEqual(lib.state()["items"][0]["shelves"], [s])
        with self.assertRaises(ImportProblem):
            lib.add_shelf("ゲーム用")
        lib.delete_shelf(s)
        self.assertEqual(lib.state()["items"][0]["shelves"], [])
        lib.save_search("軽い", {"maxTriangles": 100})
        lib.save_search("軽い", {"maxTriangles": 200})
        self.assertEqual([x["query"] for x in lib.state()["searches"]], [{"maxTriangles": 200}])

    def test_bad_values(self):
        lib, i = self.one()
        for change in ({"name": " "}, {"license": "nope"}, {"source_url": "javascript:alert(1)"}, {"id": "x"}, {"view": "x"}):
            with self.assertRaises(ImportProblem):
                lib.update([i], {"set": change})
        lib.update([i], {"set": {"rating": 99}})
        self.assertEqual(lib.state()["items"][0]["rating"], 5)
        with self.assertRaises(ImportProblem):
            lib.set_thumb(i, b"<svg onload=alert(1)>")

    def test_changing_license_clears_old_wording(self):
        lib = self.lib()
        self.take(lib, self.put({"a.glb": S.glb(), "license.txt": S.SKETCHFAB_TEXT}, "x"))
        i = lib.state()["items"][0]["id"]
        lib.update([i], {"set": {"license": "cc0"}})
        got = lib.state()["items"][0]
        self.assertEqual((got["license"], got["license_detail"], got["license_from"]), ("cc0", "", ""))

    def test_purge_needs_trash_and_keeps_siblings(self):
        lib = self.lib()
        self.take(lib, self.put({"a.obj": S.obj(), "b.stl": S.stl(), "box.mtl": S.mtl(), "textures/check.png": S.png()}, "kit"), "single")
        items = {i["name"]: i for i in lib.state()["items"]}
        self.assertEqual(lib.purge([items["a"]["id"]]), 0)
        lib.trash([items["a"]["id"]], True)
        self.assertEqual(lib.purge([items["a"]["id"]]), 1)
        base = os.path.join(lib.packages, items["b"]["package_id"])
        self.assertEqual(sorted(importer.walk(base)), ["b.stl", "box.mtl", "textures/check.png"])

    def test_file_lookup_by_name_stays_inside(self):
        lib = self.lib()
        self.take(lib, self.put({"x/box.fbx": S.fbx(), "x/maps/Check.png": S.png()}, "kit"), "single")
        p = lib.state()["items"][0]["package_id"]
        self.assertTrue(lib.file_path(p, "x/check.png").endswith("maps/Check.png"))
        for rel in ("../../library.sqlite3", "/etc/passwd", "x/nothing.png", ""):
            self.assertIsNone(lib.file_path(p, rel))
        self.assertIsNone(lib.file_path("..", "library.sqlite3"))

    def test_nested_shelves(self):
        lib = self.lib()
        self.take(lib, os.path.join(self.put({"a.stl": S.stl()}), "a.stl"))
        iid = lib.state()["items"][0]["id"]
        room = lib.add_shelf("部屋")
        chair = lib.add_shelf("いす", room)
        other = lib.add_shelf("いす")  # 場所が違えば同じ名前でもよい
        with self.assertRaises(ImportProblem):
            lib.add_shelf("いす", room)
        for bad in (chair, room):
            with self.assertRaises(ImportProblem):
                lib.change_shelf(room, parent=bad)
        lib.change_shelf(chair, auto_tags=["家具", " 木 製 ", ""])
        lib.update([iid], {"add_shelves": [chair, 999]})
        self.assertEqual((lib.state()["items"][0]["tags"], lib.state()["items"][0]["shelves"]), (["家具", "木 製"], [chair]))
        self.assertIn("部屋 > いす", lib.export_csv().decode("utf-8-sig"))
        lib.delete_shelf(room)  # 中の棚は1つ上へ。名前がぶつかれば番号を付ける
        self.assertEqual({(x["name"], x["parent"]) for x in lib.state()["shelves"]}, {("いす", 0), ("いす (2)", 0)})
        self.assertEqual(lib.state()["items"][0]["shelves"], [chair])
        lib.change_shelf(other, name="台")

    def test_upgrade_from_first_version(self):
        lib = self.lib()
        self.take(lib, os.path.join(self.put({"a.stl": S.stl()}), "a.stl"))
        iid, sid = lib.state()["items"][0]["id"], lib.add_shelf("ゲーム用")
        lib.update([iid], {"add_shelves": [sid], "add_tags": ["箱"]})
        lib.db.executescript("PRAGMA foreign_keys=OFF; CREATE TABLE s(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE); INSERT INTO s SELECT id, name FROM shelves;"
                             "DROP TABLE shelves; ALTER TABLE s RENAME TO shelves; PRAGMA user_version=1;")
        lib = self.lib()
        st = lib.state()
        self.assertEqual((st["shelves"], st["items"][0]["shelves"], st["items"][0]["tags"]), ([{"id": sid, "name": "ゲーム用", "parent": 0, "auto_tags": []}], [sid], ["箱"]))
        self.assertEqual(lib.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        lib.delete_shelf(sid)
        self.assertEqual(lib.state()["items"][0]["shelves"], [])

    def test_one_app_at_a_time(self):
        lib = self.lib()
        with self.assertRaisesRegex(RuntimeError, "もう開いている"):
            Library(lib.root)
        lib.close()
        self.assertFalse(os.path.exists(lib.flag))
        for age, ok in ((10, False), (1000, True)):  # 別のMacが使っている / 使い終わりの札が残っただけ
            with open(lib.flag, "w") as f:
                json.dump({"mac": "ほかのMac", "id": "x", "time": time.time() - age}, f)
            if ok:
                Library(lib.root).close()
            else:
                with self.assertRaisesRegex(RuntimeError, "ほかのMac"):
                    Library(lib.root)

    def test_carry_to_another_library(self):
        a = self.lib()
        g, b = S.gltf()
        self.take(a, self.put({"箱/scene.gltf": g, "箱/scene.bin": b, "箱/textures/check.png": S.png(), "箱/x.stl": S.stl()}, "x/箱/..") + "/箱", "single")
        items = a.state()["items"]
        sid = a.add_shelf("中", a.add_shelf("外"))
        a.update([i["id"] for i in items], {"add_tags": ["木", "=式"], "add_shelves": [sid], "set": {"rating": 4, "note": "メモ", "license": "cc0", "view": {"up": "z"}}})
        a.set_thumb(items[0]["id"], S.png())
        out = os.path.join(self.src, "持ち出し.zip")
        self.assertEqual(a.pack([i["id"] for i in items], out), 2)
        units = importer.plan(out)
        self.assertEqual((units[0]["kind"], units[0]["models"]), ("bundle", 2))
        c = self.lib("other")
        c.add_bundle(out)
        want, got = a.state(), c.state()
        look = lambda st: sorted((i["name"], i["main"], i["tags"], i["rating"], i["note"], i["license"], i["view"], bool(i["thumb"]), i["digest"], i["missing"]) for i in st["items"])
        self.assertEqual(look(got), look(want))
        self.assertEqual([names for names in c.shelf_paths().values()], [["外"], ["外", "中"]])
        c.update([got["items"][0]["id"]], {"set": {"note": "こちらのメモ"}})
        c.add_bundle(out)  # 2回目は増えず、書いたものも変わらない
        self.assertEqual(len(c.state()["items"]), 2)
        self.assertIn("こちらのメモ", [i["note"] for i in c.state()["items"]])
        # 他人が作った持ち出しファイルでも、外へは書かない。変な値は使わない。
        evil = {"app": "figure-box", "packages": {"0" * 16: {"title": "x", "items": [{"main": "a.stl", "ext": "stl", "name": "", "rating": 99, "license": "nope", "source_url": "javascript:1", "shelves": [["", "x"]]}]}, "../../etc": {"items": []}}}
        bad = os.path.join(self.src, "evil.zip")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("figure-box.json", json.dumps(evil))
            z.writestr("packages/%s/a.stl" % ("0" * 16), S.stl() + b"\0")
            z.writestr("../../out.stl", S.stl())
        c.add_bundle(bad)
        i = next(x for x in c.state()["items"] if x["main"] == "a.stl")
        self.assertEqual((i["rating"], i["license"], i["source_url"], i["name"]), (5, "", "", "a"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out.stl")))
        self.assertEqual(os.listdir(c.work), [])

    def test_pictures_inside(self):
        """中身を表示できない形式でも、入っている見本画像は出す。"""
        photo = S.png(64, 64)
        lib = self.lib()
        root = self.put({"家.skp": b"\xff\xfeSketchUp" + S.png(8, 8) + b"xx" + photo + b"tail", "机.f3d": S.zipped({"a/Previews/x.png": photo, "b.bin": b"1"}), "無.c4d": b"nothing here"})
        self.take(lib, root)
        got = {i["name"]: bool(i["thumb"]) for i in lib.state()["items"]}
        self.assertEqual(got, {"家": True, "机": True, "無": False})
        with open(os.path.join(lib.thumbs, next(i["id"] for i in lib.state()["items"] if i["name"] == "家")), "rb") as f:
            self.assertEqual(f.read(), photo)
        rows = b"".join(bytes((x, y, 200)) for y in range(64) for x in range(64))
        head = struct.pack("<IiiHHIIiiII", 40, 64, 64, 1, 24, 0, len(rows), 0, 0, 0, 0)
        self.assertEqual(pictures.size_of(pictures.dib(head + rows)), (64, 64))
        self.assertIsNone(pictures.dib(head + rows[:100]))

    def test_convert_with_installed_app(self):
        lib = self.lib()
        self.take(lib, self.put({"設計.scad": b"cube(1);"}))
        iid = lib.state()["items"][0]["id"]
        with mock.patch.object(convert, "tool", return_value=None):
            self.assertFalse(convert.available()["scad"])
            with self.assertRaisesRegex(ImportProblem, "入っていません"):
                lib.convert(iid)
        fake = os.path.join(self.tmp, "fake")
        for script, ok in (("#!/bin/sh\necho 0 > \"$2\"\n", True), ("#!/bin/sh\necho こわれた >&2\nexit 1\n", False)):
            with open(fake, "w") as f:
                f.write(script)
            os.chmod(fake, 0o755)
            with mock.patch.object(convert, "tool", return_value=fake):
                if ok:
                    self.assertEqual(lib.convert(iid), "stl")
                else:
                    with self.assertRaisesRegex(ImportProblem, "こわれた"):
                        lib.convert(iid)
        self.assertEqual(lib.state()["items"][0]["converted"], "stl")
        lib.trash([iid], True)
        lib.purge([iid])
        self.assertEqual(os.listdir(lib.converted), [])

    def test_csv(self):
        lib, i = self.one()
        lib.update([i], {"set": {"name": "=1+1", "note": "改行\nあり,カンマ"}, "add_tags": ["木"]})
        data = lib.export_csv()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("'=1+1", data.decode("utf-8-sig"))

    def test_reopen_and_backup(self):
        lib, i = self.one()
        lib.update([i], {"add_tags": ["残る"]})
        path = lib.backup()
        self.assertEqual(sqlite3.connect(path).execute("SELECT count(*) FROM items").fetchone()[0], 1)
        for d in range(10, 20):
            shutil.copy(path, os.path.join(lib.backups, "library-2020-01-%d.sqlite3" % d))
        lib.backup()
        self.assertEqual(len(os.listdir(lib.backups)), 7)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.lib().state()["items"][0]["tags"], ["残る"])


class TestOldName(Base):
    """名前を変える前の保存先と、持ち出したファイルを引き継ぐ。"""

    def make(self, name):
        path = os.path.join(self.tmp, name)
        lib = Library(path)
        root = self.put({"box.stl": S.stl()})
        lib.add_unit(importer.plan(os.path.join(root, "box.stl"))[0])
        lib.update([i["id"] for i in lib.state()["items"]], {"add_tags": ["木"]})
        return path, lib

    def names(self, path):
        lib = Library(path)
        try:
            return [(i["name"], i["tags"]) for i in lib.state()["items"] if os.path.isfile(lib.file_path(i["package_id"], i["main"]))]
        finally:
            lib.close()

    def test_moves_with_everything_inside(self):
        old, lib = self.make("old")
        lib.close()
        new = os.path.join(self.tmp, "new")
        os.mkdir(new)
        path, note = old_name.library(new, old)
        self.assertEqual(path, new)
        self.assertIn(new, note)
        self.assertFalse(os.path.exists(old))
        self.assertEqual(self.names(new), [("box", ["木"])])
        self.assertEqual(old_name.library(new, old), (new, ""))

    def test_waits_while_the_old_app_is_open(self):
        old, lib = self.make("old")
        new = os.path.join(self.tmp, "new")
        with self.assertRaises(RuntimeError):
            old_name.library(new, old)
        lib.close()
        with self.assertRaises(RuntimeError):
            old_name.library(new, old, open_now={os.path.realpath(old)})
        self.assertTrue(old_name.has_library(old))
        self.assertFalse(os.path.exists(new))

    def test_never_mixes_two_libraries(self):
        (old, a), (new, b) = self.make("old"), self.make("new")
        a.close(), b.close()
        path, note = old_name.library(new, old)
        self.assertEqual(path, new)
        self.assertIn(old, note)
        self.assertTrue(old_name.has_library(old))

    def test_stays_when_it_cannot_move(self):
        old, lib = self.make("old")
        lib.close()
        new = os.path.join(self.tmp, "new")
        S.write(new, {"memo.txt": b"x"})  # 別の用途で使われている同じ名前のフォルダ
        self.assertEqual(old_name.library(new, old), (old, ""))
        self.assertEqual(self.names(old), [("box", ["木"])])

    def test_nothing_old(self):
        self.assertEqual(old_name.library(os.path.join(self.tmp, "n"), os.path.join(self.tmp, "o")), (os.path.join(self.tmp, "n"), ""))

    def test_old_bundle(self):
        path, lib = self.make("one")
        now, before = os.path.join(self.tmp, "now.zip"), os.path.join(self.tmp, "before.zip")
        lib.pack([i["id"] for i in lib.state()["items"]], now)
        lib.close()
        with zipfile.ZipFile(now) as a, zipfile.ZipFile(before, "w") as b:
            for n in a.namelist():
                b.writestr(old_name.BUNDLE if n == importer.BUNDLE else n, a.read(n))
        two = Library(os.path.join(self.tmp, "two"))
        self.assertEqual(importer.plan(before)[0]["kind"], "bundle")
        two.add_bundle(before)
        two.close()
        self.assertEqual(self.names(two.root), [("box", ["木"])])

    def test_start_from_home(self):
        old, lib = self.make("KatachiLibrary")
        lib.close()
        env = {k: v for k, v in os.environ.items() if not k.endswith("_LIBRARY")}
        p = subprocess.Popen([sys.executable, "-m", "app", "--no-open", "--port", "48710"], cwd=HERE, env=dict(env, HOME=self.tmp, PYTHONUTF8="1"), stdout=subprocess.PIPE)
        try:
            out = [p.stdout.readline().decode("utf-8") for _ in range(4)]
        finally:
            p.terminate()
            p.communicate()
        self.assertIn("新しい名前に変えました", out[0])
        self.assertIn("FigureBoxLibrary", out[3])
        self.assertEqual(self.names(os.path.join(self.tmp, "FigureBoxLibrary")), [("box", ["木"])])


class TestServer(Base):
    def setUp(self):
        super().setUp()
        self.server = make_server(os.path.join(self.tmp, "lib"))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, headers=None, own=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"X-Figure-Box": "1"} if own else {}
        h.update(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        c.request(method, path, body, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if "json" in (r.getheader("Content-Type") or "") else data), dict(r.getheaders())

    def test_only_local_page_can_use_it(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.call("GET", "/api/state")[0], 200)
        self.assertEqual(self.call("GET", "/api/state", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/state", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/state", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.call("POST", "/api/shelves/add", {"name": "x"}, own=False)[0], 403)

    def test_static(self):
        s, html, h = self.call("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn("sha256-", h["Content-Security-Policy"])
        self.assertNotIn("unsafe-eval'", h["Content-Security-Policy"].replace("wasm-unsafe-eval'", ""))
        self.assertEqual(self.call("GET", "/js/main.js")[2]["Content-Type"], "text/javascript; charset=utf-8")
        self.assertEqual(self.call("GET", "/vendor/three/jsm/libs/draco/gltf/draco_decoder.wasm")[2]["Content-Type"], "application/wasm")
        for p in ("/../app/server.py", "/%2e%2e/app/server.py", "/..%2fapp/server.py", "/js", "/nothing"):
            self.assertEqual(self.call("GET", p)[0], 404, p)

    def test_plan_and_commit(self):
        self.put({"a.stl": S.stl(), "b/b.glb": S.glb()})
        s, plan, _ = self.call("POST", "/api/import/plan", {"path": self.src})
        self.assertEqual((s, len(plan["units"])), (200, 2))
        s, out, _ = self.call("POST", "/api/import/commit", {"plan": plan["plan"], "pick": [1]})
        self.assertEqual([a["name"] for a in out["results"][0]["added"]], ["b"])
        s, err, _ = self.call("POST", "/api/import/plan", {"path": os.path.join(self.tmp, "lib")})
        self.assertEqual(s, 400)

    def test_upload(self):
        s, r, _ = self.call("POST", "/api/import/begin", {})
        g, b = S.gltf()
        from urllib.parse import quote
        for name, data in {"木箱/scene.gltf": g, "木箱/scene.bin": b, "木箱/textures/check.png": S.png()}.items():
            self.assertEqual(self.call("PUT", "/api/upload/%s?path=%s" % (r["session"], quote(name)), data)[0], 200)
        self.assertEqual(self.call("PUT", "/api/upload/%s?path=../../x.stl" % r["session"], b"x")[0], 400)
        s, out, _ = self.call("POST", "/api/import/finish", {"session": r["session"]})
        self.assertEqual([a["name"] for a in out["results"][0]["added"]], ["木箱"])
        item = self.call("GET", "/api/state")[1]["items"][0]
        self.assertEqual(item["missing"], [])
        s, data, h = self.call("GET", "/files/%s/scene.bin" % item["package_id"])
        self.assertEqual((s, data), (200, b))
        self.assertIn("sandbox", h["Content-Security-Policy"])
        self.assertEqual(self.call("PUT", "/api/thumb/" + item["id"], S.png())[0], 200)
        self.assertEqual(self.call("GET", "/thumb/" + item["id"])[2]["Content-Type"], "image/png")

    def test_errors_are_explained(self):
        self.assertEqual(self.call("POST", "/api/import/finish", {"session": "x"})[0], 400)
        self.assertEqual(self.call("POST", "/api/nope", {})[0], 404)
        self.assertEqual(self.call("POST", "/api/items/update", b"[1]")[0], 400)
        with mock.patch.object(importer, "plan", side_effect=PermissionError(1, "x")):
            s, r, _ = self.call("POST", "/api/import/plan", {"path": "/x"})
        self.assertIn("プライバシー", r["error"])


class FakePolyHaven(BaseHTTPRequestHandler):
    """仕様書(swagger.yml)の形に合わせた、手元だけの偽物。本物にはつながない。"""
    agents = []
    broken = False

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.agents.append(self.headers.get("User-Agent"))
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        g, b = S.gltf(bin_uri="Chair_01.bin", image_uri="textures/Chair_01_diff_1k.png")
        files = {"/dl/Chair_01_1k.gltf": g, "/dl/Chair_01.bin": b, "/dl/d.png": S.png()}
        ref = lambda p: {"url": base + p, "md5": hashlib.md5(files[p]).hexdigest() if not self.broken else "0" * 32, "size": len(files[p])}
        if self.path == "/assets?type=models":
            out = {"Chair_01": {"name": "Chair 01", "authors": {"Some One": "All"}, "tags": ["wood", "seat"], "category": "Furniture/Seating", "download_count": 5, "thumbnail_url": "https://cdn.polyhaven.com/asset_img/thumbs/Chair_01.png?width=256"},
                   "Lamp_01": {"name": "Lamp 01", "authors": {}, "tags": ["light"], "category": "Lighting", "download_count": 9, "thumbnail_url": "https://evil.example/x.png"}}
        elif self.path == "/files/Chair_01":
            one = {"gltf": dict(ref("/dl/Chair_01_1k.gltf"), include={"Chair_01.bin": ref("/dl/Chair_01.bin"), "textures/Chair_01_diff_1k.png": ref("/dl/d.png")})}
            out = {"gltf": {"8k": one, "1k": one}, "blend": {}}
        elif self.path in files:
            out = files[self.path]
        else:
            self.send_error(404)
            return
        data = out if isinstance(out, bytes) else json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class TestPolyHaven(TestServer):
    def setUp(self):
        super().setUp()
        self.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakePolyHaven)
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)
        polyhaven._cache.clear()
        FakePolyHaven.agents.clear()
        FakePolyHaven.broken = False
        p = mock.patch.object(polyhaven, "API", "http://127.0.0.1:%d" % self.fake.server_address[1])
        p.start()
        self.addCleanup(p.stop)

    def test_nothing_is_sent_until_agreed(self):
        for method, path in (("GET", "/api/polyhaven/search?q=chair"), ("GET", "/api/polyhaven/options?id=Chair_01"), ("POST", "/api/polyhaven/import")):
            self.assertEqual(self.call(method, path, {} if method == "POST" else None)[0], 400)
        self.assertEqual(FakePolyHaven.agents, [])

    def test_search_and_import(self):
        self.call("POST", "/api/polyhaven/enable", {"on": True})
        s, r, _ = self.call("GET", "/api/polyhaven/search?q=wood%20chair")
        self.assertEqual([a["id"] for a in r["assets"]], ["Chair_01"])
        self.assertEqual([a["thumb"] for a in self.call("GET", "/api/polyhaven/search?q=")[1]["assets"]][0], "")
        s, opts, _ = self.call("GET", "/api/polyhaven/options?id=Chair_01")
        self.assertEqual([o["res"] for o in opts], ["1k", "8k"])
        s, out, _ = self.call("POST", "/api/polyhaven/import", {"id": "Chair_01", "res": "1k"})
        self.assertEqual(len(out["results"][0]["added"]), 1, out)
        i = self.call("GET", "/api/state")[1]["items"][0]
        self.assertEqual((i["name"], i["author"], i["license"], i["source_url"], i["tags"], i["missing"]),
                         ("Chair 01", "Some One", "cc0", "https://polyhaven.com/a/Chair_01", ["Poly Haven"], []))
        self.assertTrue(all(a.startswith("FigureBox/") for a in FakePolyHaven.agents))

    def test_broken_download_is_refused(self):
        self.call("POST", "/api/polyhaven/enable", {"on": True})
        FakePolyHaven.broken = True
        s, r, _ = self.call("POST", "/api/polyhaven/import", {"id": "Chair_01", "res": "1k"})
        self.assertEqual(s, 400)
        self.assertEqual(self.call("GET", "/api/state")[1]["items"], [])

    def test_other_hosts_are_refused(self):
        for url in ("https://evil.example/x", "https://polyhaven.com.evil.example/x", "file:///etc/passwd", "http://dl.polyhaven.org/x"):
            with self.assertRaises(ImportProblem):
                polyhaven._open(url)


if __name__ == "__main__":
    unittest.main()
