// 取り込みの小窓。ドラッグ、場所の指定、Poly Haven の3通り。
import { $, fill, h, isEnter, toast } from './dom.js';
import { get, post, upload } from './api.js';
import { bytes, worthSending } from './formats.js';
import { splitTags } from './detail.js';
import { fromSeen, fromWords } from './suggest.js';

/** 落とされたものを [{path, file}] にする。フォルダは中まで見る。 */
export async function readDrop(transfer) {
  const entries = [...transfer.items].map(i => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) return [...transfer.files].map(file => ({ path: file.name, file }));
  const out = [];
  const walk = async (entry, prefix) => {
    const path = prefix + entry.name;
    if (entry.isFile) {
      if (worthSending(path)) out.push({ path, file: await new Promise((ok, no) => entry.file(ok, no)) });
    } else {
      const reader = entry.createReader();
      // 1回で全部は返らないので、空になるまで読む。
      for (;;) {
        const part = await new Promise((ok, no) => reader.readEntries(ok, no));
        if (!part.length) break;
        for (const e of part) await walk(e, path + '/');
      }
    }
  };
  for (const e of entries) await walk(e, '');
  return out;
}

export class Importing {
  constructor(app) { this.app = app; }

  open() {
    this.box?.remove();
    this.content = h('div', { class: 'stack' });
    this.box = h('dialog', {}, this.content);
    this.box.addEventListener('close', () => { this.box.remove(); post('import/forget').catch(() => {}); });
    document.body.append(this.box);
    this.start();
    this.box.showModal();
  }
  close() { this.box?.close(); }
  footer(...buttons) { return h('div', { class: 'row end' }, buttons); }

  start() {
    const files = multiple => {
      const input = h('input', { type: 'file', multiple: true, ...(multiple === 'folder' ? { webkitdirectory: true } : {}) });
      input.addEventListener('change', () => {
        const list = [...input.files].map(file => ({ path: file.webkitRelativePath || file.name, file })).filter(x => worthSending(x.path));
        this.send(list);
      });
      input.click();
    };
    const path = h('input', { type: 'text', placeholder: '~/Downloads', 'aria-label': '場所' });
    const look = p => this.plan(p || path.value || '~/Downloads');
    const pick = async kind => {
      try {
        const r = await post('import/pick', { kind });
        if (r.error) toast(r.error); else if (r.path) look(r.path);
      } catch (e) { toast(e.message); }
    };
    fill(this.content,
      h('h2', {}, '3Dモデルを取り込む'),
      h('p', { class: 'soft' }, '元のファイルはそのまま残り、コピーがライブラリに入ります。'),
      h('div', { class: 'ways' },
        h('div', { class: 'way' }, h('h3', {}, 'Macの中の場所から'),
          h('p', { class: 'small soft' }, '中を調べて一覧にするので、選んで取り込めます。ダウンロード元のアドレスも読み取ります。'),
          this.app.data.mac && h('div', { class: 'row' }, h('button', { class: 'primary', onclick: () => pick('folder') }, 'フォルダを選ぶ'), h('button', { onclick: () => pick('file') }, 'ファイルを選ぶ')),
          h('div', { class: 'row' }, path, h('button', { onclick: () => look() }, '調べる'))),
        h('div', { class: 'way' }, h('h3', {}, 'ブラウザーから送る'),
          h('p', { class: 'small soft' }, '画面へドラッグしても同じです。ZIP・RAR・7z・LZH・unitypackageは、分割やパスワード付きでもそのままで大丈夫です。分割は全部まとめて送ってください。'),
          h('div', { class: 'row' }, h('button', { onclick: () => files() }, 'ファイル'), h('button', { onclick: () => files('folder') }, 'フォルダ')))),
      h('div', { class: 'way' }, h('h3', {}, 'Poly Haven から探す'),
        h('p', { class: 'small soft' }, '商用でも使え、作者名の表示もいらない(CC0)モデルの配布サイトです。'),
        h('div', { class: 'row' }, h('button', { onclick: () => this.polyhaven() }, 'Poly Haven を探す'))),
      this.footer(h('button', { onclick: () => this.close() }, '閉じる')));
  }

  busy(text) { fill(this.content, h('h2', {}, text), h('progress', {})); }

  async plan(path, mode = 'auto') {
    this.busy('中を調べています…');
    let r;
    try { r = await post('import/plan', { path, mode }); } catch (e) { this.fail(e); return; }
    this.choose(r, { path });
  }

  /** 見つかったものの一覧。again は、パスワードを入れ直すときの { 番号: 理由 }。 */
  choose(r, { path, again, before } = {}) {
    const rows = r.units.map((u, i) => ({ u, i })).filter(({ i }) => !again || i in again);
    const picks = new Map(rows.map(({ u, i }) => [i, !u.problem]));
    const words = new Map();
    const go = h('button', { class: 'primary', onclick: () => this.commit(r, rows.filter(({ i }) => picks.get(i)).map(({ i }) => i), Object.fromEntries(words), { path, before }) }, again ? 'もう一度開く' : '取り込む');
    const sum = h('span', { class: 'soft' });
    const recount = () => {
      const on = rows.filter(({ i }) => picks.get(i));
      sum.textContent = `${on.length}件を選択(${bytes(on.reduce((a, { u }) => a + u.bytes, 0))})`;
      go.disabled = !on.length || on.some(({ u, i }) => (u.locked || again) && !words.get(i));
    };
    const boxes = rows.map(({ u, i }) => h('input', { type: 'checkbox', checked: picks.get(i), disabled: Boolean(u.problem), onchange: e => { picks.set(i, e.target.checked); recount(); } }));
    const all = on => { rows.forEach(({ u, i }, n) => { picks.set(i, on && !u.problem); boxes[n].checked = picks.get(i); }); recount(); };
    const kinds = { folder: 'フォルダ', file: 'ファイル' }, own = 'フィギュアボックスから持ち出したもの(タグや棚も戻す)';
    const packs = { zip: 'ZIP', rar: 'RAR', '7z': '7z', lzh: 'LZH', tar: 'TAR', unity: 'unitypackage' };
    const about = u => [u.kind === 'bundle' ? own : packs[u.pack] ?? kinds[u.kind], u.parts > 1 && `${u.parts}つに分割`, u.models > 1 && `${u.models}モデル`, u.formats.join('・').toUpperCase(),
      u.unknown && '中身は開くまで分かりません', bytes(u.bytes)].filter(Boolean).join(' / ');
    const password = (u, i) => {
      // ブラウザーに保存を勧められないよう、パスワード欄ではなく、伏せ字の普通の欄にする。
      const box = h('input', { type: 'text', class: 'secret', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', placeholder: 'パスワード', 'aria-label': `${u.title} のパスワード`,
        oninput: e => { words.set(i, e.target.value); recount(); }, onkeydown: e => { if (isEnter(e) && !go.disabled) go.click(); } });
      const show = h('button', { type: 'button', 'aria-pressed': 'false', onclick: () => { const on = box.classList.toggle('secret'); show.setAttribute('aria-pressed', String(!on)); } }, '見せる');
      return h('div', { class: 'row unlock' }, box, show);
    };
    recount();
    fill(this.content,
      h('h2', {}, again ? 'パスワードを確認してください' : rows.length ? '取り込むものを選んでください' : '3Dモデルが見つかりませんでした'),
      again ? h('p', { class: 'small soft' }, 'パスワードはどこにも保存しません。配布ページに書かれていることが多いです。') : h('p', { class: 'small soft' }, r.path),
      rows.length > 0 && [
        !again && h('div', { class: 'row' }, h('button', { onclick: () => all(true) }, 'すべて選ぶ'), h('button', { onclick: () => all(false) }, 'すべて外す'), sum),
        h('ul', { class: 'list' }, rows.map(({ u, i }, n) => h('li', {}, h('label', {}, boxes[n], h('span', { class: 'grow' }, u.title,
          (again?.[i] || u.problem) && h('span', { class: 'small warn' }, h('br'), again?.[i] || u.problem)),
        h('span', { class: 'small soft' }, about(u))), (u.locked || again) && !u.problem && password(u, i))))],
      !again && rows.some(({ u }) => u.locked) && h('p', { class: 'small soft' }, 'パスワードはどこにも保存しません。分からないものは、チェックを外すと飛ばせます。'),
      path && !again && h('p', { class: 'small soft' }, '分け方が違うときは、選び直せます。 ',
        h('button', { class: 'link', onclick: () => this.plan(path, 'single') }, '全体を1つのまとまりにする'),
        h('button', { class: 'link', onclick: () => this.plan(path, 'collection') }, '中身を別々にする')),
      this.footer(h('button', { onclick: () => { post('import/forget').catch(() => {}); if (before?.length) this.done(before); else this.start(); } }, again ? '開かずに進む' : '戻る'), go));
    this.content.querySelector('.unlock input')?.focus();
  }

  async commit(r, pick, passwords, { path, before = [] } = {}) {
    this.busy(`${pick.length}件を取り込んでいます…`);
    try {
      const { results } = await post('import/commit', { plan: r.plan, pick, passwords });
      const ask = results.filter(x => ['locked', 'wrong'].includes(x.code));
      const rest = [...before.filter(x => !pick.includes(x.index)), ...results];
      if (ask.length) {
        await this.app.reload();
        this.choose(r, { path, before: rest, again: Object.fromEntries(ask.map(x => [x.index, x.error])) });
      } else this.done(rest);
    } catch (e) { this.fail(e); }
  }

  async send(list) {
    if (!list.length) { toast('取り込める種類のファイルがありませんでした。'); return; }
    if (!this.box?.open) this.open();
    this.busy('送っています…');
    const bar = this.content.querySelector('progress');
    try {
      const { session } = await post('import/begin');
      bar.max = list.length;
      for (const [i, x] of list.entries()) { await upload(session, x.path, x.file); bar.value = i + 1; }
      this.busy('取り込んでいます…');
      const r = await post('import/finish', { session });
      if (r.plan) this.choose(r); else this.done(r.results);
    } catch (e) { this.fail(e); }
  }

  fail(e) {
    fill(this.content, h('h2', {}, '取り込めませんでした'), h('p', {}, e.message), this.footer(h('button', { onclick: () => this.start() }, '戻る'), h('button', { onclick: () => this.close() }, '閉じる')));
  }

  async done(results) {
    await this.app.reload();
    const added = results.flatMap(r => r.added), same = results.flatMap(r => r.same), bad = results.filter(r => r.error);
    const items = added.map(a => this.app.byId(a.id)).filter(Boolean);
    const lacking = items.filter(i => !i.license).length;
    const v = { tags: '', license: '', author: '', source_url: '' };
    const field = (key, label, type = 'text') => h('label', { class: 'field' }, h('span', {}, label), h('input', { type, list: key === 'tags' && 'all-tags', oninput: e => { v[key] = e.target.value; } }));
    const save = async () => {
      const set = Object.fromEntries(['license', 'author', 'source_url'].filter(k => v[k].trim()).map(k => [k, v[k].trim()]));
      const tags = splitTags(v.tags);
      try {
        if (tags.length || Object.keys(set).length) { await post('items/update', { ids: added.map(a => a.id), set, add_tags: tags }); await this.app.reload(); }
        this.close();
      } catch (e) { toast(e.message); }
    };
    fill(this.content,
      h('h2', {}, added.length ? `${added.length}件を取り込みました` : '新しく取り込んだものはありません'),
      same.length > 0 && h('p', { class: 'small' }, `${same.length}件は同じ中身がもうあるため、登録しませんでした: ${same.slice(0, 5).map(s => s.existing + (s.trashed ? '(ごみ箱の中)' : '')).join('、')}${same.length > 5 ? ' ほか' : ''}`),
      bad.length > 0 && h('ul', { class: 'list' }, bad.map(b => h('li', {}, h('strong', {}, b.title), h('br'), b.error))),
      added.length > 0 && [
        h('h3', {}, '今回の分にまとめて付ける'),
        lacking > 0 && h('p', { class: 'notice' }, `${lacking}件はライセンスを読み取れませんでした。配布ページを見て選んでおくと、あとで困りません。`),
        field('tags', 'タグ(「、」で区切る)'),
        items.some(i => fromWords(i).length || fromSeen(i).length) && h('div', { class: 'row' }, h('button', { type: 'button', onclick: async e => { e.target.disabled = true; await this.app.tagByName(items); } }, 'タグの候補を付ける')),
        h('label', { class: 'field' }, h('span', {}, 'ライセンス'), h('select', { onchange: e => { v.license = e.target.value; } }, h('option', { value: '' }, '変えない'), this.app.data.licenses.filter(x => x.id).map(x => h('option', { value: x.id }, x.label)))),
        field('author', '作者(空なら変えない)'), field('source_url', '入手元のアドレス(空なら変えない)', 'url')],
      this.footer(h('button', { onclick: () => this.start() }, '続けて取り込む'), h('button', { class: 'primary', onclick: save }, added.length ? '保存して閉じる' : '閉じる')));
  }

  // ---------- Poly Haven ----------

  polyhaven() {
    if (this.app.data.settings.polyhaven !== 'on') {
      fill(this.content, h('h2', {}, 'Poly Haven につなぎますか'),
        h('p', {}, 'Poly Haven が公開している仕組み(API)を使って、検索とダウンロードをします。使うと、Poly Haven の利用規約に同意したことになります。'),
        h('p', {}, h('a', { href: 'https://github.com/Poly-Haven/Public-API/blob/master/ToS.md', target: '_blank', rel: 'noopener noreferrer' }, '利用規約を読む(英語)')),
        h('p', { class: 'small soft' }, '送るのは検索やダウンロードの要求と、このアプリの名前だけです。'),
        this.footer(h('button', { onclick: () => this.start() }, '戻る'),
          h('button', { class: 'primary', onclick: async () => {
            try { await post('polyhaven/enable', { on: true }); await this.app.reload(); this.polyhaven(); } catch (e) { toast(e.message); }
          } }, '同意して使う')));
      return;
    }
    const q = h('input', { type: 'search', placeholder: '英語で探す(chair、lamp など)', 'aria-label': 'Poly Havenで探す言葉' });
    const out = h('div', { class: 'found' }), note = h('p', { class: 'small soft' });
    const run = async () => {
      note.textContent = '探しています…';
      try {
        const r = await get('polyhaven/search?q=' + encodeURIComponent(q.value));
        note.textContent = r.total ? `${r.total}件${r.total > r.assets.length ? `(人気順に${r.assets.length}件を表示)` : ''}` : '見つかりませんでした。';
        fill(out, r.assets.map(a => h('button', { onclick: () => this.pickSize(a) }, a.thumb && h('img', { src: a.thumb, alt: '', loading: 'lazy' }), a.name)));
      } catch (e) { note.textContent = e.message; }
    };
    fill(this.content, h('h2', {}, 'Poly Haven から探す'),
      h('form', { class: 'row', onsubmit: e => { e.preventDefault(); run(); } }, q, h('button', { type: 'submit', class: 'primary' }, '探す')),
      note, out,
      h('p', { class: 'small soft' }, '素材の提供: ', h('a', { href: 'https://polyhaven.com', target: '_blank', rel: 'noopener noreferrer' }, 'Poly Haven'), '(CC0)。このアプリはPoly Havenの公式アプリではありません。'),
      this.footer(h('button', { onclick: () => this.start() }, '戻る')));
  }

  async pickSize(asset) {
    this.busy('大きさを調べています…');
    try {
      const list = await get('polyhaven/options?id=' + encodeURIComponent(asset.id));
      fill(this.content, h('h2', {}, asset.name), h('p', { class: 'soft' }, `作者: ${asset.authors.join('、') || '不明'} / CC0`),
        h('p', {}, '画像の細かさを選ぶと、ダウンロードして取り込みます。'),
        h('div', { class: 'row' }, list.map(o => h('button', { onclick: async () => {
          this.busy(`${asset.name} をダウンロードしています…`);
          try { this.done((await post('polyhaven/import', { id: asset.id, res: o.res })).results); } catch (e) { this.fail(e); }
        } }, `${o.res}(${bytes(o.bytes)})`)), !list.length && 'この素材には、取り込める形式がありません。'),
        this.footer(h('button', { onclick: () => this.polyhaven() }, '戻る')));
    } catch (e) { this.fail(e); }
  }
}

export function watchDrops(app) {
  let depth = 0;
  const show = on => { $('drop').hidden = !on; };
  const isFiles = e => [...(e.dataTransfer?.types ?? [])].includes('Files');
  addEventListener('dragenter', e => { if (isFiles(e)) { depth++; show(true); } });
  addEventListener('dragleave', e => { if (isFiles(e) && --depth <= 0) { depth = 0; show(false); } });
  addEventListener('dragover', e => { if (isFiles(e)) e.preventDefault(); });
  addEventListener('drop', async e => {
    if (!isFiles(e)) return;
    e.preventDefault(); depth = 0; show(false);
    try { app.importing.send(await readDrop(e.dataTransfer)); } catch (err) { toast('落とされたものを読めませんでした。' + (err?.message ?? '')); }
  });
}
