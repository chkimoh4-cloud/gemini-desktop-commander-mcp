# SECURITY.md — 보안 설계 및 보호 범위

이 저장소는 인터넷에 HTTPS로 공개되는 인증 프록시(`proxy/server.py`) 뒤편에 `supergateway`(`127.0.0.1:8010`)와 Desktop Commander(stdio)를 격리하여 개인 머신의 MCP 연결을 보호하는 구조입니다.

## 보호되는 항목

### 1. 네트워크 격리와 인증 (OAuth 2.0)

| 위협 / 대상 | 구현된 방어 |
| :--- | :--- |
| **MCP 본체 직접 노출** | `supergateway`는 `--host 127.0.0.1` 고정. 외부 공개는 인증 프록시(`127.0.0.1:8020`)만 허용 |
| **비밀값 타이밍 공격** | `owner_code` / `master_bearer` / `client_secret` / HMAC 서명은 모두 `hmac.compare_digest`로 상수 시간 비교 |
| **승인 우회 / 비정상 클라이언트** | `client_credentials` 그랜트 제거. 미등록 `client_id`로 `GET /oauth/authorize` 호출 시 자동 등록 거부 |
| **인가 코드 탈취 / 재사용** | 인가 코드는 24바이트 난수, 10분 만료, 1회 사용(교환 즉시 삭제). PKCE는 **`S256`만 허용**(`plain` 거부, public 클라이언트는 PKCE 필수) |
| **오픈 리디렉션** | `redirect_uri`는 등록된 URI와 완전 일치 검증하며 `https`(loopback만 `http` 허용) 이외, 프래그먼트(`#`), userinfo, 제어 문자 거부 |

### 2. 브라우저 승인 및 세션 보호

| 위협 / 대상 | 구현된 방어 |
| :--- | :--- |
| **Cookie 탈취 / 변조** | `mcp_owner` Cookie는 HMAC-SHA256 서명 포함, `HttpOnly; Secure; SameSite=Lax; Path=/oauth`(`owner_code` 본체는 Cookie에 포함하지 않음) |
| **원클릭 승인 CSRF** | Cookie만으로 `POST /oauth/authorize` 요청 시 `mcp_owner` Cookie의 SHA-256, `client_id`, `redirect_uri`에 바인딩된 서명 포함 단명 CSRF 토큰(15분 유효) 필수 검증. 미인증 GET으로 받은 토큰 재사용 거부 |
| **클릭재킹 / XSS** | `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, 모든 출력 HTML 이스케이프 |
| **승인 화면 피싱** | 승인 화면에 `client_name`(미검증 명시) / `client_id` 외에 **리디렉션 대상 호스트를 크게 표시**. `/oauth/authorize`는 CORS 허용 대상에서 제외 |
| **공격자가 등록한 클라이언트의 원클릭 승인** | DCR은 누구나 실행 가능하므로 로그인 Cookie만으로 승인(원클릭)하는 기능은 `redirect_uri` 호스트가 `MCP_TRUSTED_REDIRECT_HOSTS`(기본값 `oauth-redirect.googleusercontent.com,gemini.google.com`, 완전 일치)에 속한 경우에만 허용. 그 외에는 Cookie가 있어도 매번 `owner_code` 필수 및 경고 표시 |
| **비ASCII 문자로 인한 인증 크래시** | 비밀값 비교는 UTF-8 바이트로 변환해 `hmac.compare_digest`(`_ct_eq`) 처리. 비ASCII `owner_code` 사용 가능, 비ASCII 토큰 전달 시에도 401/403으로 안전 거부 |

### 3. 무차별 대입 / DoS / HTTP 프록시 계층

| 위협 / 대상 | 구현된 방어 |
| :--- | :--- |
| **`owner_code` 무차별 대입** | 실패 횟수 제한(기본 5분간 5회 실패 시 `429` + `Retry-After`, 단조 시계 `time.monotonic()` 사용). 신뢰 목록 호스트에 대한 로그인 `mcp_owner` Cookie 원클릭 승인은 먼저 평가하므로 외부 실패 연타로 소유자가 차단되지 않음 |
| **DCR 할당량 고갈 / 저장소 비대화** | `POST /oauth/register`에 시간창 속도 제한(기본 1시간 30건)과 저장 클라이언트 상한(기본 200건, 초과 시 토큰 미사용 오래된 클라이언트부터 자동 정리) |
| **미인증 `/mcp` I/O DoS** | `_check_mcp_auth`는 만료 항목 삭제가 발생한 경우에만 `store.json`을 다시 기록(일반 및 실패 요청에서는 디스크 쓰기 없음) |
| **HTTP Smuggling / OOM / 정보 노출** | `Transfer-Encoding`과 `Content-Length` 동시 지정 및 복수 CL을 `400`/`413`으로 거부. 청크 크기는 엄격한 16진 정규식 검증(음수 OOM 방지), 본문 상한 4MB, 청크 수/트레일러 줄 수 상한, 소켓 타임아웃(기본 30초) 적용. 업스트림으로 `Cookie` 비전달, `502` 응답 시 내부 오류 상세 비노출, 로그 내 `bearer` / `code=` / `secret` 마스킹 |

### 4. 비밀 파일 및 승인 대행 스크립트

- **비밀 파일 보호**: 설정 디렉터리 `0700`, `owner_code` / `master_bearer` / `cookie_secret` / `store.json`은 `os.open(..., 0o600)` + `fsync`로 생성하며 `store.json`은 임시 파일 + `os.replace`로 원자적 갱신합니다(Windows에서는 `%USERPROFILE%`의 기본 NTFS ACL에 의존).
- **임시 리디렉션(`proxy/approve_redirect.py`)**: 192bit 랜덤 토큰, 첫 302 응답 후 즉시 자동 종료(원샷), 기본 180초 TTL 후 자동 종료, `Cache-Control: no-store` / `Referrer-Policy: no-referrer` 부여.

## 설계상 트레이드오프 및 보호 범위 외 항목

아래 항목은 편의성과의 트레이드오프이거나 프록시 계층 책임 범위 밖의 사항입니다. 내용을 이해한 뒤 운영하세요.

- **장수명 토큰(기본값)**: 연결 끊김 방지를 위해 액세스 토큰 30일, 리프레시 토큰 무기한/비회전을 기본값으로 둡니다. 엄격히 제한하려면 환경 변수 `MCP_ACCESS_TTL` / `MCP_REFRESH_TTL` / `MCP_REFRESH_ROTATE=1`을 설정하세요.
- **인증 통과 후 도구 실행 권한**: Desktop Commander 자체는 임의 명령 실행을 포함한 전체 PC 제어 도구입니다. 정상 토큰을 통한 호출 내용이나 프롬프트 인젝션은 프록시 계층에서 제한하지 않습니다.
- **nginx 병행 구성(동일 오리진)**: 기존 앱과 같은 호스트명에 함께 올리는 경우, 기존 앱에 XSS 취약점이 있으면 동일 오리진 제약상 `mcp_owner` Cookie를 통해 승인이 우회될 수 있습니다. 보안을 우선한다면 전용 호스트명으로 분리하세요.
- **`owner_code`를 직접 입력해 승인하는 경우**: 신뢰 목록에 없는 클라이언트라도 `owner_code`를 입력하면 승인할 수 있습니다. 승인 화면의 리디렉션 대상 호스트를 반드시 확인하고, 본인이 요청하지 않은 경우 절대 승인하지 마세요.
- **등록 한도 및 실패 횟수 공유**: DCR(기본 1시간 30건)과 `owner_code` 실패 횟수 제한은 전체 요청에서 공유됩니다. 제3자가 한도를 소진시키면 신규 등록이나 Cookie 없는 승인이 일시적으로 막힐 수 있습니다(Funnel 경유 시 접속자 원본 IP를 얻을 수 없기 때문).
- **`owner_code` 강도**: 자동 생성된 32바이트 랜덤 값을 그대로 사용하는 것을 권장합니다(추측하기 쉬운 짧은 문자열로 변경하지 마세요).

## 토큰 및 Cookie 유출 시 긴급 폐기 절차

`owner_code`만 변경해서는 이미 발급된 액세스 토큰, 리프레시 토큰, 로그인 Cookie, `master_bearer`가 무효화되지 않습니다. 유출이 의심될 때는 아래 절차를 수행하세요.

1. 인증 프록시를 중지합니다(예: Linux `systemctl --user stop mcp-auth-proxy.service`, Windows `Stop-ScheduledTask -TaskName McpAuthProxy`).
2. `~/.config/mcp-auth-proxy/` 안의 `store.json`, `owner_code`, `master_bearer`, `cookie_secret` 파일을 모두 삭제합니다.
3. 인증 프록시를 재시작합니다(새 랜덤 값으로 비밀 파일이 자동 재생성됨).
4. Gemini 측 커스텀 앱을 삭제하고 다시 등록합니다.
