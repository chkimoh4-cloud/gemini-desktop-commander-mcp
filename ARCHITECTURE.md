# ARCHITECTURE.md — 아키텍처 상세 설명

## 구성 요소

| 계층 | 실제 구성 | 대기 주소 | 역할 |
|---|---|---|---|
| MCP 서버 | Desktop Commander(`npx -y @wonderwhy-er/desktop-commander`, stdio) | — | 파일 조작 및 터미널 등 25개 도구 제공 |
| 브리지 | supergateway(streamable HTTP 변환) | `127.0.0.1:8010` 전용 | stdio ⇄ HTTP 변환 |
| 인증 프록시 | `proxy/server.py`(Python 표준 라이브러리만 사용, 외부 의존성 없음) | `127.0.0.1:8020` | OAuth 2.0 인가 서버 + Bearer 검증 + `/mcp` 리버스 프록시 |
| 외부 공개 | Tailscale Funnel / Cloudflare Tunnel 등 | 공개 호스트의 포트 루트 | HTTPS 종단. 프록시만 외부에 공개 |

## 왜 포트 루트가 필요한가

Gemini뿐만 아니라 RFC 9728을 따르는 클라이언트는 MCP 서버 URL의 **오리진(포트 루트)에 있는 `/.well-known/oauth-protected-resource`**를 조회해 인가 서버 위치를 찾습니다. `https://host/some/path/mcp`처럼 하위 경로에 배치하면 탐색 경로가 어긋나 다른 서버로 오인하거나 연결에 실패합니다. 따라서 공개 호스트는 원칙적으로 이 용도에 하나를 할당하고 루트에 프록시를 둡니다.

## OAuth 흐름

구현된 엔드포인트:

- `GET /.well-known/oauth-protected-resource` (RFC 9728)
- `GET /.well-known/oauth-authorization-server` (RFC 8414)
- `POST /oauth/register` — 동적 클라이언트 등록(RFC 7591). `redirect_uri`는 `https`(localhost만 `http` 허용)를 필수 요구하며 등록된 URI 이외로의 리디렉션은 거부합니다.
- `GET /oauth/authorize` — 승인 폼. 미등록 `client_id`는 거부합니다(GET 요청 시 자동 등록하지 않음).
- `POST /oauth/authorize` — `owner_code`(또는 로그인 Cookie)를 확인해 인가 코드를 발급합니다(10분 유효, 1회 사용).
- `POST /oauth/token` — `authorization_code`(PKCE S256 검증, public 클라이언트는 S256 필수)와 `refresh_token` 두 가지 그랜트만 지원합니다. `client_credentials`는 owner 승인을 우회할 수 있으므로 제거되었습니다.

## 토큰 수명 설계 (이 저장소의 핵심)

| 대상 | 기본값 | 환경 변수 | 의도 |
|---|---|---|---|
| 액세스 토큰 | 30일 | `MCP_ACCESS_TTL`(초) | 클라이언트의 리프레시 구현이 불완전해도 연결이 쉽게 끊기지 않도록 함 |
| 리프레시 토큰 | 무기한 / **비회전** | `MCP_REFRESH_TTL`(초, 0=무기한) / `MCP_REFRESH_ROTATE=1` | 토큰 회전에 실패한 클라이언트가 연결 전체를 잃는 사고 방지. 같은 토큰으로 여러 번 갱신 가능 |
| 인가 코드 | 10분 / 1회 | — | 표준에 맞게 짧게 유지 |
| 로그인 Cookie | 30일 | `MCP_OWNER_COOKIE_TTL`(초) | 이미 승인한 브라우저의 재승인을 원클릭으로 단순화 |

리프레시 토큰을 회전(rotation)하지 않는 것은 일반적인 보안 교과서 관점에서는 약한 선택이지만, "개인 머신을 본인 클라이언트 하나가 사용한다"는 전제에서는 연결이 끊겨 재등록해야 하는 실사용 불편을 막는 쪽이 더 크다는 판단에 따른 것입니다. 보안 엄격도가 필요하면 `MCP_REFRESH_ROTATE=1`을 설정해 표준 동작으로 되돌릴 수 있습니다.

## 로그인 Cookie

- 승인 성공 시 `mcp_owner=<exp>.<HMAC-SHA256(exp)>` 형태로 Set-Cookie를 발급합니다(`HttpOnly; Secure; SameSite=Lax; Path=/oauth`).
- 서명 키는 `cookie_secret`(설정 디렉터리 내부, 권한 0600)입니다. `owner_code` 자체는 Cookie에 저장하지 않습니다.
- 폼 표시 시점과 제출 시점 모두에서 검증하며, 유효하고 **`redirect_uri`의 호스트가 신뢰 목록(`MCP_TRUSTED_REDIRECT_HOSTS`, 기본값 `oauth-redirect.googleusercontent.com,gemini.google.com`, 완전 일치)에 포함된 경우에만** 입력란 없이 "로그인되어 있습니다. 버튼을 누르기만 하면 승인할 수 있습니다."를 표시합니다. 신뢰 목록 밖의 호스트는 Cookie가 있더라도 매번 `owner_code` 입력을 필수로 요구하고 경고 문구를 띄웁니다(DCR은 누구나 호출할 수 있으므로 공격자가 등록한 클라이언트가 원클릭으로 승인되는 것을 막기 위함).

## 영속화

- 설정 디렉터리(기본값 `~/.config/mcp-auth-proxy`, 권한 0700)에 `store.json`(권한 0600)을 두고 클라이언트 등록, 인가 코드, 액세스 토큰, 리프레시 토큰을 저장합니다. 재시작해도 Gemini 측 등록이 무효화되지 않습니다.
- 쓰기는 임시 파일 + `os.replace`로 원자적으로 수행하며, 읽을 때 만료된 항목을 정리합니다.
- `owner_code` / `master_bearer`는 요청마다 파일을 다시 읽으므로, 파일 내용만 바꾸면 재시작 없이 즉시 반영됩니다.

## /mcp 프록시

- Bearer 검증: 발급된 액세스 토큰 또는 `master_bearer`(스크립트용)를 확인합니다.
- 미인증 요청 시 `401`과 `WWW-Authenticate: Bearer resource_metadata="..."` 헤더를 반환해 클라이언트를 OAuth 탐색 흐름으로 유도합니다.
- 요청/응답은 스트리밍으로 전달합니다(SSE 지원). 업스트림은 supergateway의 `/mcp`로 고정됩니다.
- 로그에는 인가 코드나 토큰을 남기지 않습니다(`authorize` / `token` / `mcp` 로그는 민감 패턴을 마스킹).

## 보안 모델

- 신뢰 경계는 프록시 앞단까지입니다. Desktop Commander는 임의 명령 실행을 포함한 전체 PC 제어 도구이므로 업스트림 2개 계층은 절대 localhost 밖으로 내보내지 않습니다.
- 관문은 `owner_code` 지식 보유 여부입니다(개인 운영 전제). 공개 호스트 주소를 아는 제3자라도 DCR까지는 할 수 있지만 승인 단계를 통과할 수 없습니다. 무차별 대입 방지를 위해 `POST /oauth/authorize` 실패 시 횟수 제한(기본 5분간 5회 실패 시 `429`, `MCP_AUTH_FAIL_WINDOW` / `MCP_AUTH_FAIL_MAX`, 단조 시계 `time.monotonic()` 사용)을 적용합니다(로그인된 `mcp_owner` Cookie가 있는 소유자 원클릭 승인은 먼저 판정하므로 외부의 실패 연타로 소유자가 잠기지 않음).
- `POST /oauth/register`(DCR)에는 시간창 속도 제한(기본 1시간 30건, `MCP_DCR_WINDOW` / `MCP_DCR_MAX_PER_WINDOW`)과 저장 클라이언트 수 상한(기본 200건, `MCP_DCR_MAX_CLIENTS`, 초과 시 토큰 미사용 오래된 클라이언트부터 정리)을 두어 `store.json` 비대화를 막습니다.
- 원클릭 승인(로그인 Cookie만으로 `POST /oauth/authorize` 처리, 신뢰 목록 호스트 한정)에서는 `GET /oauth/authorize`가 발급하는 Cookie 바인딩 서명 기반 단명 CSRF 토큰(`mcp_owner` Cookie의 SHA-256, `client_id`, `redirect_uri`에 묶임, 15분 유효)을 필수로 검증하며, 함께 `frame-ancestors 'none'` / `X-Frame-Options: DENY`와 승인 화면 내 `redirect_uri` 명시 표시를 수행합니다.
- 비밀 파일(`owner_code` / `master_bearer` / `cookie_secret` / `store.json`)은 `os.open(..., 0o600)` + `fsync`로 생성하고, `store.json`은 변경 시에만 임시 파일 + `os.replace`로 원자적 갱신합니다(미인증 `/mcp` 요청으로 디스크 쓰기가 발생하지 않도록 억제).
- `redirect_uri` 완전 일치 검증, 프래그먼트/userinfo 거부, PKCE S256 제한(`plain` 불가), 인가 코드 1회성 사용, CL/TE 동시 지정 및 음수 청크 크기 거부, 업스트림으로의 `Cookie` 비전달 등 표준적인 방어를 갖추고 있습니다.
