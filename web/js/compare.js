// 2〜4つのモデルを並べて、同じ向きで見比べる。
import { fill, h } from './dom.js';
import { bytes, count } from './formats.js';

export async function openCompare(app, items) {
  const back = document.activeElement, stages = [];
  let link = true, moving = false, open = true, frame;
  app.thumbs.pause();
  const cells = items.map(item => {
    const canvas = h('canvas', { 'aria-label': `${item.name} の3D` }), wait = h('div', { class: 'wait' }, h('p', {}, '読み込んでいます…'));
    return { item, canvas, wait, room: h('div', { class: 'room' }, canvas, wait), facts: h('dl', { class: 'facts' }) };
  });
  const close = () => {
    open = false;
    cancelAnimationFrame(frame);
    watcher.disconnect();
    stages.forEach(s => s.dispose());
    box.close(); box.remove();
    app.thumbs.resume();
    if (back?.isConnected) back.focus();
  };
  const together = h('button', { 'aria-pressed': 'true', onclick: () => { link = !link; together.setAttribute('aria-pressed', String(link)); } }, '向きをそろえて回す');
  const box = h('dialog', { class: 'compare' },
    h('div', { class: 'row' }, h('h2', {}, `${items.length}つを見比べる`), together,
      ['斜め:diagonal', '正面:front', '右:right', '上:top'].map(x => { const [t, k] = x.split(':'); return h('button', { onclick: () => stages.forEach(s => s.look(k)) }, t); }),
      h('button', { class: 'primary', style: 'margin-left:auto', onclick: close }, '閉じる')),
    h('div', { class: 'cells', style: `--n:${items.length > 2 ? 2 : items.length}` }, cells.map(c => h('section', { class: 'viewer light-back' }, h('h3', {}, c.item.name), c.room, c.facts))));
  box.addEventListener('cancel', e => { e.preventDefault(); close(); });
  document.body.append(box); box.showModal();
  const watcher = new ResizeObserver(() => cells.forEach(c => c.stage?.resize(c.room.clientWidth, c.room.clientHeight, Math.min(devicePixelRatio || 1, 2))));
  const { Stage } = await import('./stage.js');
  for (const c of cells) {
    if (!open) return;
    try {
      const s = c.stage = app.makeStage(Stage, c.canvas);
      stages.push(s);
      s.resize(c.room.clientWidth, c.room.clientHeight, Math.min(devicePixelRatio || 1, 2));
      const stats = await s.show(c.item);
      if (!open || !stats) return;
      if (s.controls) s.controls.enableDamping = false; // 余韻で動くと、向きがずれていくため
      s.look('diagonal');
      fill(c.wait);
      watcher.observe(c.room);
      s.controls?.addEventListener?.('change', () => {
        // 触った1つの向きを、ほかにも写す。
        if (!link || moving) return;
        moving = true;
        const view = s.currentView();
        for (const o of stages) if (o !== s && o.model) o.look(view);
        moving = false;
      });
      const row = (k, v) => Boolean(v) && [h('dt', {}, k), h('dd', {}, v)];
      fill(c.facts, row('形式', c.item.ext.toUpperCase()), row('サイズ', bytes(c.item.size)), row('面', stats.triangles && count(stats.triangles)), row('画像', stats.textures && String(stats.textures)),
        row('縦横奥行き', stats.size.map(x => x.toLocaleString('ja-JP', { maximumSignificantDigits: 3 })).join(' × ')), row('ライセンス', app.data.licenses.find(x => x.id === c.item.license)?.label));
    } catch (e) { fill(c.wait, h('p', {}, `表示できませんでした。${e?.message ?? e}`)); }
  }
  let last = performance.now();
  const step = now => { frame = requestAnimationFrame(step); const d = Math.min((now - last) / 1000, 0.1); last = now; moving = true; stages.forEach(s => s.model && s.render(d)); moving = false; };
  if (open) frame = requestAnimationFrame(step);
  return { box, stages, close };
}
