// 全形式を、本物のサーバーから読み込み、実際に描いて確かめる。
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { PNG } from 'pngjs';
import { drawn, headlessRenderer, installDom, patchImages, pixels, startServer, writeSamples } from './kit.mjs';

let server, THREE, stage, items, makeRenderer;
const out = path.join(import.meta.dirname, '../out');
const api = async (p, body) => (await fetch('/api/' + p, body && { method: 'POST', body: JSON.stringify(body), headers: { 'X-Figure-Box': '1' } })).json();

before(async () => {
  server = await startServer();
  installDom(server.base);
  THREE = await import('three');
  await patchImages(THREE);
  const dir = path.join(server.tmp, 'samples');
  writeSamples(dir);
  for (const name of fs.readdirSync(dir)) {
    const plan = await api('import/plan', { path: path.join(dir, name) });
    await api('import/commit', { plan: plan.plan, pick: [0] });
  }
  items = (await api('state')).items;
  const { Stage } = await import('../../web/js/stage.js');
  makeRenderer = () => headlessRenderer(THREE);
  stage = new Stage(null, { controls: false, makeRenderer });
  stage.resize(512, 512, 1);
  fs.mkdirSync(out, { recursive: true });
});
after(() => { stage?.dispose(); server?.stop(); });

const textured = new Set(['glb', 'vrm', 'gltf', 'fbx', 'dae', 'obj']);
const all = ['glb', 'vrm', 'gltf', 'fbx', 'dae', 'obj', 'stl', 'ply', 'ply-points', '3mf', 'amf', '3ds', 'vox', 'pcd', 'xyz', 'usdz', 'usda'];

for (const name of all) {
  test(`${name} を表示できる`, async () => {
    const item = items.find(i => i.main === { gltf: 'scene.gltf' }[name] || i.name === name + (name === 'ply-points' ? '' : '-box'));
    assert.ok(item, '登録されている');
    const stats = await stage.show(item);
    assert.deepEqual(stats.missing, [], '画像がそろっている');
    const points = ['ply-points', 'pcd', 'xyz'].includes(name);
    if (points) assert.equal(stats.points, 24);
    else if (name === 'vox') assert.ok(stats.triangles >= 12);
    else assert.equal(stats.triangles, 12);
    // 箱は幅2・高さ1・奥行き1。読み込みで形がゆがんでいないこと。
    const [x, y, z] = stats.size, k = x / 2;
    if (name !== 'vox') { assert.ok(Math.abs(y / k - 1) < 0.01 && Math.abs(z / k - 1) < 0.01, `大きさの比: ${stats.size}`); }
    if (textured.has(name)) assert.ok(stats.textures >= 1, '画像が付いている');
    stage.render();
    const png = pixels(stage.renderer), d = drawn(png);
    fs.writeFileSync(path.join(out, name + '.png'), PNG.sync.write(png));
    assert.ok(d.share > (points ? 0.0004 : 0.12), `描かれた広さ ${d.share}`);
    assert.ok(d.minX > 0 && d.minY > 0 && d.maxX < 511 && d.maxY < 511, '画面からはみ出していない');
    if (!points) assert.ok(d.shades >= 3, '陰影がある');
  });
}

test('動きを再生できる', async () => {
  await stage.show(items.find(i => i.name === 'glb-box'));
  assert.deepEqual(stage.stats.clips, [{ name: '回る', seconds: 2 }]);
  stage.play(0);
  stage.render();
  const a = drawn(pixels(stage.renderer));
  stage.seek(1);
  stage.render();
  const b = drawn(pixels(stage.renderer));
  assert.ok(Math.abs((a.maxX - a.minX) - (b.maxX - b.minX)) > 20, '回って幅が変わる');
});

test('向き・上向き・見本画像', async () => {
  await stage.show(items.find(i => i.name === 'stl-box'));
  assert.equal(stage.up, 'z');
  stage.look('front');
  stage.render();
  const front = drawn(pixels(stage.renderer));
  assert.ok((front.maxX - front.minX) / (front.maxY - front.minY) > 1.7, '正面は横長');
  stage.look('right');
  stage.render();
  const side = drawn(pixels(stage.renderer));
  assert.ok((side.maxX - side.minX) / (side.maxY - side.minY) < 1.3, '横はほぼ正方形');
  const view = stage.currentView();
  assert.ok(view.dir[0] > 0.99 && view.dist > 0.9);
  stage.resize(800, 400, 1);
  const png = PNG.sync.read(Buffer.from(await (await stage.toBlob(256)).arrayBuffer()));
  assert.deepEqual([png.width, png.height], [256, 256]);
  assert.ok(drawn(png).maxY >= 251, '板の上に立つように、下に余白がない');
  assert.deepEqual([stage.renderer.domElement.width, stage.renderer.domElement.height], [800, 400], '元の大きさに戻る');
  stage.resize(512, 512, 1);
});

test('壊れたファイルは、理由つきで失敗する', async () => {
  const item = { ...items.find(i => i.name === 'glb-box'), main: 'nothing.glb' };
  await assert.rejects(stage.show(item));
  const ok = await stage.show(items.find(i => i.name === 'glb-box'));
  assert.equal(ok.triangles, 12, '失敗のあとも使える');
});

test('参照先は必ずライブラリの中になる', async () => {
  const { localize } = await import('../../web/js/loaders.js');
  const base = '/files/0123456789abcdef/models/';
  const cases = {
    [base + 'a.png']: '/files/0123456789abcdef/models/a.png',
    [base + '../tex/a b.png']: '/files/0123456789abcdef/tex/a%20b.png',
    [base + '../../../../etc/a.png']: '/files/0123456789abcdef/etc/a.png',
    'https://evil.example/track.png?id=1': '/files/0123456789abcdef/models/track.png',
    [base + 'C:\\Users\\me\\tex\\a.png']: '/files/0123456789abcdef/models/a.png',
    [base + '/Users/me/a.png']: '/files/0123456789abcdef/models/a.png',
    'file:///Users/me/a.png': '/files/0123456789abcdef/models/a.png',
    '/files/ffffffffffffffff/a.png': '/files/0123456789abcdef/models/a.png',
    'data:image/png;base64,AA': 'data:image/png;base64,AA', 'blob:http://x/1': 'blob:http://x/1',
  };
  for (const [from, to] of Object.entries(cases)) assert.equal(localize(from, base, 'http://127.0.0.1:1'), to, from);
  assert.equal(localize('http://127.0.0.1:1' + base + 'a.png', base, 'http://127.0.0.1:1'), base + 'a.png');
});

test('明るさが行き過ぎない', async () => {
  // 白い箱でも、面ごとの明るさの差が見えること。
  await stage.show(items.find(i => i.name === '3mf-box'));
  stage.render();
  const png = pixels(stage.renderer), tones = new Map();
  for (let i = 0; i < png.data.length; i += 4) if (png.data[i + 3] === 255) tones.set(png.data[i], (tones.get(png.data[i]) ?? 0) + 1);
  const main = [...tones].filter(([, n]) => n > 3000).map(([v]) => v);
  assert.ok(Math.max(...main) - Math.min(...main) > 25, `明るさの差: ${main}`);
});
