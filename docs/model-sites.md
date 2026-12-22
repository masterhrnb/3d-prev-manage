# 無料モデルの配布サイトと、アプリからのダウンロード

2026年12月22日に、各サイトの公開資料で調べました。条件は変わることがあるので、使う前に配布ページを見てください。

| サイト | アプリからの取得 | この版での扱い | 出典 |
|---|---|---|---|
| Poly Haven | 公式の仕組みがあり、ログインも鍵も不要。商用も可。アプリの名前を名乗り、素材がPoly Havenのものだと表示する | **対応。** アプリの中で検索とダウンロードができる | [説明](https://polyhaven.com/our-api)、[利用規約](https://github.com/Poly-Haven/Public-API/blob/master/ToS.md) |
| Sketchfab | 公式の仕組みはあるが、使う人がSketchfabのアカウントでログインする必要がある | 未対応。ブラウザーで落としたZIPなどを取り込む。作者とライセンスは自動で読む | [条件](https://sketchfab.com/developers/download-api/guidelines)、[規約](https://sketchfab.com/developers/terms) |
| Kenney | 案内ページに、アプリ用の仕組みの記載はない。素材はCC0で商用も可 | 未対応。ZIPを取り込む。ライセンスは自動で読む | [案内](https://kenney.nl/support) |
| Thingiverse | 公式の資料までは確かめられていない | 未対応。ZIPを取り込む | — |

Poly Haven の素材はすべてCC0(Creative Commons Zero、権利を主張しないという宣言)です。[出典](https://polyhaven.com/license)

ログインが必要なサイトに対応するには、アカウントと鍵をアプリに持たせることになります。それより、落としたファイルを取り込みやすくすることを優先しました。

## ライセンスの早見表

よく使われるCC(Creative Commons)の条件です。

| 表記 | 商用利用 | 作者名の表示 | 改変 |
|---|---|---|---|
| CC0 | できる | いらない | できる |
| CC BY | できる | 必要 | できる |
| CC BY-SA | できる | 必要 | できる(同じ条件で公開) |
| CC BY-ND | できる | 必要 | 改変したものは配れない |
| CC BY-NC | できない | 必要 | できる |
| CC BY-NC-SA | できない | 必要 | できる(同じ条件で公開) |
| CC BY-NC-ND | できない | 必要 | 改変したものは配れない |

サイト独自の条件もあります。ゲームなどに使うときは、必ず配布ページで確かめてください。

## 形式の名前

| 略 | 元の英語 | 特徴 |
|---|---|---|
| glTF / GLB | GL Transmission Format / その1ファイル版(Binary) | 画像や動きもまとまる。迷ったらGLB |
| FBX | Filmbox | ゲームや映像でよく使う |
| OBJ | Wavefront Object | 形だけ。色は別ファイル(MTL、Material Template Library) |
| STL | Stereolithography | 3Dプリンター向け。形だけ |
| 3MF | 3D Manufacturing Format | 3Dプリンター向けの新しい形式 |
| PLY | Polygon File Format | 点や面ごとに色を持てる |
| DAE | Digital Asset Exchange(COLLADA) | ソフト間の受け渡し用 |
| USDZ | Universal Scene Description(Zipでまとめたもの) | iPhoneのAR(Augmented Reality)で使う |
| VRM | Virtual Reality Model | 人型のアバター |
