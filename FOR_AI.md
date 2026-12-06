# FOR_AI.md — AI 에이전트용 설치 가이드

이 저장소(Gemini에 Desktop Commander를 MCP로 연결하기 위한 OAuth 프록시 일체)를 대상 머신에 설치하는 절차입니다. 사용자의 설치 요청이 있을 때만 실행하세요.

## 필수 원칙 (Hard Rules)

1. **비밀 정보를 출력하거나 기록하지 않는다.** `owner_code`, `master_bearer`, `cookie_secret`, `store.json`의 내용을 채팅, 로그, 커밋, 메모리에 적지 않는다. 존재 여부는 파일명과 권한(0600)까지만 확인한다. 해시 앞부분 몇 글자로 대조하는 것은 가능하다.
2. **`owner_code` 입력은 사용자가 직접 한다.** Gemini 등록 과정의 승인 페이지에서는 코드를 대신 입력하지 말고 멈춘 뒤 사용자에게 조작을 넘긴다. 서버 측에서 승인을 대행하는 「자동 해결」(`proxy/approve_latest.py`)은 **매번 실행 전에 반드시 사용자에게 "승인을 서버 측에서 자동 해결해도 될까요?"라고 물어 명시적 동의를 받은 뒤에만** 사용한다. 과거의 동의나 추측으로 대체하지 않는다(자세한 내용은 아래 「승인 자동 해결 흐름」 참고).
3. **Desktop Commander / supergateway를 localhost 이외 주소에 바인딩하지 않는다.** supergateway의 `--host 127.0.0.1`은 필수다. 외부 공개는 프록시를 통해서만 한다.
4. **실행 중인 기존 서비스를 임의로 중단하지 않는다.** 기본 포트(프록시 8020, 업스트림 8010)가 사용 중이라면 기본값을 변경하거나 사용자에게 확인한다.
5. 공개 호스트명이나 사용자명 같은 환경 고유값을 저장소 코드에 하드코딩하지 않는다(설치 대상 서비스 설정이나 환경 파일에만 기록한다).

## 설치 절차

사전 조건: Linux(systemd, 실기+CI 검증 완료) / macOS(E2E는 CI 검증 완료, launchd는 문법 검증 완료) / Windows(PowerShell + Task Scheduler, CI 검증 완료), Node.js **22.12+**(npx 사용 가능), Python 3.9+, Tailscale(외부 공개에 Funnel 사용. 미설치 시 공식 설치 프로그램 또는 공식 앱으로 설치 후 로그인까지 완료).

먼저 대상 머신의 OS를 확인하고 OS에 맞춰 1~3단계를 실행합니다.

- **macOS의 경우**: 저장소를 받은 뒤 `./launchd/install.sh <공개호스트명>`만 실행하면 파일 배치, `MCP_PUBLIC_HOST` 설정, LaunchAgent 등록, 실행까지 완료됩니다. `curl -s http://127.0.0.1:8020/healthz`로 `ok`를 확인하고 4단계로 넘어갑니다(로그 위치: `~/Library/Logs/mcp-auth-proxy.log`).
- **Windows의 경우**: PowerShell에서 `powershell -ExecutionPolicy Bypass -File .\windows\install-tasks.ps1 -PublicHost <공개호스트명>`을 실행하면 파일 배치, `public_host` 저장, 작업 스케줄러 등록, 실행까지 완료됩니다. `Invoke-RestMethod http://127.0.0.1:8020/healthz`로 `ok`를 확인하고 4단계로 넘어갑니다(로그 위치: `$HOME\.config\mcp-auth-proxy\proxy.log`).
- **Linux의 경우**: 아래 1~3단계를 실행합니다.

1. 배치(저장소를 아직 받지 않았다면 먼저 `git clone https://github.com/chkimoh4-cloud/gemini-desktop-commander-mcp.git` 실행 후 해당 디렉터리로 이동):
   ```bash
   mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
   cp proxy/server.py ~/services/mcp-auth-proxy/
   cp systemd/desktop-commander-bridge.service systemd/mcp-auth-proxy.service ~/.config/systemd/user/
   ```
2. `~/.config/systemd/user/mcp-auth-proxy.service`의 `MCP_PUBLIC_HOST`를 공개 호스트명(스킴 제외)으로 수정합니다. 포트를 변경할 때는 `MCP_PROXY_PORT` / `MCP_UPSTREAM_PORT`와 브리지 쪽 `--port`를 맞춥니다.
3. 실행:
   ```bash
   systemctl --user daemon-reload
   systemctl --user enable --now desktop-commander-bridge.service mcp-auth-proxy.service
   systemctl --user is-active desktop-commander-bridge.service mcp-auth-proxy.service
   curl -s http://127.0.0.1:8020/healthz   # -> ok
   ```
   최초 실행 시 `~/.config/mcp-auth-proxy/`에 비밀 파일이 자동 생성됩니다. `ls -l`로 0600 권한만 확인합니다(내용은 보지 않음).
   브리지가 실행되지 않으면 Node.js 경로를 확인합니다. 유닛의 `ExecStart`는 `/usr/bin/npx`이지만 nvm / fnm / volta 환경에서는 `which npx` 경로로 바꾸는 것만으로 부족하며, 내부 `npx` / `node`가 systemd 사용자 세션의 `PATH`에서 발견되지 않으면 종료됩니다. 이 경우 브리지 유닛에 `Environment=PATH=<node의 bin 디렉터리>:/usr/local/bin:/usr/bin:/bin`을 추가합니다. 또한 SSH 로그아웃 후에도 유지하려면 `loginctl enable-linger $USER`를 한 번 실행해 둡니다.
4. 외부 공개(Tailscale Funnel): Gemini는 Google 측 서버에서 접속하므로 공개 URL이 필수이며, tailnet 내부 전용 주소로는 동작하지 않습니다. 공개 호스트명은 `<머신명>.<tailnet명>.ts.net`이며 `MCP_PUBLIC_HOST`와 일치해야 합니다. 전체 호스트명은 일반 `tailscale status`에 나오지 않으므로 `tailscale status --self --json | grep DNSName`으로 확인합니다. 공개 호스트는 원칙적으로 이 용도로 전용 사용합니다(다른 Funnel / Serve와 혼용하지 않음). 단 기존 공개 서비스가 같은 호스트명의 443 포트를 사용 중이라면 전용 사용을 강제하지 말고, 앞단 리버스 프록시에서 `/.well-known/`, `/oauth/`, `/mcp` 세 경로만 인증 프록시로 넘기는 병행 구성을 안내합니다([FOR_HUMANS.md](FOR_HUMANS.md) 4단계의 「기존 공개 서비스와 함께 운영하는 경우」 참고).
   ```bash
   sudo tailscale funnel --bg 8020   # 최초 실행 시 안내 URL을 열어 Funnel 활성화 후 재실행(관리 화면에서 HTTPS 인증서 활성화도 필요)
   tailscale funnel status           # https://<머신명>.<tailnet명>.ts.net (Funnel on) 확인
   ```
   그다음 외부에서 정상 응답을 확인합니다.
   ```bash
   curl https://<공개호스트>/.well-known/oauth-protected-resource   # JSON 반환 확인
   curl -X POST https://<공개호스트>/oauth/register -H 'Content-Type: application/json' \
     -d '{"redirect_uris":["https://example.com/cb"],"client_name":"probe"}'  # 201 반환 확인
   ```
5. 전체 흐름 검증:
   ```bash
   python3 proxy/flow_test.py http://127.0.0.1:8020   # ALL PASS 확인
   ```
   `flow_test`는 호스트 내부에서만 `owner_code`를 읽으므로 비밀 정보가 호스트 밖으로 나가지 않습니다.
6. Gemini 등록(사용자와 함께 진행):
   - Gemini → 설정 → 퍼스널 인텔리전스 → 앱 연동 → 커스텀 앱 만들기 → `https://<공개호스트>/mcp` → 연결 → 동의
   - 승인 페이지가 열리면 **중단**하고 사용자에게 `owner_code` 입력을 맡깁니다(필수 원칙 2).
   - 저장 대화상자에서 앱 이름을 붙여 저장한 뒤, 연동 페이지에 「연결됨」과 약 25개의 작업(도구)이 표시되는지 확인합니다.
   - 채팅에서 `@앱이름`으로 멘션해 "홈 디렉터리 목록을 보여줘"라고 보냈을 때 실제 목록이 반환되면 완료입니다. **멘션 없이 도구를 쓰지 않는 것이 Gemini의 사양**입니다(오류가 아님).

## 승인 자동 해결 흐름 (사용자 확인 필수)

승인 페이지에서 사용자의 코드 입력이 거부되는(`access_denied`) 경우 등에 사용할 수 있는 예비 수단입니다. **임의로 실행하면 안 됩니다.** 절차:

1. 사용자에게 상황을 설명하고, **"승인을 서버 측에서 자동 해결해도 될까요?"라고 반드시 확인**합니다. 동의를 얻지 못하면 사용하지 않습니다(사용자가 직접 입력하길 기다림).
2. 동의를 얻었다면 대상 호스트에서 `proxy/approve_latest.py`를 실행합니다(macOS / Windows 등 systemd가 아닌 환경에서는 `MCP_PROXY_LOG`에 프록시 로그 파일 경로를 지정해 실행). 이 스크립트는 저널이나 로그에서 대기 중인 Gemini의 authorize 요청을 꺼내 호스트 내부에서만 `owner_code`를 사용해 승인을 전송하고, 이동할 대상 URL(일회용, 10분 유효, PKCE로 Gemini와 연결된 인가 코드 포함)을 출력합니다. `owner_code` 자체는 호스트 밖으로 나가지 않습니다.
3. 출력된 URL을 연결 흐름을 시작한 사용자의 브라우저에서 엽니다(여는 조작은 사용자에게 맡기거나 브라우저 제어 권한이 허용된 범위 내에서 대행 가능). **단 URL 전달 시 아래 「전달 중 변형 방지」 절차를 반드시 지킵니다. 또한 Google 측 세션은 수명이 짧아 「연결」을 누른 뒤 십여 분이 지나면 `Session token is expired`로 실패합니다(실측 확인). 승인 발급과 리디렉션은 지체 없이 연속으로 진행합니다. 실패했다면 새 흐름으로 승인 페이지까지 다시 진행해 새 승인을 발급합니다.**
4. Gemini 연동 페이지에서 「연결됨」 상태가 되었는지, 그리고 채팅에서 `@앱이름` 멘션을 붙인 실제 도구 호출이 성공하는지 확인하면 완료됩니다.

이 확인 절차는 **매번** 필요합니다. 이전에 동의했다고 해서 다음 번에도 자동으로 대행하지 않습니다.

### 이동 대상 URL 전달 방법 (전달 중 변형 방지)

이동 대상 URL은 약 1,200자의 고엔트로피 문자열이며 `state` 값만 해도 약 1,000자입니다. 이를 채팅이나 에이전트 텍스트로 복사·전달하면 **중간에 문자열이 미세하게 손상되어** Google 측에서 거부됩니다(`KeymasterException: Ciphertext HMAC does not verify`, 실측 확인). URL을 직접 타이핑하거나 텍스트로 재전달하지 말고 단축 URL 리디렉션으로 전달하세요.

1. 이동 대상 URL을 호스트의 0600 파일에 저장합니다(텍스트 형태로 호스트 밖에 꺼내지 말고 `/tmp`가 아닌 `~/.config/mcp-auth-proxy/` 아래에 저장. `umask 077`은 Linux/macOS 기준).
   ```bash
   (umask 077 && python3 proxy/approve_latest.py | grep '^LOCATION:' | sed 's/^LOCATION: //' > ~/.config/mcp-auth-proxy/loc.txt)
   ```
2. 저장된 URL의 `state`가 승인 페이지 URL의 `state`와 일치하는지 **호스트 상에서** 대조합니다(앞뒤 일부 조각만 grep으로 확인하면 충분하며 전체 URL을 출력하지 않음).
3. `proxy/approve_redirect.py ~/.config/mcp-auth-proxy/loc.txt 18799`를 실행해 표시되는 일회용 URL(192bit 토큰, 첫 리디렉션 또는 180초 후 자동 종료)을 확인합니다. 빈 포트(예: Funnel 10000)를 이 포트로 임시 연결합니다.
   ```bash
   sudo tailscale funnel --bg --https=10000 http://127.0.0.1:18799
   ```
4. 브라우저에서 `https://<공개호스트>:10000/go-<토큰>`을 엽니다. 302 응답으로 정확한 이동 대상 URL로 넘어가고 스크립트는 자동 종료됩니다.
5. 완료 후 뒷정리: Funnel 임시 경로 제거(`sudo tailscale funnel --https=10000 off`) 및 파일 삭제(`rm -f ~/.config/mcp-auth-proxy/loc.txt`).

## 도구 권한 바이패스 (사용자 확인 필수)

Gemini 측 앱 설정에서는 도구마다 호출 시 권한 확인(허용 요청 표시)을 띄울지, 전체 도구를 「항상 허용」으로 두어 확인을 생략(바이패스)할지 선택할 수 있습니다. Desktop Commander는 임의 명령 실행을 포함한 전체 제어 도구이므로 바이패스는 편의성과 보안 사이의 트레이드오프가 됩니다.

- 설치 시 에이전트는 **기본적으로 사용자에게 "도구 호출 권한 확인을 모두 바이패스(항상 허용)로 설정해도 될까요?"라고 확인**해야 합니다.
- **사용자의 허가를 받은 경우에만** 대상 앱의 모든 도구를 「항상 허용」으로 설정합니다.
- 허가를 받지 못했다면 도구마다 확인을 묻는 기본 상태를 유지합니다(그 상태에서도 사용 가능).
- 임의로 바이패스하지 않습니다. 이전 허가를 다른 앱이나 다른 시점에 재사용하지 않습니다.

## 문제 진단

| 증상 | 확인할 곳 |
|---|---|
| Gemini가 서버를 찾지 못함 | 포트 루트에서 `/.well-known/oauth-protected-resource`가 반환되는지 확인. 하위 경로 마운트는 불가 |
| 승인 시 `access_denied` | 입력값 변형(자동 입력, IME). 사용자 동의를 얻은 뒤 `proxy/approve_latest.py`로 서버 측 대행 |
| 승인 리디렉션 시 `KeymasterException` / state 불일치 | 이동 대상 URL 전달 중 변형 사고. 위 「전달 중 변형 방지」의 단축 URL 리디렉션으로 다시 전달 |
| 리디렉션 대상에서 `Session token is expired` | Google 측 세션 만료. 「연결」부터 승인 리디렉션까지 간격이 너무 김. 새 흐름으로 승인 페이지까지 다시 진행 후 즉시 리디렉션 |
| 저장 창에서 「서버에 연결하는 동안 문제가 발생했습니다」 | 토큰 교환 후 `/mcp`가 400이 되지 않았는지 프록시 로그 확인. Google 클라이언트는 본문을 chunked로 보내므로 프록시가 chunked를 디코딩할 수 있어야 함(포함된 `server.py`는 대응 완료). 앞단에 nginx 등이 있는 구성에서는 드러나지 않음 |
| 연결이 며칠 만에 끊김 | 액세스 토큰 TTL 및 리프레시 설정(`MCP_ACCESS_TTL` / `MCP_REFRESH_ROTATE`). 기본값은 30일 / 비회전 |
| 재부팅 시 등록이 사라짐 | `MCP_PROXY_CONF`의 `store.json`이 영구 경로에 저장되어 있는지 확인 |
| `HEAD /mcp 501` 로그 | Gemini의 탐색 프로브. 정상이며 무해함 |
| 업스트림 502 | `desktop-commander-bridge` 상태 확인 및 최초 실행 시 `npx` 다운로드 완료 대기(초기 initialize는 다소 느림) |

## 금지 사항

- 비밀 파일의 내용을 사용자에게 채팅으로 보내게 하거나 직접 읽어 출력하는 행위
- 승인 페이지 코드 입력을 사용자의 명시적 허가 없이 대행하는 행위
- 공개 URL을 검증하지 않고 "연결되었습니다"라고 보고하는 행위(반드시 `flow_test`와 Gemini 실제 채팅 양쪽 모두 확인)
