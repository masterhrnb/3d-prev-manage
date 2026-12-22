// 3Dの舞台。拡大表示とサムネイル作りの両方で使う。
import * as THREE from 'three';
import { OrbitControls } from '../vendor/three/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from '../vendor/three/jsm/environments/RoomEnvironment.js';
import { disposeModel, loadModel, measure } from './loaders.js';
import { Z_UP } from './formats.js';
import { fingerprint } from './shape.js';

const VIEWS = {
  diagonal: [0.75, 0.5, 1], front: [0, 0, 1], back: [0, 0, -1], left: [-1, 0, 0], right: [1, 0, 0], top: [0, 1, 0.0001],
};

// [まわりの明るさ, 太陽の強さ, 太陽の色, 太陽の位置]
const LIGHTS = { normal: [0.45, 1.5, 0xffffff, [-1.4, 5, 2.2]], soft: [0.95, 0, 0xffffff, [0, 5, 0]], hard: [0.12, 3.2, 0xffffff, [-3, 4, 2]], evening: [0.25, 2.6, 0xffb070, [-5, 1.6, 1.5]] };

const encode = async canvas => {
  for (const kind of ['image/webp', 'image/png']) { const blob = await new Promise(r => canvas.toBlob(r, kind, 0.88)); if (blob) return blob; }
  return null;
};

export class Stage {
  /** makeRenderer は、画面のないテストで差し替えるためにある。 */
  constructor(canvas, { controls = true, makeRenderer } = {}) {
    this.renderer = makeRenderer ? makeRenderer(canvas) : new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.setClearColor(0, 0);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.01, 100);
    const room = new RoomEnvironment(), pmrem = new THREE.PMREMGenerator(this.renderer);
    this.env = pmrem.fromScene(room, 0.04);
    this.scene.environment = this.env.texture;
    this.scene.environmentIntensity = 0.45;
    room.dispose(); pmrem.dispose();
    this.sun = new THREE.DirectionalLight(0xffffff, 1.5);
    this.sun.position.set(-1.4, 5, 2.2);
    this.scene.add(this.sun);
    // 大きさのばらばらなモデルを、一番長い辺が2になるようにこの中へ置く。
    this.pivot = new THREE.Group();
    this.turn = new THREE.Group();
    this.pivot.add(this.turn);
    this.scene.add(this.pivot);
    this.grid = new THREE.GridHelper(4, 16, 0x5d8a86, 0x9aa8a6);
    this.grid.material.transparent = true;
    this.grid.material.opacity = 0.45;
    this.grid.visible = false;
    this.scene.add(this.grid);
    this.controls = controls ? new OrbitControls(this.camera, canvas) : null;
    if (this.controls) { this.controls.enableDamping = true; this.controls.autoRotateSpeed = 1.6; }
    this.center = new THREE.Vector3(0, 1, 0);
    this.radius = 1.7;
    this.clock = null;
    this.token = 0;
  }

  /** 当てる光。name は LIGHTS の名前か、{ file: HDRかEXRの画像 }。 */
  async light(name) {
    if (typeof name === 'object') {
      const exr = /\.exr$/i.test(name.file.name), kind = exr ? 'EXRLoader' : 'HDRLoader', url = URL.createObjectURL(name.file);
      try {
        const map = await new (await import(`../vendor/three/jsm/loaders/${kind}.js`))[kind]().loadAsync(url), pmrem = new THREE.PMREMGenerator(this.renderer);
        const env = pmrem.fromEquirectangular(map);
        map.dispose(); pmrem.dispose(); this.own?.dispose(); this.own = env;
        this.scene.environment = env.texture; this.scene.environmentIntensity = 1; this.sun.intensity = 0;
      } finally { URL.revokeObjectURL(url); }
      return;
    }
    const [env, sun, color, at] = LIGHTS[name] ?? LIGHTS.normal;
    this.scene.environment = this.env.texture; this.scene.environmentIntensity = env;
    this.sun.intensity = sun; this.sun.color.set(color); this.sun.position.set(...at);
  }

  resize(width, height, ratio = 1) {
    if (!width || !height) return;
    this.renderer.setPixelRatio(ratio);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  /** 途中で別のモデルに変わったら null を返す。 */
  async show(item) {
    const token = ++this.token;
    this.clear();
    const loaded = await loadModel(item, { renderer: this.renderer });
    if (token !== this.token) { disposeModel(loaded.object); return null; }
    this.model = loaded.object;
    this.animations = loaded.animations;
    this.stats = measure(this.model, this.animations);
    if (!this.stats.vertices) { this.clear(); throw new Error('形のデータが入っていません。'); }
    this.stats.shape = fingerprint(this.model) ?? undefined;
    this.stats.missing = loaded.missing.slice(0, 20);
    this.stats.lost = loaded.lost.slice(0, 10);
    this.turn.add(this.model);
    if (this.animations.length) this.mixer = new THREE.AnimationMixer(this.model);
    this.up = item.view?.up ?? (Z_UP.has(item.converted || item.ext) ? 'z' : 'y');
    this.place();
    this.look(item.view?.camera ?? 'diagonal');
    return this.stats;
  }

  place() {
    this.turn.rotation.set({ y: 0, z: -Math.PI / 2, '-y': Math.PI, '-z': Math.PI / 2 }[this.up] ?? 0, 0, 0);
    this.pivot.scale.setScalar(1);
    this.pivot.position.set(0, 0, 0);
    this.pivot.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(this.pivot);
    const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
    const longest = Math.max(size.x, size.y, size.z);
    const k = Number.isFinite(longest) && longest > 0 ? 2 / longest : 1;
    this.pivot.scale.setScalar(k);
    this.pivot.position.set(-mid.x * k, -box.min.y * k, -mid.z * k);
    this.pivot.updateMatrixWorld(true);
    this.center.set(0, size.y * k / 2, 0);
    this.radius = Math.max(size.length() * k / 2, 0.2);
  }

  setUp(up) { this.up = up; this.place(); this.look('diagonal'); }

  /** name は決まった向き、または保存しておいた {dir, dist}。 */
  look(view) {
    const saved = typeof view === 'object';
    const dir = new THREE.Vector3(...(saved ? view.dir : VIEWS[view] ?? VIEWS.diagonal)).normalize();
    const half = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const fit = Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect));
    const dist = this.radius / Math.sin(fit) * (saved ? THREE.MathUtils.clamp(view.dist, 0.05, 20) : 1.02);
    this.camera.position.copy(this.center).addScaledVector(dir, dist);
    this.camera.near = this.radius / 200;
    this.camera.far = this.radius * 60;
    this.camera.updateProjectionMatrix();
    this.camera.lookAt(this.center);
    if (this.controls) { this.controls.target.copy(this.center); this.controls.update(); }
  }

  /** 今の向きを、次に開いたときも使える形にする。 */
  currentView() {
    const half = THREE.MathUtils.degToRad(this.camera.fov / 2);
    const fit = Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect));
    const v = this.camera.position.clone().sub(this.center);
    return { dir: v.clone().normalize().toArray().map(x => Number(x.toFixed(4))), dist: Number((v.length() * Math.sin(fit) / this.radius).toFixed(3)) };
  }

  wireframe(on) {
    this.model?.traverse(o => { if (o.isMesh) for (const m of [o.material].flat()) if ('wireframe' in m) m.wireframe = on; });
  }

  play(index) {
    if (!this.mixer) return;
    this.mixer.stopAllAction();
    this.clip = this.animations[index] ?? null;
    if (this.clip) this.mixer.clipAction(this.clip).reset().play();
  }
  seek(seconds) { this.mixer?.setTime(seconds); }
  get time() { return this.clip && this.clip.duration ? this.mixer.time % this.clip.duration : 0; }

  render(delta = 0, playing = false) {
    if (playing) this.mixer?.update(delta);
    this.controls?.update(delta || null);
    this.draw();
  }

  draw() {
    this.model?.traverse(o => o.userData.prepare?.(this.renderer, this.camera));
    this.renderer.render(this.scene, this.camera);
  }

  start(state, onFrame) {
    let last = performance.now();
    const step = now => {
      this.frame = requestAnimationFrame(step);
      const delta = Math.min((now - last) / 1000, 0.1);
      last = now;
      this.render(delta, state.playing);
      onFrame?.();
    };
    this.frame = requestAnimationFrame(step);
  }
  stop() { cancelAnimationFrame(this.frame); }

  toBlob(size = 512) {
    const { width, height } = this.renderer.domElement;
    const view = this.currentView(), grid = this.grid.visible;
    this.grid.visible = false;
    const ratio = this.renderer.getPixelRatio();
    this.resize(size, size, 1);
    this.look(view);
    // 見本画像は棚の板に立って見えるよう、下の余白をなくす。
    this.camera.setViewOffset(size, size, 0, -Math.max(0, this.floorGap() * size - 2), size, size);
    this.draw();
    const flat = this.copy(size), blob = flat ? encode(flat) : new Promise(r => this.renderer.domElement.toBlob(r, 'image/webp', 0.88));
    this.camera.clearViewOffset();
    this.grid.visible = grid;
    this.resize(width / ratio, height / ratio, ratio);
    this.look(view);
    this.draw();
    return blob;
  }

  /** いま描いた絵を、普通の画像用の板へ写す。Safariでは、3Dの画面をそのまま画像にできないことがあるため。 */
  copy(size) {
    const flat = document.createElement('canvas'), g = flat.getContext('2d');
    if (!g) return null;
    flat.width = flat.height = size;
    const gl = this.renderer.getContext(), raw = new Uint8Array(size * size * 4), image = g.createImageData(size, size), out = image.data;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.readPixels(0, 0, size, size, gl.RGBA, gl.UNSIGNED_BYTE, raw);
    this.renderer.resetState();
    // 上下を返し、透き通りの分だけ暗くなっている色を戻す。
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const s = ((size - 1 - y) * size + x) * 4, d = (y * size + x) * 4, a = raw[s + 3];
      if (!a) continue;
      for (let c = 0; c < 3; c++) out[d + c] = raw[s + c] * 255 / a;
      out[d + 3] = a;
    }
    g.putImageData(image, 0, 0);
    return flat;
  }

  /** 画面の下の端からモデルまでの空き(高さを1としたとき)。 */
  floorGap() {
    const { min, max } = new THREE.Box3().setFromObject(this.pivot);
    let low = 1;
    for (const x of [min.x, max.x]) for (const y of [min.y, max.y]) for (const z of [min.z, max.z])
      low = Math.min(low, new THREE.Vector3(x, y, z).project(this.camera).y);
    return Number.isFinite(low) ? (low + 1) / 2 : 0;
  }

  clear() {
    this.mixer?.stopAllAction();
    this.mixer = null; this.clip = null; this.animations = [];
    if (this.model) { this.turn.remove(this.model); disposeModel(this.model); this.model = null; }
  }

  dispose() {
    this.stop(); this.token++; this.clear();
    this.controls?.dispose(); this.env.dispose(); this.own?.dispose(); this.renderer.dispose(); this.renderer.forceContextLoss?.();
  }
}
