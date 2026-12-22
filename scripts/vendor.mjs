// 同梱しているソフトから、必要なファイルだけを web/vendor へ写す(開発用)。中身は変えない。
// 使い方: npm install three@0.188.0 fzstd@0.1.1 rhino3dm@9.2.0 web-ifc@0.0.81 occt-import-js@0.0.23 assimpjs@0.0.10
//         node scripts/vendor.mjs <node_modules の場所>
import fs from 'node:fs';
import path from 'node:path';

const modules = path.resolve(process.argv[2]), src = path.join(modules, 'three');
const dest = path.resolve(import.meta.dirname, '../web/vendor/three');
const pick = ['GLTFLoader', 'FBXLoader', 'ColladaLoader', 'USDLoader', '3MFLoader', 'OBJLoader', 'MTLLoader', 'TDSLoader',
  'AMFLoader', 'PLYLoader', 'VOXLoader', 'STLLoader', 'PCDLoader', 'XYZLoader', 'TGALoader', 'DDSLoader', 'TIFFLoader',
  'EXRLoader', 'DRACOLoader', 'KTX2Loader', 'VRMLLoader', 'KMZLoader', 'VTKLoader', 'BVHLoader', 'GCodeLoader', 'SPLATLoader', 'SPZLoader', 'KSPLATLoader',
  'GaussianSplatPLYLoader', 'HDRLoader'].map(n => `examples/jsm/loaders/${n}.js`);
pick.push('examples/jsm/controls/OrbitControls.js', 'examples/jsm/environments/RoomEnvironment.js', 'examples/jsm/libs/meshopt_decoder.module.js', 'examples/jsm/libs/meshopt_simplifier.module.js',
  'examples/jsm/utils/BufferGeometryUtils.js', 'examples/jsm/utils/WebGLTextureUtils.js', ...['GLTFExporter', 'OBJExporter', 'PLYExporter', 'STLExporter', 'USDZExporter'].map(n => `examples/jsm/exporters/${n}.js`));

const seen = new Set();
const walk = rel => {
  if (seen.has(rel)) return;
  seen.add(rel);
  const text = fs.readFileSync(path.join(src, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  for (const m of text.matchAll(/(?:from|import)\s*['"](\.[^'"]+)['"]/g)) walk(path.join(path.dirname(rel), m[1]));
};
pick.forEach(walk);
['build/three.module.js', 'build/three.core.js', 'LICENSE',
  'examples/jsm/libs/draco/README.md', 'examples/jsm/libs/draco/gltf/draco_decoder.wasm', 'examples/jsm/libs/draco/gltf/draco_wasm_wrapper.js',
  'examples/jsm/libs/basis/README.md', 'examples/jsm/libs/basis/basis_transcoder.js', 'examples/jsm/libs/basis/basis_transcoder.wasm'].forEach(f => seen.add(f));

fs.rmSync(dest, { recursive: true, force: true });
for (const rel of [...seen].sort()) {
  const out = path.join(dest, rel.replace(/^examples\/jsm\//, 'jsm/'));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.copyFileSync(path.join(src, rel), out);
}
const { version } = JSON.parse(fs.readFileSync(path.join(src, 'package.json'), 'utf8'));
fs.writeFileSync(path.join(dest, 'VERSION'), `three ${version}\n`);
console.log(`three ${version}: ${seen.size} files`);

const others = {
  fzstd: ['esm/index.mjs', 'LICENSE'], occt: ['dist/occt-import-js.js', 'dist/occt-import-js.wasm', 'dist/license.occt-import-js.txt', 'dist/license.occt.txt'],
  rhino: ['rhino3dm.js', 'rhino3dm.wasm'], ifc: ['web-ifc-api-iife.js', 'web-ifc.wasm', 'LICENSE.md'], assimp: ['dist/assimpjs.js', 'dist/assimpjs.wasm', 'dist/license.assimp.txt', 'dist/license.assimpjs.txt'],
};
const names = { occt: 'occt-import-js', rhino: 'rhino3dm', ifc: 'web-ifc', assimp: 'assimpjs' };
for (const [name, files] of Object.entries(others)) {
  const from = path.join(modules, names[name] ?? name), to = path.join(dest, '..', name);
  fs.mkdirSync(to, { recursive: true });
  for (const f of files) fs.copyFileSync(path.join(from, f), path.join(to, path.basename(f)));
  console.log(name, JSON.parse(fs.readFileSync(path.join(from, 'package.json'), 'utf8')).version);
}
