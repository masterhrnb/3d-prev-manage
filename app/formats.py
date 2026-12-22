"""扱うファイルの種類。画面側の web/js/formats.js と同じ内容にしておくこと。"""

# 画面で回して見られる形式。並び順は、同じモデルが複数形式で入っているときの優先順。
PREVIEW = [
    "glb", "gltf", "vrm", "fbx", "dae", "usdz", "usdc", "usda", "usd", "3mf", "obj", "pmx", "pmd", "blend", "3ds", "lwo", "lxo", "x",
    "ms3d", "b3d", "wrl", "x3d", "x3dv", "kmz", "zae", "step", "stp", "iges", "igs", "3dm", "fcstd", "brep", "brp", "ifc", "amf", "ply", "vox",
    "stl", "ac", "cob", "ase", "dxf", "off", "smd", "md2", "md3", "md5mesh", "q3o", "sib", "iqm", "bvh", "vtk", "vtp", "gcode",
    "splat", "spz", "ksplat", "pcd", "xyz",
]
# 中身は表示できないが、登録と整理だけはできる形式。
STORE_ONLY = [
    "max", "c4d", "ma", "mb", "ztl", "zpr", "skp", "f3d", "f3z", "scad", "sldprt", "sldasm", "ipt", "iam", "catpart", "x_t", "x_b",
    "sat", "jt", "hip", "ldr", "mpd", "spp",
]
MODELS = PREVIEW + STORE_ONLY

TEXTURES = {
    "png", "jpg", "jpeg", "webp", "tga", "bmp", "gif", "tif", "tiff",
    "exr", "hdr", "dds", "ktx", "ktx2", "psd",
}
SIDECARS = {"bin", "mtl", "vmd", "sph", "spa", "md5anim", "skin", "vrma"}
DOCS = {"txt", "md", "rtf", "pdf", "url"}
KEEP = set(MODELS) | TEXTURES | SIDECARS | DOCS

TEXTURE_DIRS = {"textures", "texture", "tex", "maps", "images", "materials", "source"}


def ext_of(name):
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def stem_of(name):
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0] if "." in base else base
