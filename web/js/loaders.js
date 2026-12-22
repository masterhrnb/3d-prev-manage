// モデルを読み込んで three.js の部品にする。必要な読み込み部品だけを、使うときに取りに行く。
import * as THREE from 'three';
import { extOf } from './formats.js';

const CAD = { step: 'step', stp: 'step', iges: 'iges', igs: 'iges', brep: 'brep', brp: 'brep', fcstd: 'fcstd', ifc: 'ifc', '3dm': '3dm' };
const ASSIMP = new Set(['lwo', 'lxo', 'x', 'ms3d', 'b3d', 'zae', 'ac', 'cob', 'ase', 'dxf', 'off', 'smd', 'md2', 'md3', 'md5mesh', 'q3o', 'sib', 'iqm']);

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
/** 名前(と、あれば中身)から画像を読む。読めなければ null。 */
const textures = (manager, missing) => async (name, bytes, color) => {
  const file = name.replaceAll('\\', '/').split('/').pop();
  try {
    let url = name.replaceAll('\\', '/');
    if (bytes) url = URL.createObjectURL(new Blob([bytes]));
    const ext = extOf(file), sign = bytes && [...bytes.subarray(0, 4)];
    const kind = !bytes ? ext : sign[0] === 0x89 || sign[0] === 0xff || sign[0] === 0x52 || sign[0] === 0x42 ? 'png' : ext;
    await extraTextures(manager, [`a.${kind}`]);
    const special = { tga: 'TGALoader', dds: 'DDSLoader', tif: 'TIFFLoader', tiff: 'TIFFLoader', exr: 'EXRLoader' }[kind];
    if (kind === 'psd') throw new Error();
    const map = await (special ? new (await mod(special))[special](manager) : new THREE.TextureLoader(manager)).loadAsync(url);
    if (bytes) URL.revokeObjectURL(url);
    map.wrapS = map.wrapT = THREE.RepeatWrapping;
    if (color) map.colorSpace = THREE.SRGBColorSpace;
    return map;
  } catch { missing.add(file); return null; }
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
    if (!gpu) {
      gpu = new KTX2Loader().setTranscoderPath(LIB + 'libs/basis/').detectSupport(renderer);
      await gpu.init();
      // 作業場を、決まりの違うファイルから始める(scripts/vendor.mjs を参照)。
      gpu.workerPool.setWorkerCreator(() => {
        const worker = new Worker(new URL('../vendor/three/basis-worker.js', import.meta.url)), transcoderBinary = gpu.transcoderBinary.slice(0);
        worker.postMessage({ type: 'init', config: gpu.workerConfig, transcoderBinary }, [transcoderBinary]);
        return worker;
      });
    }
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

/** 特別な形式を、画面とは別の作業場で読む。 */
export async function convert(kind, url, name) {
  const worker = new Worker(new URL('./convert-worker.js', import.meta.url));
  try {
    const r = await new Promise((ok, no) => {
      worker.onmessage = e => ok(e.data);
      worker.onerror = e => { e.preventDefault?.(); no(new Error('読み込みの部品が動きませんでした。')); };
      worker.postMessage({ kind, url: new URL(url, location.href).href, name });
    });
    if (r.error) throw new Error(r.error);
    return r;
  } finally { worker.terminate(); }
}

const parts = list => {
  const root = new THREE.Group();
  for (const p of list) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(p.position, 3));
    if (p.normal) geo.setAttribute('normal', new THREE.BufferAttribute(p.normal, 3));
    geo.setIndex(new THREE.BufferAttribute(p.index, 1));
    if (!p.normal) geo.computeVertexNormals();
    const [r, g, b, a = 1] = p.color ?? [0.7, 0.74, 0.73], m = new THREE.MeshStandardMaterial({ roughness: 0.6, metalness: 0.1, side: THREE.DoubleSide, transparent: a < 1, opacity: a, depthWrite: a >= 1 });
    m.color.setRGB(r, g, b, THREE.SRGBColorSpace);
    const mesh = new THREE.Mesh(geo, m);
    mesh.name = p.name ?? '';
    root.add(mesh);
  }
  return root;
};

const SPLATS = { splat: 'SPLATLoader', spz: 'SPZLoader', ksplat: 'KSPLATLoader', ply: 'GaussianSplatPLYLoader' };
async function splat(data, ext) {
  const { makeSplats } = await import('./splat.js'), name = SPLATS[ext];
  const object = makeSplats(await new (await mod(name))[name]().parse(data));
  if (ext !== 'spz') object.rotation.x = Math.PI; // 上下が逆で保存される決まり
  return { object: new THREE.Group().add(object) };
}

/** 戻り値: { object, animations, missing, lost } */
export async function loadModel(item, { renderer } = {}) {
  // BlenderやOpenSCADで変換したものがあれば、そちらを見せる。
  const ext = item.converted || item.ext, url = item.converted ? `/converted/${item.id}.${ext}` : fileUrl(item);
  const base = url.slice(0, url.lastIndexOf('/') + 1);
  const { manager, missing, settled } = watch(base);
  const simple = async (file, name) => new (await mod(file))[name ?? file](manager).loadAsync(url);
  let out;
  const buffer = () => new THREE.FileLoader(manager).setResponseType('arraybuffer').loadAsync(url);
  if (CAD[ext]) {
    const r = await convert(CAD[ext], url, item.main);
    out = { object: r.points ? cloud(new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(r.points, 3))) : parts(r.parts) };
  } else if (ASSIMP.has(ext)) {
    const { glb } = await convert('assimp', url, item.main.split('/').pop());
    await extraTextures(manager, ['a.tga', 'a.dds', 'a.tif']);
    const r = await new (await mod('GLTFLoader')).GLTFLoader(manager).parseAsync(glb.buffer, base);
    r.scene.traverse(o => { for (const m of [o.material ?? []].flat()) { m.side = THREE.DoubleSide; if (m.metalness > 0.9) { m.metalness = 0; m.roughness = Math.max(m.roughness, 0.6); } } });
    out = { object: r.scene, animations: r.animations };
  } else if (ext in SPLATS && ext !== 'ply') out = await splat(await buffer(), ext);
  else switch (ext) {
    case 'blend': { const { parseBlend } = await import('./blend.js'); out = await parseBlend(await buffer(), textures(manager, missing)); break; }
    case 'pmx': case 'pmd': { const { parseMmd } = await import('./mmd.js'); out = await parseMmd(await buffer(), textures(manager, missing)); break; }
    case 'wrl': case 'x3d': case 'x3dv': {
      const { x3dToVrml, x3dvToVrml, wrapUses } = await import('./x3d.js'), text = await new THREE.FileLoader(manager).loadAsync(url);
      const object = new (await mod('VRMLLoader')).VRMLLoader(manager).parse(wrapUses(ext === 'wrl' ? text : (ext === 'x3d' ? x3dToVrml : x3dvToVrml)(text)), base);
      const sky = [];
      object.traverse(o => { if (o.isMesh && o.material.side === THREE.BackSide && o.geometry.type === 'SphereGeometry') sky.push(o); });
      sky.forEach(o => o.removeFromParent()); // 空や地面の背景は、モデルの大きさに含めない
      // 材質が書かれていない部品は影が付かず、形が分からないので、普通の材質に替える。
      object.traverse(o => { if (o.isMesh && o.material.isMeshBasicMaterial) { const { map, vertexColors, side } = o.material; o.material = new THREE.MeshStandardMaterial({ map, vertexColors, side, color: map || vertexColors ? 0xffffff : 0xb9c2c0, roughness: 0.7 }); if (!o.geometry.attributes.normal) o.geometry.computeVertexNormals(); } });
      out = { object };
      break;
    }
    case 'kmz': { const r = await simple('KMZLoader'); out = { object: r.scene }; break; }
    case 'vtk': case 'vtp': {
      let data = await buffer();
      if (data.byteLength < 256) { const wide = new Uint8Array(256).fill(10); wide.set(new Uint8Array(data)); data = wide.buffer; } // 小さすぎるファイルは、three.jsが先頭を読めない
      out = { object: plain(new (await mod('VTKLoader')).VTKLoader(manager).parse(data)) };
      break;
    }
    case 'gcode': {
      const object = await simple('GCodeLoader');
      // 印刷しない移動の線は出さない。
      [...object.children].forEach(o => o.material?.name === 'extruded' || object.remove(o));
      for (const o of object.children) {
        // 線には影が付かないので、線の向きで明るさを変えて、面の違いが分かるようにする。
        const p = o.geometry.attributes.position.array, c = new Float32Array(p.length);
        for (let i = 0; i + 5 < p.length; i += 6) {
          const x = p[i + 3] - p[i], y = p[i + 4] - p[i + 1], k = 0.45 + 0.55 * Math.abs(x * 0.4 - y * 0.92) / (Math.hypot(x, y) || 1);
          for (const j of [i, i + 3]) { c[j] = 0.72 * k; c[j + 1] = 0.36 * k; c[j + 2] = 0.12 * k; }
        }
        o.geometry.setAttribute('color', new THREE.BufferAttribute(c, 3));
        o.material = new THREE.LineBasicMaterial({ vertexColors: true });
      }
      out = { object };
      break;
    }
    case 'bvh': {
      const r = await simple('BVHLoader'), root = r.skeleton.bones[0], lines = new THREE.SkeletonHelper(root);
      lines.material = new THREE.LineBasicMaterial({ color: 0x2f6f6a });
      lines.geometry.deleteAttribute('color');
      lines.matrix = new THREE.Matrix4(); // 骨の子にして、縮尺が2回かからないようにする
      root.add(lines);
      out = { object: new THREE.Group().add(root), animations: [r.clip] };
      out.object.updateMatrixWorld(true);
      break;
    }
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
    case 'ply': {
      const data = await buffer(), head = new TextDecoder('latin1').decode(new Uint8Array(data, 0, Math.min(data.byteLength, 4096)));
      if (/property float f_dc_0/.test(head) && /property float rot_0/.test(head)) { out = await splat(data, 'ply'); break; }
      const g = new (await mod('PLYLoader')).PLYLoader(manager).parse(data); out = { object: g.index ? plain(g) : cloud(g) }; break; } // 面のないPLYは点の集まり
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
  // 見つからなかった画像をそのまま貼ると真っ黒になるので、外して色だけで見せる。
  out.object.traverse(o => {
    for (const m of [o.material ?? []].flat()) for (const [k, v] of Object.entries(m)) if (v?.isTexture && !v.isCubeTexture && !v.isRenderTargetTexture && !v.image && !v.mipmaps?.length) { m[k] = null; m.needsUpdate = true; }
  });
  return { object: out.object, animations: out.animations ?? [], missing: [...missing], lost: out.lost ?? [] };
}

export function measure(object, animations = []) {
  let triangles = 0, vertices = 0, meshes = 0, points = 0, bones = 0, splats = 0;
  const materials = new Set(), textures = new Set();
  object.updateMatrixWorld(true);
  object.traverse(o => {
    if (o.isBone) bones++;
    if (o.userData.splats) { splats += o.userData.splats; vertices += splats; return; }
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
    triangles, vertices, meshes, points, bones, splats, materials: materials.size, textures: textures.size,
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
