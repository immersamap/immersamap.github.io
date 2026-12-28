# 神社の地図（設計）

仕様: `docs/spec/shrines.md`／画面: `docs/ui/shrines.md`／テスト設計: `docs/test_design/shrines.md`

## 構成

```mermaid
flowchart LR
  subgraph 手で書く表
    T1[tools/shrine_deities.tsv<br>神様ごとのご利益・出典]
    T2[tools/shrine_benefits.tsv<br>神社が掲げるご利益・出典]
  end
  subgraph 外のデータ
    WD[(Wikidata<br>SPARQL)]
    OSM[(OpenStreetMap<br>Overpass API)]
    SITE[(神社の公式サイト)]
  end
  CHK[tools/check_shrine_sources.py<br>出典に言葉があるか確かめる]
  B[tools/build_shrines.py]
  subgraph shrines/（配信する）
    M[main.js<br>説明つき 約1万社]
    N[minor.js<br>名前と場所だけ 約4万か所]
    D[deities.js<br>神様・ご利益]
    H[index.html / shrines.js / shrines.css]
  end
  WP[(Wikipedia API)]
  T1 & T2 --> CHK
  SITE --> CHK
  WD & OSM --> B
  T1 & T2 --> B
  B --> M & N & D
  M & D --> H
  N -. 拡大・言葉で探すとき .-> H
  WP -. 神社を選んだとき .-> H
```

ビルドもサーバーも無い。`tools/` の道具は手元で流し、できた JS をコミットする（歴史地図と同じ）。

## データの形

`main.js`（`window.SHRINES_MAIN = { meta, rows }`）の 1 行：

| 位置 | 中身 | 例 |
|---|---|---|
| 0 | Wikidata の番号（Q を除いた数） | 692714 |
| 1 | 名前 | 八坂神社 |
| 2, 3 | 緯度・経度（小数 5 桁） | 35.00364, 135.77853 |
| 4 | 祭神の番号の並び（`deities.js` の `names` の位置） | [25, 1] |
| 5 | Wikipedia の記事名。`""` は名前と同じ、`0` は記事なし | "" |
| 6 | 所在地（今の市区町村。分からなければ空） | 東山区 |
| 7 | Wikipedia などの言語版の数（有名さの目安） | 24 |
| 8 | 文化財（国宝・重要文化財・史跡・世界遺産のうち当たるもの） | ["国宝","重要文化財"] |

`minor.js`（`window.SHRINES_MINOR`）の 1 行：`[名前（無ければ ""）, 緯度, 経度]`

`deities.js`（`window.SHRINE_DEITIES`）：

```mermaid
classDiagram
  class SHRINE_DEITIES {
    benefits : [id, 名前][]  15種類
    deities : Deity[]  表にある神様
    names : string[]  祭神の名前（頭は deities と同じ並び。後ろは表に無い神様）
    official : map 神社の番号 → Official
  }
  class Deity {
    name
    kana
    benefits : id[]
    desc
    source
    source_name
  }
  class Official {
    benefits : id[]
    words  公式サイトの言葉
    source
  }
  SHRINE_DEITIES --> Deity
  SHRINE_DEITIES --> Official
```

祭神の番号が `deities.length` より小さければ表にある神様（ご利益つき）、それ以上なら名前だけ。

## 道具（`tools/build_shrines.py`）

```mermaid
sequenceDiagram
  participant B as build_shrines.py
  participant WD as Wikidata
  participant OV as Overpass
  B->>WD: 神社＋座標＋名前＋記事（1回）
  B->>WD: 祭神 P825／所在地 P131／文化財 P1435（各1回・2秒あける）
  B->>OV: 日本の shinto の place_of_worship（1回）
  Note over B: 返事は tools/.cache/shrines_*.json に残す（--refresh で取り直す）
  B->>B: 日本の外を外す・同じ神社をまとめる
  B->>B: 2 つの表を読み、誤りがあれば止まる
  B->>B: 件数が下限より少なければ、書かずに止まる
  B-->>B: main.js・minor.js・deities.js を書く
```

- 取り寄せ：タイムアウト 180 秒。通信の失敗・429・5xx は 3 回まで（10 秒・30 秒あけて）やり直す。4xx はやり直さずエラー
- 取り損ねの守り：Wikidata 12,000 件・OSM 30,000 件より少なければ、ファイルを書かない（空のデータで上書きしない）
- 表の守り：無いご利益の種類・https でない出典・空の説明・番号の重なり・データに無い神社の番号は、エラーで止まる
- 同じ神社のまとめ方：約 550m のます目で近くの点を引き、名前と距離で決める（仕様の「データ」）。面（境内）を点より先に置く
- 所在地：P131 には昔の国・郡（山城国・愛宕郡）も入っている。「市・区・町・村」で終わる名前を先に選ぶ

`tools/check_shrine_sources.py`：表の各行の出典のページを取り（30 秒・2 回まで）、文字コードを見て読み、タグと script を除き、全角半角と空白をならして、`words` の言葉が全部あるかを見る。1 行でも欠けたら終了コード 1。

## 画面（`shrines/shrines.js`）

```mermaid
sequenceDiagram
  actor U as 使う人
  participant P as shrines.js
  participant L as Leaflet（canvas）
  participant W as Wikipedia API
  U->>P: 開く
  P->>P: アドレス（?b ?g ?s）を読む
  P->>L: 見えている範囲の神社を描く（引いていれば有名な神社だけ）
  U->>L: 動かす・拡大
  L-->>P: moveend（80ms まとめる）
  P->>L: 描き直す。ズーム 13 以上なら minor.js を 1 回だけ読む
  U->>P: 神社を押す
  P->>L: 吹き出し（#detail を入れる）・選んだ輪
  P->>W: 記事の書き出し（8秒で打ち切り・同じ記事は覚えておく）
  W-->>P: 書き出し
  P->>P: いま選んでいる神社の返事のときだけ出す
```

決めたこと：

| 項目 | やり方 | 理由 |
|---|---|---|
| 点の描き方 | `L.canvas` の `circleMarker`。動かすたびに、見えている範囲（15% 広め）だけ作り直す | 5 万点を DOM に置くとスマホで動かない |
| 引いたときの間引き | 言語版の数が、ズーム 5 以下は 12 以上、6 は 9、7 は 7、8 は 5、9 は 3、10 は 2、11 からは全部 | 全国で 46〜3,300 点に収まる |
| 名前と場所だけの神社 | 0.05 度のます目に分けて覚え、範囲のます目だけ見る | 4 万点を毎回なめない |
| 絞り込み | 神社ごとのご利益をビットの数にして覚える（祭神のご利益の和＋公式の分） | 押すたびに 1 万社を見ても速い |
| 説明の吹き出し | 地図に直接置く `L.popup`（点に付けない） | 点を作り直しても閉じない（CLAUDE.md の決まり） |
| 説明の部品 | `#detail` の中から引く（`DETAIL.querySelector`） | 吹き出しに入れると document から外れることがある |
| 地図を動かす | `animate: false` | アニメーション中の移動は終わりに上書きされる |
| 外の文字 | `textContent` か `esc()` を通す。出典のリンクは https だけ | Leaflet の tooltip は HTML として入る |
| アドレス | `history.replaceState`（断られても動きは変えない） | `file://` で失敗することがある |

## 異常のとき

| 起きること | 動き |
|---|---|
| 背景の地図（OSM）が来ない | 1 枚も来ず 6 枚失敗したら知らせる。点・一覧・説明は使える |
| Leaflet（CDN）が読めない | 知らせて、一覧・絞り込み・説明（欄の中に出す）は使える |
| `main.js` が読めない | 「神社のデータを読み込めませんでした」 |
| `minor.js` が読めない | 案内で知らせる。説明のある神社は使える |
| Wikipedia が 4xx・5xx・JSON でない | 「読み込めませんでした」＋記事へのリンク |
| Wikipedia が遅い | 8 秒で打ち切り、同じ文 |
| 記事が無い・書き出しが空 | 「説明が空でした」 |
| 返事を待つあいだに別の神社を選んだ | 遅れて届いた前の返事は捨てる（通し番号で見分ける） |
| 位置情報が断られた・時間切れ（10 秒）・日本の外 | 文で知らせ、地図は動かさない |
| アドレスの値がおかしい | 無視して、ふつうに開く |
| 名前などにタグが入っている | 文字として出す |
| 道具：Wikidata・Overpass が落ちている・遅い | 3 回までやり直し、だめならエラーで止まる（ファイルは前のまま） |
| 道具：返事が少なすぎる・表に誤り | 書かずに止まる |

再起動・重複：道具は何度流しても同じ結果を上書きするだけ（冪等）。常駐するものは無い。

## レビュー（仮想）

見た人：**A** フロントエンドの設計者（Leaflet）、**B** データ処理の設計者、**C** セキュリティの担当。

| # | 誰 | 指摘 | 対応 |
|---|---|---|---|
| 1 | A | 点を作り直すたびに吹き出しが閉じる（点に `bindPopup` すると起きる） | 吹き出しは地図に直接置く |
| 2 | A | moveend のたびに描き直すと、慣性で動いているあいだに何度も走る | 80ms まとめる |
| 3 | B | Overpass が途中で切れて半分だけ返ると、半分のデータで上書きする | 下限の件数を下回ったら書かない |
| 4 | B | 表の番号の打ち間違いが黙って無視される | データに無い番号・重なりはエラー |
| 5 | C | 出典の URL に `javascript:` が入ると、押したときに動く | 道具で https だけを通し、画面でも https だけを `href` に入れる |
| 6 | C | Wikipedia の書き出しを `innerHTML` に入れると危ない | `textContent` に入れる（テスト W4） |

2 巡目：追加の指摘なし。**全員 LGTM**。

## 印の描き方（2026-12-25 に変えた）

| 印 | 描き方 |
|---|---|
| 説明のある神社 | `Torii`（`L.CircleMarker` を継いで `_updatePath` だけ差し替え、canvas に朱の丸・白い縁・外の細い影・白い鳥居（横木 2 本と柱 2 本）を描く）。押せる範囲と描き直す範囲は CircleMarker のまま。半径は 10px（言語版の数が 10 以上は 12px）、ズーム 11 からは +1px。絞り込みに当たるときは金（`#FFD34D`）の太い縁 |
| 名前と場所だけの神社 | `L.circleMarker` 半径 5.5px・紺（`#2C3440`）・白い縁 |
| 印の見方 | `#legend`（地図の右上。`pointer-events: none` で地図を押すじゃまをしない）。絵は canvas と同じ形の SVG |
| 背景 | `#map .leaflet-tile-pane` に `filter: saturate(.4)`（印の canvas は別の pane なので色は落ちない） |

テスト用に `__shrinesApi.marks(minor)`（いま描いている印の場所・半径・色）を足した。


## トップと地図を分ける（2026-12-28）

- `shrines/index.html` がトップ、`shrines/map/index.html` が地図。地図は `../shrines.css`・`../deities.js`・`../main.js`・`../shrines.js` を読む。`minor.js` の場所は `shrines.js` が自分のアドレスから決めるので、そのまま動く
- トップは `../history/top.css`＋`shrines/top.css`。スクリプトは、前のアドレスの絞り込み（`?b=`・`?g=`・`?s=`）を地図へ送る 1 行だけ
- トップの数字・ご利益・神様は HTML に書いてある。データを作り直して数が変わると R8・R9 が落ちるので、トップを直す
