// 別の形式での書き出しと、面を減らして軽くする機能。元のファイルも、ライブラリの中のファイルも変えない。
import * as THREE from 'three';
import { fill, h, toast } from './dom.js';
import { bytes, count } from './formats.js';
import { loadModel } from './loaders.js';
import { Z_UP } from './formats.js';

const mod = (dir, name) => import(`../vendor/three/jsm/${dir}/${name}.js`);
export const KINDS = {
  glb: ['GLB', '色・画像・動きも入る。ゲームやWebで使いやすい'], usdz: ['USDZ', 'iPhoneやMacのプレビューで開ける。動きは入らない'],
  stl: ['STL', '形だけ。3Dプリント用'], obj: ['OBJ', '形だけ。ほとんどのソフトで開ける'], ply: ['PLY', '形と、点ごとの色'],
};

/** 面の数を ratio(0〜1)まで減らす。輪郭が崩れすぎるところで止まる。 */
export async function lighten(object, ratio) {
  if (ratio >= 1) return;
  const { MeshoptSimplifier } = await mod('libs', 'meshopt_simplifier.module'), { mergeVertices } = await mod('utils', 'BufferGeometryUtils');
  await MeshoptSimplifier.ready;
  const seen = new Map();
  object.traverse(o => {
    if (!o.isMesh || !o.geometry.attributes.position) return;
    if (!seen.has(o.geometry)) {
      let g = o.geometry.clone();
      if (!g.index) { if (g.attributes.normal) g.deleteAttribute('normal'); g = mergeVertices(g); }
      const p = g.attributes.position, flat = new Float32Array(p.count * 3), v = new THREE.Vector3();
      for (let i = 0; i < p.count; i++) v.fromBufferAttribute(p, i).toArray(flat, i * 3);
      const from = Uint32Array.from(g.index.array), groups = g.groups.length ? g.groups : [{ start: 0, count: from.length, materialIndex: 0 }], out = [];
      const next = [];
      for (const { start, count: n, materialIndex } of groups) {
        const part = from.subarray(start, Math.min(start + n, from.length));
        const [got] = part.length > 36 ? MeshoptSimplifier.simplify(part, flat, 3, Math.max(12, Math.floor(part.length * ratio / 3) * 3), 0.2) : [part];
        next.push({ start: out.length, count: got.length, materialIndex });
        for (const i of got) out.push(i);
      }
      // 使わなくなった点を捨てる
      const to = new Map(), keep = [];
      for (const i of out) if (!to.has(i)) { to.set(i, keep.length); keep.push(i); }
      const small = new THREE.BufferGeometry();
      for (const [name, a] of Object.entries(g.attributes)) {
        const array = new a.array.constructor(keep.length * a.itemSize), b = new THREE.BufferAttribute(array, a.itemSize, a.normalized);
        keep.forEach((i, k) => { for (let c = 0; c < a.itemSize; c++) array[k * a.itemSize + c] = a.isInterleavedBufferAttribute ? a.data.array[i * a.data.stride + a.offset + c] : a.array[i * a.itemSize + c]; });
        small.setAttribute(name, b);
      }
      small.setIndex(out.map(i => to.get(i)));
      if (g.groups.length) next.forEach(x => small.addGroup(x.start, x.count, x.materialIndex));
      if (!small.attributes.normal) small.computeVertexNormals();
      seen.set(o.geometry, small);
    }
    o.geometry = seen.get(o.geometry);
    o.morphTargetInfluences = undefined; o.morphTargetDictionary = undefined;
  });
}

const parts = object => { const out = []; object.traverse(o => { if (o.isMesh) out.push(o); }); return out; };
/** 画像を作れる状態のブラウザーか(まれに、作れない状態になることがある)。 */
const canPaint = () => new Promise(ok => {
  const c = document.createElement('canvas');
  if (!c.getContext('2d')) { ok(false); return; }
  c.width = c.height = 4;
  c.toBlob(b => ok(Boolean(b)));
});
const triangles = object => { let n = 0; object.traverse(o => { if (o.isMesh) n += (o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3; }); return Math.round(n); };

/** options: { kind, ratio, scale, longest, up } 戻り値: { data, triangles, size } */
export async function convertModel(item, { kind = 'glb', ratio = 1, scale = 1, longest = 0, up = 'y' } = {}, renderer) {
  const { object, animations } = await loadModel(item, { renderer });
  let grains = false;
  object.traverse(o => { grains ||= Boolean(o.userData.splats); });
  if (grains) throw new Error('写真から作った粒の立体は、面がないので書き出せません。');
  const from = item.view?.up ?? (Z_UP.has(item.converted || item.ext) ? 'z' : 'y'), turn = new THREE.Group(), root = new THREE.Group();
  await lighten(object, ratio);
  turn.add(object); root.add(turn);
  const angle = { y: 0, z: -Math.PI / 2, '-y': Math.PI, '-z': Math.PI / 2 };
  turn.rotation.x = (angle[from] ?? 0) + (up === 'z' ? Math.PI / 2 : 0);
  root.updateMatrixWorld(true);
  const size = new THREE.Box3().setFromObject(root).getSize(new THREE.Vector3());
  root.scale.setScalar(longest > 0 ? longest / Math.max(size.x, size.y, size.z, 1e-9) : scale);
  root.updateMatrixWorld(true);
  if (kind !== 'glb') {
    // GLB以外は、絵の付いた面だけを、扱える材質にそろえて渡す。
    object.traverse(o => {
      if (!o.isMesh) return;
      const fix = m => (m.isMeshStandardMaterial ? m : new THREE.MeshStandardMaterial({ name: m.name, color: m.color ?? 0xffffff, map: m.map ?? null, side: m.side, opacity: m.opacity, transparent: m.transparent }));
      o.material = Array.isArray(o.material) ? o.material.map(fix) : fix(o.material);
    });
  }
  if (kind === 'glb' || kind === 'usdz') {
    if (parts(root).some(o => [o.material].flat().some(m => m.map)) && !await canPaint()) throw new Error('このブラウザーでは、画像の付いたモデルを書き出せませんでした。ブラウザーを開き直すか、Chromeで試してください。STL・OBJ・PLYなら書き出せます。');
    // 圧縮された画像は、そのままでは書き出せないので、普通の画像に戻す。
    const done = new Map();
    for (const o of parts(root)) for (const m of [o.material].flat()) for (const [k, v] of Object.entries(m)) {
      if (!v?.isCompressedTexture) continue;
      if (!done.has(v)) done.set(v, (await mod('utils', 'WebGLTextureUtils')).decompress(v, 4096, renderer));
      m[k] = done.get(v);
    }
  }
  let data;
  if (kind === 'glb') data = await new (await mod('exporters', 'GLTFExporter')).GLTFExporter().parseAsync(root, { binary: true, animations, onlyVisible: true });
  else if (kind === 'stl') data = new (await mod('exporters', 'STLExporter')).STLExporter().parse(root, { binary: true });
  else if (kind === 'obj') data = new (await mod('exporters', 'OBJExporter')).OBJExporter().parse(root);
  else if (kind === 'ply') data = await new Promise((ok, no) => { import('../vendor/three/jsm/exporters/PLYExporter.js').then(m => { const r = new m.PLYExporter().parse(root, ok, { binary: true }); if (r === null) no(new Error('書き出せる面がありません。')); }, no); });
  else data = await new (await mod('exporters', 'USDZExporter')).USDZExporter().parseAsync(root);
  const made = triangles(root);
  if (!made) throw new Error('書き出せる面がありません(線や点だけのモデルです)。');
  return { data, triangles: made, size: new THREE.Box3().setFromObject(root).getSize(size).toArray() };
}

export const safeName = s => s.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').trim().slice(0, 80) || 'model';

function save(blob, name) {
  const a = h('a', { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

/** 書き出しの小窓。複数のときは1つのZIPにまとめる。 */
export function openOutput(items) {
  const v = { kind: 'glb', ratio: 1, size: 'same', number: 100, up: 'y' };
  const box = h('dialog', {}), body = h('div', { class: 'stack' });
  const total = items.reduce((a, i) => a + (i.stats.triangles ?? 0), 0), note = h('p', { class: 'small soft' }), about = h('p', { class: 'small soft' });
  const number = h('input', { type: 'number', min: 0.0001, step: 'any', value: 100, style: 'width:110px', 'aria-label': '大きさの数値', oninput: e => { v.number = Number(e.target.value); } });
  const show = () => { about.textContent = KINDS[v.kind][1]; note.textContent = v.ratio < 1 ? `面をおよそ${count(Math.round(total * v.ratio))}まで減らします(元は${count(total)})。形が崩れるところまでは減らしません。` : `面の数はそのままです(${count(total)})。`; number.hidden = v.size === 'same'; };
  const choice = (key, label, list) => h('label', { class: 'field' }, h('span', {}, label), h('select', { onchange: e => { v[key] = e.target.value; if (key === 'kind') { up.value = v.up = v.kind === 'stl' ? 'z' : 'y'; } show(); } }, list.map(([k, t]) => h('option', { value: k, selected: v[key] === k }, t))));
  const up = h('select', { onchange: e => { v.up = e.target.value; } }, h('option', { value: 'y' }, 'Y(ゲーム・Webで多い)'), h('option', { value: 'z' }, 'Z(3Dプリント・CADで多い)'));
  const run = async () => {
    if (v.size !== 'same' && !(v.number > 0)) { toast('大きさの数値を入れてください。'); return; }
    const files = {}, bad = [], options = { kind: v.kind, ratio: v.ratio, up: v.up, scale: v.size === 'scale' ? v.number : 1, longest: v.size === 'longest' ? v.number : 0 };
    let last = null, renderer;
    try { renderer = new THREE.WebGLRenderer({ canvas: document.createElement('canvas') }); } catch { /* 圧縮された画像がなければ、なくても書き出せる */ }
    for (const [n, item] of items.entries()) {
      fill(body, h('h2', {}, `書き出しています(${n + 1} / ${items.length})`), h('progress', { value: n, max: items.length }));
      try {
        last = await convertModel(item, options, renderer);
        let name = safeName(item.name), k = 2;
        while (files[`${name}.${v.kind}`]) name = `${safeName(item.name)} (${k++})`;
        files[`${name}.${v.kind}`] = typeof last.data === 'string' ? new TextEncoder().encode(last.data) : new Uint8Array(last.data.buffer ?? last.data);
      } catch (e) { bad.push(`${item.name}: ${e?.message ?? e}`); }
    }
    renderer?.dispose();
    const names = Object.keys(files);
    if (names.length === 1) save(new Blob([files[names[0]]]), names[0]);
    else if (names.length) { const { zipSync } = await mod('libs', 'fflate.module'); save(new Blob([zipSync(files, { level: 1 })]), `フィギュアボックスから${names.length}件.zip`); }
    fill(body, h('h2', {}, names.length ? `${names.length}件を書き出しました` : '書き出せませんでした'),
      names.length > 0 && h('p', {}, `ダウンロードフォルダに入ります。${names.length === 1 ? `${bytes(files[names[0]].length)}、${count(last.triangles)}面、大きさ ${last.size.map(x => x.toLocaleString('ja-JP', { maximumSignificantDigits: 4 })).join(' × ')}` : ''}`),
      bad.length > 0 && h('ul', { class: 'list' }, bad.map(b => h('li', {}, b))),
      h('p', { class: 'small soft' }, '形を変えても、元のモデルのライセンスはそのまま続きます。'),
      h('div', { class: 'row end' }, h('button', { class: 'primary', onclick: () => box.close() }, '閉じる')));
  };
  fill(body, h('h2', {}, items.length === 1 ? `「${items[0].name}」を別の形式で書き出す` : `${items.length}件を別の形式で書き出す`),
    choice('kind', '形式', Object.entries(KINDS).map(([k, [t]]) => [k, t])), about,
    h('label', { class: 'field' }, h('span', {}, '軽くする(面を減らす)'), h('input', { type: 'range', min: 2, max: 100, value: 100, 'aria-label': '残す面の割合', oninput: e => { v.ratio = Number(e.target.value) / 100; show(); } })), note,
    h('div', { class: 'row' }, choice('size', '大きさ', [['same', 'そのまま'], ['scale', '倍率を決める'], ['longest', '一番長い辺の長さを決める']]), number),
    h('label', { class: 'field' }, h('span', {}, '上の向き'), up),
    h('div', { class: 'row end' }, h('button', { onclick: () => box.close() }, 'やめる'), h('button', { class: 'primary', onclick: run }, '書き出す')));
  show();
  box.append(body); box.addEventListener('close', () => box.remove());
  document.body.append(box); box.showModal();
  return box;
}
