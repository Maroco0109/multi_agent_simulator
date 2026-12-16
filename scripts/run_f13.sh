#!/bin/sh
# Run from repository root. Each invocation creates a separate output directory.
set -eu
mkdir -p runs
root=$(mktemp -d runs/f13-XXXXXX)
echo "$root"
for map in base open maze bottleneck rooms; do
    scenario=resource_race
    if [ "$map" != base ]; then scenario="resource_race_$map"; fi
    start=1000
    if [ "$map" = rooms ]; then start=3000; fi
    cfg="$root/$map.toml"
    sed -e "s/^scenario = .*/scenario = \"$scenario\"/" -e "s/start = 1000/start = $start/" \
        configs/experiments/e02_e03.toml > "$cfg"
    uv run --frozen python -m mas_sandbox experiment --config "$cfg" --out "$root/$map"
    uv run --frozen python scripts/e01b_metrics.py "$root/$map"/exp_* > "$root/$map.json"
done
