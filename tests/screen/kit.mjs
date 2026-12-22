// テスト用の環境。jsdom(画面の部品だけの模型)と headless-gl(画面のない3D描画)を組み合わせる。
// 本物のブラウザーではないので、見た目の細部やSafari・Chrome固有の動きは確かめられない。
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';
import createGL from 'gl';
import { JSDOM } from 'jsdom';
import { PNG } from 'pngjs';

export const root = path.resolve(import.meta.dirname, '../..');
const python = process.env.PYTHON ?? 'python3';

export async function startServer() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'figure-box-'));
  const port = 20000 + Math.floor(Math.random() * 30000);
  const child = spawn(python, ['-m', 'app', '--no-open', '--port', String(port), '--library', path.join(tmp, 'lib')], { cwd: root, stdio: ['ignore', 'pipe', 'inherit'] });
  const base = await new Promise((ok, no) => {
    let text = '';
    child.stdout.on('data', d => { text += d; const m = text.match(/http:\/\/127\.0\.0\.1:\d+/); if (m) ok(m[0]); });
    child.on('exit', c => no(new Error('server exit ' + c)));
  });
  return { tmp, base, stop: () => { child.removeAllListeners(); child.kill(); fs.rmSync(tmp, { recursive: true, force: true }); } };
}

/** Pythonの見本作りで、全形式のファイルを書き出す。 */
export function writeSamples(dir, kind = 'every_format') {
  execFileSync(python, ['-c', 'import sys; from tests import samples as S\nfor k, f in getattr(S, sys.argv[2])().items(): S.write(sys.argv[1] + "/" + k, f)', dir, kind], { cwd: root });
}

export function installDom(base) {
  const html = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8').replace(/<script[\s\S]*?<\/script>/g, '');
  const dom = new JSDOM(html, { url: base + '/', pretendToBeVisual: true });
  const w = dom.window, realFetch = globalThis.fetch;
  for (const k of ['document', 'location', 'localStorage', 'HTMLElement', 'Element', 'Node', 'DOMParser', 'KeyboardEvent', 'MouseEvent', 'Event', 'CustomEvent', 'ProgressEvent', 'getComputedStyle'])
    Object.defineProperty(globalThis, k, { value: w[k], configurable: true, writable: true });
  Object.assign(globalThis, {
    window: w, self: globalThis, devicePixelRatio: 1, FIGURE_BOX_TEST: true,
    addEventListener: w.addEventListener.bind(w), dispatchEvent: w.dispatchEvent.bind(w),
    requestAnimationFrame: f => setTimeout(() => f(performance.now()), 16), cancelAnimationFrame: clearTimeout,
    ResizeObserver: class { observe() {} disconnect() {} }, Worker: fakeWorker(),
    CSS: { escape: s => String(s).replace(/[^\w-]/g, '\\$&') },
    fetch: (url, options) => {
      const target = url instanceof Request ? url.url : String(url);
      if (target.startsWith('file:')) return Promise.resolve(new Response(fs.readFileSync(new URL(target))));
      return realFetch(url instanceof Request ? url : new URL(target, base + '/'), options);
    },
  });
  const RealRequest = globalThis.Request;
  globalThis.Request = class extends RealRequest { constructor(u, o) { super(typeof u === 'string' ? new URL(u, base + '/') : u, o); } };
  Object.defineProperty(globalThis, 'navigator', { value: { userAgent: 'test', clipboard: { writeText: async t => { globalThis.copied = t; } } }, configurable: true });
  // jsdomのdialogには開閉の動きがないので足す。
  w.HTMLDialogElement.prototype.showModal ??= function () { this.setAttribute('open', ''); };
  w.HTMLDialogElement.prototype.close ??= function () { this.removeAttribute('open'); this.dispatchEvent(new w.Event('close')); };
  w.HTMLElement.prototype.scrollTo ??= () => {};
  w.HTMLCanvasElement.prototype.getContext = () => null; // 画像用の板はないので、描画の代わりの部品がそのまま画像にする
  return dom;
}

/** 切り離した作業場(Worker)の代わり。同じ部品を、同じ場所で順に動かす。 */
function fakeWorker() {
  globalThis.require ??= createRequire(import.meta.url);
  globalThis.__dirname ??= root; globalThis.__filename ??= root;
  const options = { importModuleDynamically: vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER };
  globalThis.importScripts = () => {};
  return class {
    constructor(url) {
      const self = this.self = { location: { href: pathToFileURL(path.join(root, 'web/js', path.basename(url.pathname ?? String(url)))).href }, postMessage: data => this.onmessage?.({ data }) };
      const importScripts = u => new vm.Script(fs.readFileSync(u.startsWith('http') ? path.join(root, 'web', new URL(u).pathname) : new URL(u), 'utf8'), options).runInThisContext();
      const near = class { open(_, u) { this.u = u; } send() { this.status = 404; } };
      new vm.Script(`(function (self, importScripts, XMLHttpRequest) {${fs.readFileSync(new URL(url), 'utf8')}\n})`, options).runInThisContext()(self, importScripts, near);
    }
    async postMessage(data) {
      // IFCの部品はNode.jsだと分かると止まるので、そのあいだだけ隠す。
      if (data.kind === 'ifc') this.self.location.href = location.origin + '/js/convert-worker.js';
      const keep = Object.getOwnPropertyDescriptor(globalThis, 'process');
      if (data.kind === 'ifc') Object.defineProperty(globalThis, 'process', { value: undefined, configurable: true });
      try { await this.self.onmessage({ data }); } finally { Object.defineProperty(globalThis, 'process', keep); }
    }
    terminate() {}
  };
}

/** 画像の読み込みを pngjs で代わりに行う。 */
export async function patchImages(THREE) {
  const read = async (url, manager) => {
    const r = await fetch(manager.resolveURL(url));
    if (!r.ok) throw new Error('404 ' + url);
    const png = PNG.sync.read(Buffer.from(await r.arrayBuffer()));
    return { width: png.width, height: png.height, data: new Uint8Array(png.data) };
  };
  for (const L of [THREE.ImageLoader, THREE.ImageBitmapLoader]) {
    L.prototype.load = function (url, onLoad, _, onError) {
      const full = this.path !== undefined ? this.path + url : url;
      this.manager.itemStart(full);
      read(full, this.manager).then(i => { onLoad?.(i); this.manager.itemEnd(full); }, e => { onError?.(e); this.manager.itemError(full); this.manager.itemEnd(full); });
    };
  }
}

/** 本物の three.js の描画を、headless-gl の上で動かす。 */
export function headlessRenderer(THREE, width = 512, height = 512) {
  const canvas = createGL.createCanvas(width, height);
  canvas.style ??= {};
  canvas.addEventListener ??= () => {};
  canvas.removeEventListener ??= () => {};
  const context = canvas.getContext('webgl2', { alpha: true, antialias: true, preserveDrawingBuffer: true, premultipliedAlpha: true });
  const renderer = new THREE.WebGLRenderer({ canvas, context, alpha: true });
  canvas.toBlob = done => done(new Blob([PNG.sync.write(pixels(renderer))], { type: 'image/png' }));
  return renderer;
}

export function pixels(renderer) {
  const gl = renderer.getContext(), { drawingBufferWidth: w, drawingBufferHeight: h } = gl;
  const raw = new Uint8Array(w * h * 4), png = new PNG({ width: w, height: h });
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, raw);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const s = ((h - 1 - y) * w + x) * 4, d = (y * w + x) * 4, a = raw[s + 3];
    for (let c = 0; c < 3; c++) png.data[d + c] = a ? Math.min(255, raw[s + c] * 255 / a) : 0;
    png.data[d + 3] = a;
  }
  return png;
}

/** 絵が描かれている範囲と、平均の色。 */
export function drawn(png) {
  let n = 0, minX = 1e9, maxX = -1, minY = 1e9, maxY = -1;
  const sum = [0, 0, 0], shades = new Set();
  for (let y = 0; y < png.height; y++) for (let x = 0; x < png.width; x++) {
    const i = (y * png.width + x) * 4;
    if (png.data[i + 3] < 128) continue;
    n++; minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y);
    for (let c = 0; c < 3; c++) sum[c] += png.data[i + c];
    shades.add(`${png.data[i] >> 4},${png.data[i + 1] >> 4},${png.data[i + 2] >> 4}`);
  }
  return { share: n / (png.width * png.height), minX, maxX, minY, maxY, mean: sum.map(s => Math.round(s / Math.max(n, 1))), shades: shades.size };
}

export async function until(check, what = '', limit = 15000) {
  const end = Date.now() + limit;
  while (Date.now() < end) { const v = await check(); if (v) return v; await new Promise(r => setTimeout(r, 25)); }
  throw new Error('待っても終わりませんでした: ' + what);
}
