# F12 — E01 기준선 실험과 보고

Phase 3 · 의존: F09 (F10이 있으면 전 에피소드 검증에 사용) · PLAN §9.2, §9.3 E01

## 목적

"목적 지향 행동(Greedy)은 무작위 행동(Random)보다 효율적이다"(E01)를 30개 시드로 실험하고, 결과가 가설과 다르더라도 그대로 `docs/EXPERIMENTS.md`와 README에 기록한다.

## 범위

포함
- `configs/experiments/e01_baseline.toml`, 파일럿용 `configs/experiments/e01_pilot.toml`(같은 설정, 시드 1000~1004)
- 파일럿 실행, 본 실험 실행, 결과 검증, `docs/EXPERIMENTS.md` E01 절, README 결과 절

범위 밖
- 정책 개선 → 결과를 보고 새 기능(F13 등)으로 제안한다. 이 기능 안에서 Greedy를 고치지 않는다.
- E02~E05 → F13~F15

PLAN Phase 표기는 3이지만 Viewer와 무관하므로 F09가 머지되면 바로 시작할 수 있다.

## 실험 설계

| 항목 | 값 |
|---|---|
| 주 비교 | 동종 `RRR` vs `GGG`, 시드별 쌍 비교 |
| 보조 | 혼합 `RGG`, 좌석 회전 3개(DD-29) |
| 시드 | 1000~1029 (30개, 사전 고정). 9000번대는 이후 보류 평가용으로 남긴다 |
| 에피소드 수 | 30 + 30 + 90 = 150 |
| 분석 단위 | 에피소드(동종) 또는 시드별 회전 평균(혼합). Agent 단위로 표본 수를 부풀리지 않는다 |
| 주 지표 | `team_score`, `extraction_rate` |
| 보조 지표 | `total_secured_loot`, 종료 상태 분포(EXTRACTED/EXHAUSTED/TIMED_OUT), `invalid_rate`, `conflict_rate` |
| 보고 | 평균·표준편차·중앙값, 쌍 차이 평균·표준편차, 승/무/패, 정확 부호 검정 p값(F09) |
| 설정 | 기본 `resource_race`, 탈출구 시드 선택(DD-17) 적용 |

## 구현 단계

1. 설정 파일 작성(위 표). → 완료: `experiment --config configs/experiments/e01_baseline.toml --dry-run`(F09)이 에피소드 150개 목록을 출력한다.
2. 파일럿: `e01_pilot.toml`(시드 1000~1004)로 실행하고 lineup별 탈출률을 본다. 결과와 관계없이 3단계로 간다. 두 정책 모두 탈출률이 0이면 그 사실을 EXPERIMENTS.md "파일럿" 항에 적는다. → 완료: 파일럿 수치가 EXPERIMENTS.md에 있다.
3. 본 실험 150 에피소드 실행. → 완료: 실패 에피소드 0개, `paired.csv` 생성.
4. 검증: F10이 머지돼 있으면 모든 에피소드에 `verify_run()`을 돌린다. 없으면 무작위 시드 3개를 두 번 실행해 체크섬 열이 같은지 확인한다. → 완료: 검증 결과가 EXPERIMENTS.md에 있다.
5. `docs/EXPERIMENTS.md` E01 절 작성(아래 틀). → 완료: 표의 숫자 3개를 CSV와 대조해 같음을 확인했다.
6. README "결과" 절에 핵심 수치 한 줄과 재현 명령을 넣는다. → 완료: README 명령을 그대로 실행해 같은 `agents.csv`가 나온다(latency 열 제외).

## EXPERIMENTS.md E01 틀

```markdown
## E01 — Random vs Greedy (resource_race)
- 가설: 목적 지향 행동은 무작위 행동보다 효율적이다
- 코드: <git commit>, 설정: configs/experiments/e01_baseline.toml, 결과: runs/exp_e01_baseline_<시각>/
- 재현: `uv run python -m mas_sandbox experiment --config configs/experiments/e01_baseline.toml`
### 결과
| lineup | n | team_score 평균±SD | 중앙값 | extraction_rate 평균 | EXTRACTED/EXHAUSTED/TIMED_OUT |
### 쌍 비교 (GGG − RRR, 시드 30)
| 지표 | 차이 평균 | SD | 승/무/패 | 부호 검정 p |
### 관찰
### 한계 (파일럿 결과, 고정 벽 배치, 기억 없는 Greedy 등)
```

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F12-01 | 재현성 | 같은 설정으로 두 번 실행한 `agents.csv`가 latency 열을 빼면 같음 |
| T-F12-02 | 문서 대조 | EXPERIMENTS.md 표의 `GGG` team_score 평균, `RRR` extraction_rate, 쌍 차이 평균이 CSV에서 다시 계산한 값과 소수 둘째 자리까지 같음 |
| T-F12-03 | 오프라인 | 네트워크 없이 `uv run pytest` 전체 통과(PLAN §14.2 마지막 항목) |

## 완료 기준

PLAN Phase 3 완료 기준 중 "E01 실험의 결과를 README 또는 docs/EXPERIMENTS.md에서 확인할 수 있다"와 §13 Phase 3의 "30개 시드 기준 Random/Greedy 비교 결과 저장", §14.2 "외부 LLM 없이 전체 MVP 테스트가 실행된다"를 체크한다. F11까지 머지돼 있으면 PLAN §17 MVP 완료 정의를 하나씩 점검해 PROGRESS.md에 적는다.

## 위험·미결정

- 기억 없는 Greedy는 시야 3 안에 탈출구가 보여야 탈출한다. 두 정책 모두 탈출률이 0에 가깝다면 E01은 "현재 정의로는 차이를 보이지 못함"이라는 결과가 되고, 그것도 기록해야 하는 결과다. 이때 다음 제안은 "탈출구 위치만 기억하는 Greedy 변형"을 E01b로 F13 앞에 두는 것이다.
- 쌍 비교는 시드를 짝으로 쓰지만 동종 lineup끼리라 같은 에피소드 안의 비교가 아니다. 혼합 `RGG`의 같은 에피소드 내 Random 좌석과 Greedy 좌석 비교는 보조 결과로만 쓴다(좌석 수가 1:2로 다르다).
