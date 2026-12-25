# 城下町の図（試作）設計

仕様: `docs/spec/history_town.md`

## 1. 作り

```mermaid
flowchart LR
  J[tools/history_towns.json<br>手で書く] --> B[tools/build_history_towns.py<br>検査して書き出す]
  B --> D[history/town/towns.js<br>window.HISTORY_TOWNS]
  D --> P[history/town/town.js]
  H[history/town/index.html・town.css] --> P
  P --> L[Leaflet 1.9.4]
  L --> O[OpenStreetMap の絵]
  L --> G[国土地理院の空中写真]
```

ビルド・npm なし。`towns.js` は手で直さない。

## 2. データ

```mermaid
classDiagram
  class Town { id; name; title; era; view[[南,西],[北,東]]; intro; about[]; sources[]; layers[]; features[] }
  class Layer { id; name }
  class Feature { id; layer; name; type(point|line|area); text(200字まで); src{url,name}; approx?; label?; shift? }
  class Point { at[緯度,経度]; mark(1字) }
  class Line { path[][] }
  class Area { ring[][] }
  Town "1" --> "*" Layer
  Town "1" --> "*" Feature
  Feature <|-- Point
  Feature <|-- Line
  Feature <|-- Area
```

- `view`：開いたときに合わせる範囲（城と町人の町）。動かせる範囲は、全部の印・線が入る範囲を画面で計算する。
- `approx`：ずれのある線・境目。名前か説明に「目安」が無いと道具が止まる。
- `label`：名前を線（印）のどちら側に出すか。`shift`：すぐ隣と重なる印を px でずらす量（20px まで）。
- `mark`：印の字。`門櫓堀殿丸武札鐘寺社` のどれか（道具が見る）。

### 場所の決め方（川越）

| もの | やり方 |
|---|---|
| 通り | OpenStreetMap の道のつながりの上で、町の端と端を最短でたどった点の列（Wikipedia の町の説明の端：札の辻・西大手門・高沢橋・東明寺橋・仲町交差点） |
| 碑・寺社 | OpenStreetMap の点、面は中心 |
| 城の範囲・土塁 | 迅速測図（ズーム 17 の絵）に緯度経度の升目を重ね、土塁の線を目で読んだ。東の図幅は、図の中の三芳野神社と今の三芳野神社の差（東へ 0.00017°・南へ 0.00012°）だけ戻した |

## 3. 画面の動き

```mermaid
sequenceDiagram
  participant U as 利用者
  participant P as town.js
  participant M as Leaflet
  U->>P: 開く（?town= ?bg=）
  P->>P: 町を選ぶ（無ければ最初の町＋お知らせ）
  P->>M: 地図を作り view に合わせる（animate なし・上と右を空ける）
  P->>M: 背景の絵・層ごとの印と線
  U->>M: 印を押す
  M->>P: click
  P->>U: 地図の下の端に説明（textContent）
  U->>P: 印の見方を押す
  P->>M: 層を外す／戻す・名前の出し入れ
  U->>P: 背景を選ぶ
  P->>M: 絵の層を取り替える（前の層は外す）
```

- 説明は Leaflet の popup を使わず、地図の上の箱（`#detail`）に `textContent` で入れる。
- 名前（tooltip）は `escapeHtml` を通して渡す。縮尺で出し入れする（通り 15 以上、印 17 以上）。
- 印の divIcon には `position` を変えるクラスを付けない。ずらすのは `iconAnchor`。

## 4. 異常のとき

| 起きること | 画面 |
|---|---|
| `towns.js` が読めない・空 | 「図のデータを読み込めませんでした」。誤りで止まらない |
| Leaflet が読めない | 「地図の部品を読み込めませんでした」。題・説明・印の見方・出典は読める |
| 背景の絵が来ない（配信の障害・圏外） | 印・線・説明はそのまま使える。背景の切り替えも止まらない |
| アドレスの町が無い | 最初の町を開き「その町の図はまだありません」 |
| アドレスの背景が無い | 今の地図 |
| データに HTML が混じる | 字として出る（動かない）。書き出しでも `<` を `<` にする |
| こわれたデータ（出どころ無し・http・範囲の外・層が無い・長すぎ・id の重なりなど） | 道具が止まり `towns.js` を書かない |

外への通信は絵のタイルだけ（ブラウザが読む）。自前の fetch は無いので、タイムアウト・やり直しの処理は持たない。

## 5. 町を足すとき

1. `tools/history_towns.json` の `towns` に 1 つ足す（場所の出どころを 1 つずつ書く）。
2. `python3 tools/build_history_towns.py`
3. `tests/e2e/history_town_check.py`（今は川越を名指ししているので、町ごとの検査を足す）
4. 画面写真で、名前の重なり・印の重なりを見る。
