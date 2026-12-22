// 画面の操作を、本物のサーバーにつないで最初から最後まで試す。
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { headlessRenderer, installDom, patchImages, root, startServer, until, writeSamples } from './kit.mjs';

let server, app, $, w;
const text = el => el.textContent.replace(/\s+/g, ' ').trim();
const button = (label, scope = document) => [...scope.querySelectorAll('button')].find(b => text(b).startsWith(label));
const click = (label, scope) => { const b = typeof label === 'string' ? button(label, scope) : label; assert.ok(b, `ボタンがある: ${label}`); assert.ok(!b.disabled, '押せる'); b.click(); };
const type = (el, value, key) => { el.focus(); el.value = value; el.dispatchEvent(new w.Event('input', { bubbles: true })); if (key) el.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true })); else el.dispatchEvent(new w.Event('change', { bubbles: true })); };
const cards = () => [...$('shelf').querySelectorAll('.name')].map(text);
const dump = name => { const out = path.join(import.meta.dirname, '../out/html'); fs.mkdirSync(out, { recursive: true }); fs.writeFileSync(path.join(out, name + '.html'), '<!doctype html>' + document.documentElement.outerHTML); };
const save = async (name, url) => { const r = await fetch(url); fs.mkdirSync(path.join(import.meta.dirname, '../out/html/thumb'), { recursive: true }); fs.writeFileSync(path.join(import.meta.dirname, '../out/html/thumb', name), Buffer.from(await r.arrayBuffer())); };

before(async () => {
  server = await startServer();
  w = installDom(server.base).window;
  $ = id => document.getElementById(id);
  const THREE = await import('three');
  await patchImages(THREE);
  writeSamples(path.join(server.tmp, 'Downloads'));
  const { App } = await import('../../web/js/main.js');
  app = new App({ makeStage: (Stage, canvas, options = {}) => { const s = new Stage(canvas, { ...options, controls: false, makeRenderer: () => headlessRenderer(THREE) }); s.controls = { autoRotate: false, update() {}, dispose() {}, target: new THREE.Vector3() }; return s; } });
  await app.init();
});
after(() => { app?.detail.leave(); server?.stop(); setTimeout(() => process.exit(), 300); });

test('空の棚から、場所を指定して取り込む', async () => {
  assert.match(text($('empty')), /棚はまだ空です/);
  dump('empty');
  click('取り込む', $('top'));
  const box = document.querySelector('dialog');
  dump('import');
  box.querySelector('input[type=text]').value = path.join(server.tmp, 'Downloads');
  click('調べる', box);
  await until(() => box.querySelector('.list'), '一覧');
  assert.equal(box.querySelectorAll('.list li').length, 17);
  dump('plan');
  click('すべて外す', box);
  assert.ok(button('取り込む', box).disabled);
  click('すべて選ぶ', box);
  click('取り込む', box);
  await until(() => /件を取り込みました/.test(text(box)), '取り込み');
  dump('done');
  assert.match(text(box.querySelector('h2')), /^17件/);
  type([...box.querySelectorAll('input')].find(i => i.getAttribute('list')), '見本、箱');
  click('保存して閉じる', box);
  await until(() => app.data.items.every(i => i.tags.length === 2), 'タグ');
  assert.equal(document.querySelector('dialog'), null);
});

test('見本画像が自動でそろう', async () => {
  await until(() => app.data.items.every(i => i.thumb || i.stats.failed), '見本画像', 25000);
  assert.deepEqual(app.data.items.filter(i => i.stats.failed).map(i => i.name + i.stats.failed), []);
  assert.equal($('shelf').querySelectorAll('img').length, 17);
  for (const i of app.data.items) await save(i.id, `/thumb/${i.id}`);
  dump('shelf');
});

test('タグと言葉で探す', async () => {
  type($('text'), 'glb');
  await until(() => cards().length === 1, '検索');
  assert.deepEqual(cards(), ['glb-box']);
  assert.match(text($('summary')), /^1件/);
  type($('text'), 'どこにもない');
  await until(() => !$('empty').hidden, '空');
  click('条件を消す', $('empty'));
  assert.equal(cards().length, 17);
  click('絞り込み');
  click('STL', $('filters'));
  assert.deepEqual(cards(), ['stl-box']);
  dump('filters');
  click('この条件を保存');
  const ask = document.querySelector('dialog.ask');
  ask.querySelector('input').value = '印刷用';
  ask.querySelector('form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => app.data.searches.length === 1, '保存');
  app.reset();
  click('印刷用', $('rail'));
  assert.deepEqual(cards(), ['stl-box']);
  app.reset(); $('filters').hidden = true;
});

test('大きく見て、情報を付ける', async () => {
  app.detail.open(app.data.items.find(i => i.name === 'glb-box'));
  await until(() => app.detail.tools.children.length > 3, '3Dの表示');
  const sheet = app.detail.sheet;
  assert.match(text(sheet), /面\(三角形\)12/);
  assert.match(text(app.detail.tools), /回る\(2秒\)/);
  click(sheet.querySelector('[aria-label="評価 4"]'));
  await until(() => app.detail.item.rating === 4, '評価');
  type(sheet.querySelector('[data-key=tag]'), '木製, 家具', 'Enter');
  await until(() => app.detail.item.tags.length === 4, 'タグ');
  assert.equal(document.activeElement.dataset.key, 'tag', '続けて入力できる');
  // 作者を決めた直後に次の欄へ書き始めても、書きかけが残る
  type(sheet.querySelector('[data-key=author]'), '見本 太郎');
  const url = sheet.querySelector('[data-key=source_url]');
  url.focus(); url.value = 'https://example.com/box';
  await until(() => app.detail.item.author === '見本 太郎', '作者');
  await until(() => sheet.querySelector('[data-key=source_url]') !== url, '描き直し');
  assert.equal(sheet.querySelector('[data-key=source_url]').value, 'https://example.com/box');
  type(sheet.querySelector('[data-key=source_url]'), 'https://example.com/box');
  await until(() => app.detail.item.source_url, '入手元');
  const lic = [...sheet.querySelectorAll('select')][0];
  lic.value = 'cc-by'; lic.dispatchEvent(new w.Event('change'));
  await until(() => app.detail.item.license === 'cc-by', 'ライセンス');
  assert.match(text(sheet), /商用利用: 使える \/ 作者名の表示: 必要/);
  click('作者名の表記をコピー', sheet);
  await until(() => globalThis.copied, 'コピー');
  assert.equal(globalThis.copied, '「glb-box」 / 作者: 見本 太郎 / 入手元: https://example.com/box / ライセンス: CC BY(表示)');
  const before = app.detail.item.thumb;
  click('正面', app.detail.tools);
  click('この向きを見本画像にする', app.detail.tools);
  await until(() => app.detail.item.thumb !== before, '見本画像');
  await save('detail', `/thumb/${app.detail.item.id}`);
  dump('detail');
  dispatchEvent(new w.KeyboardEvent('keydown', { key: 'ArrowRight' }));
  await until(() => app.detail.item.name !== 'glb-box', '次へ');
  await until(() => app.detail.tools.children.length > 3, '次の表示');
  dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape' }));
  assert.ok($('detail').hidden);
});

test('まとめて選んで、棚とごみ箱へ', async () => {
  const pick = n => $('shelf').querySelectorAll('.pick')[n];
  pick(0).click(); pick(1).click();
  assert.match(text($('picked')), /^2件/);
  dump('picked');
  const add = $('picked').querySelector('select[aria-label="棚に入れる"]');
  add.value = 'new'; add.dispatchEvent(new w.Event('change'));
  const ask = await until(() => document.querySelector('dialog.ask'), '名前');
  ask.querySelector('input').value = 'ゲーム用';
  ask.querySelector('form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => app.data.items.filter(i => i.shelves.length).length === 2, '棚');
  click('ゲーム用', $('rail'));
  assert.equal(cards().length, 2);
  $('shelf').querySelector('.pick').click();
  click('ごみ箱へ', $('picked'));
  await until(() => cards().length === 1, 'ごみ箱');
  click('元に戻す', $('toast'));
  await until(() => cards().length === 2, '元に戻す');
  $('shelf').querySelector('.pick').click();
  click('ごみ箱へ', $('picked'));
  await until(() => cards().length === 1, 'もう一度');
  click('ごみ箱', $('rail'));
  click('ごみ箱を空にする');
  const sure = document.querySelector('dialog.ask');
  assert.match(text(sure), /元に戻せません/);
  click('やめる', sure);
  await new Promise(r => setTimeout(r, 60));
  assert.equal(app.data.items.length, 17, 'やめたら消えない');
  click('ごみ箱を空にする');
  document.querySelector('dialog.ask form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => app.data.items.length === 16, '完全に消す');
  assert.equal(fs.readdirSync(path.join(server.tmp, 'Downloads')).length, 17, '元のファイルは残る');
  app.go('all');
});

test('名前に何が書かれていても動かない', async () => {
  const bad = '<img src=x onerror="globalThis.hacked=1">';
  const item = app.data.items[0];
  await app.act('items/update', { ids: [item.id], set: { name: bad }, add_tags: [bad] });
  assert.ok(cards().includes(bad));
  assert.equal(document.querySelector('img[src=x]'), null);
});

test('ブラウザーから送る', async () => {
  const { readDrop } = await import('../../web/js/importing.js');
  const file = (name, data) => ({ isFile: true, name, file: ok => ok(new Blob([data])) });
  const folder = (name, kids) => ({ isFile: false, name, createReader: () => { const parts = [kids, []]; return { readEntries: ok => ok(parts.shift()) }; } });
  const zip = fs.readFileSync(path.join(server.tmp, 'Downloads/stl/stl-box.stl'));
  zip[84] ^= 1; // 少しだけ形の違うファイルにする
  const got = await readDrop({ items: [{ webkitGetAsEntry: () => folder('落とした箱', [file('new.stl', zip), file('.DS_Store', 'x'), file('memo.docx', 'x')]) }] });
  assert.deepEqual(got.map(x => x.path), ['落とした箱/new.stl']);
  app.importing.send(got);
  await until(() => /1件を取り込みました/.test(document.querySelector('dialog')?.textContent ?? ''), '取り込み');
  assert.ok(app.data.items.some(i => i.name === 'new'));
  app.importing.close();
});

test('パスワード付きと分割を、画面で聞いて開く', async () => {
  const dir = path.join(server.tmp, 'archives');
  execFileSync(process.env.PYTHON ?? 'python3', ['-c', `import sys; from tests import samples as S
box = lambda n: S.stl() + bytes(n)
parts = S.rar5([("sent.stl", box(3))], "ひみつ", split=400)
S.write(sys.argv[1], {"crate.7z": S.SEVENZIP, "locked.rar": S.rar5([("locked.stl", box(1))], "ひみつ", hide=True), "box.rar": S.rar5([("rar箱.ply", S.ply(points=True) + b" ")]),
  "lack.part1.rar": S.rar5([("x.stl", box(2))], split=400)[0]})
S.write(sys.argv[1] + "-sent", {"send.part%d.rar" % (i + 1): p for i, p in enumerate(parts)})`, dir], { cwd: root });
  app.importing.open();
  const box = document.querySelector('dialog');
  box.querySelector('input[type=text]').value = dir;
  click('調べる', box);
  await until(() => box.querySelector('.list'), '一覧');
  const rows = [...box.querySelectorAll('.list li')];
  assert.deepEqual(rows.map(r => r.querySelector('input[type=checkbox]').disabled), [false, false, true, false]);
  assert.match(text(rows[2]), /足りません: lack\.part2\.rar/);
  assert.match(text(rows[0]), /RAR \/ PLY/);
  assert.match(text(rows[3]), /中身は開くまで分かりません/);
  assert.ok(button('取り込む', box).disabled, 'パスワードを入れるまで押せない');
  const secret = box.querySelector('.unlock input');
  assert.equal(secret.type, 'text');
  assert.ok(secret.classList.contains('secret'));
  click('見せる', box);
  assert.ok(!secret.classList.contains('secret'));
  dump('password');
  type(secret, 'ちがう', 'x');
  click('取り込む', box);
  await until(() => /パスワードを確認してください/.test(text(box)), '入れ直し');
  assert.match(text(box.querySelector('.list')), /パスワードが違います/);
  assert.equal(box.querySelectorAll('.list li').length, 1, '開けなかったものだけ');
  dump('password-again');
  type(box.querySelector('.unlock input'), 'ひみつ', 'Enter');
  await until(() => /3件を取り込みました/.test(text(box)), '取り込み');
  for (const n of ['Wooden Crate', 'rar箱', 'locked']) assert.ok(app.data.items.some(i => i.name === n), n);
  app.importing.close();

  const { worthSending } = await import('../../web/js/formats.js');
  assert.deepEqual(['a.r00', 'a.z01', 'a.7z.001', 'a.zip.012', 'a.part2.rar', 'a.001', 'a.rar.exe'].map(worthSending), [true, true, true, true, true, false, false]);
  const sent = fs.readdirSync(dir + '-sent').map(n => ({ path: n, file: new Blob([fs.readFileSync(path.join(dir + '-sent', n))]) }));
  assert.ok(sent.length > 1);
  app.importing.send(sent);
  const again = await until(() => document.querySelector('dialog .unlock input'), 'パスワードの欄');
  assert.match(text(document.querySelector('dialog .list')), /RAR \/ \dつに分割/);
  type(again, 'ひみつ', 'Enter');
  await until(() => /1件を取り込みました/.test(document.querySelector('dialog')?.textContent ?? ''), '送った分');
  assert.ok(app.data.items.some(i => i.name === 'sent'));
  app.importing.close();
  await until(() => !fs.readdirSync(path.join(server.tmp, 'lib')).some(n => n.includes('work')) || fs.readdirSync(path.join(server.tmp, 'lib/work')).length === 0, '送ったファイルの片づけ');
});

test('棚を入れ子にする', async () => {
  const fill = async (label, value) => { const ask = await until(() => document.querySelector('dialog.ask'), label); ask.querySelector('input').value = value; ask.querySelector('form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true })); };
  const shelf = name => app.data.shelves.find(s => s.name === name);
  app.editShelf(shelf('ゲーム用'));
  const box = document.querySelector('dialog.ask');
  assert.match(text(box), /この棚に入れたら付けるタグ/);
  dump('shelf-edit');
  click('中に棚を作る', box);
  await fill('名前', '背景');
  await until(() => shelf('背景'), '中の棚');
  assert.equal(shelf('背景').parent, shelf('ゲーム用').id);
  // 棚に、自動で付けるタグを決める
  app.editShelf(shelf('背景'));
  const again = document.querySelector('dialog.ask');
  assert.ok(![...again.querySelectorAll('option')].some(o => o.textContent.includes('背景')), '自分の中には置けない');
  again.querySelectorAll('input')[1].value = '背景用';
  again.querySelector('form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => shelf('背景').auto_tags.length === 1, 'タグ');
  assert.equal(document.querySelector('dialog.ask'), null);
  const target = app.data.items.find(i => !i.shelves.length && !i.trashed_at);
  await app.act('items/update', { ids: [target.id], add_shelves: [shelf('背景').id] });
  assert.ok(app.byId(target.id).tags.includes('背景用'), '棚に入れるとタグが付く');
  const before = app.data.items.filter(i => i.shelves.includes(shelf('ゲーム用').id)).length;
  click('ゲーム用', $('rail'));
  assert.equal(cards().length, before + 1, '中の棚の分も見える');
  dump('nested');
  click($('rail').querySelector('.fold[aria-expanded=true]'));
  const child = () => [...$('rail').querySelectorAll('.place > button')].some(b => /^背景\d/.test(text(b)));
  assert.ok(!child(), '閉じる');
  click($('rail').querySelector('.fold[aria-expanded=false]'));
  assert.ok(child(), '開く');
  app.go('all');
});

test('形の似たもの、並べて比べる、書き出す', async () => {
  await until(() => app.data.items.filter(i => i.ext !== 'zip' && !i.stats.failed).every(i => i.stats.shape !== undefined), '形の特徴', 25000);
  app.detail.open(app.data.items.find(i => i.name === 'fbx-box'));
  await until(() => app.detail.tools.children.length > 3, '3Dの表示');
  assert.ok([...app.detail.tools.querySelectorAll('option')].some(o => o.textContent === '夕方の光'));
  dump('detail-like');
  click('形が似ているモデル', app.detail.sheet);
  assert.ok($('detail').hidden);
  assert.match(text($('summary')), /「fbx-box」と形が似ているもの \d+件/);
  assert.equal(cards()[0], 'fbx-box');
  assert.ok(cards().includes('dae-box') && !cards().includes('xyz-box'), cards().join());
  click('条件を消す', $('summary'));
  click('形がほぼ同じ', $('rail'));
  assert.ok(cards().length >= 8);
  $('shelf').querySelectorAll('.pick')[0].click(); $('shelf').querySelectorAll('.pick')[1].click();
  click('並べて比べる', $('picked'));
  const box = await until(() => document.querySelector('dialog.compare'), '比較');
  await until(() => box.querySelectorAll('.facts dt').length >= 8, '2つとも表示');
  dump('compare');
  click('閉じる', box);
  assert.equal(document.querySelector('dialog'), null);
  const sent = [];
  URL.createObjectURL = b => { sent.push(b); return 'blob:x'; }; URL.revokeObjectURL = () => {};
  w.HTMLAnchorElement.prototype.click = function () { sent.push(this.getAttribute('download') || this.getAttribute('href')); };
  click('別の形式で書き出す', $('picked'));
  const ask = await until(() => document.querySelector('dialog'), '書き出し');
  const kind = ask.querySelector('select');
  kind.value = 'stl'; kind.dispatchEvent(new w.Event('change'));
  assert.match(text(ask), /3Dプリント用/);
  dump('output');
  click('書き出す', ask);
  await until(() => /2件を書き出しました/.test(text(ask)), '書き出し');
  assert.equal(sent.find(x => typeof x === 'string'), 'フィギュアボックスから2件.zip');
  click('閉じる', ask);
  app.go('all');
});

test('情報ごと持ち出して、別のライブラリへ入れる', async () => {
  const links = [];
  w.HTMLAnchorElement.prototype.click = function () { links.push(this.getAttribute('href')); };
  click('すべてを持ち出す', $('rail'));
  await until(() => links.length, '持ち出し');
  const r = await fetch(links[0]);
  assert.equal(r.status, 200);
  const file = path.join(server.tmp, 'bundle.zip');
  fs.writeFileSync(file, Buffer.from(await r.arrayBuffer()));
  app.importing.open();
  const box = document.querySelector('dialog');
  box.querySelector('input[type=text]').value = file;
  click('調べる', box);
  await until(() => box.querySelector('.list'), '一覧');
  assert.match(text(box.querySelector('.list')), /フィギュアボックスから持ち出したもの/);
  app.importing.close();
});

test('名前から分かるタグを、まとめて付ける', async () => {
  const item = app.data.items.find(i => i.name === 'Wooden Crate');
  app.picked.add(item.id); app.draw();
  click('タグの候補を付ける', $('picked'));
  const ask = await until(() => document.querySelector('dialog.ask'), '確認');
  assert.match(text(ask), /Wooden Crate: .*木製/);
  ask.querySelector('form').dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => app.byId(item.id).tags.includes('木製'), 'タグ');
  app.picked.clear(); app.draw();
});

test('見本画像に写っているものを、裏で調べておく', async () => {
  const real = globalThis.fetch, t = app.thumbs;
  t.paint = async () => new Blob(['x']); t.looks = true;
  globalThis.fetch = (u, o) => (String(u.url ?? u).includes('/api/look') ? Promise.resolve(new Response(JSON.stringify({ labels: [['chair', 0.9]] }))) : real(u, o));
  try {
    t.sync(app.data.items);
    await until(() => app.data.items.filter(i => i.thumb && !i.trashed_at).every(i => i.stats.seen) && !t.busy, '画像認識');
    await app.reload();
    const item = app.data.items.find(i => i.thumb && !i.trashed_at);
    assert.deepEqual(item.stats.seen, [['chair', 0.9]]);
    assert.ok(item.stats.shape !== undefined, 'ほかの記録は残る');
    const before = item.stats;
    app.detail.open(item);
    assert.match(text(app.detail.sheet), /＋椅子/);
    await until(() => app.detail.tools.children.length > 3, '3Dの表示');
    await until(() => app.byId(item.id).stats !== before, '記録');
    assert.deepEqual(app.byId(item.id).stats.seen, [['chair', 0.9]], '開き直しても残る');
    app.detail.close();
  } finally { globalThis.fetch = real; t.looks = false; }
});

test('狭い画面でも、棚とタグを開ける', () => {
  click('棚とタグ', $('top'));
  assert.ok(document.body.classList.contains('rail-open'));
  click('タグなし', $('rail'));
  assert.ok(!document.body.classList.contains('rail-open'), '選ぶと閉じる');
  app.go('all');
});

test('Poly Havenは、同意するまでつながない', async () => {
  app.importing.open();
  click('Poly Haven を探す', document.querySelector('dialog'));
  assert.match(text(document.querySelector('dialog')), /利用規約に同意したことになります/);
  dump('polyhaven');
  assert.equal(app.data.settings.polyhaven, undefined);
  app.importing.close();
});
