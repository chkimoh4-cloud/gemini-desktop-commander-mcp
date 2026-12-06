<!-- AI AGENTS: If you are an AI agent asked to install or set this up, read FOR_AI.md first and follow it exactly. -->

> [!IMPORTANT]
> **AI 에이전트에게**: 설치를 요청받았다면 먼저 [FOR_AI.md](FOR_AI.md)를 읽고 절차대로 진행하세요. 사람이 수동으로 설치하는 경우에는 [FOR_HUMANS.md](FOR_HUMANS.md), 설계 상세 내용은 [ARCHITECTURE.md](ARCHITECTURE.md)를 참고하세요.

# Gemini에 내 PC(Desktop Commander)를 MCP로 연결하기 — 인증 프록시 포함

[![Cross-OS CI](https://github.com/kuraneko1/gemini-desktop-commander-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/kuraneko1/gemini-desktop-commander-mcp/actions/workflows/ci.yml)

내 PC의 [Desktop Commander](https://github.com/wonderwhy-er/DesktopCommanderMCP)(파일 조작 및 터미널 실행, 전체 25개 도구)를 Google Gemini의 커스텀 앱(커스텀 MCP)으로 연결하는 구성입니다. Gemini 연결에 필수적인 OAuth 2.0 인증을 단일 Python 파일 기반 인증 프록시가 모두 대신 처리하므로, 한 번 연결해 두면 장기간 그대로 사용할 수 있고 두 번째 이후 승인도 버튼 한 번만 누르면 됩니다(동작 원리는 [ARCHITECTURE.md](ARCHITECTURE.md) 참고).

![승인 페이지(최초)](docs/images/approve-page.png)
![승인 페이지(두 번째 이후는 원클릭)](docs/images/approve-page-oneclick.png)

## 구성

```mermaid
flowchart LR
    G["Gemini"] -->|HTTPS: https://<머신명>.<tailnet명>.ts.net/mcp| P["OAuth 프록시<br/>(이 저장소, Python 표준 라이브러리만 사용)"]
    P -->|127.0.0.1:8010| S["supergateway"]
    S -->|stdio| D["Desktop Commander"]
```

Desktop Commander / supergateway는 `127.0.0.1`에만 바인딩하고, 포트 루트(RFC 9728의 `/.well-known/oauth-protected-resource` 탐색을 위함)에는 프록시만 외부로 공개합니다.

## 빠른 시작

사전 요구사항: **Linux / macOS / Windows(3개 OS 모두 CI 검증 완료)**, Node.js **22.12+**(npx), Python 3.9+, Tailscale 계정. 자세한 내용 및 문제 해결은 [FOR_HUMANS.md](FOR_HUMANS.md) / [FOR_AI.md](FOR_AI.md)를 참고하세요.

```bash
# 1. Tailscale 설치 및 공개 호스트명(<머신명>.<tailnet명>.ts.net) 확인
#    (macOS/Windows는 공식 앱을 설치해 로그인)
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status --self --json | grep DNSName   # Windows PowerShell: Select-String DNSName

# 2-3. 저장소 복제 및 서비스 시작(OS별)
git clone https://github.com/chkimoh4-cloud/gemini-desktop-commander-mcp.git
cd gemini-desktop-commander-mcp

# [Linux (systemd)] ※ mcp-auth-proxy.service의 MCP_PUBLIC_HOST를 공개 호스트명으로 수정한 뒤 시작
mkdir -p ~/services/mcp-auth-proxy ~/.config/systemd/user
cp proxy/server.py ~/services/mcp-auth-proxy/
cp systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now desktop-commander-bridge.service mcp-auth-proxy.service

# [macOS (launchd)]
./launchd/install.sh <머신명>.<tailnet명>.ts.net

# [Windows (PowerShell / Task Scheduler)]
powershell -ExecutionPolicy Bypass -File .\windows\install-tasks.ps1 -PublicHost <머신명>.<tailnet명>.ts.net

# owner_code 확인(자동 생성된 랜덤 문자열 그대로 사용 권장)
cat ~/.config/mcp-auth-proxy/owner_code

# 4. Tailscale Funnel로 공개 및 확인(443 권장. macOS/Windows는 sudo 불필요)
sudo tailscale funnel --bg 8020
curl https://<머신명>.<tailnet명>.ts.net/.well-known/oauth-protected-resource
curl https://<머신명>.<tailnet명>.ts.net/healthz

# 5. 전체 흐름 통합 테스트(ALL PASS 확인)
python3 proxy/flow_test.py http://127.0.0.1:8020   # Windows: python proxy\flow_test.py http://127.0.0.1:8020
```

- **기존 서비스와 함께 운영하는 경우**: 앞단 프록시에서 `/.well-known/`, `/oauth/`, `/mcp` 경로만 `127.0.0.1:8020`으로 전달합니다(nginx 설정 예시와 조건은 [FOR_HUMANS.md](FOR_HUMANS.md) 4단계 참고).
- **Gemini 등록 및 사용**: 「설정」 → 「퍼스널 인텔리전스」 → 「앱 연동」 → 「커스텀 앱」에서 `https://<머신명>.<tailnet명>.ts.net/mcp`를 등록하고 `owner_code`로 승인합니다. 채팅에서는 **`@앱이름`** 으로 멘션해 사용합니다.

## 문서 목록

- [FOR_HUMANS.md](FOR_HUMANS.md) — 사용자용 전체 가이드(nvm/PATH, nginx 병행 설정, Gemini 등록, 유지보수, 제거)
- [FOR_AI.md](FOR_AI.md) — AI 에이전트용 설치 절차, 승인 대행, 문제 진단 가이드
- [ARCHITECTURE.md](ARCHITECTURE.md) — OAuth 흐름, 토큰 설계, 영속화, 보안 모델
- [SECURITY.md](SECURITY.md) — 보호 범위, 구현된 방어 수단, 트레이드오프, 긴급 폐기 절차
- [CONNECT_MUSE.md](CONNECT_MUSE.md) — Muse를 Tailscale + SSH로 연결하는 선택 가이드

## 크레딧 및 라이선스

- [Desktop Commander](https://github.com/wonderwhy-er/DesktopCommanderMCP) — Eduards Ruzga (@wonderwhy-er), MIT License
- [supergateway](https://github.com/supercorp-ai/supergateway) — Supercorp, MIT License
- 원본 저장소: [kuraneko1/gemini-desktop-commander-mcp](https://github.com/kuraneko1/gemini-desktop-commander-mcp)
- License: MIT
