// 写真から作った立体(ガウシアンスプラッティング)を描く。にじんだ粒を奥から順に重ねる。
import * as THREE from 'three';

const WIDE = 1536; // 1つの粒が3マスを使うので、3の倍数

const vertexShader = `
precision highp float; precision highp sampler2D;
uniform mat4 modelViewMatrix, projectionMatrix; in vec3 position;
uniform sampler2D grains; uniform vec2 screen; uniform float focal;
in float order; out vec2 spot; out vec4 tint;
vec4 cell(int i) { return texelFetch(grains, ivec2(i % ${WIDE}, i / ${WIDE}), 0); }
void main() {
  int i = int(order) * 3;
  vec4 a = cell(i), b = cell(i + 1), c = cell(i + 2);
  vec4 eye = modelViewMatrix * vec4(a.xyz, 1.0);
  gl_Position = vec4(0.0, 0.0, 2.0, 1.0);
  if (eye.z > -0.0001) return;
  mat3 turn = mat3(modelViewMatrix), shape = mat3(b.x, b.y, b.z, b.y, b.w, c.x, b.z, c.x, c.y);
  shape = turn * shape * transpose(turn);
  float f = focal, z = -eye.z;
  // 画面に写したときの、だ円の広がり
  mat3x2 j = mat3x2(f / z, 0.0, 0.0, f / z, f * eye.x / (z * z), f * eye.y / (z * z));
  mat2 flat2 = j * shape * transpose(j);
  float p = flat2[0][0] + 0.2, q = flat2[1][1] + 0.2, r = flat2[0][1];
  float mid = (p + q) * 0.5, gap = length(vec2((p - q) * 0.5, r));
  float long2 = mid + gap, short2 = max(mid - gap, 0.05);
  vec2 way = abs(r) < 1e-6 ? (p >= q ? vec2(1, 0) : vec2(0, 1)) : normalize(vec2(r, long2 - p));
  vec2 u = min(sqrt(2.0 * long2), 1024.0) * way, v = min(sqrt(2.0 * short2), 1024.0) * vec2(way.y, -way.x);
  vec4 clip = projectionMatrix * eye;
  spot = position.xy * 2.0;
  int k = int(c.z);
  tint = vec4(vec3(k & 255, (k >> 8) & 255, k >> 16) / 255.0, c.w);
  gl_Position = vec4(clip.xy / clip.w + (spot.x * u + spot.y * v) / screen * 2.0, clip.z / clip.w, 1.0);
}`;
const fragmentShader = `
precision highp float;
in vec2 spot; in vec4 tint; out vec4 color;
uniform float light;
void main() { float d = dot(spot, spot); if (d > 4.0) discard; float a = exp(-d) * tint.a; color = vec4(min(tint.rgb * light, 1.0) * a, a); }`;

export function makeSplats(geometry) {
  const at = geometry.attributes.position.array, cov = geometry.attributes.covariance.array, rgb = geometry.attributes.color.array, n = at.length / 3;
  const high = Math.max(1, Math.ceil(n * 3 / WIDE)), data = new Float32Array(WIDE * high * 4);
  for (let i = 0; i < n; i++) {
    const p = i * 12;
    data[p] = at[i * 3]; data[p + 1] = at[i * 3 + 1]; data[p + 2] = at[i * 3 + 2];
    for (let k = 0; k < 6; k++) data[p + 4 + k] = cov[i * 6 + k];
    data[p + 10] = rgb[i * 4] + rgb[i * 4 + 1] * 256 + rgb[i * 4 + 2] * 65536; data[p + 11] = rgb[i * 4 + 3] / 255;
  }
  const grains = new THREE.DataTexture(data, WIDE, high, THREE.RGBAFormat, THREE.FloatType);
  grains.needsUpdate = true;
  const geo = new THREE.InstancedBufferGeometry(), order = new THREE.InstancedBufferAttribute(new Float32Array(n), 1);
  geo.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0], 3));
  geo.setIndex([0, 1, 2, 0, 2, 3]);
  geo.setAttribute('order', order.setUsage(THREE.DynamicDrawUsage));
  geo.instanceCount = n;
  // 遠くに飛び散った粒が少し混ざるので、ほとんどの粒が収まる範囲を大きさとみなす。
  const box = new THREE.Box3(), pick = Array.from({ length: Math.min(n, 20000) }, (_, i) => Math.floor(i * n / Math.min(n, 20000)));
  for (let k = 0; k < 3; k++) { const s = pick.map(i => at[i * 3 + k]).sort((a, b) => a - b), cut = Math.floor(s.length * 0.01); box.min.setComponent(k, s[cut]); box.max.setComponent(k, s[s.length - 1 - cut]); }
  geo.boundingBox = box; geo.boundingSphere = box.getBoundingSphere(new THREE.Sphere());
  geo.computeBoundingBox = () => {};
  const material = new THREE.RawShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader, fragmentShader, uniforms: { grains: { value: grains }, screen: { value: new THREE.Vector2() }, focal: { value: 1 }, light: { value: 1 } }, transparent: true, depthWrite: false, premultipliedAlpha: true, side: THREE.DoubleSide,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor });
  const mesh = new THREE.Mesh(geo, material), dir = new THREE.Vector3(), last = new THREE.Vector3(), size = new THREE.Vector2(), m = new THREE.Matrix4();
  const depth = new Uint32Array(n), slots = new Uint32Array(65537);
  mesh.frustumCulled = false;
  mesh.userData.splats = n;
  // 並べ替えは描く前に済ませておく必要があるので、舞台(stage.js)から毎回呼ぶ。
  mesh.userData.prepare = (renderer, camera) => {
    camera.updateMatrixWorld();
    renderer.getDrawingBufferSize(size);
    material.uniforms.screen.value.copy(size);
    material.uniforms.focal.value = camera.projectionMatrix.elements[5] * size.y / 2;
    material.uniforms.light.value = renderer.toneMappingExposure;
    m.multiplyMatrices(camera.matrixWorldInverse, mesh.matrixWorld);
    dir.set(m.elements[2], m.elements[6], m.elements[10]).normalize();
    if (dir.dot(last) > 0.9995) return;
    last.copy(dir);
    // 奥にあるものから並べる(同じ深さの箱に入れて数える並べ替え)
    let lo = Infinity, hi = -Infinity;
    const far = new Float32Array(n);
    for (let i = 0; i < n; i++) { const d = far[i] = at[i * 3] * dir.x + at[i * 3 + 1] * dir.y + at[i * 3 + 2] * dir.z; if (d < lo) lo = d; if (d > hi) hi = d; }
    const k = 65535 / (hi - lo || 1);
    slots.fill(0);
    for (let i = 0; i < n; i++) { depth[i] = (far[i] - lo) * k; slots[depth[i] + 1]++; }
    for (let i = 1; i < slots.length; i++) slots[i] += slots[i - 1];
    for (let i = 0; i < n; i++) order.array[slots[depth[i]]++] = i;
    order.needsUpdate = true;
  };
  return mesh;
}
