# ImmersaMap プロジェクト固有ルール

> 共通ルールは `/home/manabu/projects/CLAUDE.md` を参照。ここには本プロジェクト固有の事情のみ記載する。

古地図・空中写真を今の地図に重ねる地図アプリ。素のHTML/JS＋Leaflet（ビルド・npm 無し）、データは Supabase、配信は GitHub Pages（Jekyll）。

| ページ | パス |
|---|---|
| 地図探索（空中写真8世代） | `/map/` |
| 物語追体験（制作途中。`_config.yml` で配信から外してあり、公開サイトでは 404） | `/okunohosomichi/`, `/ryoma/` |
| 海外の空中写真・古地図（試作の表示のまま公開） | `/overseas/`, `/en/overseas/`（JS・CSS は `overseas/` に1つ。写真を残す Service Worker `overseas/sw.js`・`en/overseas/sw.js`） |
| 英語トップ | `/en/`（`/map/` は日本語のまま案内） |
| アメリカの州の紹介（英語・検索の入口） | `/en/overseas/delaware/`・`new-jersey/`・`connecticut/`・`rhode-island/`・`washington-dc/`（`tools/build_state_pages.py` で作る。手で直さない） |
| 日本の歴史地図（試作。ImmersaMap からリンクしない（12-24 オーナー：トップのリンクは不要）。検索には出す（サイトマップにトップと地図。2026-12-22） | トップ `/history/`・地図 `/history/map/`（データは `tools/history_points.tsv` → `tools/build_history_points.py` で `history/points.js`。城は `tools/build_history_castles.py`（Wikidata・Wikipedia）→ `tools/history_castles.tsv` → 同じ道具で `history/castles.js`。戦いは `tools/build_history_battles.py`（Wikipedia の Battlebox）→ `tools/history_battles.tsv` → 同じ道具で `history/battles.js`。どれも手で直さない。背景は OpenStreetMap） |
| 神社の地図（試作。`noindex`・サイトマップに載せない・どこからもリンクしない。オーナーが画面を確かめてから決める。2026-12-24） | `/shrines/`（データは `tools/build_shrines.py`（Wikidata・OpenStreetMap）＋手書きの `tools/shrine_deities.tsv`・`tools/shrine_benefits.tsv` → `shrines/main.js`・`minor.js`・`deities.js`。手で直さない。仕様 `docs/spec/shrines.md`） |

- 公開URL: https://immersamap.github.io/
- リポジトリ: https://github.com/immersamap/immersamap.github.io （Organization `immersamap`／**Public**）

## ⚠ 壊すと困ること

- **`main` への push・マージは、そのまま本番公開**（Pages が `main` を直接配信）。「試しに」の push も即公開になる
- **サイトのファイルはリポジトリ直下から動かさない。** 共通ルールの `src/` 分離は適用しない。HTML・画像・`*.sql` を移すと公開URLが404になり、共有済みリンクも壊れる。ドキュメントは `docs/`（`_config.yml` の `exclude` で非配信）
- 非公開にしたいファイルは `_config.yml` の `exclude` に足す。ただし Public なので**配信されないだけで、GitHub 上では誰でも読める**。秘密の値を置かない
- **`historical_maps_setup.sql`・`schema_v2.sql` を本番に流し直さない。** 前のファイルは insert/update/delete を `true` で許す古いポリシーが残っていて、流すと全開放に戻る。後のファイルはレビュー・購入の表に誰でも書き込めるポリシーを作る。本番の Supabase は閲覧のみ（2026-10-19 ユーザー確認。`schema_v2.sql` は 2026-12-24）
- **書き込み用の編集ページ（`create.html`・`map-editor.html`・`polygon-editor.html`）は配信しない**（`_config.yml` の `exclude`。2026-12-24 オーナー承認）。`robots.txt` の Disallow で隠さない（場所を教えるだけ）。画面に「権限を開く SQL を流して」と書かない
- 各HTMLの `sb_publishable_...` は公開前提の鍵で、漏洩ではない。守りは RLS ポリシー側

## オーナーが決めたこと

- 「誰でも地図を書き込める」機能は、もっと先で検討する。それまで書き込みは開けない
- 広告（AdSense）は一旦見送り（2026-10-19）。再開するときは、Esri の衛星写真（非商用のみ）と今昔マップの埋め込み（1日1000PV 超のページでは不可）の扱いを先に決める
- **ローカルで Web サーバーは立てない**（2026-10-27）。自動テストは HTML を `file://` で直接開いて流す（`tests/e2e/*.py`）。
  ユーザーが画面で確かめるものは、**どこからもリンクしないページ（`noindex`）として公開サイトに置き、直アドレスで見てもらう**。置く前に、既存ページ・`sitemap.xml` を変えていないことを確かめる
- **英語版は `/en/` に置き、言葉はページ（URL）で決める**（2026-10-27）。ブラウザの言葉で自動に切り替え・転送しない（日本語の検索順位が落ちる）。日英のページには canonical と hreflang（ja・en・x-default）を互いに書く
- 日英の組の `x-default` は英語のページ（2026-12-13。日本語でも英語でもない人向け）。アメリカの年を足したら `tools/build_state_pages.py` も直して流し直す
- `/en/` 配下は1階層深い。画像・リンクは相対パスで書き、`tests/e2e/release_pages_check.py` の R1 で確かめる
- フランスの古地図（カッシーニ図・参謀本部図）は、利用条件を IGN に確認できるまで載せない（2026-10-27）

## 作業のしかた

- 地図の描画崩れは目視でしか分からない。変更後はスクリーンショットを取り `docs/test_results/` に残す
- マージ後は必ず公開サイトを開いて確認する（Pages のビルドに数十秒かかる）

## 知っておくこと

- **AI による GeoJSON 自動生成は動いていない**（Supabase の新形式の鍵が JWT でなく Edge Function が止まった）。今は別チャットで GeoJSON を作って手で埋め込む（例 `kawagoe.html`）
- **江戸期の古地図の重ね合わせは断念済み。** 絵図は測量されておらず重ならない。技術で解決しようとしない
- 空中写真は年代ごとにカバー範囲が違う。差は `coverage_polygons` で管理
- 外部サービスの鍵は形式が変わりうる。疎通は鍵の有無でなく実際に1回リクエストして確かめる（2026-06 頃）
- **起動時に外のサービス（Supabase 等）の返事を待ってから画面の操作を動かさない。** Supabase が名前解決できず、/map/ の検索が約7.6秒効かなかった（2026-12-06）
- Leaflet の説明は `bindPopup(関数)` にしない。中身が後から変わるなら `popupopen` で1回 `setContent`（関数だと `update()` のたびに作り直して止まらない。2026-12-06）
- Leaflet で開いたときに地図を動かす（`setView`・`fitBounds`）ときは `animate: false`。アニメーション中の移動は終わりに上書きされ、`flyTo` の duration 0 は途中で止まる。「人が動かしたか」は zoomstart でなく要素の pointerdown 等で見る（歴史地図、2026-12-19）
- 歴史地図の絞り込み（種類・年表・言葉）で地図を動かさない（オーナー要望、2026-12-19）。一覧を「見えている範囲」だけにするときも、言葉で探すときは範囲で切らない（京都を見ながら「出島」が出なかった）
- 歴史地図の自動テストは、OpenStreetMap の絵を画面写真のページのほか無地に差し替える（配信元の利用方針。重い使い方をしない）
- 歴史地図の場所は Wikipedia に記事があるものが基本。記事の無い砦跡などは、国・自治体の資料を `source` 列（https だけ）に書いて1か所ずつ足す。遺跡のデータベース（文化財総覧WebGIS 等）は再配布の許しが確かめられないので写さない（2026-12-19）
- 歴史地図で Wikipedia から場所を集めるとき、日本かどうかを「都道府県の名がある」だけで決めない。戦いの記事は場所が昔の国名（「越前国一乗谷」）だけのことが多く、半分近く落ちた。座標で朝鮮半島などを外し、対馬・五島・与那国が残ることを確かめる（2026-12-20）
- ある場所の出来事は、その場所の説明に足さず、出来事として別の点にする（埼玉古墳群に三成の陣を書いたら「戦として別に」とオーナー指摘。2026-12-20）
- 歴史地図の人物の印（people）は、その人物の出来事の年を持つ場所だけに付ける。番号は場所の年の順なので、築城の年などを持つ場所に付けると、その人の生まれる前が 1 番になる（芭蕉の 1 番が義経の最期 1189年。2026-12-20）
- 歴史地図のテーマ（戊辰戦争・おくのほそ道など）と旅は `tools/build_history_points.py` の `THEMES`・`TRIPS` で手で決める。テーマの場所は戦いの表の Wikidata の番号も使うので、戦いの表を作り直したら `check_themes` が通るか見る。旅の場所は出来事の表に年と月日（md）つきで置く。城の記事は出来事の表で使えない（城の表と二重になる）ので、記事を旅の記事にして座標を手で写す（2026-12-22）
- 歴史地図の戦いの布陣と動き（関ヶ原など）は `tools/history_scenes.json` を手で書き、`tools/build_history_scenes.py` で `history/scenes.js` を作る（手で直さない）。今は 6 つ（関ヶ原・川中島・桶狭間・長篠・山崎・大坂夏の陣）。通説と別の説があるところは文に書く。地図の点のデータを作り直したら、これも流し直して検査を通す（2026-12-23）
- 布陣と動きの陣の場所は、Wikipedia の記事の座標・自治体側の資料・OpenStreetMap の陣跡や碑の点（`src` に点のアドレス、出典の欄に OpenStreetMap）のどれか。**どこにも座標が無い所は、覚えで書かず、印を置かない**（長篠の鳶ヶ巣山砦）。記録に細かい場所が無い隊は、借りた場所の名前に「目安」と書く（大坂夏の陣の幕府方。2026-12-25）
- 布陣と動きに戦いを足したら、同じ場所に何隊もいる場面と、隣の陣が近い場面の画面写真で、名前が読めるか見る（川中島の八幡原で最後の 1 隊しか読めなかった。隣が近い場所は `label: "left"`。2026-12-25）
- テストでリポジトリの中の HTML を数えるときは、`tools`（道具が取ってきたよそのページの控え `tools/.cache`）を外す（H13・R2 が落ちた。2026-12-25）
- 歴史地図の布陣と動きは、場面を送っても地図を動かさない（開いたときに戦場に 1 回だけ合わせる）。前・次のボタンは文より上に置き、位置を変えない（次へのたびにずれるとオーナー指摘。2026-12-24）
- 「開く」処理は、開いたままもう一度呼ばれても壊れないようにする。布陣を開き直すと、隠した層の覚えが空になり、閉じても点が戻らなかった（2026-12-24）
- 地図を決まった場所に合わせる画面（布陣など）を足したら、あとから届く現在地で動かないことを、位置を渡したテストで確かめる（`state.moved`。関ヶ原から東京へ飛んだ。2026-12-24）
- /map/ の起動で、外の返事を待つ `await` のあとに画面の部品の用意を置かない。使い方・共有のボタンが Supabase の返事まで動かなかった（2026-12-24）
- 説明（popup）を開いている印を、縮尺で別の印に取り替えない。Leaflet は印を外すと説明も閉じる（今はない場所のズーム 13。2026-12-24）
- Leaflet の divIcon に付けたクラスで `position` を変えない。`.leaflet-marker-icon` は absolute で置かれ、relative にすると印が流れて並んでずれた（布陣の印、2026-12-23）
- 歴史地図の人物の別名（下の名前だけの「信長」）は、前の字が漢字のとき当てない。「武田信長」の城が「織田信長」で出た。判定を変えたら全員の当たる場所を前後で数える（2026-12-20）
- 歴史地図の人物（「坂本龍馬」で関わる場所をまとめて出す）は、表の `people` 列と `tools/build_history_points.py` の `PEOPLE`（名前→別名）で決める。人物を選んだとき・Enter のときだけ地図を合わせる（2026-12-19）
- 歴史地図の説明は点の上の吹き出し（欄の #detail を popup に入れる）。閉じると Leaflet が DOM から外すので、部品は `document.getElementById` だけで引かない（2026-12-19）
- Leaflet の地図の高さを変えたら `invalidateSize({ pan: false })`。既定は中心を保つので、中身がずれて「勝手に動いた」ように見える（吹き出しの × で約 110px。2026-12-19）
- 歴史地図の説明の画像は Wikipedia・コモンズの API から読む。テストでは差し替えるが、**返事の形は本物を1回見てから差し替える**（縮小画像が `thumb.wikimedia.org` に変わっていて本物で出なかった。2026-12-19）
- 今はない場所のデータ `map/lost_places.js` は手で直さない。`tools/build_lost_places.py` で作り直す（仕様 `docs/spec/lost_places.md`）。海外版 `overseas/lost_places/*.js` は `tools/build_lost_places_overseas.py`（日本の `jp.js` は `map/lost_places.js` から作るので、/map/ のデータを作り直したら `--only jp` も流す）（/overseas/・/en/overseas/ で使う。2026-12-08 本番へ。仕様 `docs/spec/overseas_lost_places.md`）
  - Wikidata のできた年（P571）は空や会社の設立年が多い。Wikipedia の年を先に使い、抜けは `tools/lost_places_extra.tsv` に出典つきで足す（大江戸温泉物語に1930年代の写真が出た。2026-12-07）
- **Leaflet の `bindTooltip`・`bindPopup` に渡す文字は HTML として入る。** 外のデータ（Wikidata の名前など）は必ず `escapeHtml` を通す（説明札だけ通し忘れていた。2026-12-07）
- **海外ページの写真を fetch で読む層（`blankBytes`）は、配信元の CORS が毎回付くか確かめる。** ニュージャージー州の配信は2回目から `Access-Control-Allow-Origin` を付けずに返し、同じタイルが毎回断られた。付かない配信は `blankBytes` を持たせず画像として読む（2026-12-10。調査 9 章）
- 海外ページの Service Worker（`overseas/sw.js`）が受け持つのはアメリカの3ホストだけ。中身の形を変えたら `CACHE` の版を上げる。テストは https が要るのでマージ前は `overseas_photo_cache_check.py --local`（設計 `docs/design/overseas_photo_cache.md`。2026-12-10）
- 海外に州・国を足すときに直す所：`overseas/overseas.js`（範囲の線・年・出典・旗の街）、`overseas/lost.js` の `FILE_OF`、`tools/build_lost_places_overseas.py`（同じ線。流し直す）、`tools/build_state_pages.py`（流し直す）、日英の海外ページの州のリンクと「◯州」の文、対象外のお知らせ（`areas`）と検索向けの説明文（meta・JSON-LD）、英語トップの注記、`sitemap.xml`。新しい国は旗（`FLAGS`）と旗の数のテスト（F1）も。隣の州と線が重なるときは、判定の順（`USA` の並び）で決まる（ウェスタリーがコネチカット州になった。2026-12-24）
- 海外の写真の層の種類は 3 つ：作り置きのタイル（`tile`）、WMS（`wms`）、ArcGIS の ImageServer にその場で絵を作らせる（`image`。ワシントン D.C.）。`image` を足したら `overseas/lost.js` の `probeUrl` も同じ式で頼めるか確かめる。写真の無い所が黒で返る配信は `noData` で透明にしてもらう（2026-12-24）
- WMS を足したら、拡大した画面（ズーム 16〜18）の画面写真でタイルの継ぎ目を見る。ブリュッセルの配信は絵の右と上が欠けて返り、ズーム 15 では細い線、18 では 3 分の 1 が抜けた（広めに頼んで切る `PaddedWMS`。2026-12-24）
- 空の絵の大きさは、頼む大きさ（512px・256px）と配信ごとに違う。画面の `blankBytes` と、今はない場所の確かめ（256px）の `probeBlankBytes` を別に持つ（ブリュッセルは 512px で 5,622 バイト。2026-12-24）
- 海外の写真は、配信元に作り置きのタイル（ArcGIS の `/tile/{z}/{y}/{x}`）があればそれを使う。WMS は毎回絵を作らせるので遅く（1枚 1〜3秒）、ブラウザにも残らない（2026-12-10。調査 9.1）
- **検索の候補（打つたびの問い合わせ）に Nominatim を使わない**（利用規約で禁止）。候補は Photon、Nominatim は Enter のときだけ。入力が変わったら前の問い合わせをすぐ取り消す（前の言葉の候補が遅れて出た。2026-12-07）
- 神社の地図のご利益は 2 種類を分けて出す：神様に一般に言われるもの（`tools/shrine_deities.tsv`）と、神社が公式サイトで掲げるもの（`tools/shrine_benefits.tsv`）。祭神のご利益を「この神社のご利益」と書かない。祈祷の受付の一覧はご利益として拾わない。表に行を足したら `python3 tools/check_shrine_sources.py`（出典のページに言葉が実際にあるかを見る）→ `python3 tools/build_shrines.py`（2026-12-24）
- 地図に種類の違う印を出すときは、色だけ・数 px の大きさの差だけで分けない。形・大きさ・色の 2 つ以上を変え、印の見方を地図の上に出す。画面写真は「崩れていないか」だけでなく「初めて見る人が見分けられるか」で見る（神社の地図の朱 6px と灰色 4px が見分けられないとオーナー指摘。2026-12-25）
- 「API で取れる」と「使ってよい」は別。文化遺産オンラインの解説文はジャパンサーチの API で取れるが、サイトは無断の転用を禁じている。同じ文でも、条件は配っているサイトごとに読む（国指定文化財等データベースは「出典を記載の上、自由に」。2026-12-24）
- Wikidata の所在地（P131）には昔の国・郡（山城国・愛宕郡）も入っている。「市・区・町・村」で終わる名前を先に選ぶ。同じ神社が 2 つ登録されていることもある（神社の地図、2026-12-24）
- Playwright の `page.evaluate` で Leaflet の地図そのもの（`map.setView(...)` の戻り値）を受け取らない。`void` を付ける。点が多い画面で、巨大なものを写そうとしてブラウザが落ちた（`TargetClosedError`。2026-12-24）
- `file://` のテストで、あとから読む JS（`minor.js`）の失敗を作るには、`page.route` でなく script の `src` を書く所を差し替える（神社の地図の E6。2026-12-24）

詳しい経緯・バグの記録は `docs/claude_notes/bugs.md`
