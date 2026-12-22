// 画面と同じく、'three' を同梱の three.js に向ける。
import { registerHooks } from 'node:module';

const three = new URL('../../web/vendor/three/build/three.module.js', import.meta.url).href;
const web = new URL('../../web/', import.meta.url).href;
registerHooks({
  resolve: (name, ctx, next) => (name === 'three' ? { url: three, format: 'module', shortCircuit: true } : next(name, ctx)),
  load: (url, ctx, next) => next(url, url.startsWith(web) && url.endsWith('.js') ? { ...ctx, format: 'module' } : ctx),
});
