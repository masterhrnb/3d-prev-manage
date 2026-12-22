"""BLENDとSCADを、このMacに入っているBlenderとOpenSCADに頼んで表示用の形にする。

どちらも、勝手には入れない。入っていなければ、この機能が出ないだけ。
ファイルの中に書かれた命令(Blenderのスクリプトなど)は動かさない設定で開く。元のファイルは変えない。
"""
import os
import shutil
import subprocess
import tempfile

from .importer import ImportProblem

SPOTS = {
    "blender": ["/Applications/Blender.app/Contents/MacOS/Blender", "~/Applications/Blender.app/Contents/MacOS/Blender"],
    "openscad": ["/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD", "~/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"],
}
NEEDS = {"blend": "blender", "scad": "openscad"}
EXPORT = """
import bpy, sys
bpy.ops.export_scene.gltf(filepath=sys.argv[sys.argv.index("--") + 1], export_format="GLB", export_apply=True, use_renderable=True, export_yup=True)
"""


def tool(name):
    if os.environ.get("FIGURE_BOX_NO_TOOLS"):
        return None
    for p in SPOTS[name]:
        p = os.path.expanduser(p)
        if os.access(p, os.X_OK):
            return p
    return shutil.which(name)


def available():
    return {ext: bool(tool(name)) for ext, name in NEEDS.items()}


def run(source, ext, work):
    """変換したファイルの場所と種類を返す。"""
    name = NEEDS.get(ext)
    path = name and tool(name)
    if not path:
        raise ImportProblem("この形式を変換するソフトが、このMacに入っていません。")
    tmp = tempfile.mkdtemp(dir=work)
    if ext == "blend":
        script, out, kind = os.path.join(tmp, "export.py"), os.path.join(tmp, "out.glb"), "glb"
        with open(script, "w", encoding="utf-8") as f:
            f.write(EXPORT)
        args = [path, "--background", "--factory-startup", "--disable-autoexec", source, "--python-exit-code", "1", "--python", script, "--", out]
    else:
        out, kind = os.path.join(tmp, "out.stl"), "stl"
        args = [path, "-o", out, source]
    try:
        # ファイルの場所を基準に、一緒に入っている部品や画像を探させる。
        r = subprocess.run(args, cwd=os.path.dirname(source), stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise ImportProblem("時間がかかりすぎるため、変換を止めました。")
    except OSError as e:
        raise ImportProblem("変換するソフトを動かせませんでした: %s" % (e.strerror or e))
    if r.returncode != 0 or not os.path.isfile(out) or not os.path.getsize(out):
        lines = (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()
        raise ImportProblem("変換できませんでした。%s" % (lines[-1][:200] if lines else ""))
    return out, kind
