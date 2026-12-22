// 登録したモデルの見本画像を、裏で1つずつ作る。
import { post, putThumb } from './api.js';
import { bytes, canPreview } from './formats.js';

const LIMIT = 200e6; // これより大きいものは、開いたときに作る
const TRYING = 'katachi-trying';

export class Thumbs {
  constructor({ onDone, onState, makeStage }) {
    Object.assign(this, { onDone, onState, makeStage, queue: [], busy: false, paused: false, tried: new Set() });
  }

  /** 前回、表示の途中で画面ごと止まったモデルがあれば、その番号を返す。 */
  static crashed() {
    const id = localStorage.getItem(TRYING);
    localStorage.removeItem(TRYING);
    return id;
  }

  sync(items) {
    const want = items.filter(i => !i.trashed_at && !i.thumb && !i.stats.failed && canPreview(i) && i.size <= LIMIT && !this.tried.has(i.id));
    this.queue = want;
    this.run();
  }

  async run() {
    if (this.busy) return;
    this.busy = true;
    let stage, made = 0;
    try {
      while (this.queue.length && !this.paused) {
        const item = this.queue.shift();
        this.tried.add(item.id);
        this.onState(`見本画像を作っています(残り ${this.queue.length + 1})`);
        localStorage.setItem(TRYING, item.id);
        try {
          stage ??= this.makeStage();
          const stats = await stage.show(item);
          const thumb = await saveThumb(stage, item);
          await post('items/stats', { id: item.id, stats });
          this.onDone(item.id, { stats, thumb });
          made++;
        } catch (e) {
          const stats = { failed: String(e?.message ?? e).slice(0, 200) };
          await post('items/stats', { id: item.id, stats }).catch(() => {});
          this.onDone(item.id, { stats });
        }
        localStorage.removeItem(TRYING);
        stage?.clear();
      }
    } finally {
      stage?.dispose();
      this.busy = false;
      this.onState('');
    }
    return made;
  }

  pause() { this.paused = true; }
  resume() { this.paused = false; this.run(); }
}

export async function saveThumb(stage, item) {
  const blob = await stage.toBlob(512);
  if (!blob) throw new Error('見本画像を作れませんでした。');
  return (await putThumb(item.id, blob)).thumb;
}
export const tooBig = item => item.size > LIMIT ? `大きいモデル(${bytes(item.size)})なので、見本画像は開いたときに作ります。` : '';
