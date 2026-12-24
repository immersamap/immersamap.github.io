# 海外ページの写真を残す仕組み（Service Worker）設計

- 対象: `/overseas/`・`/en/overseas/`（`overseas/sw.js`・`en/overseas/sw.js`）
- 決めた日: 2026-12-10（オーナーの指摘「画像の表示が遅い。キャッシュできないか」→ 案1「見た写真をブラウザに残す」を承認）
- テスト設計: [`docs/test_design/overseas_photo_cache.md`](../test_design/overseas_photo_cache.md)
- 調べた数字: [`docs/spec/overseas_sources_research.md`](../spec/overseas_sources_research.md) 9.1

## 1. 目的・背景

アメリカの州の写真のうち、配信元に作り置きのタイルが無い年（コネチカット 1934年など）は WMS で頼むしかない。
WMS は1枚ごとに配信元が絵を作るので、画面がそろうまで 5〜7秒かかる。返事に「残してよい」（Cache-Control）が付かないので、
同じ場所をもう一度見ても毎回同じだけかかる。

**一度見た写真をブラウザに残し、2回目からは配信元に頼まずに出す。** 最初の1回は速くならない（それには自分でタイルを作って置く案2が要るが、今回は採らない）。

> **用語** Service Worker：ページの裏で動き、ページの通信を受け取って、残しておいた返事を返せる仕組み。https のページでだけ動く。
> Cache Storage：Service Worker が返事をしまっておく入れ物（ブラウザの中）。

## 2. 構成

```mermaid
flowchart LR
  subgraph ブラウザ
    P[海外ページ<br>overseas.js] -->|写真のタイル| SW[Service Worker<br>overseas/sw.js]
    SW <--> C[(Cache Storage<br>overseas-photos-v1<br>最大1,500枚・30日)]
    P -->|地図・データ・ほかの国| N2[そのまま配信元へ]
  end
  SW -->|しまっていない／古い| D[デラウェア FirstMap]
  SW --> CT[コネチカット CT ECO]
  SW --> NJ[ニュージャージー maps.nj.gov<br>作り置きのタイル]
```

- 受け持つのは**アメリカの州の配信の3つのホストだけ**（`imagery.firstmap.delaware.gov`・`cteco.uconn.edu`・`maps.nj.gov`）。背景地図・今はない場所のデータ・ほかの国の写真には触らない
- **ニュージャージーの WMS（`img.nj.gov`）は受け持たない。** 作り置きを CORS のヘッダー無しで返すことがあり（調査 9章）、
  CORS で取れないと中身の見えない返事（opaque）になる。opaque はしまうと 1枚 7MB 扱いで容量を食うブラウザがあり、CORS で取り直すと同じ絵を2回取って遅くなる
- 範囲は置いたフォルダの中だけ（`/overseas/`・`/en/overseas/`）。`/map/` などほかのページには広げない
  - 英語のページは `en/overseas/sw.js` を置き、中で `overseas/sw.js` を読み込む（Service Worker は置いたフォルダの中しか受け持てない）
- 登録は `overseas.js` の最初で、`https:` のときだけ。`file://`（自動テスト）では登録しない。登録に失敗しても写真は今までどおり出る

## 3. 流れ

```mermaid
sequenceDiagram
  participant P as ページ（img / fetch）
  participant S as Service Worker
  participant C as Cache Storage
  participant D as 配信元
  P->>S: タイルを頼む
  S->>C: 同じアドレスがあるか
  alt あって30日以内
    C-->>S: しまった返事
    S-->>P: すぐ返す（配信元に頼まない）
  else 無い・30日より古い
    S->>D: CORS で頼む（ページの取り消しも伝える）
    alt 200
      D-->>S: 写真
      S->>C: しまった時刻を付けてしまう（50枚ごとに古いものを消す）
      S-->>P: 写真
    else 400・404・500
      D-->>S: 失敗
      S-->>P: そのまま返す（しまわない。次に頼み直せる）
    else つながらない
      S-->>P: 古いものがあればそれ、無ければ元の頼み方で取り直す
    end
  end
```

- 同じアドレスなら、`<img>` で頼んでも（no-cors）`fetch` で頼んでも（cors）同じものを返す。ページの「写真が無い」の見分け（`blankBytes`）は今までどおり中身の大きさで行う
- しまうとき、返事のヘッダーに `x-immersa-cached-at`（しまった時刻）を足す。30日（`MAX_AGE_MS`）を過ぎたら頼み直す（配信元が写真を直すことがある）

## 4. 数・大きさ

| 項目 | 値 | 理由 |
|---|---|---|
| しまう数 | 1,500枚まで（`MAX_ENTRIES`） | 1枚 15〜170KB。多くて 100MB ほど。1画面で 6〜28枚なので、50〜200画面ぶん |
| 古いものを消す | 起動して最初の 1 枚と、そのあと 50枚しまうごと（`TRIM_EVERY`）に、しまった順の古いものから | 毎回数えると遅い。ブラウザは使っていない Service Worker を約 30 秒で止めて数え直しになるので、最初の 1 枚でも整える（50 枚に届かないまま止まり続けると 1,500 枚を超えた。2026-12-24） |
| 期限 | 30日 | 配信元の直しを取り込む |
| 入れ物の名前 | `overseas-photos-v1` | 中身の形を変えたら v2 にする。入れ直したとき（activate）、`overseas-photos-` で始まる古い名前を消す。ほかの名前には触らない |

## 5. 異常系

| 起きること | 対処 |
|---|---|
| 配信元につながらない・時間切れ | しまったものがあれば（古くても）それを出す。無ければ元の頼み方で取り直す（Service Worker が無いときと同じ結果） |
| 配信元の 4xx・5xx（混んだときの 400 など） | しまわずにそのまま返す。ページ側の1回の頼み直し（`retry`）はそのまま効く |
| CORS のヘッダーが付かない | 元の頼み方（img なら no-cors）で取り直し、しまわない |
| ページ側で取り消し（地図を動かした・今はない場所の確かめの時間切れ） | `req.signal` を渡して、配信元への問い合わせも止める |
| Cache Storage が使えない・容量不足（QuotaExceededError） | しまうのをやめて、配信元からの返事をそのまま返す |
| Service Worker を登録できない（古いブラウザ・プライベートモード・file://） | 登録しない。写真は今までどおり出る（`console.warn` だけ） |
| 中身の形を変えたい | `CACHE` の版を上げる。activate で古い版を消す |
| sw.js を直した | ブラウザがページを開くたびに sw.js を確かめ、新しいものを入れる（`skipWaiting`・`clients.claim` ですぐ切り替わる） |
| おかしな sw.js を出してしまった | 直した sw.js を出せば次に開いたときに入れ替わる。受け持つのはアメリカの3ホストだけなので、ほかの写真・地図には影響しない |

## 6. 決まり（ほかのページと合わせる）

- 自動テストの Playwright は `service_workers="block"` を既定にし、この仕組みのテスト（`tests/e2e/overseas_photo_cache_check.py`）だけ `allow` にする（共通 CLAUDE.md。`page.route` が Service Worker の通信に効かないため）
- この仕組みのテストは https が要る。マージ前は `--local`（公開サイトのアドレスへの問い合わせを Playwright が手元のファイルで返す。Web サーバーは立てない）、マージ後は公開サイトで流す
- 障害の注入（配信元を止める・400 を返す）は、注入が効いたこと（止めた数・画面の失敗）も確かめる
