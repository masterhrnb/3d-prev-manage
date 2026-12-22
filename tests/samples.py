"""テスト用の小さなモデルを、形式ごとに一から作る。配布物は使っていない。"""
import base64
import functools
import gzip
import hashlib
import hmac
import io
import json
import os
import struct
import tarfile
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


# ---- 0.4.0で増えた形式。どれも上と同じ、幅2・高さ1・奥行き1の箱。
CORNERS = [(x, y, z) for x in (-1, 1) for y in (-.5, .5) for z in (-.5, .5)]
QUADS = [(4, 6, 7, 5), (0, 1, 3, 2), (2, 3, 7, 6), (0, 4, 5, 1), (1, 5, 7, 3), (0, 2, 6, 4)]  # 外側から見て左回り
up_z = lambda p: (p[0], -p[2], p[1])
words = lambda items, sep=" ": sep.join(str(x) if isinstance(x, (int, str)) else f"{x:g}" for x in items)
flat = lambda rows: [x for r in rows for x in r]


def off():
    return ("OFF\n8 6 0\n" + "\n".join(words(p) for p in CORNERS) + "\n" + "\n".join("4 " + words(q) for q in QUADS) + "\n").encode()


def dxf():
    rows = ["0", "SECTION", "2", "ENTITIES"]
    for q in QUADS:
        rows += ["0", "3DFACE", "8", "0"]
        for k, i in enumerate(q):
            for axis, v in enumerate(up_z(CORNERS[i])):
                rows += [str(10 * (axis + 1) + k), f"{v:g}"]
    return "\n".join(rows + ["0", "ENDSEC", "0", "EOF", ""]).encode()


def directx():
    pts = ";,\n".join(";".join(f"{v:.6f}" for v in p) for p in CORNERS)
    faces = ",\n".join("4;" + ",".join(str(i) for i in reversed(q)) + ";" for q in QUADS)
    return f"xof 0303txt 0032\nMesh box {{\n8;\n{pts};;\n6;\n{faces};\n}}\n".encode()


def ac3d():
    return ("AC3Db\nMATERIAL \"wood\" rgb 0.8 0.5 0.2 amb 0.2 0.2 0.2 emis 0 0 0 spec 0.2 0.2 0.2 shi 10 trans 0\nOBJECT world\nkids 1\nOBJECT poly\nname \"box\"\nnumvert 8\n"
            + "\n".join(words(p) for p in CORNERS) + "\nnumsurf 6\n" + "".join("SURF 0x0\nmat 0\nrefs 4\n" + "".join(f"{i} 0 0\n" for i in q) for q in QUADS) + "kids 0\n").encode()


def wrl():
    # 同じ部品を2回使う(USE)書き方も確かめる。
    half = "Shape { appearance Appearance { material Material { diffuseColor 0.8 0.5 0.2 } } geometry Box { size 1 1 1 } }"
    return f"#VRML V2.0 utf8\nTransform {{ children [ DEF part Transform {{ translation -0.5 0 0 children [ {half} ] }} Transform {{ translation 1 0 0 children [ USE part ] }} ] }}\n".encode()


def x3d():
    index = words(i for a, b, c, d in QUADS for i in (a, b, c, a, c, d))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<X3D profile="Interchange" version="3.3"><Scene><Transform DEF="箱"><Shape><Appearance><Material diffuseColor="0.8 0.5 0.2"/></Appearance>
<IndexedTriangleSet solid="false" index="{index}"><Coordinate point="{words(flat(CORNERS))}"/></IndexedTriangleSet></Shape></Transform></Scene></X3D>""".encode()


def bvh():
    joint = lambda name, at, inner: f"JOINT {name}\n{{\nOFFSET {at}\nCHANNELS 3 Zrotation Xrotation Yrotation\n{inner}}}\n"
    end = "End Site\n{\nOFFSET 0 10 0\n}\n"
    body = joint("Spine", "0 20 0", joint("Arm", "20 0 0", end) + joint("Head", "0 20 0", end))
    return ("HIERARCHY\nROOT Hips\n{\nOFFSET 0 0 0\nCHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation\n" + body + "}\nMOTION\nFrames: 3\nFrame Time: 0.5\n"
            + "\n".join(words([0, 10, 0] + [0] * 3 + [a] + [0] * 8) for a in (0, 45, 90)) + "\n").encode()


def vtk():
    return ("# vtk DataFile Version 3.0\nbox\nASCII\nDATASET POLYDATA\nPOINTS 8 float\n" + "\n".join(words(p) for p in CORNERS) + "\nPOLYGONS 6 30\n" + "\n".join("4 " + words(q) for q in QUADS) + "\n").encode()


def vtp():
    arr = lambda kind, name, n, data: f'<DataArray type="{kind}" Name="{name}" NumberOfComponents="{n}" format="ascii">{data}</DataArray>'
    return f"""<?xml version="1.0"?>
<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData><Piece NumberOfPoints="8" NumberOfVerts="0" NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="6">
<Points>{arr("Float32", "Points", 3, words(flat(CORNERS)))}</Points>
<Polys>{arr("Int32", "connectivity", 1, words(flat(QUADS)))}{arr("Int32", "offsets", 1, words(range(4, 28, 4)))}</Polys></Piece></PolyData></VTKFile>""".encode()


def gcode():
    rows = ["G21", "G90", "M82", "G92 E0"]
    e = 0
    for layer in range(1, 11):
        rows += [f"G0 X0 Y0 Z{layer}"]
        for x, y in ((20, 0), (20, 10), (0, 10), (0, 0)):
            e += 1
            rows.append(f"G1 X{x} Y{y} Z{layer} E{e}")
    return ("\n".join(rows) + "\n").encode()


def ball(n=400):
    """粒の立体の見本。幅2・高さ1・奥行き1の箱の中に、らせん状に並べた粒。"""
    import math
    for i in range(n):
        t = i / (n - 1) * 2 - 1
        yield (t, .5 * math.sin(i * .7), .5 * math.cos(i * .7)), (200, 80 + i % 100, 40)


def splat():
    return b"".join(struct.pack("<6f8B", *p, .05, .05, .05, *c, 255, 255, 128, 128, 128) for p, c in ball())


def splat_ply():
    names = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    rows = list(ball())
    head = f"ply\nformat binary_little_endian 1.0\nelement vertex {len(rows)}\n" + "".join(f"property float {n}\n" for n in names) + "end_header\n"
    return head.encode() + b"".join(struct.pack("<14f", *p, *((v / 255 - .5) / .28209479 for v in c), 5, -3, -3, -3, 1, 0, 0, 0) for p, c in rows)


def ksplat():
    rows = list(ball())
    head = bytearray(4096)
    struct.pack_into("<BBxxIIIIH", head, 0, 0, 1, 1, 1, len(rows), len(rows), 0)
    section = bytearray(1024)
    struct.pack_into("<IIII", section, 0, len(rows), len(rows), 0, 0)
    return bytes(head + section) + b"".join(struct.pack("<10f4B", *p, .05, .05, .05, 1, 0, 0, 0, *c, 255) for p, c in rows)


def spz():
    rows = list(ball())
    n = len(rows)
    body = struct.pack("<IIIBBBB", 0x5053474E, 2, n, 0, 12, 0, 0)
    body += b"".join(struct.pack("<i", round(v * 4096))[:3] for p, _ in rows for v in p) + b"\xff" * n
    body += b"".join(bytes(max(0, min(255, round(((v / 255 - .5) / .28209479 * .15 + .5) * 255))) for v in c) for _, c in rows)
    return gzip.compress(body + bytes([112] * 3 * n) + bytes([128] * 3 * n), mtime=0)


def pmd():
    pos, nor, uv, idx = box()
    name = lambda s, n: s.encode("cp932").ljust(n, b"\0")
    order = [i for t in idx for i in reversed(t)]
    return (b"Pmd" + struct.pack("<f", 1) + name("箱", 20) + name("見本", 256) + struct.pack("<I", 24)
            + b"".join(struct.pack("<8fHHBB", p[0], p[1], -p[2], n[0], n[1], -n[2], t[0], 1 - t[1], 0, 0, 100, 0) for p, n, t in zip(pos, nor, uv))
            + struct.pack("<I36H", 36, *order) + struct.pack("<I11fBBI", 1, .8, .8, .8, 1, 5, .1, .1, .1, .4, .4, .4, 255, 0, 36) + name("tex\\check.png", 20))


def pmx():
    pos, nor, uv, idx = box()
    text = lambda s: struct.pack("<I", len(s.encode("utf-16le"))) + s.encode("utf-16le")
    order = [i for t in idx for i in reversed(t)]
    return (b"PMX " + struct.pack("<fB8B", 2, 8, 0, 0, 1, 1, 1, 1, 1, 1) + text("箱") + text("box") + text("見本") + text("") + struct.pack("<I", 24)
            + b"".join(struct.pack("<8fBbf", p[0], p[1], -p[2], n[0], n[1], -n[2], t[0], 1 - t[1], 0, 0, 1) for p, n, t in zip(pos, nor, uv))
            + struct.pack("<I36B", 36, *order) + struct.pack("<I", 1) + text("tex\\check.png")
            + struct.pack("<I", 1) + text("木") + text("") + struct.pack("<11fB5fbbBBB", .8, .8, .8, 1, .1, .1, .1, 5, .4, .4, .4, 0, 0, 0, 0, 1, 1, 0, -1, 0, 1, 0) + text("") + struct.pack("<I", 36))


def step():
    """平らな6面でできた立体(FACETED_BREP)。"""
    rows, n = [], [100]

    def add(text):
        n[0] += 1
        rows.append(f"#{n[0]}={text};")
        return f"#{n[0]}"
    pts = [add("CARTESIAN_POINT('',(%s))" % ",".join(f"{v:.3f}" for v in up_z(p))) for p in CORNERS]
    faces = []
    for q in QUADS:
        a, b, c = (up_z(CORNERS[i]) for i in q[:3])
        u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        size = max(abs(x) for x in normal)
        direct = lambda d, k: add("DIRECTION('',(%s))" % ",".join(f"{x / k:.3f}" for x in d))
        place = add(f"AXIS2_PLACEMENT_3D('',{pts[q[0]]},{direct(normal, size)},{direct(u, max(abs(x) for x in u))})")
        loop = add("POLY_LOOP('',(%s))" % ",".join(pts[i] for i in q))
        faces.append(add(f"FACE_SURFACE('',({add(f'FACE_OUTER_BOUND({chr(39) * 2},{loop},.T.)')}),{add(f'PLANE({chr(39) * 2},{place})')},.T.)"))
    solid = add(f"FACETED_BREP('box',{add(f'CLOSED_SHELL({chr(39) * 2},({chr(44).join(faces)}))')})")
    return ("""ISO-10303-21;
HEADER;
FILE_DESCRIPTION((''),'2;1');
FILE_NAME('box.step','2026-01-01T00:00:00',(''),(''),'','','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#1=APPLICATION_CONTEXT('automotive design');
#2=PRODUCT_CONTEXT('',#1,'mechanical');
#3=PRODUCT('box','box','',(#2));
#4=PRODUCT_DEFINITION_FORMATION('','',#3);
#5=PRODUCT_DEFINITION_CONTEXT('part definition',#1,'design');
#6=PRODUCT_DEFINITION('design','',#4,#5);
#7=PRODUCT_DEFINITION_SHAPE('','',#6);
#8=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));
#9=(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.));
#10=(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT());
#11=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#8,'distance_accuracy_value','');
#12=(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#11)) GLOBAL_UNIT_ASSIGNED_CONTEXT((#8,#9,#10)) REPRESENTATION_CONTEXT('',''));
""" + "\n".join(rows) + f"\n#13=FACETED_BREP_SHAPE_REPRESENTATION('',({solid}),#12);\n#14=SHAPE_DEFINITION_REPRESENTATION(#7,#13);\nENDSEC;\nEND-ISO-10303-21;\n").encode()


def ifc():
    return b"""ISO-10303-21;
HEADER;
FILE_DESCRIPTION((''),'2;1');
FILE_NAME('box.ifc','2026-01-01T00:00:00',(''),(''),'','','');
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCCARTESIANPOINT((0.,0.,0.));
#2=IFCAXIS2PLACEMENT3D(#1,$,$);
#3=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#2,$);
#4=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);
#5=IFCUNITASSIGNMENT((#4));
#6=IFCPROJECT('0000000000000000000001',$,'box',$,$,$,$,(#3),#5);
#7=IFCCARTESIANPOINT((0.,0.));
#8=IFCAXIS2PLACEMENT2D(#7,$);
#9=IFCRECTANGLEPROFILEDEF(.AREA.,$,#8,2.,1.);
#10=IFCDIRECTION((0.,0.,1.));
#11=IFCEXTRUDEDAREASOLID(#9,#2,#10,1.);
#12=IFCSHAPEREPRESENTATION(#3,'Body','SweptSolid',(#11));
#13=IFCPRODUCTDEFINITIONSHAPE($,$,(#12));
#14=IFCLOCALPLACEMENT($,#2);
#15=IFCWALL('0000000000000000000002',$,'wall',$,$,#14,#13,$,$);
ENDSEC;
END-ISO-10303-21;
"""


def scad():
    return "// OpenSCADの見本\ncube([2, 1, 1], center = true);\n".encode()


def made(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "files", name), "rb") as f:
        return f.read()


def more_formats():
    """{名前: ファイル一式}。BLENDと3DMは、Blenderとrhino3dmで作った箱を置いてある。"""
    one = {"off": off, "dxf": dxf, "x": directx, "ac": ac3d, "wrl": wrl, "x3d": x3d, "bvh": bvh, "vtk": vtk, "vtp": vtp, "gcode": gcode,
           "splat": splat, "ksplat": ksplat, "spz": spz, "step": step, "ifc": ifc}
    out = {k: {f"{k}-box.{k}": f()} for k, f in one.items()}
    out["splat-ply"] = {"splat-ply-box.ply": splat_ply()}
    for k, f in (("pmd", pmd), ("pmx", pmx)):
        out[k] = {f"{k}-box/{k}-box.{k}": f(), f"{k}-box/tex/check.png": png()}
    out["kmz"] = {"kmz-box.kmz": zipped({"doc.kml": '<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Model><Link><href>models/box.dae</href></Link></Model></Placemark></kml>'.encode(), "models/box.dae": dae("check.png"), "models/check.png": png()})}
    out["zae"] = {"zae-box.zae": zipped({"box.dae": dae("check.png"), "check.png": png()})}
    out["blend"] = {"blend-box.blend": made("box.blend")}
    out["3dm"] = {"3dm-box.3dm": made("box.3dm")}
    return out


# 7zコマンドで作った小さな見本。中身はこのファイルの箱と同じ。鍵付きの2つは stl() で、パスワードは secret。
SEVENZIP = base64.b64decode(
    "N3q8ryccAATMJuzP6wIAAAAAAAAjAAAAAAAAAGxJIxDgBfYCOl0ANxlLVYr+CfVXZ6ZDQslLL4fPePwMg0UN0c86vXCi3NCjsPXWE25ZXU6K+0TKTt7FWsPa4bqO+9HnrmVFXhD5g+3z"
    "HR5jtcwlT4ZRXWwmeedw79yYPkHtppzhBgeskcW6EKe9OmERwYNINRES28MQUhrB5fxjdNeejkb+wnpTjmh9QTLJ6eUfk2d3pbvJtvESs5y/ioBkmHVlib5UleVy/e4y0/aP563ksFjP"
    "aCn/FV+CDpxHK3AXY4/5PQEdsGLiq2wuBnSTQYbBlfzHnASGzC804lHsE2lwWYVlPuikrTarQ4s9mTICCtTri67N809NvVU8pZCUhr6Tpd71bpP6I8LAtF7ZRDwkQkeIXX9hzlTnnNdS"
    "jrvQ1GKoQgX9CdiZgA+HcjeYFuusFbl3gqZgsIxjFSBfnWAAbWkF1zhJwGIAnBMLjKSCrt9ajjS0LxIxRffglZ36065idnIXoHL2pzf+YxH61uVRh7vZjAcP5RE+/JQJFE2VyioRE+7t"
    "DpDvaYRim1lz81zfnasxOxdecpnl6ov84ELj2rvNm49Scn3/+oAs9sUkDPdbXRMAyVdPUQTjocR4ADFJ9NtNhtbbIhZ2o/ua76CCBL4kDMMkOtYzikdA0pNC+WOHBAbSa5BRiOE2eedl"
    "7K2OMq9GfSn21Bb1OZAtN5KgD+uLFK4DQ+sLNPnOyTCQ06UF6T/XyxKtIMT7yi6eqyixo+PTJJfCIkDnI2jKyS0LNa103IGXFg4LxF487Euj8HEQAAAAgTMHrg/VREi5lyTT/rNwGIFA"
    "HmiEGgcSwMxLoSt1HvnUZkakPcl0l4nUFyBoFsPhZmbCFyF36Ym72ZgzBcCWnGYpLumhXG7dMYy6rCHvpbwC6+lCC3bOcG2OEHwIU3iP5nyUkt1y+roHp+kN9mHziJCF5lZWsEhlRbpC"
    "zJN2KWv2RFEjecqpTiM0nZkmucqKg+PubDVSF6xsj40WwdRbsEpbGUwXHGAXBoJCAQmAqQAHCwEAASMDAQEFXQAQAAAMgQ4KAY81Tf0AAA==")
SEVENZIP_LOCKED = base64.b64decode(
    "N3q8ryccAASpVwKFYAAAAAAAAABiAAAAAAAAAEygRYwsGwQc4rv6aphK2TV1kKUWXZczc7tS5C9qpIYDrecL+gsV345TmkHRcvWhsUUhSwdnPexUB18KreOKQQ3sWLEv9Vcr7xpbHq0U+l6P"
    "1x0Opt15P9O0G6N2EeTV8OBcLpgBBAYAAQlgAAcLAQACJAbxBwESUw+mQvbwY6MgxwAUhT7bPUxqISEBAAEADGCCrAAICgGKyVVjAAAFARkAEQ0AsXsuAHMAdABsAAAAFAoBAI/sLqe8kd0B"
    "FQYBACCApIEAAA==")
SEVENZIP_LOCKED_NAMES = base64.b64decode(
    "N3q8ryccAATuM50m0AAAAAAAAAAuAAAAAAAAAP8a3BO3SRc+ejKCZn9p92KJIOk/xm5GapxDujs8evHYQq5+5SZy1+Sm/R1T/72SFuvq6jLvIOt7ukSHIqBYOIcZfpslv1bqriwoClrIPvYE"
    "2FdVjngc0v8a5zZPZqfVVIGHJm4eMbXqB9xV012Z7aGndshArhqp/upaZ8mOKQBv43bHHm/2yiR5nsxd2APANa7fnGSqR/e0zl4RKM/Gia/mjOspKfjCUMYTIXbuYLyaTrzE0pdRXlypi8Uo"
    "/qrK7ZXOTcI9x1Q1DMq/LKgwX3hV1DknFwZgAQlwAAcLAQABJAbxBwESUw8g3FYqzbIaB6sYY9JgHcgsDGIKAVJQ/IoAAA==")
# zip -P と 7z -tzip -mem=AES256 で作った、鍵付きのZIP。中身は stl() と同じ。パスワードは「ひみつ」と「secret」。
ZIP_OLD_LOCK = base64.b64decode(
    "UEsDBBQACQAIAAcUll2KyVVjcAAAAKwCAAAHABwA566xLnN0bFVUCQADLeEpay3hKWt1eAsAAQQAAAAABAAAAAAqwncsJLCy8qHSPrI7hgmvudEF5yfU/8nOxgGsZ9lRZT7sQb3Jp2TG0NAn"
    "4YxTEL5ErS3w+/KYN3psMLtXWTv9bLjM1qSqchGOZu/FaRNJ5bc89S3aMtrBX9cvNZBRG8vWi/jInLlg3gP38TojKWOTUEsHCIrJVWNwAAAArAIAAFBLAQIeAxQACQAIAAcUll2KyVVjcAAA"
    "AKwCAAAHABgAAAAAAAAAAACkgQAAAADnrrEuc3RsVVQFAAMt4SlrdXgLAAEEAAAAAAQAAAAAUEsFBgAAAAABAAEATQAAAMEAAAAAAA==")
ZIP_AES_LOCK = base64.b64decode(
    "UEsDBDMAAQhjAAcUll0AAAAAgAAAAKwCAAAHAAsA566xLnN0bAGZBwACAEFFAwgAF5ArprQny14u7ytBFkqjnP1TM/FwcyrMy/hGUzPpyhgdEBePDD5gQWdCdUqP+gAf9aA0pXpL2ygDwxKf"
    "Z8BCetTNKvciclOYZnmcVx6rvfcjrJoRDRaKGZfGaAf6Wg1ubJ3mM5JA+xFOfoZ4DEIsuqmSodOCm91bQ3XOG0LEKthQSwECPwMzAAEIYwAHFJZdAAAAAIAAAACsAgAABwAvAAAAAAAAACCA"
    "pIEAAAAA566xLnN0bAoAIAAAAAAAAQAYAI/sLqe8kd0BAAAAAAAAAAAAAAAAAAAAAAGZBwACAEFFAwgAUEsFBgAAAAABAAEAZAAAALAAAAAAAA==")


def mul(a, b):
    out = 0
    while b:
        out ^= a if b & 1 else 0
        a, b = a << 1 ^ (0x11B if a & 128 else 0), b >> 1
    return out


@functools.lru_cache()
def sbox():
    box = []
    for x in range(256):
        inv = next((y for y in range(256) if mul(x, y) == 1), 0)
        s = 0x63
        for i in range(5):
            s ^= (inv << i | inv >> 8 - i) & 255
        box.append(s)
    return box


def aes(key, iv, data):
    """AES-CBCの暗号化。鍵付きのRARを組み立てるための、標準機能だけの遅い実装。"""
    box, n = sbox(), len(key) // 4
    w = [list(key[4 * i:4 * i + 4]) for i in range(n)]
    c = 1
    for i in range(n, 4 * (n + 7)):
        t = list(w[-1])
        if i % n == 0:
            t = [box[x] for x in t[1:] + t[:1]]
            t[0], c = t[0] ^ c, mul(c, 2)
        elif n > 6 and i % n == 4:
            t = [box[x] for x in t]
        w.append([a ^ b for a, b in zip(w[i - n], t)])
    keys = [sum(w[4 * i:4 * i + 4], []) for i in range(n + 7)]
    m2, m3 = [mul(x, 2) for x in range(256)], [mul(x, 3) for x in range(256)]
    out = b""
    data += b"\0" * (-len(data) % 16)
    for at in range(0, len(data), 16):
        s = [a ^ b ^ k for a, b, k in zip(data[at:at + 16], iv, keys[0])]
        for k in keys[1:]:
            s = [box[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]
            if k is not keys[-1]:
                s = [m2[s[i]] ^ m3[s[i // 4 * 4 + (i + 1) % 4]] ^ s[i // 4 * 4 + (i + 2) % 4] ^ s[i // 4 * 4 + (i + 3) % 4] for i in range(16)]
            s = [a ^ b for a, b in zip(s, k)]
        iv = bytes(s)
        out += iv
    return out


def rar5(entries, password=None, hide=False, split=None):
    """無圧縮のRAR5を組み立てる。entries は (名前, 中身) か (名前, ("link"|"same", 相手))。

    password があれば中身に、hide なら名前にも鍵をかける。split なら、中身をその大きさで分け、部分のリストを返す。
    """
    salt, vec, lg2 = bytes(range(16)), bytes(range(16, 32)), 5

    def num(n):
        out = b""
        while True:
            out += bytes([n & 0x7F | (0x80 if n > 0x7F else 0)])
            n >>= 7
            if not n:
                return out

    def derive(more):
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, (1 << lg2) + more)

    def check():
        v = derive(32)
        v = bytes(v[i] ^ v[i + 8] ^ v[i + 16] ^ v[i + 24] for i in range(8))
        return v + hashlib.sha256(v).digest()[:4]

    def block(kind, flags, body, extra=b"", data=None, plain=False):
        head = num(kind) + num(flags | (1 if extra else 0) | (2 if data is not None else 0))
        head += (num(len(extra)) if extra else b"") + (num(len(data)) if data is not None else b"") + body + extra
        head = num(len(head)) + head
        head = struct.pack("<I", zlib.crc32(head)) + head
        if hide and not plain:
            head = vec + aes(derive(0), vec, head)
        return head + (data or b"")

    def record(kind, body):
        body = num(kind) + body
        return num(len(body)) + body

    def start(i):
        out = b"Rar!\x1a\x07\x01\x00"
        if hide:
            out += block(4, 0, num(0) + num(1) + bytes([lg2]) + salt + check(), plain=True)
        return out + block(1, 0, num((1 if split else 0) | (2 if i else 0)) + (num(i) if i else b""))

    volumes, out = [], start(0)
    for name, what in entries:
        raw, extra, data = name.encode("utf-8"), b"", what
        if isinstance(what, tuple):
            how, other = what
            data = b""
            extra = record(5, num({"link": 1, "same": 4}[how]) + num(0) + num(len(other)) + other.encode())
        size, crc = len(data), zlib.crc32(data)
        if password and data:
            mac = hmac.new(derive(16), struct.pack("<I", crc), hashlib.sha256).digest()
            crc = 0
            for (x,) in struct.iter_unpack("<I", mac):
                crc ^= x
            extra = record(1, num(0) + num(3) + bytes([lg2]) + salt + vec + check())
            data = aes(derive(0), vec, data)
        # 属性(Unix)、検査値、圧縮なし
        body = num(4) + num(size) + num(0o100644) + struct.pack("<I", crc) + num(0) + num(1) + num(len(raw)) + raw
        pieces = [data[i:i + split] for i in range(0, len(data), split)] if split and data else [data]
        for i, piece in enumerate(pieces):
            out += block(2, (8 if i else 0) | (16 if i < len(pieces) - 1 else 0), body, extra, piece)
            if i < len(pieces) - 1:
                volumes.append(out + block(5, 0, num(1)))
                out = start(len(volumes))
    out += block(5, 0, num(0))
    return volumes + [out] if split else out


def rar3(entries, password=None, hide=False, split=None):
    """無圧縮の古い形のRAR(3.x)。引数は rar5 と同じ。"""
    salt, key = b"saltsalt", None
    if password:
        seed, h, vec = password.encode("utf-16-le") + salt, hashlib.sha1(), b""
        for i in range(1 << 18):
            h.update(seed + struct.pack("<I", i)[:3])
            if i % (1 << 14) == 0:
                vec += h.digest()[19:]
        key = struct.pack("<4I", *struct.unpack(">4I", h.digest()[:16]))

    def block(kind, flags, body, plain=False):
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        head = struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head
        return salt + aes(key, vec, head) if hide and not plain else head

    start = b"Rar!\x1a\x07\x00" + block(0x73, (0x11 if split else 0) | (0x80 if hide else 0), b"\0" * 6, plain=True)
    volumes, out = [], start
    for name, data in entries:
        raw, size, crc = name.encode("ascii"), len(data), zlib.crc32(data)
        data = aes(key, vec, data) if password else data
        pieces = [data[i:i + split] for i in range(0, len(data), split)] if split else [data]
        for i, piece in enumerate(pieces):
            more = i < len(pieces) - 1
            flags = 0x8000 | (1 if i else 0) | (2 if more else 0) | (0x404 if password else 0)
            out += block(0x74, flags, struct.pack("<IIBIIBBHI", len(piece), size, 3, crc, 0x5A21A000, 29, 0x30, len(raw), 0o100644) + raw + (salt if password else b"")) + piece
            if more:
                volumes.append(out + block(0x7B, 0x4001, b""))
                out = start
    out += block(0x7B, 0x4000, b"")
    return volumes + [out] if split else out


def tarred(files, how="gz"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:" + how) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unitypackage(files):
    """Unityでまとめたファイルのまね。番号のフォルダに、中身と本当の名前が別々に入る。"""
    out = {}
    for i, (name, data) in enumerate(files.items()):
        out["%032x/asset" % i] = data
        out["%032x/asset.meta" % i] = b"guid: x"
        out["%032x/pathname" % i] = name.encode("utf-8") + b"\n00"
    return tarred(out)


def lzh(files):
    """無圧縮のLZH。名前はシフトJIS(昔の日本の配布物と同じ)。"""
    out = b""
    for name, data in files.items():
        crc = 0
        for b in data:
            crc ^= b
            for _ in range(8):
                crc = crc >> 1 ^ (0xA001 if crc & 1 else 0)
        raw = name.encode("cp932")
        body = b"-lh0-" + struct.pack("<IIIBBB", len(data), len(data), 0x5A21A000, 0x20, 0, len(raw)) + raw + struct.pack("<H", crc)
        out += bytes([len(body), sum(body) & 255]) + body + data
    return out + b"\0"


def cut(data, size):
    return [data[i:i + size] for i in range(0, len(data), size)]


def split_zip(files, size):
    """.z01 と .zip に分かれたZIP。[.z01, .z02, ..., .zip]"""
    data = bytearray(b"PK\x07\x08" + zipped(files))
    at = data.rfind(b"PK\x05\x06")
    count, cd_size, cd = struct.unpack("<HII", data[at + 10:at + 20])
    cd += 4
    size = max(size, 1)
    p = cd
    for _ in range(count):
        n, e, c = struct.unpack("<HHH", data[p + 28:p + 34])
        offset = struct.unpack("<I", data[p + 42:p + 46])[0] + 4
        data[p + 34:p + 36] = struct.pack("<H", offset // size)
        data[p + 42:p + 46] = struct.pack("<I", offset % size)
        p += 46 + n + e + c
    last = cd // size  # 目次から後ろは、最後の部分に入れる
    data[at + 4:at + 8] = struct.pack("<HH", last, last)
    data[at + 16:at + 20] = struct.pack("<I", cd % size)
    return [bytes(data[i * size:(i + 1) * size]) for i in range(last)] + [bytes(data[last * size:])]
