# Issue #6　公開状態から次回採番値を識別する入力列

基準 11b3674c7b534bd2929f54e97d118e26453dc1db、契約 v4 の SHA-256 は
`af3d4d840a0f3d37381a8a8fbb2d5d74ed3dfb3ca37d901ef4a9e8920a3bea27`。

**v4 の直列モデルでは、公開状態から選んだ高々2イベントで次回採番値を識別できます。** 旧失敗だけで値が壊れる変異は #5 後の回帰と一律追加で見逃し、状態別追加で検出しました。#5 の手動実験の1列でも同じ2変異を検出できます。

## 入力の選択と保証

|公開 state|追加入力（左から順）|
|---|---|
|Authenticated|TokenExpired|
|Unauthenticated|LoginSucceeded → TokenExpired|
|Refreshing|RefreshSucceeded(pendingRequestId) → TokenExpired|

v4 の遷移表で、後二者の最初のイベントは採番値を保存して Authenticated に移す。ここで TokenExpired は通常値 n なら RequestTokenRefresh(n) を出し、枯渇なら Effect なしで RequestIdExhausted を返す。異なる通常値は ID で、通常値と枯渇は要求と拒否で分かれる。最大値自体も発行可能。この写像は単射で、選択に隠れた値も変異条件も使わない。後二者では1イベントで採番に至る遷移がない。

- 非待機の2状態では、初期値の指定や要求完了で異なる通常値に到達できる。最大値を発行し、成功または失敗で待機を解けば両状態で枯渇にも到達できる。
- 正常な Refreshing(p) の次回値は p+1（p が最大なら枯渇）に一意に決まる。同じ p で値が違う正常な2状態は到達不能。採番値だけが破損した状態を加えても、以後 v4 に従えば上の識別が成立する。待機 ID の欠落や非待機中の pending はモデル外。
- 任意の実装には拡張できない。例えば旧応答で値を壊し、一致する成功時に p から正しい値を再計算すれば、今回の観測では途中の破損は見えない。

## 実験

#5 後の全回帰を維持。#5 と同じく別 ID の待機中、過去の RequestTokenRefresh で発行済みの ID に対する応答を旧応答とした。未発行 ID や待機なしの重複応答は除外。Oracle の公開 Trace から該当箇所ごとに直後までを切り出し、同じ接頭列に一律 TokenExpired または表の入力を追加した。全9件が Refreshing で、一律追加は無視された。境界は初期値 M−1（M = Int64.max）でログイン、期限切れ、成功(M−1)、期限切れ、旧成功または旧失敗(M−1) とした。

Swift の隔離コピーで、無視される応答の ID が pending より小さいとき nextRequestId だけを1に戻す変異（小）と、さらに RefreshFailed を条件に加える変異（失敗限定）を比較。契約、Oracle、通常実装、Trace 形式は維持した。

|群|列|総ステップ|うち追加入力|通常 Swift / Kotlin 不一致列|小|失敗限定|
|---|---:|---:|---:|---:|---:|---:|
|基準|19627|94883|0|0 / 0|1|0|
|一律|9|65|9|0 / 0|0|0|
|状態別|9|74|18|0 / 0|9|5|
|境界・一律|2|12|2|0 / 0|0|0|
|境界・状態別|2|14|4|0 / 0|2|1|

右2列は Oracle 不一致列数。各追加群は単独集計で、基準に併走させる費用は接頭列の再生を含む総ステップ分。2回の実行で時間を除く summary.json が一致した。

### 最初の差（0始まり）

- 基準の小は canceled-success-after-logout-new-request の step 8。状態別の小は a05-00850-at-4、失敗限定は a05-00852-at-4 の step 6。いずれも旧応答、待機中の正しい成功まで一致し、TokenExpired で pending と要求 Effect の ID が期待3、実測1。4回目の待機中に旧失敗を受ける列では step 10 で期待5、実測1。
- 境界・状態別の小は旧成功列から、失敗限定は旧失敗列で step 6 に差。期待は Authenticated、pending なし、Effect なし、RequestIdExhausted。変異は Refreshing、pending 1、RequestTokenRefresh(1)、拒否なし。一律の両群には差がない。

## 採用判断と未解決事項

状態別9列は初期値とイベントで重複を除くと7列、基準にないものは6列。a05-00852-at-4 と old-failure-after-new-request-at-4 は #5 の独立手動例（初期値1、ログイン、期限切れ、成功1、期限切れ、失敗1、成功2、期限切れ）と同一で、両方とも両変異を検出した。基準への追加検出は失敗限定の1種類。手動7ステップで足りるため、履歴抽出と状態別規則を契約変更に追従させる生成器は手動実験に留め、CI への追加と同種変異の追加は見送る。

ネイティブでの旧応答実験は有限の直列列と Swift の2変異に限る。他の2状態の識別規則は遷移表と Python の代表値テストで確認した。Kotlin 変異、並行履歴、実装が途中で採番値を復元する場合の検出は未検証。

## 再現

Apple Swift 6.4、Corretto 17.0.13、Python 3.12.9。Gradle の依存をキャッシュ済みの環境でリポジトリ直下から実行する。

```bash
export GRADLE_USER_HOME="$PWD/.gradle-home"
python3 -m unittest verification.test_async verification.test_async_translation verification.test_async_counter verification.test_async_probe
bash scripts/async-counter.sh --probe
python3 -m json.tool reports/issue6/summary.json
```

Python は31件合格。群別の input.json と各 runner の出力、summary.json の failed と differences で照合できる。
