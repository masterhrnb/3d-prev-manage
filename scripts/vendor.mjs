// three.js から必要なファイルだけを web/vendor/three へ写す(開発用)。
// 使い方: node scripts/vendor-three.mjs <node_modules/three の場所>
import fs from 'node:fs';
import path from 'node:path';

const src = path.resolve(process.argv[2]);
const dest = path.resolve(import.meta.dirname, '../web/vendor/three');
const pick = ['GLTFLoader', 'FBXLoader', 'ColladaLoader', 'USDLoader', '3MFLoader', 'OBJLoader', 'MTLLoader', 'TDSLoader',
  'AMFLoader', 'PLYLoader', 'VOXLoader', 'STLLoader', 'PCDLoader', 'XYZLoader', 'TGALoader', 'DDSLoader', 'TIFFLoader',
  'EXRLoader', 'DRACOLoader', 'KTX2Loader'].map(n => `examples/jsm/loaders/${n}.js`);
pick.push('examples/jsm/controls/OrbitControls.js', 'examples/jsm/environments/RoomEnvironment.js', 'examples/jsm/libs/meshopt_decoder.module.js');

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
