# Issue #4　要求 ID の比較精度

[Issue #3](async-translation.md) の平行移動は差を保存する。したがって異なる ID の差が
2³² の倍数でない限り、どれだけ大きく移動しても下位 32 ビットの一致は起こらない。
一方、Double では移動先の精度によって隣接する整数が同じ値に丸められる。

## 手順と判定

基準は a1497c139fe40159e9d9057f141b0e3329df3d46。仕様 v4 の SHA-256 は
`af3d4d840a0f3d37381a8a8fbb2d5d74ed3dfb3ca37d901ef4a9e8920a3bea27`。
作業中の変更は入力追加と実験用コード・記録。Apple Swift 6.4、Corretto 17.0.13、Python 3.9.6 で実行した。
ローカルの swiftly の 6.3.2 が利用できず、Xcode の Swift を使用した。

```bash
# リポジトリ直下。macOS の Xcode を使う場合
export PATH=/usr/bin:$PATH GRADLE_USER_HOME="$PWD/.gradle-home"
python3 -m unittest verification.test_async verification.test_async_translation
bash scripts/async-id-comparison.sh reports/issue4/final
python3 -m json.tool reports/issue4/final/summary.json
bash scripts/async-verify.sh reports/issue4/regression
```

Swift パッケージの独立した一時コピーで AsyncSession.handle の応答受理時だけ、
待機中の ID と応答 ID をそれぞれ UInt32(truncatingIfNeeded:) または Double に変換して比較した。
採番・保持・JSON・正常版・Oracle・比較器は共通。既存回帰から今回の追加分を除き、
#3 は入力生成器だけを再利用した。各列を独立に直列実行し、入力順とイベントのエコー、型を検証後、
validate_output で全ステップを照合する。実験コマンドの正常終了は測定完了を表す。
判定は summary.json の failed（不一致列数）と differences（各列の最初の差）を参照する。
群別ディレクトリに入力、実出力、終了値、標準エラーを保存する。

## 観測

各セルは Oracle 不一致列数 / runner 実行秒。1 回の起動からログ保存まででビルド・照合を除く。
列数は各版あたりで #3 の元列の繰り返しを含む。速度比較は目的としていない。

| 群 | 列 | ステップ | Swift | Kotlin | Swift 下位32 | Swift Double |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 19625 | 94874 | 0 / 1.504375 | 0 / 0.925991 | 0 / 1.716896 | 0 / 1.830298 |
| fixed | 2 | 8 | 0 / 0.012484 | 0 / 0.161659 | 0 / 0.011999 | 0 / 0.011786 |
| search | 128 | 1152 | 0 / 0.032777 | 0 / 0.186151 | 0 / 0.031069 | 16 / 0.031246 |
| probes | 3 | 12 | 0 / 0.011664 | 0 / 0.156522 | 1 / 0.011325 | 1 / 0.011571 |

baseline は #3 時点の保存入力とバイト一致、fixed と search は JSON のキー順を除き保存入力と一致。
試作時に対照列だけ単純イベントを文字列で渡し、Swift が `input is not valid JSON`（exit 1）で拒否した。
イベントオブジェクトに揃えた上表では全実行が exit 0、イベント ID も厳密に一致し、入力拒否・変換による差・クラッシュはなかった。

### 未発行の応答（probes）

初期 ID n で LoginSucceeded → TokenExpired → RefreshFailed(m) → RefreshSucceeded(n)。
Swift で変換した値を入力順に示す。

| n / m | 下位32 | Double | 検出 |
|---|---|---|---|
| 1 / 4294967297 | 1 / 1 | 1 / 4294967297 | 下位32 |
| 9007199254740992 / 9007199254740993 | 0 / 1 | 9007199254740992 / 9007199254740992 | Double |
| 1 / 4294967298 | 1 / 2 | 1 / 4294967298 | なし |

正常版は step 2（0 始まり）で Refreshing、待機 n、Effect なしを維持し、step 3 で Authenticated、待機なし。
各変異の該当列だけが step 2 で失敗を誤受理して Unauthenticated、待機なし、ClearCredentials となり、
正しい成功後も Unauthenticated のままだった。rejection はいずれも null。

### 発行済みの旧応答（search）

Double 変異の最初の反例は #3 の n=3、k=2⁵³、旧・現とも成功の移動後の列。
LoginSucceeded → TokenExpired → Logout → LoginSucceeded → TokenExpired の後、
step 5 で旧 ID 9007199254740995 が待機 ID 9007199254740996 と同じ Double に丸められた。
期待は Refreshing で待機継続、実際は Authenticated で待機なし。双方 Effect なし、rejection は null。
不一致は n が 3, 4, 7, 8 の大きい移動後に限られた。

## 判断と限界

下位32変異については仮説を支持する。Double 変異は #3 の手動探索でも検出済みで、新規群だけの成果ではない。
一方、既存 CI の baseline は両方を見逃すため、それぞれを独立に検出する上表の最初の 2 列だけを
named_scenarios に加えた。非衝突対照・隔離ビルドは手動に留める。
関連 Python テスト 27 件と追加後の async-verify（19,627 列、94,882 ステップ、両版対 Oracle と直接比較）が合格した。

通常実装の不具合は観測していない。有限の直列 Trace と Swift の比較変異 2 種に限る。
2³² 回離れた発行済み旧応答、他の精度損失、並行実行や外部 JSON 中継での保存性は未検証。
