"""テスト用の小さなモデルを、形式ごとに一から作る。配布物は使っていない。"""
import io
import json
import os
import struct
import zipfile
import zlib


def png(w=8, h=8, rgb=(210, 120, 60)):
    dot = lambda x, y: bytes(rgb if (x // 2 + y // 2) % 2 else (240, 240, 235))
    raw = b"".join(b"\0" + b"".join(dot(x, y) for x in range(w)) for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def tga(w=4, h=4):
    return struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 24, 0) + bytes((60, 120, 210)) * (w * h)


# 幅2・高さ1・奥行き1の箱。面ごとに頂点を分け、向きと画像の位置も持つ。
def box(sx=2.0, sy=1.0, sz=1.0):
    faces = [((1, 0, 0), (0, 1, 0)), ((-1, 0, 0), (0, 1, 0)), ((0, 1, 0), (0, 0, 1)), ((0, -1, 0), (0, 0, 1)), ((0, 0, 1), (0, 1, 0)), ((0, 0, -1), (0, 1, 0))]
    pos, nor, uv, idx = [], [], [], []
    for n, u in faces:
        r = (u[1] * n[2] - u[2] * n[1], u[2] * n[0] - u[0] * n[2], u[0] * n[1] - u[1] * n[0])
        base = len(pos)
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = [n[i] + r[i] * a + u[i] * b for i in range(3)]
            pos.append((p[0] * sx / 2, p[1] * sy / 2, p[2] * sz / 2))
            nor.append(n)
            uv.append(((a + 1) / 2, (b + 1) / 2))
        idx += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    return pos, nor, uv, idx


def gltf_parts(animated=False, image_uri="textures/check.png", extras=None, copyright=None):
    pos, nor, uv, idx = box()
    blobs = [b"".join(struct.pack("<3f", *p) for p in pos), b"".join(struct.pack("<3f", *n) for n in nor),
             b"".join(struct.pack("<2f", *t) for t in uv), b"".join(struct.pack("<3H", *t) for t in idx)]
    acc = [{"bufferView": 0, "componentType": 5126, "count": 24, "type": "VEC3", "min": [-1, -.5, -.5], "max": [1, .5, .5]},
           {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC3"},
           {"bufferView": 2, "componentType": 5126, "count": 24, "type": "VEC2"},
           {"bufferView": 3, "componentType": 5123, "count": 36, "type": "SCALAR"}]
    doc = {"asset": {"version": "2.0", "generator": "katachi-dana tests"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0, "name": "box"}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
           "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0, "roughnessFactor": .8}}]}
    if animated:
        blobs += [struct.pack("<3f", 0, 1, 2), struct.pack("<12f", 0, 0, 0, 1, 0, .7071068, 0, .7071068, 0, 1, 0, 0)]
        acc += [{"bufferView": 4, "componentType": 5126, "count": 3, "type": "SCALAR", "min": [0], "max": [2]},
                {"bufferView": 5, "componentType": 5126, "count": 3, "type": "VEC4"}]
        doc["animations"] = [{"name": "回る", "samplers": [{"input": 4, "output": 5}], "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}]}]
    if image_uri:
        doc["images"] = [{"uri": image_uri}]
        doc["textures"] = [{"source": 0}]
        doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
    if extras:
        doc["asset"]["extras"] = extras
    if copyright:
        doc["asset"]["copyright"] = copyright
    views, data = [], b""
    for b in blobs:
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(b)})
        data += b + b"\0" * (-len(b) % 4)
    doc.update(accessors=acc, bufferViews=views)
    return doc, data


def gltf(bin_uri="scene.bin", **kw):
    doc, data = gltf_parts(**kw)
    doc["buffers"] = [{"byteLength": len(data), "uri": bin_uri}]
    return json.dumps(doc).encode(), data


def glb(image=True, **kw):
    doc, data = gltf_parts(image_uri=None, **kw)
    if image:
        p = png()
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(p)})
        doc["images"] = [{"bufferView": len(doc["bufferViews"]) - 1, "mimeType": "image/png"}]
        doc["textures"] = [{"source": 0}]
        doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
        data += p + b"\0" * (-len(p) % 4)
    doc["buffers"] = [{"byteLength": len(data)}]
    j = json.dumps(doc, ensure_ascii=False).encode()
    j += b" " * (-len(j) % 4)
    body = struct.pack("<I4s", len(j), b"JSON") + j + struct.pack("<I4s", len(data), b"BIN\0") + data
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def obj(mtl="box.mtl"):
    pos, nor, uv, idx = box()
    out = ["mtllib " + mtl, "o box"] + ["v %g %g %g" % p for p in pos] + ["vt %g %g" % t for t in uv] + ["vn %g %g %g" % n for n in nor] + ["usemtl wood"]
    out += ["f " + " ".join("%d/%d/%d" % (i + 1, i + 1, i + 1) for i in t) for t in idx]
    return "\n".join(out).encode()


def mtl(image="textures/check.png"):
    return ("newmtl wood\nKd 1 1 1\nmap_Kd -s 1 1 1 %s\n" % image).encode()


def stl():
    pos, nor, _, idx = box()
    return b"\0" * 80 + struct.pack("<I", 12) + b"".join(struct.pack("<12fH", *nor[t[0]], *pos[t[0]], *pos[t[1]], *pos[t[2]], 0) for t in idx)


def ply(points=False):
    pos, _, _, idx = box()
    head = "ply\nformat ascii 1.0\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\n" % len(pos)
    if not points:
        head += "element face 12\nproperty list uchar int vertex_indices\n"
    body = ["%g %g %g 200 %d 90" % (*p, 40 + 8 * i) for i, p in enumerate(pos)] + ([] if points else ["3 %d %d %d" % t for t in idx])
    return (head + "end_header\n" + "\n".join(body) + "\n").encode()


def dae(image="textures/check.png"):
    pos, nor, uv, idx = box()
    f = lambda rows: " ".join("%g" % x for r in rows for x in r)
    src = lambda i, rows, names: '<source id="%s"><float_array id="%s-a" count="%d">%s</float_array><technique_common><accessor source="#%s-a" count="%d" stride="%d">%s</accessor></technique_common></source>' % (
        i, i, len(rows) * len(names), f(rows), i, len(rows), len(names), "".join('<param name="%s" type="float"/>' % n for n in names))
    return ('<?xml version="1.0"?><COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1"><asset><unit name="meter" meter="1"/><up_axis>Y_UP</up_axis></asset>'
            '<library_images><image id="im"><init_from>%s</init_from></image></library_images>'
            '<library_effects><effect id="ef"><profile_COMMON><newparam sid="s1"><surface type="2D"><init_from>im</init_from></surface></newparam><newparam sid="s2"><sampler2D><source>s1</source></sampler2D></newparam>'
            '<technique sid="c"><lambert><diffuse><texture texture="s2" texcoord="UV"/></diffuse></lambert></technique></profile_COMMON></effect></library_effects>'
            '<library_materials><material id="ma" name="wood"><instance_effect url="#ef"/></material></library_materials>'
            '<library_geometries><geometry id="g"><mesh>%s%s%s<vertices id="v"><input semantic="POSITION" source="#p"/></vertices><triangles material="m" count="12"><input semantic="VERTEX" source="#v" offset="0"/><input semantic="NORMAL" source="#n" offset="0"/><input semantic="TEXCOORD" source="#t" offset="0" set="0"/><p>%s</p></triangles></mesh></geometry></library_geometries>'
            '<library_visual_scenes><visual_scene id="s"><node id="b"><instance_geometry url="#g"><bind_material><technique_common><instance_material symbol="m" target="#ma"><bind_vertex_input semantic="UV" input_semantic="TEXCOORD" input_set="0"/></instance_material></technique_common></bind_material></instance_geometry></node></visual_scene></library_visual_scenes>'
            '<scene><instance_visual_scene url="#s"/></scene></COLLADA>') % (image, src("p", pos, "XYZ"), src("n", nor, "XYZ"), src("t", uv, "ST"), " ".join(str(i) for t in idx for i in t))


def zipped(files, compression=zipfile.ZIP_DEFLATED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def threemf():
    pos, _, _, idx = box()
    model = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1" type="model"><mesh><vertices>%s</vertices><triangles>%s</triangles></mesh></object></resources><build><item objectid="1"/></build></model>'
             % ("".join('<vertex x="%g" y="%g" z="%g"/>' % p for p in pos), "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % t for t in idx)))
    rels = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    types = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
    return zipped({"[Content_Types].xml": types, "_rels/.rels": rels, "3D/3dmodel.model": model})


def amf():
    pos, _, _, idx = box()
    return ('<?xml version="1.0"?><amf unit="millimeter"><object id="0"><mesh><vertices>%s</vertices><volume>%s</volume></mesh></object></amf>' % (
        "".join("<vertex><coordinates><x>%g</x><y>%g</y><z>%g</z></coordinates></vertex>" % p for p in pos),
        "".join("<triangle><v1>%d</v1><v2>%d</v2><v3>%d</v3></triangle>" % t for t in idx))).encode()


def tds():
    pos, _, _, idx = box()
    ch = lambda cid, data: struct.pack("<HI", cid, 6 + len(data)) + data
    mesh = ch(0x4110, struct.pack("<H", len(pos)) + b"".join(struct.pack("<3f", *p) for p in pos))
    mesh += ch(0x4120, struct.pack("<H", len(idx)) + b"".join(struct.pack("<4H", *t, 7) for t in idx))
    return ch(0x4D4D, ch(0x3D3D, ch(0x4000, b"box\0" + ch(0x4100, mesh))))


def vox():
    cells = [(x, y, z, 1 + x) for x in range(4) for y in range(2) for z in range(2)]
    ch = lambda cid, data, kids=b"": cid + struct.pack("<II", len(data), len(kids)) + data + kids
    kids = ch(b"SIZE", struct.pack("<3I", 4, 2, 2)) + ch(b"XYZI", struct.pack("<I", len(cells)) + b"".join(bytes(c) for c in cells))
    return b"VOX " + struct.pack("<I", 150) + ch(b"MAIN", b"", kids)


def pcd():
    pos = box()[0]
    return ("# .PCD v0.7\nVERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH %d\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS %d\nDATA ascii\n" % (len(pos), len(pos))
            + "\n".join("%g %g %g" % p for p in pos) + "\n").encode()


def xyz():
    return ("\n".join("%g %g %g" % p for p in box()[0]) + "\n").encode()


def usda():
    pos, nor, _, idx = box()
    return ('#usda 1.0\n(\n    defaultPrim = "Root"\n    upAxis = "Y"\n)\n\ndef Xform "Root"\n{\n    def Mesh "Box"\n    {\n        int[] faceVertexCounts = [%s]\n        int[] faceVertexIndices = [%s]\n        point3f[] points = [%s]\n    }\n}\n' % (
        ", ".join("3" for _ in idx), ", ".join(str(i) for t in idx for i in t), ", ".join("(%g, %g, %g)" % p for p in pos))).encode()


def usdz():
    return zipped({"box.usda": usda()}, zipfile.ZIP_STORED)


def fbx(image="C:\\Users\\someone\\work\\check.png"):
    pos, nor, uv, idx = box()
    flat = lambda rows: ",".join("%g" % x for r in rows for x in r)
    poly = ",".join("%d,%d,%d" % (a, b, -c - 1) for a, b, c in idx)
    per = [i for t in idx for i in t]
    return ('; FBX 7.4.0 project file\nFBXHeaderExtension:  {\n\tFBXHeaderVersion: 1003\n\tFBXVersion: 7400\n}\nGlobalSettings:  {\n\tVersion: 1000\n\tProperties70:  {\n\t\tP: "UpAxis", "int", "Integer", "",1\n\t\tP: "UnitScaleFactor", "double", "Number", "",1\n\t}\n}\n'
            'Objects:  {\n\tGeometry: 1001, "Geometry::box", "Mesh" {\n\t\tVertices: *%d {\n\t\t\ta: %s\n\t\t}\n\t\tPolygonVertexIndex: *36 {\n\t\t\ta: %s\n\t\t}\n\t\tGeometryVersion: 124\n'
            '\t\tLayerElementNormal: 0 {\n\t\t\tVersion: 101\n\t\t\tName: ""\n\t\t\tMappingInformationType: "ByPolygonVertex"\n\t\t\tReferenceInformationType: "Direct"\n\t\t\tNormals: *108 {\n\t\t\t\ta: %s\n\t\t\t}\n\t\t}\n'
            '\t\tLayerElementUV: 0 {\n\t\t\tVersion: 101\n\t\t\tName: "UV"\n\t\t\tMappingInformationType: "ByPolygonVertex"\n\t\t\tReferenceInformationType: "Direct"\n\t\t\tUV: *72 {\n\t\t\t\ta: %s\n\t\t\t}\n\t\t}\n\t}\n'
            '\tModel: 2001, "Model::box", "Mesh" {\n\t\tVersion: 232\n\t}\n'
            '\tMaterial: 3001, "Material::wood", "" {\n\t\tVersion: 102\n\t\tShadingModel: "phong"\n\t\tProperties70:  {\n\t\t\tP: "DiffuseColor", "Color", "", "A",1,1,1\n\t\t}\n\t}\n'
            '\tVideo: 4001, "Video::check", "Clip" {\n\t\tType: "Clip"\n\t\tFilename: "%s"\n\t\tRelativeFilename: "%s"\n\t}\n'
            '\tTexture: 5001, "Texture::check", "" {\n\t\tType: "TextureVideoClip"\n\t\tVersion: 202\n\t\tTextureName: "Texture::check"\n\t\tFileName: "%s"\n\t\tRelativeFilename: "%s"\n\t}\n}\n'
            'Connections:  {\n\tC: "OO",2001,0\n\tC: "OO",1001,2001\n\tC: "OO",3001,2001\n\tC: "OP",5001,3001, "DiffuseColor"\n\tC: "OO",4001,5001\n}\n') % (
        len(pos) * 3, flat(pos), poly, flat(nor[i] for i in per), flat(uv[i] for i in per), image, image, image, image)


SKETCHFAB_TEXT = """Model Information:
* title:	Wooden Crate
* source:	https://sketchfab.com/3d-models/wooden-crate-0123456789abcdef
* author:	Sample Author (https://sketchfab.com/sample)

Model License:
* license type:	CC-BY-NC-4.0 (http://creativecommons.org/licenses/by-nc/4.0/)
* requirements:	Author must be credited. No commercial use.
"""


def write(root, files):
    for name, data in files.items():
        full = os.path.join(root, *name.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def every_format():
    """{名前: ファイル一式}。画面で表示できる形式を一通り。"""
    g, b = gltf()
    tex = {"textures/check.png": png()}
    return {
        "glb": {"glb-box.glb": glb(animated=True)}, "vrm": {"vrm-box.vrm": glb()},
        "gltf": {"gltf-box/scene.gltf": g, "gltf-box/scene.bin": b, "gltf-box/textures/check.png": png()},
        "fbx": {"fbx-box/fbx-box.fbx": fbx(), "fbx-box/maps/Check.png": png()},
        "dae": {"dae-box/dae-box.dae": dae(), **{"dae-box/" + k: v for k, v in tex.items()}},
        "obj": {"obj-box/obj-box.obj": obj(), "obj-box/box.mtl": mtl(), **{"obj-box/" + k: v for k, v in tex.items()}},
        "stl": {"stl-box.stl": stl()}, "ply": {"ply-box.ply": ply()}, "ply-points": {"ply-points.ply": ply(points=True)},
        "3mf": {"3mf-box.3mf": threemf()}, "amf": {"amf-box.amf": amf()}, "3ds": {"3ds-box.3ds": tds()},
        "vox": {"vox-box.vox": vox()}, "pcd": {"pcd-box.pcd": pcd()}, "xyz": {"xyz-box.xyz": xyz()},
        "usdz": {"usdz-box.usdz": usdz()}, "usda": {"usda-box.usda": usda()},
    }
