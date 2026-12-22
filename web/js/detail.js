// 1つのモデルを大きく見る画面。左が3D、右が情報。
import { $, fill, h, isEnter, toast } from './dom.js';
import { post, putThumb } from './api.js';
import { bytes, canPreview, count } from './formats.js';
import { creditText } from './query.js';
import { saveThumb } from './thumbs.js';

const VIEW_NAMES = { diagonal: '斜め', front: '正面', back: '後ろ', left: '左', right: '右', top: '上' };
let memory = { back: 'light', light: 1 }; // 開き直しても保つ設定

export class Detail {
  constructor(app) { this.app = app; this.el = $('detail'); }
  get isOpen() { return !this.el.hidden; }

  async open(item) {
    this.app.thumbs.pause();
    if (!this.isOpen) this.back = document.activeElement;
    this.item = item;
    this.el.hidden = false;
    for (const id of ['top', 'body', 'picked']) $(id).inert = true;
    this.draw();
    this.el.querySelector('.close').focus();
    await this.load();
  }

  close() {
    this.leave();
    this.el.hidden = true;
    for (const id of ['top', 'body', 'picked']) $(id).inert = false;
    fill(this.el);
    this.app.thumbs.resume();
    this.app.draw();
    if (this.back?.isConnected) this.back.focus();
  }

  leave() {
    this.observer?.disconnect();
    this.stage?.dispose();
    this.stage = null;
  }

  move(step) {
    const list = this.app.shown, at = list.findIndex(i => i.id === this.item.id);
    const next = list[at + step];
    if (next) this.open(this.app.byId(next.id));
  }

  draw() {
    this.leave();
    this.canvas = h('canvas', { 'aria-label': '3Dモデル。ドラッグで回転、ホイールで拡大' });
    this.wait = h('div', { class: 'wait' });
    this.tools = h('div', { class: 'tools' });
    this.room = h('div', { class: 'room' }, this.canvas, this.wait);
    this.viewer = h('div', { class: `viewer ${memory.back}-back` },
      h('div', { class: 'head' },
        h('button', { class: 'close', onclick: () => this.close() }, '← 棚に戻る'),
        h('div', { class: 'row' },
          h('button', { onclick: () => this.move(-1), 'aria-label': '前のモデル' }, '前'),
          h('button', { onclick: () => this.move(1), 'aria-label': '次のモデル' }, '次'))),
      this.room, this.tools);
    this.sheet = h('aside', { class: 'sheet' });
    fill(this.el, this.viewer, this.sheet);
    this.drawSheet();
  }

  async load() {
    const item = this.item;
    const still = () => this.isOpen && this.item === item;
    if (!canPreview(item)) {
      this.say(`${item.ext.toUpperCase()} は、このアプリでは中身を表示できません。登録と整理はできます。`, true);
      return;
    }
    this.say('読み込んでいます…');
    try {
      const { Stage } = await import('./stage.js');
      if (!still()) return;
      this.stage = this.app.makeStage(Stage, this.canvas);
      const fit = () => this.stage?.resize(this.room.clientWidth, this.room.clientHeight, Math.min(devicePixelRatio || 1, 2));
      this.observer = new ResizeObserver(fit);
      this.observer.observe(this.room);
      fit();
      const stage = this.stage, stats = await stage.show(item);
      if (!stats || !still()) return;
      this.say('');
      stage.renderer.toneMappingExposure = memory.light;
      this.state = { playing: Boolean(stats.clips.length) };
      if (stats.clips.length) stage.play(0);
      this.drawTools();
      stage.start(this.state, () => { if (this.state.playing && this.scrub) this.scrub.value = stage.time; });
      await post('items/stats', { id: item.id, stats });
      const change = { stats };
      if (!item.thumb) change.thumb = await saveThumb(stage, item);
      this.app.patch(item.id, change);
      this.item = this.app.byId(item.id);
      this.drawFacts();
    } catch (e) {
      if (still()) this.say(`表示できませんでした。${e?.message ?? e}`, true);
    }
  }

  say(text, withThumb) {
    const t = withThumb && this.item.thumb && h('img', { src: `/thumb/${this.item.id}?v=${this.item.thumb}`, alt: '' });
    fill(this.wait, t, text && h('p', {}, text));
  }

  drawTools() {
    const { stage, state } = this, clips = stage.stats.clips;
    const toggle = (label, on, run) => {
      const b = h('button', { 'aria-pressed': String(on), onclick: () => { on = !on; b.setAttribute('aria-pressed', String(on)); run(on); } }, label);
      return b;
    };
    this.scrub = null;
    let motion = null;
    if (clips.length) {
      this.scrub = h('input', { type: 'range', min: 0, max: clips[0].seconds, step: 0.01, value: 0, 'aria-label': '動きの位置',
        oninput: e => { state.playing = false; playing.textContent = '再生'; stage.seek(Number(e.target.value)); } });
      const playing = h('button', { onclick: () => { state.playing = !state.playing; playing.textContent = state.playing ? '停止' : '再生'; } }, '停止');
      motion = h('span', { class: 'row' },
        h('select', { 'aria-label': '動きの種類', onchange: e => { stage.play(Number(e.target.value)); this.scrub.max = clips[e.target.value].seconds; state.playing = true; playing.textContent = '停止'; } },
          clips.map((c, i) => h('option', { value: i }, `${c.name}(${c.seconds}秒)`))), playing, this.scrub);
    }
    fill(this.tools,
      h('span', { class: 'set', role: 'group', 'aria-label': '見る向き' }, Object.entries(VIEW_NAMES).map(([k, v]) => h('button', { onclick: () => stage.look(k) }, v))),
      h('span', { class: 'row' },
        toggle('自動で回す', false, on => { stage.controls.autoRotate = on; }),
        toggle('線で見る', false, on => stage.wireframe(on)),
        toggle('床の目盛り', false, on => { stage.grid.visible = on; }),
        toggle('暗い背景', memory.back === 'dark', on => { memory.back = on ? 'dark' : 'light'; this.viewer.className = `viewer ${memory.back}-back`; })),
      h('label', { class: 'inline' }, '明るさ', h('input', { type: 'range', min: 0.2, max: 2.5, step: 0.05, value: memory.light, oninput: e => { stage.renderer.toneMappingExposure = memory.light = Number(e.target.value); } })),
      motion,
      h('button', { onclick: () => this.flip() }, '上向きを変える'),
      h('button', { onclick: () => this.keepView() }, 'この向きを見本画像にする'));
  }

  async flip() {
    this.stage.setUp(this.stage.up === 'z' ? 'y' : 'z');
    await this.keepView('モデルの上向きを変えて保存しました。元のファイルは変えていません。');
  }

  async keepView(message = 'この向きを見本画像にしました。') {
    const { item, stage } = this;
    try {
      const view = { up: stage.up, camera: stage.currentView() };
      await post('items/update', { ids: [item.id], set: { view } });
      const thumb = await saveThumb(stage, item);
      this.app.patch(item.id, { view, thumb });
      this.item = this.app.byId(item.id);
      toast(message);
    } catch (e) { toast(e.message); }
  }

  async save(set, extra = {}, done) {
    try {
      if (done) done.value = '';
      await post('items/update', { ids: [this.item.id], set, ...extra });
      await this.app.reload();
      this.item = this.app.byId(this.item.id);
      this.drawSheet();
    } catch (e) { toast(e.message); this.drawSheet(); }
  }

  rate(n) { this.save({ rating: n === this.item.rating ? 0 : n }); }

  drawSheet() {
    const { item, app } = this, lic = app.data.licenses.find(x => x.id === item.license) ?? app.data.licenses[0];
    const text = (key, label, type = 'text') => h('label', { class: 'field' }, h('span', {}, label),
      h('input', { type, 'data-key': key, value: item[key], onchange: e => this.save({ [key]: e.target.value }) }));
    const yes = { true: '使える', false: '使えない', null: '配布ページで確認' }, need = { true: '必要', false: '不要', null: '配布ページで確認' };
    const addTag = h('input', { type: 'text', list: 'all-tags', placeholder: 'タグを足す(Enterで決定)', 'data-key': 'tag', 'aria-label': 'タグを足す',
      onkeydown: e => { if (isEnter(e) && e.target.value.trim()) this.save({}, { add_tags: splitTags(e.target.value) }, e.target); } });
    this.facts = h('dl', { class: 'facts' });
    // 描き直しのあいだに次の欄へ入力していても、書きかけを消さない。
    const now = document.activeElement, typing = this.sheet.contains(now) && now.dataset.key && { key: now.dataset.key, value: now.value, id: this.typedFor };
    fill(this.sheet,
      item.trashed_at && h('p', { class: 'notice' }, 'ごみ箱に入っています。'),
      h('input', { class: 'title', type: 'text', 'data-key': 'name', value: item.name, 'aria-label': '名前', onchange: e => this.save({ name: e.target.value }) }),
      h('div', { class: 'stars', role: 'group', 'aria-label': '評価' }, [1, 2, 3, 4, 5].map(n => h('button', { class: n <= item.rating && 'on', 'aria-label': `評価 ${n}`, 'aria-pressed': String(n === item.rating), onclick: () => this.rate(n) }, '★'))),
      h('div', { class: 'field' }, h('span', {}, 'タグ'),
        h('div', { class: 'chips' }, item.tags.map(t => h('span', { class: 'chip' }, t, h('button', { 'aria-label': `${t} を外す`, onclick: () => this.save({}, { remove_tags: [t] }) }, '×')))), addTag),
      app.data.shelves.length > 0 && h('div', { class: 'field' }, h('span', {}, '棚'),
        h('div', { class: 'chips' }, app.data.shelves.map(s => {
          const on = item.shelves.includes(s.id);
          return h('button', { class: 'chip', 'aria-pressed': String(on), onclick: () => this.save({}, on ? { remove_shelves: [s.id] } : { add_shelves: [s.id] }) }, s.name);
        }))),
      h('label', { class: 'field' }, h('span', {}, 'ライセンス'),
        h('select', { onchange: e => this.save({ license: e.target.value }) }, app.data.licenses.map(x => h('option', { value: x.id, selected: x.id === item.license }, x.label)))),
      h('p', { class: 'small soft' }, `商用利用: ${yes[lic.commercial]} / 作者名の表示: ${need[lic.credit]}`,
        item.license_from && h('span', {}, h('br'), `同梱の ${item.license_from.split('/').pop()} から読み取りました${item.license_detail ? `(${item.license_detail})` : ''}。`)),
      text('author', '作者'), text('source_url', '入手元のアドレス', 'url'),
      h('div', { class: 'row' },
        /^https?:\/\//i.test(item.source_url) && h('a', { href: item.source_url, target: '_blank', rel: 'noopener noreferrer' }, '入手元を開く'),
        h('button', { onclick: () => app.copy(creditText([item], app.data.licenses), '作者名の表記をコピーしました。') }, '作者名の表記をコピー')),
      h('label', { class: 'field' }, h('span', {}, 'メモ'), h('textarea', { rows: 3, 'data-key': 'note', value: item.note, onchange: e => this.save({ note: e.target.value }) })),
      item.missing.length > 0 && h('p', { class: 'notice' }, `モデルが参照しているファイルが見つかりません: ${item.missing.join('、')}`),
      this.facts,
      h('div', { class: 'row' },
        app.data.mac && h('button', { onclick: () => post('items/reveal', { id: item.id }).catch(e => toast(e.message)) }, 'Finderで表示'),
        h('button', { onclick: () => this.pickImage() }, '見本画像を選ぶ'),
        item.trashed_at
          ? h('button', { onclick: async () => { await app.trash([item.id], false); this.item = app.byId(item.id); this.drawSheet(); } }, 'ごみ箱から戻す')
          : h('button', { onclick: async () => { await app.trash([item.id], true); this.close(); } }, 'ごみ箱へ')));
    this.drawFacts();
    this.typedFor = item.id;
    if (typing && typing.id === item.id) {
      const field = this.sheet.querySelector(`[data-key="${typing.key}"]`);
      field.focus();
      if (field.value !== typing.value) field.value = typing.value;
    }
  }

  drawFacts() {
    const i = this.item, s = i.stats, rows = [];
    const add = (k, v) => v && rows.push(h('dt', {}, k), h('dd', {}, v));
    add('形式', [i.ext, ...i.alts.map(a => a.split('.').pop())].map(x => x.toUpperCase()).join(' / '));
    add('サイズ', bytes(i.size));
    add('面(三角形)', s.triangles ? count(s.triangles) : '');
    add('頂点', s.vertices ? count(s.vertices) : '');
    add('縦横奥行き', s.size?.some(Boolean) ? s.size.map(x => x.toLocaleString('ja-JP', { maximumSignificantDigits: 4 })).join(' × ') + '(ファイル内の数値)' : '');
    add('材質 / 画像', s.materials ? `${s.materials} / ${s.textures}` : '');
    add('骨', s.bones ? `${s.bones}本` : '');
    add('動き', s.clips?.length ? `${s.clips.length}種類` : '');
    add('表示できない画像', s.missing?.join('、'));
    add('表示の失敗', s.failed);
    add('登録日', new Date(i.added_at * 1000).toLocaleString('ja-JP', { dateStyle: 'medium', timeStyle: 'short' }));
    add('まとまり', i.package_title);
    add('ファイル', i.main);
    fill(this.facts, rows);
  }

  pickImage() {
    const input = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp' });
    input.addEventListener('change', async () => {
      if (!input.files[0]) return;
      try {
        const { thumb } = await putThumb(this.item.id, input.files[0]);
        this.app.patch(this.item.id, { thumb });
        this.item = this.app.byId(this.item.id);
        if (!canPreview(this.item)) this.say(this.wait.textContent, true);
        toast('見本画像を変えました。');
      } catch (e) { toast(e.message); }
    });
    input.click();
  }
}
export const splitTags = s => s.split(/[,、，]/).map(x => x.trim()).filter(Boolean);
