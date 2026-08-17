---
name: naver-menu-harness
description: "네이버 플레이스 식당 메뉴 데이터 수집 파이프라인을 조율하는 오케스트레이터. '네이버 메뉴 수집', '식당 메뉴 데이터셋', '메뉴 데이터 모아줘', '수도권 식당 메뉴 크롤링/스크래핑' 같은 초기 실행 요청뿐 아니라, 후속 작업 — '지역 확장(수도권 외)', '전국으로 확대', '재수집', '다시 수집', 'CSV 업데이트', '스키마 수정/컬럼 추가/변경', '특정 지역만 다시', '이전 결과 보완' — 요청에도 반드시 이 스킬을 사용한다."
---

# Naver Menu Harness Orchestrator

네이버 플레이스에서 수도권 식당의 메뉴 데이터를 수집해 `data/naver_menu_dataset.csv`에 표준 스키마로 누적하는 4인 에이전트 팀을 조율한다. 엔티티 리졸루션 실험용 원시 상품명(메뉴명) 데이터셋 구축이 목적이다.

## 실행 모드: 에이전트 팀 (팬아웃/팬인)

탐색→수집은 병렬 독립 작업이 자연스러운 팬아웃/팬인 구조이며, 팀원 간 발견 공유(예: 탐색기가 새 지역 결과를 내놓을 때마다 수집기에게 알림, 수집기가 저장소 관리자에게 증분 알림)가 품질과 신뢰성(부분 실패 시에도 그때까지 결과 보존)에 직결되므로 에이전트 팀 모드를 사용한다.

## 에이전트 구성

| 팀원 | 에이전트 타입 | 역할 | 스킬 | 출력 |
|------|-------------|------|------|------|
| explorer | naver-menu-explorer | 지역·업종별 식당 목록/URL 탐색 | naver-place-explore | `_workspace/01_explorer_*.jsonl` |
| collector-1 | naver-menu-collector | 메뉴 페이지 파싱 (병렬 인스턴스 1) | naver-menu-scrape | `_workspace/02_collector_collector-1_raw.jsonl` |
| collector-2 | naver-menu-collector | 메뉴 페이지 파싱 (병렬 인스턴스 2) | naver-menu-scrape | `_workspace/02_collector_collector-2_raw.jsonl` |
| storage | menu-storage-manager | 표준 스키마 정제 + CSV 누적 저장 + 중복 방지 | menu-csv-store | `data/naver_menu_dataset.csv` |

**수집기는 2개로 고정한다.** 요청받은 식당 수가 많더라도 collector 인스턴스를 늘리지 않는다 — 과도한 동시 요청 금지 원칙은 팀 규모가 아니라 실제 동시 접속 수에 대한 것이므로, 처리량은 작업 배치를 늘려서 확보하고 동시성은 2로 유지한다.

## 워크플로우

### Phase 0: 컨텍스트 확인 (초기/후속 판별)

1. `data/naver_menu_dataset.csv` 존재 여부와 `_workspace/collected_places.log` 존재 여부를 확인한다.
2. 사용자 요청을 아래 네 가지로 분류한다:
   - **초기 실행** — 산출물 없음, 또는 산출물은 있으나 사용자가 "새로 처음부터"를 명시
   - **지역 확장** — 기존 산출물 존재 + "수도권 외", "전국", "OO 지역 추가" 등의 요청 → `naver-place-explore` 스킬의 `references/regions.md`에 새 광역단체 섹션을 추가한 뒤, 새로 추가된 지역만 대상으로 Phase 2~4 재실행 (기존 CSV 행은 보존, append만 함)
   - **재수집** — 특정 매장/지역의 메뉴를 다시 가져오라는 요청 → 해당 범위만 `collected_places.log`에서 제외 처리하고 Phase 2~4 재실행. CSV의 동일 dedup 키 행은 최신 값으로 갱신(기본값)
   - **스키마 수정** — 컬럼 추가/삭제/이름 변경 요청 → 팀을 새로 구성하지 않고, 리더가 직접 `menu-csv-store` 스킬 문서와 기존 CSV를 수정 범위에 맞춰 갱신한다. 기존 데이터를 손실 없이 마이그레이션할 방법(예: 신규 컬럼은 빈 값 대신 재수집으로 채움)을 사용자에게 확인 후 진행. 컬럼 순서/구성 변경은 이 스킬의 "저장 스키마" 정의와 `menu-csv-store` 스킬 둘 다 동기화해서 갱신한다
3. `_workspace/` 미존재 → 신규 생성. 존재 + "새로 처음부터" 지시 → 기존 `_workspace/`를 `_workspace_{YYYYMMDD_HHMMSS}/`로 이동 후 새로 생성. 그 외(지역 확장/재수집/일반 후속)는 기존 `_workspace/`를 그대로 이어서 사용한다.

### Phase 1: 준비
1. 사용자 요청에서 이번 실행의 대상 범위(지역/업종/매장)를 확정한다. 특별한 지정이 없으면 `references/regions.md`(naver-place-explore 스킬)의 수도권 전체를 순서대로 진행하되, 한 번의 실행에서 과도한 지역을 동시에 밀어붙이지 않도록 지역 배치(예: 5~8개 기초단체씩)로 나눠 순차적으로 팀 사이클을 반복해도 된다.
2. 네이버 API 키(`NAVER_CLIENT_ID`/`NAVER_CLIENT_SECRET`) 존재 여부를 먼저 확인해 explorer에게 전달한다. 없으면 사용자에게 발급 안내를 하고, 미보유 상태로 진행할지 확인한다.
3. 입력 조건을 `_workspace/00_input_scope.md`에 기록한다(대상 지역, 스키마 수정 여부, 재수집 대상 등 — 사후 감사용).

### Phase 2: 팀 구성

```
TeamCreate(
  team_name: "naver-menu-team",
  members: [
    { name: "explorer", agent_type: "naver-menu-explorer", model: "opus", prompt: "이번 실행 대상 지역 배치와 API 키 보유 여부, collected_places.log 경로를 전달" },
    { name: "collector-1", agent_type: "naver-menu-collector", model: "opus", prompt: "explorer의 산출물을 큐로 소비, collector-2와 배치를 나눠 순차 처리" },
    { name: "collector-2", agent_type: "naver-menu-collector", model: "opus", prompt: "explorer의 산출물을 큐로 소비, collector-1과 배치를 나눠 순차 처리" },
    { name: "storage", agent_type: "menu-storage-manager", model: "opus", prompt: "collector 산출물을 증분 소비해 CSV에 누적 저장, dedup 수행" }
  ]
)
```

작업 등록:
```
TaskCreate(tasks: [
  { title: "지역 배치 1 탐색", assignee: "explorer" },
  { title: "지역 배치 2 탐색", assignee: "explorer" },
  ...(지역 배치 수만큼)
  { title: "수집 배치 처리", assignee: null }  // collector-1/2가 자체 claim
  ...
  { title: "증분 저장", assignee: "storage" }  // 알림 기반으로 상시 처리, 명시 작업은 진행상황 추적용
])
```

> 팀원당 작업 수는 4~6개가 적정. 지역 배치와 수집 배치 개수는 Phase 1에서 정한 범위에 맞춰 조정한다.

### Phase 3: 탐색·수집·저장 (팀원 자체 조율)

**실행 방식:** 팀원들이 자체 조율. 리더는 모니터링과 개입만 한다.

1. explorer가 지역 배치를 하나씩 완료할 때마다 collector-1/2에게 SendMessage로 새 큐 항목을 알린다.
2. collector-1/2는 각자 배치를 claim해 순차 처리(딜레이 준수)하고, 완료 시 storage에게 알린다.
3. storage는 알림을 받을 때마다 증분으로 CSV에 반영한다 — 전체 완료를 기다리지 않는다.
4. 리더는 TaskGet으로 진행률을 확인하고, 팀원이 유휴 상태 알림 없이 오래 멈춰 있으면 SendMessage로 상태를 확인한다.

**산출물 저장 경로 (요약):**

| 팀원 | 경로 |
|------|------|
| explorer | `_workspace/01_explorer_{지역slug}.jsonl` |
| collector-1 | `_workspace/02_collector_collector-1_raw.jsonl` |
| collector-2 | `_workspace/02_collector_collector-2_raw.jsonl` |
| storage | `data/naver_menu_dataset.csv`, `_workspace/collected_places.log` |

### Phase 4: 통합 및 보고
1. 모든 지역 배치의 explorer 작업과 collector 배치가 완료됐는지 TaskGet으로 확인한다.
2. storage로부터 마지막 저장 보고(누적 행 수, 이번 실행 신규 행 수, 거부/스킵 건수)를 받는다.
3. `_workspace/02_collector_*_skipped.jsonl`, `_workspace/03_storage_rejected.jsonl`을 리더가 훑어 규모가 크면(예: 시도 대비 20% 이상) 사용자에게 원인 요약을 보고한다(예: robots.txt 차단 다수, 메뉴 미등록 업체 다수 등).
4. 사용자에게 결과 요약: 신규 매장 수, 신규 메뉴 행 수, CSV 누적 총 행 수, 이번 실행 대상 지역 목록.

### Phase 5: 정리
1. 팀원들에게 종료 요청(SendMessage)
2. `TeamDelete`로 팀 정리
3. `_workspace/` 보존 (사후 검증·감사 추적용, 다음 지역 확장/재수집 실행의 입력으로도 재사용)
4. 사용자에게 최종 결과 요약 + 후속 옵션 안내("지역 확장", "특정 지역 재수집" 등 가능함을 알림)
5. **실행 후 피드백 요청** — 결과 품질, 팀 구성, 워크플로우에 개선할 점이 있는지 사용자에게 묻는다. 피드백이 있으면 해당 스킬/에이전트 정의를 수정하고 CLAUDE.md 변경 이력에 기록한다.

## 데이터 흐름

```
[리더] → TeamCreate → explorer ──SendMessage(새 큐)──→ collector-1
                          │                                  │
                          └──SendMessage(새 큐)──→ collector-2 │
                                                              │
                                              02_collector_*_raw.jsonl
                                                              │
                                              ──SendMessage(저장 알림)──→ storage
                                                              │
                                                              ↓
                                          data/naver_menu_dataset.csv (증분 append)
                                                              │
                                                              ↓
                                                    [리더: 결과 종합/보고]
```

## 에러 핸들링

| 상황 | 전략 |
|------|------|
| explorer 실패/중지 | 리더가 감지 → 상태 확인 → 재시작. 해당 지역 배치만 재시도, 나머지 진행분은 유지 |
| collector 1개 실패/중지 | 남은 collector 1개로 계속 처리(처리량만 감소), 리더가 재시작 시도 |
| collector 과반(2개 모두) 실패 | 사용자에게 알리고 진행 여부 확인 |
| robots.txt 차단 다수 발생 | 해당 경로/호스트 수집을 중단하고 사용자에게 보고 — 강제 우회하지 않는다 |
| storage 저장 실패 | 재시도 1회, 실패 시 raw jsonl은 `_workspace/`에 보존해 다음 실행에서 재처리 |
| 팀원 간 지역/업종 데이터 상충(예: 카테고리 표기 차이) | CSV에서 삭제하지 않고, storage가 원문 그대로(네이버 제공 값) 저장 — 임의 판단으로 정정하지 않음 |
| 대량/상업적 수집으로 판단되는 요청 | explorer/collector가 스스로 범위를 좁히거나 거부, 리더가 사용자에게 목적 확인 후 재조정 |

## 테스트 시나리오

### 정상 흐름 (초기 실행)
1. 사용자가 "수도권 식당 메뉴 데이터 수집해줘" 요청
2. Phase 0에서 산출물 없음 확인 → 초기 실행으로 분류
3. Phase 1에서 API 키 확인, 지역 배치 계획 수립(예: 서울 25개구를 5개씩 5배치)
4. Phase 2에서 4인 팀 구성 + 작업 등록
5. Phase 3에서 explorer가 배치별 탐색, collector-1/2가 병렬 파싱, storage가 증분 저장
6. Phase 4에서 결과 종합("신규 320개 매장, 4,150개 메뉴 행 저장")
7. Phase 5에서 팀 정리, `data/naver_menu_dataset.csv` 확인 가능

### 에러 흐름
1. Phase 3 진행 중 collector-2가 다수 요청에서 403 응답 연속 수신
2. collector-2가 리더에게 알리고 해당 배치 처리를 멈춤
3. 리더가 robots.txt/차단 여부를 재확인 → 일시적 차단으로 판단되면 지연 후 재시도, 정책상 차단이면 해당 경로 수집을 영구 중단
4. collector-1만으로 나머지 배치 계속 처리(처리 속도 저하는 감수)
5. Phase 4 보고에 "collector-2 구간 일부 미수집, 사유: robots.txt 차단" 명시

### 후속 흐름 (지역 확장 예시)
1. 사용자가 "이제 부산도 수집해줘" 요청
2. Phase 0에서 CSV/`collected_places.log` 존재 확인 → 지역 확장으로 분류
3. `references/regions.md`에 `## 부산광역시` 섹션 추가
4. 기존 `_workspace/`를 유지한 채 부산 지역만 대상으로 Phase 2~4 재실행
5. 기존 수도권 데이터는 그대로, 부산 데이터가 CSV에 추가로 append됨
