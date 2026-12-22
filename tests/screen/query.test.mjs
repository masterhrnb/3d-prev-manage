import assert from 'node:assert/strict';
import { test } from 'node:test';
import { creditText, filterItems, parseText, sortItems, tagCounts } from '../../web/js/query.js';
import { bytes, count, worthSending } from '../../web/js/formats.js';

const make = (id, x = {}) => ({ id, name: id, note: '', author: '', source_url: '', main: id + '.glb', package_title: '', license: '', license_detail: '', ext: 'glb', alts: [], tags: [], shelves: [], rating: 0, stats: {}, trashed_at: null, added_at: 0, size: 1, ...x });
const items = [
  make('赤いイス', { tags: ['家具', '木'], license: 'cc0', rating: 5, stats: { triangles: 100 }, shelves: [1], added_at: 3 }),
  make('ﾗﾝﾌﾟ Lamp', { tags: ['家具', '金属'], license: 'cc-by', stats: { triangles: 90000, clips: [{}] }, alts: ['x/lamp.FBX'], added_at: 2 }),
  make('car10', { license: 'cc-by-nc', added_at: 1 }), make('car2', { ext: 'stl' }), make('捨てた', { trashed_at: 1, tags: ['家具'] }),
];
const licenses = [{ id: '', label: '未確認', commercial: null, credit: null }, { id: 'cc0', label: 'CC0', commercial: true, credit: false }, { id: 'cc-by', label: 'CC BY', commercial: true, credit: true }, { id: 'cc-by-nc', label: 'CC BY-NC', commercial: false, credit: true }];
const ids = q => filterItems(items, q, licenses).map(i => i.id);

test('言葉で探す', () => {
  assert.deepEqual(ids({ text: 'いす' }), ['赤いイス'], 'ひらがなとカタカナを区別しない');
  assert.deepEqual(ids({ text: 'ランプ' }), ['ﾗﾝﾌﾟ Lamp'], '半角カナも同じに扱う');
  assert.deepEqual(ids({ text: '家具 -金属' }), ['赤いイス']);
  assert.deepEqual(ids({ text: 'いす OR car2' }), ['赤いイス', 'car2']);
  assert.deepEqual(ids({ text: '家具', scope: 'name' }), []);
  assert.deepEqual(ids({ text: '-' }), []);
  assert.deepEqual(ids({ text: '   ' }).length, 4);
  assert.deepEqual(parseText('a "b c" -"d e" OR f'), [[{ word: 'a', not: false }, { word: 'b c', not: false }, { word: 'd e', not: true }], [{ word: 'f', not: false }]]);
});
test('条件で絞る', () => {
  assert.deepEqual(ids({ tags: ['家具', '木'] }), ['赤いイス']);
  assert.deepEqual(ids({ tags: ['木', '金属'], tagMode: 'any' }).length, 2);
  assert.deepEqual(ids({ notTags: ['家具'] }), ['car10', 'car2']);
  assert.deepEqual(ids({ use: 'commercial' }), ['赤いイス', 'ﾗﾝﾌﾟ Lamp'], '未確認と非営利は出さない');
  assert.deepEqual(ids({ use: 'nocredit' }), ['赤いイス']);
  assert.deepEqual(ids({ formats: ['fbx'] }), ['ﾗﾝﾌﾟ Lamp'], '別形式でも見つかる');
  assert.deepEqual(ids({ maxTriangles: 1000 }), ['赤いイス'], '面の数が分からないものは出さない');
  assert.deepEqual(ids({ animated: true }), ['ﾗﾝﾌﾟ Lamp']);
  assert.deepEqual(ids({ place: 'trash' }), ['捨てた']);
  assert.deepEqual(ids({ place: 'untagged' }), ['car10', 'car2']);
  assert.deepEqual(ids({ place: 'nolicense' }), ['car2']);
  assert.deepEqual(ids({ place: 'shelf:1' }), ['赤いイス']);
});
test('並べ替え', () => {
  const order = how => sortItems(items.slice(0, 4), how).map(i => i.id);
  assert.deepEqual(order('name').filter(x => x.startsWith('car')), ['car2', 'car10']);
  assert.deepEqual(order('heavy').slice(0, 2), ['ﾗﾝﾌﾟ Lamp', '赤いイス']);
  assert.deepEqual(order('light').slice(0, 2), ['赤いイス', 'ﾗﾝﾌﾟ Lamp']);
  assert.equal(order('new')[0], '赤いイス');
});
test('表記とその他', () => {
  assert.equal(creditText([make('箱', { author: '山田', source_url: 'https://x.example/1', license: 'cc-by', license_detail: 'CC BY 4.0' })], licenses), '「箱」 / 作者: 山田 / 入手元: https://x.example/1 / ライセンス: CC BY 4.0');
  assert.deepEqual(tagCounts(items)[0], ['家具', 2]);
  assert.deepEqual([bytes(999), bytes(1500), bytes(12.3e6), bytes(999999)], ['999 B', '1.5 KB', '12 MB', '1.0 MB']);
  assert.deepEqual([count(950), count(12000), count(3400000)], ['950', '1.2万', '340万']);
  assert.deepEqual(['a/b.glb', 'LICENSE', '.git/x.glb', '__MACOSX/a.glb', 'a.exe', 'x.zip'].map(worthSending), [true, true, false, false, false, true]);
});
