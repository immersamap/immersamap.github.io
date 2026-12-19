# 日本の歴史地図（設計）

仕様は `docs/spec/history_map.md` にある。

## 構成

```mermaid
flowchart LR
  TSV[tools/history_points.tsv<br>手で書く] --> B[tools/build_history_points.py]
  WP[(日本語版 Wikipedia API<br>記事名→Wikidata の id)] --> B
  WD[(Wikidata API<br>座標 P625)] --> B
  B -->|検査に通ったら| PJ[history/points.js<br>window.HISTORY]
  B --> DIFF[tools/.cache/history_coord_diff.tsv<br>座標の離れ方]
  subgraph トップ /history/
    T[index.html] --> PJ
    T --> TJ[top.js<br>件数・時代の一覧]
  end
  subgraph 地図 /history/map/
    H[index.html] --> PJ
    H --> JS[history.js]
    H --> CSS[history.css]
    H --> LF[Leaflet 1.9.4<br>cdnjs]
    JS --> GSI[(国土地理院 淡色地図)]
    JS --> GEO[(端末の位置情報<br>navigator.geolocation)]
  end
  T -->|地図を開く / ?cat= / ?era= / #p=| H
```

| ファイル | 役目 |
|---|---|
| `history/index.html`・`top.css`・`top.js` | トップ。`noindex`。前のアドレス `#p=` を地図へ送る |
| `history/map/index.html` | 地図の骨組み。`noindex` |
| `history/map/history.css` | 見た目。760px 以下で地図を上・一覧を下にし、種類・時代のボタンを横に送る |
| `history/map/history.js` | 地図・一覧・絞り込み（種類・時代・言葉）・説明・アドレス・現在地 |
| `history/points.js` | データ（トップと地図で共有）。作る道具で作り、手で直さない |
| `tools/history_points.tsv` | データの元 |
| `tools/build_history_points.py` | 検査してデータを作る |

## データの形（points.js）

```mermaid
classDiagram
  class HISTORY {
    eras: Era[]
    points: Point[]
  }
  class Era {
    id: string
    name: string
    start: int
    end: int
    color: string
  }
  class Cat {
    id: string
    name: string
  }
  class Point {
    id: string
    year: int
    approx: bool
    era: string
    title: string
    place: string
    lat: float
    lng: float
    cats: string[]
    wiki: string
    desc: string
  }
  HISTORY "1" o-- "*" Era
  HISTORY "1" o-- "*" Cat
  Point --> Cat : cats ⊂ Cat.id
  HISTORY "1" o-- "*" Point
  Point --> Era : era = Era.id
```

- 点は年の順に並べる。同じ年の点は id の順
- 時代の色は、ほぼ時代の順に土色→緑→青→紫→赤→橙と移る
  - 15色を見分けるのは難しい。そのため色は目安にとどめ、時代はボタン・一覧・説明の文字で示す

## 画面の状態

```mermaid
stateDiagram-v2
  [*] --> 全件: #p 無し
  [*] --> 選択中: #p=実在する id
  全件 --> 絞り込み中: 時代 / 言葉
  絞り込み中 --> 全件: すべて / 言葉を消す
  全件 --> 選択中: 一覧・点を押す
  絞り込み中 --> 選択中: 一覧・点を押す
  選択中 --> 選択中: 前・次 / 別の点
  選択中 --> 絞り込み中: 絞り込みで選んだ点が消えた（説明を閉じ、#p を消す）
```

状態は `state = { era, cats, q, sel, here, moved }`。
- `cats` は選んだ種類の集合。最初は全部
- `here` は分かった現在地
- `moved` は人が地図に触ったか。pointerdown・wheel・keydown・touchstart で立てる
  - Leaflet の zoomstart は、プログラムで動かしたときも遅れて来るので使わない
- 絞り込みを変えると、アドレスの `?cat=`・`?era=` も書き換える（replaceState）
- 絞り込むと `apply()` が見える点（`visible`）を計算し直し、一覧を描き直して、地図の点を出したり消したりする
- 何かを選ぶと `select()` が説明を出し、点を大きくし、アドレスを `#p=` にする

## 選んだときの流れ

```mermaid
sequenceDiagram
  participant U as 人
  participant L as 一覧
  participant S as select()
  participant M as 地図
  participant A as アドレス
  U->>L: 出来事を押す
  L->>S: select(id, from=list)
  S->>S: 説明に文字を入れる（textContent）
  S->>M: 前の点を戻し、この点を大きく・前へ
  S->>M: flyTo（ズーム 9 以上）
  S->>A: replaceState #p=id（履歴を増やさない）
  S->>L: 印（aria-current）を付ける・説明が見えるよう送る
```

`#p=` で開いたとき（`instant`）は、次のように動く。
- 地図は `setView` でアニメーション無しで置く
  - `flyTo` の duration 0 は、拡大の途中のまま止まった（2026-12-19。テスト H8・H9）
- 一覧はスクロールさせない。上の時代のボタンが隠れるため

## 現在地

```mermaid
sequenceDiagram
  participant P as ページ
  participant G as 位置情報
  participant M as 地図
  P->>M: 見える点が全部入るように合わせる（アニメーション無し）
  P->>G: getCurrentPosition（10秒で打ち切り・1分以内の値で可）
  alt 分かった・日本の中
    G-->>P: 緯度経度・誤差
    P->>M: 青い点・誤差の輪（3 km まで）
    opt #p 無し・絞り込みで来ていない・人が触っていない
      P->>M: setView（ズーム10）
    end
  else 日本の外
    P->>M: 点だけ出し「日本の外」と知らせる
  else 断られた・分からない・時間切れ
    G-->>P: エラー
    P->>P: 開いたときは黙る（ボタンなら理由を6秒出す）
  end
```

- 開いたときに点へ合わせる fitBounds は、アニメーションを付けない
  - スマホでは合わせる途中に現在地が届き、寄せた位置がアニメーションの終わりに上書きされた（2026-12-19。テスト G1）
- 現在地ボタンは Leaflet の操作部品（`L.Control`）で、拡大・縮小の下に置く
  - `role="button"`・`aria-label="現在地を表示"` を付ける
  - 調べているあいだは、印が回る

## 画面の配置

| 幅 | 配置 |
|---|---|
| 761px 以上 | 地図（左）＋一覧（右 380px）。説明は一覧の上に貼り付く（sticky） |
| 760px 以下 | 地図（上・画面の 46%、最低 220px）＋一覧（下）。時代のボタンは1列で横に送る。選ぶと説明まで送る |

## 異常系の対処

| 起きること | 対処 | テスト |
|---|---|---|
| 背景の地図（国土地理院）が来ない（5xx・つながらない） | 1枚も来ないまま 6 枚失敗したら「背景の地図を読み込めません。点と一覧はそのまま使えます」と出す。点・一覧・説明は動く | H10 |
| Leaflet（CDN）が来ない | `window.L` が無ければ地図を作らず、「地図を読み込めませんでした」と出す。一覧・絞り込み・説明・前後は動く | H11 |
| データ（points.js）が来ない・壊れている | 「データを読み込めませんでした」と出して、そこで止める。エラーで落ちない | H12 |
| アドレスの `#p=` がおかしい | 形（`[\w-]+`）と実在する id の両方に合うときだけ使う。合わなければ無視して普通に開く | H8 |
| 絞り込みで選んだ点が消えた | 説明を閉じ、`#p` を消す | H6 |
| 作る道具：Wikipedia・Wikidata が 429・5xx | 3回（5・15・45秒あける。`Retry-After` があればそれに従う）やり直す。だめなら例外で止め、書き出さない | D6 |
| 作る道具：つながらない・遅い | 1回の問い合わせは 30 秒で打ち切る。やり直しは上と同じ | D6 |
| 作る道具：表の間違い（時代・年・座標・重複・空・長すぎ） | 全部の行を検査して一覧で出し、1つでもあれば書き出さない | D4 |
| 作る道具：記事が無い・座標が 20 km を超えて離れる | 止める。2〜20 km は警告にして、人が確かめる | D5 |
| 作る道具：城の年が Wikidata の創設と 15 年より離れる | 警告（説明に書いた出来事の年か、人が確かめる） | D5 |
| 作る道具：`--fill` で埋められない（記事が無い・座標が無い・coord_article が空） | 埋められた分は表に書き、埋められない行を挙げて止める | D7 |
| 位置情報を断られた・分からない・時間切れ | 開いたときは黙って日本全体。ボタンでは理由を出す | G5 |
| 位置情報の仕組みが無い端末 | 開ける。ボタンで「使えません」と出す | G6 |
| 現在地が日本の外 | 点だけ出し、地図は動かさず知らせる | G4 |
| 現在地が届く前に人が地図を動かした | 寄らない | G7 |
| アドレスの `?cat=`・`?era=` がおかしい | 実在するものだけ使う。無ければ全部で開く | C4 |
| トップで points.js が来ない | 件数は「–」のまま。カードと地図へのリンクは使える | T4 |

- 作る道具は手で動かすものなので、cron・常駐は無い
- 問い合わせは 40 件ずつまとめ、2 秒あけて送る（Wikimedia の決まり）
