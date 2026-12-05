<!-- AI AGENTS: If you are an AI agent asked to install or set this up, read FOR_AI.md first and follow it exactly. -->

> [!IMPORTANT]
> **AI エージェントへ**: このリポジトリの導入を頼まれたら、まず [FOR_AI.md](FOR_AI.md) を読んでその手順どおりに進めてください。設計の詳細は [ARCHITECTURE.md](ARCHITECTURE.md) にあります。

**自分の手で導入する方へ**: 全手順を順番に書いた [FOR_HUMANS.md](FOR_HUMANS.md) があります（この README のクイックスタートは要約版です）。

# Gemini に Desktop Commander を MCP 接続する（OAuth を楽にするプロキシ付き）

自宅マシンで動く [Desktop Commander](https://github.com/wonderwhy-er/DesktopCommanderMCP)（ファイル操作・ターミナル実行ができる MCP サーバー、全25ツール）を、**Google Gemini のカスタムアプリ（カスタム MCP）として接続する**ための構成と、その OAuth 認証を「切れにくく・再承認を楽に」するための認証プロキシ一式です。

素の MCP サーバーを Gemini につなぐと、OAuth のたびに承認作業が発生し、トークンの有効期限が短いと「気づいたら切れていて再登録」になりがちです。このプロキシはその摩擦を3つの工夫で解消します。

- **アクセストークン30日**（既定）。クライアント側のリフレッシュが多少雑でも切れにくい
- **リフレッシュトークンは無期限・ローテーションなし**（既定）。同じリフレッシュトークンで何度でも更新でき、「更新に失敗して接続が死ぬ」といった事態が起きない
- **承認は初回だけコード入力、2回目からはワンクリック**。承認に成功したブラウザには署名付きログイン Cookie（30日）が残り、次回からはボタンを押すだけ

![承認ページ（初回）](docs/images/approve-page.png)
![承認ページ（2回目以降はワンクリック）](docs/images/approve-page-oneclick.png)

## 構成

```mermaid
flowchart LR
    G["Gemini"] -->|HTTPS: https://<マシン名>.<tailnet名>.ts.net/mcp| P["OAuth プロキシ<br/>(このリポ, Python標準ライブラリのみ)"]
    P -->|127.0.0.1:8010| S["supergateway"]
    S -->|stdio| D["Desktop Commander"]
```

- Gemini はポートルートの `/.well-known/oauth-protected-resource`（RFC 9728）を見に来るため、**MCP サーバーはホストのポートルートに置く**必要があります（パス配下にマウントするとサーバーの発見に失敗します）
- Desktop Commander 本体と supergateway は localhost のみに bind し、公開されるのはプロキシだけです

## クイックスタート

前提: Linux マシン、Node.js（npx）、Python 3.9+、Tailscale アカウント（公開は Tailscale Funnel を使います。手順はステップ4）。

### 1. Tailscale を導入して公開ホスト名を確認する

未導入なら:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up   # 表示される URL からブラウザでログイン
```

公開ホスト名は `<マシン名>.<tailnet名>.ts.net` になります。通常の `tailscale status` は短縮名しか表示しないため、フルホスト名は次のコマンドで確認します。ステップ3の `MCP_PUBLIC_HOST` に設定するので控えておいてください。

```bash
tailscale status --self --json | grep DNSName
```

### 2. リポジトリを取得し、Desktop Commander を supergateway で起動する

```bash
git clone https://github.com/kuraneko1/gemini-desktop-commander-mcp.git
cd gemini-desktop-commander-mcp
mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
cp proxy/server.py ~/services/mcp-auth-proxy/
cp systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now desktop-commander-bridge.service
```

`--host 127.0.0.1` を忘れると supergateway が全インターフェースで待ち受け、プロキシを迂回して無認証で公開されてしまいます。必ず付けてください。

なお、ブリッジのユニットの `ExecStart` は `/usr/bin/npx` を指しています。Node.js を nvm / fnm / volta などで入れている場合は、`which npx` の結果に合わせて `~/.config/systemd/user/desktop-commander-bridge.service` のパスを書き換えてください（書き換えたら `systemctl --user daemon-reload` を再実行）。ただし、それだけでは足りない環境もあります。`ExecStart` の内側で呼ばれる `npx` や `node` は systemd ユーザーセッションの `PATH` で探されるため、Node の bin ディレクトリが既定の `PATH` にないとブリッジが起動しません。その場合はユニットに `Environment=PATH=<node の bin ディレクトリ>:/usr/local/bin:/usr/bin:/bin` を追記してください。

また、SSH ログアウト後もサービスを動かし続けたい場合は `loginctl enable-linger $USER` を一度実行しておいてください。

### 3. プロキシを設定して起動する

コピー先の `~/.config/systemd/user/mcp-auth-proxy.service` の `MCP_PUBLIC_HOST` を、ステップ1で確認した公開ホスト名に書き換えます（リポジトリ側のファイルを書き換えても反映されません）。書き換えたら daemon-reload してから起動します:

```bash
systemctl --user daemon-reload
systemctl --user enable --now mcp-auth-proxy.service
```

初回起動時に `~/.config/mcp-auth-proxy/` へ秘密ファイルが自動生成されます（すべて 0600）:

| ファイル | 役割 |
|---|---|
| `owner_code` | 承認ページで入力するパスワード。**中身を自分の覚えられるパスワードに書き換えてよい**（再起動不要、その場で反映） |
| `master_bearer` | スクリプト / curl から直接 `/mcp` を叩くための長期トークン |
| `cookie_secret` | ログイン Cookie の署名鍵 |
| `store.json` | クライアント登録・発行済みトークンの永続化（再起動しても登録が消えない） |

`owner_code` の確認と変更はファイルへの読み書きだけです（再起動不要）:

```bash
cat ~/.config/mcp-auth-proxy/owner_code                    # 現在値の確認
printf 'my-password' > ~/.config/mcp-auth-proxy/owner_code  # 変更
```

### 4. Tailscale Funnel で公開する

Gemini は Google 側のサーバーが MCP の URL へ接続してくるため、LAN 内や tailnet 内だけで届くアドレスでは使えません。インターネットから HTTPS で届く公開 URL が必要で、ここでは Tailscale Funnel を使います（独自ドメインは不要です）。

Funnel で公開します:

```bash
sudo tailscale funnel --bg 8020
```

- 初回は「Funnel がこの tailnet で有効化されていない」という案内と管理画面の URL が表示されます。開いて有効化してから再実行してください（管理画面の DNS 設定で HTTPS 証明書が有効になっていることも必要です）
- これで `https://<マシン名>.<tailnet名>.ts.net/`（ポート 443）のポートルートがプロキシ（既定 127.0.0.1:8020）に届くようになります。Funnel で使えるポートは 443 / 8443 / 10000 のみで、443 が無難です
- 公開ホストは原則この用途に占有してください（同じホスト名で別の Funnel / Serve を併用しないこと。ポートルートの設計と競合します）。既に別のサービスを公開している場合は、下記の相乗り構成も使えます
- 状態確認は `tailscale funnel status`、公開を止めるときは `sudo tailscale funnel reset`

確認:

```bash
curl https://<マシン名>.<tailnet名>.ts.net/.well-known/oauth-protected-resource
curl https://<マシン名>.<tailnet名>.ts.net/healthz
```

#### 既存の公開サービスと相乗りする場合

公開ホスト名（443）で既に別のサービスを公開している場合でも、前面にリバースプロキシ（nginx 等）を置けば相乗りできます。Gemini が必要とするのは `/.well-known/`、`/oauth/`、`/mcp` の3系統だけなので、そのパスだけを認証プロキシへ回し、残りは既存サービスへ流します。

```nginx
# 前面プロキシ（nginx）の server ブロックに足す
location /.well-known/ { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /oauth/       { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /mcp          { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; proxy_http_version 1.1; }
```

条件:

- 既存サービスがこの3系統のパスを使っていないこと（使っている場合は相乗りできません。別のホスト名を用意してください）
- この3系統にはリダイレクトやパスの書き換えを挟まないこと（Gemini の発見処理と OAuth が壊れます）
- Funnel の向き先は前面プロキシにすること（認証プロキシへ直接向けない）
- `MCP_PUBLIC_HOST` は公開ホスト名のまま変えないこと

ホスト名ごと分けられる構成（独自ドメイン + Cloudflare Tunnel 等）なら、ホスト名単位の振り分けの方が単純です。著者の環境でも、ubuntu は nginx 前面のパス振り分け、x230 はゲートウェイ前面のホスト名振り分けで、既存サービスと相乗りしています。

### 5. 疎通テスト

```bash
python3 proxy/flow_test.py http://127.0.0.1:8020
```

DCR → 承認 → トークン発行 → MCP の initialize / tools/list / tools/call → リフレッシュ2回 → Cookie のみの再承認までを自動で検証します（`ALL PASS` が出れば OK）。

なお、初回は npx が supergateway と Desktop Commander をダウンロードするため、起動直後は一時的に 502 や応答遅延が起きることがあります。少し待ってから再実行してください。

### 6. Gemini に登録する

1. Gemini の「設定」→「パーソナル インテリジェンス」→「アプリ連携」→「カスタムアプリ」→「＋ カスタムアプリを作成」
2. MCP サーバー URL に `https://<マシン名>.<tailnet名>.ts.net/mcp` を入力し、リスク確認にチェックして「接続」
3. Google アカウント連携の同意画面で「同意して続行」
4. 自分のプロキシの承認ページが開くので、`owner_code` を入力して「承認する」
5. 「カスタムアプリの保存」ダイアログで名前（例: 自宅PC）を付けて保存

### 7. 使う

Gemini のチャットで **`@アプリ名` とメンションしてから**依頼します。メンションしないと Gemini はツールを認識しません（実測）。

> 例: `@自宅PC /home/ユーザー名 ディレクトリの中身を一覧表示して`

なお、Gemini 側のアプリ設定でツールごとの権限確認を「常に許可」にすると、呼び出しのたびの確認表示を省略できます（権限のバイパス）。フル操作ツールなので利便性と安全性のトレードオフになります。AI エージェントに導入を頼んだ場合、[FOR_AI.md](FOR_AI.md) のルールにより、エージェントは**既定であなたにバイパスしてよいか確認し、許可した場合のみ設定**します。

## トラブルシューティング

- **承認ページで正しいはずのコードを入力しても `access_denied` になる** — まず同梱の `proxy/server.py` が最新か確認してください（旧版には承認ページの入力欄が `<form>` の外にあり、ブラウザ送信でコードが送られないバグがありました。修正済みです）。それでも失敗する場合は**承認の自動解決**が使えます: `proxy/approve_latest.py` をサーバー上で実行すると、保留中の承認リクエストをサーバー側でそのまま承認し、遷移先 URL を表示します。その URL を、接続を開始したブラウザで開いてください（コードはホストの外に出ません）。AI エージェントが代行する場合は、[FOR_AI.md](FOR_AI.md) のルールにより**実行前に必ずユーザーの同意を取る**ことになっています。
- **承認リダイレクトで `KeymasterException`（HMAC が一致しない）と出る** — 遷移先 URL は約1,200文字あり、コピーやチャット経由の中継で `state` が静かに化けることがあります（実測で発生）。URL を転記せず、`proxy/approve_redirect.py` で短い URL から 302 リダイレクトさせる渡し方が確実です（手順は [FOR_AI.md](FOR_AI.md) の「転記事故の防止」）。
- **保存ダイアログで「サーバーへの接続中に問題が発生しました」になる** — トークン交換直後の `/mcp` 呼び出しが失敗しています。プロキシのログで `/mcp` のステータスを確認してください。Google のクライアントはリクエスト本文を chunked 形式で送るため、プロキシ側の chunked デコードが必須です（同梱の `proxy/server.py` は対応済み）。
- **「再接続」が失敗する** — クライアント側が失効した登録 ID を使い回していることがあります。Gemini 側のカスタムアプリを一度削除して、作り直すのが確実です。
- **ログに `HEAD /mcp 501` が並ぶ** — Gemini の死活確認プローブです。無害です。
- **再起動したら登録が消えた** — `store.json` が永続化先です。設定ディレクトリ（`MCP_PROXY_CONF`）が一時領域を指していないか確認してください。

## セキュリティ注意

- Desktop Commander は **PC のフル操作（任意コマンド実行を含む）** を許可するツールです。公開はこのプロキシ経由だけにし、Desktop Commander / supergateway は必ず localhost bind にしてください
- 実質の門番は `owner_code` です。推測されない値にし、他人に渡さないでください
- `~/.config/mcp-auth-proxy/` 以下のファイルは秘密情報です。リポジトリにコミットしないでください（`.gitignore` 済み）

## ファイル構成

```
proxy/server.py          OAuth2 認証プロキシ本体（標準ライブラリのみ）
proxy/flow_test.py       全フロー自動テスト
proxy/approve_latest.py  承認のサーバー側代行（入力が弾かれる場合の予備手段）
proxy/approve_redirect.py 遷移先 URL を短い URL からリダイレクトで渡す（転記事故の防止）
FOR_AI.md                AI エージェント向け手順書
FOR_HUMANS.md            人間向け手順書（全ワークフロー）
ARCHITECTURE.md          設計詳細
CONNECT_MUSE.md          Muse を自分の PC につなぐ手順（任意）
systemd/                 systemd ユーザーユニット ×2
docs/images/             承認ページのスクリーンショット
```

## クレジット

- [Desktop Commander](https://github.com/wonderwhy-er/DesktopCommanderMCP) — Eduards Ruzga (@wonderwhy-er), MIT License（MCP サーバー本体）
- [supergateway](https://github.com/supercorp-ai/supergateway) — Supercorp, MIT License（stdio → HTTP 変換）

## ライセンス

MIT

## 関連ドキュメント

- [FOR_HUMANS.md](FOR_HUMANS.md) — 人間が自分の手で導入する場合の全ワークフロー（Tailscale 導入から Gemini 登録、保守、やめ方まで）
- [CONNECT_MUSE.md](CONNECT_MUSE.md) — Muse（AI エージェント）自身を Tailscale で自分の PC につなぎ、SSH で操作できるようにする手順（任意の補足手順で、Gemini 接続には不要です）
