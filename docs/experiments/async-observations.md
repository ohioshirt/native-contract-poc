# Issue #2　内部状態の異なる実装を同じ Trace で検査する

Swift で状態と要求 ID を一体化しても、既存の比較器で契約適合と Kotlin との一致を確認できた。一方、特定の ID でだけ起こる違反を従来の入力集合は見逃した。比較項目はそのままに、反例を回帰用の入力に加えた。

## 実験条件と観測点

ベースラインは [8d6e4e1](https://github.com/ohioshirt/native-contract-poc/commit/8d6e4e15362c86aa245cd89b90fe574dc23fd3d3)。仕様は両版とも `contract/specification.json` v4（SHA-256 `af3d4d840a0f3d37381a8a8fbb2d5d74ed3dfb3ca37d901ef4a9e8920a3bea27`）。本体コードの生成・言語間共有は行わず、Kotlin、仕様、比較器は変更していない。`verification/async_contract.py` の変更は `named_scenarios` への入力 1 列の追加だけで、期待値を計算する `oracle` は維持した。

呼び出し側が同じ論理セッションへの入力を直列化する。旧 Swift と Kotlin は state と pendingRequestId を別々に更新する。新 Swift の AsyncSession は同期 AuthReducer への委譲をやめ、イベントを直接処理する。各 handle 完了時に次の対応で読み出す。

| Swift の Phase | Kotlin の state と契約の state | 両実装が返す pendingRequestId |
|---|---|---|
| .unauthenticated | Unauthenticated | null |
| .authenticated | Authenticated | null |
| .refreshing(requestId: n) | Refreshing | n |

Swift は関連値により「Refreshing かつ ID なし」と「非 Refreshing かつ ID あり」を内部で表現できない。両実装とも次の採番値を別に保持し、Logout でも戻さない。採番値自体は Trace に出ないため、後続の発行 ID や枯渇時の rejection で観測する。イベント、state、pendingRequestId、順序付き effects（要求 ID を含む）、rejection を全ステップで照合した。

## 実測結果

長さ 0〜5 の全 19,608 列（単純イベント 3 種と成功・失敗応答それぞれ ID 1, 2）に、名前付き 16 列と新規 1 列を加えた。新旧 Swift の出力 JSON もパース後に全件一致した。

| 入力と実装 | 列数 | ステップ数 | Swift 対仕様 | Kotlin 対仕様 | Swift 対 Kotlin |
|---|---:|---:|---|---|---|
| 拡張後、旧 Swift | 19,625 | 94,874 | PASS | PASS | PASS |
| 拡張後、新 Swift | 19,625 | 94,874 | PASS | PASS | PASS |
| 拡張後、Swift が旧応答を受理 | 19,625 | 94,874 | FAIL | PASS | FAIL |
| 拡張後、Kotlin が認証済み Logout で採番リセット | 19,625 | 94,874 | PASS | FAIL | FAIL |
| 拡張後、両方が旧応答を受理 | 19,625 | 94,874 | FAIL | FAIL | PASS |
| 従来、Swift が ID 4 の待機中だけ相関検査を省略 | 19,624 | 94,864 | PASS | PASS | PASS |
| 拡張後、同じ ID 4 変異 | 19,625 | 94,874 | FAIL | PASS | FAIL |

隔離した変異 12 件はすべて、仕様適合と実装間比較の判定が期待どおりだった。上表は代表例を示す。全件の判定は再現時に `reports/issue2/mutations/manifest.json` に出力される。

### 反例

以下では L = LoginSucceeded、T = TokenExpired、O = Logout、S(n) = RefreshSucceeded(n)、F(n) = RefreshFailed(n)。採番は 1 から開始する。

- `L T O L T F(1) F(2)` では、5 番目に RequestTokenRefresh(2) を発行し、6 番目は Refreshing と ID 2 を維持する。Effect は空、rejection は null。旧応答を受理すると 6 番目で Unauthenticated、ID なし、ClearCredentials になる。両言語に同じ欠陥を入れると実装間比較だけは通る。
- 同じ列で Refreshing 中の Logout が採番を戻すと、5 番目に pending と Effect の両方で ID 1 を再利用する。認証済み Logout のリセットには `L T S(1) O L T` の 6 番目が反例になる。どちらも旧応答の到着前に検出できる。
- 追加した `stale-failure-during-fourth-refresh` は `L T S(1) T S(2) T S(3) T F(1) S(4)`。9 番目で ID 4 を保持すべきところ、変異は ID を消して ClearCredentials を返す。10 番目でも認証済みに戻れない。変異の条件は ID 4 であり、初期値を 4 にすれば短い列でも発火する。今回の見逃しには列長と採番初期値の両方が関係する。

## 保証範囲とコスト

TLC 2.19 は 112 状態を生成し、異なる 19 状態を固定点まで探索した。pending と Refreshing の同値、旧応答の無作用、Logout 時の無効化、枯渇拒否の原子性、遷移表との整合などを検査し、StaleResponseSafety と LogoutPolicy の負例を各 4 状態の反例で確認した。モデルは pending を真偽値、応答を CURRENT / STALE に抽象化し、枯渇拒否を非決定的に許す。

有限 Trace の一致から任意長の一致、全 Int64 の採番・枯渇、セッションへの配送、並行実行や進行性は証明できない。TLC も実コードからモデルへの写像の正しさは証明しない。今回の逐次 API は処理途中に外部観測点がなく、追加の弱双模倣検査は採用しなかった。途中でコールバックや再入が可能になる場合は、観測点を定め直し、内部遷移を含む refinement を検討する。

独立実装では Swift の型で不整合を排除し、Kotlin の可変フィールド方式を維持できた。代償は同期処理と重なる分岐の保守、観測写像の確認、言語別の変異箇所の更新である。Swift の Logout 後の ID 残留は返却値だけに古い ID を混ぜて再現した。追加列は 10 ステップだが、変異を一つ増やすと隔離ビルドと全列比較がもう一組必要になる。状態とイベントから次状態と Effect を決めるだけの部分は仕様からの生成でも足りる。生成方式でも、生成器の共通誤りや ID の配送・採番といった実装境界には独立した検査が要る。

## 再現手順

リポジトリ直下から実行する。実測環境は macOS arm64、Swift 6.4、Java 17.0.13、Python 3.9.6。旧版のソースは一時ディレクトリに展開し、作業ツリーの実装を上書きしない。

```bash
set -eo pipefail
export GRADLE_USER_HOME="$PWD/.gradle-home"
work=$(mktemp -d)
git archive 8d6e4e15362c86aa245cd89b90fe574dc23fd3d3 ios verification contract | tar -x -C "$work"
swift build --package-path "$work/ios" --product AsyncTraceRunner
swift test --package-path ios
swift build --package-path ios --product AsyncTraceRunner
./android/gradlew -p android :async-library:test :async-library:installDist
python3 -m unittest verification.test_async
python3 -m verification.async_verify --swift "$work/ios/.build/debug/AsyncTraceRunner" --output reports/issue2/original
bash scripts/async-verify.sh reports/issue2/candidate
python3 - <<'PY'
from pathlib import Path
import json
def traces(name):
    return json.loads((Path("reports/issue2") / name / "swift-async-traces.json").read_text())
assert traces("original") == traces("candidate")
PY
bash scripts/async-formal-verify.sh
bash scripts/async-mutation-test.sh reports/issue2/mutations
```

上の `original` と `candidate` は、どちらも現行の検証器が生成した拡張入力を使う。以下では旧コミットの検証器で `old.json` だけを生成する。

同じシェルで続けて、旧入力と拡張入力を同一の変異バイナリに渡す。最後のコマンドだけ終了コード 1 が期待値。ログの step は 0 始まりで、最初の差は `stale-failure-during-fourth-refresh step 8: state mismatch`。

```bash
(cd "$work" && python3 - <<'PY'
from pathlib import Path
import json
from verification.async_contract import expected_traces
_, inputs = expected_traces(json.loads(Path("contract/specification.json").read_text()))
Path("old.json").write_text(json.dumps({"scenarios": inputs}))
PY
)
mkdir "$work/delayed"
cp -R ios/Sources ios/Tests ios/Package.swift "$work/delayed/"
python3 - "$work/delayed" <<'PY'
from pathlib import Path
import json, sys
cases = json.loads(Path("verification/async-mutation-matrix.json").read_text())["cases"]
patch, = next(c["patches"] for c in cases if c["id"] == "swift-accepts-stale-at-id-four")
path = Path(sys.argv[1]) / Path(patch["file"]).relative_to("ios")
source = path.read_text()
assert source.count(patch["before"]) == 1
path.write_text(source.replace(patch["before"], patch["after"]))
PY
swift build --package-path "$work/delayed" --product AsyncTraceRunner
runner="$work/delayed/.build/debug/AsyncTraceRunner"
python3 -m verification.async_verify --swift "$runner" --input "$work/old.json" --output reports/issue2/missed
python3 -m verification.async_verify --swift "$runner" --output reports/issue2/caught
```
