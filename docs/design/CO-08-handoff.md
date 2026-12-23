# CO-08 · 6차 학습 실험 인계

[5차 계획](../FIFTH_ADVANCED_PLAN.md)의 학습 인계 조건을 [검증 실행기](../../scripts/cooperation_handoff.py)와 [공개 예제 및 제외 목록](../experiments/43-co08-handoff.json)에 담았다.

```sh
uv sync --locked
uv run python scripts/cooperation_handoff.py --check
```

이 명령은 동결한 소스와 설정을 확인하고 개발 시드 42의 두 판을 새로 실행한다. 기본 지형 E군은 7틱 B 이탈 후 140틱에 인원 부족으로 실패하며, 이탈이 없는 방 구조 E군은 배송에 성공한다. 정책 없는 재생 결과와 실행 결과를 대조하고 모든 판단의 입력·행동·결과 연결과 수신 시점을 검증한다. 공개 파일에는 첫 판단, 마지막 판단, 최초 유효 수신함과 배정 사례만 보관한다. 예제는 동작 설명용이며 학습 효과를 검증한 데이터셋으로 해석하지 않는다.

샘플 규격은 cooperation.sample.v1, 인계 묶음은 cooperation.handoff.v1이다. input은 관측과 개인 기억, 허용 선택지이며 action은 해당 판단의 선택이다. outcome은 다음 틱의 에너지 변화·충돌 등으로 별도 보관한다. team_result_ref는 에피소드 ID로 연결한다. 학습 입력을 만들 때 input만 사용하며 outcome과 팀 종료 사유를 프롬프트에 포함하지 않는다.

직접 재생하려면 저장소 루트에서 다음 명령을 실행한다.

```sh
uv run python -m mas_sandbox cooperate --terrain default --group E --seed 42 --depart B --at 7 --out runs/co08-handoff-failure
uv run python -m mas_sandbox replay runs/co08-handoff-failure
uv run python -m mas_sandbox cooperate --terrain rooms --group E --seed 42 --out runs/co08-handoff-success
uv run python -m mas_sandbox replay runs/co08-handoff-success
```

전체 판단은 검증된 리플레이에 기존 extract_samples 함수를 호출해 추출한다. 호출 전에 require_development로 시드·초기 상태 해시·에피소드 ID를 검사하고, 추출 시 split="development"와 제외 에피소드 집합을 전달한다. 공개 샘플은 위 실행기로 재생성할 수 있다.

평가 제외 목록은 CO-07의 60개 초기 배치와 720개 에피소드 ID를 모두 포함한다. 동일 시드 또는 동일 초기 상태는 군·좌석·이탈 일정·이름을 바꾸어도 학습에서 제외한다. 검사 함수는 ID 변경으로 이 제한을 우회하는 입력도 거부한다. 6차 데이터 파이프라인은 이 검사를 적용해야 한다. 목록 자체가 외부 학습 코드를 자동 제어하지는 않는다.

공개 평가 배치는 SFT, 강화학습, 프롬프트 예시, SQLite 검색, 보상 조정에서 제외하고 회귀 검증에만 사용한다. 실제 모델 학습을 시작하기 전에 새로운 학습·검증·비공개 최종 배치를 분리한다. 이 단계에서는 LLM 가중치를 학습하지 않는다.
