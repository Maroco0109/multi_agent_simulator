from mas_sandbox.rl.qlearning import episode
from mas_sandbox.rl.transfer import TINY, Probe, layout, layouts
from mas_sandbox.scenarios.config import load_scenario_config


def test_transfer_layouts_are_distinct_and_match_training_map():
    config = load_scenario_config(TINY)
    maps = [layout(config, *cells) for _, *cells in layouts()]
    assert maps[0].parsed_map == config.parsed_map
    assert len({m.map_sha256 for m in maps}) == len(maps) == 30


def test_probe_uses_legal_exit_and_leaves_table_frozen():
    config = layout(load_scenario_config(TINY), 0, 1, 12)
    table = {"0,0,30,0": {"MOVE:E": 1.0}, "1,0,29,0": {"MOVE:W": 1.0}}
    forced = Probe(version=1, table=table, force_exit=True)
    normal = Probe(version=1, table=table)
    assert episode(config, forced, 3000)["ticks"] == 2
    assert episode(config, normal, 3000)["ticks"] > 2
    assert forced.arrived and normal.arrived and not forced.visited_old
    assert forced.change == (2, "on_exit", "MOVE:W", "EXTRACT")
    assert normal.change is None
    assert len(table) == 2
