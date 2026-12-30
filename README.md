# GetHere · How Did It Get Here?

**Can an agent complete a Minecraft advancement before time runs out?**

[Project site](https://shenglin-0120.github.io/how-did-it-get-here/) · [Runtime guide](benchmark/RUNTIME.md) · [Agent adapters](benchmark/gethere/adapters/README.md) · [Task manifest](benchmark/configs/primary_v2.json) · [Device protocol](benchmark/sandbox_kit/SANDBOX_GUIDE.md)

> Complete the Minecraft advancement “Tactical Fishing”.

That is the entire task prompt for one GetHere trial. The agent starts in a fresh survival world. It decides where to go, what to gather, and how to catch a fish in a bucket. The game keeps running while the agent observes, plans, and acts.

GetHere uses Minecraft’s built-in advancements as independently testable goals. Acquiring an iron ingot can be the goal of one trial and a step along the way in another. Starting different trials in the same world lets researchers study how the final goal shapes an agent’s early decisions.

## Real-time gameplay on consumer hardware

A **MacBook Air M3 with 16 GB of memory** ran both the Minecraft server and client locally without a discrete GPU. During a 20-second movement test at 1280 × 720, the client averaged **76.34 FPS** while Apple’s VideoToolbox recorded H.264 video at **57.65 FPS**.

This preliminary Apple Silicon test used scripted inputs and measured gameplay and recording only. It excluded model inference. On macOS, you can [preview trials and run offline tests](#try-the-planner). Full agent trials currently require a [Linux host with an NVIDIA GPU](benchmark/RUNTIME.md#prepare-a-linux-host).

## The evaluation

| | Reference protocol |
| --- | --- |
| World | Vanilla Minecraft Java Edition 26.4.1, survival, Easy, respawn radius 0 |
| Goals | [127 tracked advancements](benchmark/data/advancement_graph_26.4.1.json) across five tabs. The primary study selects 12 as independent targets. |
| Comparison | 5 frozen starting worlds × 12 targets × 4 agent systems = **240 planned trials** |
| Budget | Up to 3 hours of wall time per trial. Intermediate advancements and deaths never reset the clock. |
| Interface | 1280 × 720 pixels, stereo audio, native F3, keyboard and mouse. |
| Systems | GPT-6.3 Astra with Codex, Gemini 4 Neon with Antigravity CLI, and DeepSeek V4.1 Flash 1214 and Qwen4-35B-A3B with Claude Code. |

Each trial starts from a fresh copy of its assigned world. The runner stops on a target event or the deadline, then checks the saved advancement data. The judge and world files stay outside the agent workspace. The interface supplies no entity IDs, pathfinder, aiming routine, or recipe lookup.

The offline workspace includes a Python interpreter and C, C++, and Rust toolchains. Agents choose whether to use them. Writing a program is optional and earns no additional credit.

## What can I run from a fresh clone?

| Goal | What you need |
| --- | --- |
| Preview the study or run offline tests | Python 3.11 on Linux or macOS. Some tests depend on Linux or FFmpeg. |
| Test Minecraft, the sandbox, recording, and checkpoints without a model | [Prepare a Linux GPU host](benchmark/RUNTIME.md#prepare-a-linux-host). The runner creates the DEV42 test world on first use. |
| Run an agent on your own seed | The configured host and [one adapter with model access](benchmark/gethere/adapters/README.md). The runner generates the world locally. |
| Reproduce the reference study | The separate [Eval Worlds v1 package](benchmark/RUNTIME.md#frozen-worlds) with the five original saves. |

Docker is the default for evaluation. The [Linux Native backend](benchmark/RUNTIME.md#linux-native) runs one trial at a time on a dedicated GPU instance without Docker. Both backends use the same scheduler, judge, clock and evidence format.

The study compares complete systems. The two Claude Code profiles require independently provisioned Messages endpoints. Check [gateway compatibility](benchmark/gethere/adapters/README.md#claude-code) before live trials.

## Try the planner

From a checkout, use Python 3.11 on Linux or macOS. These commands use local files only and need no GPU, game, or model account.

```sh
cd benchmark
python3 -B -m gethere plan --config configs/primary_v2.json
python3 -B -m gethere run --agent codex --seed 1234 \
  --target minecraft:story/smelt_iron --budget 3h
python3 -B -m unittest discover -s tests
```

The plan should report `count: 240`, `hours_max: 720`, and `started: 0`. The second command previews a single trial without generating a world or contacting a model.

## Run an agent on your own seed

After [host and adapter setup](benchmark/RUNTIME.md#run-on-your-own-seed), run this from `benchmark/`. Replace `1234` with any signed 64-bit integer.

```sh
sudo python3 -B -m gethere --settings /etc/gethere/settings.json \
  run --agent codex --seed 1234 --target minecraft:story/smelt_iron --budget 3h --execute
```

The runner creates a starting save once and uses a fresh copy for each attempt. Local trials receive a verdict, timings, recordings, and token reports. They stay separate from the primary study. The frozen saves are only needed for `--world S01` through `S05` and the reference batches.

## What a run records

- **Outcome and cost.** Each attempt has a verdict, wall time, token counters, and a coverage flag. Missing provider usage stays unknown. Failed service calls and retries are distinguishable from scored outcomes.
- **Game and code.** 30 FPS video (AV1 NVENC or software H.264), stereo audio, actions, console outputs, observed file versions, and advancement events share a match clock. The [inspection command](benchmark/RUNTIME.md#inspect-a-run) maps a timestamp to a video frame and nearby events.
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
