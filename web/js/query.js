// 検索と絞り込み。画面には触らない純粋な計算だけを置く。
import { distance, NEAR, twins } from './shape.js';

export const EMPTY = Object.freeze({
  text: '', scope: 'all', place: 'all', tags: [], tagMode: 'all', notTags: [], formats: [], licenses: [],
  use: '', minRating: 0, animated: false, maxTriangles: 0, like: '',
});
export const SCOPES = { all: 'すべて', name: '名前', tags: 'タグ', note: 'メモ', author: '作者' };
export const SORTS = {
  new: '登録が新しい順', old: '登録が古い順', name: '名前順', rating: '評価が高い順',
  heavy: '面が多い順', light: '面が少ない順', size: 'サイズが大きい順',
};

export const fold = s => String(s ?? '').normalize('NFKC').toLowerCase()
  .replace(/[\u30a1-\u30f6]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60));

/** 「椅子 木 -金属」「"wood chair"」「椅子 OR ベンチ」を [[条件, …], …] にする。外側がOR、内側がAND。 */
export function parseText(text) {
  const groups = [[]];
  for (const m of String(text).normalize('NFKC').matchAll(/(-?)"([^"]*)"|(\S+)/g)) {
    if (m[3] === 'OR' || m[3] === '||') { groups.push([]); continue; }
    let not = m[1] === '-', word = m[2];
    if (word === undefined) {
      word = m[3];
      if (word.length > 1 && word.startsWith('-')) { not = true; word = word.slice(1); }
    }
    word = fold(word);
    if (word) groups.at(-1).push({ word, not });
  }
  return groups.filter(g => g.length);
}

function haystack(item, scope) {
  const parts = {
    name: [item.name], tags: item.tags, note: [item.note], author: [item.author],
    all: [item.name, item.note, item.author, item.source_url, item.main, item.package_title, item.license_detail, ...item.tags],
  }[scope] ?? [];
  return fold(parts.join('\n'));
}

/** その棚と、中にある棚すべての番号。 */
export function shelfTree(shelves, id) {
  const out = new Set([id]);
  for (let grew = true; grew;) { grew = false; for (const s of shelves) if (out.has(s.parent) && !out.has(s.id)) { out.add(s.id); grew = true; } }
  return out;
}
/** 棚を「上の棚、その中の棚」の順に並べ、深さを付ける。 */
export function shelfList(shelves, parent = 0, depth = 0) {
  return depth > 20 ? [] : shelves.filter(s => s.parent === parent).sort((a, b) => a.name.localeCompare(b.name, 'ja', { numeric: true })).flatMap(s => [{ ...s, depth }, ...shelfList(shelves, s.id, depth + 1)]);
}

export function filterItems(items, query, licenses = [], shelves = []) {
  const q = { ...EMPTY, ...query };
  const inside = q.place.startsWith('shelf:') ? shelfTree(shelves, Number(q.place.slice(6))) : null;
  const like = q.like && items.find(i => i.id === q.like)?.stats.shape, pairs = q.place === 'twins' ? new Set(twins(items).flat().map(i => i.id)) : null;
  const groups = parseText(q.text);
  const lic = new Map(licenses.map(x => [x.id, x]));
  const has = (item, tag) => item.tags.some(t => fold(t) === fold(tag));
  return items.filter(item => {
    if ((q.place === 'trash') !== Boolean(item.trashed_at)) return false;
    if (q.place === 'untagged' && item.tags.length) return false;
    if (q.place === 'nolicense' && item.license) return false;
    if (inside && !item.shelves.some(s => inside.has(s))) return false;
    if (pairs && !pairs.has(item.id)) return false;
    if (q.like && !(item.id === q.like || distance(like, item.stats.shape) <= NEAR)) return false;
    if (q.tags.length && !(q.tagMode === 'any' ? q.tags.some(t => has(item, t)) : q.tags.every(t => has(item, t)))) return false;
    if (q.notTags.some(t => has(item, t))) return false;
    if (q.formats.length && ![item.ext, ...item.alts.map(a => a.split('.').pop().toLowerCase())].some(e => q.formats.includes(e))) return false;
    if (q.licenses.length && !q.licenses.includes(item.license)) return false;
    if (q.use === 'commercial' && lic.get(item.license)?.commercial !== true) return false;
    if (q.use === 'nocredit' && lic.get(item.license)?.credit !== false) return false;
    if (item.rating < q.minRating) return false;
    if (q.animated && !item.stats.clips?.length) return false;
    if (q.maxTriangles && !(item.stats.triangles <= q.maxTriangles)) return false;
    if (!groups.length) return true;
    const hay = haystack(item, q.scope);
    return groups.some(g => g.every(({ word, not }) => hay.includes(word) !== not));
  });
}

/** 形の近い順(見本にしたものが先頭)。 */
export const sortLike = (items, item) => [...items].sort((a, b) => (a.id === item.id ? -1 : b.id === item.id ? 1 : distance(item.stats.shape, a.stats.shape) - distance(item.stats.shape, b.stats.shape)));
/** 形がほぼ同じもの同士を隣に並べる。 */
export const sortTwins = items => twins(items).sort((a, b) => b.length - a.length).flat();

export function sortItems(items, how) {
  const name = (a, b) => a.name.localeCompare(b.name, 'ja', { numeric: true });
  // 面の数が分からないものは、どちらの並びでも最後に置く。
  const tri = dir => (a, b) => {
    const x = a.stats.triangles, y = b.stats.triangles;
    return x == null ? (y == null ? 0 : 1) : y == null ? -1 : dir * (x - y);
  };
  const by = {
    new: (a, b) => b.added_at - a.added_at, old: (a, b) => a.added_at - b.added_at, name,
    rating: (a, b) => b.rating - a.rating, heavy: tri(-1), light: tri(1), size: (a, b) => b.size - a.size,
  }[how] ?? (() => 0);
  return [...items].sort((a, b) => by(a, b) || name(a, b) || (a.id < b.id ? -1 : 1));
}

export const isFiltered = q => ['text', 'use', 'like'].some(k => q[k]) || ['tags', 'notTags', 'formats', 'licenses'].some(k => q[k].length)
  || q.minRating > 0 || q.animated || q.maxTriangles > 0;

/** 作者名の表記。必要ないライセンスのものも、頼まれた分はすべて書く。 */
export function creditText(items, licenses) {
  const lic = new Map(licenses.map(x => [x.id, x]));
  return items.map(i => [
    `「${i.name}」`,
    `作者: ${i.author || '(未記入)'}`,
    i.source_url ? `入手元: ${i.source_url}` : '入手元: (未記入)',
    `ライセンス: ${i.license_detail || lic.get(i.license)?.label || '未確認'}`,
  ].join(' / ')).join('\n');
}

export function tagCounts(items) {
  const m = new Map();
  for (const i of items) if (!i.trashed_at) for (const t of i.tags) m.set(t, (m.get(t) ?? 0) + 1);
  return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ja'));
}
