# GetHere · How Did It Get Here?

**A real-time Minecraft benchmark for agents that can write their own tools.**

[Project site](https://shenglin-0120.github.io/how-did-it-get-here/) · [Runtime guide](benchmark/RUNTIME.md) · [Agent adapters](benchmark/gethere/adapters/README.md) · [Task manifest](benchmark/configs/primary_v1.json) · [Device protocol](benchmark/sandbox_kit/SANDBOX_GUIDE.md)

> Complete the Minecraft advancement “Tactical Fishing”.

That is the entire task prompt. The agent has to catch a fish in a bucket. It can watch the screen, listen to the game, and send keyboard and mouse events. It can also write a program to find a fish in successive frames, track its motion, and time a click. **The agent has to build that controller itself.** The game keeps running while it thinks, writes code, and debugs.

GetHere asks how far a coding agent can get in a live 3D world using those inputs. Minecraft's own advancement system supplies the finish line. A synchronized record of the screen, inputs, and code lets researchers examine how the agent got there.

## The evaluation

| | Reference protocol |
| --- | --- |
| World | Vanilla Minecraft Java Edition 26.4.1, survival, Easy, respawn radius 0 |
| Goals | [127 tracked advancements](benchmark/data/advancement_graph_26.4.1.json) across five tabs. The primary study selects 12 as independent targets. |
| Comparison | 5 frozen starting worlds × 12 targets × 3 agent systems = **180 planned trials** |
| Budget | Up to 3 hours of wall time per trial. Intermediate advancements and deaths never reset the clock. |
| Interface | 1280 × 720 pixels, stereo audio, native F3, keyboard and mouse. The offline workspace includes Python, C/C++, and Rust. |
| Systems | Adapters for Codex, dsh, and agy. The model, CLI, and adapter together form the evaluated system. |

Each trial starts from a fresh copy of its assigned world. The runner stops on a target event or the deadline, then checks the saved advancement data. The judge and world files stay outside the agent workspace. The interface supplies no entity IDs, pathfinder, aiming routine, or recipe lookup.

**Release scope.** This repository contains the evaluation code, tests, and trial definitions. The website illustrates the project. Its demo traces and images are separate from scored results. The checkout excludes frozen world saves, game files, CLI credentials, and experiment archives.

## Try the planner

From a checkout, use Python 3.11 on Linux or macOS. These commands use local files only and need no GPU, game, or model account.

```sh
cd benchmark
python3 -B -m gethere plan --config configs/primary_v1.json
python3 -B -m gethere run --agent codex --world S01 \
  --target minecraft:story/smelt_iron --budget 3h
python3 -B -m unittest discover -s tests
```

The plan should report `count: 180`, `hours_max: 540`, and `started: 0`. The second command previews a single unscored trial. The 540 hours are the maximum combined trial time before retries, with no assumption about parallelism.

For live runs, follow the [Linux host setup and smoke test](benchmark/RUNTIME.md). The reference recorder requires NVIDIA AV1 encoding. The offline smoke adapter exercises the game and checkpoint path without calling a model. Model trials also require the matching **Eval Worlds v1** package.

## What a run records

- **Outcome and cost.** Each attempt has a verdict, wall time, token counters, and a coverage flag. Missing provider usage stays unknown. Failed service calls and retries are distinguishable from scored outcomes.
- **Game and code.** AV1 video at 30 FPS, stereo audio, actions, console outputs, observed file versions, and advancement events share a match clock. The [inspection command](benchmark/RUNTIME.md#inspect-a-run) maps a timestamp to a video frame and nearby events.
- **Continuation.** An eligible checkpoint can restore the world, player, and workspace into a fresh CLI session. Added time is reported separately from the original score.

## Work with the code

| Entry point | Purpose |
| --- | --- |
| [`benchmark/gethere/`](benchmark/gethere/) | Runner, judge, evidence, health checks, and token accounting |
| [`benchmark/gethere/adapters/`](benchmark/gethere/adapters/) | CLI integrations and the adapter contract |
| [`benchmark/native/`](benchmark/native/) · [`sandbox_kit/`](benchmark/sandbox_kit/) | Device capture, input, and the offline programming interface |
| [`benchmark/configs/`](benchmark/configs/) · [`tests/`](benchmark/tests/) | Trial definitions and offline regression tests |

The project site uses React and Vite. Run `npm ci` and `npm run dev` from the repository root for local development. `npm run build` writes the static site to `dist/`. The benchmark has no Node.js dependency for planning or testing.
