# 기술 독립형 게임 기획 문서 (Platform-Independent Master GDD) 가이드 및 템플릿

이 문서는 **플랫폼(PC/모바일/콘솔), 프로그래밍 언어(C#/C++/TypeScript 등), 게임 엔진(Unity/Unreal/Godot 등)**이 교체되더라도 기획 문서의 구조와 본문을 그대로 유지·재사용할 수 있도록 설계된 표준 명세 체계입니다.

---

## 1. 핵심 설계 원칙

1. **관심사 분리 (3계층 구조, MDA 기반)**
   * **Layer 0 (CIM - Computation Independent Model):** 도메인 개념, 코어 루프, 승패 조건, 용어 사전 등 비즈니스/기획 본질만 기록합니다.
   * **Layer 1 (PIM - Platform Independent Model):** 특정 엔진·언어·디바이스에 종속된 표현을 완전히 배제한 상태에서 데이터, 수식, 상태 머신, 논리 입력, 이벤트, 테스트 케이스를 명세합니다.
   * **Layer 2 (PSM - Platform Specific Model):** Layer 1의 추상 명세를 실제 타겟 플랫폼·엔진·언어로 번역하는 매핑 어댑터 부록입니다. **기술 스택 교체 시 이 레이어만 수정·교체합니다.**
2. **언어·엔진 중립 표기**
   * 데이터 타입은 언어별 `int`/`float` 대신 비트 폭과 정밀도(`Int32`, 만분율 `basis_point` 등)로 명시합니다.
   * 제어 흐름과 상태는 표준 상태 머신(FSM/HFSM) 표로 고정합니다.
   * 입력은 물리 키(`Space`, `터치`)가 아닌 논리 액션(`ACT_JUMP`)으로 분리합니다.
3. **고유 ID 기반 추적성**
   * 모든 엔티티, 규칙, 상태, 이벤트, 에셋 큐에 불변 ID를 부여하여 문서 간 상호 참조 및 포팅 후 QA 검증을 일관되게 유지합니다.

---

## 2. 문서 전체 계층 및 목차 구조

| 레이어 | 대분류 항목 | 기술 교체 시 | 핵심 역할 |
| :--- | :--- | :---: | :--- |
| **Layer 0 (CIM)** | 1. 프로젝트 헌장 및 게임 코어 비전<br>2. 용어 사전(Ubiquitous Language) 및 ID 규칙 | **유지** | 장르, 코어 루프, 승패 조건, 도메인 용어 통일 |
| **Layer 1 (PIM)** | 3. 세계 규약(단위·좌표·시간·난수)<br>4. 논리 입력 및 UX/UI 계약<br>5. 데이터 스키마 및 영속성 계약<br>6. 도메인 규칙·수식·상태 머신<br>7. 이벤트 버스 및 외부 통신 계약<br>8. 표현·오디오·에셋 추상 계약<br>9. 비기능 요구사항 및 검증 시나리오(QA) | **유지** | 엔진·언어 명칭을 배제한 완전한 게임 동작 명세 |
| **Layer 2 (PSM)** | 10. 플랫폼별 매핑(입력·해상도·스토어·저장소)<br>11. 엔진별 매핑(좌표계·생명주기·물리·에셋)<br>12. 언어별 타입·직렬화·오차 구현 규칙 | **교체** | Layer 1의 추상 명세를 실제 기술 스택으로 번역 |

---

## 3. Layer 0: 도메인 본질 명세 (CIM)

### 3.1 프로젝트 헌장 및 게임 코어 비전
* **게임 개요:** 장르, 핵심 타겟, 핵심 재미 요소(Core Pillars)
* **코어 루프(Core Loop):** 엔진 개념 없이 동사 중심으로 표현 (예: `탐색 -> 전투 -> 보상 획득 -> 성장 -> 상위 지역 탐색`)
* **게임 모드 및 승패·종료 조건:** 세션 시작 조건, 승리/패배/무승부 판정 기준, 강제 종료 및 재접속 시 복구 정책
* **설계 근거(Design Rationale / Decision Log):** 주요 규칙을 채택한 이유와 기각한 대안을 기록하여 포팅 시 기획 의도 왜곡 방지

### 3.2 용어 사전 및 전역 식별자(ID) 규칙
* **표준 도메인 용어집:** 기획서·코드·데이터 테이블에서 하나의 개념은 반드시 단일 영문 키로 통일 (예: `HP`로 통일하고 `Life`, `Health` 혼용 금지)
* **네임스페이스 기반 ID 규칙:**
  * 규칙: `RULE_{DOMAIN}_{NNN}` (예: `RULE_COMBAT_001`)
  * 스탯/속성: `STAT_{NAME}` (예: `STAT_MAX_HP`)
  * 논리 입력: `ACT_{NAME}` (예: `ACT_JUMP`)
  * 이벤트: `EVT_{ENTITY}_{ACTION}` (예: `EVT_UNIT_DIED`)
  * 표현 큐: `CUE_{CATEGORY}_{NAME}` (예: `CUE_HIT_CRITICAL`)
  * UI 화면: `UI_{TYPE}_{NAME}` (예: `UI_MODAL_SHOP`)

---

## 4. Layer 1: 기술 중립 상세 명세 (PIM)

### 4.1 세계 규약 (단위·좌표·시간·난수)
엔진 교체 시 가장 빈번한 오차가 발생하는 영역이므로 논리 기준을 최상단에 고정합니다.
* **물리 단위 표준:** 길이(`m`), 질량(`kg`), 시간(`s` 또는 `ms`), 각도(`deg` 또는 `rad`), 속도(`m/s`)
* **논리 좌표계:** `+X`, `-Z` 등 엔진 종속 축 대신 논리 방향(`Forward`, `Backward`, `Right`, `Left`, `Up`, `Down`)으로만 서술
* **고정 시뮬레이션 틱(FixedTick) 및 실행 순서:**
  * 기준 주기: 예) `FixedTick = 1/60s (16.666...ms)`
  * 1틱 내부 결정론적 실행 순서:
    1. 입력 샘플링
    2. 쿨타임 및 버프/디버프 타이머 갱신
    3. 규칙·스킬 판정
    4. 이동 및 충돌 해석
    5. 상태 머신 전이
    6. 도메인 이벤트 발행
    7. 표현 계층(렌더링/오디오) 동기화
* **난수(RNG) 규약:** 시드 관리 단위(전역 / 세션 / 전투별), 분포 방식(균등, 가중치, 천장 보정 수식)

### 4.2 논리 입력 및 UX/UI 계약
* **논리 액션 카탈로그:**
  * 항목: `Action ID`, `값 타입(Bool / Axis1D / Axis2D)`, `판정 패턴(Pressed / Released / Hold(t) / DoubleTap(t))`, `선입력 버퍼(ms)`, `활성 컨텍스트(Gameplay / Menu / Dialog)`
* **UI 상태 및 레이아웃 계약:**
  * 화면 전이도(Screen Flow) 및 모달 스택 규칙
  * 픽셀 좌표 대신 안전 영역(Safe Area) 기준 상대 배치 비율 및 최소 터치/클릭 영역
  * 키보드/게임패드 포커스 네비게이션 순서
  * 화면에 바인딩되는 도메인 데이터 필드 ID 및 갱신 시점

### 4.3 데이터 스키마 및 영속성 계약
* **데이터 3분류:** 정적 마스터 데이터(밸런스 테이블) / 동적 런타임 상태 / 영속 저장 데이터(Save Schema)
* **언어 중립 타입 규약:**
  * 정수: `Int32`, `Int64` 및 허용 범위 명시 (예: `Int32 [0..999999]`)
  * 비율/실수: 부동소수점 오차 방지를 위해 만분율 정수(`10000 = 100.00%`) 또는 고정 소수점 스케일 명시
  * 문자열: 인코딩(`UTF-8`), 최대 길이, 허용 정규식(ECMA-262 공통 집합)
* **무결성 및 마이그레이션:** 외래 키 참조, 필수/선택 여부, 누락 시 기본값(Fallback), 구버전 세이브 로드 시 마이그레이션 규칙

### 4.4 도메인 규칙·수식·상태 머신
* **수식 명세 규칙:** 입력 변수 ID, 단위, 연산 우선순위, 최소/최대 클램핑(`Clamp`), 소수점 처리 방식(`Floor`, `Ceil`, `RoundHalfUp`), 0으로 나누기 방어 규칙 필수 기재
* **상태 머신(FSM / HFSM) 명세표 형식:**

| 현재 상태 | 진입 동작 (OnEnter) | 유지 중 조건 | 트리거 이벤트 | 가드 조건 (Guard) | 다음 상태 | 종료 동작 (OnExit) | 우선순위 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| `STATE_IDLE` | 이동 속도 0 초기화 | 지면 접촉 | `ACT_JUMP.Pressed` | `STAT_STAMINA >= 10` | `STATE_JUMP` | - | 1 |

* **경계 조건(Edge Case) 표:** 동시 입력, 동일 틱 내 피아 동시 사망, 인벤토리 가득 참 상태에서 보상 수령 등 예외 처리 규칙 고정

### 4.5 이벤트 버스 및 외부 통신 계약
* **내부 도메인 이벤트:** `이벤트 ID`, `발행 주체`, `페이로드 스키마`, `구독자`, `동기/비동기 여부`
* **외부 포트(Port) 계약:** 인증, 결제, 리더보드, 클라우드 세이브, 멀티플레이 통신을 특정 SDK가 아닌 요청/응답 스키마(OpenAPI 등), 타임아웃, 재시도 정책, 오프라인 폴백 동작으로 명세

### 4.6 표현(비주얼·오디오) 및 에셋 추상 계약
* **논리 큐(Cue) 매핑:** 규칙 문서에는 파일 경로 대신 추상 큐 ID(`CUE_HIT_CRITICAL`)만 사용
* **표현 타이밍 및 정책:** 트리거 시점(예: 판정 프레임 `+0ms`), 동시 재생 상한 및 중단 정책, 3D 감쇠 반경(`m`), 애니메이션 구간(선딜레이·활성 판정·후딜레이·캔슬 가능 구간)
* **에셋 규약:** 피벗(원점) 기준(예: 캐릭터 발바닥 중앙), 폴리곤·텍스처·메모리 예산 상한

### 4.7 비기능 요구사항 및 검증 시나리오 (QA)
* **성능 예산:** 목표 프레임(예: 60fps), 최대 로딩 시간, 동시 활성 엔티티 상한, 메모리 상한
* **Given-When-Then 수용 테스트:** 언어·엔진 교체 후 동일한 동작을 기계적으로 검증할 수 있도록 핵심 규칙마다 입력값과 정확한 기대 출력값 표 첨부

---

## 5. Layer 2: 플랫폼·엔진·언어 매핑 어댑터 (PSM — 교체 구역)

> 이 섹션은 타겟 환경별로 별도 부록 파일(예: `psm_unity_csharp_pc.md`, `psm_unreal_cpp_console.md`)로 분리하여 관리합니다.

### 5.1 플랫폼 매핑
* **입력 바인딩 표:** 논리 액션 ID → PC(키보드/마우스), 모바일(가상 패드/제스처), 콘솔(게임패드) 매핑
* **플랫폼 제약:** 해상도/종횡비 대응, 스토어 심사 정책, 인앱 결제, 클라우드 저장소 구현체

### 5.2 엔진 매핑
* **좌표계 및 스케일 변환:** 논리 축(`Forward / Up / Right`) → 대상 엔진 좌표축 및 단위 변환 비율
* **생명주기 매핑:** 논리 `FixedTick` → 대상 엔진 콜백 (예: Unity `FixedUpdate`, Godot `_physics_process`, Unreal Substepping/Tick)
* **에셋 및 씬 매핑:** 추상 큐 ID(`CUE_*`) → 실제 엔진 에셋 경로/리소스 매핑

### 5.3 언어 매핑
* **타입 매핑표:** 문서의 `Int32`, `Int64`, `Decimal`, `UUID`, `Enum`을 대상 언어(C#, C++, TypeScript 등)의 구체 타입으로 매핑
* **직렬화 및 오차 규칙:** JSON/Protobuf/FlatBuffers 직렬화 라이브러리 및 부동소수점 반올림 구현 규약

---

## 6. Layer 0~1 작성 시 금지어 vs 권장 표현 가이드

| 피해야 할 종속 표현 (Layer 0~1 금지) | 권장하는 중립 표현 (Layer 0~1 필수) |
| :--- | :--- |
| "Unity Prefab을 `Instantiate`한다" | "엔티티 템플릿 `ENT_BULLET_01`을 논리 좌표에 생성한다" |
| "`Update()`에서 `Time.deltaTime`을 곱한다" | "고정 시뮬레이션 틱(`dt = 1/60s`)마다 속도를 적분한다" |
| "`Space` 키를 누르면 점프한다" | "논리 액션 `ACT_JUMP`의 `Pressed` 이벤트 수신 시 점프 전이를 평가한다" |
| "`float`으로 계산하고 `Mathf.FloorToInt`한다" | "만분율 정수 연산 후 최종 단계에서 내림(`Floor`)하여 `Int32`로 확정한다" |
| "`PlayerPrefs`에 JSON 문자열로 저장한다" | "영속 저장 포트(`PORT_LOCAL_SAVE`)에 `SaveSchema v1.0`으로 기록한다" |
| "Z축 양의 방향으로 5유닛 밀어낸다" | "피격 기준 `Backward` 논리 방향으로 `5.0 m` 이동 벡터를 적용한다" |

---

## 7. 기술 중립 상세 규칙 작성 예시 (YAML)

```yaml
rule_id: RULE_COMBAT_DAMAGE_001
version: "1.2.0"
layer: "Layer1_PIM"
description: "물리 공격 피해량 계산 및 적용 규칙"

inputs:
  attacker_atk: { type: Int32, range: [0, 999999] }
  defender_def: { type: Int32, range: [0, 999999] }
  skill_rate_bp: { type: Int32, unit: "basis_point_10000", range: [0, 100000] }
  is_critical: { type: Bool }

constants:
  def_constant: 100
  crit_multiplier_bp: 15000 # 150.00%
  min_damage: 1

formula:
  steps:
    - "raw = (attacker_atk * skill_rate_bp) / 10000"
    - "mitigated = raw * def_constant / (def_constant + defender_def)"
    - "crit_applied = is_critical ? (mitigated * crit_multiplier_bp / 10000) : mitigated"
    - "final_damage = max(min_damage, floor(crit_applied))"
  rounding: "Floor to Int32 at final step"

side_effects:
  - target: "defender.STAT_CUR_HP"
    operation: "clamp(STAT_CUR_HP - final_damage, 0, STAT_MAX_HP)"
  - emit_event: "EVT_DAMAGE_APPLIED"
    payload: { amount: "final_damage", critical: "is_critical" }
  - trigger_cue: "is_critical ? CUE_HIT_CRIT : CUE_HIT_NORMAL"

acceptance_tests:
  - name: "기본 방어력 감쇄 및 소수점 내림 검증"
    given: { attacker_atk: 150, defender_def: 100, skill_rate_bp: 12000, is_critical: false }
    expect: { final_damage: 90 }
  - name: "최소 피해량 보장 검증"
    given: { attacker_atk: 1, defender_def: 9999, skill_rate_bp: 10000, is_critical: false }
    expect: { final_damage: 1 }
```