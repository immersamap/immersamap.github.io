# ImmersaMap のロゴとアイコン

2026-12-23 作り直し。オーナーの依頼「ImmersaMapのアイコンがダサいです。ロゴと合わせて、作り直してもらえませんか？Geminiで作成でよいかと思います」。
Gemini で 3 案（ピン・重ねた地図・三つ折りの地図）を作って比べ、オーナーが「C（三つ折りの地図）」を選んだ。

## 形の意味

- 三つ折りの地図：地図のサイトであること
- 左の面の等高線：古地図・昔の姿
- 真ん中の赤い点：見たい場所
- 色はトップと同じ：金 `#C9A46A`・朱 `#C8483A`・紺 `#0D1015`

![3 案の比べ](images/logo_concepts_20261223.png)
![大きさごとの見え方（上が前、下が今）](images/logo_sizes_20261223.png)

## ファイル

| ファイル | 使う所 |
|---|---|
| `images/logo_mark.svg` | ヘッダーのロゴ（背景なし）。`index.html`・`en/index.html` に中身をそのまま書いている |
| `images/logo_icon.svg` | 紺の角丸の背景つき。`legal.html` のロゴと、`favicon.png`（192px）・`favicon.ico`（16・32・48px）の元 |

- Gemini の絵は画素の絵で、16px にするとぼやけるので、形をまねて SVG で描き直した（Gemini の絵はそのまま使っていない）
- 作り直すときは SVG を直し、Chromium で 512・192px に書き出し、Pillow で ico にする
- 歴史地図（`/history/`）のロゴ（城の形）は別のもので、変えていない
- SNS の共有画像（`ogp.png`・`ogp_en.png`）は変えていない

## 出どころ（Gemini の下書き）

| 項目 | 値 |
|---|---|
| 作ったもの | Gemini アプリ（gemini.google.com・無料プラン）、共有モジュール `gemini_web_image` |
| 日時 | 2026-12-23 23:16（日本時間） |
| 大きさ | 1024×1024 |
| 下書き | `images/logo_concept_gemini_20261223.png` |
| プロンプト | Minimalist flat vector app icon, square, centered single symbol, bold simple shapes that stay readable at 16 pixels, deep navy background (#0D1015), muted gold (#C9A46A) as the main color with one small vermilion red (#C8483A) accent, no text, no letters, no gradients, no 3D, no shadows, generous margin. Symbol: a folded paper map with three zigzag panels seen from the front; the left panel shows thin old-map contour lines, the other panels are plain gold; a small red location dot on the middle panel. |
