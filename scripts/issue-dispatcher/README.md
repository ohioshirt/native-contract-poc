# GitHub Issue ディスパッチャー

macOS のユーザー LaunchAgent が 5 分ごとに GitHub を確認し、対象があれば `codex exec` を 1 件起動します。判定に LLM は使いません。Codex は隔離された clone で研究と報告書の作成だけを行い、commit・push・Issue への投稿はディスパッチャーが行います。レビュー・Close・後続 Issue の作成は ChatGPT の担当です。

```mermaid
flowchart LR
  subgraph GitHub["GitHub（public、信頼しない文章）"]
    I[Issue・コメント]
    M[main]
  end
  subgraph Trusted["Codex が書けない領域"]
    D["dispatch.py・config.json<br/>state.json・PAUSE"]
    K[GitHub 認証情報]
  end
  subgraph Sandbox["Codex のサンドボックス"]
    N[inbox 読み取りのみ]
    R[専用 clone<br/>.git は読み取りのみ]
    O[outbox]
  end
  I -- 所有者の投稿だけ --> D
  K --> D
  D -- "Issue 番号・レビュー ID だけのプロンプト" --> R
  D -- 本文の写し --> N
  N --> R --> O
  O -- "種類・サイズ・マーカーを検査" --> D
  R -- "変更パスを検査" --> D
  D -- "強制なしの push" --> M
  D -- "REPORT（実際の SHA）" --> I
```

## 配置

| 場所 | 内容 | Codex |
|---|---|---|
| `scripts/issue-dispatcher/` | ソース。ここを変更しても稼働中の動作は変わらない | 変更は公開時に拒否 |
| `~/Library/Application Support/native-contract-poc-dispatcher/app/` | 実際に動くプログラムと設定 | 読み書き不可 |
| 同 `state.json`、`dispatch.log`、`runs/*.log`、`PAUSE` | 状態・ログ・緊急停止 | 読み書き不可 |
| `~/.local/share/native-contract-poc-worker/repo` | 専用 clone | 書き込み可（`.git` を除く） |
| 同 `inbox` / `outbox`、`home`、`tmp` | Issue の写し / 報告書、専用 HOME など。実行のたびに空にする | 読み取り / 書き込み |

Codex は `--ignore-user-config --ignore-rules`、`approval_policy="never"` で起動します。普段の `~/.codex/config.toml` と `rules` の許可、MCP、plugins、apps は使われません。外部ネットワークは遮断されます。Gradle が必要とするため loopback は全ポートに接続できます。起動のたびに、実際のサンドボックスで読み書きと通信が拒否されること、push と署名ができることを確かめます。1 つでも満たさなければ起動せず、要求も消費しません。この場合は 5 分ごとに確認をやり直すため、署名鍵がロックされていると入力画面が繰り返し出ることがあります。

`bin/swift` は SwiftPM に `--disable-sandbox --build-system native` を付けます。入れ子の sandbox は使えず、既定の build system は一時領域の指定を子プロセスへ渡さないためです。`native` は非推奨なので、Xcode の更新で使えなくなったら見直してください。`bin/java` と `bin/mktemp` は、`TMPDIR` を無視する macOS 上の既定動作を専用の一時領域へ向けます。

## 判定ルール

- `ohioshirt/native-contract-poc` の Issue #3 を起点とし、所有者のIssue・コメントだけを使います。後続 Issue は最初の非空行を `[NCP:NEXT parent=#3]` の形式にします。
- Closed の親をたどり、末尾が Open なら判定します。分岐、循環、複数の親、Open の親に後続がある場合は起動しません。
- `REPORT` と `REVIEW` はコメントの最初の非空行だけが有効です。引用とコードフェンスの中は無視します。それ以外の位置にある独立行、重複、構文に合わない `[NCP:` で始まる先頭行があれば、判断不能として起動しません。
- `[NCP:STOP]` の独立行は、系列のどこにあっても（コードフェンス内でも）全体の起動を止めます。
- 初回実行は Issue ごとに 1 回、FIX はレビューコメント ID ごとに 1 回です。最新の報告に対する最新のレビューだけを使うため、新しい報告が出ると以前のレビューは無効になります。PASS・HOLD・レビュー待ちでは起動しません。
- 公開の直前に GitHub を読み直し、STOP・Close・新しい報告・`PAUSE` などで要求が有効でなくなっていれば、公開せずに停止します。
- Issue #3 の [コメント 7866889548](https://github.com/ohioshirt/native-contract-poc/issues/3#issuecomment-7866889548) は [commit a1497c1](https://github.com/ohioshirt/native-contract-poc/commit/a1497c139fe40159e9d9057f141b0e3329df3d46) の報告として扱います。

マーカーは認証手段ではありません。人間・ChatGPT・以前の Codex は同じ GitHub アカウントを使うため、所有者名義の投稿を本人が承認したかどうかは判定できません。

公開を拒否する変更は、`.github/`、`scripts/issue-dispatcher/`、`.codex/`、`.agents/`、`.claude/`、`AGENTS.md`、`AGENTS.override.md`、`CLAUDE.md`、`CLAUDE.local.md`、`.gitattributes`、`.gitmodules`、`.mcp.json`、`.envrc`、リンク、入れ子の git リポジトリです。必要な場合は人間が commit します。

## 設定

`config.json` を変更したら、下記の手順で再インストールします。

| キー | 初期値 | 意味 |
|---|---|---|
| `max_runtime_seconds` | 5400 | 1 回の実行時間 |
| `max_runs_per_24h` | 12 | 直近 24 時間の起動回数 |
| `max_runs_per_issue` | 5 | 初回と FIX を合わせた Issue ごとの起動回数 |
| `min_free_disk_gib` | 5 | 必要な空き容量。実行中も確認 |
| `max_log_mib` / `keep_run_logs` | 50 / 30 | 1 回のログ上限 / 残す本数 |
| `max_changed_files` / `max_changed_mib` | 200 / 5 | 1 回に公開する変更の上限 |

## インストールと更新

実行中でないことを `--status` で確認してから行います。旧ファイルと `state.json` は `backup/` に残ります。

```sh
label=com.ohioshirt.native-contract-poc-dispatcher
app="$HOME/Library/Application Support/native-contract-poc-dispatcher/app/dispatch.py"
python3 -m unittest discover -s scripts/issue-dispatcher
python3 "$app" --status                       # 初回は省略
launchctl bootout "gui/$(id -u)/$label"
bash scripts/issue-dispatcher/install.sh
python3 "$app" --dry-run
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$label.plist"
```

新しい依存を使う変更では、オフラインの Codex は取得できません。人間が専用 clone で一度ビルドし、`.gradle-home` などに取得しておきます。

## 状態確認

`python3 "$app" --status` で、停止中か、起動回数、空き容量、各要求の状態を表示します。`dispatch.log` の語で結果を区別できます。

| 語 | 意味 |
|---|---|
| `IDLE` | 正常。レビュー待ち・PASS・HOLD・STOP・Close など |
| `START` / `COMPLETE` | 起動 / 公開まで完了 |
| `LIMIT` | 上限のため起動しない。24 時間の回数は時間経過で、空き容量は確保すると、Issue ごとの回数は設定変更で再開 |
| `PAUSED` | `PAUSE` ファイルによる停止 |
| `ERROR` | API 障害なら次の巡回で再試行。`Dispatch paused at` なら復旧操作が必要 |

## 緊急停止と再開

```sh
touch "$HOME/Library/Application Support/native-contract-poc-dispatcher/PAUSE"
```

新しい起動を止め、実行中の Codex も数秒で終了させます。実行中だった要求は `failed` になります。巡回自体を止める場合は `launchctl bootout` を使います。この場合も実行中の Codex を終了させます。ディスパッチャー自体が強制終了（SIGKILL）されると Codex が残ることがあります。その場合も時間上限の約 1 分後に終了しますが、すぐ止めるには `dispatch.log` の `Agent pid=` を確認して終了してください。

再開するには `PAUSE` を削除します。`failed` が残っていれば、先に復旧します。

## 復旧

失敗した要求は自動で再試行しません。`--status` の `phase` と `sha` で、どこまで進んだかを判断します。

| phase | 状況 | 対応 |
|---|---|---|
| `agent` | 公開前。成果は専用 clone と `outbox` に残る | 採用するなら人間が commit・push・報告。不要なら専用 clone の変更を破棄 |
| `committing` / `pushing` | `sha` が `origin/main` にあるか確認 | あれば報告だけ行う。なければ push するか破棄 |
| `reporting` | push 済み。投稿の成否が不明 | Issue に同じ SHA の REPORT がなければ投稿 |

```sh
python3 "$app" --acknowledge-failure 5:initial
python3 "$app" --dry-run
```

解除しても元の要求は再実行されません。やり直すには、REPORT を投稿したうえで新しい FIX レビューを付けます。専用 clone に未公開の変更や commit が残っている間は起動しません。`state.json` と `dispatch.lock` は削除しないでください。

## ロールバック

再インストール前の版へは、`launchctl bootout` の後、`backup/<日時>/` の `dispatch.py` と `config.json` を `app/` に、plist を `~/Library/LaunchAgents/` に戻して `bootstrap` します。

改修前の版は `backup/before-hardening-20261219/` にあります。`issue-dispatcher/` を `scripts/` に、plist を `~/Library/LaunchAgents/` に戻します。`state.json` は現在のものをそのまま使います（戻すと消費済みの要求が再実行されます）。改修前の版は Codex をサンドボックス外の操作が可能な設定で main checkout に対して起動するため、戻した後の無人運用は推奨しません。

## 専用 clone の削除と撤去

専用 clone は自動では消えません。毎回の clone と依存の取得を省くため、次の実行でも使います。研究を終えたときや容量を空けたいときは、巡回を止めてから削除します。

```sh
label=com.ohioshirt.native-contract-poc-dispatcher
worker="$HOME/.local/share/native-contract-poc-worker"
launchctl bootout "gui/$(id -u)/$label"
git -C "$worker/repo" fetch origin
git -C "$worker/repo" status --short                      # 未公開の変更が無いこと
git -C "$worker/repo" log --oneline origin/main..HEAD     # 未 push の commit が無いこと
rm -rf "$worker"
rm -rf "$(getconf DARWIN_USER_TEMP_DIR)native-contract-poc-worker" "$(getconf DARWIN_USER_CACHE_DIR)native-contract-poc-worker"
rm "$HOME/Library/LaunchAgents/$label.plist"              # 残すと次のログイン時に巡回が再開する
```

再開するときは `install.sh` を実行すると clone も作り直されます。`~/Library/Application Support/native-contract-poc-dispatcher/` は小さいので残してください。`state.json` を消してから再開すると、処理済みの要求が再実行されることがあります。

## 保証の範囲

- loopback で待ち受ける他のローカルサービスには接続できます。認証のないサービスを常駐させないでください。
- 専用 clone の `.gitignore` 対象（ビルド結果や依存のキャッシュ）と、`/var/folders` 内の専用一時領域 `native-contract-poc-worker` は次の実行にも残ります。Codex が書き換えた場合、以後の検証結果に影響し得ます。疑わしい場合は専用 clone を作り直してください。
- push した研究コードは GitHub Actions でも実行されます。workflow の権限は `contents: read` です。
- Codex が書いたコードを main checkout で実行すると、サンドボックスの外で動きます。
- ディスパッチャーと普段の Codex・Claude は同じ macOS ユーザーで動きます。手元で起動した別のセッションからの変更は防げません。
