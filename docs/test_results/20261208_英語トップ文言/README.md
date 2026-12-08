# 英語トップの海外ボタンの文言（2026-12-08）

## 何を直したか

英語トップの海外ページへのボタンが「Europe & Japan」になっていた。海外のページには台湾も入っているので、オーナーから「違和感がある」と指摘があった。

| 場所 | 前 | 後 |
|---|---|---|
| 英語トップのボタン | Europe & Japan | Japan, Taiwan & Europe |
| 英語トップの説明（meta・OGP） | Prototype for Europe too. | Prototype for Taiwan and Europe too. |
| 英語トップの注記 | For Europe, try … | For Taiwan and Europe, try … |
| 英語トップの FAQ（画面・構造化データ） | Aerial photos of some European places … | Aerial photos of Taiwan and some places in Europe … |
| 英語の海外ページの題名（title・og:title） | … of Europe and Japan | … of Japan, Taiwan and Europe |

並びは海外ページの説明文（Japan, Taiwan and Europe）にそろえた。

文字が長くなり、320px 幅ではボタンが 16px はみ出した。そこで幅 760px 以下では、このボタンだけ字の間と左右の余白を少し詰めた。

```mermaid
flowchart LR
  T["英語トップ /en/"] -->|"Japan, Taiwan & Europe（prototype）"| O["/en/overseas/"]
```

## 確かめたこと（file:// で実行）

| テスト | 結果 |
|---|---|
| release_pages_check | 57/57 PASS（2件追加。古い文言では E1 の追加分が FAIL になることも確かめた） |
| top_page_check | 79/79 PASS |
| overseas_prototype_check | 222/222 PASS |
| overseas_lost_places_check | 109/109 PASS |

## 画面写真

| PC 1280px | スマホ 375px | スマホ 320px |
|---|---|---|
| ![](pc.jpg) | ![](phone.jpg) | ![](narrow.jpg) |

※ 320px では見出しと説明文の右端が少し切れる。これは前からあったもので、今回の変更とは関係ない。
