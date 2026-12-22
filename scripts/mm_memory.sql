BEGIN IMMEDIATE;
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    arm TEXT NOT NULL,
    seed INTEGER NOT NULL,
    model TEXT NOT NULL,
    version INTEGER NOT NULL,
    identity TEXT NOT NULL,
    settings_hash TEXT NOT NULL,
    panel TEXT NOT NULL,
    checkpoint TEXT NOT NULL,
    active TEXT NOT NULL,
    next_step INTEGER NOT NULL CHECK(next_step > 0),
    step_limit INTEGER NOT NULL CHECK(next_step <= step_limit + 1),
    rng_seed TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('running','complete')),
    UNIQUE(run_id,arm,seed),
    UNIQUE(id,model),
    FOREIGN KEY(model,version) REFERENCES versions(model,version)
) STRICT;

CREATE TABLE steps (
    session_id TEXT NOT NULL,
    step INTEGER NOT NULL CHECK(step > 0),
    model TEXT NOT NULL,
    version_before INTEGER NOT NULL,
    version INTEGER NOT NULL,
    parent TEXT NOT NULL,
    candidate TEXT,
    active TEXT NOT NULL,
    agents INTEGER NOT NULL CHECK(agents > 0),
    unseen INTEGER NOT NULL,
    seen_exhausted INTEGER NOT NULL,
    lost_agents INTEGER NOT NULL,
    empty INTEGER NOT NULL,
    collided INTEGER NOT NULL,
    primary_failure TEXT NOT NULL,
    method TEXT NOT NULL,
    decision TEXT NOT NULL,
    reward_total INTEGER NOT NULL,
    inputs INTEGER,
    outputs INTEGER,
    elapsed_ms INTEGER,
    PRIMARY KEY(session_id,step),
    FOREIGN KEY(session_id,model) REFERENCES sessions(id,model),
    FOREIGN KEY(model,version_before) REFERENCES versions(model,version),
    FOREIGN KEY(model,version) REFERENCES versions(model,version)
) STRICT;
CREATE INDEX by_failure ON steps(session_id,primary_failure,decision,step DESC);

-- Only finalized decisions enter steps. Prompts and responses stay off the search path.
CREATE TABLE step_details (
    session_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(session_id,step),
    FOREIGN KEY(session_id,step) REFERENCES steps
) STRICT;

CREATE TABLE recalls (
    session_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 2),
    prior_step INTEGER NOT NULL CHECK(prior_step < step),
    PRIMARY KEY(session_id,step,position),
    UNIQUE(session_id,step,prior_step),
    FOREIGN KEY(session_id,step) REFERENCES steps,
    FOREIGN KEY(session_id,prior_step) REFERENCES steps
) STRICT;

CREATE TABLE games (
    session_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('train','parent','candidate')),
    position INTEGER NOT NULL CHECK(position >= 0),
    suffix TEXT NOT NULL,
    seed INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(session_id,step,role,position),
    UNIQUE(session_id,step,role,suffix,seed),
    FOREIGN KEY(session_id,step) REFERENCES steps
) STRICT;

CREATE TABLE method_stats (
    session_id TEXT NOT NULL REFERENCES sessions,
    method TEXT NOT NULL,
    uses INTEGER NOT NULL CHECK(uses > 0),
    reward_total INTEGER NOT NULL,
    PRIMARY KEY(session_id,method)
) STRICT;

CREATE TABLE seen (
    session_id TEXT NOT NULL REFERENCES sessions,
    genes TEXT NOT NULL,
    PRIMARY KEY(session_id,genes)
) STRICT;
PRAGMA user_version=2;
COMMIT;
