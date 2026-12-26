# 日本の歴史地図（設計）

仕様は `docs/spec/history_map.md` にある。2026-12-19 の3回目で、見た目（ImmersaMap のトップと同じ）・年表のつまみ・すべての城・OpenStreetMap に変えた。

## 構成

```mermaid
flowchart LR
  TSV[tools/history_points.tsv<br>手で書く] --> B[tools/build_history_points.py]
  WP[(日本語版 Wikipedia API<br>記事名→Wikidata の id)] --> B
  WD[(Wikidata API<br>座標 P625)] --> B
  SQ[(Wikidata SPARQL<br>日本の城 6 種類)] --> C[tools/build_history_castles.py]
  WP2[(日本語版 Wikipedia<br>概要欄・100名城の表)] --> C
  C --> CTSV[tools/history_castles.tsv<br>リポジトリに残す]
  C --> CACHE[tools/.cache/castle_infobox.json<br>概要欄の控え]
  CTSV --> B
  WP3[(日本語版 Wikipedia<br>戦いの概要欄 Battlebox)] --> BB[tools/build_history_battles.py]
  SQ --> BB
  BB --> BTSV[tools/history_battles.tsv<br>リポジトリに残す]
  BB --> BCACHE[tools/.cache/battle_infobox.json]
  BTSV --> B
  B -->|検査に通ったら| BJ[history/battles.js<br>window.HISTORY_BATTLES]
  B -->|検査に通ったら| PJ[history/points.js<br>window.HISTORY]
  B -->|検査に通ったら| CJ[history/castles.js<br>window.HISTORY_CASTLES]
  subgraph トップ /history/
    T[index.html] --> PJ & CJ & BJ
    T --> TJ[top.js<br>下帯の数]
    T --> IMG[images/sekiryu_map*.jpg<br>古い日本地図]
  end
  subgraph 地図 /history/map/
    H[index.html] --> PJ & CJ & BJ
    H --> JS[history.js]
    H --> CSS[history.css]
    H --> LF[Leaflet 1.9.4・markercluster 1.5.3<br>cdnjs]
    JS --> OSM[(OpenStreetMap の絵<br>tile.openstreetmap.org)]
    JS --> GEO[(端末の位置情報<br>navigator.geolocation)]
  end
  T -->|地図をひらく / 前の #p=| H
```

| ファイル | 役目 |
|---|---|
| `history/index.html`・`top.css`・`top.js` | トップ（1画面。ImmersaMap のトップと同じ色・書体・並び）。検索に出す（canonical `/history/`・OGP。2026-12-22 まで `noindex`）。前のアドレス `#p=` を地図へ送る |
| `history/images/sekiryu_map.jpg`（2000px）・`_1280.jpg` | トップの背景。`srcset` で幅に合わせて選ぶ。出どころは `tools/history_image_sources.md` |
| `history/map/index.html` | 地図の骨組み。検索に出す。canonical は `/history/map/`（絞り込みのアドレスをまとめる。2026-12-22 まで `noindex`） |
| `history/map/history.css` | 見た目（黒地・金・明朝）。760px 以下で地図を上・一覧を下にし、種類のボタンを横に送る |
| `history/map/history.js` | 地図・一覧・絞り込み（種類・年代・言葉）・説明・アドレス・現在地 |
| `history/points.js` | 出来事などのデータ（トップと地図で共有）。作る道具で作り、手で直さない |
| `history/castles.js` | 城のデータ。作る道具で作り、手で直さない |
| `history/battles.js` | 戦いのデータ（12回目）。作る道具で作り、手で直さない |
| `tools/history_battles.tsv`・`tools/build_history_battles.py` | 戦いのデータの元と、それを Wikipedia・Wikidata から集める道具 |
| `tools/history_points.tsv` | 出来事のデータの元（手で書く） |
| `tools/history_castles.tsv` | 城のデータの元（`build_history_castles.py` が書く） |
| `tools/build_history_castles.py` | Wikidata・Wikipedia から城を集める |
| `tools/build_history_points.py` | 両方の表を検査してデータを作る |

## データの形

```mermaid
classDiagram
  class HISTORY {
    eras: Era[]
    cats: Cat[]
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
  class CastleRow {
    0 qid: string
    1 year: int|null
    2 approx: bool
    3 title: string
    4 place: string
    5 lat: float
    6 lng: float
    7 wiki: string
    8 desc: string
    9 rank: ""|日本100名城|続日本100名城
  }
  HISTORY "1" o-- "*" Era
  HISTORY "1" o-- "*" Cat
  Point --> Cat : cats ⊂ Cat.id
  HISTORY "1" o-- "*" Point
  Point --> Era : era = Era.id
  CastleRow ..> Point : 読み込むとき Point の形にする（cats=[castle]、era は年から）
```

- 城は名前つきの形より小さい「配列の配列」で書く（1,832 件で約 480 KB）
- 読み込むと、出来事と城を1つの並び（`POINTS`）にまとめる
  - 年の順に並べる。同じ年は id の順。年の分からない城は最後
  - 城の時代は年から決める（境目の年は前の時代。例 1600年は安土桃山）。年が無ければ「年代不明」（灰色）
- 時代の色は、ほぼ時代の順に土色→緑→青→紫→赤→橙と移る
  - 15色を見分けるのは難しい。そのため色は目安にとどめ、時代は年表・一覧・説明の文字で示す

## 城を集める（tools/build_history_castles.py）

```mermaid
sequenceDiagram
  participant T as 道具
  participant Q as Wikidata SPARQL
  participant W as 日本語版 Wikipedia
  participant F as ファイル
  T->>Q: 種類が6つのどれかで位置のあるもの（120秒で打ち切り）
  Q-->>T: qid・座標・記事名（1,919 件）
  T->>T: 1,000 件未満なら取り損ねとみなして止める
  T->>F: 概要欄の控えを読む（--refresh で取り直す）
  T->>W: 控えに無い記事の本文（50件ずつ・2秒あける）
  T->>F: 控えを .part に書いてから入れ替える
  T->>W: 「日本100名城」「続日本100名城」の表
  T->>T: 概要欄から年・説明・場所。出来事の表と同じ記事は外す
  T->>F: tools/history_castles.tsv
```

- 種類：日本の城 Q92026・日本の城跡 Q66361052・山城 Q15710038・グスク Q1044204・陣屋 Q908908・チャシ Q5087265
- 日本語版 Wikipedia の記事が無いものは入れない（説明が作れない）
- 概要欄は「日本の城郭概要表」で、項目名が英語（`build_y`・`builders` など。2026-12-19 に確かめた）。日本語の項目名の概要欄も読む
- 所在地の欄は無いことが多い。そのときは書き出しの「〜は、宮城県仙台市…」から都道府県＋市町村を拾う
- 年の読み方・名城の印・説明の作り方は仕様の「城のデータ」のとおり

## 画面の状態

```mermaid
stateDiagram-v2
  [*] --> 全件: #p 無し
  [*] --> 選択中: #p=実在する id
  全件 --> 絞り込み中: 種類 / 年表 / 言葉
  絞り込み中 --> 全件: すべて / 両端 / 言葉を消す
  全件 --> 選択中: 一覧・点を押す
  絞り込み中 --> 選択中: 一覧・点を押す
  選択中 --> 選択中: 前・次 / 別の点
  選択中 --> 絞り込み中: 絞り込みで選んだ点が消えた（説明を閉じ、#p を消す）
```

状態は `state = { cats, fy, ty, era, q, sel, here, moved, sort, sortChosen }`（4回目で年代を西暦 `fy`・`ty` で持つようにした。つまみの位置は表示のためだけ）。
- `era` は時代の帯で選んだ時代（見出しに名前を出す）。つまみを動かすと消える
- `sort` は一覧の並べ方（`near`・`year`）。現在地が分かったとき、人が選んでいなければ `near` にする
- `cats` は選んだ種類の集合。最初は全部
- `from`・`to` は年表のつまみの位置（0〜1000）。0 と 1000 なら「すべて」で、年の分からない場所も出す
  - 位置と西暦は、折れ線（`KNOTS`）で行き来する。昔ほど詰める

    | 位置 | 0 | 80 | 170 | 270 | 400 | 610 | 830 | 1000 |
    |---|---|---|---|---|---|---|---|---|
    | 西暦 | 前40000 | 前1000 | 250 | 710 | 1185 | 1573 | 1868 | 2030 |

  - 出す年は丸める（前1000より前は1000年、紀元前は100年、紀元後は10年単位）
- `here` は分かった現在地
- `moved` は人が地図に触ったか。pointerdown・wheel・keydown・touchstart で立てる
  - Leaflet の zoomstart は、プログラムで動かしたときも遅れて来るので使わない
- 絞り込みを変えると、アドレスの `?cat=`・`?from=`・`?to=` も書き換える（replaceState）
- 絞り込むと `apply()` が見える点（`visible`）を計算し直し、まとめの層（markercluster）に入れ直し、一覧を描き直す
  - **地図の位置・縮尺は変えない**（fitBounds を呼ばない。2026-12-19 オーナー要望。テスト F1）
  - つまみを動かしている間は 80 ms 待ってまとめて `apply()` する
- 一覧（`renderList()`）は `visible` のうち地図に見えている範囲（2% 広げる）の最初の 150 件
  - 地図を動かし終えた（moveend）ら 120 ms 待って描き直す
  - 言葉で探しているときは範囲で切らない
- 何かを選ぶと `select()` が説明を出し、点を大きくし、アドレスを `#p=` にする

## 地図の点（4回目）

- 点は `L.marker`＋`L.divIcon`（`.hist-pin`）。中身は字の入った丸（`.pin`。色＝時代、字＝種類の最初の1つ）と名前（`.nm`）
- 名前は地図に `names` の印が付いたとき（ズーム 13 以上）だけ CSS で見せる。2,000 個の札を作り直さずに済む
- 選んだ点は `setIcon` で `.on` の印に替え、`zIndexOffset` で前に出す
- 札（`L.popup`）は押したときに1回だけ中身を作る（`bindPopup(関数)` にしない。CLAUDE.md の決まり）。文字は `esc` を通す
- 一覧で選んだときは flyTo の後（moveend）に札を開く。点を押したときはすぐ開く

## 選んだときの流れ

```mermaid
sequenceDiagram
  participant U as 人
  participant L as 一覧
  participant S as select()
  participant M as 地図
  participant A as アドレス
  U->>L: 場所を押す
  L->>S: select(id, from=list)
  S->>S: 説明に文字を入れる（textContent）
  S->>M: 前の点を戻し、この点を大きく・前へ
  S->>M: flyTo（ズーム 12 以上。まとめがばらける）
  S->>A: replaceState #p=id（履歴を増やさない）
  S->>L: 印（aria-current）を付ける・説明が見えるよう送る
```

- 地図の点を押したとき（`from=map`）は地図を動かさない（札が地図の端にかかるときだけ、札が入るよう少し動く）
- 狭い画面で一覧・前後から選んだときは、右（下）の欄を一番上へ戻す（説明が一番上にある）。広い画面は説明が貼り付くので戻さない
- `#p=` で開いたとき（`instant`）は、次のように動く
  - 地図は `setView` でアニメーション無しで置く
    - `flyTo` の duration 0 は、拡大の途中のまま止まった（2026-12-19。テスト H8・H9）
  - 一覧はスクロールさせない。上の種類のボタンと年表が隠れるため

## 現在地

```mermaid
sequenceDiagram
  participant P as ページ
  participant G as 位置情報
  participant M as 地図
  P->>M: 日本の本土に合わせる（アニメーション無し）
  P->>G: getCurrentPosition（10秒で打ち切り・1分以内の値で可）
  alt 分かった・日本の中
    G-->>P: 緯度経度・誤差
    P->>M: 青い点・誤差の輪（3 km まで）
    opt #p 無し・人が触っていない
      P->>M: setView（ズーム10）
    end
  else 日本の外
    P->>M: 点だけ出し「日本の外」と知らせる
  else 断られた・分からない・時間切れ
    G-->>P: エラー
    P->>P: 開いたときは黙る（ボタンなら理由を6秒出す）
  end
```

- 絞り込みのアドレスで来たときも寄る（絞り込みが地図を動かさなくなったため。テスト G3）
- 開いたときの合わせは、アニメーションを付けない
  - スマホでは合わせる途中に現在地が届き、寄せた位置がアニメーションの終わりに上書きされた（2026-12-19。テスト G1）
- 現在地ボタンは Leaflet の操作部品（`L.Control`）で、拡大・縮小の下に置く
  - `role="button"`・`aria-label="現在地を表示"` を付ける
  - 調べているあいだは、印が回る

## 画面の配置

```mermaid
flowchart TB
  subgraph PC[761px 以上]
    direction LR
    M1[地図<br>数字の丸・点・札] --- P1[右 400px<br>説明（上に貼り付く）<br>種類 / 年表 / 言葉<br>近い順・年の順<br>一覧]
  end
  subgraph SP[760px 以下]
    direction TB
    M2[地図 52%] --- P2[説明<br>種類（折り返す）<br>年表<br>言葉<br>一覧]
  end
```

| 幅 | 配置 |
|---|---|
| 761px 以上 | 上の帯（題）＋地図（左）＋右 400px（説明・種類・年表・言葉・一覧）。説明は貼り付く（sticky） |
| 760px 以下 | 地図（上・画面の 52%、最低 240px）＋下（説明・種類・年表・言葉・一覧の順）。種類のボタンは折り返す。一覧で選ぶと下の欄を一番上へ戻す |

トップは1画面（`100svh`）。背景の古地図に、左から黒の濃淡を重ねて文字を読みやすくする。スマホでは下から重ね、地図の絵が上に見える。

## 人物で探す（5回目）

- 表 `tools/history_points.tsv` に `people` 列（人物の名前をカンマで）。名前は `tools/build_history_points.py` の `PEOPLE`（名前 → 別名）にあるものだけ。無い名前・場所の無い人物は作る道具が止める
- `points.js` に `people: [{name, aliases}]`、各点に `people: [...]`
- 画面：言葉（NFKC・小文字・空白を除く）が人物の名前か別名と同じなら `state.person`。当てはまるのは「people に入っている」か「2 字以上の名前・別名が、題・場所・説明などに出る」場所。別名は**前の字が漢字でないときだけ**当たる（「信長」は「・信長」「の信長」に当たり、「武田信長」「南部信長」には当たらない）。本名（「織田信長」）はどこでも当たり、同じ人の長い別名の一部（「羽柴秀吉」の中の「秀吉」）も当たる（2026-12-20）。種類・年代の絞り込みは重ねて効く
- 人物のとき：見出し、点はまとめない層（`loose`。300 か所まで）、people に入っていて年のある場所を年の順に `L.polyline`（赤の点線。押せない）、一覧は年の順
- 地図を合わせる（`fitVisible`）：人物が変わったとき・Enter・「地図で全部見る」・`?q=` で開いたとき。people の場所があればそれだけ、無ければ見つかった全部。`animate: false`、ズームは 12 まで。合わせたら、あとから届いた現在地では動かさない

```mermaid
sequenceDiagram
  participant U as 人
  participant P as 画面
  participant M as 地図
  U->>P: 「龍馬」と打つ（250ms 待つ）
  P->>P: personFor → 坂本龍馬
  P->>P: apply（当てはまる場所・見出し・線）
  P->>M: 点をまとめない層へ・赤い点線
  P->>M: fitBounds（ゆかりの場所が全部入る）
```

### 7回目の変更

- 線（`L.polyline`）をやめ、`order`（id → 番号）を `markPerson()` で作る。番号が変わった点だけ `setIcon` し直す。点は `.no`、一覧は題の前の `.no`
- 説明の前後のボタン（`#prev`・`#next`・`step()`）は外した

### 8回目：説明を吹き出しに

- 欄の `#detail` をそのまま `L.popup().setContent(DETAIL)` に入れる（地図が無いときは欄に残る）。閉じると Leaflet が DOM から外すので、部品は `$` が `DETAIL` の中からも引く
- 開く前に `popup` を新しいものに差し替え、`popupclose` が今の吹き出しのときだけ「人が閉じた」として `select(null)`
- 幅は `min(340, 地図の幅 − 90)`、高さは地図の高さ − 70 まで（中を送る）。スマホは開いているあいだ `body.pop-open` で地図を 78vh にして `invalidateSize({ pan: false })`（左上を止めて高さだけ変える。中心を保つと閉じたとき地図が約 110px ずれる。2026-12-19）
- 画像・書き出しが届いたら `popup.update()` で大きさを直す
- 書き出し：`prop=pageimages|extracts&exintro&explaintext&exsentences=3` を画像の名前と同じ1回の問い合わせで取る。260 字で切る。コモンズだけ失敗しても書き出しは出す

### 9回目：メニューを隠す

- Leaflet の部品（`L.Control`、左下）として `#panelbtn` を置く。押すと `body.panel-off` を切り替え、`invalidateSize({ pan: false })`
- CSS：`body.panel-off #panel { display: none }`、パソコンは `#wrap` の列を `1fr` だけに、スマホは `#mapbox` を `flex: 1`（吹き出しで 78vh にする決まりより後に書いて勝たせる）
- ボタンの文字は `apply()`（絞り込みのたび）と切り替えのときに `updatePanelBtn()` で直す。絞っているか＝`visible.length < POINTS.length`
- Leaflet の `.leaflet-bar a:focus` は明るい灰色なので、押したあと字が読めなくなる。`:hover` と同じ暗い色に上書きした
- 隠したことは保存しない（開くたびにメニューを出す）

### 10回目：城を増やす・記事の無い場所

- `build_history_castles.py`：`infobox_articles()` が `list=embeddedin`（Template:日本の城郭概要表）で記事を集め、`prop=coordinates|pageprops` で座標と Wikidata の番号を取る。座標が無ければ SPARQL で P625。Wikidata の 6 種類に無いものだけ足し、`in_japan()`（所在地・書き出しに都道府県の名があり、外国の名が無い）で倭城などを外す。少なすぎれば止める（`MIN_INFOBOX`）
- `place_of()`：市町村は 6 字まで、市を先に見る（「郡」を含む市は郡山・蒲郡・郡上だけ）。昔の国の名が先に来る書き方（「近江国犬上郡（現在の滋賀県彦根市）」）は都道府県の名を探す
- `history_points.tsv` に `source` 列。article か source のどちらかが要る。source は `https://` だけ（`javascript:` を通さない）。`points.js` には `src` として出す
- 画面：`p.wiki` が空なら `#d-wiki` を隠し、画像・書き出しの問い合わせをしない（もとから `showImage` が `!p.wiki` で戻る）。`p.src` があれば `#d-src`

### 11回目：文化の人物・同じ年の順

- `history_points.tsv` に `md` 列（月日 MMDD、任意）。`points.js` に `md`、並べる鍵は（年, md, id）。画面の `byYear` も同じ
- 人物の印（`people`）は、その人物の出来事の年を持つ場所だけ。年が別の出来事のもの（城の築城年など）は印を付けず、説明に名前を書く（言葉の一致で探すと出るが、番号は付かない）
- 別名は2字でも他の人に当たる（「賢治」＝柳本賢治、「武蔵」＝武蔵国）。下の名前だけの別名は、別の人の名字が前に付くと別人（「武田信長」「南部信長」）。前が漢字のときは当てない（`nameIn`）。本人の別の書き方（「木下秀吉」）は別名に足す。別名を足したら、印の無い場所に別名だけで当たらないかを見る

## 当てはまる場所が無いとき（5回目）

- 見えている範囲に無いだけ（全体ではある）：「地図に見えている範囲にはありません。全体では N か所」＋「地図で全部見る」
- 全体でも 0：種類・年代・言葉のうち絞っているものごとに、それだけ外したときの数を数え（`matches(p, over)`）、理由と戻すボタンを出す。どれを外しても 0 なら「絞り込みをすべて戻す」

## 説明の画像（5回目）

```mermaid
sequenceDiagram
  participant P as 画面
  participant W as ja.wikipedia.org API
  participant C as commons.wikimedia.org API
  P->>W: prop=pageimages&piprop=name（記事の代表画像の名前）
  W-->>P: pageimage
  P->>C: prop=imageinfo&iiurlwidth=480&iiprop=url|extmetadata
  C-->>P: 縮小画像の URL・作者・ライセンス
  P->>P: 画像と「画像: 作者／ライセンス（ウィキメディア・コモンズ）」
```

- どちらも `origin=*`（ログインなしの CORS）。1 回 8 秒で打ち切る（AbortController）
- 記事ごとに結果を覚える（「画像なし」も）。通信の失敗は覚えない
- 出さないもの：代表画像が無い・svg（地図や紋の図）・場所の印を載せるための白地図や地形図（名前が `…_topographic_map`・`…_relief_location_map`・`Map_of_…`・`Location_map_…` など。`LOCATOR_MAP`。記事に写真が無いとこれが代表画像になり、78 か所で何も写っていない地形図が出ていた。2026-12-26）・コモンズに無い（`missing`）・縮小画像が `upload.`／`thumb.wikimedia.org` の外
- 画像は切らない（2026-12-26）。幅は吹き出しの幅まで、高さは PC 170px・スマホ 120px までで、縦横の比のまま縮めてまん中に置く（`object-fit: cover` で上下を切っていて、縦長の人物の写真は顔が切れて胴だけになった）
- 作者欄は HTML なので DOMParser で字だけにする（スクリプトは動かない）。同じ字が2度続くものは1つに、「Unknown author」は「作者不明」
- 待つあいだに別の場所が選ばれたら、古い返事は捨てる

## この場所へ行く（6回目）

- `routeUrl(p)` = `https://www.google.com/maps/dir/?api=1&destination=` + 緯度,経度。説明の `#d-route` と札の `a.pop-route`（`target="_blank" rel="noopener"`）。札の HTML に入れるときは `esc` を通す

### 12回目：戦いを集める（tools/build_history_battles.py）

```mermaid
sequenceDiagram
  participant T as 道具
  participant W as 日本語版 Wikipedia
  participant Q as Wikidata SPARQL
  participant F as ファイル
  T->>W: Template:Battlebox を使う記事（embeddedin。2,000 件未満なら止める）
  T->>W: 座標・Wikidata の番号（50件ずつ）
  T->>Q: 座標（P625）・日付（P585・P580）（200件ずつ）
  T->>T: 座標が日本のあたり（JP_BOUNDS）で、朝鮮半島・中国・沿海州の線の外
  T->>F: 概要欄の控え（.part に書いてから入れ替え）
  T->>W: 控えに無い記事の本文
  T->>T: 場所・書き出しに外国の名が無い。出来事・城の表と同じ記事は外す
  T->>F: tools/history_battles.tsv（150 件未満なら書かない）
```

- 城を集める道具の部品（`clean`・`year_of`・`place_of`・`sparql`・`known_titles`）を使い回す
- 日本かどうかは座標で見る（`abroad_coord`）。日本の戦いの記事は場所が昔の国名だけ（「越前国一乗谷」）のことが多く、城と同じ「都道府県の名がある」では半分近くを落とした
  - 朝鮮半島：北緯 34.8 度より北で東経 130.2 度より西／北緯 33.9 度より北で 129.15 度より西（対馬は 129.2 より東）
  - 済州島・中国：北緯 30 度より北で東経 128 度より西（五島は 128.6 より東、与那国は北緯 24 度台）
  - 沿海州・満洲：北緯 41 度より北で東経 139.2 度より西（北海道は 139.3 より東）
- 場所の欄から都道府県＋市町村が取れなければ、場所の欄を 20 字まで（同じ行の次の項目 `|result=` は切る）
- 説明：年月日。勢力1（指揮官 2 人まで）と勢力2（同）の戦い。結果：…。文末の「。」を重ねない
- 画面：`battles.js` を城と同じように読み、種類は `battle`（古戦場）。来なければ出来事と城だけで動く

### 13回目：旅の道すじ（おくのほそ道）

```mermaid
flowchart LR
  TSV["history_points.tsv<br>芭蕉の場所（1689年・月日 md）"] --> B["build_history_points.py<br>TRIPS（人物・年・月日の幅）<br>check_trips"]
  B --> JS["points.js の trips"]
  JS --> M["history.js<br>人物で探したとき drawTrips"]
  M --> L["線（polyline）＋向きの矢印<br>#trip-note に意味を書く"]
```

- 旅は `TRIPS`（`person`・`name`・`year`・`from`〜`to` の月日・`label`）で決める。旅の場所は「その人物の印があり、その年で、月日が幅の中」の点。並びは点の並び（年・月日・id）と同じ
- `check_trips`：人物が `PEOPLE` にいる／場所が 2 か所以上／隣どうしが 250 km 以内（座標や月日の打ち間違いを拾う）。どれかに引っかかれば書き出さない
- 画面：人物で探したとき（`state.person`）だけ、見えている点（年代・種類の絞り込みのあと）で線を引く。2 か所より少なければ引かない。矢印は区間の中ほどに、投影した平面の角度で回す（メルカトルなので縮尺で変わらない）。近すぎる区間（ズーム 10 で 8px 未満）は省く
- 前の「年の順の点線」（7回目に外した）とは別物：1 つの旅の中だけを結ぶ。線の意味（旅の名前・日付・直線で結んだもので実際の道でない）を見出しの下に書く
- 日付は曾良旅日記（同行した曾良の日記）を元にした行程（萩原恭男・杉田美登『おくのほそ道の旅』による行程図）を正とし、本文の日付と違うところ（羽黒山 本文 6/5・日記 6/3 など）は日記に合わせた

### 14回目：テーマ・探し方の案内・トップの入口

```mermaid
flowchart LR
  B["build_history_points.py<br>THEMES（id・種類・名前・別名・年・説明・ids・trips）<br>check_themes"] --> JS["points.js の themes"]
  JS --> M["history.js<br>themeFor（名前・別名とぴったり同じ）<br>?theme=id → 名前で探す"]
  M --> R["matches：テーマの ids だけ<br>番号：ids の順<br>線：trips の旅"]
  JS --> T["top.js：テーマのカード・すべての人物・時代"]
```

- テーマは `state.q` に名前を入れて探すのと同じ扱い（人物と同じ仕組み）。アドレスは `?q=戊辰戦争`。`?theme=boshin` は開いたとき名前に置き換える。無い id は無視
- 人物とテーマの名前が重なるときは人物が先。`check_themes` で、人物の名前・別名と同じテーマの名前を止める
- `check_themes`：id は小文字の英字／種類は旅・戦争・出来事／説明 90 字まで／場所は 3 か所以上・重ならない・実在する（城と戦いの Wikidata の番号を含む。戦いの表を作り直して消えたら止まる）／旅が TRIPS にある／テーマどうしの名前が重ならない
- 番号はテーマの ids の順（同じ年の戦いは年だけでは並ばないため）。年代で絞ると残った場所で 1 から振り直す。一覧もこの順
- 旅の場所は「人物・年・月日の幅」で決まる（城の点は人物の印を持たないので、旅の場所は出来事の表に年と月日つきで置く）。城の記事は出来事の表で使えない（城の表と二重になる）ので、城の場所の点は記事を旅の記事（「中国大返し」）にし、座標は城の記事の値を手で写す
- 探し方の案内 `#guide`：検索欄が空のときに押すと開く。テーマを選ぶか、Esc・外を押す・打ち始める・× で閉じる。スマホ（760px 以下）は `position: fixed; inset: 0`
- 候補 `#suggest`：人物・テーマ・場所（題に言葉を含む）の 3 つに分け、5 件ずつ。場所を押すとその場所を選ぶ
- トップ：人物 10 人は HTML に書く（データが来なくても使える）。すべての人物・テーマのカード・時代は top.js がデータから作る。データが来なければその欄は隠れたまま

## 異常系の対処

| 起きること | 対処 | テスト |
|---|---|---|
| 背景の地図（OpenStreetMap）が来ない（5xx・つながらない） | 1枚も来ないまま 6 枚失敗したら「背景の地図を読み込めません。点と一覧はそのまま使えます」と出す。点・一覧・説明は動く | H10 |
| Leaflet・markercluster（CDN）が来ない | `window.L` が無ければ地図を作らず、「地図を読み込めませんでした」と出す。一覧（全体から 150 件）・絞り込み・説明・前後は動く。markercluster だけ無ければ、まとめずに普通の層で出す | H11 |
| 出来事のデータ（points.js）が来ない・壊れている | 「データを読み込めませんでした」と出して、そこで止める。エラーで落ちない | H12 |
| 城のデータ（castles.js）だけ来ない | 出来事だけで動く | H12 |
| 戦いのデータ（battles.js）だけ来ない | 出来事と城だけで動く | H12 |
| 戦いを集める道具：概要欄を使う記事が 2,000 件未満・日本の戦いが 150 件未満 | 取り損ねとみなし、表を書かずに止める | B2 |
| 作る道具：戦いの表の間違い（qid・座標・年 500〜1945 の外・空・出来事や城との重なり・150 件未満） | 1つでもあれば書き出さない | B1・B2 |
| アドレスの `#p=` がおかしい | 形（`[\w-]+`）と実在する id の両方に合うときだけ使う。合わなければ無視して普通に開く | H8 |
| アドレスの `?cat=`・`?era=`・`?from=`・`?to=` がおかしい | 実在する種類・時代、整数の年だけ使う。無ければ全部で開く | C4 |
| 絞り込みで選んだ点が消えた | 説明を閉じ、`#p` を消す | H6 |
| 年代で絞ると年の分からない城が消える | 隠れた数を年表の下に出す | Y1 |
| つまみを入れ替わる向きに動かした | 動かした側がもう一方を押す | Y2 |
| トップで points.js・castles.js が来ない | 数は HTML に書いた値のまま。地図へのリンクは使える | T4 |
| トップの背景の画像が来ない | 黒地のまま、文字とリンクは読める | T4 |
| 作る道具：Wikipedia・Wikidata が 429・5xx | 3回（5・15・45秒あける。`Retry-After` があればそれに従う）やり直す。だめなら例外で止め、書き出さない | D6 |
| 城を集める道具：SPARQL が 429・5xx・つながらない | 3回（10・30・60秒。`Retry-After` があればそれ）やり直す。1回は 120 秒で打ち切る。だめなら止める | K4 |
| 城を集める道具：返事が少なすぎる（1,000 件未満） | 取り損ねとみなし、表を書かずに止める | K4 |
| 城を集める道具：途中で止まった | 概要欄の控えは `.part` に書いてから入れ替える。次に動かすと控えの分は問い合わせない | — |
| 作る道具：つながらない・遅い | 1回の問い合わせは 30 秒で打ち切る。やり直しは上と同じ | D6 |
| 作る道具：表の間違い（時代・年・座標・重複・空・長すぎ） | 全部の行を検査して一覧で出し、1つでもあれば書き出さない | D4 |
| 作る道具：城の表の間違い（qid の重複・座標・年 600〜1900 の外・空・名城の印・出来事との重なり・1,000 件未満） | 同じく、1つでもあれば書き出さない | K2 |
| 作る道具：記事が無い・座標が 20 km を超えて離れる | 止める。2〜20 km は警告にして、人が確かめる | D5 |
| 作る道具：城の年が Wikidata の創設と 15 年より離れる | 警告（説明に書いた出来事の年か、人が確かめる） | D5 |
| 作る道具：`--fill` で埋められない（記事が無い・座標が無い・coord_article が空） | 埋められた分は表に書き、埋められない行を挙げて止める | D7 |
| 説明の画像：Wikipedia・コモンズが 5xx・JSON でない・8 秒で返事が無い | 画像を出さないだけ。説明・前後は動く。失敗は覚えないので、次に選んだときにまた試す | I4〜I6 |
| 説明の画像：作者欄に HTML・スクリプト | 字だけにする | I1 |
| 説明の画像：ウィキメディアの外の URL | 出さない | I7 |
| 当てはまる場所が 0 件 | 理由と戻すボタンを出す | Z1〜Z4 |
| 作る道具：表に `PEOPLE` に無い人物・場所の無い人物 | 止める | D5 |
| 位置情報を断られた・分からない・時間切れ | 開いたときは黙って日本全体。ボタンでは理由を出す | G5 |
| 位置情報の仕組みが無い端末 | 開ける。ボタンで「使えません」と出す | G6 |
| 現在地が日本の外 | 点だけ出し、地図は動かさず知らせる | G4 |
| 現在地が届く前に人が地図を動かした | 寄らない | G7 |

- 作る道具は手で動かすものなので、cron・常駐は無い
- 問い合わせは 40〜50 件ずつまとめ、2 秒あけて送る（Wikimedia の決まり）。User-Agent に連絡先（サイトの URL）を書く


## 15. 戦いの布陣と動き（2026-12-23）

```mermaid
flowchart LR
  J["tools/history_scenes.json<br>（手で書く：場所・隊・場面）"] --> B["tools/build_history_scenes.py<br>検査 → 場面ごとに全部の隊を引き継ぐ"]
  P["history/points.js・battles.js"] -.id とテーマを確かめる.-> B
  B --> S["history/scenes.js<br>window.HISTORY_SCENES"]
  S --> U["history/map/scenes.js<br>描く・送る"]
  H["history/map/history.js"] -- "hist:select・hist:theme の知らせ<br>HISTORY_MAP（map・select・layers）" --> U
```

| 部品 | 役目 |
|---|---|
| `tools/history_scenes.json` | 場面の組（id・名前・日付・説明・出典・2 つの軍・場所・隊（`short` 名字・`flag` 旗の 1 字）・地図を合わせる `view`・場面）。場面の `routes` は軍の道すじ（軍・場所の並び・名前）。場面は `time`・`title`・`text`（200 字まで）と、変わったところだけ：`at`（場所）・`from`（矢印の出発点）・`via`（通った所）・`status`（idle 動かない・turn 寝返り・rout 敗走・dead 討死・gone 退いた）・`attacks`（攻める矢印）・`toward`（その場から向きだけ）・`view`（合わせる範囲に足す場所） |
| `tools/build_history_scenes.py` | 検査（無い場所・隊・ありさま、日本の外・戦場の中心から 60 km 超、出典の無い場所・http、長すぎる文、1 つ目の場面に場所の無い隊、地図に無い場所・テーマ、使っていない場所、id の重なり、軍が 2 つでない）。1 つでもあれば書かずに終了コード 1。通れば場面ごとに全部の隊の `[場所, ありさま, 軍]` を書き出す。寝返ったら軍を相手に替え、idle・turn・rout・dead・gone は次の場面に引き継ぐ。fight は攻める矢印の両端から決める |
| `history/map/scenes.js` | 入口のボタン（説明・テーマ・案内）、開く・閉じる、場面を描く、アドレス `?scene=&step=` |

```mermaid
sequenceDiagram
  participant 人
  participant S as scenes.js
  participant H as history.js
  participant M as 地図（Leaflet）
  人->>S: 「布陣と動きを見る」
  S->>H: select(null)（吹き出しを閉じる）
  S->>M: ふつうの点の層を外し、場面の層を足す
  S->>M: 場面 1 の動き・攻め・隊を描き、枠に隠れない所へ合わせる
  人->>S: 次へ（ボタン・番号・→ キー）
  S->>M: 描き直す（見えていなければ合わせる）
  人->>S: × ／ 一覧で場所を選ぶ
  S->>M: 場面の層を外し、ふつうの点の層を戻す
```

- 隊の印は旗（のぼり）：竿の根もとが陣の場所（`iconAnchor` は竿の下）。旗は軍の色、字は `flag`（名字の 1 字）。名前はいつも出し、ズーム 14 未満は `short`（名字）、14 以上は姓名（2026-12-24）
- 同じ場所の隊は、旗を横に 22px ずつずらして重ねない
- 場面 1 の大垣城・赤坂からの動きは、隊ごとでなく軍ごとの `routes`（道すじ）1 本ずつ。太い線・区間ごとの向きの矢印・終わりの手前に名前
- 地図は開いたときに 1 回だけ、場面の組の `view`（関ケ原の戦場の陣跡）に合わせる。場面を送っても動かさない（2026-12-24 オーナー指摘「次へを押すたびに表示位置がずれる」）
- 説明の枠：PC は右の欄の上に `position: fixed` で重ねる（上は題の帯の下から）。前・次・番号は文より上。スマホは地図の下に高さ 46% で置き、文は枠の中で送る
- 攻める矢印は、印に重ならないよう両端を 12px 縮める（ズームを変えたら描き直す）
- 隊の印の箱（`.leaflet-marker-icon`）の `position` を CSS で変えない（relative にすると印が流れて並び、ずれた。作っている途中に起きた）
- `history.js` は絞り込みのたびにアドレスを作り直すので、`?scene=`・`?step=` は残す

異常系：

| 起きること | 対処 | テスト |
|---|---|---|
| 場面のデータ（scenes.js）が来ない | 入口のボタン・案内の行を出さない。地図はふだんどおり | S12 |
| 地図の部品（Leaflet）が来ない | 枠の文と前・次は使える（描くところだけ飛ばす） | S13 |
| `?scene=` が無い名前 | 開かず、アドレスから消す | S11 |
| `?step=` が範囲の外・数でない | 1〜最後に丸める | S11 |
| 表の間違い | 作る道具が止める（上の検査） | D14 |

### 15.1 5 つの戦いを足したときの変わった所（2026-12-25）

| 変えた所 | 中身 |
|---|---|
| `tools/history_scenes.json` | 場面の組が 6 つ（関ヶ原・川中島・桶狭間・長篠・山崎・大坂夏の陣）。`sources` は `{url, name}` の並び（画面にこの名前でリンクを出す。前はアドレスから名前を決めていて、関ヶ原の 2 つしか名前が出なかった）。`points`：同じ戦いの 2 つ目より後の点の id（大坂の「天王寺・岡山の戦い」）。場所の `label: "left"`：その場所の隊の名前を旗の左に出す |
| 陣の場所の出典 | `wiki`（Wikipedia の記事名。座標はその記事のもの）か `src`（https）。`src` は岐阜の旅ガイドのほか、OpenStreetMap の点（`https://www.openstreetmap.org/node/…`） |
| `tools/build_history_scenes.py` | 検査に、出典が `{url（https）, name}` であること・`points` が地図のデータにあること・`label` が left だけであること を足した |
| `history/map/scenes.js` | `forPoint` が `points` も見る。出典の名前はデータのまま出す。同じ場所の隊は旗を横に、名前を最後の旗の右に縦に並べる（`unitIcon(u, v, k, n)`）。`label: "left"` の場所は名前を右寄せで旗の左に |

異常系は 15 章のまま（データが来ない・地図が無い・無い場面の名前）。足した検査 3 つは、通らなければ書かずに終了コード 1。

