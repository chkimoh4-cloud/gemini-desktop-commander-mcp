# 사용자용 설치 설명서 — 처음부터 끝까지 직접 구축하는 전체 워크플로

이 저장소의 구성(Gemini에 Desktop Commander를 MCP로 연결하는 구조)을 AI 에이전트에게 맡기지 않고 **사용자가 처음부터 끝까지 직접 설치**하기 위한 설명서입니다. AI에게 맡길 때는 [FOR_AI.md](FOR_AI.md)를 전달하세요.

예상 소요 시간은 약 30~45분입니다. 진행 중 문제가 생기면 [FOR_AI.md](FOR_AI.md)의 문제 진단 표도 함께 참고하세요.

## 전체 흐름

설치 과정은 크게 5단계로 나뉩니다(이 문서의 §1~§5에 해당합니다).

1. Tailscale을 설치해 PC의 공개 호스트명 준비하기
2. Desktop Commander와 인증 프록시를 PC에서 실행하기
3. Tailscale Funnel로 프록시만 외부에 공개하기
4. 통합 테스트로 전체 흐름이 정상 동작하는지 확인하기
5. Gemini에 커스텀 앱으로 등록하고 승인 완료하기

이후 §6에서 도구 권한을 설정하고, §7에서 동작을 확인하며, §8~§9는 일상적인 유지보수와 제거 방법입니다.

사전 요구사항: Linux(systemd, 실기+CI 검증 완료) / macOS(E2E는 CI 검증 완료, launchd는 문법 검증 완료) / Windows(PowerShell + Task Scheduler, CI 검증 완료), Node.js **22.12+**(npx), Python 3.9+, Google 계정(Gemini), Tailscale 계정.

## 1. Tailscale 설치

- **Linux**:
  ```bash
  curl -fsSL https://tailscale.com/install.sh | sh
  sudo tailscale up   # 출력되는 URL을 브라우저에서 열어 로그인
  ```
- **macOS / Windows**: [Tailscale 공식 사이트](https://tailscale.com/download)에서 앱을 설치하고 로그인합니다(macOS App Store 버전은 `PATH`에 `tailscale`이 등록되지 않으므로 CLI는 `/Applications/Tailscale.app/Contents/MacOS/Tailscale`을 사용합니다).

로그인을 마쳤다면 공개 호스트명을 확인합니다. 일반 `tailscale status`에는 짧은 이름만 나오므로 전체 호스트명은 아래 명령으로 확인합니다.

```bash
# Linux / macOS
tailscale status --self --json | grep DNSName

# Windows (PowerShell)
tailscale status --self --json | Select-String DNSName
```

호스트명은 `<머신명>.<tailnet명>.ts.net` 형태입니다(끝의 마침표 제외). 이후 단계에서 반복 사용하므로 메모해 두세요.

## 2. Desktop Commander(브리지)와 인증 프록시 실행

먼저 저장소를 가져옵니다.

```bash
git clone https://github.com/chkimoh4-cloud/gemini-desktop-commander-mcp.git
cd gemini-desktop-commander-mcp
```

### macOS의 경우 (launchd)

포함된 스크립트 한 줄로 `~/services/mcp-auth-proxy/` 배치와 `~/Library/LaunchAgents/` 상주 등록 및 실행까지 한 번에 처리됩니다(3단계의 `MCP_PUBLIC_HOST` 설정도 포함되므로, 실행 후에는 바로 3단계의 `owner_code` 확인으로 넘어가세요).

```bash
./launchd/install.sh <머신명>.<tailnet명>.ts.net
curl -s http://127.0.0.1:8020/healthz   # "ok"가 반환되면 정상 실행 중
```

### Windows의 경우 (PowerShell / 작업 스케줄러)

PowerShell에서 포함된 스크립트를 실행하면 `%USERPROFILE%\services\mcp-auth-proxy\` 배치와 로그온 시 자동 실행 작업(`DesktopCommanderBridge` / `McpAuthProxy`) 등록 및 실행까지 한 번에 처리됩니다(실행 후에는 3단계의 `owner_code` 확인으로 넘어가세요. Windows 기본 ExecutionPolicy가 `Restricted`인 경우가 많아 `-ExecutionPolicy Bypass`를 붙여 실행합니다).

```powershell
powershell -ExecutionPolicy Bypass -File .\windows\install-tasks.ps1 -PublicHost <머신명>.<tailnet명>.ts.net
Invoke-RestMethod http://127.0.0.1:8020/healthz   # "ok"가 반환되면 정상 실행 중
```

### Linux의 경우 (systemd)

저장소 파일을 배치하고 브리지를 실행합니다.

```bash
mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
cp proxy/server.py ~/services/mcp-auth-proxy/
cp systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now desktop-commander-bridge.service
```

브리지 유닛 파일에는 `--host 127.0.0.1` 옵션이 포함되어 있습니다. **이 옵션을 빼면 Desktop Commander가 인증 없이 외부에 직접 노출될 수 있으므로 절대 제거하지 마세요.**

참고: 유닛의 `ExecStart`는 `/usr/bin/npx`를 가리킵니다. nvm / fnm / volta 등으로 Node.js를 설치한 경우에는 `which npx` 결과에 맞게 경로를 수정하세요(수정 후 `systemctl --user daemon-reload` 재실행). 그래도 브리지가 뜨지 않으면 내부에서 호출되는 `npx` / `node`를 systemd 사용자 세션의 `PATH`에서 찾지 못하는 경우일 수 있습니다. 이때는 브리지 유닛에 `Environment=PATH=<node의 bin 디렉터리>:/usr/local/bin:/usr/bin:/bin`을 추가하세요. 또한 SSH 로그아웃 후에도 서비스를 유지하려면 `loginctl enable-linger $USER`를 한 번 실행해 두세요.

## 3. 인증 프록시 실행 (Linux 수동 설정 시)

`~/.config/systemd/user/mcp-auth-proxy.service`의 `MCP_PUBLIC_HOST`를 1단계에서 확인한 공개 호스트명(스킴 제외)으로 수정합니다.

```text
Environment=MCP_PUBLIC_HOST=<머신명>.<tailnet명>.ts.net
```

수정한 뒤 반영을 위해 daemon-reload 후 실행합니다.

```bash
systemctl --user daemon-reload
systemctl --user enable --now mcp-auth-proxy.service
curl -s http://127.0.0.1:8020/healthz   # "ok"가 반환되면 정상 실행 중
```

최초 실행 시 `~/.config/mcp-auth-proxy/` 안에 비밀 파일들이 자동 생성됩니다(모두 권한 0600).

| 파일 | 역할 |
|---|---|
| `owner_code` | 승인 페이지에서 입력하는 비밀번호. **자동 생성된 랜덤 문자열 그대로 사용 권장**(임의 명령 실행 도구이므로 직접 바꿀 때도 추측 불가능한 충분히 긴 문자열을 사용하세요. 재시작 없이 즉시 반영됨) |
| `master_bearer` | 스크립트나 curl로 직접 `/mcp`를 호출할 때 사용하는 장기 토큰 |
| `cookie_secret` | 승인 로그인 Cookie 서명 키(수정 금지) |
| `store.json` | 클라이언트 등록과 토큰 영속 저장소(수정 금지) |

`owner_code` 확인 및 변경 명령 예시:

```bash
cat ~/.config/mcp-auth-proxy/owner_code                    # 현재 값 확인
printf 'my-password' > ~/.config/mcp-auth-proxy/owner_code  # 변경
```

## 4. Tailscale Funnel로 공개하기

Gemini는 Google 측 서버에서 접속해 오므로 인터넷에서 접근 가능한 공개 URL이 필요합니다.

```bash
sudo tailscale funnel --bg 8020
```

- 처음 실행 시 "Funnel이 활성화되지 않았다"는 안내와 관리 화면 URL이 표시됩니다. 브라우저에서 열어 활성화한 뒤 같은 명령을 다시 실행하세요(관리 화면 DNS 설정에서 HTTPS 인증서도 활성화되어 있어야 합니다).
- 이제 `https://<머신명>.<tailnet명>.ts.net/`(포트 443) 요청이 프록시(`127.0.0.1:8020`)로 전달됩니다. Funnel에서 사용 가능한 포트는 443 / 8443 / 10000뿐이며 443이 가장 무난합니다.
- 이 호스트명은 원칙적으로 MCP 전용으로 사용하는 것이 좋습니다(같은 호스트명에서 다른 Funnel / Serve를 함께 쓰면 포트 루트 구조와 충돌합니다). 이미 다른 서비스를 공개 중이라면 앞단에 리버스 프록시를 두어 경로별로 분기할 수 있습니다(아래 「기존 공개 서비스와 함께 운영하는 경우」 참고).
- 상태 확인은 `tailscale funnel status`, 공개 중지는 `sudo tailscale funnel reset`입니다.

### 기존 공개 서비스와 함께 운영하는 경우

공개 호스트명(443)으로 이미 다른 서비스를 운영 중이더라도 앞단에 nginx 같은 리버스 프록시를 두면 함께 사용할 수 있습니다. Gemini가 필요로 하는 경로는 `/.well-known/`, `/oauth/`, `/mcp` 세 가지뿐이므로 이 경로들만 인증 프록시로 보내고 나머지는 기존 서비스로 흘려보냅니다.

```nginx
# 앞단 프록시(nginx)의 server 블록에 추가
location /.well-known/ { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /oauth/       { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; }
location /mcp          { proxy_pass http://127.0.0.1:8020; proxy_set_header Host $host; proxy_http_version 1.1; proxy_buffering off; }
```

조건:

- 기존 서비스가 위 세 가지 경로를 사용하지 않아야 합니다(사용 중이라면 병행할 수 없으므로 별도 호스트명을 준비하세요).
- 이 세 경로 중간에 리디렉션이나 경로 재작성(rewrite)을 끼워 넣지 마세요(Gemini의 탐색 처리와 OAuth가 깨집니다).
- Funnel의 대상은 앞단 리버스 프록시로 지정하세요(인증 프록시로 직접 향하게 하지 않습니다).
- `MCP_PUBLIC_HOST`는 공개 호스트명 그대로 유지하세요.

호스트명을 분리할 수 있는 환경(자체 도메인 + Cloudflare Tunnel 등)이라면 호스트명 단위로 분리하는 쪽이 훨씬 단순합니다.

## 5. 연동 테스트

외부로 공개했다면 먼저 바깥에서 접속되는지 확인합니다.

```bash
curl https://<머신명>.<tailnet명>.ts.net/.well-known/oauth-protected-resource
curl https://<머신명>.<tailnet명>.ts.net/healthz
```

다음으로 전체 흐름(등록 → 승인 → 토큰 발급 → 도구 호출 → 토큰 갱신 → Cookie 재승인) 자동 테스트를 실행합니다.

```bash
python3 proxy/flow_test.py http://127.0.0.1:8020   # Windows: python proxy\flow_test.py http://127.0.0.1:8020
```

`ALL PASS`가 출력되면 서버 측 준비는 완료입니다.

참고로 최초 실행 시 npx가 supergateway와 Desktop Commander를 내려받기 때문에 직후 일시적으로 502나 응답 지연이 발생할 수 있습니다. 그럴 때는 잠시 기다렸다가 다시 실행해 보세요.

## 6. Gemini에 등록하기

이제부터는 브라우저 작업입니다.

1. Gemini(https://gemini.google.com)를 열고 「설정」 → 「퍼스널 인텔리전스」 → 「앱 연동」으로 이동합니다.
2. 「커스텀 앱 만들기」를 누르고 MCP 서버 URL에 `https://<머신명>.<tailnet명>.ts.net/mcp`를 입력한 뒤 「다음」을 누릅니다.
3. 위험 확인 체크박스를 선택하고 「연결」을 누릅니다.
4. Google 계정 연동 동의 화면에서 「동의하고 계속」을 누릅니다.
5. **승인 페이지**(본인 호스트명 페이지, 「MCP 연결 승인」)가 열리면 `owner_code` 입력란에 3단계에서 확인한 비밀번호를 입력하고 「승인하기」를 누릅니다.
6. 「커스텀 앱 저장」 대화상자가 뜨면 알아보기 쉬운 이름(예: 내PC)을 지정해 저장합니다.

이것으로 연결이 완료됩니다. 앱 연동 페이지에 앱이 「연결됨」으로 표시되고 사용 가능한 작업(도구) 25개 내외가 보입니다.

### 승인 단계에서 막힐 때

- **두 번째 이후에도 원클릭이 되지 않고 매번 `owner_code`를 요구하는 경우**: 원클릭 승인은 리디렉션 대상 호스트가 `MCP_TRUSTED_REDIRECT_HOSTS`(기본값 `oauth-redirect.googleusercontent.com,gemini.google.com`, 완전 일치)에 포함되어 있을 때만 동작합니다. Gemini가 다른 호스트를 사용한다면 승인 화면에 표시되는 리디렉션 대상 호스트(프록시 로그 `approved ... redirect_host=`에도 기록됨)를 확인해 서비스 환경변수 `MCP_TRUSTED_REDIRECT_HOSTS`(쉼표 구분)에 추가한 뒤 재시작하세요. 잘 모르겠다면 매번 입력하는 방식 그대로 써도 안전합니다.
- **올바른 코드를 입력했는데도 `access_denied`가 뜨는 경우**: 비밀번호 관리자의 자동 입력 등으로 입력값이 변형될 수 있습니다(실제 확인됨). 입력창을 비우고 천천히 직접 입력하거나 붙여넣기 시 앞뒤 공백이 들어가지 않았는지 확인해 보세요. 그래도 되지 않으면 예비 수단인 `proxy/approve_latest.py`를 사용할 수 있습니다(서버 측에서 승인을 대행하는 스크립트. 사용법은 [FOR_AI.md](FOR_AI.md)의 「승인 자동 해결 흐름」 참고).
- **저장 창이 뜨지 않고 「서버에 연결하는 동안 문제가 발생했습니다」가 뜨는 경우**: 앱을 한 번 삭제한 뒤 6단계 처음부터 다시 시도해 보세요. 재시도로 해결되는 경우가 많습니다.

## 7. 도구 권한 설정

앱 상세 설정에서 도구마다 「호출할 때마다 확인」 또는 「항상 허용」을 선택할 수 있습니다.

- 기본값(매번 확인): 안전하지만 사용할 때마다 허용 버튼을 눌러야 합니다.
- 모두 「항상 허용」: 편리하지만 Desktop Commander는 임의 명령 실행을 포함한 전체 PC 제어 도구입니다. **내 PC를 Gemini가 자유롭게 조작할 수 있게 된다는 점**을 충분히 이해한 뒤 선택하세요.

## 8. 동작 확인

Gemini에서 새 채팅을 열고 입력창에 `@`를 입력해 등록한 앱을 멘션한 뒤 요청을 보냅니다.

```text
@내PC 홈 디렉터리 안에 있는 파일과 폴더 목록을 보여줘
```

**멘션하지 않으면 Gemini가 도구를 인식하지 못합니다**(사양상 정상 동작). 실제 PC의 폴더 목록이 반환되면 성공입니다.

## 9. 일상적인 유지보수

- 토큰 유효기간은 30일이며 클라이언트 측에서 자동 갱신되므로 평소에 신경 쓸 필요가 없습니다.
- PC나 서비스를 재부팅해도 Gemini 등록 정보는 사라지지 않습니다(`store.json`에 영구 저장됨).
- `owner_code`를 바꾸고 싶다면 `~/.config/mcp-auth-proxy/owner_code` 내용만 수정하면 됩니다(재시작 불필요).
- 로그 확인 명령:
  - Linux: `journalctl --user -u mcp-auth-proxy.service -f`
  - macOS: `tail -f ~/Library/Logs/mcp-auth-proxy.log`
  - Windows (PowerShell): `Get-Content "$HOME\.config\mcp-auth-proxy\proxy.log" -Wait`
- **토큰이나 Cookie 유출이 의심될 때의 긴급 폐기 절차**(`owner_code`만 바꿔서는 이미 발급된 액세스 토큰, 리프레시 토큰, 로그인 Cookie, `master_bearer`가 무효화되지 않습니다):
  1. 인증 프록시를 중지합니다(예: Linux `systemctl --user stop mcp-auth-proxy.service`, Windows `Stop-ScheduledTask -TaskName McpAuthProxy`).
  2. `~/.config/mcp-auth-proxy/` 안의 `store.json`, `owner_code`, `master_bearer`, `cookie_secret` 파일을 모두 삭제합니다.
  3. 인증 프록시를 재시작합니다(새 랜덤 값으로 비밀 파일이 자동 재생성됨).
  4. Gemini 측 커스텀 앱을 삭제하고 새로 등록합니다.

## 10. 제거 방법

1. Gemini 앱 연동 메뉴에서 커스텀 앱 삭제
2. `sudo tailscale funnel reset`(macOS / Windows는 `tailscale funnel reset`)으로 외부 공개 중지
3. 상주 서비스 중지 및 삭제:
   - Linux: `systemctl --user disable --now mcp-auth-proxy.service desktop-commander-bridge.service`
   - macOS: `./launchd/uninstall.sh`
   - Windows (PowerShell): `powershell -ExecutionPolicy Bypass -File .\windows\uninstall-tasks.ps1`
