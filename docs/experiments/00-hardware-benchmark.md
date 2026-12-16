# ADV-00 로컬 목표 선택 파일럿

2026-12-16 · M5 MacBook Air 24GB · Ollama 0.34.4 · [응답별 기록](00-goals.csv)

EXAONE과 Qwen을 후속 비교 대상으로 둔다. 이 실험은 명시된 규칙을 JSON으로 따르는지 살폈다. 시뮬레이션 성과, 실패 원인 분석, 전략 개선 능력은 아직 평가하지 않았다.

| 순서 및 모델 | 로컬 ID | 첫 요청 초 | 규칙 일치 | 이후 중앙값 초 | 최대 초 | 생성 tok/s |
|---|---|---:|---:|---:|---:|---:|
| qwen3.5:9b | 56671c2ab938 | 6.689 | 7/8 | 0.557 | 0.639 | 25.38 |
| gemma4:12b | 6114515d63c1 | 6.442 | 7/8 | 0.690 | 0.724 | 27.89 |
| exaone3.5:7.8b | c7c4e3d1ca22 | 3.473 | 8/8 | 0.553 | 0.658 | 28.16 |
| gemma3:12b | b92b218582c5 | 6.980 | 7/8 | 0.809 | 0.855 | 17.82 |

첫 요청은 1번 문항과 동일한 예열용이며 지연 및 정답 집계에서 제외했다. 이후 32개 응답 모두 JSON goal을 읽을 수 있었다. Qwen과 Gemma 4는 에너지 20 경계에서, Gemma 3는 수집품 4개에서 EXIT 대신 LOOT를 골랐다. 한 문항 차이로 모델 우열을 확정하지 않는다.

## 재현 조건

127.0.0.1:11434/api/generate에 순차 요청했다. format=json, stream=false, num_ctx=2048, num_predict=48, temperature=0, seed=42, keep_alive=1m으로 설정했다. Qwen과 Gemma 4에는 think=false를 추가했다. 각 모델 종료 시 keep_alive=0으로 해제했다. 생성 속도는 측정 8회의 eval_count 합을 eval_duration 합(초)으로 나눈 값이다. 응답 시간은 요청부터 전체 응답 수신까지이며 첫 토큰 지연과 구분한다.

아래 문자열의 중괄호 변수는 CSV 열 순서대로 대입한다. x와 l은 0 또는 1을 False 또는 True로 바꾼다. supply도 False 또는 True로 표시한다.

```text
Output JSON only {"goal":"..."}. First matching rule wins. 1. If energy <=30 and supply visible choose SUPPLY. 2. If exit visible and (loot held >=3 or energy <=20) choose EXIT. 3. If loot visible choose LOOT. 4. Otherwise EXPLORE. Energy {e}, loot held {n}, supply visible {supply}, exit visible {x}, loot visible {l}.
```

## 측정 한계

시스템 전체 Swap 사용량은 직전 1,677MiB, 두 번째 모델 이후 6,548MiB, 종료 후 6,476MiB였다. 다른 프로세스도 포함하므로 개별 모델에 귀속할 수 없다. 26B는 제외했고 종료 시 ollama ps가 비어 있음을 확인했다. API의 모델 크기는 실제 최대 메모리로 사용하지 않았다.

다음 측정에서는 순서와 문항을 바꿔 반복하고 경계값, 잘못된 입력, 실패 보고서 요약을 추가한다. 독립 실행별 메모리 압력, 첫 토큰 시간, 전력량 및 지속 처리량은 미측정이다.
