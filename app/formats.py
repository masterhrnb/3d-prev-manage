"""扱うファイルの種類。画面側の web/js/formats.js と同じ内容にしておくこと。"""

import re

# 画面で回して見られる形式。並び順は、同じモデルが複数形式で入っているときの優先順。
PREVIEW = [
    "glb", "gltf", "vrm", "fbx", "dae", "usdz", "usdc", "usda", "usd",
    "3mf", "obj", "3ds", "amf", "ply", "vox", "stl", "pcd", "xyz",
]
# 中身は表示できないが、登録と整理だけはできる形式。
STORE_ONLY = [
    "blend", "max", "c4d", "ma", "mb", "ztl", "skp", "step", "stp", "iges", "igs",
    "3dm", "lwo", "x", "wrl", "ifc", "f3d", "scad", "spp",
]
MODELS = PREVIEW + STORE_ONLY

TEXTURES = {
    "png", "jpg", "jpeg", "webp", "tga", "bmp", "gif", "tif", "tiff",
    "exr", "hdr", "dds", "ktx", "ktx2", "psd",
}
SIDECARS = {"bin", "mtl"}
ARCHIVES = {"zip", "rar", "7z"}
DOCS = {"txt", "md", "rtf", "pdf", "url"}
KEEP = set(MODELS) | TEXTURES | SIDECARS | DOCS

TEXTURE_DIRS = {"textures", "texture", "tex", "maps", "images", "materials", "source"}


def ext_of(name):
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def is_split_part(name):
    """分割された圧縮ファイルの、2つ目以降か(1つ目だけを一覧に出すため)。"""
    m = re.search(r"\.part(\d+)\.rar$|\.(?:7z|zip)\.(\d{3})$", name, re.I)
    if m:
        return int(m.group(1) or m.group(2)) != 1
    return bool(re.search(r"\.[rz]\d\d$", name, re.I))


def stem_of(name):
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0] if "." in base else base
