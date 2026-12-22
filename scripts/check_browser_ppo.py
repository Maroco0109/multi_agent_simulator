"""Compare optional browser PPO argmax inference with the frozen Torch actor."""

import json
import subprocess
from pathlib import Path

import ppo
import torch
from ci_demo import simulate
from export_browser_ppo import main as export_weights

from mas_sandbox.rl.benchmark_data import scenario_config
from mas_sandbox.rl.environment import ACTIONS, RaceEnv, action_mask
from mas_sandbox.rl.hybrid import Mode, ReturnRule
from mas_sandbox.rl.ppo_memory import Memory

export_weights()
weights = json.loads(Path("runs/browser-ppo/weights.json").read_text())
net = ppo.model(memory="visits")
net.load_state_dict({k: torch.tensor(v) for k, v in weights["weights"].items()})
cases = []
for scenario in ["loop", "fork"]:
    for hybrid in [False, True]:
        env = RaceEnv(scenario_config(scenario))
        views = env.reset(42)
        mem = {k: Memory("visits") for k in views}
        rules = {k: ReturnRule(Mode.CONDITIONAL) for k in views}
        frames = []
        initial = simulate(42, scenario)
        world = {k: initial[k] for k in ["seed", "grid", "items"]}
        points = [(v[0], v[1]) for v in world["items"]]
        while views:
            frame = {
                "agents": [
                    [a.position.x, a.position.y, a.energy, a.inventory, a.status.name]
                    for a in env.state.agents
                ],
                "remaining": [i for i, p in enumerate(points) if p in env.state.resources],
            }
            decisions = []
            actions = {}
            for i, a in enumerate(env.state.agents):
                if a.agent_id not in views:
                    continue
                obs = views[a.agent_id]
                f = ppo.encode(obs) + mem[a.agent_id].features(obs)
                logits = net(torch.tensor(f)).detach().tolist()[:7]
                mask = action_mask(obs)
                idx = max((j for j in range(7) if mask[j]), key=lambda j: logits[j])
                action = ACTIONS[idx]
                if hybrid:
                    action, _ = rules[a.agent_id].decide(obs, action)
                actions[a.agent_id] = action
                decisions.append([i, f, logits, ACTIONS.index(action)])
            frames.append([frame, decisions])
            views, *_ = env.step(actions)
        cases.append([world, hybrid, frames])
subprocess.run(
    [
        "node",
        "-e",
        r"""
const fs=require('fs'),assert=require('node:assert/strict');
globalThis.PPO_WEIGHTS=JSON.parse(fs.readFileSync('runs/browser-ppo/weights.json'));
require(process.cwd()+'/docs/demo/ppo.js');
let count=0,max=0;
for(const [world,hybrid,frames] of JSON.parse(fs.readFileSync(0,'utf8'))){
 const policies=[0,1,2].map(()=>makePPO(hybrid));
 frames.forEach(([frame,decisions],tick)=>{
  for(const [i,features,logits,action] of decisions){
   const result=policies[i](world,frame,i,tick);
   assert.deepEqual(policies[i].last.features,features);
   for(let j=0;j<7;j++)max=Math.max(max,Math.abs(logits[j]-policies[i].last.logits[j]));
   assert.equal(['UP','RIGHT','DOWN','LEFT','COLLECT','WAIT','EXTRACT'].indexOf(result.action),action);
   count++;
  }
 });
}
assert(max<1e-5);
console.log('PPO argmax parity:',count,'decisions; maximum logit error',max);
""",
    ],
    input=json.dumps(cases),
    text=True,
    check=True,
)
