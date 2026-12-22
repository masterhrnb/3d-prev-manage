import { $, ask, fill, h, isEnter, toast } from './dom.js';
import { get, post } from './api.js';
import { bytes, canPreview, count } from './formats.js';
import { creditText, EMPTY, filterItems, isFiltered, SCOPES, shelfList, shelfTree, sortItems, sortLike, SORTS, sortTwins, tagCounts } from './query.js';
import { Detail, splitTags } from './detail.js';
import { Importing, watchDrops } from './importing.js';
import { fromSeen, fromWords } from './suggest.js';
import { Thumbs } from './thumbs.js';

const PAGE = 240;
const DELETE = Symbol('delete');

const NO_3D = 'このブラウザーでは3Dの表示(WebGL: Web Graphics Library)が使えません。ブラウザーを一度終了して開き直すか、SafariかChromeの新しい版で開いてください。整理はこのまま続けられます。';

export class App {
  constructor({ makeStage } = {}) {
    this.query = structuredClone(EMPTY);
    this.sort = localStorage.getItem('figure-box-sort') ?? 'new';
    this.zoom = Number(localStorage.getItem('figure-box-zoom')) || 180;
    this.picked = new Set();
    this.limit = PAGE;
    this.folded = new Set(JSON.parse(localStorage.getItem('figure-box-folded') ?? '[]'));
    this.makeStage = (Stage, canvas, options) => {
      try { return makeStage ? makeStage(Stage, canvas, options) : new Stage(canvas, options); } catch (e) { console.error(e); throw Object.assign(new Error(NO_3D), { no3d: true }); }
    };
    this.detail = new Detail(this);
    this.importing = new Importing(this);
    this.thumbs = new Thumbs({
      makeStage: () => {
        const stage = this.makeStage(this.Stage, document.createElement('canvas'), { controls: false });
        stage.resize(512, 512, 1);
        return stage;
      },
      onDone: (id, change) => { this.patch(id, change); this.drawCard(id); },
      onState: text => { $('work').textContent = text; $('work').hidden = !text; },
    });
  }

  async init() {
    fill($('scope'), Object.entries(SCOPES).map(([k, v]) => h('option', { value: k }, v)));
    fill($('sort'), Object.entries(SORTS).map(([k, v]) => h('option', { value: k }, v)));
    $('sort').value = this.sort;
    $('zoom').value = this.zoom;
    this.setZoom(this.zoom);
    let wait;
    $('text').addEventListener('input', () => { clearTimeout(wait); wait = setTimeout(() => this.search({ text: $('text').value }), 120); });
    $('scope').addEventListener('change', e => this.search({ scope: e.target.value }));
    $('sort').addEventListener('change', e => { this.sort = e.target.value; localStorage.setItem('figure-box-sort', this.sort); this.drawShelf(); });
    $('zoom').addEventListener('input', e => this.setZoom(Number(e.target.value)));
    $('narrow').addEventListener('click', () => { $('filters').hidden = !$('filters').hidden; this.drawFilters(); });
    $('add').addEventListener('click', () => this.importing.open());
    $('menu').addEventListener('click', () => { const on = document.body.classList.toggle('rail-open'); $('menu').setAttribute('aria-expanded', String(on)); });
    $('rail').addEventListener('click', e => { if (e.target.closest('.place > .go')) { document.body.classList.remove('rail-open'); $('menu').setAttribute('aria-expanded', 'false'); } });
    addEventListener('keydown', e => this.key(e));
    addEventListener('pagehide', () => Thumbs.leave());
    watchDrops(this);
    await this.reload();
    this.draw();
    const crashed = Thumbs.crashed();
    if (crashed && this.byId(crashed)) {
      const stats = { failed: '前回、表示の途中で止まりました。', tried: this.data.version };
      await post('items/stats', { id: crashed, stats }).catch(() => {});
      this.patch(crashed, { stats });
    }
    this.Stage = (await import('./stage.js')).Stage;
    this.ready = true;
    this.thumbs.sync(this.data.items);
  }

  setZoom(n) {
    this.zoom = n;
    localStorage.setItem('figure-box-zoom', n);
    $('shelf').style.setProperty('--card', n + 'px');
  }

  byId(id) { return this.data.items.find(i => i.id === id); }
  patch(id, change) { const i = this.byId(id); if (i) Object.assign(i, change); }

  async reload() {
    this.data = await get('state');
    for (const id of this.picked) if (!this.byId(id)) this.picked.delete(id);
    this.thumbs.version = this.data.version;
    this.thumbs.looks = this.thumbs.looks || Boolean(this.data.can_look) && !this.ready;
    if (this.ready) this.thumbs.sync(this.data.items);
    if (!this.detail.isOpen) this.draw();
  }

  /** 変更を送り、最新の状態を読み直す。 */
  async act(path, body, message) {
    try {
      const r = await post(path, body);
      await this.reload();
      if (message) toast(message);
      return r;
    } catch (e) { toast(e.message); return null; }
  }

  search(change) {
    Object.assign(this.query, change);
    this.limit = PAGE;
    this.draw();
  }
  filter(query) { return filterItems(this.data.items, query, this.data.licenses, this.data.shelves); }
  /** 形の似たものを、近い順に並べる。 */
  showLike(item) { this.query = { ...structuredClone(EMPTY), like: item.id }; $('text').value = ''; this.search({}); $('shelf').parentElement.scrollTop = 0; }
  go(place) { this.picked.clear(); this.search({ place, like: '' }); $('shelf').parentElement.scrollTop = 0; }

  draw() {
    if (!this.data) return;
    const words = tagCounts(this.data.items).map(([t]) => h('option', { value: t }));
    fill($('all-tags'), words);
    fill($('tag-words'), words.map(o => o.cloneNode()));
    this.drawRail(); this.drawFilters(); this.drawShelf();
  }

  // ---------- 左の列 ----------

  drawRail() {
    const live = this.data.items.filter(i => !i.trashed_at), q = this.query;
    const place = (key, label, n, menu) => h('li', { class: `place${q.place === key ? ' on' : ''}` },
      h('button', { class: 'go', 'aria-current': q.place === key && 'true', onclick: () => this.go(key) }, h('span', {}, label), h('span', { class: 'n' }, n)), menu);
    const dots = (label, run) => h('button', { class: 'dots', 'aria-label': label, title: label, onclick: run }, '…');
    fill($('rail'),
      h('section', {}, h('ul', {},
        place('all', 'すべて', live.length),
        place('untagged', 'タグなし', live.filter(i => !i.tags.length).length),
        place('nolicense', 'ライセンス未確認', live.filter(i => !i.license).length),
        place('twins', '形がほぼ同じ', ''),
        place('trash', 'ごみ箱', this.data.items.length - live.length))),
      h('section', {}, h('h2', {}, '棚', h('button', { class: 'link', onclick: () => this.newShelf() }, '作る')),
        h('ul', {}, this.shelfRows(live, place, dots))),
      this.data.searches.length > 0 && h('section', {}, h('h2', {}, '保存した条件'),
        h('ul', {}, this.data.searches.map(s => h('li', { class: 'place' },
          h('button', { onclick: () => { this.query = { ...structuredClone(EMPTY), ...s.query }; $('text').value = this.query.text; $('scope').value = this.query.scope; this.search({}); } },
            h('span', {}, s.name), h('span', { class: 'n' }, this.filter(s.query).length)),
          dots(`${s.name} を消す`, async () => { if (await ask({ title: `条件「${s.name}」を消しますか`, text: 'モデルは消えません。', ok: '消す' })) this.act('searches/delete', { id: s.id }); }))))),
      h('section', {}, h('h2', {}, 'タグ'),
        h('ul', {}, tagCounts(this.data.items).map(([t, n]) => {
          const on = q.tags.includes(t);
          return h('li', { class: `place${on ? ' on' : ''}` },
            h('button', { 'aria-pressed': String(on), onclick: () => this.search({ tags: on ? q.tags.filter(x => x !== t) : [...q.tags, t], notTags: q.notTags.filter(x => x !== t) }) }, h('span', {}, t), h('span', { class: 'n' }, n)),
            dots(`${t} の変更`, () => this.editTag(t)));
        }))),
      h('section', {}, h('ul', {},
        h('li', {}, h('a', { href: '/api/export.csv', class: 'small' }, '一覧を書き出す(CSV)')),
        live.length > 0 && h('li', {}, h('button', { class: 'link small', onclick: () => this.carry(live.map(i => i.id)) }, 'すべてを持ち出す')),
        h('li', {}, h('button', { class: 'link small', onclick: () => this.quit() }, 'アプリを終了')))));
  }

  shelfRows(live, place, dots) {
    const list = shelfList(this.data.shelves), hidden = new Set(), out = [];
    for (const s of list) {
      if (hidden.has(s.parent)) { hidden.add(s.id); continue; }
      const kids = list.some(x => x.parent === s.id), shut = this.folded.has(s.id), all = shelfTree(this.data.shelves, s.id);
      if (kids && shut) hidden.add(s.id);
      const row = place('shelf:' + s.id, s.name, live.filter(i => i.shelves.some(x => all.has(x))).length, dots(`${s.name} の変更`, () => this.editShelf(s)));
      row.style.paddingLeft = `${s.depth * 14}px`;
      row.prepend(kids ? h('button', { class: 'fold', 'aria-expanded': String(!shut), 'aria-label': `${s.name} の中の棚を${shut ? '開く' : '閉じる'}`, onclick: () => this.fold(s.id) }, shut ? '▸' : '▾') : h('span', { class: 'fold' }));
      out.push(row);
    }
    return out;
  }
  fold(id) {
    if (this.folded.has(id)) this.folded.delete(id); else this.folded.add(id);
    localStorage.setItem('figure-box-folded', JSON.stringify([...this.folded]));
    this.drawRail();
  }
  async newShelf(ids = [], parent = 0) {
    const up = this.data.shelves.find(s => s.id === parent);
    const name = await ask({ title: up ? `「${up.name}」の中の新しい棚` : '新しい棚', input: '棚の名前', ok: '作る' });
    if (!name) return;
    const r = await this.act('shelves/add', { name, parent });
    if (r && ids.length) await this.act('items/update', { ids, add_shelves: [r.id] }, `「${name}」に入れました。`);
  }
  editShelf(s) {
    const inside = shelfTree(this.data.shelves, s.id), box = h('dialog', { class: 'ask' });
    const name = h('input', { type: 'text', value: s.name, 'aria-label': '棚の名前' }), tags = h('input', { type: 'text', value: s.auto_tags.join('、'), list: 'all-tags', placeholder: '例: 家具、ゲーム用' });
    const parent = h('select', {}, h('option', { value: 0 }, '一番上'), shelfList(this.data.shelves).filter(x => !inside.has(x.id)).map(x => h('option', { value: x.id, selected: x.id === s.parent }, '　'.repeat(x.depth) + x.name)));
    const close = () => { box.close(); box.remove(); };
    const save = async e => { e.preventDefault(); const r = await this.act('shelves/change', { id: s.id, name: name.value, parent: Number(parent.value), auto_tags: splitTags(tags.value) }); if (r) close(); };
    box.append(h('form', { onsubmit: save }, h('h2', {}, `棚「${s.name}」`),
      h('label', { class: 'field' }, h('span', {}, '名前'), name),
      h('label', { class: 'field' }, h('span', {}, '置く場所'), parent),
      h('label', { class: 'field' }, h('span', {}, 'この棚に入れたら付けるタグ(「、」で区切る)'), tags),
      h('div', { class: 'row' }, h('button', { type: 'button', onclick: () => { close(); this.newShelf([], s.id); } }, '中に棚を作る'),
        h('button', { type: 'button', class: 'danger', onclick: async () => { close(); if (this.query.place === 'shelf:' + s.id) this.query.place = 'all'; await this.act('shelves/delete', { id: s.id }, '棚を消しました。中のモデルは残っています。'); } }, '棚を消す')),
      h('div', { class: 'row end' }, h('button', { type: 'button', onclick: close }, 'やめる'), h('button', { type: 'submit', class: 'primary' }, '保存'))));
    box.addEventListener('close', () => box.remove());
    document.body.append(box); box.showModal();
  }
  async editTag(t) {
    const name = await ask({ title: `タグ「${t}」`, text: 'もうあるタグの名前に変えると、1つにまとまります。', input: 'タグの名前', value: t, ok: '名前を変える', extra: { label: 'タグを消す', value: DELETE } });
    if (!name || name === t) return;
    this.query.tags = this.query.tags.filter(x => x !== t);
    if (name === DELETE) await this.act('tags/delete', { name: t }, 'タグを外しました。');
    else await this.act('tags/rename', { from: t, to: name });
  }
  async quit() {
    if (!await ask({ title: 'アプリを終了しますか', ok: '終了' })) return;
    await post('quit').catch(() => {});
    fill(document.body, h('p', { style: 'margin:20vh auto;text-align:center' }, '終了しました。この画面は閉じて大丈夫です。'));
  }

  // ---------- 絞り込み ----------

  drawFilters() {
    const el = $('filters'), q = this.query;
    $('narrow').setAttribute('aria-expanded', String(!el.hidden));
    if (el.hidden) return;
    const flip = (key, v) => this.search({ [key]: q[key].includes(v) ? q[key].filter(x => x !== v) : [...q[key], v] });
    const chip = (label, on, run) => h('button', { class: 'chip', 'aria-pressed': String(on), onclick: run }, label);
    const line = (label, ...kids) => h('div', { class: 'line' }, h('span', {}, label), h('div', { class: 'chips' }, kids));
    const exts = [...new Set(this.data.items.flatMap(i => [i.ext, ...i.alts.map(a => a.split('.').pop().toLowerCase())]))].sort();
    const used = new Set(this.data.items.map(i => i.license));
    const not = h('input', { type: 'text', list: 'all-tags', placeholder: '外すタグ', 'aria-label': '外すタグ', onchange: e => { const t = e.target.value.trim(); if (t) this.search({ notTags: [...new Set([...q.notTags, t])], tags: q.tags.filter(x => x !== t) }); } });
    fill(el,
      line('タグ', q.tags.length ? q.tags.map(t => h('span', { class: 'chip' }, t, h('button', { 'aria-label': `${t} を条件から外す`, onclick: () => flip('tags', t) }, '×'))) : h('span', { class: 'soft small' }, '左の列から選びます'),
        q.tags.length > 1 && [chip('全部付いている', q.tagMode === 'all', () => this.search({ tagMode: 'all' })), chip('どれか付いている', q.tagMode === 'any', () => this.search({ tagMode: 'any' }))],
        q.notTags.map(t => h('span', { class: 'chip not' }, t, h('button', { 'aria-label': `${t} の除外をやめる`, onclick: () => flip('notTags', t) }, '×'))), not),
      exts.length > 0 && line('形式', exts.map(x => chip(x.toUpperCase(), q.formats.includes(x), () => flip('formats', x)))),
      line('使い方', chip('商用で使える', q.use === 'commercial', () => this.search({ use: q.use === 'commercial' ? '' : 'commercial' })), chip('作者名の表示がいらない', q.use === 'nocredit', () => this.search({ use: q.use === 'nocredit' ? '' : 'nocredit' }))),
      line('ライセンス', this.data.licenses.filter(x => used.has(x.id)).map(x => chip(x.label, q.licenses.includes(x.id), () => flip('licenses', x.id)))),
      line('評価', [1, 2, 3, 4, 5].map(n => chip(`★${n}以上`, q.minRating === n, () => this.search({ minRating: q.minRating === n ? 0 : n })))),
      line('重さと動き', [[1e4, '1万面まで'], [1e5, '10万面まで'], [1e6, '100万面まで']].map(([n, t]) => chip(t, q.maxTriangles === n, () => this.search({ maxTriangles: q.maxTriangles === n ? 0 : n }))), chip('動きがある', q.animated, () => this.search({ animated: !q.animated }))));
  }

  async saveSearch() {
    const name = await ask({ title: 'この条件を保存', text: '左の列に置かれ、あとから登録したモデルも自動で入ります。', input: '条件の名前', ok: '保存' });
    if (name) this.act('searches/save', { name, query: this.query }, '条件を保存しました。');
  }
  reset() {
    this.query = { ...structuredClone(EMPTY), place: this.query.place };
    $('text').value = ''; $('scope').value = 'all';
    this.search({});
  }

  // ---------- 棚 ----------

  drawShelf() {
    const model = this.query.like && this.byId(this.query.like), found = this.filter(this.query);
    this.shown = model ? sortLike(found, model) : this.query.place === 'twins' && this.sort === 'new' ? sortTwins(found) : sortItems(found, this.sort);
    const shown = new Set(this.shown.map(i => i.id));
    for (const id of this.picked) if (!shown.has(id)) this.picked.delete(id);
    const narrowed = isFiltered(this.query);
    fill($('summary'), model ? `「${model.name}」と形が似ているもの ${this.shown.length - 1}件(近い順)` : `${this.shown.length.toLocaleString('ja-JP')}件`,
      narrowed && [h('button', { class: 'link', onclick: () => this.reset() }, '条件を消す'), !model && h('button', { class: 'link', onclick: () => this.saveSearch() }, 'この条件を保存')],
      this.query.place === 'trash' && this.shown.length > 0 && h('button', { class: 'link', onclick: () => this.purge(this.shown.map(i => i.id)) }, 'ごみ箱を空にする'));
    fill($('shelf'), this.shown.slice(0, this.limit).map(i => this.card(i)));
    fill($('more'), this.shown.length > this.limit && h('button', { onclick: () => { this.limit += PAGE; this.drawShelf(); } }, `続きを表示(残り${this.shown.length - this.limit}件)`));
    this.drawEmpty(narrowed);
    this.drawPicked();
  }

  drawEmpty(narrowed) {
    const el = $('empty');
    el.hidden = this.shown.length > 0;
    if (!el.hidden) {
      if (!this.data.items.length) {
        fill(el, h('h2', {}, '棚はまだ空です'), h('p', {}, 'ダウンロードしたモデルやZIP・RAR・7zなどを、この画面へドラッグしてください。元のファイルはそのまま残ります。'),
          h('button', { class: 'primary', onclick: () => this.importing.open() }, '取り込む'));
      } else fill(el, h('p', {}, narrowed ? '条件に合うモデルがありません。' : this.query.place === 'twins' ? '形がほぼ同じモデルはありません。' : 'ここには何もありません。'), narrowed && h('button', { onclick: () => this.reset() }, '条件を消す'));
    }
  }

  card(item) {
    const lic = this.data.licenses.find(x => x.id === item.license);
    const picture = item.thumb
      ? h('img', { src: `/thumb/${item.id}?v=${item.thumb}`, alt: '', loading: 'lazy', draggable: 'false' })
      : h('span', { class: 'blank' }, item.ext.toUpperCase(), h('small', {}, item.stats.failed ? '表示できません' : canPreview(item) ? '準備中' : '見本なし'));
    return h('div', { class: `card${this.picked.has(item.id) ? ' on' : ''}`, role: 'listitem', 'data-id': item.id },
      h('button', { class: 'open', onclick: e => { if (e.metaKey || e.ctrlKey || e.shiftKey) this.pick(item.id, e.shiftKey); else this.detail.open(item); } },
        h('span', { class: 'stand' }, picture),
        h('span', { class: 'label' }, h('span', { class: 'name', title: item.name }, item.name),
          h('span', { class: 'meta' }, h('span', {}, item.ext.toUpperCase()), item.stats.triangles > 0 && h('span', {}, count(item.stats.triangles) + '面'),
            item.stats.clips?.length > 0 && h('span', {}, '動き'), item.rating > 0 && h('span', {}, '★' + item.rating),
            item.license ? h('span', { title: lic?.label }, lic?.id === 'custom' ? '独自条件' : lic?.label.split('(')[0]) : h('span', { class: 'warn' }, 'ライセンス未確認')))),
      h('input', { class: 'pick', type: 'checkbox', checked: this.picked.has(item.id), 'aria-label': `${item.name} を選ぶ`, onclick: e => this.pick(item.id, e.shiftKey) }));
  }
  drawCard(id) {
    const old = $('shelf').querySelector(`[data-id="${CSS.escape(id)}"]`), item = this.byId(id);
    if (old && item) old.replaceWith(this.card(item));
  }

  pick(id, range) {
    const ids = this.shown.map(i => i.id);
    if (range && this.lastPick && ids.includes(this.lastPick)) {
      const [a, b] = [ids.indexOf(this.lastPick), ids.indexOf(id)].sort((x, y) => x - y);
      ids.slice(a, b + 1).forEach(x => this.picked.add(x));
    } else if (this.picked.has(id)) this.picked.delete(id);
    else this.picked.add(id);
    this.lastPick = id;
    this.refreshPicks();
  }
  refreshPicks() {
    for (const c of $('shelf').children) {
      const on = this.picked.has(c.dataset.id);
      c.classList.toggle('on', on);
      c.querySelector('.pick').checked = on;
    }
    this.drawPicked();
  }

  drawPicked() {
    const el = $('picked'), ids = [...this.picked];
    el.hidden = !ids.length;
    document.body.classList.toggle('picking', ids.length > 0);
    if (el.hidden) return;
    const update = (body, message) => this.act('items/update', { ids, ...body }, message);
    const clear = h('button', { onclick: () => { this.picked.clear(); this.refreshPicks(); } }, '選択をやめる');
    const items = this.data.items.filter(i => this.picked.has(i.id));
    if (this.query.place === 'trash') {
      fill(el, h('strong', {}, `${ids.length}件`), h('button', { onclick: () => this.trash(ids, false) }, '戻す'), h('button', { class: 'danger', onclick: () => this.purge(ids) }, '完全に消す'), clear);
      return;
    }
    const common = [...new Set(items.flatMap(i => i.tags))].sort();
    fill(el, h('strong', {}, `${ids.length}件`),
      h('button', { onclick: () => { this.shown.forEach(i => this.picked.add(i.id)); this.refreshPicks(); } }, '全部選ぶ'),
      h('input', { type: 'text', list: 'all-tags', placeholder: 'タグを足す', 'aria-label': '選んだものにタグを足す', style: 'width:130px',
        onkeydown: e => { if (isEnter(e) && e.target.value.trim()) update({ add_tags: splitTags(e.target.value) }, 'タグを付けました。'); } }),
      common.length > 0 && h('select', { 'aria-label': 'タグを外す', onchange: e => update({ remove_tags: [e.target.value] }, 'タグを外しました。') }, h('option', { value: '' }, 'タグを外す'), common.map(t => h('option', {}, t))),
      h('select', { 'aria-label': '棚に入れる', onchange: e => (e.target.value === 'new' ? this.newShelf(ids) : update({ add_shelves: [Number(e.target.value)] }, '棚に入れました。')) },
        h('option', { value: '' }, '棚に入れる'), shelfList(this.data.shelves).map(s => h('option', { value: s.id }, '　'.repeat(s.depth) + s.name)), h('option', { value: 'new' }, '新しい棚…')),
      this.query.place.startsWith('shelf:') && h('button', { onclick: () => update({ remove_shelves: [...shelfTree(this.data.shelves, Number(this.query.place.slice(6)))] }, '棚から出しました。') }, '棚から出す'),
      h('select', { 'aria-label': 'ライセンスを付ける', onchange: e => update({ set: { license: e.target.value } }, 'ライセンスを付けました。') }, h('option', { value: '', disabled: true, selected: true }, 'ライセンス'), this.data.licenses.filter(x => x.id).map(x => h('option', { value: x.id }, x.label))),
      h('button', { onclick: () => this.copy(creditText(items, this.data.licenses), '作者名の表記をコピーしました。') }, '作者名の表記をコピー'),
      ids.length >= 2 && ids.length <= 4 && items.every(canPreview) && h('button', { onclick: async () => { const { openCompare } = await import('./compare.js'); openCompare(this, items); } }, '並べて比べる'),
      h('button', { onclick: () => this.tagByName(items) }, 'タグの候補を付ける'),
      items.some(canPreview) && h('button', { onclick: () => this.output(items.filter(canPreview)) }, '別の形式で書き出す'),
      h('button', { onclick: () => this.carry(ids) }, '情報ごと持ち出す'),
      h('button', { onclick: () => this.trash(ids, true) }, 'ごみ箱へ'), clear);
  }

  async output(items) { const { openOutput } = await import('./output.js'); return openOutput(items); }

  /** 名前の英単語と、見本画像から分かるタグを、1件ずつに付ける。 */
  async tagByName(items) {
    const plan = items.map(i => ({ i, tags: [...new Set([...fromWords(i), ...fromSeen(i)])].filter(t => !i.tags.includes(t)).slice(0, 5) })).filter(x => x.tags.length);
    if (!plan.length) { toast('名前や見本画像から分かるタグは、見つかりませんでした。'); return; }
    if (!await ask({ title: `${plan.length}件にタグを付けますか`, text: plan.slice(0, 6).map(x => `${x.i.name}: ${x.tags.join('、')}`).join(' / ') + (plan.length > 6 ? ' ほか' : ''), ok: '付ける' })) return;
    try {
      for (const x of plan) await post('items/update', { ids: [x.i.id], add_tags: x.tags });
      toast('タグを付けました。');
    } catch (e) { toast(e.message); }
    await this.reload();
  }

  /** タグや棚ごと1つのファイルにまとめる。別のMacのフィギュアボックスへ入れるとき用。 */
  async carry(ids) {
    toast('持ち出すファイルを作っています…');
    try {
      const r = await post('items/pack', { ids });
      const a = h('a', { href: '/pack/' + r.file, download: '' });
      document.body.append(a); a.click(); a.remove();
      toast(`${r.count}件をまとめました。ダウンロードフォルダのファイルを、別のMacのフィギュアボックスへドラッグすると、タグや棚ごと入ります。`);
    } catch (e) { toast(e.message); }
  }

  async trash(ids, on) {
    this.picked.clear();
    const r = await this.act('items/trash', { ids, trashed: on });
    if (r) toast(on ? `${ids.length}件をごみ箱へ入れました。` : `${ids.length}件を戻しました。`, on && { label: '元に戻す', run: () => this.trash(ids, false) });
  }
  async purge(ids) {
    const items = ids.map(id => this.byId(id));
    const ok = await ask({ title: `${ids.length}件を完全に消しますか`, danger: true, ok: '完全に消す',
      text: `ライブラリの中のコピー(${bytes(items.reduce((a, i) => a + i.size, 0))})と、付けたタグやメモが消えます。元に戻せません。ダウンロードした元のファイルには触れません。` });
    if (!ok) return;
    this.picked.clear();
    await this.act('items/purge', { ids }, '消しました。');
  }

  async copy(text, message) {
    try { await navigator.clipboard.writeText(text); toast(message); } catch { toast('コピーできませんでした。'); }
  }

  key(e) {
    if (document.querySelector('dialog[open]')) return;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && !['checkbox', 'range'].includes(e.target.type);
    if (e.key === 'Escape' && this.detail.isOpen) { if (typing) e.target.blur(); else this.detail.close(); return; }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (this.detail.isOpen) {
      if (e.target.type === 'range') return;
      if (e.key === 'ArrowLeft') this.detail.move(-1);
      if (e.key === 'ArrowRight') this.detail.move(1);
      if (/^[0-5]$/.test(e.key)) this.detail.save({ rating: Number(e.key) });
      return;
    }
    if (e.key === '/') { e.preventDefault(); $('text').focus(); }
    if (e.key === 'Escape' && this.picked.size) { this.picked.clear(); this.refreshPicks(); }
  }
}

if (!globalThis.FIGURE_BOX_TEST) {
  const app = new App();
  app.init().catch(e => {
    fill($('empty'), h('h2', {}, '画面を準備できませんでした'), h('p', {}, e.message));
    $('empty').hidden = false;
  });
}
