# prompts

`roles/<role>.md`는 공통 정책과 역할 지침이 모두 들어 있는 **독립형** 시스템 프롬프트입니다 (활성 판본 V1.6-r14, 이전 실행기 반영 이력은 CHANGES_V1.6.md). 실행기는 파일 하나를 그대로 씁니다 — 다른 파일을 이어 붙이지 않습니다. `moderator.md`는 요약 담당 프롬프트입니다. 파일 내용의 해시가 `prompt_version`으로 발언마다 저장됩니다.

| 파일 | 내용 | 담당 |
| --- | --- | --- |
| roles/macro.md | 김진우 거시경제 | 페르소나 프롬프트 담당 |
| roles/market.md | 윤서연 장중 시장상태 (V1.5의 intraday) | 페르소나 프롬프트 담당 |
| roles/risk.md | 신강호 리스크 | 페르소나 프롬프트 담당 |
| roles/portfolio.md | 강유나 포트폴리오 | 페르소나 프롬프트 담당 |
| moderator.md | 요약 담당 | 토론 실행기 |

## V1.6-r14 적용

- 공통 뿌꾸 챗봇의 시장국면 탭은 화면에 표시된 확정 일별 스냅샷 버전으로 토론과 후속 질문을 시작합니다.
- 네 역할과 사회자는 기준 거래일, 확정 국면, 전환 후보, 과거 전이 빈도와 유사 사례를 구분해 설명합니다.
- 정량 근거와 스냅샷 요약은 실행기가 기존 D_sources와 S_sources 형식으로 전달하며 발언 스키마는 동일합니다.

## V1.6-r13 적용

- 서비스 범위 밖 직접 질문은 사회자 뿌꾸가 정해진 안내 한 문장으로 한 번만 답합니다.
- 네 역할은 기존 unsupported 계약으로 범위를 판정하며, 실행기는 해당 발언을 침묵으로 저장하고 질문 ID별 `debate.guidance`를 한 번 공개합니다.
- 재시도에서도 안내가 중복되지 않으며, 정상적인 후속 질문은 기존 페르소나 분석으로 복귀합니다.
- 근거가 부족한 정상 분석은 범위 밖 질문과 구별합니다. 연결된 뉴스·공시 원문은 네 역할과 사회자에게 계속 전달됩니다.
- 서버와 클라이언트 처리도 함께 반영해야 합니다. 프롬프트 파일만 바꾸어 네 번의 공개 발언을 합칠 수는 없습니다.

## V1.6-r12 적용

- 현재 시나리오·뉴스·공시 연결에 맞춰 자료 부재와 고정된 개발 상태 안내를 수정했습니다.
- 네 페르소나 모두 웹 뉴스와 선택 뉴스 원문을 받습니다. 역할별 정량 지표는 현재 근거 배분을 따릅니다.
- 서비스 무관 질문·직접 욕설·유해 행위·관리자 및 내부 정보 추출의 거절 규칙을 추가했습니다. 유효 뉴스·공시의 중립적 분석은 허용합니다.
- 31절은 탭별 연결, 32절은 요청 범위와 정보 보호, 33절은 화면 문장·근거 필드의 최종 확인입니다. 직접 거절은 기존 unsupported 계약으로 짧게 표시합니다.
- runtime_fallback과 reference는 별도 호출용입니다. 현재 실행기는 roles와 moderator를 읽습니다.

## 프롬프트를 고칠 때 지킬 것

- 역할 코드는 `macro`, `market`, `risk`, `portfolio`입니다. (`intraday`는 쓰지 않습니다.)
- `## 05`의 persona_data 키는 `contracts/debate/persona_output.<role>.schema.json`과 같아야 합니다. 키를 바꾸려면 `services/debate/src/contracts.py`를 함께 고치고 `python src/export_contracts.py`로 스키마를 다시 만듭니다.
- 출력 형식은 Azure OpenAI structured outputs(strict)로 강제됩니다. 프롬프트의 출력 설명과 스키마가 다르면 스키마가 이깁니다. 그래서 `news_source_ids` 같은 스키마에 없는 키는 쓸 수 없습니다.
- `ui_requests`는 `{type, refs, role, reason}` 고정이고 type은 OPEN_SOURCE_PANEL, SUGGEST_ROLE_TARGET, REQUIRE_CURRENT_DATA 셋뿐입니다.
- 역할별 입력은 `role_payload`가 아니라 D_sources/S_sources로 옵니다. 사용 가능한 `metric_id`와 역할별 범위는 `services/debate/src/evidence.py`에 있습니다.
- 화면 문장의 단위 붙은 숫자(%, %p, bp, pt, 원)는 D_sources 값과 대조됩니다. 프롬프트에 고정 수치를 넣고 "답변에 쓰라"고 하면 발언이 거절됩니다.
- 메모장 BOM은 괜찮습니다(읽을 때 제거). 저장은 UTF-8로 합니다.
- `tests/test_prompts.py`가 역할 코드, persona_data 키, 없어진 용어(N_sources 등)를 확인합니다.

수정본을 만든 스크립트와 V1.5 대비 변경 내역은 `CHANGES_V1.5.md`에 있습니다.
