"""MM-05: exact, time-bounded retrieval from completed SQLite decisions."""

from si_session import FAILURES, METHODS, choose_method

from mas_sandbox.core.canonical import canonical_json

# Pending requests never enter steps. Keep the cutoff even for offline replay of a full DB.
PAST = """session_id=:sid AND step<:step
          AND decision IN ('accept','error','lower_score','tie','fewer_escapes','terrain_drop')"""
DISTANCE = " + ".join(f"abs({k} - :{k})" for k in FAILURES)
RANK = {
    "recent": "step DESC",
    "similar": f"{DISTANCE}, step DESC",
    "counterexample": f"""CASE WHEN primary_failure=:failure AND candidate IS NOT NULL
        AND decision NOT IN ('accept','error') THEN -1 ELSE {DISTANCE} END, step DESC""",
}


def adaptive(db, params):
    # method_stats can include later observations when checking a historical step.
    counts, rewards = {}, {}
    for method, uses, reward in db.execute(
        f"SELECT method,count(*),sum(reward_total) FROM steps WHERE {PAST} GROUP BY method",
        params,
    ):
        counts[method], rewards[method] = uses, reward
    step = params["step"]
    if sum(counts.values()) != step - 1 or (step > 4 and not all(m in counts for m in METHODS)):
        raise ValueError("Incomplete adaptive history")
    return choose_method(step, counts, rewards)


def retrieve(db, sid, identity, step, diagnosis, limit, retrieval):
    """Return the chosen method and at most three prompt-safe examples in time order."""
    if type(limit) is not int or not 0 <= limit <= 3 or type(step) is not int or step < 1:
        raise ValueError("Invalid retrieval window")
    session = db.execute(
        """SELECT identity FROM sessions WHERE id=? AND arm=? AND seed=?
           AND ? <= next_step AND ? <= step_limit""",
        (sid, identity["arm"], identity["seed"], step, step),
    ).fetchone()
    if session is None or session["identity"] != canonical_json(identity):
        raise ValueError("Session or retrieval window mismatch")
    params = dict(
        sid=sid,
        step=step,
        agents=diagnosis["agents"],
        failure=diagnosis["primary"],
        limit=limit,
        **{k: diagnosis["counts"][k] for k in FAILURES},
    )
    method = adaptive(db, params) if retrieval == "adaptive" else retrieval
    if method == "none" or limit == 0:
        return method, []
    if method not in RANK:
        raise ValueError("Unknown retrieval method")
    if (
        method != "recent"
        and db.execute(
            f"SELECT 1 FROM steps WHERE {PAST} AND agents!=:agents LIMIT 1", params
        ).fetchone()
    ):
        raise ValueError("Inconsistent development batch size")
    # Rank compact fields first. Fetch only the chosen action for a valid candidate.
    rows = db.execute(
        f"""SELECT step,decision,candidate IS NOT NULL AS valid,agents,primary_failure,
                   unseen,seen_exhausted,lost_agents,empty,collided
            FROM steps WHERE {PAST} AND agents=:agents
            ORDER BY {RANK[method]} LIMIT :limit""",
        params,
    ).fetchall()
    examples = []
    for row in sorted(rows, key=lambda r: r["step"]):
        response = None
        if row["valid"]:
            choice = db.execute(
                """SELECT json_extract(payload,'$.response.choice') FROM step_details
                   WHERE session_id=? AND step=?""",
                (sid, row["step"]),
            ).fetchone()
            if choice is None or not isinstance(choice[0], str):
                raise ValueError("Missing recorded choice")
            response = {"choice": choice[0]}
        examples.append(
            dict(
                step=row["step"],
                decision=row["decision"],
                response=response,
                diagnosis=dict(
                    agents=row["agents"],
                    primary=row["primary_failure"] or None,
                    counts={k: row[k] for k in FAILURES},
                ),
            )
        )
    return method, examples
