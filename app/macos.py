"""Macでだけ動く小さな補助。ほかの環境では何もしない。"""
import json
import os
import plistlib
import shutil
import subprocess
import sys

IS_MAC = sys.platform == "darwin"


def copy_file(src, dst):
    """元ファイルは読むだけで、コピーを作る。

    MacのAPFSでは cp -c を使うと、実際の容量をほとんど増やさずに複製できる。
    使えない場所では普通のコピーになる。
    """
    if IS_MAC:
        try:
            r = subprocess.run(["/bin/cp", "-c", src, dst], capture_output=True, timeout=600)
            if r.returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
    shutil.copyfile(src, dst)


def where_from(path, run=subprocess.run):
    """ブラウザーが残した「入手先」を読む。(ページ, ファイル) のURL。"""
    if not IS_MAC and run is subprocess.run:
        return "", ""
    try:
        r = run(["/usr/bin/xattr", "-px", "com.apple.metadata:kMDItemWhereFroms", path],
                capture_output=True, timeout=10)
        if r.returncode != 0:
            return "", ""
        urls = plistlib.loads(bytes.fromhex("".join(r.stdout.decode("ascii").split())))
    except Exception:  # 壊れた属性は無かったものとして扱う
        return "", ""
    urls = [u for u in urls if isinstance(u, str) and u.startswith(("http://", "https://"))]
    download = urls[0] if urls else ""
    page = urls[1] if len(urls) > 1 else ""
    # URLの ? 以降には一時的な鍵が入ることがあるので残さない。
    return page.split("?")[0].split("#")[0], download.split("?")[0].split("#")[0]


def pick(kind):
    """Macの選択画面を出す。(選んだパス, エラー)。取り消しは ("", "")。"""
    if not IS_MAC:
        return "", "この環境では選択画面を出せません。パスを入力してください。"
    what = "choose folder" if kind == "folder" else "choose file"
    script = 'POSIX path of (%s with prompt "取り込むものを選んでください")' % what
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", "activate", "-e", script],
                           capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return "", "選択画面を出せませんでした。パスを入力してください。"
    if r.returncode != 0:
        return "", "" if b"-128" in r.stderr else "選択画面を出せませんでした。パスを入力してください。"
    return r.stdout.decode("utf-8", "replace").strip(), ""


def tell(text):
    if IS_MAC:
        script = 'on run argv\ndisplay dialog (item 1 of argv) with title "フィギュアボックス" buttons {"閉じる"} default button 1 with icon caution\nend run'
        subprocess.Popen(["/usr/bin/osascript", "-e", script, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def reveal(path):
    if IS_MAC:
        subprocess.Popen(["/usr/bin/open", "-R", path])
        return True
    return False


def open_window(url):
    """Chromeがあれば単独のウィンドウで、なければ標準のブラウザーで開く。"""
    if IS_MAC:
        for base in ("/Applications", os.path.expanduser("~/Applications")):
            if os.path.isdir(os.path.join(base, "Google Chrome.app")):
                try:
                    subprocess.Popen(["/usr/bin/open", "-na", "Google Chrome", "--args", "--app=" + url])
                    return
                except OSError:
                    break
    import webbrowser
    webbrowser.open(url)


def look(path, run=subprocess.run):
    """画像に何が写っているか。[[英語の名前, 確かさ], ...]。使えない環境では None。"""
    if not IS_MAC and run is subprocess.run:
        return None
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "look.js")
    try:
        r = run(["/usr/bin/osascript", "-l", "JavaScript", script, path], capture_output=True, timeout=60)
        got = json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(got, list):
        return None
    return [[str(x[0])[:60], float(x[1])] for x in got if isinstance(x, list) and len(x) == 2][:10]
