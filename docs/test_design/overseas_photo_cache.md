# 海外ページの写真を残す仕組み（Service Worker）テスト設計

- 対象: `overseas/sw.js`・`en/overseas/sw.js`（設計 [`docs/design/overseas_photo_cache.md`](../design/overseas_photo_cache.md)）
- 自動テスト: `tests/e2e/overseas_photo_cache_check.py`（Playwright・Chromium・`service_workers="allow"`）
- 実行: マージ前 `.venv/bin/python tests/e2e/overseas_photo_cache_check.py --local`、マージ後 `.venv/bin/python tests/e2e/overseas_photo_cache_check.py`（公開サイト）
- 配信元（コネチカット・デラウェア・ニュージャージー）に実際につなぐ。障害は `context.route` で注入し、注入が効いたことも確かめる

```mermaid
flowchart TD
  S1[S1 登録と範囲] --> S2[S2 2回目は配信元に頼まない]
  S2 --> S3[S3 作り置きのタイルも残る]
  S3 --> S4[S4 対象外は残さない]
  S4 --> S5[S5 400 は残さない]
  S5 --> S6[S6 30日より古いもの]
  S6 --> S7[S7 版を上げたとき]
```

| ID | 観点 | 確かめること | 種類 |
|---|---|---|---|
| S1 | 登録 | 日本語・英語のページで Service Worker が入り、ページを受け持つ。範囲はそれぞれ `/overseas/`・`/en/overseas/` だけ | 正常 |
| S2 | 残す | コネチカット 1934年（WMS）を見ると、そのタイルが残る。2回目は配信元（cteco）を全部止めても読み込みの失敗0で出て、1回目の半分より速い | 正常・異常（配信元につながらない） |
| S2 | 注入の確かめ | 止めたまま見ていない場所へ動くと、止める細工が効いて写真が出ない（止めた数が1以上） | 注入の確かめ |
| S3 | 作り置き | デラウェア 1937年（`/tile/`）も残る | 正常 |
| S4 | 対象外 | ニュージャージーの WMS（img.nj.gov）は残さず、1930年はこれまでどおり出る。マドリード（ほかの国）・背景地図は残さない。しまったものに時刻（`x-immersa-cached-at`）が付く | 正常 |
| S5 | 4xx | 400 が返ったタイルは残さない。注入が効いて画面では読み込みの失敗になる | 異常（不正な応答） |
| S6 | 期限 | しまった時刻を 31日前にしたものは、配信元につながらなければそれを出す（失敗0）。つながれば取り直して時刻が新しくなる。画面のエラーなし | 異常（期限切れ・つながらない） |
| S7 | 版 | 入れ直したとき（activate）、古い版 `overseas-photos-v0` は消し、ほかの用途の入れ物は残す | 正常（再起動・更新） |

## ほかのテストとの関係

- `overseas_prototype_check.py`・`overseas_lost_places_check.py` は `file://` で流すので Service Worker は登録されない。念のため `service_workers="block"` で開く（公開サイトで流すときに、`page.route` の障害注入が Service Worker に食われないように）
- 手で確かめること：スマホ（iPhone の Safari）で一度見た場所を、機内モードにして開き直すと写真が出る
