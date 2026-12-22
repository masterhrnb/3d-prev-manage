# 同梱している他の人のソフト

どれも無料で再配布が認められています。中身は変えていません。写し直すときは `scripts/vendor.mjs` を使います。

| 名前 | 使い道 | ライセンス | 場所 |
|---|---|---|---|
| [three.js](https://github.com/mrdoob/three.js) 0.188.0 | 3Dの表示、各形式の読み込みと書き出し | MIT(`three/LICENSE`) | `three/` |
| [occt-import-js](https://github.com/kovacsv/occt-import-js) 0.0.23(中に [Open CASCADE](https://dev.opencascade.org/)) | STEP・IGES・BREP・FCStdの読み込み | LGPL-2.1(`occt/license.*.txt`) | `occt/` |
| [rhino3dm](https://github.com/mcneel/rhino3dm) 9.2.0 | 3DMの読み込み | MIT(`rhino/LICENSE`) | `rhino/` |
| [web-ifc](https://github.com/ThatOpen/engine_web-ifc) 0.0.81 | IFC(建物)の読み込み | MPL-2.0(`ifc/LICENSE.md`) | `ifc/` |
| [assimpjs](https://github.com/kovacsv/assimpjs) 0.0.10(中に [Assimp](https://github.com/assimp/assimp)) | LWO・X・MS3D・DXFなどの読み込み | MIT と BSD-3-Clause(`assimp/license.*.txt`) | `assimp/` |
| [fzstd](https://github.com/101arrowz/fzstd) 0.1.1 | 圧縮されたBLENDの展開 | MIT(`fzstd/LICENSE`) | `fzstd/` |
| [fflate](https://github.com/101arrowz/fflate) | 3MF・USDZなどの展開、書き出しのZIP | MIT | `three/jsm/libs/fflate.module.js` |
| [meshoptimizer](https://github.com/zeux/meshoptimizer) | 圧縮された形の読み込み、面を減らす計算 | MIT | `three/jsm/libs/meshopt_*.module.js` |
| [Chevrotain](https://github.com/Chevrotain/chevrotain) 9.0.1 | WRLの文字の読み取り | Apache-2.0(`LICENSE-Apache-2.0.txt`) | `three/jsm/libs/chevrotain.module.min.js` |
| [KTX-Parse](https://github.com/donmccurdy/KTX-Parse) | 圧縮画像の読み込み | MIT | `three/jsm/libs/ktx-parse.module.js` |
| [zstddec](https://github.com/donmccurdy/zstddec-wasm) | 圧縮画像の展開 | MIT と BSD-3-Clause | `three/jsm/libs/zstddec.module.js` |
| [UTIF.js](https://github.com/photopea/UTIF.js) | TIFF画像の読み込み | MIT | `three/jsm/libs/utif.module.js` |
| [Draco](https://github.com/google/draco) | 圧縮された形の読み込み | Apache-2.0(`LICENSE-Apache-2.0.txt`) | `three/jsm/libs/draco/` |
| [Basis Universal](https://github.com/BinomialLLC/basis_universal) | 圧縮画像の読み込み | Apache-2.0(`LICENSE-Apache-2.0.txt`) | `three/jsm/libs/basis/` |

LGPL(GNU Lesser General Public License)とMPL(Mozilla Public License)の部品は、別のファイルのまま読み込んでいるので、それぞれ新しい版に差し替えられます。元のソースは上のリンク先にあります。
