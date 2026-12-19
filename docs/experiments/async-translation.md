# Issue #3　要求 ID の平行移動

[Issue #2](async-observations.md) の Swift 変異は、待機 ID が 4 のときに応答 ID が一致しなくても受理する。
固定例を除いた探索で、平行移動の関係検査と既存 Oracle は**同じ 12 / 64 ペア**でこの変異を検出した。
今回の変異には入力の拡充だけで十分だった。関係検査だけで検出したペア、Oracle だけで検出したペアはともに 0 件だった。

この一致は次の理由で予想できる。対象範囲で Oracle が ID に対して行う操作は等値判定と採番時の +1 で、
どちらも平行移動で結果の対応を保つ。両列が Oracle と一致すれば関係も成立するため、関係検査だけの検出は起こらない。
また、この変異が正常動作から最初に逸脱するには待機 ID が 4 でなければならない。
移動量が非ゼロなので、その時点で両列が同時に逸脱することはなく、関係検査でも差が出る。

## 再現

リポジトリ直下で実行する。

```bash
python3 -m unittest verification.test_async verification.test_async_translation
bash scripts/async-translation.sh reports/issue3/reviewed
bash scripts/async-verify.sh reports/issue3/regression
```

2 番目のコマンドは Swift パッケージの一時コピーに mutation matrix の
`swift-accepts-stale-at-id-four` を適用する。正常な両実装の合格に加え、
変異について両判定が固定 1 / 1、探索 12 / 64 の同一ペアを検出し、最初の関係違反がそれぞれ step 2、5 なら終了コード 0 になる。
`summary.json` に判定別の最初の入力対と差、件数、時間を保存する。
Oracle の最初の差は生成順にペアを調べ、ペア内では元列、移動後の列の順に各列を先頭から調べた結果を指す。
`fixed/` と `search/` には各群の `input.json` と各 runner の実出力、ログが残る。

## 方法

各列は独立したセッションで直列実行する。列内ではログアウト後も採番を引き継ぐ。
初期 nextRequestId と全応答 ID に同じ k を加える。両列で正の Int64 を検証し、
TokenExpired が毎回採番しても次のカウンタが上限に達しない範囲に絞る。上限と枯渇は既存の境界テストに任せる。

入力と出力の対応、ステップ数、イベント、型を検証した上で、同じ runner の実出力同士を比較する。
state、rejection、Effect の種類と順序、ID の有無を保存し、pendingRequestId と Effect の要求 ID は
元の値に k を加えて照合する。同じ出力を既存の validate_output でも判定し、片方でも Oracle と異なるペアを 1 件と数える。
正常な Swift と Kotlin の直接比較も各群で行う。

## 実測と最初の差

638cf54 のネイティブ実装を使用。各セルの秒数はローカル 1 回の runner 起動から終了・ログ保存までで、
ビルドと Python 側の比較を除く。初回起動の影響を分離しておらず、群間の速度比較には使えない。列数とステップ数は各 runner あたりで、同じ元列の再実行も含む。

| 入力群 | ペア | 列 | ステップ | Swift 秒 | Kotlin 秒 | Swift 変異 秒 | 変異の関係違反 | 変異の Oracle 違反 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 固定 | 1 | 2 | 8 | 0.024043 | 0.144376 | 0.212274 | 1 | 1 |
| 探索 | 64 | 128 | 1,152 | 0.033976 | 0.167787 | 0.033478 | 12 | 12 |

正常な両実装では両群とも関係違反、Oracle 違反、実装間の差はなかった。以下の step は 0 始まり。

- **固定例**　初期 ID 4 と 104。LoginSucceeded → TokenExpired → RefreshFailed(1 / 101) →
  RefreshSucceeded(4 / 104)。1 と 101 は各セッションで未発行の小さい ID で、発行済みの旧応答は探索で扱う。
  変異は step 2 で元列だけ Unauthenticated に遷移し、
  待機 ID を消して ClearCredentials を出した。移動後は Refreshing、待機 ID 104、Effect なし。
  Oracle の最初の差も元列の step 2 の state。
- **探索**　初期 ID n を 1〜8、旧応答と現応答をそれぞれ成功・失敗、k を 1 と 2⁵³ の順に直積で列挙した。
  LoginSucceeded → TokenExpired → Logout → LoginSucceeded → TokenExpired → 旧応答(n) 2 回 →
  現応答(n+1) 2 回。最初の反例は n=2、両応答とも成功、k=1。応答 ID 列は
  [2, 2, 3, 3] と [3, 3, 4, 4]。step 5 で元列は Refreshing、待機 ID 3 のまま、
  移動後だけ Authenticated になり待機 ID が消えた。Oracle の最初の差も移動後の step 5 の state。

別実行の既存回帰群では正常な両実装と直接比較が 19,625 列、94,874 ステップで合格した。
Issue #2 で確認済みの回帰列 `stale-failure-during-fourth-refresh` による変異検出（step 8）は今回の集計に含めていない。

## 限界と CI 判断

両列で同じ Effect を落とす誤りは関係を保つ。単体テストではこの例で Oracle だけが違反を検出することも確認する。
一方、実装と Oracle が同じ ID 依存の誤りを持つ場合には、実出力同士を比較する利点がある。
固定例の元列で両者が未発行の応答を受理してしまう状況を模した単体テストでは、関係検査だけが違反を検出する。
有限個の平行移動と固定したイベント構成から、任意の ID 変換、任意長の列、並行実行での等価性は保証できない。
今回の追加検出は 0 件で、既存回帰列でも対象変異を検出でき、隔離ビルドも必要になるため、
この実験は手動実行とし、必須 CI への追加は見送る。
