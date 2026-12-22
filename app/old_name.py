"""0.4.0までの名前「カタチ棚」で作られたものを、そのまま使えるようにする。古い名前が出てくるのは、このファイルだけにする。"""
import fcntl
import json
import os
import socket
import time

APP = "katachi-dana"
LIBRARY = "~/KatachiLibrary"
LIBRARY_ENV = "KATACHI_LIBRARY"
BUNDLE = "katachi-dana.json"
STILL_OPEN = "前の名前(カタチ棚)のアプリがまだ開いています。そちらを終了してから、もう一度開いてください。"


def has_library(path):
    return os.path.isfile(os.path.join(path, "library.sqlite3"))


def in_use(path):
    """ほかのアプリやほかのMacが、いま開いているか。"""
    try:
        with open(os.path.join(path, ".lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    try:
        with open(os.path.join(path, "in-use.json"), encoding="utf-8") as f:
            other = json.load(f)  # 同じMacのものは、上の錠で分かっている
            return other.get("mac") != socket.gethostname() and time.time() - other.get("time", 0) < 180
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def library(new, old=LIBRARY, open_now=()):
    """(使う場所, 知らせること)。前の名前の保存先だけがあれば、新しい名前に変えて使う。中身には触らない。

    open_now は、いま動いている前の名前のアプリが使っている場所。
    """
    new, old = os.path.expanduser(new), os.path.expanduser(old)
    if not has_library(old):
        return new, ""
    if has_library(new):
        return new, "前の名前の保存先も残っています: %s 中を見るときは --library でその場所を指定してください。" % old
    if os.path.realpath(old) in open_now or in_use(old):
        raise RuntimeError(STILL_OPEN)
    try:
        if os.path.isdir(new):
            os.rmdir(new)  # 空のときだけ消える
        os.rename(old, new)
    except OSError:
        return old, ""  # 名前を変えられないときは、前の場所のまま使う
    return new, "前の名前の保存先を、新しい名前に変えました: %s" % new
