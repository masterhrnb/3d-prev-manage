// 形の特徴を短い数の並びにして、似ているモデルを探す。AIは使わず、手元の計算だけで済ませる。
// 表面にばらまいた点どうしの距離の散らばり方を使うので、向き・大きさ・置き場所・形式が違っても比べられる。
import * as THREE from 'three';

const BARS = 24, DOTS = 900;

/** 毎回同じ並びになる乱数。同じ形なら必ず同じ特徴になるようにするため。 */
const dice = seed => () => { seed = seed + 0x6d2b79f5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };

function dots(object) {
  const meshes = [], a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), at = (o, i, v) => v.fromBufferAttribute(o.geometry.attributes.position, o.geometry.index ? o.geometry.index.getX(i) : i).applyMatrix4(o.matrixWorld);
  let total = 0;
  object.updateMatrixWorld(true);
  object.traverse(o => {
    if (!o.isMesh || o.userData.splats || !o.geometry.attributes.position) return;
    const n = Math.floor((o.geometry.index?.count ?? o.geometry.attributes.position.count) / 3), skip = Math.max(1, Math.floor(n / 200000)), sums = [];
    for (let i = 0; i < n; i += skip) {
      at(o, i * 3, a); at(o, i * 3 + 1, b); at(o, i * 3 + 2, c);
      const area = b.sub(a).cross(c.sub(a)).length() * skip;
      total += Number.isFinite(area) ? area : 0;
      sums.push(total);
    }
    if (sums.length) meshes.push({ o, sums, skip });
  });
  const out = [], roll = dice(7);
  if (total > 0) {
    for (let k = 0; k < DOTS; k++) {
      const want = roll() * total, m = meshes.find(x => x.sums.at(-1) >= want) ?? meshes.at(-1);
      let lo = 0, hi = m.sums.length - 1;
      while (lo < hi) { const mid = lo + hi >> 1; if (m.sums[mid] < want) lo = mid + 1; else hi = mid; }
      const i = lo * m.skip * 3, r = Math.sqrt(roll()), s = roll();
      at(m.o, i, a); at(m.o, i + 1, b); at(m.o, i + 2, c);
      out.push(a.clone().multiplyScalar(1 - r).addScaledVector(b, r * (1 - s)).addScaledVector(c, r * s));
    }
  } else object.traverse(o => {
    if (!o.isPoints || out.length) return;
    const p = o.geometry.attributes.position;
    for (let k = 0; k < DOTS && p.count; k++) out.push(new THREE.Vector3().fromBufferAttribute(p, Math.floor(roll() * p.count)).applyMatrix4(o.matrixWorld));
  });
  return out.filter(v => Number.isFinite(v.x + v.y + v.z));
}

/** 0〜999の整数が26個。形がなければ null。 */
export function fingerprint(object) {
  const list = dots(object);
  if (list.length < 100) return null;
  const d = [], roll = dice(11);
  for (let i = 0; i < list.length; i++) for (let k = 0; k < 24; k++) { const j = Math.floor(roll() * list.length); if (j !== i) d.push(list[i].distanceTo(list[j])); }
  const mean = d.reduce((x, y) => x + y, 0) / d.length;
  if (!(mean > 0)) return null;
  const bars = new Array(BARS).fill(0);
  for (const x of d) bars[Math.min(BARS - 1, Math.floor(x / mean / 2.6 * BARS))]++;
  // 長さ・幅・厚みの比(散らばりの主な3方向)
  const mid = list.reduce((s, v) => s.add(v), new THREE.Vector3()).divideScalar(list.length), m = [0, 0, 0, 0, 0, 0];
  for (const v of list) { const [x, y, z] = [v.x - mid.x, v.y - mid.y, v.z - mid.z]; m[0] += x * x; m[1] += y * y; m[2] += z * z; m[3] += x * y; m[4] += x * z; m[5] += y * z; }
  const e = eigen(m.map(x => x / list.length)).map(x => Math.sqrt(Math.max(x, 0)));
  return [...bars.map(x => Math.round(x / d.length * 999)), Math.round(e[1] / e[0] * 999), Math.round(e[2] / e[0] * 999)];
}

/** 対称な3×3の行列の固有値(大きい順)。 */
function eigen([a, b, c, d, e, f]) {
  const p1 = d * d + e * e + f * f, q = (a + b + c) / 3;
  const p = Math.sqrt(((a - q) ** 2 + (b - q) ** 2 + (c - q) ** 2 + 2 * p1) / 6);
  if (!(p > 1e-20)) return [q, q, q];
  const [x, y, z, u, v, w] = [(a - q) / p, (b - q) / p, (c - q) / p, d / p, e / p, f / p];
  const r = Math.max(-1, Math.min(1, (x * (y * z - w * w) - u * (u * z - w * v) + v * (u * w - y * v)) / 2)), t = Math.acos(r) / 3;
  const big = q + 2 * p * Math.cos(t), small = q + 2 * p * Math.cos(t + 2 * Math.PI / 3);
  return [big, 3 * q - big - small, small];
}

/** 0(同じ形)から大きくなるほど違う。 */
export function distance(a, b) {
  if (!a || !b || a.length !== b.length) return Infinity;
  let s = 0;
  for (let i = 0; i < BARS; i++) s += Math.abs(a[i] - b[i]);
  return s / 999 / 2 + (Math.abs(a[BARS] - b[BARS]) + Math.abs(a[BARS + 1] - b[BARS + 1])) / 999 * 0.35;
}
export const SAME = 0.05, NEAR = 0.15;

/** 形の近い順。itemそのものは入れない。 */
export const similar = (items, item, limit = NEAR) => items.filter(i => i.id !== item.id && !i.trashed_at).map(i => ({ item: i, gap: distance(item.stats.shape, i.stats.shape) }))
  .filter(x => x.gap <= limit).sort((x, y) => x.gap - y.gap);

/** 形がほぼ同じもの同士の組。[[item, item, …], …] */
export function twins(items) {
  const have = items.filter(i => i.stats.shape && !i.trashed_at), cell = i => [Math.floor(i.stats.shape[BARS] / 60), Math.floor(i.stats.shape[BARS + 1] / 60)], room = new Map();
  have.forEach(i => { const k = cell(i).join(); room.get(k)?.push(i) ?? room.set(k, [i]); });
  const up = new Map(have.map(i => [i.id, i.id])), top = id => { while (up.get(id) !== id) id = up.get(id); return id; };
  for (const i of have) {
    const [x, y] = cell(i);
    for (let dx = 0; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (const j of room.get(`${x + dx},${y + dy}`) ?? [])
      if (i.id !== j.id && distance(i.stats.shape, j.stats.shape) <= SAME) up.set(top(i.id), top(j.id));
  }
  const groups = new Map();
  for (const i of have) { const k = top(i.id); groups.get(k)?.push(i) ?? groups.set(k, [i]); }
  return [...groups.values()].filter(g => g.length > 1);
}
