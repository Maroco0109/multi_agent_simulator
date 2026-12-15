"""F02 월드 생성이 `PYTHONHASHSEED`와 무관한지 확인한다(DD-14, T-F02-06 보강).

같은 시드라도 프로세스마다 초기 월드가 달라지면 실행 기록을 재현할 수 없다. 이 테스트가 잡는 것은
문자열·Enum이 든 집합의 순회 순서가 결과에 닿는 회귀다. `Position`(정수 tuple)의 해시는
`PYTHONHASHSEED`와 무관하므로, 좌표 집합을 순회하는 회귀는 이 테스트로 잡히지 않는다. 그쪽은
골든 값 테스트(`test_world_golden_value`)와 Python 3.14 교차 실행에 맡긴다.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "resource_race.toml"

SCRIPT = r"""
import json
import sys
from pathlib import Path

from mas_sandbox.core.canonical import state_checksum, static_hash
from mas_sandbox.scenarios.config import load_scenario_config
from mas_sandbox.scenarios.resource_race import generate_world

config = load_scenario_config(Path(sys.argv[1]))
checksums = []
for seed in range(1000, 1010):
    spec, state = generate_world(config, seed)
    checksums.append(state_checksum(static_hash(spec), state))
print(json.dumps({"probe_hash": hash("agent_01"), "checksums": checksums}))
"""


def run_with_hash_seed(hash_seed: str) -> dict[str, object]:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed}
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(CONFIG)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    parsed: dict[str, object] = json.loads(result.stdout)
    return parsed


def test_world_does_not_depend_on_hash_seed() -> None:
    """PYTHONHASHSEED=0과 =12345에서 시드 1000~1009의 초기 상태 체크섬이 같다."""
    a = run_with_hash_seed("0")
    b = run_with_hash_seed("12345")

    # 문자열 해시가 실제로 달랐는지 먼저 확인한다(같으면 이 테스트는 아무것도 검사하지 않는다).
    assert a.pop("probe_hash") != b.pop("probe_hash")
    assert a == b
    checksums = a["checksums"]
    assert isinstance(checksums, list)
    assert len(set(checksums)) == 10
