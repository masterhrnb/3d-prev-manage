// MikuMikuDance のモデル(PMXとPMD)を、立ち姿のまま表示する。骨と動きは使わない。
import * as THREE from 'three';

class Reader {
  constructor(buf) { this.v = new DataView(buf); this.p = 0; }
  u8() { return this.v.getUint8(this.p++); }
  i32() { this.p += 4; return this.v.getInt32(this.p - 4, true); }
  f32() { this.p += 4; return this.v.getFloat32(this.p - 4, true); }
  floats(n) { return Array.from({ length: n }, () => this.f32()); }
  index(size, unsigned) {
    this.p += size;
    const p = this.p - size;
    return size === 1 ? (unsigned ? this.v.getUint8(p) : this.v.getInt8(p)) : size === 2 ? (unsigned ? this.v.getUint16(p, true) : this.v.getInt16(p, true)) : this.v.getInt32(p, true);
  }
  bytes(n) { if (n < 0 || this.p + n > this.v.byteLength) throw new RangeError(); this.p += n; return new Uint8Array(this.v.buffer, this.p - n, n); }
}

function pmx(r) {
  r.p = 4;
  r.f32();
  const g = [...r.bytes(r.u8())], [code, more, vSize, tSize, , bSize] = g;
  const text = () => new TextDecoder(code ? 'utf-8' : 'utf-16le').decode(r.bytes(r.i32()));
  for (let i = 0; i < 4; i++) text();
  const n = r.i32(), pos = [], nor = [], uv = [];
  for (let i = 0; i < n; i++) {
    pos.push(...r.floats(3)); nor.push(...r.floats(3)); uv.push(...r.floats(2));
    r.p += more * 16;
    const how = r.u8();
    r.p += [bSize, bSize * 2 + 4, bSize * 4 + 16, bSize * 2 + 40, bSize * 4 + 16][how] + 4;
  }
  const index = Array.from({ length: r.i32() }, () => r.index(vSize, true));
  const images = Array.from({ length: r.i32() }, text);
  const materials = Array.from({ length: r.i32() }, () => {
    const name = text(); text();
    const color = r.floats(4); r.p += 16;
    const dark = r.floats(3), flag = r.u8();
    r.p += 20;
    const image = images[r.index(tSize)];
    r.index(tSize); r.u8();
    const shared = r.u8();
    r.p += shared ? 1 : tSize;
    text();
    return { name, color, dark, both: Boolean(flag & 1), image, count: r.i32() };
  });
  return { pos, nor, uv, index, materials };
}

function pmd(r) {
  const text = n => { const b = r.bytes(n), e = b.indexOf(0); return new TextDecoder('shift_jis').decode(e < 0 ? b : b.subarray(0, e)); };
  r.p = 7 + 276;
  const n = r.i32(), pos = [], nor = [], uv = [];
  for (let i = 0; i < n; i++) { pos.push(...r.floats(3)); nor.push(...r.floats(3)); uv.push(...r.floats(2)); r.p += 6; }
  const index = Array.from({ length: r.i32() }, () => r.index(2, true));
  const materials = Array.from({ length: r.i32() }, (_, i) => {
    const color = r.floats(4); r.p += 16;
    const dark = r.floats(3); r.p += 2;
    const count = r.i32(), image = text(20).split('*').find(x => x && !/\.sp[ah]$/i.test(x));
    return { name: `材質${i + 1}`, color, dark, both: color[3] < 1, image, count };
  });
  return { pos, nor, uv, index, materials };
}

export async function parseMmd(buf, loadTexture) {
  const r = new Reader(buf), sign = String.fromCharCode(...new Uint8Array(buf, 0, 4));
  let m;
  try { m = sign.startsWith('PMX') ? pmx(r) : sign.startsWith('Pmd') ? pmd(r) : null; } catch (e) { if (!(e instanceof RangeError)) throw e; }
  if (!m) throw new Error('モデルの中身を読めませんでした。壊れているかもしれません。');
  const n = m.pos.length / 3;
  if (m.index.some(i => i >= n)) throw new Error('モデルの中身が壊れています。');
  // 奥行きの向きが逆なので、裏返して面の回りも逆にする。
  for (let i = 2; i < m.pos.length; i += 3) { m.pos[i] *= -1; m.nor[i] *= -1; }
  for (let i = 0; i + 2 < m.index.length; i += 3) [m.index[i], m.index[i + 2]] = [m.index[i + 2], m.index[i]];
  for (let i = 1; i < m.uv.length; i += 2) m.uv[i] = 1 - m.uv[i];
  const attr = (a, k) => new THREE.Float32BufferAttribute(a, k);
  const shared = { position: attr(m.pos, 3), normal: attr(m.nor, 3), uv: attr(m.uv, 2) };
  const root = new THREE.Group(), images = new Map();
  let at = 0;
  for (const [i, x] of m.materials.entries()) {
    const part = m.index.slice(at, at += x.count);
    if (!part.length || x.color[3] <= 0) continue;
    const geo = new THREE.BufferGeometry();
    for (const [k, a] of Object.entries(shared)) geo.setAttribute(k, a);
    geo.setIndex(part);
    if (x.image && !images.has(x.image)) images.set(x.image, loadTexture(x.image, null, true));
    const map = x.image ? await images.get(x.image) : null;
    if (map) map.wrapS = map.wrapT = THREE.RepeatWrapping;
    const lit = k => Math.min(1, x.color[k] * 0.7 + x.dark[k]);
    const mat = new THREE.MeshStandardMaterial({ name: x.name, map, roughness: 0.95, metalness: 0, side: x.both ? THREE.DoubleSide : THREE.FrontSide, opacity: x.color[3], transparent: true, alphaTest: 0.02 });
    mat.color.setRGB(lit(0), lit(1), lit(2), THREE.SRGBColorSpace);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.name = x.name; mesh.renderOrder = i; // 書かれた順に重ねる決まり
    root.add(mesh);
  }
  return { object: root };
}
