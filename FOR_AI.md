# FOR_AI.md — AI エージェント向け導入手順

このリポジトリ（Gemini に Desktop Commander を MCP 接続するための OAuth プロキシ一式）を対象マシンに導入する手順。ユーザーの指示で導入する場合のみ実行すること。

## ハードルール

1. **秘密情報を出力・記録しない。** `owner_code`、`master_bearer`、`cookie_secret`、`store.json` の中身を、チャット・ログ・コミット・メモリに書かない。存在確認はファイル名と権限（0600）まで。ハッシュの先頭数文字での照合は可。
2. **`owner_code` の入力はユーザーが行う。** Gemini 登録フローの承認ページでは、コードを入力せずに停止し、ユーザーに操作を引き継ぐ。サーバー側で承認を代行する「自動解決」（`proxy/approve_latest.py`）は、**毎回、実行前に必ずユーザーへ「承認をサーバー側で自動解決してもいいですか」と確認し、明示的な同意を得てから**使うこと。過去の同意や推測で代用しない（詳細は下の「承認の自動解決フロー」）。
3. **Desktop Commander / supergateway を localhost 以外に bind しない。** supergateway の `--host 127.0.0.1` は必須。公開はプロキシ経由だけ。
4. **稼働中の既存サービスを勝手に止めない。** ポート（既定: プロキシ 8020、上流 8010）が使用中なら、既定値を変えるかユーザーに確認する。
5. 公開ホスト名・ユーザー名などの環境固有値を、このリポジトリのファイルに書き戻さない（導入先の systemd ユニットの Environment 行だけに書く）。

## 導入手順

前提: Linux（systemd、実機＋CI 検証済み）/ macOS（E2E は CI 検証済み・launchd は構文チェック済み）/ Windows（PowerShell + Task Scheduler、CI 検証済み）、Node.js **22.12+**（npx が使えること）、Python 3.9+、Tailscale（公開は Funnel を使う。未導入なら公式インストーラ/公式アプリで導入しログインまで済ませる）。

まず対象マシンの OS を確認し、OS に合わせてステップ1〜3を実行する:

- **macOS の場合**: リポジトリ取得後、`./launchd/install.sh <公開ホスト名>` を実行するだけで配置・`MCP_PUBLIC_HOST` 設定・LaunchAgent 登録・起動まで完了する。`curl -s http://127.0.0.1:8020/healthz` で `ok` を確認し、ステップ4へ進む（ログは `~/Library/Logs/mcp-auth-proxy.log`）。
- **Windows の場合**: PowerShell で `powershell -ExecutionPolicy Bypass -File .\windows\install-tasks.ps1 -PublicHost <公開ホスト名>` を実行するだけで配置・`public_host` 保存・Scheduled Task 登録・起動まで完了する。`Invoke-RestMethod http://127.0.0.1:8020/healthz` で `ok` を確認し、ステップ4へ進む（ログは `$HOME\.config\mcp-auth-proxy\proxy.log`）。
- **Linux の場合**: 以下のステップ1〜3を実行する。

1. 配置（リポジトリ未取得なら先に `git clone https://github.com/kuraneko1/gemini-desktop-commander-mcp.git` を実行し、そのディレクトリに入ってから）:
   ```bash
   mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
   cp proxy/server.py ~/services/mcp-auth-proxy/
   cp systemd/desktop-commander-bridge.service systemd/mcp-auth-proxy.service ~/.config/systemd/user/
   ```
2. `~/.config/systemd/user/mcp-auth-proxy.service` の `MCP_PUBLIC_HOST` を公開ホスト名（スキームなし）に書き換える。ポートを変える場合は `MCP_PROXY_PORT` / `MCP_UPSTREAM_PORT` とブリッジ側の `--port` を揃える。
3. 起動:
   ```bash
   systemctl --user daemon-reload
   systemctl --user enable --now desktop-commander-bridge.service mcp-auth-proxy.service
   systemctl --user is-active desktop-commander-bridge.service mcp-auth-proxy.service
   curl -s http://127.0.0.1:8020/healthz   # -> ok
   ```
   初回起動で `~/.config/mcp-auth-proxy/` に秘密ファイルが自動生成される。`ls -l` で 0600 を確認する（中身は見ない）。
   ブリッジが起動しない場合は Node.js の配置を確認する。ユニットの `ExecStart` は `/usr/bin/npx` だが、nvm / fnm / volta 環境では `which npx` の結果に書き換えるだけでは不十分で、内側の `npx` / `node` が systemd ユーザーセッションの `PATH` で見つからないと落ちる。その場合はブリッジのユニットに `Environment=PATH=<node の bin ディレクトリ>:/usr/local/bin:/usr/bin:/bin` を追記する。また、SSH ログアウト後も動かし続けるなら `loginctl enable-linger $USER` を一度実行しておく。
4. 公開（Tailscale Funnel）: Gemini は Google 側サーバーから接続してくるため公開 URL が必須で、tailnet 内限定のアドレスでは動かない。公開ホスト名は `<マシン名>.<tailnet名>.ts.net` で、`MCP_PUBLIC_HOST` と一致させる。フルホスト名は通常の `tailscale status` には出ないため、`tailscale status --self --json | grep DNSName` で確認する。公開ホストは原則この用途に占有させる（他の Funnel / Serve と併用しない）。ただし既存の公開サービスが同じホスト名の 443 を使っている場合は、占有を強制せず、前面リバースプロキシで `/.well-known/`・`/oauth/`・`/mcp` の3系統だけを認証プロキシへ回す相乗り構成を提案する（[FOR_HUMANS.md](FOR_HUMANS.md) ステップ4の「既存の公開サービスと相乗りする場合」参照）。
   ```bash
   sudo tailscale funnel --bg 8020   # 初回は案内 URL を開いて Funnel を有効化してから再実行（管理画面で HTTPS 証明書の有効化も必要）
   tailscale funnel status           # https://<マシン名>.<tailnet名>.ts.net (Funnel on) を確認
   ```
   そのうえで外部から確認:
   ```bash
   curl https://<公開ホスト>/.well-known/oauth-protected-resource   # JSON が返ること
   curl -X POST https://<公開ホスト>/oauth/register -H 'Content-Type: application/json' \
     -d '{"redirect_uris":["https://example.com/cb"],"client_name":"probe"}'  # 201 が返ること
   ```
5. 全フロー検証:
   ```bash
   python3 proxy/flow_test.py http://127.0.0.1:8020   # ALL PASS を確認
   ```
   flow_test はホスト上で `owner_code` を読むため、秘密はホスト外に出ない。
6. Gemini 登録（ユーザーと一緒に）:
   - Gemini → 設定 → パーソナル インテリジェンス → アプリ連携 → カスタムアプリ → 作成 → `https://<公開ホスト>/mcp` → 接続 → 同意
   - 承認ページが開いたら**停止**し、ユーザーに `owner_code` の入力を任せる（ハードルール2）
   - 保存ダイアログでアプリ名を付けて保存したら、連携ページで「接続済み」と25件前後の操作（ツール）が表示されることを確認
   - チャットで `@アプリ名` とメンションして「ホームディレクトリの一覧を表示して」と送り、実物の一覧が返れば完了。**メンションなしではツールを使わないのが Gemini の仕様**（失敗ではない）

## 承認の自動解決フロー（ユーザー確認が必須）

承認ページでユーザーのコード入力が弾かれる（`access_denied`）場合などに使える予備手段。**勝手に実行してはいけない。** 手順:

1. ユーザーに状況を伝え、**「承認をサーバー側で自動解決してもいいですか」と必ず確認する**。同意が得られなければ使わない（ユーザーが自分で入力するのを待つ）。
2. 同意が得られたら、対象ホスト上で `proxy/approve_latest.py` を実行する（macOS / Windows など systemd 外の環境では `MCP_PROXY_LOG` にプロキシのログファイルパスを指定して実行する）。これはジャーナルまたはログから保留中の Gemini の authorize リクエストを取り出し、`owner_code` をホスト内だけで使って承認を送信し、遷移先 URL（ワンタイム・10分有効・PKCE で Gemini に紐付いた認可コードを含む）を表示するスクリプト。`owner_code` 自体はホストの外に出ない。
3. 表示された URL を、接続フローを開始したユーザーのブラウザで開く（開く操作はユーザーに任せても、ブラウザ操作の許可がある範囲で代行してもよい）。**ただし URL の渡し方には下記の「転記事故の防止」を必ず守ること。また、Google 側のセッションは短命で、「接続」を押してから十数分空くと `Session token is expired` で失敗する（実測）。承認の発行とリダイレクトは間を空けずに続けて行うこと。失敗したら新しいフローで承認ページまで進み直し、新しい承認を発行する。**
4. Gemini の連携ページで「接続済み」になったことと、チャットで `@アプリ名` メンション付きの実呼び出しが成功することを確認して完了とする。

この確認は**毎回**必要。前回同意したからといって次回も自動で代行しない。

### 遷移先 URL の渡し方（転記事故の防止）

遷移先 URL は約1,200文字の高エントロピー文字列で、`state` だけでも約1,000文字ある。これをチャットやエージェントのテキストとして中継すると、**途中で静かに化けて** Google 側で弾かれる（`KeymasterException: Ciphertext HMAC does not verify`。実測で発生）。URL を自分の文章として再入力・転記してはいけない。代わりに短縮 URL リダイレクトで渡す:

1. 遷移先 URL をホスト上の 0600 ファイルに保存する（テキストとしてホスト外に出さず、`/tmp` ではなく `~/.config/mcp-auth-proxy/` 配下へ保存。`umask 077` は Linux/macOS 向け）:
   ```bash
   (umask 077 && python3 proxy/approve_latest.py | grep '^LOCATION:' | sed 's/^LOCATION: //' > ~/.config/mcp-auth-proxy/loc.txt)
   ```
2. 保存した URL の `state` が、承認ページの URL のものと一致することを**ホスト上で**照合する（先頭と末尾の断片を grep で確認する程度でよい。全文を表示しない）。
3. `proxy/approve_redirect.py ~/.config/mcp-auth-proxy/loc.txt 18799` を起動し、表示されるワンショット URL（192bit トークン、初回リダイレクトまたは180秒で自動終了）を確認する。空きポート（例: Funnel の 10000）をこのポートへ一時的に向ける:
   ```bash
   sudo tailscale funnel --bg --https=10000 http://127.0.0.1:18799
   ```
4. ブラウザで `https://<公開ホスト>:10000/go-<トークン>` を開く。302 で正確な遷移先 URL に飛び、スクリプトは自動終了する。
5. 終わったら後片付け: Funnel の一時ルートを消す（`sudo tailscale funnel --https=10000 off`）、ファイルを破棄する（`rm -f ~/.config/mcp-auth-proxy/loc.txt`）。

## ツール権限のバイパス（ユーザー確認が必須）

Gemini 側のアプリ設定では、ツールごとに呼び出し時の権限確認（許可を求める表示）を出すか、全ツールを「常に許可」にして確認を省略（バイパス）するかを選べる。Desktop Commander は任意コマンド実行を含むフル操作ツールなので、バイパスは利便性と安全性のトレードオフになる。

- 導入時、エージェントは**既定でユーザーに「ツール呼び出しの権限確認を全部バイパス（常に許可）にしてよいですか」と確認する**こと
- **ユーザーの許可が得られた場合のみ**、対象アプリの全ツールを「常に許可」に設定する
- 許可が得られなければ、ツールごとの確認が出る既定のままにしておく（その状態でも利用はできる）
- 勝手にバイパスしない。過去の許可を別のアプリや別の機会に流用しない

## 切り分け

| 症状 | 見るところ |
|---|---|
| Gemini がサーバーを発見できない | ポートルートで `/.well-known/oauth-protected-resource` が返るか。パス配下マウントは不可 |
| 承認で `access_denied` | 入力値の化け（自動入力・IME）。ユーザーの同意を得たうえで `proxy/approve_latest.py` でサーバー側代行 |
| 承認リダイレクトで `KeymasterException` / state 不一致 | 遷移先 URL の転記事故。上の「転記事故の防止」の短縮 URL リダイレクトで渡し直す |
| リダイレクト先で `Session token is expired` | Google 側セッションの期限切れ。「接続」から承認リダイレクトまでの間隔が長すぎる。新しいフローで承認ページまで進み直し、承認を発行し直して即リダイレクトする |
| 保存ダイアログで「サーバーへの接続中に問題が発生しました」 | トークン交換後の `/mcp` が 400 になっていないかプロキシのログを見る。Google のクライアントは本文を chunked で送るため、プロキシが chunked をデコードできることが必須（同梱の `server.py` は対応済み）。前段に nginx 等がいる構成では表面化しない |
| 接続が数日で切れる | アクセストークン TTL とリフレッシュ設定（`MCP_ACCESS_TTL` / `MCP_REFRESH_ROTATE`）。既定は30日／非ローテーション |
| 再起動で登録が消える | `MCP_PROXY_CONF` の `store.json` が永続領域にあるか |
| `HEAD /mcp 501` のログ | Gemini のプローブ。無害 |
| 上流 502 | `desktop-commander-bridge.service` の状態と `npx` の初回ダウンロード完了を待つ（初回 initialize は遅い） |

## やってはいけないこと

- 秘密ファイルの中身をユーザーにチャットで送らせる／自分が読み上げて確認する
- 承認ページのコード入力を、ユーザーの明示的な許可なく代行する
- 公開 URL を検証せずに「接続できました」と報告する（必ず flow_test と Gemini 実チャットの両方で確認）
