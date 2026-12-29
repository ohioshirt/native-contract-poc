# Issue #7　一時的な更新失敗で資格情報を消さない契約 v5

基準は `7e9a5c5`（契約 v4）。契約 v5 の SHA-256 は
`5297c6b04f871795a3e9ee3c201603ff029af44c5f280de71176da9dcbd9ba68`。

**v5 では、サーバーが拒否したと確認できたときだけ資格情報を消します。** GitHub Actions の verify と、Android エミュレータの全ケースが通りました。iOS シミュレータでも、複数の実行を合わせて27ケースすべてが通りました。

## 契約

|イベント（Refreshing、要求 ID が一致）|次の状態|Effect|pending|
|---|---|---|---|
|RefreshRejected|Unauthenticated|ClearCredentials|なし|
|RefreshUnavailable|Authenticated|なし|なし|

他の状態と旧応答では何も変わりません。RefreshUnavailable の後の TokenExpired は、新しい ID で再試行します。

アプリは通信の結果を次の順に調べ、最初に当てはまったコードを使います。順序の正本は [integration/native-anchors.md](../../integration/native-anchors.md) です。

|順|結果|コード|イベント|
|---:|---|---|---|
|1|状態コードが 5xx（本文は見ない）|server|RefreshUnavailable|
|2|期限切れ|timeout|RefreshUnavailable|
|3|接続の失敗、途中切断|disconnected|RefreshUnavailable|
|4|ステータス行、大きさ、形式のどれかが不正|malformed|RefreshUnavailable|
|5|別の実行、別の要求への応答|wrongCorrelation|RefreshUnavailable|
|6|401 で、本文も正しい拒否|rejected|RefreshRejected|
|6|それ以外（200 の正しい成功を除く）|malformed|RefreshUnavailable|

要求を組み立てられないときは `invalidRequest` で、これも RefreshUnavailable です。不変条件 I10（DeleteAuthority）は、ログアウトなどの正当な原因か、現在の要求への RefreshRejected がない削除を違反とします。

## 変更前の実装が落ちる場所

先に契約、Oracle、形式モデル、評価器、受け入れシナリオを v5 に変え、変更前の Swift と Kotlin を評価しました。v4 の runner は新しいイベント名を拒否するので、比較では2種類の失敗をどちらも v4 の RefreshFailed に置き換えています。

|対象|Swift / Kotlin|Differential|最初の差（0始まり）|
|---|---|---|---|
|同期、1,555列|FAIL / FAIL|PASS|s0060 の step 2|
|非同期、66,454列|FAIL / FAIL|PASS|a03-00025 の step 2|

どちらも期待は Authenticated と Effect なし、実測は Unauthenticated と ClearCredentials です。両 OS が同じように間違うので、Differential だけでは見つかりません。

変更前のアプリの27ケースは、両 OS で同じ判定になりました（実行方法は後述）。

- APP-13 の失敗6種（timeout-current 以外）、APP-03、APP-05 は SEMANTIC_FAIL。最初の違反は I10 で、期待は RefreshUnavailable か RefreshRejected、実測は RefreshFailed。
- APP-15（再試行）は2回目の要求が出ないため INFRA_FAILURE、APP-16（失敗の重複）は同じ理由で INVALID_HISTORY。
- timeout-current は、変更前のアプリが短い期限を受け取れず完了しない（Android は INFRA_FAILURE、iOS は INCONCLUSIVE）。
- 残り16ケースは PASS。

## 変更後

Swift と Kotlin は、互いのソースを見ない別々の担当が変更しました。

|検証|結果|
|---|---|
|同期 1,555列、非同期 66,454列（323,990ステップ）|Swift、Kotlin、Differential とも PASS|
|managed 履歴、同期・非同期の TLC|PASS|
|検証器と統合評価器のテスト|141件 PASS / 350件中349件 PASS、1件 skip|
|Android アプリのビルドと JVM テスト|成功、48件 PASS|
|iOS アプリのテスト（Linux の代替環境）|60件中59件 PASS|
|アプリ27ケース（Linux の代替環境）|両 OS とも27件 PASS、I10 違反なし|
|アプリ27ケース（Android エミュレータ、API 35）|27件 PASS。負例 N1〜N4 の5件は SEMANTIC_FAIL（[実行記録](https://github.com/ohioshirt/native-contract-poc/actions/runs/51618490744/job/159549001089)）|

iOS で落ちた1件は、少しずつ届き続ける応答を2秒で打ち切るテストです。実装は `timeoutIntervalForResource` で全体の期限を決めますが、Linux の Foundation では15秒待っても終わりませんでした。Actions の iOS シミュレータでは通りました。

### 削除する変異

RefreshUnavailable で資格情報を消す変異を、同期と非同期の両方に入れました。結果は同じです。

|変異した側|Swift Contract|Kotlin Contract|Differential|
|---|---|---|---|
|Swift だけ|FAIL|PASS|FAIL|
|Kotlin だけ|PASS|FAIL|FAIL|
|両方|FAIL|FAIL|**PASS**|

変異した非同期ライブラリを組み込んだアプリでは、どちらの OS でも APP-13 の結果不明の5種すべてで I10 違反が出ました。アプリは契約と違う Effect を受け取ると、FaultLocked で止まります。変異していない rejected-current は PASS のままです。既存の負例 N1〜N4 も、両 OS で期待どおりの不変条件に違反しました。

## 所要時間と上限

同じ Linux 環境（4コア）で、`scripts/verify.sh` を v5、v4 の順に続けて測りました。各1回です。

|区間|v4|v5|
|---|---:|---:|
|同期の列挙（長さ0〜4）|781列|1,555列|
|非同期の列挙（長さ0〜5）と名前付きの列|19,627列|66,454列|
|検証器のテスト|5秒|14秒|
|非同期の比較（1回）|10秒|37秒|
|非同期の変異|218秒（12件）|668秒（15件）|
|同期の変異|23秒（3件）|46秒（6件）|
|全体|326秒|816秒|

増えた時間のほとんどは、変異ごとに全列を比べ直す非同期の変異検査です。変異1件は18秒から45秒になりました。

**長さの上限は変えません。** GitHub Actions の verify は直近10回が7〜13分で、制限は45分です。全体が同じ比率（2.5倍）で延びても33分に収まります。Actions で30分を超えたら、変異検査だけ長さ4に減らすことを検討します。通常の比較の長さは減らしません。

Actions の verify（macOS 15）は、v5 の全ゲートを14分22秒で終えました（[実行記録](https://github.com/ohioshirt/native-contract-poc/actions/runs/51710279444)）。30分より短いので、上限は変えないままです。

## 評価器の修正

実装を評価した後に、固定した評価器を2か所直しました。どちらの修正も判定を緩めていません。変更前のアプリの結果は、修正後の評価器で測り直した値です。

- APP-16 の配達の記録を1行から2行に直した。再送した失敗も1回の配達として両アプリが記録する。
- 応答の形式検査に「必要なキーと、それ以外のキーがないこと」を明記した。余分なキーと別の要求 ID が重なると、iOS は wrongCorrelation、Android は malformed と読んでいた。iOS を malformed に直し、両方にテストを足した。

使えないステータス行も malformed とし、iOS では `URLError.cannotParseResponse` を対応させました。`badServerResponse` は、応答なしで閉じた接続でも Linux の Foundation が返すため disconnected のままです。Apple の Foundation がどの値を返すかは未確認です。

### レビュー後の修正

PR のレビューで見つかった次の3点を直しました。どれも判定を厳しくする変更です。

- iOS は、本文が `Content-Length` より短いまま切れた 401 を `rejected` と読み、資格情報を消していた。`URLSession` がこの切断をエラーにしないため。受信した長さを比べて `disconnected` にする。最後のチャンクが欠けた chunked の応答と、`Content-Encoding` のある 401 の切断は、アプリから見えないので例外として残る（[integration/native-anchors.md](../../integration/native-anchors.md)）。
- I10 は、RefreshSuccess を理由にした削除と、RefreshUnavailable の後の FaultCleanup による削除を見逃していた。どちらも違反にし、RefreshUnavailable の後に資格情報と SignedIn の表示が残ることも調べる。
- 失敗コードは、シナリオごとに1つの配達でしか照合していなかった。すべての配達で、起こした障害のコードと一致することを調べる。

変更前のアプリが `main` の Actions で残した実行記録 54件を修正前後の評価器で読み直し、判定が変わらないことを確かめました。

## アプリの実行方法と未検証の範囲

アプリの27ケースは、実際のアプリのコード（通信、制御、ViewModel）と端末テストのコードを、本物の controller、HTTP サーバー、評価器につないで動かしました。画面、Keychain、adb、シミュレータは代替品です。Android の資格情報ファイルは通常のファイルシステムに書いています。この代替環境は一時的な作業物で、リポジトリには入れていません。

iOS シミュレータでは、27ケースすべてが PASS しました。これは1回の実行ではなく、`8861133` から `3f784f8` までの複数の実行を合わせたものです。この間、アプリのコードは変えていません。

最後まで残った APP-04 は、`3f784f8` で PASS しました。APP-04 は、ログアウト、別のアカウントでのログイン、保存内容の確認が終わるまで、更新の応答を止めておきます。当時、テスト用サーバーが応答を止めておけるのは60秒まででした。`a25ca9d` では、遅い runner でこれを超えて評価器が止まったと考えられます。この制限を0.3秒に縮めると、手元の代替環境でも同じエラーになりました。その後、端末テストではサーバーの制限を240秒、アプリの通信の時間切れを270秒に延ばしました。アプリの既定の75秒は変えていません。

自動再試行、`Retry-After`、サーバーが更新した後に失われた応答からの回復、OAuth の `invalid_grant` は対象外です。

## 再現

```bash
bash scripts/verify.sh "$PWD/reports/issue7"
python3 -m unittest discover -s integration/tests -t .
```

端末での受け入れは、Actions の `standalone-native-app-integration` で実行します。macOS の runner が割り当てられず開始できなかったジョブは、ほかに失敗がなければ `rerun-unstarted-jobs` が自動でやり直します（最初の実行を含めて最大6回。ブランチに新しいコミットが入った後は行いません）。手動なら「Re-run failed jobs」を使います。いちど動いて失敗したジョブをやり直すときは「Re-run all jobs」を使います。「Re-run failed jobs」では前の失敗を隠さないよう、最後の集計が `INCONCLUSIVE` で失敗します。どこかの回で動いて失敗したジョブがある run は、自動ではやり直しません。
