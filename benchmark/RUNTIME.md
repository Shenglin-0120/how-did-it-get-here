# Running GetHere

Run the commands below from `benchmark/`. Use a short, absolute path outside the checkout for the working data. Docker is the default backend and stores data in `/var/lib/gethere`. [Linux Native](#linux-native) uses a separate directory. The examples use `$DATA` so that one host can keep several installations separate.

## Preview a study

Python 3.11 on macOS or Linux is sufficient for planning. No game, credentials, or containers are required.

```sh
python3 -B -m gethere plan --config configs/primary_v2.json
python3 -B -m gethere batch --config configs/primary_v2.json --jobs 4
python3 -B -m gethere --backend native batch --config configs/primary_v2.json --workers qwen4_cc
python3 -B -m gethere batch --config configs/acceptance_s01_iron.json --agents codex ds1214_cc agy qwen4_cc --jobs 4
python3 -B -m unittest discover -s tests
```

| Configuration | Scope |
| --- | --- |
| [`primary_v2.json`](configs/primary_v2.json) | Four model-bound queues × 12 independent goals × S01–S05. Each trial has 10,800 seconds. |
| [`primary_v1.json`](configs/primary_v1.json) | Original three-system plan with dsh. Retain for its own ledgers and continuations. |
| [`acceptance_s01_iron.json`](configs/acceptance_s01_iron.json) | Unscored 15-minute check on S01 for each selected adapter. S01 has also been used for engineering tests. |
| [`candidate.json`](configs/candidate.json) | Default unscored example with a shared queue. |

`plan --out FILE` exports the selected trials. The recording estimate assumes one full budget per trial, excluding retries and other artifacts. Only frozen primary manifests produce scored trials. Their exact bytes determine `primary_sha256`. Record the slot assignment, models, CLI versions and host settings alongside this identifier.

`run`, `batch` and `resume` preview unless you add `--execute`. **`smoke` and `preflight` launch real game processes immediately.** The offline test suite uses synthetic fixtures. Linux enables the inotify test. FFmpeg with libx264 and libopus enables the recording test.

## Prepare a Linux host

Use a dedicated Linux x86-64 host with Python 3.11+, cgroup v2, Docker, NVIDIA container support, `nvidia-smi`, and host FFmpeg and ffprobe. The recorder needs `libopus` and either `av1_nvenc` or `libx264`. The operator runs the live commands as root to manage container mounts, process observation and private run directories. Use trusted source code, settings, plugins and world verification scripts.

Build the images from the benchmark directory. Docker uses the source allowlist in [`.dockerignore`](.dockerignore).

```sh
docker build -f docker/Dockerfile.world -t gethere-world:latest .
docker build -f docker/Dockerfile.agent -t gethere-agent:latest .
docker build --network=none -f docker/Dockerfile.runtime -t gethere-world:runtime-v1 .
```

Use your authorized Minecraft installation. Review the [Minecraft EULA](https://www.minecraft.net/eula) before preparing the game. Only proceed if you accept it. The world preparation and dedicated server scripts write `eula=true`. The cache helper retrieves the official Linux game files and runtime. Keep this data outside Git.

```sh
DATA=/var/lib/gethere
sudo install -d -m 0700 "$DATA"
sudo python3 -B -m gethere.mc_downloader --version 26.4.1 --cache-dir "$DATA/mc_cache"
```

### Check the game without a model

```sh
sudo python3 -B -m gethere --base "$DATA" smoke --budget 10s --with-resume
sudo python3 -B -m gethere --base "$DATA" preflight --jobs 1
```

Both commands use disposable copies of DEV42. The runner generates this development template on first use. The smoke adapter writes and executes a small counter program, reads a screenshot and restores a checkpoint. Expect two unscored timeouts with counter values 1 and 2. Preflight exercises motion, input, audio, recording and sandbox isolation. The live runner repeats preflight with the requested parallelism before model trials.

The default CPU layout takes groups of four from the allowed logical CPUs, assigning three to each world and one to its sandbox. It reserves one to four additional CPUs for the controller and encoders. One default slot needs at least five logical CPUs, three need thirteen, and the runner supports up to five slots.

To override the layout, add a top-level `cpu` object to the same local settings JSON as your adapters. Use distinct logical IDs available to the operator. This example defines one slot.

```json
{
  "cpu": {
    "control": [0, 1],
    "slots": [{"world": [2, 3, 4], "agent": [5]}]
  }
}
```

Use the same data directory and layout for concurrent processes sharing a host. Slot locks live in that directory. Pass `--settings FILE` before the subcommand, including for preflight. Each run records the actual CPU assignment in `driver/protocol.json`.

## Linux Native

Use `--backend native` on a **dedicated, disposable Linux x86-64 instance** without Docker. One instance lock covers DEV42 preflight and the whole queue, even across different data directories. Use `--workers` with a single system for a primary batch. Each system has 60 trials. Assign distinct queues to distinct machines to avoid duplicate scores. Independent hosts do not share a ledger.

The Native backend uses the same scoring rules as Docker. Run an unscored model check on each new deployment first. The following commands preview a check and a primary queue.

```sh
python3 -B -m gethere --backend native batch --config configs/acceptance_s01_iron.json --agents ds1214_cc
python3 -B -m gethere --backend native batch --config configs/primary_v2.json --workers ds1214_cc
```

The game, trusted online CLI and offline commands use distinct non-root UIDs. Offline commands run in a disposable chroot with seccomp, no new privileges, per-process limits, read-only frame and audio files, and a preconnected input channel. The CLI shares the host network. This setup lacks per-trial PID and network namespaces and aggregate cgroup limits. Keep other workloads and unrelated secrets off the instance.

Use a prepared Ubuntu image with these dependencies.

- Root access with chroot, UID/GID changes, CPU affinity, seccomp (`libseccomp.so.2`) and pidfd signalling. Allow at least five logical CPUs for the default layout.
- Java 25, an authorized Minecraft cache as described above, Xvfb, xauth, xdpyinfo, PulseAudio, pactl, NVIDIA graphics, `nvidia-smi`, FFmpeg with `libopus` and either `av1_nvenc` or `libx264`, and ffprobe. Build the capture, audio and input binaries with `make -C native`.
- Python 3.11+ in `/opt/python`, `/opt/venv` with the sandbox libraries, GCC/G++, binutils, stable Rust under `/opt/toolchain/rustup`, and the offline Cargo vendor tree in `/opt/toolchain/vendor`. Keep these trees free of credentials. The sandbox copies them for each run.
- A root-owned data directory, mode `0711`, with `mc_cache` pointing to the readable game cache. The world UID needs access to the checkout, Java and cache. Keep the controller's configuration and original login files private.

From `benchmark/` in the prepared image's root shell, load its environment first. For an existing cache at `/mc_cache`, the following sets up the separate data directory once. The check and preview start no game or model.

```sh
DATA=/var/lib/gethere-native
install -d -m 0711 "$DATA"
ln -s /mc_cache "$DATA/mc_cache"
python3 -B -m gethere --backend native check
python3 -B -m gethere --backend native run --agent codex --seed 1234 \
  --target minecraft:story/smelt_iron --budget 15m
```

For live verification, `python3 -B -m gethere --backend native smoke --with-resume` starts two sequential DEV42 segments without a model. Then run `python3 -B -m gethere --backend native preflight` to check active motion, recording and compilation. Static checks alone cannot verify graphics, encoding, sandbox permissions or service availability.

**Headless NVIDIA graphics.** If Vulkan fails to enumerate surface present modes under Xvfb, install [VirtualGL](https://github.com/VirtualGL/virtualgl/releases/tag/3.1.5) on the Linux host and make `vglrun` and its libraries available to the world UID. Set `export GETHERE_NATIVE_GRAPHICS=virtualgl` before the checks and keep it set for subsequent runs. This selects vanilla OpenGL and routes only the game client through VirtualGL's EGL backend. It works on the run's copy of the client options, including during resume. Unset the variable to restore the normal client launch.

Read `slots[0].renderer` in the native preflight report to confirm the graphics backend, driver and device selected by Minecraft. Software rendering or missing device evidence invalidates the check. The `render_mode` field selects performance thresholds. Hardware video encoding alone cannot verify GPU rendering.

To contact a model, configure [Native CLI access](gethere/adapters/README.md#linux-native), pass `--settings FILE` before `run`, and append `--execute`. A live trial repeats DEV42 preflight and checks its own sandbox before releasing the clock. Either `--seed` or an installed frozen `--world` is supported. To extend the run, use `--backend native` with the [fresh continuation command](#extend-a-trial). Evidence and checkpoint verification use the same commands as Docker.

## Run on your own seed

Set up the [adapter](gethere/adapters/README.md) you want to use, including its trusted CLI container and login mount. Keep credentials and the local settings file outside the checkout. The first command previews the trial. The second runs the game and contacts the selected model.

```sh
DATA=/var/lib/gethere
SETTINGS=/etc/gethere/settings.json
python3 -B -m gethere run --agent codex --seed 1234 \
  --target minecraft:story/smelt_iron --budget 3h
sudo python3 -B -m gethere --base "$DATA" --settings "$SETTINGS" \
  run --agent codex --seed 1234 --target minecraft:story/smelt_iron --budget 3h --execute
```

- Choose `--seed` (signed 64-bit decimal, including zero and negatives) or `--world` (a frozen ID). Local seeds need only the adapter and game cache. Skip the full-study `check` for this route.
- For several local worlds, replace `--seed 1234` with `--seeds seeds.json --parallel 3`. Supply a nonempty JSON array of distinct seeds such as `[0, -42, 1234]`. This unscored Docker queue starts at slot 1 and runs each seed once without automatic retries.
- Before the trial clock starts, the runner tests performance on DEV42 and prepares the requested survival world. It uses Easy difficulty, respawn radius 0, and a fresh player. The agent receives the same one-sentence advancement prompt on both routes.
- Console commands can use the remaining trial time. The agent can request a shorter `timeout_s`. A stalled command can consume the rest of the trial. The console returns the first 24,000 bytes of combined output and drains the rest while the command runs.
- The host caches the unplayed save under `$DATA/seeds/custom/<seed>/`. Even `--seed 42` is separate from DEV42. The runner verifies the template before reuse and plays on a copy. If the cached files change, move the affected directory aside before regenerating it.
- The result records a world ID such as `seed:1234` and a starting world digest. Read `phase` and `wall_ms` from `status.json`. Local trials have `group=acceptance` and `included=false`. A [continuation](#extend-a-trial) restores the saved attempt directly.

## Frozen worlds

Use the separate **GetHere Eval Worlds v1** package for `run --world S01` through `S05` and for batches. The repository contains the expected manifest digest and trial definitions only. With the trusted package, put its release metadata, validator and supporting files in `release/`, then extract its saved templates under `frozen/`.

```text
$DATA/
  mc_cache/versions/26.4.1/launch_meta.json
  seeds/seed_42_easy/level.dat
  eval_worlds_v1/
    release/                 freeze.json, verify.py, derive.py, and supporting files
    frozen/templates/        S01/ through S05/
```

The runner checks the release and saved files before play. Generating new worlds with the same numeric seeds can produce different save bytes. Each measured attempt starts from a copy. Native world simulation can still diverge between runs.

Configure the four [reference systems](gethere/adapters/README.md) for a full Docker batch. The following commands check the full setup and preview a batch.

```sh
SETTINGS=/etc/gethere/settings.json
sudo python3 -B -m gethere --base "$DATA" --settings "$SETTINGS" check
python3 -B -m gethere --base "$DATA" --settings "$SETTINGS" \
  batch --config configs/primary_v2.json --jobs 4 --retries 2
```

`check` validates the templates and the configured CLI installations. The v2 batch also checks each selected model ID against its manifest before starting. It makes no model request and cannot confirm login validity. To run the batch, use operator privileges and append `--execute`. Begin with the unscored acceptance configuration if you need to verify live access. A single `run` is always unscored.

### Scheduling and outcomes

- The clock starts at playable release. CLI startup, inference, code execution, recovery and deaths consume the same wall budget. The runner sends one advancement title in a fixed sentence. Each CLI retains its own system behavior and device instructions.
- The primary batch normally assigns one slot per adapter. `--workers` on `plan` or `batch` selects the named adapters and assigns one slot per argument, up to five. Repeated names share a queue in manifest order. On Docker, `--workers codex codex ds1214_cc` covers 120 distinct trials across three slots. A free slot immediately takes the next trial for its adapter.
- `--start-before` takes an ISO 8601 timestamp with UTC offset and limits new starts, including retries. Active trials keep their deadlines.
- Use `--continue-batch BATCH_DIRECTORY_NAME` with the latest closed primary batch, keeping the backend, manifest, slot order and retry limit. Scored trials stay closed. Every start increments the attempt number. Only retryable failures consume that trial's retry allowance. A cancellation can be rescheduled even with zero retries. Older plans without separate error counts retain their previously consumed attempts.
- Inspect `summary.json` for `halted`, `suspended`, `reviews` and unstarted work. Preserve `plan.json` and `attempts.jsonl` with each batch.

The final `status` is `SUCCESS`, `TIMEOUT`, `AGENT_FAILED`, `INVALID` or `CANCELLED`. Use `phase` for the detailed verdict, `reason` for the diagnostic and `retryable` for the automatic retry policy.

| Phase | Treatment |
| --- | --- |
| `SUCCESS` | The save confirms the target within budget. |
| `TIMEOUT` / `AGENT_FAILED` | Counted failures in a primary trial. The latter indicates an early normal exit after console use. |
| `INVALID_SERVICE` / `INVALID_CLI` | Excluded. Explicit authentication or configuration failures suspend that adapter immediately. Transient failures allow up to two retries from the original world. Three consecutive retryable failures suspend the adapter. |
| `REVIEW_REQUIRED` | Early normal exit with zero console calls and no confirmed failure. Review the attempt before proceeding. |
| `INVALID_ENV` / `INVALID_PROTOCOL` / `CANCELLED` | Excluded. Inspect the batch and host logs before rescheduling. |

A Messages response with `stop_reason=max_tokens` still counts toward usage. The CLI can continue within the remaining time. If a ready CLI exits abnormally after hitting its limit, the runner records `cli_stop_reason` and marks the attempt `INVALID_CLI`. An upstream HTTP 502 or incomplete stream during play triggers `INVALID_SERVICE`. The runner never sends a follow-up prompt to restart a turn.

## Inspect a run

Set `RUN` to a settled attempt directory under `$DATA/runs/`. Choose a cumulative timestamp inside that attempt.

```sh
sudo python3 -B -m gethere verify "$RUN"
sudo python3 -B -m gethere usage "$RUN"
sudo python3 -B -m gethere inspect "$RUN" --at-ms 5000
```

| Evidence | Interpretation |
| --- | --- |
| `status.json` | Phase, verdict, wall time, usage coverage and eligibility. Select `included=true` for scored results. Account for retries separately when reporting cost. |
| `driver/protocol.json` and `driver/adapter.json` | Task prompt, model, timing, code and executable identifiers, host and preflight information where available. |
| `driver/timeline.jsonl` | Merged console, input, advancement, health and file events on the cumulative match clock. |
| `driver/observations/` and `driver/objects/` | Commands, text and screenshots returned by the console, plus observed file versions indexed by digest. |
| `world_state/telemetry/judge_summary.json` | Provisional events and saved advancement evidence. Graph annotations are for analysis only. |
| `recording/` | Five-minute MKV segments, frame and audio maps, segment hashes and recording health. |
| `checkpoint/` | Restorable state for eligible, settled attempts. |

`inspect` returns a video path, seek offset and nearby events. The host uses `CLOCK_MONOTONIC_RAW` and an explicit UTC anchor. Before play, the runner encodes a test frame. It prefers AV1 NVENC at CQ 36 and falls back to CPU H.264 (veryfast, two threads, 1.8 Mbps target) if unavailable. The verified profile stays fixed through the trial. Both profiles record 1280 × 720 at 30 FPS with 48 kHz stereo Opus. Capture rate, image changes and game render FPS are distinct. Allow 300,000 bytes per second per stream for recording, a 4 GiB reserve, and extra space for saves, screenshots and traces.

Check `recording_complete` and `analysis_eligible` before comparing traces. File monitoring covers the sandbox workspace and selected temporary files. Short-lived processes or rapidly overwritten files may escape observation. Review archived commands, images, generated code and logs before sharing them.

### Token coverage

`tokens.total_tokens` adds input including reported cache activity and output including reported reasoning once. Missing fields remain `null`. `calls` counts console operations. Provider request counts can differ. Counts depend on the model tokenizer, image encoding and caching policy.

The `usage` command recomputes totals from the recorded adapter stream. `reconciled` means samples agree with the final summary. `observed` means samples are available without a final cross-check. `summary_only`, `partial`, `missing` and `mismatch` flag other coverage conditions. Hidden retries and unfinished requests can escape observation even with zero known gaps. Check coverage separately from trace eligibility.

See [optional research tools](research/README.md) for human timing data and controlled proxy delays.

### Extend a trial

```sh
sudo python3 -B -m gethere --base "$DATA" --settings "$SETTINGS" \
  resume --from "$RUN" --additional-budget 2h
```

This previews a continuation. A valid settled checkpoint restores the world, player, client options and workspace into a fresh session with the same model and adapter. A three-hour timeout extended by two hours has a five-hour cumulative limit. The parent score stays unchanged. The runtime does not preserve native CLI memory, temporary files, or arbitrary mid-run crash state.
