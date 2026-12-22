// BLEND(Blenderのファイル)から、形・色・画像を取り出す。Blenderは要らない。
// ファイルの中に「どんな項目がどの順に並んでいるか」の表(SDNA)が入っているので、それを頼りに読む。
// 「あとから足される形」(モディファイアー)は、ミラー・配列・細分化だけを計算する。残りは名前を返して画面に出す。
import * as THREE from 'three';

const text = (u8, a, max) => { let e = a; while (e < a + max && u8[e]) e++; return new TextDecoder().decode(u8.subarray(a, e)); };

async function unpack(buf) {
  const u8 = new Uint8Array(buf);
  if (u8[0] === 0x1f && u8[1] === 0x8b) return new Uint8Array(await new Response(new Response(buf).body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
  if (u8[0] === 0x28 && u8[1] === 0xb5 && u8[2] === 0x2f && u8[3] === 0xfd) {
    const { decompress } = await import('../vendor/fzstd/index.mjs');
    return decompress(u8);
  }
  return u8;
}

class Blend {
  constructor(u8) {
    if (text(u8, 0, 7) !== 'BLENDER') throw new Error('BLENDの形ではありません。');
    const v = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
    let p = 12, big = false;
    this.u8 = u8; this.v = v;
    if (u8[7] === 0x31) { p = Number(text(u8, 7, 2)); this.ptr = 8; this.le = true; big = true; this.version = Number(text(u8, 13, 4)); }
    else { this.ptr = u8[7] === 0x2d ? 8 : 4; this.le = u8[8] === 0x76; this.version = Number(text(u8, 9, 3)); }
    this.blocks = []; this.ids = new Map(); this.groups = [];
    const head = big ? 32 : 16 + this.ptr;
    let dna = null;
    while (p + head <= u8.length) {
      const code = text(u8, p, 4), i32 = o => v.getInt32(p + o, this.le);
      const b = big ? { code, sdna: i32(4), old: this.#key(p + 8), size: Number(v.getBigInt64(p + 16, true)), count: Number(v.getBigInt64(p + 24, true)), p: p + head }
        : { code, size: i32(4), old: this.#key(p + 8), sdna: i32(8 + this.ptr), count: i32(12 + this.ptr), p: p + head };
      if (code === 'ENDB') break;
      if (b.size < 0 || b.p + b.size > u8.length) throw new Error('BLENDが途中で切れています。');
      if (code === 'DNA1') dna = b;
      else {
        // 'DATA' は、直前の本体(物・形・材質など)の持ち物。新しい版では、番号が本体の中でしか重ならないと決まっていない。
        if (code !== 'DATA' || !this.groups.length) { this.groups.push(new Map()); this.ids.set(b.old, b); }
        b.g = this.groups.length - 1;
        this.groups[b.g].set(b.old, b);
        this.blocks.push(b);
      }
      p = b.p + b.size;
    }
    if (!dna) throw new Error('BLENDの説明の表が見つかりません。');
    this.#dna(dna);
  }
  #key(p) { return this.ptr === 8 ? this.v.getBigUint64(p, this.le) : BigInt(this.v.getUint32(p, this.le)); }
  #dna(b) {
    const { u8, v, le } = this;
    let p = b.p + 4;
    const strings = () => { p += 4; const n = v.getInt32(p, le); p += 4; const out = []; for (let i = 0; i < n; i++) { const s = text(u8, p, 9999); out.push(s); p += new TextEncoder().encode(s).length + 1; } p = b.p + ((p - b.p + 3) & ~3); return out; };
    const names = strings(), types = strings();
    p += 4;
    const size = types.map((_, i) => v.getUint16(p + i * 2, le));
    p += types.length * 2; p = b.p + ((p - b.p + 3) & ~3) + 4;
    const n = v.getInt32(p, le); p += 4;
    this.structs = []; this.types = new Map();
    for (let i = 0; i < n; i++) {
      const s = { name: types[v.getUint16(p, le)], fields: new Map() }, count = v.getUint16(p + 2, le);
      s.size = size[v.getUint16(p, le)]; p += 4;
      let o = 0;
      for (let k = 0; k < count; k++, p += 4) {
        const t = v.getUint16(p, le), raw = names[v.getUint16(p + 2, le)], ptr = /^\(?\*/.test(raw);
        const dims = [...raw.matchAll(/\[(\d+)\]/g)].map(m => Number(m[1])), total = dims.reduce((a, x) => a * x, 1);
        const f = { type: types[t], ptr, o, total, size: ptr ? this.ptr : size[t], array: dims.length > 0 };
        s.fields.set(raw.replace(/^\(?\**|\[.*|\)\(.*/g, ''), f);
        o += f.size * total;
      }
      this.structs.push(s); this.types.set(s.name, s);
    }
  }
  find(key, g) { return key ? this.groups[g].get(key) ?? this.ids.get(key) : null; }
  /** そのデータを、名前で読める形にする。gは持ち主の番号。 */
  one(type, p, g) { const s = typeof type === 'string' ? this.types.get(type) : type; return s && new Item(this, s, p, g); }
  list(code) { return this.blocks.filter(b => b.code === code).map(b => this.one(this.structs[b.sdna], b.p, b.g)); }
  /** アドレスの指す先。type を渡すと、その種類として読む。 */
  follow(key, type, g) {
    const b = this.find(key, g);
    if (!b) return null;
    // かたまり自身が種類を知っている。知らないとき(ただのデータ)だけ、指す側の種類で読む。
    const own = this.structs[b.sdna], want = this.types.get(type);
    return this.one(want && b.size >= want.size && (!b.sdna || own.size > b.size) ? want : own, b.p, b.g);
  }
  chain(list) {
    const out = [], seen = new Set();
    let key = list?.key('first');
    while (key && !seen.has(key)) { seen.add(key); const it = this.follow(key, undefined, list.g); if (!it) break; out.push(it); key = it.key('next') ?? it.sub('modifier')?.key('next'); }
    return out;
  }
}

class Item {
  constructor(file, s, p, g) { this.f = file; this.s = s; this.p = p; this.g = g; }
  has(n) { return this.s.fields.has(n); }
  get(n, d = 0) {
    const f = this.s.fields.get(n), { v, le, u8 } = this.f;
    if (!f || f.ptr) return d;
    const p = this.p + f.o;
    if (f.type === 'char' && f.array) return text(u8, p, f.total);
    const read = { float: o => v.getFloat32(p + o, le), double: o => v.getFloat64(p + o, le), int: o => v.getInt32(p + o, le), short: o => v.getInt16(p + o, le), ushort: o => v.getUint16(p + o, le),
      char: o => u8[p + o], uchar: o => u8[p + o], int8_t: o => v.getInt8(p + o), int64_t: o => Number(v.getBigInt64(p + o, le)) }[f.type];
    if (!read) return d;
    return f.array ? Array.from({ length: f.total }, (_, i) => read(i * f.size)) : read(0);
  }
  sub(n) { const f = this.s.fields.get(n); return f && !f.ptr ? this.f.one(f.type, this.p + f.o, this.g) : null; }
  key(n) { const f = this.s.fields.get(n); if (!f?.ptr) return undefined; const p = this.p + f.o; return this.f.ptr === 8 ? this.f.v.getBigUint64(p, this.f.le) : BigInt(this.f.v.getUint32(p, this.f.le)); }
  go(n) { const f = this.s.fields.get(n); return f?.ptr ? this.f.follow(this.key(n), f.type, this.g) : null; }
  raw(n) { const b = this.f.find(this.key(n), this.g); return b ? this.f.u8.subarray(b.p, b.p + b.size) : null; }
  /** 同じ種類が続けて並ぶ場所を、1つずつ読む。 */
  many(n, count) {
    const f = this.s.fields.get(n), b = this.f.find(this.key(n), this.g), s = this.f.types.get(f?.type);
    return b && s ? Array.from({ length: Math.min(count, Math.floor(b.size / s.size)) }, (_, i) => this.f.one(s, b.p + i * s.size, b.g)) : [];
  }
  pointers(n, count) {
    const b = this.f.find(this.key(n), this.g), out = [];
    for (let i = 0; b && i < count && (i + 1) * this.f.ptr <= b.size; i++) out.push(this.f.ptr === 8 ? this.f.v.getBigUint64(b.p + i * 8, this.f.le) : BigInt(this.f.v.getUint32(b.p + i * 4, this.f.le)));
    return out;
  }
  get id() { return (this.sub('id')?.get('name', '') ?? '').slice(2); }
}

const floats = (u8, v, le) => { const d = new DataView(u8.buffer, u8.byteOffset, u8.byteLength), out = new Float32Array(u8.byteLength >> 2); for (let i = 0; i < out.length; i++) out[i] = d.getFloat32(i * 4, le); return out; };
const ints = (u8, v, le) => { const d = new DataView(u8.buffer, u8.byteOffset, u8.byteLength), out = new Int32Array(u8.byteLength >> 2); for (let i = 0; i < out.length; i++) out[i] = d.getInt32(i * 4, le); return out; };

/** 面ごとの角の並び。{ co, corners, starts, mats, smooth, uv, color } にそろえる。版によって置き方が大きく違う。 */
function readMesh(m) {
  const f = m.f, le = f.le, attrs = {};
  const store = m.sub('attribute_storage');
  if (store) {
    const list = store.many('dna_attributes', store.get('dna_attributes_num'));
    for (const a of list) {
      const name = a.raw('name'), data = f.find(a.key('data'), m.g), arr = data && f.one('AttributeArray', data.p, data.g);
      if (!name || !arr) continue;
      const n = text(name, 0, 200), bytes = arr.raw('data');
      if (bytes) attrs[n] = { bytes, type: a.get('data_type'), domain: a.get('domain'), single: a.get('storage_type') === 1 };
    }
  }
  for (const [where, domain] of [['vdata', 0], ['pdata', 2], ['ldata', 3]]) {
    const cd = m.sub(where);
    for (const l of cd?.many('layers', cd.get('totlayer')) ?? []) {
      const bytes = l.raw('data'), n = l.get('name', '') || `#${l.get('type')}`;
      if (bytes) attrs[n] ??= { bytes, cd: l.get('type'), domain };
    }
  }
  let co, corners, starts, mats = null, smooth = null, uv = null, color = null;
  const nv = m.get('totvert'), np = m.get('totpoly'), nl = m.get('totloop');
  const step = (name, field, count, unit) => {
    // 決まった大きさの組が並んでいる所から、1つの項目だけを抜き出す。
    const s = f.types.get(field.of), b = f.find(m.key(name), m.g);
    if (!s || !b) return null;
    const at = s.fields.get(field.name), out = unit === 'f' ? new Float32Array(count * at.total) : new Int32Array(count * at.total);
    for (let i = 0; i < count; i++) for (let k = 0; k < at.total; k++) {
      const p = b.p + i * s.size + at.o + k * at.size;
      out[i * at.total + k] = unit === 'f' ? f.v.getFloat32(p, le) : at.size === 4 ? f.v.getInt32(p, le) : at.size === 2 ? f.v.getInt16(p, le) : f.u8[p];
    }
    return out;
  };
  co = attrs.position ? floats(attrs.position.bytes, f.v, le) : step('mvert', { of: 'MVert', name: 'co' }, nv, 'f');
  if (!co) return null;
  if (np && (attrs['.corner_vert'] || m.key('mloop'))) {
    corners = attrs['.corner_vert'] ? ints(attrs['.corner_vert'].bytes, f.v, le) : step('mloop', { of: 'MLoop', name: 'v' }, nl);
    const offsets = m.raw('poly_offset_indices');
    if (offsets) starts = ints(offsets, f.v, le);
    else {
      const s = step('mpoly', { of: 'MPoly', name: 'loopstart' }, np), t = step('mpoly', { of: 'MPoly', name: 'totloop' }, np);
      if (!s) return null;
      starts = new Int32Array(np + 1);
      const order = [];
      for (let i = 0; i < np; i++) { starts[i + 1] = starts[i] + t[i]; for (let k = 0; k < t[i]; k++) order.push(s[i] + k); }
      if (order.some((x, i) => x !== i)) return null;
      mats = step('mpoly', { of: 'MPoly', name: 'mat_nr' }, np);
      smooth = step('mpoly', { of: 'MPoly', name: 'flag' }, np)?.map(x => x & 1);
    }
    if (attrs.material_index) mats = ints(attrs.material_index.bytes, f.v, le);
    if (attrs.sharp_face) smooth = Int32Array.from(attrs.sharp_face.bytes, x => (x ? 0 : 1));
    else smooth ??= new Int32Array(np).fill(offsets ? 1 : 0);
    const flat = Object.entries(attrs).filter(([, a]) => a.domain === 3);
    const active = [m.raw('default_uv_map_attribute'), m.raw('active_uv_map_attribute')].filter(Boolean).map(x => text(x, 0, 200));
    const uvs = flat.filter(([n, a]) => a.cd === 49 || (a.type === 6 && a.cd === undefined) && !n.startsWith('.'));
    const picked = uvs.find(([n]) => active.includes(n)) ?? uvs[0];
    if (picked) uv = floats(picked[1].bytes, f.v, le);
    else {
      const old = flat.find(([, a]) => a.cd === 16), s = f.types.get('MLoopUV');
      if (old && s) { const d = floats(old[1].bytes, f.v, le), k = s.size / 4; uv = new Float32Array(nl * 2); for (let i = 0; i < nl; i++) { uv[i * 2] = d[i * k]; uv[i * 2 + 1] = d[i * k + 1]; } }
    }
    if (uv && uv.length < nl * 2) uv = null;
  } else {
    // 2.62より前: 三角か四角の面
    const nf = m.get('totface'), s = f.types.get('MFace');
    if (!nf || !s) return null;
    const v = ['v1', 'v2', 'v3', 'v4'].map(n => step('mface', { of: 'MFace', name: n }, nf)), mat = step('mface', { of: 'MFace', name: 'mat_nr' }, nf), flag = step('mface', { of: 'MFace', name: 'flag' }, nf);
    if (!v[0]) return null;
    const tf = f.types.get('MTFace') && step('mtface', { of: 'MTFace', name: 'uv' }, nf, 'f');
    const c = [], at = [0], t = [];
    for (let i = 0; i < nf; i++) { const n = v[3][i] ? 4 : 3; for (let k = 0; k < n; k++) { c.push(v[k][i]); if (tf) t.push(tf[i * 8 + k * 2], tf[i * 8 + k * 2 + 1]); } at.push(c.length); }
    corners = Int32Array.from(c); starts = Int32Array.from(at); mats = mat; smooth = flag.map(x => x & 1); uv = tf ? Float32Array.from(t) : null;
  }
  if (corners.length < starts[starts.length - 1] || corners.some(x => x < 0 || x * 3 + 2 >= co.length)) return null;
  return { co, corners, starts, mats, smooth, uv, color };
}

// ---------- あとから足される形 ----------

function mirror(g, axis, matrix) {
  const nv = g.co.length / 3, np = g.starts.length - 1, nl = g.starts[np];
  const co = new Float32Array(nv * 6), p = new THREE.Vector3(), flip = new THREE.Matrix4().makeScale(axis === 0 ? -1 : 1, axis === 1 ? -1 : 1, axis === 2 ? -1 : 1);
  const m = matrix ? matrix.clone().multiply(flip).multiply(matrix.clone().invert()) : flip;
  co.set(g.co);
  for (let i = 0; i < nv; i++) p.fromArray(g.co, i * 3).applyMatrix4(m).toArray(co, (nv + i) * 3);
  const corners = new Int32Array(nl * 2), starts = new Int32Array(np * 2 + 1), uv = g.uv && new Float32Array(nl * 4);
  corners.set(g.corners.subarray(0, nl)); starts.set(g.starts); uv?.set(g.uv.subarray(0, nl * 2));
  for (let i = 0; i < np; i++) {
    const [a, b] = [g.starts[i], g.starts[i + 1]];
    starts[np + i + 1] = nl + b;
    for (let k = a; k < b; k++) { const from = b - 1 - (k - a); corners[nl + k] = g.corners[from] + nv; if (uv) { uv[(nl + k) * 2] = g.uv[from * 2]; uv[(nl + k) * 2 + 1] = g.uv[from * 2 + 1]; } }
  }
  const twice = x => x && Int32Array.from({ length: np * 2 }, (_, i) => x[i % np]);
  return weld({ ...g, co, corners, starts, uv, mats: twice(g.mats), smooth: twice(g.smooth) }, 1e-3);
}

/** ミラーの継ぎ目など、同じ場所にある点を1つにする。 */
function weld(g, near) {
  const at = new Map(), nv = g.co.length / 3, to = new Int32Array(nv), kept = [];
  for (let i = 0; i < nv; i++) {
    const key = [0, 1, 2].map(k => Math.round(g.co[i * 3 + k] / near)).join();
    if (!at.has(key)) { at.set(key, kept.length); kept.push(i); }
    to[i] = at.get(key);
  }
  const co = new Float32Array(kept.length * 3);
  kept.forEach((i, n) => { for (let k = 0; k < 3; k++) co[n * 3 + k] = g.co[i * 3 + k]; });
  return { ...g, co, corners: g.corners.map(x => to[x]) };
}

function repeat(g, count, step) {
  const nv = g.co.length / 3, np = g.starts.length - 1, nl = g.starts[np];
  const co = new Float32Array(nv * 3 * count), corners = new Int32Array(nl * count), starts = new Int32Array(np * count + 1), uv = g.uv && new Float32Array(nl * 2 * count);
  const m = new THREE.Matrix4(), p = new THREE.Vector3();
  for (let c = 0; c < count; c++) {
    for (let i = 0; i < nv; i++) p.fromArray(g.co, i * 3).applyMatrix4(m).toArray(co, (c * nv + i) * 3);
    for (let i = 0; i < nl; i++) corners[c * nl + i] = g.corners[i] + c * nv;
    for (let i = 0; i < np; i++) starts[c * np + i + 1] = c * nl + g.starts[i + 1];
    uv?.set(g.uv.subarray(0, nl * 2), c * nl * 2);
    m.premultiply(step);
  }
  const all = x => x && Int32Array.from({ length: np * count }, (_, i) => x[i % np]);
  return { ...g, co, corners, starts, uv, mats: all(g.mats), smooth: all(g.smooth) };
}

/** なめらかに分ける(カトマル・クラーク法)。simple なら、丸めずに分けるだけ。 */
function subdivide(g, simple) {
  const nv = g.co.length / 3, np = g.starts.length - 1, nl = g.starts[np], edges = new Map(), list = [];
  const cornerEdge = new Int32Array(nl), centers = new Float32Array(np * 3);
  for (let f = 0; f < np; f++) {
    const a = g.starts[f], b = g.starts[f + 1];
    for (let k = a; k < b; k++) {
      const v = g.corners[k], w = g.corners[k + 1 < b ? k + 1 : a], key = v < w ? v * nv + w : w * nv + v;
      let e = edges.get(key);
      if (e === undefined) { e = list.length; edges.set(key, e); list.push({ v, w, faces: [] }); }
      list[e].faces.push(f); cornerEdge[k] = e;
      for (let c = 0; c < 3; c++) centers[f * 3 + c] += g.co[v * 3 + c] / (b - a);
    }
  }
  const ne = list.length, co = new Float32Array((nv + ne + np) * 3);
  co.set(g.co); co.set(centers, (nv + ne) * 3);
  const sumF = new Float32Array(nv * 3), nF = new Int32Array(nv), sumE = new Float32Array(nv * 3), nE = new Int32Array(nv), rim = new Float32Array(nv * 3), nR = new Int32Array(nv);
  list.forEach((e, i) => {
    for (let c = 0; c < 3; c++) {
      const mid = (g.co[e.v * 3 + c] + g.co[e.w * 3 + c]) / 2;
      co[(nv + i) * 3 + c] = !simple && e.faces.length === 2 ? (mid + (centers[e.faces[0] * 3 + c] + centers[e.faces[1] * 3 + c]) / 2) / 2 : mid;
      for (const v of [e.v, e.w]) { sumE[v * 3 + c] += mid; if (e.faces.length !== 2) rim[v * 3 + c] += mid; }
    }
    for (const v of [e.v, e.w]) { nE[v]++; if (e.faces.length !== 2) nR[v]++; }
  });
  for (let f = 0; f < np; f++) for (let k = g.starts[f]; k < g.starts[f + 1]; k++) { const v = g.corners[k]; nF[v]++; for (let c = 0; c < 3; c++) sumF[v * 3 + c] += centers[f * 3 + c]; }
  if (!simple) for (let v = 0; v < nv; v++) for (let c = 0; c < 3; c++) {
    const i = v * 3 + c, n = nF[v];
    if (nR[v] === 2) co[i] = rim[i] / 4 + g.co[i] / 2;
    else if (!nR[v] && n > 2) co[i] = (sumF[i] / n + 2 * sumE[i] / nE[v] + (n - 3) * g.co[i]) / n;
  }
  const corners = new Int32Array(nl * 4), starts = new Int32Array(nl + 1), uv = g.uv && new Float32Array(nl * 8), mats = g.mats && new Int32Array(nl), smooth = g.smooth && new Int32Array(nl);
  for (let f = 0; f < np; f++) {
    const a = g.starts[f], b = g.starts[f + 1], mid = [0, 0];
    if (uv) for (let k = a; k < b; k++) { mid[0] += g.uv[k * 2] / (b - a); mid[1] += g.uv[k * 2 + 1] / (b - a); }
    for (let k = a; k < b; k++) {
      const prev = k > a ? k - 1 : b - 1, next = k + 1 < b ? k + 1 : a;
      corners.set([g.corners[k], nv + cornerEdge[k], nv + ne + f, nv + cornerEdge[prev]], k * 4);
      starts[k + 1] = (k + 1) * 4;
      if (mats) mats[k] = g.mats[f];
      if (smooth) smooth[k] = g.smooth[f];
      if (uv) for (let c = 0; c < 2; c++) {
        const u = g.uv[k * 2 + c];
        uv[k * 8 + c] = u; uv[k * 8 + 2 + c] = (u + g.uv[next * 2 + c]) / 2; uv[k * 8 + 4 + c] = mid[c]; uv[k * 8 + 6 + c] = (u + g.uv[prev * 2 + c]) / 2;
      }
    }
  }
  return { ...g, co, corners, starts, uv, mats, smooth };
}

const MODIFIERS = { 1: 'サブディビジョンサーフェス', 2: 'ラティス', 3: 'カーブ', 4: 'ビルド', 5: 'ミラー', 6: '削減', 7: 'ウェーブ', 8: 'アーマチュア', 9: 'フック', 11: 'ブーリアン', 12: '配列', 13: '辺分離', 14: 'ディスプレイス', 16: 'スムーズ', 17: 'キャスト', 20: 'パーティクル', 21: 'パーティクル',
  24: 'ベベル', 25: 'シュリンクラップ', 27: 'メッシュ変形', 28: 'シンプル変形', 33: '多重解像度', 34: 'ソリッド化', 35: 'スクリュー', 36: 'ワープ', 41: 'スキン', 42: 'ラプラシアンスムーズ', 45: 'ワイヤーフレーム', 52: 'リメッシュ', 57: 'ジオメトリノード' };
const HARMLESS = new Set([8, 13, 20, 21, 54]); // 形がほとんど変わらないもの

function modify(g, object, world, lost) {
  for (const it of object.f.chain(object.sub('modifiers'))) {
    const md = it.sub('modifier') ?? it, type = md.get('type');
    if (!(md.get('mode') & 1)) continue; // 画面では切ってある
    if (type === 5 && it.s.name === 'MirrorModifierData') {
      const flag = it.get('flag'), other = it.go('mirror_ob');
      const m = other ? world(object).clone().invert().multiply(world(other)) : null;
      for (const [bit, axis] of [[8, 0], [16, 1], [32, 2]]) if (flag & bit || (!(flag & 56) && it.get('axis') === axis)) g = mirror(g, axis, m);
    } else if (type === 12 && it.s.name === 'ArrayModifierData' && it.get('fit_type') === 0) {
      const box = new THREE.Box3().setFromArray(g.co), size = box.getSize(new THREE.Vector3()).toArray(), kinds = it.get('offset_type'), s = it.get('scale', [0, 0, 0]), o = it.get('offset', [0, 0, 0]);
      const d = [0, 1, 2].map(k => (kinds & 1 ? o[k] : 0) + (kinds & 4 ? s[k] * size[k] : 0)), count = Math.min(it.get('count'), 1000);
      const step = new THREE.Matrix4().makeTranslation(...d), by = kinds & 2 && it.go('offset_ob');
      if (by) step.multiply(world(object).clone().invert().multiply(world(by)));
      if (count > 1 && count * g.corners.length < 6e6) g = repeat(g, count, step);
    } else if (type === 1 && it.s.name === 'SubsurfModifierData') {
      for (let i = Math.min(it.get('levels'), 3); i > 0 && g.corners.length < 4e5; i--) g = subdivide(g, it.get('subdivType') === 1);
    } else if (!HARMLESS.has(type)) lost.add(MODIFIERS[type] ?? 'その他');
  }
  return g;
}

// ---------- 色と画像 ----------

const srgb = new THREE.Color();
async function makeMaterial(m, image) {
  const out = new THREE.MeshStandardMaterial({ name: m?.id ?? '', roughness: 0.7, metalness: 0, side: THREE.DoubleSide, color: 0xb9c2c0 });
  if (!m) return out;
  const tree = m.go('nodetree');
  let shader = null;
  if (m.get('use_nodes') !== 0 && tree) {
    const nodes = m.f.chain(tree.sub('nodes')), links = m.f.chain(tree.sub('links'));
    const kind = n => n.get('idname', ''), inputs = n => m.f.chain(n.sub('inputs'));
    shader = ['ShaderNodeBsdfPrincipled', 'ShaderNodeBsdfDiffuse', 'ShaderNodeEmission', 'ShaderNodeBsdfGlossy', 'ShaderNodeEeveeSpecular'].map(k => nodes.find(n => kind(n) === k)).find(Boolean);
    if (shader) {
      const socket = (...names) => inputs(shader).find(s => names.includes(s.get('name', '')));
      const value = s => s?.go('default_value')?.get('value');
      const source = async (s, srgbSpace) => {
        // つながっている線を後ろへたどって、最初の画像を探す。
        const queue = [s], seen = new Set();
        while (queue.length) {
          const x = queue.shift(), link = x && links.find(l => same(l, 'tosock', x));
          const from = link?.go('fromnode');
          if (!from || seen.has(from.p)) continue;
          seen.add(from.p);
          if (kind(from) === 'ShaderNodeTexImage') { const t = await image(from.go('id'), srgbSpace); if (t) return t; }
          queue.push(...inputs(from));
        }
        return null;
      };
      const same = (l, n, item) => m.f.find(l.key(n), l.g)?.p === item.p;
      const base = socket('Base Color', 'Color'), color = value(base);
      if (color) out.color.setRGB(color[0], color[1], color[2]);
      out.map = base && await source(base, true);
      if (out.map) out.color.set(0xffffff);
      const rough = socket('Roughness'), metal = socket('Metallic'), alpha = socket('Alpha'), normal = socket('Normal');
      if (rough) out.roughness = value(rough) ?? 0.7;
      if (metal) out.metalness = value(metal) ?? 0;
      const a = alpha && value(alpha);
      if (alpha && await source(alpha, true) && out.map) { out.alphaTest = 0.4; } else if (typeof a === 'number' && a < 0.99) { out.transparent = true; out.opacity = Math.max(a, 0.05); }
      if (normal) out.normalMap = await source(normal, false);
      if (kind(shader) === 'ShaderNodeEmission') { out.emissive.copy(out.color); out.emissiveMap = out.map; out.color.set(0); }
      const glow = socket('Emission Color', 'Emission'), power = value(socket('Emission Strength'));
      const e = glow && value(glow);
      if (e && power > 0 && e[0] + e[1] + e[2] > 0) { out.emissive.setRGB(e[0], e[1], e[2]); out.emissiveIntensity = Math.min(power, 4); }
    }
  }
  if (!shader) {
    if (m.has('r')) out.color.copy(srgb.setRGB(m.get('r'), m.get('g'), m.get('b')));
    const f = m.s.fields.get('mtex');
    for (let i = 0; f && i < f.total && !out.map; i++) {
      const p = m.p + f.o + i * m.f.ptr, k = m.f.ptr === 8 ? m.f.v.getBigUint64(p, m.f.le) : BigInt(m.f.v.getUint32(p, m.f.le));
      const mt = m.f.follow(k, 'MTex', m.g);
      if (mt && mt.get('mapto') & 1) out.map = await image(mt.go('tex')?.go('ima'), true);
    }
    if (out.map) out.color.set(0xffffff);
    if (m.has('metallic')) { out.metalness = m.get('metallic'); out.roughness = m.get('roughness', 0.7); }
  }
  return out;
}

// ---------- 組み立て ----------

function geometry(g) {
  // 角ごとに点を持つ形にして、なめらかな面だけ向きを平均する。
  const np = g.starts.length - 1, used = new Map(), order = [], pos = [], nor = [], uv = [], index = new Map();
  const nv = g.co.length / 3, faceN = new Float32Array(np * 3), vertN = new Float32Array(nv * 3), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  for (let f = 0; f < np; f++) {
    // 多角形の向き(ニューウェルの方法)
    a.set(0, 0, 0);
    for (let k = g.starts[f], e = g.starts[f + 1]; k < e; k++) {
      b.fromArray(g.co, g.corners[k] * 3); c.fromArray(g.co, g.corners[k + 1 < e ? k + 1 : g.starts[f]] * 3);
      a.x += (b.y - c.y) * (b.z + c.z); a.y += (b.z - c.z) * (b.x + c.x); a.z += (b.x - c.x) * (b.y + c.y);
    }
    if (g.smooth?.[f]) for (let k = g.starts[f]; k < g.starts[f + 1]; k++) { const v = g.corners[k] * 3; vertN[v] += a.x; vertN[v + 1] += a.y; vertN[v + 2] += a.z; }
    a.normalize().toArray(faceN, f * 3);
  }
  const corner = (f, k) => {
    const v = g.corners[k], sm = g.smooth?.[f], key = sm ? `${v}/${g.uv ? `${g.uv[k * 2]},${g.uv[k * 2 + 1]}` : ''}` : `c${k}`;
    let i = used.get(key);
    if (i === undefined) {
      i = pos.length / 3; used.set(key, i);
      pos.push(g.co[v * 3], g.co[v * 3 + 1], g.co[v * 3 + 2]);
      if (sm) { a.fromArray(vertN, v * 3).normalize(); nor.push(a.x, a.y, a.z); } else nor.push(faceN[f * 3], faceN[f * 3 + 1], faceN[f * 3 + 2]);
      if (g.uv) uv.push(g.uv[k * 2], g.uv[k * 2 + 1]);
    }
    return i;
  };
  for (let f = 0; f < np; f++) {
    const s = g.starts[f], n = g.starts[f + 1] - s, mat = Math.max(0, g.mats?.[f] ?? 0);
    if (n < 3) continue;
    if (!index.has(mat)) index.set(mat, []);
    const out = index.get(mat);
    if (n <= 4) { for (let k = 1; k < n - 1; k++) out.push(corner(f, s), corner(f, s + k), corner(f, s + k + 1)); continue; }
    // 5角以上は、へこんだ形もあるので平らに倒してから三角に分ける。
    const flat = [], ax = [Math.abs(faceN[f * 3]), Math.abs(faceN[f * 3 + 1]), Math.abs(faceN[f * 3 + 2])], drop = ax.indexOf(Math.max(...ax)), [x, y] = [[1, 2], [2, 0], [0, 1]][drop];
    for (let k = s; k < s + n; k++) flat.push(new THREE.Vector2(g.co[g.corners[k] * 3 + x], g.co[g.corners[k] * 3 + y]));
    for (const t of THREE.ShapeUtils.triangulateShape(flat, [])) {
      const back = faceN[f * 3 + drop] < 0 !== THREE.ShapeUtils.area(t.map(i => flat[i])) < 0;
      out.push(...(back ? [t[0], t[2], t[1]] : t).map(i => corner(f, s + i)));
    }
  }
  const geo = new THREE.BufferGeometry(), all = [], mats = [...index.keys()].sort((p, q) => p - q);
  for (const m of mats) { geo.addGroup(all.length, index.get(m).length, order.push(m) - 1); for (const i of index.get(m)) all.push(i); }
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  if (uv.length) geo.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  geo.setIndex(pos.length / 3 > 65535 ? new THREE.Uint32BufferAttribute(all, 1) : new THREE.Uint16BufferAttribute(all, 1));
  return { geo, order };
}

/** loadTexture(場所, 画像のデータかnull, 色の画像か) で画像を読む。戻り値の lost は、計算できなかった「あとから足される形」。 */
export async function parseBlend(buf, loadTexture) {
  const f = new Blend(await unpack(buf)), lost = new Set(), images = new Map(), materials = new Map(), meshes = new Map(), worlds = new Map();
  const image = (ima, color) => {
    if (!ima) return null;
    const key = `${ima.p}/${color}`;
    if (!images.has(key)) {
      const pack = ima.go('packedfile') ?? f.chain(ima.sub('packedfiles'))[0]?.go('packedfile');
      images.set(key, loadTexture(ima.get('name', '').replace(/^\/\//, ''), pack?.raw('data')?.slice(0, pack.get('size')) ?? null, color));
    }
    return images.get(key);
  };
  const material = async key => {
    if (!materials.has(key)) materials.set(key, makeMaterial(key && f.follow(key, 'Material', 0), image));
    return materials.get(key);
  };
  const local = o => {
    if (f.version < 280 && o.has('obmat')) return null;
    const v = n => o.get(n, [0, 0, 0]), loc = v('loc'), dloc = v('dloc'), size = v('size'), ds = o.has('dscale') ? o.get('dscale') : [1, 1, 1], mode = o.get('rotmode');
    let q = new THREE.Quaternion();
    if (mode === 0) { const [w, x, y, z] = o.get('quat'); q.set(x, y, z, w).normalize(); }
    else if (mode === -1) q.setFromAxisAngle(new THREE.Vector3(...o.get('rotAxis')).normalize(), o.get('rotAngle'));
    else { const r = v('rot'), d = v('drot'); q.setFromEuler(new THREE.Euler(r[0] + d[0], r[1] + d[1], r[2] + d[2], { 1: 'ZYX', 2: 'YZX', 3: 'ZXY', 4: 'XZY', 5: 'YXZ', 6: 'XYZ' }[mode] ?? 'ZYX')); }
    return new THREE.Matrix4().compose(new THREE.Vector3(loc[0] + dloc[0], loc[1] + dloc[1], loc[2] + dloc[2]), q, new THREE.Vector3(size[0] * ds[0], size[1] * ds[1], size[2] * ds[2]));
  };
  const world = (o, depth = 0) => {
    if (worlds.has(o.p)) return worlds.get(o.p);
    let m = o.has('obmat') ? new THREE.Matrix4().fromArray(o.get('obmat')) : null;
    if (!m || f.version >= 280 && Math.abs(m.determinant()) < 1e-12) {
      m = local(o);
      const parent = o.go('parent');
      if (parent && depth < 50) m = world(parent, depth + 1).clone().multiply(new THREE.Matrix4().fromArray(o.get('parentinv'))).multiply(m);
    }
    worlds.set(o.p, m);
    return m;
  };

  const root = new THREE.Group();
  const add = async (o, into, outer) => {
    const type = o.get('type'), off = o.get('restrictflag') || o.get('visibility_flag'), wire = o.get('dt') === 1 || o.get('dt') === 2;
    if (off & 4 || wire) return; // 仕上がりに出ない部品(型抜き用の箱など)
    if (type === 0 && o.go('dup_group') && o.get('transflag') & 256 && outer.depth < 8) {
      const c = o.go('dup_group'), ofs = c.get('dupli_ofs', [0, 0, 0]);
      const m = outer.m.clone().multiply(world(o)).multiply(new THREE.Matrix4().makeTranslation(-ofs[0], -ofs[1], -ofs[2]));
      for (const x of members(c)) await add(x, into, { m, depth: outer.depth + 1 });
      return;
    }
    if (type >= 2 && type <= 5) lost.add({ 2: 'カーブ', 3: 'サーフェス', 4: '文字', 5: 'メタボール' }[type]);
    const me = type === 1 && o.go('data');
    if (!me || me.s.name !== 'Mesh') return;
    const mods = f.chain(o.sub('modifiers')).length, key = mods ? `${me.p}/${o.p}` : me.p;
    if (!meshes.has(key)) { const g = readMesh(me); meshes.set(key, g && geometry(mods ? modify(g, o, world, lost) : g)); }
    const got = meshes.get(key);
    if (!got || !got.geo.index.count) return;
    const n = Math.max(me.get('totcol'), 1), mine = me.pointers('mat', n), own = o.pointers('mat', o.get('totcol')), bits = o.raw('matbits');
    const list = await Promise.all(got.order.map(i => material(bits?.[i] ? own[i] : mine[i] || own[i])));
    const mesh = new THREE.Mesh(got.geo, list.length === 1 ? list[0] : list);
    if (list.length === 1) got.geo.clearGroups();
    mesh.name = o.id;
    mesh.matrixAutoUpdate = false;
    mesh.matrix.multiplyMatrices(outer.m, world(o));
    mesh.matrix.decompose(mesh.position, mesh.quaternion, mesh.scale);
    into.add(mesh);
  };
  const members = (c, seen = new Set()) => {
    if (!c || seen.has(c.p)) return [];
    seen.add(c.p);
    if (c.get('flag') & 4 && c.s.name === 'Collection') return []; // 仕上がりに出さない設定の組
    return [...f.chain(c.sub('gobject')).map(x => x.go('ob')).filter(Boolean), ...f.chain(c.sub('children')).flatMap(x => members(x.go('collection'), seen))];
  };
  const scene = f.list('GLOB')[0]?.go('curscene') ?? f.list('SC')[0];
  let objects = scene ? [...members(scene.go('master_collection')), ...f.chain(scene.sub('base')).map(b => b.go('object')).filter(Boolean)] : [];
  if (!objects.length) objects = f.list('OB');
  const done = new Set(), first = { m: new THREE.Matrix4(), depth: 0 };
  for (const o of objects) if (!done.has(o.p)) { done.add(o.p); await add(o, root, first); }
  if (!root.children.length) throw new Error('表示できる形が入っていません。');
  return { object: root, lost: [...lost], version: f.version };
}
