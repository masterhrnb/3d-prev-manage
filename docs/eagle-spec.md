# Eagle の仕様まとめ

素材管理ソフト [Eagle](https://en.eagle.cool/) が何をどう管理しているかを、公開資料から自分の言葉でまとめたものです。2026年12月22日に調べました。

- 見たのは公式のヘルプ、開発者向け資料、ブログ、プラグイン配布ページだけです。ソフト本体は入れておらず、分解や解析もしていません。
- 書いてあることと実際の動きが違う可能性はあります。資料で分からなかった点は、最後にまとめました。

## 1. ひとことで言うと

ファイルを「ライブラリ」という1つの入れ物にコピーし、タグ・フォルダ・評価・メモを付けて探せるようにするソフトです。1つの素材を複数のフォルダに入れても、ファイルは増えません。

| 項目 | 内容 | 出典 |
|---|---|---|
| 価格 | 34.95ドルの買い切り、2台まで。台数の追加は1台17.48ドル。更新は無料 | [価格](https://en.eagle.cool/support/article/eagle-pricing) |
| 対応OS(Operating System) | macOS と Windows | [対応形式](https://en.eagle.cool/article/184-what-file-formats-does-eagle-support) |
| 保存先 | 自分のパソコンの中。クラウドやNAS(Network Attached Storage、家庭内の共有ディスク)に置くこともできる | [画面の説明](https://en.eagle.cool/support/article/1-overview-of-library-and-interface) |
| 次の版 | Eagle 5 を作り直し中。2026年11月15日の記事でも、公開日は書かれていない | [予告](https://en.eagle.cool/blog/post/eagle5-teaser)、[経過](https://en.eagle.cool/blog/post/why-we-rebuilt-eagle-5) |

## 2. ライブラリの仕組み

- 取り込むと、元のファイルのコピーがライブラリに入る。ほかに、縮小画像と、素材ごとの情報を書いた小さなJSON(JavaScript Object Notation)ファイルが作られる。増える容量はふつう5%未満。[出典](https://en.eagle.cool/support/article/why-does-the-eagle-library-take-up-more-space-than-the-original-files)
- ふつうのフォルダではなく専用の入れ物にする理由は、1つの素材を複数に分類できること、起動が速いこと、丸ごと移せること。ライブラリの中をFinderで直接触るのは勧めていない。[出典](https://en.eagle.cool/support/article/why-does-eagle-use-a-library-instead-of-an-actual-folder-to-store-data)
- 控えは、ライブラリのフォルダごとコピーする。週1回以上を勧めている。[出典](https://en.eagle.cool/support/article/how-to-backup-your-eagle-library)

## 3. 素材が持つ情報

開発者向け資料にある項目です。[出典](https://developer.eagle.cool/web-api/api/item.md)

| 項目 | 意味 |
|---|---|
| id / name / ext / size | 番号、名前、形式、大きさ |
| width / height | 縦横のピクセル数 |
| tags / folders | タグと、入っているフォルダ(どちらも複数) |
| star | 評価(0〜5) |
| annotation / url | メモ、入手元のアドレス |
| palettes | 主な色 |
| isDeleted | ごみ箱に入っているか |
| noThumbnail / noPreview | 縮小画像がない、開いて見られない |
| modificationTime | 更新日時 |

作者とライセンスのための項目は、この一覧にはありません。

## 4. 画面

[画面の説明](https://en.eagle.cool/support/article/1-overview-of-library-and-interface)、[ツールバー](https://en.eagle.cool/support/article/interface-toolbar)、[情報パネル](https://en.eagle.cool/support/article/interface-inspector)、[並べ方](https://en.eagle.cool/support/article/changing-layouts)から。

| 場所 | 役割 |
|---|---|
| 左 | 分類の一覧とフォルダ |
| 中央 | 素材の一覧。並べ方は4種類(高さをそろえる、段違い、同じ大きさの升目、縦の一覧)。大きさはつまみで変える |
| 上 | 戻る・進む、並べ替え、表示する情報、絞り込み、検索 |
| 右 | 選んだ素材の情報。色、名前、タグ、メモ、アドレス、フォルダ、評価、大きさ、日付 |
| 拡大表示 | ダブルクリックで開く。前後の素材へ移る、切り抜く、回す |

## 5. 取り込み

- ドラッグ、貼り付け、画面の撮影、ブラウザーの拡張機能(1枚ずつ、ページ内をまとめて、ページ全体の撮影)。拡張機能では入手元のアドレスも残る。[出典](https://en.eagle.cool/support/article/tricks-you-must-know)
- **自動取り込み:** 見張るフォルダを決めておくと、入れたファイルを取り込む。「コピー → 確認 → 元を消す」の順で、**成功すると見張りフォルダの元ファイルは消える**。[出典](https://en.eagle.cool/support/article/how-does-auto-import-work)
- **重複:** 中身から計算した値(MD5、Message Digest 5)が同じなら重複と見なす。[出典](https://en.eagle.cool/support/article/how-does-eagle-identify-duplicate-images-based-on-content-rather-than-file-size) 見た目の似た画像を探す機能は別にある。まとめると元に戻せない。[出典](https://en.eagle.cool/support/article/how-to-handle-duplicate-files-in-eagle)

## 6. 整理

| 機能 | 動き | 出典 |
|---|---|---|
| タグ | Tキーで入力。候補、最近使ったもの、お気に入り、タグのグループがある | [タグ](https://en.eagle.cool/support/article/tags) |
| タグの改名と統合 | 改名すると、付いている全素材に反映。統合は元に戻せない | [開発者向け資料](https://developer.eagle.cool/plugin-api/api/tag) |
| フォルダ | 入れ子にできる。並べ替え、まとめて移動、パスワード、書き出し | [フォルダ](https://en.eagle.cool/support/article/folders) |
| 自動タグ | フォルダに決めておくと、入れた素材に自動で付く | [自動タグ](https://en.eagle.cool/support/article/auto-tagging) |
| スマートフォルダ | 条件に合う素材が自動で集まる。条件は、登録日、色、名前、タグ、アドレス、縦横、形式など。絞り込みの条件はすべて使える | [説明1](https://en.eagle.cool/article/559-smart-folders)、[説明2](https://en.eagle.cool/support/article/6-search-bar-and-smart-folder) |
| アクション | 「タグを足す」「フォルダに入れる」「評価を付ける」などをまとめて、1回の操作で行う | [アクション](https://en.eagle.cool/support/article/action) |
| 評価 | 1〜5キーで付け、0キーで消す | [ショートカット](https://en.eagle.cool/support/article/keyboard-shortcuts) |
| ごみ箱 | 自動では空にならない | [ごみ箱](https://en.eagle.cool/support/article/does-eagle-automatically-delete-items-in-the-trash) |

## 7. 検索

- 空白で区切ると、すべてを含むもの。`-` で除外、`OR` か `||` でどちらか、かっこでまとめる。[出典](https://en.eagle.cool/support/article/interface-toolbar)
- 探す場所(名前、タグ、メモなど)を選べる。最近の検索が5件出る。[出典](https://en.eagle.cool/support/article/6-search-bar-and-smart-folder)
- **AI検索(追加のプラグイン):** 似た画像、または文章で探す。計算は自分のパソコンの中で行う。文章の検索が見るのは名前やメモで、絵の中身ではない。[出典](https://en.eagle.cool/support/article/ai-search)

## 8. 3Dモデルの扱い

このアプリに一番関わる部分です。

**本体だけの場合**
- macOSでは fbx、obj、3ds、3mf、dae、ifc、ply、stl、glb に対応、と書かれている。[出典](https://en.eagle.cool/article/184-what-file-formats-does-eagle-support)
- FBXとOBJは、取り込んでも表面の画像は自動では付かない。[出典](https://en.eagle.cool/support/article/how-to-display-texture-materials-for-fbx-obj-and-other-3d-models-in-eagle)

**「3D Format Extension」プラグインを入れた場合**(作者はEagleとは別の人。2026年4月の1.9.0)
- 対応: glb/gltf、fbx、vtk、obj、stl、dae、ply、3dm、3mf、amf、lwo、3ds、vox、pcd、xyz、spline、usdz/usdc、bvh、ifc、kmz。明かり用の画像の hdr と exr も見られる。
- 一番よく対応しているのは glb/gltf で、作者はほかの形式からの変換を勧めている。
- 動きの再生と切り替え、好きなコマを縮小画像にする、最初の向きの指定、明かりの画像の変更ができる。
- 3MFの一部(Production Extension)は非対応。KMZは縮小画像を作れない。
- 出典: [プラグインのページ](https://community-jp.eagle.cool/plugin/89fb801f-7761-4de6-b7ce-3785a084edaf)、[動きの表示](https://en.eagle.cool/support/article/how-to-enable-animation-preview-for-3d-models)

**縮小画像の差し替え:** 作れない形式でも、自分で画像を付けられる。[出典](https://en.eagle.cool/support/article/custom-thumbnail)

## 9. 外からの操作

- **Web API(Application Programming Interface、ほかのソフトからの窓口):** 起動中だけ、自分のパソコンの41595番で受け付ける。同じパソコンからは鍵なし、ほかの端末からは鍵が必要。取り込み、検索、更新ができる。[出典](https://developer.eagle.cool/web-api)
- **プラグイン:** 形式の追加や道具の追加ができる。[出典](https://developer.eagle.cool/plugin-api)

## 10. 資料で分からなかったこと

- 空白で区切った検索は、[ツールバーの説明](https://en.eagle.cool/support/article/interface-toolbar)では「すべて含む」、[使い方のコツ](https://en.eagle.cool/support/article/tricks-you-must-know)では「どれかを含む」となっていて、食い違う。上では前者で書いた。
- スマートフォルダの条件を「すべて」と「どれか」で切り替える方法、入れ子にできるか。
- 必要な性能の表には、Windowsの分しか載っていない。[出典](https://en.eagle.cool/support/article/eagle-system-requirements)
- 無料で試せる日数は、価格のページには書かれていない。
