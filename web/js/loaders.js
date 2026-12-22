// モデルを読み込んで three.js の部品にする。必要な読み込み部品だけを、使うときに取りに行く。
import * as THREE from 'three';
import { extOf } from './formats.js';

const LIB = new URL('../vendor/three/jsm/', import.meta.url).href;
const mod = name => import(`../vendor/three/jsm/loaders/${name}.js`);

export const fileUrl = (item, rel = item.main) => `/files/${item.package_id}/${rel.split('/').map(encodeURIComponent).join('/')}`;

/**
 * モデルが参照するファイル名を、必ずライブラリの中のアドレスにする。
 * 制作者のパソコンの場所(C:\...)や外部サイトを指していても、同じ名前のファイルを中で探す。
 */
export function localize(url, base, origin = '') {
  if (/^(data|blob):/i.test(url)) return url;
  let u = url.startsWith(origin + '/') && origin ? url.slice(origin.length) : url;
  if (u.startsWith('/vendor/') || LIB && url.startsWith(LIB)) return url;
  u = u.replaceAll('\\', '/').replace(/%5C/gi, '/');
  const root = base.split('/').slice(0, 3).join('/') + '/';
  let rest = u.startsWith(base) ? u.slice(base.length) : null;
  if (rest === null && u.startsWith(root) && !u.includes('..')) return u;
  if (rest === null) rest = u;
  // 絶対パスや外部アドレスは、最後のファイル名だけを使う。
  if (/^\/|^[a-z][a-z0-9+.\-]*:/i.test(rest)) rest = rest.split(/[?#]/)[0].split('/').pop();
  const parts = base.slice(root.length).split('/').filter(Boolean);
  for (const p of rest.split('/')) {
    if (p === '' || p === '.') continue;
    if (p === '..') parts.pop(); else parts.push(p);
  }
  return root + parts.map(p => encodeURIComponent(safeDecode(p))).join('/');
}
const safeDecode = s => { try { return decodeURIComponent(s); } catch { return s; } };

/** 画像まで読み終わるのを待つための見張り。 */
function watch(base) {
  const manager = new THREE.LoadingManager();
  const missing = new Set();
  let busy = false, wake = null;
  manager.onStart = () => { busy = true; };
  manager.onLoad = () => { busy = false; wake?.(); };
  manager.onError = url => missing.add(safeDecode(url.split('/').pop()));
  manager.setURLModifier(url => localize(url, base, globalThis.location?.origin ?? ''));
  const settled = async (limit = 20000) => {
    await new Promise(r => setTimeout(r, 0));
    if (!busy) return;
    await new Promise(r => { const t = setTimeout(r, limit); wake = () => { clearTimeout(t); r(); }; });
  };
  return { manager, missing, settled };
}

async function extraTextures(manager, names) {
  const need = { tga: 'TGALoader', dds: 'DDSLoader', tif: 'TIFFLoader', tiff: 'TIFFLoader', exr: 'EXRLoader' };
  for (const [ext, name] of Object.entries(need)) {
    if (!names.some(n => extOf(n) === ext)) continue;
    const m = await mod(name);
    manager.addHandler(new RegExp(`\\.${ext}$`, 'i'), new m[name](manager));
  }
}

const cloud = geometry => {
  const colored = geometry.hasAttribute('color');
  return new THREE.Points(geometry, new THREE.PointsMaterial({ size: 4, sizeAttenuation: false, vertexColors: colored, color: colored ? 0xffffff : 0x5d8a86 }));
};
const plain = geometry => {
  if (!geometry.hasAttribute('normal')) geometry.computeVertexNormals();
  const colored = geometry.hasAttribute('color');
  return new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: colored ? 0xffffff : 0xb9c2c0, vertexColors: colored, roughness: 0.7, metalness: 0.05, side: THREE.DoubleSide }));
};

let gpu = null; // 圧縮された画像の読み込みに使う(画面ごとに1つ)
async function gltf(url, manager, renderer) {
  const { GLTFLoader } = await mod('GLTFLoader');
  const loader = new GLTFLoader(manager);
  const buf = await new THREE.FileLoader(manager).setResponseType('arraybuffer').loadAsync(url);
  // 圧縮の種類は使う分だけ読み込む。先頭の説明部分に名前が書いてある。
  const head = new TextDecoder().decode(new Uint8Array(buf, 0, Math.min(buf.byteLength, 8 * 1024 * 1024)));
  if (head.includes('KHR_draco_mesh_compression')) {
    const { DRACOLoader } = await mod('DRACOLoader');
    loader.setDRACOLoader(new DRACOLoader().setDecoderPath(LIB + 'libs/draco/gltf/'));
  }
  if (head.includes('meshopt_compression')) {
    const { MeshoptDecoder } = await import('../vendor/three/jsm/libs/meshopt_decoder.module.js');
    loader.setMeshoptDecoder(MeshoptDecoder);
  }
  if (head.includes('KHR_texture_basisu') && renderer) {
    const { KTX2Loader } = await mod('KTX2Loader');
    gpu ??= new KTX2Loader().setTranscoderPath(LIB + 'libs/basis/').detectSupport(renderer);
    loader.setKTX2Loader(gpu);
  }
  const out = await loader.parseAsync(buf, url.slice(0, url.lastIndexOf('/') + 1));
  loader.dracoLoader?.dispose();
  return { object: out.scene ?? out.scenes[0], animations: out.animations };
}

async function obj(url, base, manager) {
  const { OBJLoader } = await mod('OBJLoader');
  const text = await new THREE.FileLoader(manager).loadAsync(url);
  const loader = new OBJLoader(manager);
  const mtl = text.match(/^mtllib\s+(.+?)\s*$/m)?.[1];
  if (mtl) {
    try {
      const { MTLLoader } = await mod('MTLLoader');
      const file = localize(mtl, base);
      const lib = await new THREE.FileLoader(manager).loadAsync(file);
      await extraTextures(manager, lib.match(/[^\s/\\]+\.(tga|dds|tiff?|exr)\b/gi) ?? []);
      const made = new MTLLoader(manager).parse(lib, file.slice(0, file.lastIndexOf('/') + 1));
      made.preload();
      loader.setMaterials(made);
    } catch { /* 色の情報がなくても、形は見せる */ }
  }
  return { object: loader.parse(text) };
}

/** 戻り値: { object, animations, missing } */
export async function loadModel(item, { renderer } = {}) {
  const url = fileUrl(item);
  const base = url.slice(0, url.lastIndexOf('/') + 1);
  const { manager, missing, settled } = watch(base);
  const simple = async (file, name) => new (await mod(file))[name ?? file](manager).loadAsync(url);
  let out;
  switch (item.ext) {
    case 'glb': case 'gltf': case 'vrm': out = await gltf(url, manager, renderer); break;
    case 'fbx': {
      await extraTextures(manager, ['a.tga', 'a.dds', 'a.tif', 'a.exr']);
      const object = await simple('FBXLoader');
      out = { object, animations: object.animations };
      break;
    }
    case 'dae': { const r = await simple('ColladaLoader'); out = { object: r.scene, animations: r.scene.animations }; break; }
    case 'usdz': case 'usdc': case 'usda': case 'usd': { const object = await simple('USDLoader'); out = { object, animations: object.animations }; break; }
    case '3mf': out = { object: await simple('3MFLoader', 'ThreeMFLoader') }; break;
    case 'obj': out = await obj(url, base, manager); break;
    case '3ds': out = { object: await simple('TDSLoader') }; break;
    case 'amf': out = { object: await simple('AMFLoader') }; break;
    case 'ply': { const g = await simple('PLYLoader'); out = { object: g.index ? plain(g) : cloud(g) }; break; } // 面のないPLYは点の集まり
    case 'stl': out = { object: plain(await simple('STLLoader')) }; break;
    case 'vox': {
      const r = await simple('VOXLoader'), { buildMesh } = await mod('VOXLoader');
      // 並べ方の情報がない古いファイルは、部品をそのまま置く。
      out = { object: r.scene ?? new THREE.Group().add(...r.chunks.map(buildMesh)) };
      break;
    }
    case 'pcd': out = { object: cloud((await simple('PCDLoader')).geometry) }; break;
    case 'xyz': out = { object: cloud(await simple('XYZLoader')) }; break;
    default: throw new Error('この形式は表示できません。');
  }
  await settled();
  if (!out.object) throw new Error('モデルの中身が空です。');
  return { object: out.object, animations: out.animations ?? [], missing: [...missing] };
}

export function measure(object, animations = []) {
  let triangles = 0, vertices = 0, meshes = 0, points = 0, bones = 0;
  const materials = new Set(), textures = new Set();
  object.updateMatrixWorld(true);
  object.traverse(o => {
    if (o.isBone) bones++;
    if (!o.geometry) return;
    const n = o.geometry.attributes.position?.count ?? 0;
    vertices += n;
    if (o.isMesh) {
      meshes++;
      triangles += Math.floor((o.geometry.index?.count ?? n) / 3) * (o.isInstancedMesh ? o.count : 1);
    } else if (o.isPoints) points += n;
    for (const m of [o.material].flat()) {
      if (!m) continue;
      materials.add(m.uuid);
      for (const v of Object.values(m)) if (v?.isTexture) textures.add(v.source?.uuid ?? v.uuid);
    }
  });
  const size = new THREE.Box3().setFromObject(object).getSize(new THREE.Vector3());
  return {
    triangles, vertices, meshes, points, bones, materials: materials.size, textures: textures.size,
    size: size.toArray().map(x => (Number.isFinite(x) ? Number(x.toPrecision(4)) : 0)),
    clips: animations.map((a, i) => ({ name: (a.name || `動き${i + 1}`).slice(0, 60), seconds: Number(a.duration.toFixed(2)) })).slice(0, 60),
  };
}

export function disposeModel(object) {
  object?.traverse(o => {
    o.geometry?.dispose();
    o.skeleton?.dispose?.();
    for (const m of [o.material].flat()) {
      if (!m) continue;
      for (const v of Object.values(m)) if (v?.isTexture) { v.image?.close?.(); v.dispose(); }
      m.dispose();
    }
  });
}
