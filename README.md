# GetHere · How Did It Get Here?

**Can an agent complete a Minecraft advancement before time runs out?**

[Project site](https://shenglin-0120.github.io/how-did-it-get-here/) · [Runtime guide](benchmark/RUNTIME.md) · [Agent adapters](benchmark/gethere/adapters/README.md) · [Task manifest](benchmark/configs/primary_v1.json) · [Device protocol](benchmark/sandbox_kit/SANDBOX_GUIDE.md)

> Complete the Minecraft advancement “Tactical Fishing”.

That is the entire task prompt for one GetHere trial. The agent starts in a fresh survival world. It decides where to go, what to gather, and how to catch a fish in a bucket. The game keeps running while the agent observes, plans, and acts.

GetHere uses Minecraft’s built-in advancements as independently testable goals. Acquiring an iron ingot can be the goal of one trial and a step along the way in another. Starting different trials in the same world lets researchers study how the final goal shapes an agent’s early decisions.

## The evaluation

| | Reference protocol |
| --- | --- |
| World | Vanilla Minecraft Java Edition 26.4.1, survival, Easy, respawn radius 0 |
| Goals | [127 tracked advancements](benchmark/data/advancement_graph_26.4.1.json) across five tabs. The primary study selects 12 as independent targets. |
| Comparison | 5 frozen starting worlds × 12 targets × 3 agent systems = **180 planned trials** |
| Budget | Up to 3 hours of wall time per trial. Intermediate advancements and deaths never reset the clock. |
| Interface | 1280 × 720 pixels, stereo audio, native F3, keyboard and mouse. |
| Systems | Adapters for Codex, dsh, and agy. The model, CLI, and adapter together form the evaluated system. |

Each trial starts from a fresh copy of its assigned world. The runner stops on a target event or the deadline, then checks the saved advancement data. The judge and world files stay outside the agent workspace. The interface supplies no entity IDs, pathfinder, aiming routine, or recipe lookup.

The offline workspace includes a Python interpreter and C, C++, and Rust toolchains. Agents choose whether to use them. Writing a program is optional and earns no additional credit.

## What can I run from a fresh clone?

| Goal | What you need |
| --- | --- |
| Preview the study or run offline tests | Python 3.11 on Linux or macOS. Some tests depend on Linux or FFmpeg. |
| Launch Minecraft and check the sandbox, recording, and checkpoints without a model | [Set up a Linux GPU host](benchmark/RUNTIME.md#prepare-a-linux-host) and generate the DEV42 development world locally with seed 42. |
| Run a real agent, including a single unscored trial | The configured host, an [agent adapter](benchmark/gethere/adapters/README.md) with model access, and the complete [Eval Worlds v1 package](benchmark/RUNTIME.md#configure-model-trials). |

The repository does not include the frozen world package. The model runner verifies all five starting saves, even for a single trial. Generating a world from a numeric seed alone cannot satisfy that check. DEV42 is reserved for engineering tests.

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

## What a run records

- **Outcome and cost.** Each attempt has a verdict, wall time, token counters, and a coverage flag. Missing provider usage stays unknown. Failed service calls and retries are distinguishable from scored outcomes.
- **Game and code.** AV1 video at 30 FPS, stereo audio, actions, console outputs, observed file versions, and advancement events share a match clock. The [inspection command](benchmark/RUNTIME.md#inspect-a-run) maps a timestamp to a video frame and nearby events.
- **Continuation.** An eligible checkpoint can restore the world, player, and workspace into a fresh CLI session. Added time is reported separately from the original score.

The website’s demo traces and images are illustrative and separate from scored results.

## Work with the code

| Entry point | Purpose |
| --- | --- |
| [`benchmark/gethere/`](benchmark/gethere/) | Runner, judge, evidence, health checks, and token accounting |
| [`benchmark/gethere/adapters/`](benchmark/gethere/adapters/) | CLI integrations and the adapter contract |
| [`benchmark/native/`](benchmark/native/) · [`sandbox_kit/`](benchmark/sandbox_kit/) | Device capture, input, and the offline programming interface |
| [`benchmark/configs/`](benchmark/configs/) · [`tests/`](benchmark/tests/) | Trial definitions and offline regression tests |

The project site uses React and Vite. Run `npm ci` and `npm run dev` from the repository root for local development. `npm run build` writes the static site to `dist/`. The benchmark has no Node.js dependency for planning or testing.
