# Issue #5　旧応答の後に次回採番値の破損が見える時点

仮説を支持する。旧応答と正しい応答の直後まで全観測値が一致し、次の要求で初めて ID の再利用が見えた。
通常の Swift と Kotlin には今回の不具合を観測しなかった。

## 条件と再現

基準 38a4f150331720162d3e555234b63ea50b6682c7、仕様 v4 の SHA-256 は
`af3d4d840a0f3d37381a8a8fbb2d5d74ed3dfb3ca37d901ef4a9e8920a3bea27`。
変更は実験・テスト・記録と回帰入力の延長。Apple Swift 6.4、Corretto 17.0.13、Python 3.9.6。

```bash
export PATH=/usr/bin:$PATH GRADLE_USER_HOME="$PWD/.gradle-home"
python3 -m unittest verification.test_async verification.test_async_translation verification.test_async_counter
bash scripts/async-counter.sh
python3 -m json.tool reports/issue5/summary.json
bash scripts/async-verify.sh reports/issue5/regression
```

Swift パッケージの一時コピー2つで、応答を無視する guard 内に待機 ID が存在し、
応答 ID が待機 ID より小さい場合（smaller）、または異なる場合（mismatch）に
`nextRequestId = 1` だけを挿入した。発火位置は変更条件と入力・直前の待機 ID から特定した。
通常版と同じ低レベル Trace を [#4](async-id-comparison.md) の run_group で全ステップ照合した。
終了値は測定の成否を示す。群別の入力・実出力・終了値は reports/issue5/ の各群に保存し、
summary.json に不一致列数 failed、各列の最初の差 differences、履歴別の到達・観測列数 coverage を記録する。

## 実測

Oracle の各列で過去の RequestTokenRefresh に現れた ID を記録し、待機中に異なる ID の応答が来た時点で分類した。
各区分は同じ列を一度だけ数え、右側はその後に新規要求または RequestIdExhausted が出た列数。
末尾4列は Oracle 不一致列数。

|群|列|ステップ|発行済み旧 ID 到達/後続観測|未発行小 ID|未来 ID|Swift|Kotlin|smaller|mismatch|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|baseline|19627|94882|9/0|0/0|561/2|0|0|0|2|
|fixed|2|8|0/0|2/0|0/0|0|0|0|0|
|search|128|1152|128/0|0/0|0/0|0|0|0|0|
|independent|1|7|1/1|0/0|0/0|0|0|1|1|
|logout|1|9|1/1|0/0|0/0|0|0|1|1|

延長分を除いた baseline は #4 の回帰保存入力とバイト一致。[#3](async-translation.md) の fixed / search は
#4 の保存入力と JSON として一致。fixed の ID 1 と 101 はそれぞれ待機 4 と 104 より小さいが列内で未発行。

## 最初の差（step は 0 始まり）

- baseline の mismatch の最初は a05-00905。LoginSucceeded → TokenExpired → RefreshSucceeded(2)
  → RefreshSucceeded(1) → TokenExpired。step 2 の未来 ID で発火し、step 4 で待機 ID と要求 Effect の ID が期待 2、実測 1。
  a05-01003 は step 2 が RefreshFailed(2) で同じ差。smaller は両方を通過した。
- independent は初期 ID 1 で LoginSucceeded → TokenExpired → RefreshSucceeded(1) → TokenExpired
  → RefreshFailed(1) → RefreshSucceeded(2) → TokenExpired。
- logout は canceled-success-after-logout-new-request の LoginSucceeded → TokenExpired → Logout → Logout
  → LoginSucceeded → TokenExpired → RefreshSucceeded(1) → RefreshSucceeded(2) に TokenExpired を追加した。

追加2列の前半は全版一致。下表の全行で rejection は null。ID は待機と RequestTokenRefresh の両方で同じだった。

|independent / logout|入力|通常両版と Oracle|Swift 両変異|
|---|---|---|---|
|4 / 6|旧失敗 / 旧成功（発火）|Refreshing、待機 2、Effect なし|同左|
|5 / 7|成功 2|Authenticated、待機なし、Effect なし|同左|
|6 / 8|TokenExpired|Refreshing、ID 3|Refreshing、ID 1|

## 回帰判断と限界

両列で同じ変異を検出したため、通常回帰は既存 logout 列に1イベントだけ追加した。長さ 0〜5 の網羅群は維持した。
独立列は手動実験に残す。旧失敗だけで壊れる変異までこの延長で検出できるとはいえない。
Python 29 テスト合格。延長後 19,627 列、94,883 ステップで両版の仕様照合と直接比較が合格した。

低レベル Trace に次回値は含まれない。Swift 単体テスト testStaleRepliesAfterRefreshingLogoutCannotAffectNewRequest は
nextRequestId を直接検査し、Managed は snapshot に次回値を含む。今回は両経路で変異を実行していない。
枯渇拒否の集計は Python 単体テストで確認したが、旧応答後に枯渇するネイティブ列、並行履歴、任意長での保存性は未検証。
