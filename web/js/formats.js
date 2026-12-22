// app/formats.py と同じ内容にしておくこと(tests/test_formats.py が確かめる)。
export const PREVIEW = ['glb', 'gltf', 'vrm', 'fbx', 'dae', 'usdz', 'usdc', 'usda', 'usd', '3mf', 'obj', 'pmx', 'pmd', 'blend', '3ds', 'lwo', 'lxo', 'x', 'ms3d', 'b3d', 'wrl', 'x3d', 'x3dv', 'kmz', 'zae', 'step', 'stp', 'iges', 'igs', '3dm', 'fcstd', 'brep', 'brp', 'ifc', 'amf', 'ply', 'vox', 'stl', 'ac', 'cob', 'ase', 'dxf', 'off', 'smd', 'md2', 'md3', 'md5mesh', 'q3o', 'sib', 'iqm', 'bvh', 'vtk', 'vtp', 'gcode', 'splat', 'spz', 'ksplat', 'pcd', 'xyz'];
export const STORE_ONLY = ['max', 'c4d', 'ma', 'mb', 'ztl', 'zpr', 'skp', 'f3d', 'f3z', 'scad', 'sldprt', 'sldasm', 'ipt', 'iam', 'catpart', 'x_t', 'x_b', 'sat', 'jt', 'hip', 'ldr', 'mpd', 'spp'];
const TEXTURES = ['png', 'jpg', 'jpeg', 'webp', 'tga', 'bmp', 'gif', 'tif', 'tiff', 'exr', 'hdr', 'dds', 'ktx', 'ktx2', 'psd'];
const OTHERS = ['bin', 'mtl', 'vmd', 'sph', 'spa', 'md5anim', 'skin', 'vrma', 'txt', 'md', 'rtf', 'pdf', 'url', 'zip', 'rar', '7z', 'unitypackage', 'lzh', 'lha', 'tar', 'tgz', 'gz', 'tbz', 'tbz2', 'bz2', 'txz', 'xz'];
const SEND = new Set([...PREVIEW, ...STORE_ONLY, ...TEXTURES, ...OTHERS]);

// 上がZの向きで作られることが多い形式。表示のときだけ起こす(ファイルは変えない)。
export const Z_UP = new Set(['stl', '3mf', 'amf', '3ds', 'blend', 'step', 'stp', 'iges', 'igs', 'brep', 'brp', 'fcstd', '3dm', 'dxf']);

export const extOf = name => {
  const base = name.split('/').pop();
  return base.includes('.') ? base.split('.').pop().toLowerCase() : '';
};
export const canPreview = item => PREVIEW.includes(item.converted || item.ext);

/** 落とされたファイルのうち、アプリへ送る意味があるものか。 */
export const worthSending = path => {
  if (path.split('/').some(p => p.startsWith('.') || ['__MACOSX', 'node_modules'].includes(p))) return false;
  const ext = extOf(path);
  // 分割された圧縮ファイルの続きも送る。
  if (SEND.has(ext) || /\.(?:[r-y]\d\d|z\d\d|(?:7z|zip|rar)\.\d{3,4})$/i.test(path)) return true;
  return ext === '' && /licen[sc]e|readme|credit/i.test(path);
};

export const bytes = n => {
  if (n < 1000) return `${n} B`;
  for (const u of ['KB', 'MB', 'GB', 'TB']) {
    n /= 1000;
    if (n < 999.5 || u === 'TB') return `${n < 9.95 ? n.toFixed(1) : Math.round(n)} ${u}`;
  }
};
export const count = n => (n >= 1e8 ? `${(n / 1e8).toFixed(1)}億` : n >= 1e4 ? `${(n / 1e4).toFixed(n >= 1e6 ? 0 : 1)}万` : n.toLocaleString('ja-JP'));
