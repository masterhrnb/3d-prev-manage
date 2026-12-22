// CADなどの特別な形式を読む作業場。大きな読み込み部品は画面から切り離して、ここでだけ動かす。
// 受け取る: { kind, url, name }  返す: { parts: [{name, color, position, normal, index, matrix}] } か { glb } か { error }
/* global importScripts, occtimportjs, rhino3dm, assimpjs, WebIFC */
'use strict';
const at = p => new URL('../vendor/' + p, self.location.href).href;
const once = {};
const load = (key, file, start) => once[key] ??= (importScripts(at(file)), start());

/** 同じ色の部品を1つにまとめる。細かい部品が何千もあるCADでも、軽く描けるようにするため。 */
function merge(pieces) {
  const by = new Map();
  for (const p of pieces) {
    const key = (p.color ?? []).map(x => x.toFixed(3)).join();
    by.get(key)?.push(p) ?? by.set(key, [p]);
  }
  return [...by.values()].map(list => {
    const nv = list.reduce((a, p) => a + p.position.length, 0), ni = list.reduce((a, p) => a + p.index.length, 0);
    const position = new Float32Array(nv), index = new Uint32Array(ni), normal = list.every(p => p.normal) ? new Float32Array(nv) : null;
    let v = 0, i = 0;
    for (const p of list) {
      const m = p.matrix, n = p.position.length;
      if (m) {
        // 列ごとに並んだ4×4の行列
        for (let k = 0; k < n; k += 3) {
          const [x, y, z] = [p.position[k], p.position[k + 1], p.position[k + 2]];
          position[v + k] = m[0] * x + m[4] * y + m[8] * z + m[12];
          position[v + k + 1] = m[1] * x + m[5] * y + m[9] * z + m[13];
          position[v + k + 2] = m[2] * x + m[6] * y + m[10] * z + m[14];
          if (normal) {
            const [a, b, c] = [p.normal[k], p.normal[k + 1], p.normal[k + 2]];
            const nx = m[0] * a + m[4] * b + m[8] * c, ny = m[1] * a + m[5] * b + m[9] * c, nz = m[2] * a + m[6] * b + m[10] * c, l = Math.hypot(nx, ny, nz) || 1;
            normal[v + k] = nx / l; normal[v + k + 1] = ny / l; normal[v + k + 2] = nz / l;
          }
        }
      } else { position.set(p.position, v); normal?.set(p.normal, v); }
      for (let k = 0; k < p.index.length; k++) index[i + k] = p.index[k] + v / 3;
      v += n; i += p.index.length;
    }
    return { name: list[0].name ?? '', color: list[0].color ?? null, position, normal, index };
  });
}

async function cad(data, kind) {
  const occt = await load('occt', 'occt/occt-import-js.js', () => occtimportjs({ locateFile: f => at('occt/' + f) }));
  const how = { linearUnit: 'millimeter', linearDeflectionType: 'bounding_box_ratio', linearDeflection: 0.001, angularDeflection: 0.4 };
  const files = kind === 'fcstd' ? await breps(data) : [data];
  const read = { step: 'ReadStepFile', iges: 'ReadIgesFile', brep: 'ReadBrepFile', fcstd: 'ReadBrepFile' }[kind];
  const pieces = [];
  for (const one of files) {
    const r = occt[read](one, how);
    if (!r?.success) { if (files.length > 1) continue; throw new Error('CADの形を読めませんでした。'); }
    for (const m of r.meshes) {
      const position = Float32Array.from(m.attributes.position.array), normal = m.attributes.normal ? Float32Array.from(m.attributes.normal.array) : null;
      const index = Uint32Array.from(m.index.array), groups = new Map();
      for (const f of m.brep_faces ?? []) {
        const key = f.color?.join() ?? '';
        (groups.get(key) ?? groups.set(key, { color: f.color, at: [] }).get(key)).at.push(f);
      }
      if (groups.size < 2) pieces.push({ name: m.name, color: m.color ?? groups.values().next().value?.color, position, normal, index });
      else for (const g of groups.values()) pieces.push({ name: m.name, color: g.color ?? m.color, position, normal, index: Uint32Array.from(g.at.flatMap(f => Array.from(index.subarray(f.first * 3, (f.last + 1) * 3)))) });
    }
  }
  // IGESでは、色を決めていない部品が真っ黒になる。
  for (const p of pieces) if (kind === 'iges' && p.color && !p.color[0] && !p.color[1] && !p.color[2]) p.color = null;
  return merge(pieces);
}

/** FreeCADのファイルはZIPで、中に部品ごとの形(BREP)が入っている。 */
async function breps(data) {
  const { unzipSync, strFromU8 } = await import(at('three/jsm/libs/fflate.module.js'));
  const files = unzipSync(data, { filter: f => /\.(brp|xml)$/i.test(f.name) && f.originalSize < 5e8 });
  // 見えない設定の部品(組み立ての途中のもの)は出さない。
  const gui = files['GuiDocument.xml'] ? strFromU8(files['GuiDocument.xml']) : '', doc = files['Document.xml'] ? strFromU8(files['Document.xml']) : '';
  const hidden = new Set([...gui.matchAll(/<ViewProvider name="([^"]+)"[\s\S]*?<\/ViewProvider>/g)].filter(m => /name="Visibility"[^>]*>\s*<Bool value="false"/.test(m[0])).map(m => m[1]));
  const owner = new Map([...doc.matchAll(/<Object name="([^"]+)"[^>]*>([\s\S]*?)<\/Object>/g)].flatMap(m => [...m[2].matchAll(/file="([^"]+\.brp)"/gi)].map(f => [f[1], m[1]])));
  const names = Object.keys(files).filter(n => /\.brp$/i.test(n)), seen = names.filter(n => !hidden.has(owner.get(n)));
  const list = (seen.length ? seen : names).map(n => files[n]);
  if (!list.length) throw new Error('形のデータが入っていません。');
  return list;
}

async function ifc(data) {
  const api = await load('ifc', 'ifc/web-ifc-api-iife.js', async () => { const a = new WebIFC.IfcAPI(); a.SetWasmPath(at('ifc/'), true); await a.Init(undefined, true); return a; });
  const id = api.OpenModel(data, { COORDINATE_TO_ORIGIN: true });
  const pieces = [];
  api.StreamAllMeshes(id, mesh => {
    for (let i = 0; i < mesh.geometries.size(); i++) {
      const p = mesh.geometries.get(i), g = api.GetGeometry(id, p.geometryExpressID);
      const v = api.GetVertexArray(g.GetVertexData(), g.GetVertexDataSize()), index = Uint32Array.from(api.GetIndexArray(g.GetIndexData(), g.GetIndexDataSize()));
      const n = v.length / 6, position = new Float32Array(n * 3), normal = new Float32Array(n * 3);
      for (let k = 0; k < n; k++) for (let c = 0; c < 3; c++) { position[k * 3 + c] = v[k * 6 + c]; normal[k * 3 + c] = v[k * 6 + 3 + c]; }
      if (index.length) pieces.push({ color: [p.color.x, p.color.y, p.color.z, p.color.w], position, normal, index, matrix: p.flatTransformation });
      g.delete();
    }
  });
  api.CloseModel(id);
  return merge(pieces);
}

async function rhino(data) {
  const rh = await load('rhino', 'rhino/rhino3dm.js', () => rhino3dm({ locateFile: f => at('rhino/' + f) }));
  const doc = rh.File3dm.fromByteArray(data);
  if (!doc) throw new Error('3DMを開けませんでした。');
  const pieces = [], points = [], objects = doc.objects, byId = new Map(), hidden = new Set();
  const layers = doc.layers;
  for (let i = 0; i < layers.count; i++) if (layers.get(i).isVisible === false) hidden.add(layers.get(i).index);
  for (const o of objects) byId.set(String(o.id), o);
  const defs = doc.instanceDefinitions, defById = new Map();
  for (let i = 0; i < defs.count; i++) defById.set(String(defs.get(i).id), defs.get(i));
  let lost = 0;
  const times = (a, b) => { const o = new Array(16).fill(0); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k]; return o; };
  const color = a => {
    if (a.materialSource.value === rh.ObjectMaterialSource.MaterialFromObject.value && a.materialIndex >= 0) {
      const d = doc.materials.get(a.materialIndex)?.diffuseColor;
      if (d) return [d.r / 255, d.g / 255, d.b / 255, 1];
    }
    const c = a.drawColor(doc);
    return c && c.r + c.g + c.b > 0 ? [c.r / 255, c.g / 255, c.b / 255, 1] : null; // 黒は「色なし」の意味で使われる
  };
  const take = (mesh, a, matrix) => {
    if (!mesh) return false;
    const t = mesh.toThreejsBuffers(false);
    if (!t.index.length) return false;
    pieces.push({ name: a.name, color: color(a), position: Float32Array.from(t.position), normal: t.normal?.length ? Float32Array.from(t.normal) : null, index: Uint32Array.from(t.index), matrix });
    return true;
  };
  const add = (o, matrix, depth) => {
    const g = o.geometry, a = o.attributes, kind = g.objectType;
    if (!a.visible || hidden.has(a.layerIndex)) return;
    const T = rh.ObjectType, any = rh.MeshType.Any, is = t => kind.value === t.value;
    if (is(T.Mesh)) take(g, a, matrix);
    else if (is(T.Extrusion)) { if (!take(g.getMesh(any), a, matrix)) lost++; }
    else if (is(T.Brep)) {
      const faces = g.faces;
      let got = 0;
      for (let i = 0; i < faces.count; i++) got += take(faces.get(i).getMesh(any), a, matrix);
      if (!got) lost++;
    } else if (is(T.SubD)) { g.subdivide(3); if (!take(rh.Mesh.createFromSubDControlNet(g), a, matrix)) lost++; }
    else if (is(T.PointSet)) for (const x of g.toThreejsBuffers(false).position) points.push(x);
    else if (is(T.InstanceReference) && depth < 8) {
      const def = defById.get(String(g.parentIdefId)), m = Array.from(g.xform.toFloatArray(false));
      for (const id of def?.getObjectIds() ?? []) if (byId.has(String(id))) add(byId.get(String(id)), matrix ? times(matrix, m) : m, depth + 1);
    }
  };
  for (const o of byId.values()) if (!o.attributes.isInstanceDefinitionObject) add(o, null, 0);
  doc.delete?.();
  if (!pieces.length && points.length) return { points: Float32Array.from(points) };
  if (!pieces.length && lost) throw new Error('この3DMには、表示用の形が保存されていません。Rhinoで表示してから保存したものなら開けます。');
  return merge(pieces);
}

async function assimp(data, name, base) {
  const a = await load('assimp', 'assimp/assimpjs.js', () => assimpjs({ locateFile: f => at('assimp/' + f) }));
  const near = new Map();
  const get = file => {
    if (!near.has(file)) {
      let got = null;
      if (!/(^|\/)\.\.(\/|$)|^[a-z]+:|^\//i.test(file.replaceAll('\\', '/'))) {
        const x = new XMLHttpRequest();
        x.open('GET', base + file.replaceAll('\\', '/').split('/').map(encodeURIComponent).join('/'), false);
        x.responseType = 'arraybuffer';
        try { x.send(); if (x.status === 200) got = new Uint8Array(x.response); } catch { /* 無いものは無いまま進む */ }
      }
      near.set(file, got);
    }
    return near.get(file);
  };
  const r = a.ConvertFile(name, 'glb2', data, f => Boolean(get(f)), f => get(f) ?? new Uint8Array());
  if (!r.IsSuccess() || !r.FileCount()) throw new Error('この作り方のファイルは読めませんでした。');
  return Uint8Array.from(r.GetFile(0).GetContent());
}

self.onmessage = async ({ data: { kind, url, name } }) => {
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error('ファイルが見つかりません。');
    const data = new Uint8Array(await r.arrayBuffer());
    const base = url.slice(0, url.lastIndexOf('/') + 1);
    let out;
    if (kind === 'assimp') out = { glb: await assimp(data, name, base) };
    else {
      const got = kind === 'ifc' ? await ifc(data) : kind === '3dm' ? await rhino(data) : await cad(data, kind);
      out = Array.isArray(got) ? { parts: got } : got;
    }
    const buffers = [out.glb, out.points, ...(out.parts ?? []).flatMap(p => [p.position, p.normal, p.index])].filter(Boolean).map(x => x.buffer);
    self.postMessage(out, buffers);
  } catch (e) {
    self.postMessage({ error: typeof e === 'number' || /memory|unreachable|RuntimeError/.test(String(e)) ? '読み込みの途中で止まりました。壊れているか、大きすぎるファイルです。' : String(e?.message ?? e) });
  }
};
