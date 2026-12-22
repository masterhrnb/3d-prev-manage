/** 要素を作る。文字は必ずテキストとして入れるので、名前やタグに何が書かれていても動かない。 */
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k === 'checked' || k === 'disabled' || k === 'selected') el[k] = Boolean(v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, kids);
  return el;
}
function add(el, kids) {
  for (const k of kids.flat(Infinity)) if (k !== undefined && k !== null && k !== false) el.append(k);
}
export function fill(el, ...kids) { el.replaceChildren(); add(el, kids); return el; }
/** 変換を決めるEnterではなく、入力を決めるEnterか。 */
export const isEnter = e => e.key === 'Enter' && !e.isComposing && e.keyCode !== 229;

export const $ = id => document.getElementById(id);

let timer;
export function toast(text, action) {
  const el = $('toast');
  fill(el, h('span', {}, text), action && h('button', { class: 'link', onclick: () => { el.hidden = true; action.run(); } }, action.label));
  el.hidden = false;
  // 開いている小窓の上にも見えるように、最前面へ出す。
  if (el.showPopover) { el.popover = 'manual'; el.hidePopover(); el.showPopover(); }
  clearTimeout(timer);
  timer = setTimeout(() => { el.hidden = true; }, action ? 9000 : 5000);
}

/** 確認や入力の小窓。決めたら値、やめたら null、extra のボタンなら extra.value を返す。 */
export function ask({ title, text, input, value = '', ok = 'OK', danger = false, extra }) {
  return new Promise(resolve => {
    const field = input && h('input', { type: 'text', value, 'aria-label': input, placeholder: input });
    const box = h('dialog', { class: 'ask' },
      h('form', { method: 'dialog', onsubmit: e => { e.preventDefault(); done(field ? field.value.trim() : true); } },
        h('h2', {}, title), text && h('p', {}, text), field,
        h('div', { class: 'row end' },
          extra && h('button', { type: 'button', class: 'danger', style: 'margin-right:auto', onclick: () => done(extra.value) }, extra.label),
          h('button', { type: 'button', onclick: () => done(null) }, 'やめる'),
          h('button', { type: 'submit', class: danger ? 'danger' : 'primary' }, ok))));
    const done = v => { box.close(); box.remove(); resolve(v === '' ? null : v); };
    box.addEventListener('cancel', e => { e.preventDefault(); done(null); });
    document.body.append(box);
    box.showModal();
    field?.select();
  });
}
