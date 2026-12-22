"""MM-08: offline registry, retrieval and recovery walkthrough on synthetic data."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from mm_migrate import import_session, project
from mm_recall import retrieve
from mm_session import SQLiteSession, history_rows
from si_compare import equal
from si_session import FAILURES, Session, contract

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.rl.evolution import NAMES

DOCS = Path(__file__).resolve().parents[1] / "docs/experiments"
REPORT = DOCS / "34-mm-demo.json"
CHOICES = ("refuel_earlier", "carry_more_before_exit", "escape_before_exhaustion", "avoid_rivals")


def synthetic(genes, cases):
    row = dict.fromkeys(FAILURES, 0)
    score = genes[0] + genes[2] - 5 * genes[1]
    row.update(games=1, agents=3, score=score, escaped=2, empty=1)
    return {"": row}, [dict(row, suffix="", seed=cases[0][1])]


def published_costs():
    paired = json.loads((DOCS / "32-mm-results.json").read_text())["paired"]
    recovery = json.loads((DOCS / "32a-mm-results.json").read_text())
    return {
        "storage_18_sessions": {
            name: {key: paired[name][key] for key in ("logical_bytes", "disk_bytes", "write_ns")}
            for name in ("json", "sqlite")
        },
        "resume_100k_extra_bytes": [
            recovery["recovery_before"]["extra_rss"],
            recovery["extra_rss"],
        ],
    }


def demo(work):
    identity = contract(11, "F", "synthetic", dict(recall=1, retrieval="counterexample"))
    root = work / "registry"
    reference = Session(work / "json", identity, evaluator=synthetic)
    live = SQLiteSession(root, "demo", identity, evaluator=synthetic)
    calls = []

    def propose(step, *_):
        calls.append(step)
        return {"choice": CHOICES[step - 1]}

    with registry.connect(root) as db:
        registry.activate(db, root, live.model, 0, "baseline")
        for choice in CHOICES:
            reference.prepare(lambda *_, choice=choice: {"choice": choice})
            reference.finish()
            equal(live.prepare(propose), True)
            if live.pending["step"] == 4:
                pending = canonical_json(live.pending)
                live = SQLiteSession(root, "demo", identity, resume=True, evaluator=synthetic)
                equal(live.prepare(propose), True)
                equal(canonical_json(live.pending), pending)
            live.finish()
        equal(calls, [1, 2, 3, 4])
        equal(live.state(), reference.state())
        checkpoint = json.loads(reference.path.read_text())
        data = checkpoint["data"]
        equal(sha256_hex(canonical_json(data)), checkpoint["digest"])
        rows = project("import", data, checkpoint["digest"], model=live.model)
        import_session(db, rows)
        for sid in (live.sid, "import/F-11"):
            equal(history_rows(db, sid, games=True), data["history"])
            diagnosis = data["history"][-1]["diagnosis"]
            method, examples = retrieve(db, sid, identity, 4, diagnosis, 1, "counterexample")
            equal(examples, json.loads(data["history"][-1]["prompt"])["examples"])
        equal(live.history[-1]["recall"], [2])
        equal(live.state()["version"], 2)
        registry.activate(db, root, live.model, 2, "promote")
        registry.activate(db, root, live.model, 1, "rollback")
    with registry.connect(root) as db:
        versions = [r[0] for r in db.execute("SELECT version FROM activations ORDER BY id")]
        equal(versions, [0, 2, 1])
        selected = registry.active(db, live.model)
        equal(selected, 1)
        strategy = json.loads(registry.resolve(db, root, live.model, selected).read_text())
        equal([strategy["adaptive_fm"][name] for name in NAMES], data["history"][0]["active"])
        equal(db.execute("PRAGMA foreign_key_check").fetchall(), [])
    return dict(
        model=live.model,
        decisions=[event["decision"] for event in data["history"]],
        retrieval=dict(method=method, step=4, example=examples[0]),
        resumed_after_response=4,
        proposal_steps=calls,
        migrated_steps=len(data["history"]),
        activation_history=versions,
        selected_strategy=strategy,
        published_costs=published_costs(),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with the published report")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        result = demo(Path(directory))
    if args.check:
        equal(result, json.loads(REPORT.read_text()))
    if args.json:
        print(json.dumps(result, indent=2))
        return
    example = result["retrieval"]["example"]
    print(
        f"1. 합성 전략 {result['model']} v0 선택 · JSON → SQLite {result['migrated_steps']}건 일치"
    )
    print(
        f"2. 4회차 반례 검색 · 같은 실패 유형({example['diagnosis']['primary']}) 중 점수가 하락한 "
        f"{example['step']}회차 {example['response']['choice']} ({example['decision']})"
    )
    print(f"3. 4회차 응답 저장 후 재개 · 제안 호출 순서 {result['proposal_steps']}")
    print("4. 배포 버전 " + " → ".join(f"v{v}" for v in result["activation_history"]))
    print("5. 기존 Mac 측정값 · 18세션 저장 시간 / 누적 논리 기록량 / 최종 파일 크기")
    costs = result["published_costs"]
    for name, row in costs["storage_18_sessions"].items():
        print(
            f"   {name}  {row['write_ns'] / 1e9:.3f}초 / "
            f"{row['logical_bytes']:,} B / {row['disk_bytes']:,} B"
        )
    before, after = costs["resume_100k_extra_bytes"]
    print(f"   SQLite 10만 건 재개 시 추가 최대 RSS {before / 2**20:.2f} → {after / 2**20:.2f} MiB")
    if args.check:
        print("공개 결과 일치")


if __name__ == "__main__":
    main()
