// X3D(XMLで書いたVRMLの後継)を、three.jsが読めるVRMLの書き方に直す。
const HOME = {
  Shape: 'children', Transform: 'children', Group: 'children', Switch: 'choice', LOD: 'level', Inline: 'children', Anchor: 'children', Collision: 'children', StaticGroup: 'children',
  Appearance: 'appearance', Material: 'material', TwoSidedMaterial: 'material', ImageTexture: 'texture', PixelTexture: 'texture', TextureTransform: 'textureTransform',
  Coordinate: 'coord', CoordinateDouble: 'coord', Normal: 'normal', Color: 'color', ColorRGBA: 'color', TextureCoordinate: 'texCoord',
  Box: 'geometry', Sphere: 'geometry', Cone: 'geometry', Cylinder: 'geometry', IndexedFaceSet: 'geometry', IndexedLineSet: 'geometry', PointSet: 'geometry', ElevationGrid: 'geometry', Extrusion: 'geometry',
};
const FACES = { IndexedTriangleSet: 1, TriangleSet: 1, IndexedTriangleStripSet: 2, IndexedTriangleFanSet: 3, IndexedQuadSet: 4, QuadSet: 4 };
const numbers = s => (s ?? '').trim().split(/[\s,]+/).filter(Boolean).map(Number);
const LISTS = new Set(['coordIndex', 'normalIndex', 'colorIndex', 'texCoordIndex', 'point', 'vector', 'height', 'crossSection', 'spine', 'scale[]', 'orientation[]', 'url', 'whichChoice[]', 'range']);
const KEEP = {
  Transform: ['translation', 'rotation', 'scale', 'center', 'scaleOrientation'], Switch: ['whichChoice'], Material: ['ambientIntensity', 'diffuseColor', 'emissiveColor', 'shininess', 'specularColor', 'transparency'],
  ImageTexture: ['url', 'repeatS', 'repeatT'], PixelTexture: ['image', 'repeatS', 'repeatT'], TextureTransform: ['center', 'rotation', 'scale', 'translation'], Coordinate: ['point'], Normal: ['vector'], Color: ['color'], TextureCoordinate: ['point'],
  Box: ['size'], Sphere: ['radius'], Cone: ['bottomRadius', 'height', 'side', 'bottom'], Cylinder: ['radius', 'height', 'side', 'top', 'bottom'],
  IndexedFaceSet: ['coordIndex', 'normalIndex', 'colorIndex', 'texCoordIndex', 'ccw', 'solid', 'convex', 'creaseAngle', 'normalPerVertex', 'colorPerVertex'], IndexedLineSet: ['coordIndex', 'colorIndex', 'colorPerVertex'],
  ElevationGrid: ['xDimension', 'zDimension', 'xSpacing', 'zSpacing', 'height', 'ccw', 'solid', 'creaseAngle', 'normalPerVertex', 'colorPerVertex'], Extrusion: ['beginCap', 'endCap', 'ccw', 'convex', 'creaseAngle', 'crossSection', 'orientation', 'scale', 'spine', 'solid'],
};

function value(node, name, v) {
  if (/^(true|false)$/i.test(v.trim())) return v.trim().toUpperCase();
  if (name === 'url') return `[ ${(v.match(/"[^"]*"/g) ?? [`"${v.trim()}"`]).join(' ')} ]`;
  const list = LISTS.has(name) && !(node === 'Cone' || node === 'Cylinder') || node === 'Color' || node === 'Extrusion' && /scale|orientation/.test(name);
  const n = numbers(v);
  if (n.some(x => !Number.isFinite(x))) throw new Error('X3Dの中の数字を読めませんでした。');
  return list ? `[ ${n.join(' ')} ]` : n.join(' ');
}

/** 三角形や四角形の並びを、普通の面の並び(-1で区切る)に直す。 */
function faces(el, kind) {
  let index = numbers(el.getAttribute('index'));
  if (!index.length) { const c = [...el.children].find(c => c.localName.startsWith('Coordinate')); index = Array.from({ length: numbers(c?.getAttribute('point')).length / 3 }, (_, i) => i); }
  const out = [], add = (...f) => out.push(...f, -1);
  if (kind === 1 || kind === 4) { const n = kind === 1 ? 3 : 4; for (let i = 0; i + n <= index.length; i += n) add(...index.slice(i, i + n)); return out; }
  let run = [];
  for (const i of [...index, -1]) {
    if (i >= 0) { run.push(i); continue; }
    for (let k = 2; k < run.length; k++) kind === 3 ? add(run[0], run[k - 1], run[k]) : k % 2 ? add(run[k - 1], run[k - 2], run[k]) : add(run[k - 2], run[k - 1], run[k]);
    run = [];
  }
  return out;
}

export function x3dToVrml(text) {
  const doc = new DOMParser().parseFromString(text, 'text/xml'), scene = doc.getElementsByTagName('Scene')[0];
  if (doc.getElementsByTagName('parsererror').length || !scene) throw new Error('X3Dの中身を読めませんでした。壊れているかもしれません。');
  const names = new Map(), made = new Set(), name = s => { if (!names.has(s)) names.set(s, `n${names.size}`); return names.get(s); };
  const write = (el, deep = 0) => {
    const triangles = FACES[el.localName], node = triangles ? 'IndexedFaceSet' : { ColorRGBA: 'Color', CoordinateDouble: 'Coordinate', StaticGroup: 'Group', TwoSidedMaterial: 'Material' }[el.localName] ?? el.localName;
    if (deep > 200 || !(node in HOME)) return '';
    const use = el.getAttribute('USE'), def = el.getAttribute('DEF');
    if (use) return made.has(use) ? `USE ${name(use)}` : '';
    const own = [], kids = {};
    for (const a of KEEP[node] ?? []) if (el.hasAttribute(a) && el.getAttribute(a).trim() && !(triangles && /Index$/.test(a))) own.push(`${a} ${value(node, a, el.getAttribute(a))}`);
    if (el.localName === 'ColorRGBA') own.splice(0, 9, `color [ ${numbers(el.getAttribute('color')).filter((_, i) => i % 4 < 3).join(' ')} ]`);
    if (triangles) own.push(`coordIndex [ ${faces(el, triangles).join(' ')} ]`);
    for (const c of el.children) {
      const inner = write(c, deep + 1);
      if (inner) (kids[c.getAttribute('containerField') || HOME[triangles && c.localName === el.localName ? '' : c.localName] || (FACES[c.localName] ? 'geometry' : 'children')] ??= []).push(inner);
    }
    for (const [field, list] of Object.entries(kids)) own.push(/^(children|choice|level)$/.test(field) ? `${field} [ ${list.join('\n')} ]` : `${field} ${list[0]}`);
    if (def) made.add(def);
    return `${def ? `DEF ${name(def)} ` : ''}${node} { ${own.join('\n')} }`;
  };
  return '#VRML V2.0 utf8\n' + [...scene.children].map(c => write(c)).filter(Boolean).join('\n');
}

/** 文字のままのX3D(.x3dv)は、先頭の決まりごとだけを外せばVRMLと同じ。 */
export const x3dvToVrml = text => '#VRML V2.0 utf8\n' + text.replace(/^#X3D.*$/m, '').replace(/^\s*(PROFILE|COMPONENT|META|UNIT)\b.*$/gm, '');

/** three.jsは、部品とその使い回し(USE)が同じ並びに混ざると使い回しを見失うので、使い回しのほうを1つ包む。 */
export function wrapUses(text) {
  const parts = new Set([...text.matchAll(/\bDEF\s+(\S+)\s+(?:Transform|Group|Shape|Switch|LOD|Anchor|Collision|Billboard|Inline)\b/g)].map(m => m[1]));
  return text.replace(/\bUSE\s+([^\s\]},]+)/g, (all, name) => (parts.has(name) ? `Group { children [ ${all} ] }` : all));
}
