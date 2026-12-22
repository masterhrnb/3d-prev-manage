// 登録したモデルの見本画像を、裏で1つずつ作る。
import { look, post, putThumb } from './api.js';
import { bytes, canPreview } from './formats.js';

const WAIT = 180e3; // これより長くかかるものは、いったん飛ばして次へ進む
const LIMIT = 200e6; // これより大きいものは、開いたときに作る
const TRYING = 'figure-box-trying';

export class Thumbs {
  constructor({ onDone, onState, makeStage, paint = flat }) {
    Object.assign(this, { onDone, onState, makeStage, paint, items: [], looks: false, queue: [], busy: false, paused: false, tried: new Set(), looked: new Set() });
  }

  version = '';

  /** 前回、表示の途中で画面ごと止まったモデルがあれば、その番号を返す。 */
  static crashed() {
    const id = localStorage.getItem(TRYING);
    localStorage.removeItem(TRYING);
    return id;
  }

  /** 普通に画面を閉じたときは、途中で止まった扱いにしない。 */
  static leave() { localStorage.removeItem(TRYING); }

  sync(items) {
    this.items = items;
    const want = items.filter(i => !i.trashed_at && (!i.thumb || i.stats.triangles > 0 && i.stats.shape === undefined) && (!i.stats.failed || i.stats.tried !== this.version) && canPreview(i) && i.size <= LIMIT && !this.tried.has(i.id));
    this.queue = want;
    this.run();
  }

  async run() {
    if (this.busy) return;
    this.busy = true;
    let stage, made = 0, note = '';
    try {
      while (this.queue.length && !this.paused) {
        const item = this.queue.shift();
        this.tried.add(item.id);
        this.onState(`見本画像と形の特徴を調べています(残り ${this.queue.length + 1})`);
        localStorage.setItem(TRYING, item.id);
        try {
          stage ??= this.makeStage();
          let clock;
          const late = new Promise((_, no) => { clock = setTimeout(() => no(Object.assign(new Error('時間がかかりすぎたので、見本画像を作るのをやめました。'), { late: true })), WAIT); });
          const stats = await Promise.race([stage.show(item), late]).finally(() => clearTimeout(clock));
          // 前の版で登録したものは、形の特徴だけを調べて、見本画像はそのまま残す。
          const change = { stats: { ...stats, shape: stats.shape ?? null, seen: item.stats.seen } };
          if (!item.thumb) change.thumb = await saveThumb(stage, item);
          await post('items/stats', { id: item.id, stats: change.stats });
          this.onDone(item.id, change);
          made++;
        } catch (e) {
          if (e?.no3d) { note = e.message; this.queue = []; break; } // モデルのせいではないので、失敗の印は付けない
          if (e?.late) { stage?.dispose(); stage = null; }
          const stats = item.thumb ? { ...item.stats, shape: null } : { failed: String(e?.message ?? e).slice(0, 200), tried: this.version }; // 新しい版になったら、もう一度だけ試す
          await post('items/stats', { id: item.id, stats }).catch(() => {});
          this.onDone(item.id, { stats });
        }
        localStorage.removeItem(TRYING);
        stage?.clear();
      }
      if (!note) await this.lookAll();
    } finally {
      stage?.dispose();
      this.busy = false;
      localStorage.removeItem(TRYING);
      this.onState(note);
    }
    return made;
  }

  /** 見本画像に何が写っているかを、このMacの画像認識に聞いておく。タグの候補に使う。 */
  async lookAll() {
    const want = () => this.items.filter(i => !i.trashed_at && i.thumb && i.stats.seen === undefined && !this.looked.has(i.id));
    for (let list = want(); this.looks && !this.paused && !this.queue.length && list.length; list = want()) {
      const item = list[0];
      this.looked.add(item.id);
      this.onState(`何のモデルかを、このMacの中で調べています(残り ${list.length})`);
      try {
        const { labels } = await look(await this.paint(`/thumb/${item.id}?v=${item.thumb}`));
        if (!labels) { this.looks = false; break; }
        const stats = { ...item.stats, seen: labels };
        await post('items/stats', { id: item.id, stats });
        this.onDone(item.id, { stats });
      } catch { /* 候補が減るだけなので、先へ進む */ }
    }
  }

  pause() { this.paused = true; }
  resume() { this.paused = false; this.run(); }
}

/** 透き通った見本画像を、明るい板の上に置いた写真にする。 */
async function flat(url) {
  const image = new Image(), c = document.createElement('canvas');
  image.src = url;
  await image.decode();
  c.width = c.height = 512;
  const g = c.getContext('2d'), k = 512 / Math.max(image.naturalWidth, image.naturalHeight);
  g.fillStyle = '#f2efe8';
  g.fillRect(0, 0, 512, 512);
  g.drawImage(image, (512 - image.naturalWidth * k) / 2, (512 - image.naturalHeight * k) / 2, image.naturalWidth * k, image.naturalHeight * k);
  return new Promise((ok, no) => { c.toBlob(b => (b ? ok(b) : no(new Error())), 'image/jpeg', 0.9); });
}

export async function saveThumb(stage, item) {
  const blob = await stage.toBlob(512);
  if (!blob) throw new Error('見本画像を作れませんでした。');
  return (await putThumb(item.id, blob)).thumb;
}
export const tooBig = item => item.size > LIMIT ? `大きいモデル(${bytes(item.size)})なので、見本画像は開いたときに作ります。` : '';
