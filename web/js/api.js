export class ApiError extends Error {}

async function call(method, url, body, type) {
  let r;
  try {
    r = await fetch(url, { method, body, headers: { 'X-Figure-Box': '1', ...(type ? { 'Content-Type': type } : {}) } });
  } catch {
    throw new ApiError('アプリ本体につながりません。ターミナルの画面が閉じていないか確認してください。');
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(data.error ?? `エラーが起きました(${r.status})。`);
  return data;
}
export const get = path => call('GET', '/api/' + path);
export const post = (path, body = {}) => call('POST', '/api/' + path, JSON.stringify(body), 'application/json');
export const putThumb = (id, blob) => call('PUT', '/api/thumb/' + id, blob);
export const look = blob => call('PUT', '/api/look', blob);
export const upload = (session, path, file) => call('PUT', `/api/upload/${session}?path=${encodeURIComponent(path)}`, file);
