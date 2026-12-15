# F13~F16 — Phase 4~6 개요

MVP(F00~F12) 이후 기능의 방향과 MVP 설계가 미리 열어 둔 확장 지점만 적는다. 각 카드는 해당 Phase를 시작할 때 F00~F12와 같은 형식의 개별 문서로 나누고, 그때 이슈를 만든다. 지금 이슈를 만들지 않는 이유는 완료 기준을 정할 만큼 설계가 구체적이지 않기 때문이다.

## F13 — Utility·Planner 정책과 월드 기억 (Phase 4, PLAN §7.2)

- 시작 시점: MVP 완료(F11·F12 모두 머지) 후. E01에서 Greedy 탈출률이 0에 가까우면 E01b(탈출구만 기억하는 Greedy)를 먼저 한다.
- 설계 방향: 정책 내부의 `WorldMemory`(칸별 마지막 관측 Tick, 타일, 자원)를 `policies/memory.py`에 둔다. 코어와 `AgentState`에는 넣지 않는다(PLAN §5.2). Planner는 미탐색 경계(frontier) 탐색 + 목표 유지·재계획, Utility는 에너지·거리·가치·충돌 위험 가중합.
- MVP가 열어 둔 지점: `AgentPolicy`(F06), BFS(F06), DD-30 격리 규칙, `revisit_rate`(F09).
- 실험: E02(Greedy vs Utility), E03(Planner 기억 OFF/ON — 같은 클래스의 파라미터로 전환).
- 착수 시 정할 것: Utility 가중치 탐색 방법, 기억 용량 제한 여부.

## F14 — Survival·Cooperation 시나리오와 메시지 (Phase 4, PLAN §6, §9.3 E05)

- 시작 시점: F13과 독립. 단 E05 정책은 F13 정책을 바탕으로 한다.
- 설계 방향: 두 번째 시나리오가 생기는 이때 `resource_race`(F02)를 첫 구현으로 삼아 시나리오 공통 인터페이스(초기화, `score`, `is_success(agent)`)를 뽑는다. survival에서는 최대 Tick 도달이 성공이므로, 코어는 상태(TIMED_OUT 등)만 바꾸고 성공 판정은 시나리오가 한다.
- 메시지: 행동 집합에 `SEND`를 추가하거나 Tick별 별도 메시지 단계를 둔다. 수신은 다음 Tick 관측의 `inbox`. 내용은 분석 가능한 구조화 토큰(위치, 자원 유형)으로 제한하고, 메시지 비용과 통신 범위는 설정값이다. 정책 간 다른 통신 경로는 DD-30으로 막는다.
- 착수 시 정할 것: `SEND`가 이동과 같은 Tick에 가능한지, 메시지 비용 단위(에너지 또는 별도 예산).

## F15 — LLM 정책 (Phase 5, PLAN §7.4)

- 시작 시점: F13 이후 권장(비교 대상이 Greedy만이면 E06이 약하다).
- 설계 방향: `adapters/llm/`에 provider 독립 인터페이스와 네트워크 없는 mock provider. 입력은 `Observation.to_dict()`(F04), 출력 파싱은 `Action.from_dict()`(F03)를 재사용한다. 파싱 실패·timeout·예산 초과는 fallback(DD-24에 정책 선택 확장). 토큰·호출 수·비용·프롬프트 버전을 기록에 추가하되 체크섬에는 넣지 않는다. 리플레이는 기록된 `submitted_action`으로 하므로 모델을 다시 부르지 않는다(DD-21).
- 실험 보완(REVIEW R-23 참고): E04는 "Goal-level의 Score per Cost가 Tick-level 이상이고 점수 하락이 정한 한도 이내"로 다시 정의하고, LLM vs Greedy·Utility의 Score per Cost를 비교하는 E06을 추가한다.
- 착수 시 정할 것: 사용할 모델과 단가(그 시점 공식 문서로 확인), 에피소드당 비용 상한, `last_outcome`을 관측에 넣을지(DD-10).

## F16 — RL 어댑터 (Phase 6, PLAN §7.5)

- 시작 시점: 선택 사항. F13 이후.
- 설계 방향: `adapters/rl/`에 동시 행동 멀티 에이전트 환경 어댑터. action mask = legal_actions(F04). EXTRACTED·EXHAUSTED는 termination, TIMED_OUT은 truncation으로 대응시킨다. 관측 인코딩은 자기 중심 고정 크기 격자(시야 지름 7×7 × 채널).
- 선행 조건: "학습에 쓰지 않은 맵" 평가(PLAN §7.5)에는 맵이 여러 개 있어야 한다. 이 시점까지 복수 맵 또는 맵 생성 기능이 없으면 그것을 먼저 별도 기능으로 만든다.
- 착수 시 정할 것: 라이브러리와 버전(PLAN D08), 학습 시드·평가 시드 범위, 보상 정의(성과 지표와 분리).
