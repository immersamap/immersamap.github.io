# 英語トップの海外への入口を「Around the world」に 確認結果（2026-12-10）

オーナー：「アメリカを入れた形に変える」「World など、地域を特定しない書き方の方が良いのでは」。
「World」だけだと世界中が見られるように読めるので、入口は **Around the world（prototype）** にし、すぐ下の注記に見られる地域を書いた
（Japan, Taiwan, three US states (Delaware, New Jersey, Connecticut) and parts of Europe）。国を足しても入口の文言は直さなくてよい。

- release_pages_check.py 58/58 PASS（E1 の「入口に台湾・ヨーロッパ」を「入口は Around the world」「すぐ下に地域」に置き換えた。仕様が変わったため）
- top_page_check.py 79/79 PASS
- 320px・390px で入口のボタンがはみ出さない
- 別件（前から）：320px では見出し（h1）と右上の「日本語」が右に 23px はみ出して切れる（変更前の main でも同じ）

| 画面 | 写真 |
|---|---|
| PC | ![](20261210e_en_pc.jpg) |
| 320px | ![](20261210e_sp320_en_top.jpg) |
