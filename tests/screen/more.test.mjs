// 0.4.0で増えた形式の表示、形の似たもの探し、タグの候補、別の形式での書き出しを確かめる。
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { PNG } from 'pngjs';
import { drawn, headlessRenderer, installDom, patchImages, pixels, startServer, writeSamples } from './kit.mjs';

let server, THREE, stage, items;
const out = path.join(import.meta.dirname, '../out');
const api = async (p, body) => (await fetch('/api/' + p, body && { method: 'POST', body: JSON.stringify(body), headers: { 'X-Katachi': '1' } })).json();
const add = async file => { const plan = await api('import/plan', { path: file }); return api('import/commit', { plan: plan.plan, pick: plan.units.map((_, i) => i) }); };
const item = name => items.find(i => i.name === name);

before(async () => {
  server = await startServer();
  installDom(server.base);
  THREE = await import('three');
  await patchImages(THREE);
  const dir = path.join(server.tmp, 'more');
  writeSamples(dir, 'more_formats');
  writeSamples(dir, 'every_format');
  await add(dir);
  items = (await api('state')).items;
  const { Stage } = await import('../../web/js/stage.js');
  stage = new Stage(null, { controls: false, makeRenderer: () => headlessRenderer(THREE) });
  stage.resize(512, 512, 1);
  fs.mkdirSync(out, { recursive: true });
});
after(() => { stage?.dispose(); server?.stop(); setTimeout(() => process.exit(), 300); });

const boxes = ['off', 'dxf', 'x', 'ac', 'wrl', 'x3d', 'vtk', 'vtp', 'step', 'ifc', 'kmz', 'zae', 'blend', '3dm', 'pmd', 'pmx'];
for (const name of [...boxes, 'splat', 'ksplat', 'spz', 'splat-ply', 'gcode', 'bvh']) {
  test(`${name} を表示できる`, async () => {
    const it = item(name + '-box');
    assert.ok(it, '登録されている');
    const stats = await stage.show(it);
    assert.deepEqual(stats.missing, []);
    stage.render();
    const png = pixels(stage.renderer), d = drawn(png);
    fs.writeFileSync(path.join(out, name + '.png'), PNG.sync.write(png));
    if (boxes.includes(name)) {
      assert.equal(stats.triangles, name === 'wrl' ? 24 : 12);
      const [x, y, z] = stats.size;
      // 上がZの形式は、起こす前の大きさ(2×1×1のどちらでも同じ)になる
      assert.ok(Math.abs(x / y - 2) < 0.02 && Math.abs(y / z - 1) < 0.02, `大きさの比: ${stats.size}`);
      assert.ok(d.share > 0.35 && d.share < 0.48, `描かれた広さ ${d.share}`);
      assert.ok(d.shades >= 3, '陰影がある');
      if (['pmd', 'pmx', 'kmz', 'zae'].includes(name)) assert.equal(stats.textures, 1);
    } else if (name === 'gcode') assert.ok(stats.size[0] === 20 && d.share > 0.02);
    else if (name === 'bvh') { assert.equal(stats.clips.length, 1); assert.ok(d.maxY - d.minY > 200, '骨が画面の大きさに合っている'); } else {
      assert.equal(stats.splats, 400);
      assert.ok(d.share > 0.25);
      assert.ok(d.mean[0] > d.mean[2] + 60, `赤っぽい ${d.mean}`);
    }
  });
}

test('画像が見つからなくても、真っ黒にしない', async () => {
  const dir = path.join(server.tmp, 'lost');
  fs.mkdirSync(dir);
  fs.writeFileSync(path.join(dir, 'lost.wrl'), '#VRML V2.0 utf8\nShape { appearance Appearance { material Material { diffuseColor 0.9 0.9 0.9 } texture ImageTexture { url "nothing.png" } } geometry Box { size 2 1 1 } }');
  const id = (await add(path.join(dir, 'lost.wrl'))).results[0].added[0].id;
  const stats = await stage.show((await api('state')).items.find(i => i.id === id));
  assert.deepEqual(stats.missing, ['nothing.png']);
  stage.render();
  assert.ok(drawn(pixels(stage.renderer)).mean[0] > 90);
});

test('光の当て方を変える', async () => {
  await stage.show(item('off-box'));
  const look = async name => { await stage.light(name); stage.render(); return drawn(pixels(stage.renderer)).mean; };
  const normal = await look('normal'), evening = await look('evening');
  assert.ok(evening[0] - evening[2] > normal[0] - normal[2] + 15, `夕方は赤い ${normal} ${evening}`);
  // 1色だけのHDR画像を光に使う
  const row = Buffer.alloc(16 * 8 * 4);
  for (let i = 0; i < row.length; i += 4) row.set([40, 80, 200, 129], i);
  const hdr = new Blob([Buffer.concat([Buffer.from('#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 8 +X 16\n'), row])]);
  hdr.name = 'sky.hdr';
  URL.createObjectURL = () => 'blob:sky'; URL.revokeObjectURL = () => {};
  const real = globalThis.fetch;
  globalThis.fetch = (u, o) => ((u.url ?? String(u)).startsWith('blob:') ? Promise.resolve(new Response(hdr)) : real(u, o));
  const RealRequest = globalThis.Request;
  globalThis.Request = class { constructor(u) { this.url = u; } };
  try { const blue = await look({ file: hdr }); assert.ok(blue[2] > blue[0] + 30, `青い ${blue}`); } finally { globalThis.fetch = real; globalThis.Request = RealRequest; }
  await stage.light('normal');
});

test('形の特徴: 向きや大きさ、形式が違っても同じ形と分かる', async () => {
  const { distance, fingerprint, NEAR, SAME, similar, twins } = await import('../../web/js/shape.js');
  const print = (g, turn = o => o) => fingerprint(turn(new THREE.Mesh(g)));
  const knot = () => new THREE.TorusKnotGeometry(1, 0.3, 160, 16), a = print(knot());
  assert.deepEqual(a, print(knot()), '何度調べても同じ');
  assert.equal(a.length, 26);
  const moved = print(knot(), o => { o.rotation.set(1, 2, 3); o.scale.setScalar(37); o.position.set(5, 6, 7); return o; });
  assert.ok(distance(a, moved) < 0.01);
  assert.ok(distance(a, print(new THREE.TorusKnotGeometry(1, 0.3, 60, 8))) < SAME, '面の細かさが違うだけ');
  assert.ok(distance(a, print(new THREE.TorusKnotGeometry(1, 0.42, 160, 16))) < NEAR, '少し太いだけ');
  const others = [new THREE.BoxGeometry(2, 1, 1), new THREE.SphereGeometry(1), new THREE.CylinderGeometry(0.1, 0.1, 5), new THREE.TorusGeometry(1, 0.1)].map(g => print(g));
  for (const [i, x] of others.entries()) for (const [j, y] of others.entries()) if (i < j) assert.ok(distance(x, y) > SAME * 2, `${i}と${j} ${distance(x, y)}`);
  assert.ok(distance(others[1], others[2]) > NEAR);
  assert.equal(distance(a, null), Infinity);

  const list = [];
  for (const n of ['glb-box', 'stl-box', 'step-box', 'blend-box', 'gcode-box']) list.push({ ...item(n), stats: await stage.show(item(n)) });
  const group = twins(list);
  assert.equal(group.length, 1, '同じ箱が1つの組になる');
  assert.deepEqual(group[0].map(i => i.name).sort(), ['blend-box', 'glb-box', 'step-box', 'stl-box']);
  assert.deepEqual(similar(list, list[0]).map(x => x.item.name).sort(), ['blend-box', 'step-box', 'stl-box']);
});

test('タグの候補を、名前・使っているタグ・似た形から出す', async () => {
  const { fromSeen, fromWords, suggestTags } = await import('../../web/js/suggest.js');
  const make = (id, x) => ({ id, name: id, package_title: '', main: '', note: '', source_url: '', tags: [], trashed_at: null, stats: {}, ...x });
  assert.ok(['椅子', '木製', 'ローポリ'].every(t => fromWords(make('LowPoly_WoodenChair02')).includes(t)));
  assert.ok(fromWords(make('model', { source_url: 'https://example.com/3d-models/vintage-cars-7f3a' })).includes('車'));
  assert.deepEqual(fromWords(make('scene_final')), []);
  const photo = make('model7', { stats: { seen: [['office_chair', 0.8], ['wood_processed', 0.3], ['zebra_print', 0.9]] } });
  assert.deepEqual(fromSeen(photo).slice(0, 2), ['椅子', '家具']);
  assert.ok(suggestTags(photo, [photo], []).includes('木製'));
  const items2 = [make('a', { tags: ['お城', '石造り'] }), make('b', { tags: ['お城', '石造り'] }), make('c', { tags: ['お城'] }), make('お城の門')];
  assert.deepEqual(suggestTags(items2[2], items2, ['お城', '石造り']), ['石造り'], 'いつも一緒のタグ');
  assert.equal(suggestTags(items2[3], items2, ['お城', '石造り'])[0], 'お城', '名前に入っているタグ');
});

test('別の形式で書き出して、読み直しても同じ形', async () => {
  const { convertModel } = await import('../../web/js/output.js');
  globalThis.FileReader ??= class { async read(b, f) { this.result = await f(b); this.onloadend?.(); } readAsArrayBuffer(b) { this.read(b, x => x.arrayBuffer()); } readAsDataURL(b) { this.read(b, async x => 'data:;base64,' + Buffer.from(await x.arrayBuffer()).toString('base64')); } };
  const dir = path.join(server.tmp, 'written');
  fs.mkdirSync(dir);
  for (const [from, kind, up, options] of [['step-box', 'glb', 'y', {}], ['3dm-box', 'stl', 'z', { longest: 100 }], ['blend-box', 'obj', 'y', { scale: 3 }], ['ply-box', 'ply', 'y', {}], ['off-box', 'usdz', 'y', {}]]) {
    const r = await convertModel(item(from), { kind, up, ...options });
    assert.equal(r.triangles, 12);
    const file = path.join(dir, `${from}-${kind}.${kind}`);
    fs.writeFileSync(file, typeof r.data === 'string' ? r.data : Buffer.from(r.data.buffer ?? r.data));
    const id = (await add(file)).results[0].added[0].id, again = (await api('state')).items.find(i => i.id === id);
    assert.equal(again.ext, kind);
    const stats = await stage.show(again), long = Math.max(...stats.size);
    assert.equal(stats.triangles, 12, kind);
    if (options.longest) assert.ok(Math.abs(long - 100) < 0.1, `長さ ${stats.size}`);
    if (options.scale) assert.ok(Math.abs(long - 6) < 0.01, `長さ ${stats.size}`);
    stage.render();
    const d = drawn(pixels(stage.renderer));
    assert.ok(d.share > 0.35 && d.share < 0.48, `${kind} の向き ${d.share}`);
  }
  await assert.rejects(convertModel(item('gcode-box'), {}), /面がありません/);
  await assert.rejects(convertModel(item('splat-box'), {}), /面がない/);
});

test('面を減らして軽くする', async () => {
  const { lighten } = await import('../../web/js/output.js');
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(1, 96, 64), [new THREE.MeshBasicMaterial(), new THREE.MeshBasicMaterial()]);
  const n = mesh.geometry.index.count;
  mesh.geometry.addGroup(0, n / 2, 0); mesh.geometry.addGroup(n / 2, n / 2, 1);
  const original = mesh.geometry;
  await lighten(mesh, 0.1);
  const now = mesh.geometry.index.count;
  assert.ok(now < n * 0.15 && now > n * 0.04, `${n / 3} → ${now / 3}`);
  assert.equal(mesh.geometry.groups.length, 2);
  assert.equal(original.index.count, n, '元の形はそのまま');
  assert.ok(mesh.geometry.attributes.position.count < original.attributes.position.count / 4, '使わない点を捨てる');
  mesh.geometry.computeBoundingSphere();
  assert.ok(Math.abs(mesh.geometry.boundingSphere.radius - 1) < 0.05);
  assert.ok(mesh.geometry.attributes.uv && mesh.geometry.attributes.normal);
});

test('ブラウザーの画像作りに頼らず、PNGを組み立てる', async () => {
  const { encode, png } = await import('../../web/js/picture.js');
  const image = { width: 5, height: 3, data: Uint8ClampedArray.from({ length: 60 }, (_, i) => i * 37 % 256) };
  const back = PNG.sync.read(Buffer.from(await (await png(image)).arrayBuffer()));
  assert.deepEqual([back.width, back.height, [...back.data]], [5, 3, [...image.data]]);
  const blob = await encode({ toBlob: done => done(null) }, image);
  assert.equal(blob.type, 'image/png');
});
