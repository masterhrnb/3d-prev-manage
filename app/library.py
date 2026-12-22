"""ライブラリ本体。フォルダ1つに、コピーしたモデル・サムネイル・データベースを置く。"""
import csv
import datetime
import fcntl
import glob
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import uuid
import zipfile

from . import convert, importer, licenses, old_name, pictures
from .formats import PREVIEW
from .importer import BUNDLE, ImportProblem

SCHEMA = """
CREATE TABLE IF NOT EXISTS packages(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, origin TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS items(
  id TEXT PRIMARY KEY, package_id TEXT NOT NULL REFERENCES packages(id),
  name TEXT NOT NULL, main TEXT NOT NULL, alts TEXT NOT NULL DEFAULT '[]', ext TEXT NOT NULL,
  size INTEGER NOT NULL, digest TEXT NOT NULL, missing TEXT NOT NULL DEFAULT '[]',
  rating INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',
  license TEXT NOT NULL DEFAULT '', license_detail TEXT NOT NULL DEFAULT '', license_from TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL, trashed_at REAL, stats TEXT NOT NULL DEFAULT '{}', view TEXT NOT NULL DEFAULT '{}',
  thumb REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS items_digest ON items(digest);
CREATE TABLE IF NOT EXISTS tags(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS item_tags(
  item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY(item_id, tag_id));
CREATE TABLE IF NOT EXISTS shelves(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, parent INTEGER NOT NULL DEFAULT 0, auto_tags TEXT NOT NULL DEFAULT '[]', UNIQUE(parent, name));
CREATE TABLE IF NOT EXISTS shelf_items(
  item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  shelf_id INTEGER NOT NULL REFERENCES shelves(id) ON DELETE CASCADE, PRIMARY KEY(item_id, shelf_id));
CREATE TABLE IF NOT EXISTS searches(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, query TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
SCHEMA_VERSION = 2
# 版1の棚は1段だけだった。中に棚を置けるように、表を作り替える。
UPGRADE_2 = """
CREATE TABLE shelves_new(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, parent INTEGER NOT NULL DEFAULT 0, auto_tags TEXT NOT NULL DEFAULT '[]', UNIQUE(parent, name));
INSERT INTO shelves_new(id, name) SELECT id, name FROM shelves;
DROP TABLE shelves;
ALTER TABLE shelves_new RENAME TO shelves;
"""
TEXT_FIELDS = {"name": 300, "note": 20000, "source_url": 2000, "author": 300, "license": 40, "license_detail": 300}


def new_id():
    return uuid.uuid4().hex[:16]


class Library:
    def __init__(self, root):
        self.root = os.path.realpath(os.path.expanduser(root))
        self.packages = os.path.join(self.root, "packages")
        self.thumbs = os.path.join(self.root, "thumbs")
        self.work = os.path.join(self.root, "work")
        self.backups = os.path.join(self.root, "backups")
        self.converted = os.path.join(self.root, "converted")
        for d in (self.packages, self.thumbs, self.backups, self.converted):
            os.makedirs(d, exist_ok=True)
        self._claim()
        # work は途中で止まった取り込みの残りだけなので、起動時に空にする。
        shutil.rmtree(self.work, ignore_errors=True)
        os.makedirs(self.work, exist_ok=True)
        self.lock = threading.RLock()
        self.import_lock = threading.Lock()
        self.db = sqlite3.connect(os.path.join(self.root, "library.sqlite3"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._release()
            raise RuntimeError("このライブラリは、もっと新しい版のアプリで作られています。アプリを更新してください。")
        if version == 1:
            self.backup()  # 作り替える前の控え
            self.db.executescript("PRAGMA foreign_keys=OFF; BEGIN;" + UPGRADE_2 + "PRAGMA user_version=2; COMMIT;")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)
        self.db.commit()
        self.backup()

    def close(self):
        with self.lock:
            self.db.close()
        self._release()

    # ---------- 同時に使わないための札 ----------

    def _claim(self):
        """同じライブラリを2つのアプリが同時に書き換えると壊れるので、使っているあいだは札を立てる。

        同じMacの中はファイルの錠で確かめる。共有フォルダやiCloud Driveに置いたときのために、
        ほかのMacには「どのMacがいつまで使っていたか」を書いて知らせる。
        """
        self.flag = os.path.join(self.root, "in-use.json")
        self._lock_file = open(os.path.join(self.root, ".lock"), "a")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._lock_file.close()
            raise RuntimeError("このライブラリは、もう開いているフィギュアボックスが使っています。先にそちらを終了してください。")
        except OSError:
            pass  # 錠を使えない場所(一部の共有フォルダ)では、下の札だけで見分ける
        self.me = {"mac": socket.gethostname(), "id": new_id()}
        try:
            with open(self.flag, encoding="utf-8") as f:
                other = json.load(f)
        except (OSError, ValueError):
            other = {}
        if other.get("mac") not in (None, self.me["mac"]) and time.time() - other.get("time", 0) < 180:
            self._lock_file.close()
            raise RuntimeError("このライブラリは、別のMac(%s)で開いています。そちらで終了してから、3分ほど待ってもう一度開いてください。" % other["mac"])
        self._stop = threading.Event()
        self._beat()
        threading.Thread(target=self._keep_beating, args=(self._stop,), daemon=True).start()

    def _beat(self):
        tmp = self.flag + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(self.me, time=time.time()), f)
            os.replace(tmp, self.flag)
        except OSError:
            pass

    def _keep_beating(self, stop):
        while not stop.wait(60):
            self._beat()

    def _release(self):
        if not self._stop.is_set():
            self._stop.set()
            try:
                os.remove(self.flag)
            except OSError:
                pass
            self._lock_file.close()

    def backup(self, keep=7):
        """登録情報だけを1日1回控える(モデル本体は含まない)。"""
        with self.lock:
            if not self.db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
                return None
            path = os.path.join(self.backups, "library-%s.sqlite3" % datetime.date.today().isoformat())
            if not os.path.exists(path):
                tmp = path + ".tmp"
                dst = sqlite3.connect(tmp)
                try:
                    self.db.backup(dst)
                finally:
                    dst.close()
                os.replace(tmp, path)
            for old in sorted(glob.glob(os.path.join(self.backups, "library-*.sqlite3")))[:-keep]:
                os.remove(old)
            return path

    # ---------- 読み出し ----------

    def state(self):
        with self.lock:
            tags, shelves = {}, {}
            for r in self.db.execute("SELECT it.item_id, t.name FROM item_tags it JOIN tags t ON t.id=it.tag_id ORDER BY t.name"):
                tags.setdefault(r[0], []).append(r[1])
            for r in self.db.execute("SELECT item_id, shelf_id FROM shelf_items"):
                shelves.setdefault(r[0], []).append(r[1])
            items, made = [], {}
            for n in os.listdir(self.converted):
                made[n.rsplit(".", 1)[0]] = n.rsplit(".", 1)[-1]
            for r in self.db.execute("SELECT i.*, p.title AS package_title FROM items i JOIN packages p ON p.id=i.package_id ORDER BY i.added_at DESC, i.name"):
                d = dict(r)
                for k in ("alts", "missing", "stats", "view"):
                    d[k] = json.loads(d[k])
                d["tags"] = tags.get(d["id"], [])
                d["shelves"] = shelves.get(d["id"], [])
                d["converted"] = made.get(d["id"], "")
                items.append(d)
            return {
                "items": items,
                "tags": [r[0] for r in self.db.execute("SELECT name FROM tags ORDER BY name")],
                "shelves": [dict(r, auto_tags=json.loads(r["auto_tags"])) for r in self.db.execute("SELECT id, name, parent, auto_tags FROM shelves ORDER BY name")],
                "searches": [{"id": r[0], "name": r[1], "query": json.loads(r[2])}
                             for r in self.db.execute("SELECT id, name, query FROM searches ORDER BY name")],
                "licenses": licenses.LICENSES,
                "settings": {r[0]: r[1] for r in self.db.execute("SELECT key, value FROM settings")},
            }

    def item(self, item_id):
        with self.lock:
            r = self.db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if not r:
            raise ImportProblem("そのモデルは見つかりません。")
        return r

    def file_path(self, package_id, rel):
        """画面へ渡してよいファイルの実パス。見つからなければ None。

        FBXなどは制作者のパソコンの場所を参照していることがあるので、
        同じまとまりの中を名前で探し直す。外へは出ない。
        """
        if not re.match(r"^[0-9a-f]{16}$", package_id):
            return None
        base = os.path.join(self.packages, package_id)
        rel = importer.safe_rel(rel)
        if rel is None or not os.path.isdir(base):
            return None
        full = os.path.join(base, *rel.split("/"))
        if os.path.isfile(full) and not os.path.islink(full):
            return full
        name, want = rel.rsplit("/", 1)[-1].lower(), rel.lower()
        hits = [f for f in importer.walk(base) if importer.nfc(f).rsplit("/", 1)[-1].lower() == name]
        hits.sort(key=lambda f: (f.lower() != want, f.count("/"), f))
        return os.path.join(base, *hits[0].split("/")) if hits else None

    # ---------- 取り込み ----------

    def work_dir(self):
        return tempfile.mkdtemp(dir=self.work)

    def add_unit(self, unit, defaults=None, password=None):
        """取り込み単位を1つ登録する。同じ中身がすでにあれば、その分は登録しない。"""
        defaults = defaults or {}
        with self.import_lock:
            tmp, scratch = self.work_dir(), self.work_dir()
            try:
                skipped = importer.stage(unit, tmp, scratch, password)
                found = importer.describe(tmp, unit)
                pid, now = new_id(), time.time()
                added, same = [], []
                with self.lock, self.db:
                    fresh = []
                    for m in found:
                        old = self.db.execute("SELECT id, name, trashed_at FROM items WHERE digest=?", (m["digest"],)).fetchone()
                        if old or any(m["digest"] == x["digest"] for x in fresh):
                            same.append({"name": m["name"], "main": m["main"], "existing": old["name"] if old else m["name"],
                                         "id": old["id"] if old else "", "trashed": bool(old and old["trashed_at"])})
                        else:
                            fresh.append(m)
                    if fresh:
                        self.db.execute("INSERT INTO packages VALUES(?,?,?,?)",
                                        (pid, unit["title"], os.path.basename(unit.get("origin") or ""), now))
                        for m in fresh:
                            for k in ("name", "source_url", "author", "license", "license_detail"):
                                if defaults.get(k):
                                    m[k] = defaults[k]
                            iid = new_id()
                            self.db.execute(
                                "INSERT INTO items(id,package_id,name,main,alts,ext,size,digest,missing,source_url,author,license,license_detail,license_from,added_at)"
                                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (iid, pid, m["name"], m["main"], importer.dumps(m["alts"]), m["ext"], m["size"], m["digest"],
                                 importer.dumps(m["missing"]), m["source_url"], m["author"], m["license"], m["license_detail"],
                                 m["license_from"], now))
                            for t in defaults.get("tags") or []:
                                self._add_tag(iid, t)
                            added.append({"id": iid, "name": m["name"], "main": m["main"], "preview": m["ext"] in PREVIEW})
                        os.replace(tmp, os.path.join(self.packages, pid))
                for a, m in zip(added, fresh):
                    # 中身を表示できない形式は、入っている見本画像だけでも取り出す。
                    if not a["preview"]:
                        picture = pictures.find(os.path.join(self.packages, pid, *m["main"].split("/")))
                        if picture:
                            self.set_thumb(a["id"], picture)
                return {"title": unit["title"], "added": added, "same": same, "skipped": skipped}
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                shutil.rmtree(scratch, ignore_errors=True)

    # ---------- 整理 ----------

    def _add_tag(self, item_id, name):
        name = clean_name(name)
        if not name:
            return
        self.db.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (name,))
        self.db.execute("INSERT OR IGNORE INTO item_tags SELECT ?, id FROM tags WHERE name=?", (item_id, name))

    def _prune_tags(self):
        self.db.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM item_tags)")

    def update(self, ids, changes):
        with self.lock, self.db:
            for iid in ids:
                self.item(iid)
                for key, value in (changes.get("set") or {}).items():
                    if key == "rating":
                        value = max(0, min(5, int(value)))
                    elif key in TEXT_FIELDS:
                        value = str(value).strip()[:TEXT_FIELDS[key]]
                        if key == "name" and not value:
                            raise ImportProblem("名前は空にできません。")
                        if key == "license" and value not in licenses.IDS:
                            raise ImportProblem("知らないライセンスです。")
                        if key == "source_url" and value and not re.match(r"^https?://", value, re.I):
                            raise ImportProblem("入手元は http:// か https:// で始まるアドレスを入れてください。")
                        if key == "license":
                            old = self.item(iid)["license"]
                            if old != value:
                                self.db.execute("UPDATE items SET license_detail='', license_from='' WHERE id=?", (iid,))
                    elif key == "view":
                        value = small_json(value)
                    else:
                        raise ImportProblem("変えられない項目です: " + key)
                    self.db.execute("UPDATE items SET %s=? WHERE id=?" % key, (value, iid))
                for t in changes.get("add_tags") or []:
                    self._add_tag(iid, t)
                for t in changes.get("remove_tags") or []:
                    self.db.execute("DELETE FROM item_tags WHERE item_id=? AND tag_id=(SELECT id FROM tags WHERE name=?)", (iid, t))
                for s in changes.get("add_shelves") or []:
                    self._put_on(iid, s)
                for s in changes.get("remove_shelves") or []:
                    self.db.execute("DELETE FROM shelf_items WHERE item_id=? AND shelf_id=?", (iid, s))
            self._prune_tags()

    def _put_on(self, item_id, shelf_id):
        """棚に入れる。棚に「入れたら付けるタグ」があれば、それも付ける。"""
        r = self.db.execute("SELECT auto_tags FROM shelves WHERE id=?", (shelf_id,)).fetchone()
        if r:
            self.db.execute("INSERT OR IGNORE INTO shelf_items VALUES(?,?)", (item_id, shelf_id))
            for t in json.loads(r[0]):
                self._add_tag(item_id, t)

    def set_stats(self, item_id, stats):
        self.item(item_id)
        with self.lock, self.db:
            self.db.execute("UPDATE items SET stats=? WHERE id=?", (small_json(stats), item_id))

    def set_thumb(self, item_id, data):
        self.item(item_id)
        if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            path = os.path.join(self.thumbs, item_id)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            now = time.time()
            with self.lock, self.db:
                self.db.execute("UPDATE items SET thumb=? WHERE id=?", (now, item_id))
            return now
        raise ImportProblem("サムネイルに使えるのはPNG・JPEG・WebPの画像です。")

    def rename_tag(self, old, new):
        """名前を変える。変えた先のタグがもうあれば1つにまとめる。"""
        new = clean_name(new)
        if not new:
            raise ImportProblem("タグの名前を入れてください。")
        with self.lock, self.db:
            a = self.db.execute("SELECT id FROM tags WHERE name=?", (old,)).fetchone()
            b = self.db.execute("SELECT id FROM tags WHERE name=?", (new,)).fetchone()
            if not a:
                raise ImportProblem("そのタグは見つかりません。")
            if b and b["id"] != a["id"]:
                self.db.execute("INSERT OR IGNORE INTO item_tags SELECT item_id, ? FROM item_tags WHERE tag_id=?", (b["id"], a["id"]))
                self.db.execute("DELETE FROM tags WHERE id=?", (a["id"],))
            else:
                self.db.execute("UPDATE tags SET name=? WHERE id=?", (new, a["id"]))

    def delete_tag(self, name):
        with self.lock, self.db:
            self.db.execute("DELETE FROM tags WHERE name=?", (name,))

    def _parents(self):
        return {r[0]: r[1] for r in self.db.execute("SELECT id, parent FROM shelves")}

    def _check_parent(self, parent, shelf_id=None):
        """置き場所の棚が本当にあり、自分の中へ自分を入れないことを確かめる。"""
        up, depth, at = self._parents(), 0, parent
        if parent and parent not in up:
            raise ImportProblem("その棚は見つかりません。")
        while at:
            depth += 1
            if at == shelf_id:
                raise ImportProblem("自分の中にある棚へは動かせません。")
            if depth > 20:
                raise ImportProblem("棚が深すぎます。")
            at = up.get(at, 0)

    def add_shelf(self, name, parent=0):
        name = clean_name(name)
        if not name:
            raise ImportProblem("名前を入れてください。")
        try:
            with self.lock, self.db:
                self._check_parent(parent)
                return self.db.execute("INSERT INTO shelves(name, parent) VALUES(?,?)", (name, parent)).lastrowid
        except sqlite3.IntegrityError:
            raise ImportProblem("同じ名前がもうあります。")

    def change_shelf(self, shelf_id, name=None, parent=None, auto_tags=None):
        try:
            with self.lock, self.db:
                if name is not None:
                    if not clean_name(name):
                        raise ImportProblem("名前を入れてください。")
                    self.db.execute("UPDATE shelves SET name=? WHERE id=?", (clean_name(name), shelf_id))
                if parent is not None:
                    self._check_parent(parent, shelf_id)
                    self.db.execute("UPDATE shelves SET parent=? WHERE id=?", (parent, shelf_id))
                if auto_tags is not None:
                    tags = [t for t in (clean_name(x) for x in auto_tags) if t][:20]
                    self.db.execute("UPDATE shelves SET auto_tags=? WHERE id=?", (importer.dumps(tags), shelf_id))
        except sqlite3.IntegrityError:
            raise ImportProblem("同じ場所に、同じ名前の棚がもうあります。")
        return shelf_id

    def delete_shelf(self, shelf_id):
        """棚だけを消す。中のモデルは残り、中の棚は1つ上へ移る。"""
        with self.lock, self.db:
            r = self.db.execute("SELECT parent FROM shelves WHERE id=?", (shelf_id,)).fetchone()
            if not r:
                return
            for x in self.db.execute("SELECT id, name FROM shelves WHERE parent=?", (shelf_id,)).fetchall():
                name, n = x["name"], 2
                while self.db.execute("SELECT 1 FROM shelves WHERE parent=? AND name=? AND id<>?", (r[0], name, x["id"])).fetchone():
                    name, n = "%s (%d)" % (x["name"], n), n + 1
                self.db.execute("UPDATE shelves SET parent=?, name=? WHERE id=?", (r[0], name, x["id"]))
            self.db.execute("DELETE FROM shelves WHERE id=?", (shelf_id,))

    def shelf_paths(self):
        """{番号: "上の棚 / 中の棚"}"""
        rows = {r["id"]: r for r in self.db.execute("SELECT id, name, parent FROM shelves")}
        out = {}
        for i in rows:
            names, at = [], i
            while at in rows and len(names) < 30:
                names.insert(0, rows[at]["name"])
                at = rows[at]["parent"]
            out[i] = names
        return out

    # ---------- 変換と持ち出し ----------

    def convert(self, item_id):
        """BLENDなどを、入っているソフトで表示用の形に変えて置いておく。もとの形式のファイルは変えない。"""
        r = self.item(item_id)
        full = self.file_path(r["package_id"], r["main"])
        if not full:
            raise ImportProblem("ライブラリの中にファイルが見つかりません。")
        work = self.work_dir()
        try:
            out, kind = convert.run(full, r["ext"], work)
            self._drop_converted(item_id)
            os.replace(out, os.path.join(self.converted, "%s.%s" % (item_id, kind)))
            return kind
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _drop_converted(self, item_id):
        for p in glob.glob(os.path.join(self.converted, item_id + ".*")):
            os.remove(p)

    def pack(self, ids, out):
        """選んだモデルを、タグや棚などの情報ごと1つのZIPにまとめる。別のMacのフィギュアボックスで取り込める。"""
        with self.lock:
            st, paths = self.state(), self.shelf_paths()
            items = [i for i in st["items"] if i["id"] in set(ids)]
            if not items:
                raise ImportProblem("持ち出すモデルがありません。")
            keep = ("name", "main", "alts", "ext", "rating", "note", "source_url", "author", "license", "license_detail", "license_from", "added_at", "stats", "view", "tags")
            groups = {}
            for i in items:
                one = {k: i[k] for k in keep}
                one["shelves"] = [paths[s] for s in i["shelves"] if s in paths]
                one["thumb"] = i["id"] if i["thumb"] else ""
                groups.setdefault(i["package_id"], {"title": i["package_title"], "items": []})["items"].append(one)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            z.writestr(BUNDLE, json.dumps({"app": "figure-box", "format": 1, "packages": groups}, ensure_ascii=False))
            for pid, g in groups.items():
                base = os.path.join(self.packages, pid)
                for rel in importer.walk(base):
                    z.write(os.path.join(base, *rel.split("/")), "packages/%s/%s" % (pid, rel), zipfile.ZIP_DEFLATED)
                for i in g["items"]:
                    if i["thumb"] and os.path.isfile(os.path.join(self.thumbs, i["thumb"])):
                        z.write(os.path.join(self.thumbs, i["thumb"]), "thumbs/" + i["thumb"])
        return len(items)

    def _restore(self, added, same, items, thumbs):
        """持ち出したときの情報を、取り込んだモデルに付け直す。もうあるモデルには、タグと棚だけを足す。"""
        by = {i["main"]: i for i in items if isinstance(i, dict)}
        with self.lock, self.db:
            for x in added + same:
                info, iid = by.get(x.get("main")), x["id"]
                if not info or not iid:
                    continue
                for path in info.get("shelves") or []:
                    parent = 0
                    for name in [clean_name(n) for n in path][:20]:
                        row = self.db.execute("SELECT id FROM shelves WHERE parent=? AND name=?", (parent, name)).fetchone()
                        parent = row[0] if row else self.db.execute("INSERT INTO shelves(name, parent) VALUES(?,?)", (name or "棚", parent)).lastrowid
                    if parent:
                        self.db.execute("INSERT OR IGNORE INTO shelf_items VALUES(?,?)", (iid, parent))
                for t in info.get("tags") or []:
                    self._add_tag(iid, t)
                if x in added:
                    ok = {k: str(info.get(k) or "")[:n] for k, n in TEXT_FIELDS.items()}
                    if ok["license"] not in licenses.IDS:
                        ok["license"] = ""
                    if ok["source_url"] and not re.match(r"^https?://", ok["source_url"], re.I):
                        ok["source_url"] = ""
                    ok["name"] = ok["name"] or x["name"]
                    x["name"] = ok["name"]
                    for k, v in ok.items():
                        self.db.execute("UPDATE items SET %s=? WHERE id=?" % k, (v, iid))
                    self.db.execute("UPDATE items SET rating=?, stats=?, view=? WHERE id=?", (max(0, min(5, int(info.get("rating") or 0))), small_json(info.get("stats") or {}), small_json(info.get("view") or {}), iid))
        for x in added:
            picture = thumbs.get((by.get(x.get("main")) or {}).get("thumb") or "")
            if picture and os.path.isfile(picture):
                with open(picture, "rb") as f:
                    try:
                        self.set_thumb(x["id"], f.read(20 * 1024 * 1024))
                    except ImportProblem:
                        pass

    def add_bundle(self, path):
        """持ち出したファイルを取り込む。戻り値は、まとまりごとの結果。"""
        work, out = self.work_dir(), []
        try:
            importer.extract_zip(path, work, False, {"files": 0, "bytes": 0}, everything=True)
            try:
                name = BUNDLE if os.path.isfile(os.path.join(work, BUNDLE)) else old_name.BUNDLE
                with open(os.path.join(work, name), encoding="utf-8") as f:
                    groups = json.load(f)["packages"]
                thumbs = {n: os.path.join(work, "thumbs", n) for n in os.listdir(os.path.join(work, "thumbs"))} if os.path.isdir(os.path.join(work, "thumbs")) else {}
                pairs = [(os.path.join(work, "packages", pid), g) for pid, g in groups.items() if re.match(r"^[0-9a-f]{16}$", pid)]
            except (OSError, ValueError, KeyError, AttributeError):
                raise ImportProblem("持ち出したファイルの中身を読めません。壊れているかもしれません。")
            for base, g in pairs:
                if not os.path.isdir(base):
                    continue
                units = importer.plan(base, "single")
                if not units:
                    continue
                units[0].update(title=str(g.get("title") or "")[:300], origin="")
                r = self.add_unit(units[0])
                self._restore(r["added"], r["same"], g.get("items") or [], thumbs)
                out.append(r)
            return out
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def save_search(self, name, query):
        name = clean_name(name)
        if not name:
            raise ImportProblem("名前を入れてください。")
        with self.lock, self.db:
            self.db.execute("INSERT INTO searches(name, query) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET query=excluded.query",
                            (name, importer.dumps(query)))

    def delete_search(self, search_id):
        with self.lock, self.db:
            self.db.execute("DELETE FROM searches WHERE id=?", (search_id,))

    def set_setting(self, key, value):
        with self.lock, self.db:
            self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def setting(self, key):
        with self.lock:
            r = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return r[0] if r else ""

    # ---------- ごみ箱 ----------

    def trash(self, ids, trashed):
        with self.lock, self.db:
            for iid in ids:
                self.db.execute("UPDATE items SET trashed_at=? WHERE id=?", (time.time() if trashed else None, iid))

    def purge(self, ids):
        """ごみ箱の中のものだけを消す。消えるのはライブラリ内のコピーで、取り込み元は残る。"""
        count = 0
        with self.lock:
            for iid in ids:
                r = self.db.execute("SELECT * FROM items WHERE id=? AND trashed_at IS NOT NULL", (iid,)).fetchone()
                if not r:
                    continue
                pid = r["package_id"]
                with self.db:
                    self.db.execute("DELETE FROM items WHERE id=?", (iid,))
                    left = self.db.execute("SELECT 1 FROM items WHERE package_id=? LIMIT 1", (pid,)).fetchone()
                    if not left:
                        self.db.execute("DELETE FROM packages WHERE id=?", (pid,))
                    self._prune_tags()
                base = os.path.join(self.packages, pid)
                if left:
                    # 画像などは残りのモデルも使うので、モデル本体だけを消す。
                    for rel in [r["main"]] + json.loads(r["alts"]):
                        full = os.path.join(base, *rel.split("/"))
                        if os.path.isfile(full):
                            os.remove(full)
                elif re.match(r"^[0-9a-f]{16}$", pid):
                    shutil.rmtree(base, ignore_errors=True)
                self._drop_converted(iid)
                thumb = os.path.join(self.thumbs, iid)
                if os.path.exists(thumb):
                    os.remove(thumb)
                count += 1
        return count

    # ---------- 書き出し ----------

    def export_csv(self):
        st = self.state()
        shelf = {i: " > ".join(names) for i, names in self.shelf_paths().items()}
        lic = {x["id"]: x for x in licenses.LICENSES}
        yes = {True: "はい", False: "いいえ", None: "要確認"}
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["名前", "形式", "評価", "タグ", "棚", "作者", "入手元", "ライセンス", "商用利用", "作者名の表示", "メモ", "三角形の数", "サイズ(バイト)", "登録日", "ファイル"])
        for i in st["items"]:
            if i["trashed_at"]:
                continue
            x = lic.get(i["license"], lic[""])
            row = [i["name"], i["ext"].upper(), i["rating"] or "", " / ".join(i["tags"]),
                   " / ".join(shelf[s] for s in i["shelves"]), i["author"], i["source_url"], i["license_detail"] or x["label"],
                   yes[x["commercial"]], yes[x["credit"]], i["note"], i["stats"].get("triangles", ""), i["size"],
                   datetime.datetime.fromtimestamp(i["added_at"]).strftime("%Y-%m-%d %H:%M"),
                   "packages/%s/%s" % (i["package_id"], i["main"])]
            # 表計算ソフトで式として動かないようにする。
            w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in row])
        return out.getvalue().encode("utf-8-sig")


def small_json(value):
    text = importer.dumps(value)
    if not isinstance(value, dict) or len(text) > 8000:
        raise ImportProblem("保存する情報の形が正しくありません。")
    return text


def clean_name(s):
    return re.sub(r"\s+", " ", importer.nfc(str(s))).strip()[:80]


