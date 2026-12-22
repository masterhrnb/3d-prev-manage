// 描いた絵を画像ファイルにする。

let table;
function crc(parts) {
  table ??= Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ n >>> 1 : n >>> 1; return n; });
  let c = 0xffffffff;
  for (const p of parts) for (const b of p) c = table[(c ^ b) & 255] ^ c >>> 8;
  return (c ^ 0xffffffff) >>> 0;
}

/** ブラウザーの画像作りに頼らずに、PNGを組み立てる。 image は { width, height, data(RGBA) }。 */
export async function png({ width, height, data }) {
  const raw = new Uint8Array((width * 4 + 1) * height);
  for (let y = 0; y < height; y++) {
    // 上の行との差で書くと、よく縮む。
    const row = y * (width * 4 + 1) + 1, from = y * width * 4;
    raw[row - 1] = 2;
    for (let i = 0; i < width * 4; i++) raw[row + i] = data[from + i] - (y ? data[from + i - width * 4] : 0);
  }
  const body = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream('deflate'))).arrayBuffer());
  const word = n => new Uint8Array([n >>> 24, n >>> 16, n >>> 8, n]);
  const chunk = (name, bytes) => { const kind = new TextEncoder().encode(name); return [word(bytes.length), kind, bytes, word(crc([kind, bytes]))]; };
  return new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]), ...chunk('IHDR', new Uint8Array([...word(width), ...word(height), 8, 6, 0, 0, 0])), ...chunk('IDAT', body), ...chunk('IEND', new Uint8Array())], { type: 'image/png' });
}

/** 画像ファイルにする。ブラウザーに任せられないとき(Safariで失敗することがある)は、自分で組み立てる。 */
export async function encode(image, kind = 'image/webp') {
  try {
    const c = document.createElement('canvas');
    c.width = image.width; c.height = image.height;
    c.getContext('2d').putImageData(new ImageData(image.data, image.width, image.height), 0, 0);
    const blob = await new Promise(r => { c.toBlob(r, kind, 0.88); });
    if (blob) return blob;
  } catch { /* 下で組み立てる */ }
  return png(image);
}
