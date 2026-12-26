# Native Cross-Platform Contract Verification

SwiftとKotlinの独立したネイティブライブラリを、共通の有限状態機械仕様に対して自動検証するPoCです。KMP、JNI、トランスパイル、ネイティブ実装コードの共有、仕様からの本体コード生成は使いません。人間によるソース比較を受け入れ条件にしません。

## 構成

```text
contract/       唯一の現行仕様 specification.json、JSON Schema、共通テスト入力
ios/           SwiftPMライブラリ、TraceRunner、ユニットテスト
android/        Kotlin/JVM Gradleライブラリ、JSON Runner、ユニットテスト
verification/   Python標準ライブラリによる仕様チェック、oracle、比較器、TLA+モデル検証
formal/         JSON仕様から生成する有限TLA+遷移表と汎用モデル
scripts/        ローカル検証、隔離Mutation実験
.github/        macOS GitHub Actions
docs/          設計、実行計画、エージェント報告、変更実験の証拠
```

Android OS APIに依存しないKotlin/JVMライブラリです。端末アプリ、ネットワーク、暗号、配布は対象外です。

## 仕様と検証の関係

`contract/specification.json` は状態×イベントの全組を明示する決定的Mealy機械です。Schemaと意味検証で、全域性、決定性、宣言された集合内への閉包、Effect上限、到達可能性、テスト列が全遷移組を通ることを確認します。Pythonが仕様から期待Traceを生成します。Swift/Kotlinの出力を期待値の生成元にしません。

初期状態はUnauthenticated。既知イベントの表外の組は自己遷移・Effectなしです。Runnerの未知イベントや不正JSONはstderr診断と非ゼロ終了になります。各シナリオに新しいセッションを使います。Libraryの初期状態はユニットテストでも確認します。空イベント列のTraceは空のstepsです。

Contract Conformanceは各実装を仕様と比較し、Differentialは両実装を独立に比較します。各ステップのevent/state/effectsとEffect順序を比較し、実行時間や内部メタデータは含めません。長さ0〜4の全イベント列を再生成します。ケース削除や期待値の実装追従で成功扱いにしません。

## ローカル実行

Swift 6以降、Java 17、Python 3.9以降が必要です。Gradleは同梱wrapperの9.8.0（distribution SHA-256付き）、Kotlin pluginは2.3.20、JSON dependencyはkotlinx.serialization 1.8.1に固定しています。初回はGradle distribution/Maven依存のネットワーク取得が必要です。Runner stdoutにはJSONのみ、ビルドと診断は別ログへ保存します。

```sh
bash scripts/verify.sh                 # formal/build/unit/contract/differential/mutationの全ゲート
bash scripts/verify.sh "$PWD/reports/run"  # 出力先を指定
bash scripts/formal-verify.sh          # formal gate単独。reports/formal-latestへ証拠を保存
bash scripts/mutation-test.sh          # Mutationだけ実行
python3 -m unittest discover -s verification -p 'test_*.py' -v
```

`SKIP_MUTATIONS=1 bash scripts/verify.sh` は変更実験用の短いゲートです。この実行だけではMutationの成功を主張できません。Formal gateにskip設定はありません。ビルドキャッシュは`.gradle-home/`、`.swift-cache/`、`.formal-cache/`へ保存し、検証Artifactに混入させません。

Async response correlationは仕様v5の追加profileとして検証します。既存の同期`TraceRunner`はそのまま保ち、Swiftの`AsyncTraceRunner`とKotlinの`async-library` runnerを使います。入力イベントは`{"event":"LoginSucceeded"}`のようなオブジェクトで、refresh応答だけ`requestId`を持ちます。シナリオは任意で正のsigned64 `nextRequestId`を指定でき、指定しない場合は1から始まります。出力は各ステップのstate、pendingRequestId、effect（要求IDを含む）、rejectionを検査し、IDも比較対象にします。更新の失敗は2種類です。`RefreshRejected`はサーバーが資格情報を拒否したことを表し、Unauthenticatedへ遷移してClearCredentialsを返します。`RefreshUnavailable`は結果を確認できなかったことを表し、Authenticatedへ戻ってEffectを返しません。次の`TokenExpired`は新しいIDで再試行します。AuthenticatedのLogoutは通常どおり処理し、Refreshing中のLogoutは相関を無効化し、Unauthenticatedへ遷移してClearCredentialsを返します。allocatorは保持し、旧応答はEffect/rejectionを返さず全状態を保持します。

```sh
bash scripts/async-verify.sh                 # 9 event variants、長さ0〜5、名前付き境界trace
bash scripts/async-formal-verify.sh          # 抽象TLA+モデルとstale guard負例
bash scripts/async-mutation-test.sh          # 非同期ID guard/counter resetの隔離Mutation
```

[Issue #2 の実験記録](docs/experiments/async-observations.md) に、Swift の関連値と Kotlin の独立フィールドの対応、旧応答の反例、従来の有限 Trace が見逃した変異の再現手順をまとめています。

[Issue #3 の実験記録](docs/experiments/async-translation.md) では、要求 ID の平行移動と既存 Oracle の検出結果を比較しています。再現には `bash scripts/async-translation.sh` を使います。

[Issue #4 の実験記録](docs/experiments/async-id-comparison.md) では、下位 32 ビット比較と Double 比較による応答の誤受理を検証しています。

[Issue #5 の実験記録](docs/experiments/async-counter.md) では、旧応答を無視した後の採番カウンタ破損を次の要求で検出できるか検証しています。

[Issue #6 の実験記録](docs/experiments/async-probe.md) では、公開状態から選ぶ最大2イベントと手動の回帰列の検出力を比較しています。

[Issue #7 の実験記録](docs/experiments/refresh-failure.md) では、一時的な更新失敗で資格情報を消さない契約 v5 への変更と、列挙の増加による所要時間を記録しています。

Async TLCモデルはpendingの真偽とCURRENT/STALEの関係を有限化します。CURRENTは同じ論理session instanceへ届き、現在のpending IDと一致する応答を表します。ID数値やネイティブ実装の refinement はモデルに含みません。同期APIや応答処理は呼び出し側が直列化します。

例として、Runnerはstdinの`{"scenarios":[{"scenario":"example","events":["LoginSucceeded","TokenExpired"]}]}`を読み、stdoutへ`{"traces":[...]}`を返します。Swift Runnerは`ios/.build/debug/TraceRunner`、Kotlin Runnerは`android/library/build/install/library/bin/library`です。

Schema validatorは付属Schemaで使うJSON Schemaの部分集合を実装し、未知の検証keywordを拒否します。汎用JSON Schemaエンジンではありません。仕様・Schema・検証Traceの重複JSON keyも拒否します。

## Mutation Testing

A: SwiftのTokenExpiredをUnauthenticatedへ誤遷移 → Swift FAIL / Kotlin PASS / Differential FAIL。

B: KotlinのRefreshRejectedからClearCredentialsを除去 → Swift PASS / Kotlin FAIL / Differential FAIL。

C: 両実装のLogoutからClearCredentialsを除去 → Swift FAIL / Kotlin FAIL / Differential PASS。

D/E: 片方の実装だけRefreshUnavailableでClearCredentialsを返す → その言語のContract FAIL / Differential FAIL。

F: 両実装のRefreshUnavailableでClearCredentialsを返す → Swift FAIL / Kotlin FAIL / Differential PASS。

CとFは両実装の一致だけでは共通の誤りを検出できないことを実証します。コピーした隔離ソースを変更して再ビルドし、通常のソースには変更を加えません。コンパイル失敗はMutation検出成功として扱いません。

## 自律仕様変更

最初にversion 1を検証し、その後SolがAuthenticated×LoginSucceededを「Authenticated維持、ClearCredentials発生」へ変更します。古い実装でContractが失敗することを確認してから、両Lunaへ別々に変更を委譲します。既存テストを維持し、変更ケースを追加して同じ全域検証を再実行します。

ここで検証するのはEffectの発生だけです。セッションIDや認証情報の実体がないため、実際に既存セッションが置換される性質は検証しません。

## 保証できる範囲と限界

ネイティブ検証が示すのは、実行したツールチェーンと入力領域における、長さ0〜4のイベント列・各中間状態・順序付きEffectの仕様適合性と実装間一致です。有限テストは任意の長さに対するプログラムの完全な等価性証明ではありません。

Formal gateは、JSONから生成した有限遷移表を汎用TLA+モデルへ渡し、TLC 2.19で全到達状態を深さ制限なしに探索します。宣言集合への閉包、Effect長、観測遷移の整合性、およびdeadlock不存在を確認し、TLC状態dumpの観測をJSON遷移表と照合します。TLAPS等による演繹的な定理証明は行わず、実行対象の有限モデルをTLCで検査します。意図的なLogout/ClearCredentialsモデル欠陥も、名前付き不変条件違反と反例が実際に得られた場合だけ検出成功として扱います。TLCリリースv1.7.4のJARは`formal/toolchain.json`にURLとSHA-256を固定しています。ハッシュは公式HTTPS配布物から測定した値で、上流のdigestがなかったため、publisher署名検証を意味しません。現行JSONのSHA-256は今回の受け入れ記録に固定しています。実行する検証器に過去の仕様ハッシュを埋め込まず、将来の正規な仕様更新はその時点のJSONを検査してハッシュを記録します。

この形式検査は有限モデルの全到達状態に対する安全性検査です。ネイティブ実装との比較は既存の有限トレース検査に留まり、任意のSwift/Kotlinプログラムの精緻化や等価性を証明しません。公平性やlivenessも検査しません。状態dumpとJSON表の照合はモデルの観測射影を検査しますが、全てのグラフ辺やネイティブ実装への対応を単独で証明するものではありません。

低レベルAPIは呼び出し側の逐次処理を前提にします。managed APIには後述の有限履歴検査を追加します。任意実行の線形化可能性、キャンセル、非同期refreshの競合、永続化、メモリや性能上限、実機OS統合、通信や暗号の安全性、資格情報削除の実Effect、任意の不正入力への頑健性は保証対象外です。仕様・oracle・比較器が共通に誤るリスクは残ります。Mutationは指定された誤りの検出力を示すもので、全ての誤りに対する検出保証ではありません。

Swift/Kotlin担当の独立性は別コンテキストと指示で確保しました。OS権限で互いのソース読取を禁止するアクセス制御は導入していません。エージェントの自己申告や人間のレビューをテストの代替にしません。

## 実測結果と受け入れ証拠

[GitHub Actions](https://github.com/ohioshirt/native-contract-poc/actions/workflows/verify.yml) はPull RequestおよびmainへのPushで同じ全ゲートを実行します。macOS 15 / Xcode 16.2、Python 3.12.8、Temurin Java 17.0.13を指定し、Kotlin/Gradleは上記の固定版を使います。Job SummaryとArtifactに判定、各実行コマンド・ログ末尾、Commit SHAとdirty状態、Contract SHA-256、ツールバージョン、シナリオ数、失敗ステップ、Mutation manifest、formal reportとそのraw evidenceを保存します。ツールのバージョン指定はありますが、CI Action tagやrunner imageは可変です。

![CI](https://github.com/ohioshirt/native-contract-poc/actions/workflows/verify.yml/badge.svg?branch=main)

| 受け入れ項目 | 記録 |
|---|---|
| SwiftPM / Gradle build・unit test | [v1ローカル](docs/experiments/v1-evidence.md)、[v2ローカル](docs/experiments/v2-evidence.md)、[最終基盤](docs/experiments/final-hardened-evidence.md) |
| 全シナリオ（v4まで781、v5は1,555）、両ContractとDifferential | 各版の実測ログにPASSとシナリオ数を記録 |
| Mutation A/B/C | v1・v2で期待行列を実測。CはContract FAIL/FAIL、Differential PASS |
| Mutation D/E/F（v5で追加） | [mainのverify](https://github.com/ohioshirt/native-contract-poc/actions/runs/51833823282)で期待行列を実測。FはContract FAIL/FAIL、Differential PASS |
| hosted CI | [v1成功Run](https://github.com/ohioshirt/native-contract-poc/actions/runs/37883044062)、[実Artifact証拠](docs/experiments/v1-ci-evidence.md)。[v2成功Run](https://github.com/ohioshirt/native-contract-poc/actions/runs/37883776577)、[実Artifact証拠](docs/experiments/v2-ci-evidence.md)。現行mainの結果は上記workflow/badge参照 |
| 仕様変更自動追従 | [Phase6の変更・比較記録](docs/experiments/change-comparison.md) |
| 人間によるソース比較なし | 独立Luna実装、AI品質確認、仕様oracleを使用。人間は目的・制約・GitHub接続先のみ提示 |

v1 Contract SHA-256は`9fec360d43f7f730867a6d5819e9065d629f55c107a6172a81f7016e2bdfee34`、v2は`fe82d03428bcd33b7101aaf24ff717d3bc59035f10ec22c2719147ca9602ec11`です。履歴用のbaseline snapshotは現行の振る舞い基準ではありません。現行基準は常に`contract/specification.json`です。

Luna単独との追加比較では、同じEffect変更を隔離コピーで実施し、Sol側の独立期待値でも評価しました。モデルの費用・トークン情報は取得できず、単発で条件にも差があるため優劣や費用対効果は結論しません。親セッションの正確なモデルIDは取得できずSolの役割を担い、Luna workerには`gpt-6-luna`、AI reviewerには`gpt-6.1-sol`を明示指定しました。

[プロセスと前提](docs/experiments/process.md)、[最終AIレビュー](docs/agent-reports/final-review.md)に委譲境界・修正記録・残存リスクを記載しています。完全な実装等価性、非同期・実機・認証情報の置換は保証しません。

形式検証の実測コマンドとログ末尾は[形式モデルの証拠](docs/experiments/formal-model-evidence.md)、[モデル実装報告](docs/agent-reports/formal-model.md)、[AIレビュー](docs/agent-reports/formal-review.md)に記録しています。[モデル境界](formal/README.md)ではTLC状態とセッション状態の違い、stutteringとEffect実行の違いを説明しています。

## 相関管理の受け入れ記録（v3履歴）

v3受け入れ時の振る舞い基準は`contract/specification.json`です。同期tableと既存ネイティブsourceは維持し、追加の`async` profileがguard、pending action、ID範囲、非再利用、上限到達時の無変更rejectionを定義します。v3 SHA-256は`2accb45bb81eb931c2debebb990719e05d49109eec7afec2718c34afdc3aa08f`です。

実測コマンド・ログ末尾は[相関管理の証拠](docs/experiments/async-correlation-evidence.md)、[Swift報告](docs/agent-reports/async-swift.md)、[Kotlin報告](docs/agent-reports/async-kotlin.md)、[検証器報告](docs/agent-reports/async-verification.md)に保存しています。[Native AIレビュー](docs/agent-reports/async-native-review.md)と[検証器AIレビュー](docs/agent-reports/async-verification-review.md)の修正事項は解消しました。

| 検証 | 実測ログの結果 |
|---|---|
| 既存同期Contract/Differential | 全781シナリオを維持 |
| 相関Contract/Differential | 19,621シナリオ / 94,842ステップ。ID payloadを含めて比較 |
| 既存・相関Mutation | 両行列が期待値に一致。共通誤りはContractで検出 |
| Core TLC / abstract Async TLC | 完全探索と、それぞれ名前付き不変条件の反例を確認 |

相関fixtureは7イベントvariantの長さ0〜5を全列挙し、長いLogout/Login後の旧応答、重複応答、未発行ID、上限と上限直前、大きな整数の精度境界を加えています。これ以上の長さ・全signed64値に対するプログラムの完全な等価性は証明していません。

| 入力例 | 状態 | pending ID | Effect |
|---|---|---:|---|
| LoginSucceeded | Authenticated | なし | なし |
| TokenExpired | Refreshing | 1 | RequestTokenRefresh(1) |
| RefreshSucceeded(1) | Authenticated | なし | なし |
| TokenExpired | Refreshing | 2 | RequestTokenRefresh(2) |
| 遅れたRefreshSucceeded(1) | Refreshing | 2 | なし |
| RefreshSucceeded(2) | Authenticated | なし | なし |

IDは一つの論理session history内の番号です。別sessionへ同じ番号が発行されることは許容されます。応答を発行元のhistoryへルーティングすること、同じsessionへの呼び出しを直列化することが前提です。Swiftのsession値をcopy/restoreして古いhistoryへ戻すことは、この前提での同じsession継続とは扱いません。IDは認証証明や秘密情報ではありません。

v3ではRefreshing中のLogoutを無視しました。v4以降は相関を無効化しますが、実際の通信キャンセルは行いません。実際の通信、資格情報置換、同時呼び出しの線形化可能性、活性は対象外です。Async TLCはCURRENT/STALEとpendingを抽象化し、IDの新鮮性・正しいルーティングを仮定するため、numeric allocatorやnative implementationのrefinement proofではありません。

## 次のステップ

SwiftPM/Maven配布前には公開API互換性、実機統合、バージョン管理、署名と依存供給網を検討します。Correlation PoCは資格情報の置換、実際のrequest cancellation、並列呼び出し安全性、任意長の native trace refinement を保証しません。

## Managed ownership and completed histories (v4 and later)

ManagedAsyncSession owns one low-level session through a Swift actor or a Kotlin private monitor. Both handle and snapshot share that serialization boundary. Responses accept an immutable RefreshRequest emitted by a refresh effect. A retained reference owner distinguishes legitimate tokens with the same numeric ID; a foreign token yields ForeignRequest and preserves the full snapshot. There is no public token construction, copy, restore or seed mutation. This claim covers ordinary external source clients, excluding reflection/unsafe/runtime attacks. Low-level AsyncSession still requires caller serialization and correct routing; Swift value copies are not one continuing managed history.

```sh
bash scripts/managed-verify.sh "$PWD/reports/managed-manual"
python3 -m verification.linearizability --history actual.json --report checked.json
python3 -m verification.numeric_model --output "$PWD/reports/numeric-manual"
```

The normal verify.sh gate includes managed histories, external API compile/runtime clients, native owner-guard mutants and the finite numeric model. Missing runners are NOT_RUN. Search exhaustion or missing observed concurrency is INCONCLUSIVE. Neither can yield full PASS; SKIP_MUTATIONS=1 remains incomplete.

The [frozen history guide](docs/experiments/managed-history-format.md) defines an independent operation inventory, setup/snapshot calls, token Effect provenance and globally unique invocation/return timestamps across owners. The checker searches for a sequential witness preserving every return(A)<invoke(B) edge and exact state/pending/allocator, ordered effects, token owner/ID and rejection. Arbitrary Swift/Kotlin scheduling orders are checked separately. The finite numeric model exhausts two owners and IDs 1..3, comparing an independent reducer against the JSON oracle's full-state step. Ghost issued-ID sets are verification instrumentation, not native snapshot fields. Reset/owner mutants require concrete counterexamples. These finite checks do not prove all signed64 values, arbitrary concurrency or native refinement.

The [design](docs/experiments/evolution-design.md), [approved plan](docs/experiments/evolution-plan.md) and [native brief](docs/experiments/managed-native-brief.md) fix evaluator boundaries before native edits. Evaluator revisions require a new manifest and re-evaluation of old-native semantic RED and candidates. This run is not a controlled comparison of model rankings or cost.
