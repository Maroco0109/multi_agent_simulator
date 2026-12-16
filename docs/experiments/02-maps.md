# ADV-02 고정 개발 맵

2026-12-16. 기존 Resource Race에 개방형, 미로, 병목 맵을 추가했다. 크기 20×20, 시작점 3개, 출구 후보 4개의 좌표와 에너지·시야·자원 수·점수는 기준선과 같다. 벽만 바꿨다.

| 설정 ID | 벽 수 | 시작점→출구 최단 거리 범위 | 검증할 행동 |
|---|---:|---:|---|
| resource_race_open | 0 | 9~25 | 개방 공간 탐색 |
| resource_race_maze | 57 | 9~69 | 번갈아 배치된 통로의 우회와 기억 |
| resource_race_bottleneck | 19 | 9~26 | 한 칸 통로에서의 경로 경쟁 |

미로에는 x=5,9,14 세 장벽이 있고 통과 지점의 y는 17,2,17이다. 병목은 x=9 장벽의 y=10에서만 통과할 수 있다. 모든 시작점에서 모든 출구 후보와 모든 빈칸에 도달할 수 있음을 테스트했다. 전체 에너지 100으로 무조건 탈출할 수 있다는 보장은 아니다.

다음 명령으로 각 맵을 실행한다. 연속 실행 시 기록 디렉터리 이름 충돌을 방지하도록 맵별 출력 루트를 지정한다.

```sh
uv run --frozen python -m mas_sandbox run --scenario resource_race_open --seed 1000 --policies greedy,greedy,greedy --out runs/open
uv run --frozen python -m mas_sandbox run --scenario resource_race_maze --seed 1000 --policies greedy,greedy,greedy --out runs/maze
uv run --frozen python -m mas_sandbox run --scenario resource_race_bottleneck --seed 1000 --policies greedy,greedy,greedy --out runs/bottleneck
```

설정은 configs/resource_race_<이름>.toml, 맵은 configs/maps/resource_race_<이름>.txt에 있다. 시나리오 엔진은 모두 resource_race다. 실험 설정에서 experiment.scenario에 설정 ID를 지정할 수 있다.

검증은 tests/unit/test_advanced_maps.py의 6개 테스트가 담당한다. 비교 조건, 모든 칸의 접근 가능성, 세 시드의 결정론적 생성, 각 설정 ID의 CLI 실행을 확인했다.

이 세 맵은 개발용 공개 구조다. 아직 학습·검증·최종 평가 분할이나 절차적 생성은 구현하지 않았다. 이 맵에서 얻은 개선을 미학습 구조에 대한 일반화로 주장하지 않는다. 벽이 달라 자원 후보 수와 시드별 자원 배치도 달라지므로, 맵 간 비교에서는 동일 자원 배치가 보장되지 않는다.
