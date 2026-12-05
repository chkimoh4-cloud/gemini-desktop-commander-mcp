# 人間向け手順書 — 自分の手で全部やる場合の全ワークフロー

このリポジトリの構成（Gemini に Desktop Commander を MCP 接続する仕組み）を、AI エージェントに頼らず**人間が最初から最後まで自分の手で導入する**ための手順書です。AI に任せる場合は [FOR_AI.md](FOR_AI.md) を渡してください。

所要時間の目安は30〜45分です。詰まったら [FOR_AI.md](FOR_AI.md) の「切り分け」も見てください。

## 全体像

導入の流れは大きく5段階です（この手順書の §1〜§6 に対応します）。

1. Tailscale を入れて、PC の公開ホスト名を用意する
2. Desktop Commander と認証プロキシを PC 上で起動する
3. Tailscale Funnel でプロキシだけを公開する
4. 疎通テストで全フローが通ることを確認する
5. Gemini にカスタムアプリとして登録し、承認を通す

そのあと §7 でツール権限を設定し、§8 で動作確認、§9〜§10 が保守と撤収です。

前提: Linux（systemd、実機＋CI 検証済み）/ macOS（E2E は CI 検証済み・launchd は構文チェック済み）/ Windows（PowerShell + Task Scheduler、CI 検証済み）、Node.js **22.12+**（npx）、Python 3.9+、Google アカウント（Gemini）、Tailscale アカウント。

## 1. Tailscale の導入

- **Linux**:
  ```bash
  curl -fsSL https://tailscale.com/install.sh | sh
  sudo tailscale up   # 表示される URL をブラウザで開いてログイン
  ```
- **macOS / Windows**: [Tailscale 公式サイト](https://tailscale.com/download) からアプリをインストールしてログインします（macOS App Store 版は `PATH` に `tailscale` が置かれないため、CLI は `/Applications/Tailscale.app/Contents/MacOS/Tailscale` を使います）。

ログインできたら、公開ホスト名を確認します。通常の `tailscale status` は短縮名しか表示しないので、フルホスト名は次のコマンドで確認します:

```bash
# Linux / macOS
tailscale status --self --json | grep DNSName

# Windows (PowerShell)
tailscale status --self --json | Select-String DNSName
```

ホスト名は `<マシン名>.<tailnet名>.ts.net` という形です。あとで何度も使うので控えておいてください。

## 2. Desktop Commander（ブリッジ）と認証プロキシの起動

まずリポジトリを取得します:

```bash
git clone https://github.com/kuraneko1/gemini-desktop-commander-mcp.git
cd gemini-desktop-commander-mcp
```

### macOS の場合（launchd）

同梱のスクリプト1本で `~/services/mcp-auth-proxy/` への配置と `~/Library/LaunchAgents/` への常駐登録・起動まで行います（手順3の `MCP_PUBLIC_HOST` 設定も含むので、実行後はそのまま手順3の `owner_code` 確認へ進んでください）:

```bash
./launchd/install.sh <マシン名>.<tailnet名>.ts.net
curl -s http://127.0.0.1:8020/healthz   # "ok" と返れば起動しています
```

### Windows の場合（PowerShell / タスクスケジューラ）

PowerShell で同梱のスクリプトを実行すると、`%USERPROFILE%\services\mcp-auth-proxy\` への配置と、ログオン時自動起動タスク（`DesktopCommanderBridge` / `McpAuthProxy`）の登録・起動まで行います（実行後は手順3の `owner_code` 確認へ進んでください。Windows 既定の ExecutionPolicy が `Restricted` のため `-ExecutionPolicy Bypass` 付きで実行します）:

```powershell
powershell -ExecutionPolicy Bypass -File .\windows\install-tasks.ps1 -PublicHost <マシン名>.<tailnet名>.ts.net
Invoke-RestMethod http://127.0.0.1:8020/healthz   # "ok" と返れば起動しています
```

### Linux の場合（systemd）

リポジトリのファイルを配置してブリッジを起動します:

```bash
mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
cp proxy/server.py ~/services/mcp-auth-proxy/
cp systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now desktop-commander-bridge.service
```

ブリッジのユニットには `--host 127.0.0.1` が入っています。**この指定を外すと Desktop Commander が認証なしで直接公開されてしまいます。**絶対に外さないでください。

補足: ユニットの `ExecStart` は `/usr/bin/npx` を指しています。nvm / fnm / volta などで Node.js を入れている場合は `which npx` の結果に合わせて書き換えてください（書き換えたら `systemctl --user daemon-reload` を再実行）。それでもブリッジが起動しない場合は、内側で呼ばれる `npx` / `node` が systemd ユーザーセッションの `PATH` で見つかっていない可能性があります。ユニットに `Environment=PATH=<node の bin ディレクトリ>:/usr/local/bin:/usr/bin:/bin` を追記してください。また、SSH ログアウト後もサービスを動かし続けたい場合は `loginctl enable-linger $USER` を一度実行しておいてください。

## 3. 認証プロキシの起動

`~/.config/systemd/user/mcp-auth-proxy.service` の `MCP_PUBLIC_HOST` を、手順1の公開ホスト名（スキームなし）に書き換えます:

```
Environment=MCP_PUBLIC_HOST=<マシン名>.<tailnet名>.ts.net
```

書き換えたら、反映のために daemon-reload してから起動します:

```bash
systemctl --user daemon-reload
systemctl --user enable --now mcp-auth-proxy.service
curl -s http://127.0.0.1:8020/healthz   # "ok" と返れば起動しています
```

初回起動で `~/.config/mcp-auth-proxy/` に秘密ファイルが自動生成されます（すべて権限 0600）:

| ファイル | 役割 |
|---|---|
| `owner_code` | 承認ページで入力するパスワード。**自動生成のランダム文字列のまま使うのが推奨**（任意コマンド実行ツールのため、書き換える場合も推測されない十分長い文字列にしてください。再起動不要、その場で反映） |
| `master_bearer` | スクリプトや curl から直接 `/mcp` を叩くための長期トークン |
| `cookie_secret` | 承認ログイン Cookie の署名鍵（触らない） |
| `store.json` | クライアント登録とトークンの永続化（触らない） |

`owner_code` の確認と変更のコマンド例:

```bash
cat ~/.config/mcp-auth-proxy/owner_code                    # 現在値の確認
printf 'my-password' > ~/.config/mcp-auth-proxy/owner_code  # 変更
```

## 4. Tailscale Funnel で公開する

Gemini は Google 側のサーバーが接続してくるので、インターネットから届く公開 URL が必要です。

```bash
sudo tailscale funnel --bg 8020
```

- 初回は「Funnel が有効化されていない」という案内と管理画面の URL が表示されます。開いて有効化してから、同じコマンドを再実行してください（管理画面の DNS 設定で HTTPS 証明書が有効になっていることも必要です）
- これで `https://<マシン名>.<tailnet名>.ts.net/`（ポート 443）がプロキシ（127.0.0.1:8020）に届くようになります。Funnel で使えるポートは 443 / 8443 / 10000 のみで、443 が無難です
- このホスト名は原則 MCP 用に占有してください（同じホスト名で別の Funnel / Serve を併用すると、ポートルートの設計と競合します）。既に別のサービスを公開している場合は、前面のリバースプロキシでパスを振り分ける相乗りもできます（下の「既存の公開サービスと相乗りする場合」参照）
- 状態確認は `tailscale funnel status`、公開を止めるときは `sudo tailscale funnel reset`

### 既存の公開サービスと相乗りする場合

公開ホスト名（443）で既に別のサービスを公開している場合でも、前面にリバースプロキシ（nginx 等）を置けば相乗りできます。Gemini が必要とするのは `/.well-known/`、`/oauth/`、`/mcp` の3系統だけなので、そのパスだけを認証プロキシへ回し、残りは既存サービスへ流します。

```nginx
# 前面プロキシ（nginx）の server ブロックに足す
location /.well-known/ { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /oauth/       { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /mcp          { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; proxy_http_version 1.1; proxy_buffering off; }
```

条件:

- 既存サービスがこの3系統のパスを使っていないこと（使っている場合は相乗りできません。別のホスト名を用意してください）
- この3系統にはリダイレクトやパスの書き換えを挟まないこと（Gemini の発見処理と OAuth が壊れます）
- Funnel の向き先は前面プロキシにすること（認証プロキシへ直接向けない）
- `MCP_PUBLIC_HOST` は公開ホスト名のまま変えないこと

ホスト名ごと分けられる構成（独自ドメイン + Cloudflare Tunnel 等）なら、ホスト名単位の振り分けの方が単純です。著者の環境でも、ubuntu は nginx 前面のパス振り分け、x230 はゲートウェイ前面のホスト名振り分けで、既存サービスと相乗りしています。

## 5. 疎通テスト

公開できたら、外から見えることを確認します:

```bash
curl https://<マシン名>.<tailnet名>.ts.net/.well-known/oauth-protected-resource
curl https://<マシン名>.<tailnet名>.ts.net/healthz
```

次に、全フロー（登録 → 承認 → トークン発行 → ツール呼び出し → リフレッシュ → Cookie 再承認）の自動テストを回します:

```bash
python3 proxy/flow_test.py http://127.0.0.1:8020
```

`ALL PASS` と出ればサーバー側は完成です。

なお、初回は npx が supergateway と Desktop Commander をダウンロードするため、起動直後は一時的に 502 や応答遅延が起きることがあります。その場合は少し待ってから再実行してください。

## 6. Gemini に登録する

ここからはブラウザ操作です。

1. Gemini（https://gemini.google.com）を開き、「設定」→「パーソナル インテリジェンス」→「アプリ連携」へ進む
2. 「カスタムアプリを作成」を押し、MCP サーバー URL に `https://<マシン名>.<tailnet名>.ts.net/mcp` を入力して「次へ」
3. リスク確認のチェックボックスにチェックして「接続」
4. Google アカウントの連携同意画面で「同意して続行」
5. **承認ページ**（自分のホスト名のページ、「MCP 接続の承認」）が開くので、`owner_code` に手順3で設定したパスワードを入力して「承認する」
6. 「カスタムアプリの保存」ダイアログが出たら、わかりやすい名前（例: 自宅PC）を付けて保存

これで接続完了です。連携ページにアプリが「接続済み」で表示され、操作（ツール）が25件前後見えるはずです。

### 承認で詰まったら

- **2回目以降もワンクリックにならず、毎回 `owner_code` を求められる**: ワンクリック承認は、リダイレクト先のホストが `MCP_TRUSTED_REDIRECT_HOSTS`（既定 `oauth-redirect.googleusercontent.com,gemini.google.com`）にある場合だけです。Gemini が別のホストを使う場合は、承認画面に表示されるリダイレクト先ホスト（プロキシのログ `approved ... redirect_host=` にも出ます）を確認し、そのホストをサービスの環境変数 `MCP_TRUSTED_REDIRECT_HOSTS`（カンマ区切り）に追加して再起動してください。分からなければそのまま毎回入力する運用でも安全です

- **正しいはずのコードを入力しても `access_denied` になる**: パスワードマネージャーの自動入力などで入力値が化けることがあります（実測あり）。欄を一度空にして、ゆっくり手入力し直してみてください。それでもうまくいかない場合は予備手段として `proxy/approve_latest.py` があります（サーバー上で承認を代行するスクリプト。使い方は FOR_AI.md の「承認の自動解決フロー」参照）
- **保存ダイアログが出ず「接続中に問題が発生しました」になる**: 一度アプリを削除して、手順6を最初からやり直してください。再試行で直る場合があります

## 7. ツール権限の設定

アプリの詳細設定で、ツールごとに「呼び出しのたびに確認する」か「常に許可」かを選べます。

- 既定（確認あり）: 安全ですが、使うたびに許可操作が要ります
- すべて「常に許可」: 楽ですが、Desktop Commander は任意コマンド実行を含むフル操作ツールです。**自分の PC を Gemini から自由に操作させるのと同じ**だということを理解したうえで選んでください

## 8. 動作確認

Gemini で新しいチャットを開き、入力欄で `@` を打って自分のアプリを選んでから依頼します:

```
@自宅PC /home/<ユーザー名> ディレクトリの中身を一覧表示して
```

**メンションしないと Gemini はツールを認識しません**（仕様です。実測）。実際のディレクトリ名が返ってきたら成功です。

## 9. 日常の保守

- トークンの有効期限は30日で、クライアント側が自動更新するので、普段は意識する必要がありません
- PC やサービスを再起動しても Gemini の登録は消えません（`store.json` に永続化されています）
- `owner_code` を変えたくなったら `~/.config/mcp-auth-proxy/owner_code` の中身を書き換えるだけです（再起動不要）
- ログの確認:
  - Linux: `journalctl --user -u mcp-auth-proxy.service -f`
  - macOS: `tail -f ~/Library/Logs/mcp-auth-proxy.log`
  - Windows (PowerShell): `Get-Content "$HOME\.config\mcp-auth-proxy\proxy.log" -Wait`
- **トークンや Cookie の漏洩が疑われる場合の緊急失効**（`owner_code` の書き換えだけでは発行済みのアクセストークン・リフレッシュトークン・ログイン Cookie・`master_bearer` は失効しません）:
  1. 認証プロキシを停止する（例 Linux: `systemctl --user stop mcp-auth-proxy.service`）
  2. `~/.config/mcp-auth-proxy/` 内の `store.json`・`owner_code`・`master_bearer`・`cookie_secret` を削除する
  3. 認証プロキシを再起動する（秘密ファイルが新しいランダム値で自動再生成されます）
  4. Gemini 側のカスタムアプリを作り直す

## 10. やめるとき

1. Gemini のアプリ連携からカスタムアプリを削除
2. `sudo tailscale funnel reset`（macOS / Windows は `tailscale funnel reset`）で公開を停止
3. 常駐サービスを停止・削除:
   - Linux: `systemctl --user disable --now mcp-auth-proxy.service desktop-commander-bridge.service`
   - macOS: `./launchd/uninstall.sh`
   - Windows (PowerShell): `powershell -ExecutionPolicy Bypass -File .\windows\uninstall-tasks.ps1`
