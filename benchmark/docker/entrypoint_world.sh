#!/usr/bin/env bash
set -euo pipefail

# Trusted gethere-world container entrypoint:
#   1. Starts isolated headless Xvfb (1280x720x24) with DMZ-White 24px cursor theme
#   2. Starts headless PulseAudio stereo null-sink (48kHz front-left,front-right)
#   3. Writes 100% vanilla options.txt (directionalAudio:true, showSubtitles:false, music:0)
#   4. Launches 100% vanilla Minecraft in either:
#        - SERVER_MODE=singleplayer (default, native ESC pause + lower RAM/CPU):
#            Vanilla client.jar --quickPlaySingleplayer <world>
#            -> Native ESC pauses mobs/daylight/hunger/ticks cleanly;
#               DifficultyLocked=1b in level.dat + judge_d real-time LAN/cheat detection!
#        - SERVER_MODE=dedicated (optional pure real-time, no ESC pause):
#            Localhost vanilla server.jar (127.0.0.1:25565, ops=[], op-level=0, fixed difficulty)
#            + vanilla client.jar --quickPlayMultiplayer 127.0.0.1:25565
#   5. Launches capture_d (XShm+XFixes -> fb.shm), audio_d (PA -> audio.shm),
#      input_d (XTest <- input.sock), and host-only judge_d (HTTP+SSE -> judge.sock)

MC_META="${MC_META:-/mc_cache/versions/26.4.1/launch_meta.json}"
GAME_DIR="${GAME_DIR:-/run_state/game}"
WORLD_NAME="${WORLD_NAME:-gethere_run}"
SEED_TEMPLATE="${SEED_TEMPLATE:-}"
IPC_DIR="${IPC_DIR:-/run/gethere/ipc}"
TELEM_DIR="${TELEM_DIR:-/run_state/telemetry}"
GRAPH_PATH="${GRAPH_PATH:-/run_state/advancement_graph.json}"
BUDGET_MS="${BUDGET_MS:-3600000}"
DISPLAY_NUM="${DISPLAY_NUM:-100}"
RENDER_MODE="${RENDER_MODE:-cpu}"
SERVER_MODE="${SERVER_MODE:-singleplayer}"
MC_DIFFICULTY="${MC_DIFFICULTY:-easy}"
FRAME_WIDTH="${FRAME_WIDTH:-1280}"
FRAME_HEIGHT="${FRAME_HEIGHT:-720}"
GUI_SCALE="${GUI_SCALE:-3}"
ALLOW_F3="${ALLOW_F3:-1}"
TARGET_ADVANCEMENTS="${TARGET_ADVANCEMENTS:-}"
PLAYER_NAME="${PLAYER_NAME:-GetHereAgent}"
PLAYER_UUID="${PLAYER_UUID:-00000000-0000-0000-0000-000000000001}"

mkdir -p "${GAME_DIR}/saves" "${IPC_DIR}" "${TELEM_DIR}"

# Write clean vanilla options.txt (0 Mod, en_us, guiScale:3, directionalAudio:true, showSubtitles:false)
MC_RENDER_DISTANCE="${MC_RENDER_DISTANCE:-8}"
MC_SIM_DISTANCE="${MC_SIM_DISTANCE:-6}"
MC_MAX_FPS="${MC_MAX_FPS:-120}"
MC_XMX="${MC_XMX:-3G}"
if [[ -f /resume/baseline.json ]]; then
  for file in options.txt debug-profile.json; do
    if [[ -f "/resume/game/$file" ]]; then
      cp "/resume/game/$file" "${GAME_DIR}/$file"
    fi
  done
fi
if [[ ! -f "${GAME_DIR}/options.txt" ]]; then
cat << OPT > "${GAME_DIR}/options.txt"
lang:en_us
guiScale:${GUI_SCALE}
fov:0.0
fovEffectScale:1.0
gamma:1.0
mouseSensitivity:0.5
graphicsPreset:"fast"
graphicsMode:0
ao:false
entityShadows:false
biomeBlendRadius:0
mipmapLevels:0
maxAnisotropyBit:1
textureFiltering:0
improvedFog:false
improvedTransparency:false
cutoutLeaves:false
chunkSectionFadeInTime:0.0
menuBackgroundBlurriness:0
vignette:false
renderDistance:${MC_RENDER_DISTANCE}
simulationDistance:${MC_SIM_DISTANCE}
particles:2
renderClouds:"false"
enableVsync:false
maxFps:${MC_MAX_FPS}
pauseOnLostFocus:false
onboardAccessibility:false
skipMultiplayerWarning:true
tutorialStep:none
directionalAudio:true
showSubtitles:false
soundCategory_master:1.0
soundCategory_music:0.0
soundCategory_record:1.0
soundCategory_weather:1.0
soundCategory_block:1.0
soundCategory_hostile:1.0
soundCategory_neutral:1.0
soundCategory_player:1.0
soundCategory_ambient:1.0
soundCategory_voice:1.0
OPT
fi

# 1. Start isolated Xvfb (NO window manager -> prevents WM hotkey escape)
export DISPLAY=":${DISPLAY_NUM}"
export XCURSOR_THEME="${XCURSOR_THEME:-DMZ-White}"
export XCURSOR_SIZE="${XCURSOR_SIZE:-24}"
Xvfb "${DISPLAY}" -screen 0 "${FRAME_WIDTH}x${FRAME_HEIGHT}x24+32" -ac +extension GLX +extension MIT-SHM +extension XTEST +render -noreset -nolisten tcp \
  >"${TELEM_DIR}/xvfb.log" 2>&1 &
XVFB_PID=$!

for i in $(seq 1 30); do
  xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1 && break
  sleep 0.2
done

# 2. Start headless PulseAudio with true stereo null sink (48kHz front-left,front-right)
export XDG_RUNTIME_DIR="/tmp/pa_runtime"
mkdir -p "${XDG_RUNTIME_DIR}"
chmod 700 "${XDG_RUNTIME_DIR}"
export PULSE_SERVER="unix:${XDG_RUNTIME_DIR}/pulse_native"

pulseaudio -n --daemonize=no --exit-idle-time=-1 --disallow-exit \
  --load="module-native-protocol-unix socket=${XDG_RUNTIME_DIR}/pulse_native auth-anonymous=1" \
  --load="module-null-sink sink_name=mc_stereo sink_properties=device.description=GetHereStereo rate=48000 channels=2 channel_map=front-left,front-right" \
  >"${TELEM_DIR}/pulseaudio.log" 2>&1 &
PA_PID=$!

for i in $(seq 1 30); do
  pactl info >/dev/null 2>&1 && break
  sleep 0.2
done
pactl set-default-sink mc_stereo || true
export ALSOFT_DRIVERS=pulse

# 2.5 Ensure unified clock.shm exists (orchestrator pre-creates it in BOOTING; standalone defaults to RUNNING)
CLOCK_SHM="${TELEM_DIR}/clock.shm"
if [[ ! -f "${CLOCK_SHM}" ]]; then
  python3 - << PY
import sys
sys.path.insert(0, "/opt/gethere/gethere")
from match_clock import MatchClock
c = MatchClock("${CLOCK_SHM}", writable=True, budget_ms=int("${BUDGET_MS}"))
c.set_ready("standalone_init")
c.start_running("standalone_init")
c.close()
PY
fi

# 3. Start native capture_d, audio_d, input_d
/opt/gethere/native/capture_d \
  --display "${DISPLAY}" \
  --shm "${IPC_DIR}/fb.shm" \
  --clock "${CLOCK_SHM}" \
  --width "${FRAME_WIDTH}" --height "${FRAME_HEIGHT}" --fps 60 \
  --budget-ms "${BUDGET_MS}" \
  --perf-log "${TELEM_DIR}/capture_perf.jsonl" \
  >"${TELEM_DIR}/capture_d.log" 2>&1 &
CAP_PID=$!

/opt/gethere/native/audio_d \
  --source "mc_stereo.monitor" \
  --shm "${IPC_DIR}/audio.shm" \
  --perf-log "${TELEM_DIR}/audio_perf.jsonl" \
  >"${TELEM_DIR}/audio_d.log" 2>&1 &
AUD_PID=$!

F3_FLAG=""
if [[ "${ALLOW_F3}" == "0" ]]; then
  F3_FLAG="--no-f3"
fi
/opt/gethere/native/input_d \
  --display "${DISPLAY}" \
  --sock "${IPC_DIR}/input.sock" \
  --clock "${CLOCK_SHM}" \
  --audit-log "${TELEM_DIR}/input_audit.jsonl" \
  ${F3_FLAG} \
  >"${TELEM_DIR}/input_d.log" 2>&1 &
INP_PID=$!

# 4. Extract launch metadata
if [[ "${RENDER_MODE}" == "cpu" ]]; then
  export LIBGL_ALWAYS_SOFTWARE=1
  export GALLIUM_DRIVER=llvmpipe
  export SDL_VIDEO_FORCE_EGL=1
  export EGL_PLATFORM=x11
  if [[ -z "${LP_NUM_THREADS:-}" ]]; then
    AVAIL_CPUS="$(nproc 2>/dev/null || echo 4)"
    if (( AVAIL_CPUS > 2 )); then
      export LP_NUM_THREADS="$((AVAIL_CPUS - 1))"
    else
      export LP_NUM_THREADS="${AVAIL_CPUS}"
    fi
  fi
fi

eval "$(python3 - << PY
import json, shlex
m = json.load(open("${MC_META}"))
old_root = m["assets_dir"].rsplit("/assets", 1)[0]
new_root = "/mc_cache"
for k in ("version", "java_bin", "main_class", "client_jar", "server_jar", "natives_dir", "assets_dir", "asset_index", "classpath"):
    val = str(m.get(k, "")).replace(old_root, new_root)
    print(f"MC_{k.upper()}={shlex.quote(val)}")
PY
)"

if [[ ! -f "${GRAPH_PATH}" ]]; then
  python3 /opt/gethere/gethere/advancement_graph.py --client-jar "${MC_CLIENT_JAR}" --out "${GRAPH_PATH}"
fi

# 5. Prepare world & start optional localhost dedicated vanilla server (eliminates Open-to-LAN & Difficulty UI)
SRV_PID=""
JUDGE_GAME_DIR="${GAME_DIR}"
JUDGE_WORLD_DIR="${GAME_DIR}/saves/${WORLD_NAME}"
QUICK_PLAY_ARGS=()

if [[ "${SERVER_MODE}" == "dedicated" ]]; then
  SRV_DIR="/run_state/dedicated_server"
  mkdir -p "${SRV_DIR}"
  if [[ -n "${SEED_TEMPLATE}" && -d "${SEED_TEMPLATE}" && ! -d "${SRV_DIR}/world" ]]; then
    cp -a "${SEED_TEMPLATE}" "${SRV_DIR}/world"
  fi
  printf 'eula=true\n' > "${SRV_DIR}/eula.txt"
  printf '[]\n' > "${SRV_DIR}/ops.json"
  cat << SPROP > "${SRV_DIR}/server.properties"
server-ip=127.0.0.1
server-port=25565
level-name=world
gamemode=survival
force-gamemode=true
difficulty=${MC_DIFFICULTY}
hardcore=false
online-mode=false
enforce-secure-profile=false
white-list=false
enforce-whitelist=false
max-players=1
enable-command-block=false
allow-flight=false
op-permission-level=0
function-permission-level=0
spawn-protection=0
view-distance=${MC_RENDER_DISTANCE}
simulation-distance=${MC_SIM_DISTANCE}
pause-when-empty-seconds=-1
enable-status=true
SPROP

  echo "[entrypoint_world] Starting localhost vanilla server.jar (anti-cheat dedicated mode, op-level=0)" >&2
  (
    cd "${SRV_DIR}"
    exec "${MC_JAVA_BIN}" -Xmx2G -Xms512M -jar "${MC_SERVER_JAR}" --nogui
  ) >"${TELEM_DIR}/server_stdout.log" 2>&1 &
  SRV_PID=$!

  # Wait until dedicated server finishes startup ("Done (")
  for i in $(seq 1 150); do
    if [[ -f "${SRV_DIR}/logs/latest.log" ]] && grep -q "Done (" "${SRV_DIR}/logs/latest.log"; then
      break
    fi
    sleep 0.2
  done

  JUDGE_GAME_DIR="${SRV_DIR}"
  JUDGE_WORLD_DIR="${SRV_DIR}/world"
  QUICK_PLAY_ARGS=(--quickPlayMultiplayer "127.0.0.1:25565")
else
  if [[ -n "${SEED_TEMPLATE}" && -d "${SEED_TEMPLATE}" && ! -d "${GAME_DIR}/saves/${WORLD_NAME}" ]]; then
    cp -a "${SEED_TEMPLATE}" "${GAME_DIR}/saves/${WORLD_NAME}"
  fi
  if [[ -f "${GAME_DIR}/saves/${WORLD_NAME}/level.dat" ]]; then
    # Enforce DifficultyLocked=1b on singleplayer world copy so Difficulty button is locked
    python3 - "${GAME_DIR}/saves/${WORLD_NAME}/level.dat" << "PY"
import gzip, sys
from pathlib import Path
p = Path(sys.argv[1])
raw = gzip.decompress(p.read_bytes())
pat = b"\x01\x00\x10DifficultyLocked\x00"
rep = b"\x01\x00\x10DifficultyLocked\x01"
if pat in raw:
    p.write_bytes(gzip.compress(raw.replace(pat, rep, 1)))
PY
  fi
  if [[ -d "${GAME_DIR}/saves/${WORLD_NAME}" ]]; then
    QUICK_PLAY_ARGS=(--quickPlaySingleplayer "${WORLD_NAME}")
  fi
fi

# Start zero-mod judge_d with host-only read-only control-plane socket & unified clock
JUDGE_EXTRA_ARGS=(--sock "${TELEM_DIR}/judge.sock" --clock "${CLOCK_SHM}" --world-dir "${JUDGE_WORLD_DIR}" --player-name "${PLAYER_NAME}")
if [[ -f /resume/baseline.json ]]; then
  JUDGE_EXTRA_ARGS+=(--baseline /resume/baseline.json)
fi
if [[ -n "${TARGET_ADVANCEMENTS}" ]]; then
  JUDGE_EXTRA_ARGS+=(--target-advancements "${TARGET_ADVANCEMENTS}")
fi
python3 -u /opt/gethere/gethere/judge_d.py \
  --game-dir "${JUDGE_GAME_DIR}" \
  --world-name "${WORLD_NAME}" \
  --graph "${GRAPH_PATH}" \
  --out-dir "${TELEM_DIR}" \
  "${JUDGE_EXTRA_ARGS[@]}" \
  >"${TELEM_DIR}/judge_d.log" 2>&1 &
JUDGE_PID=$!

# Clean shutdown handler: stop client first, then cleanly flush & stop dedicated server, then judge_d
cleanup() {
  echo "[entrypoint_world] Shutting down gracefully..." >&2
  kill -TERM "${MC_PID:-}" 2>/dev/null || true
  wait "${MC_PID:-}" 2>/dev/null || true
  if [[ -n "${SRV_PID}" ]]; then
    kill -TERM "${SRV_PID}" 2>/dev/null || true
    wait "${SRV_PID}" 2>/dev/null || true
  fi
  kill -TERM "${JUDGE_PID}" 2>/dev/null || true
  wait "${JUDGE_PID}" 2>/dev/null || true
  kill -TERM "${INP_PID}" "${AUD_PID}" "${CAP_PID}" "${PA_PID}" "${XVFB_PID}" 2>/dev/null || true
}
trap cleanup TERM INT

cd "${GAME_DIR}"
echo "[entrypoint_world] Launching Vanilla MC ${MC_VERSION} (${SERVER_MODE}: ${QUICK_PLAY_ARGS[*]:-title_screen})" >&2
"${MC_JAVA_BIN}" -Xmx"${MC_XMX}" -Xms1G \
  -Djava.library.path="${MC_NATIVES_DIR}" \
  -cp "${MC_CLASSPATH}" \
  "${MC_MAIN_CLASS}" \
  --username "${PLAYER_NAME}" \
  --version "${MC_VERSION}" \
  --gameDir "${GAME_DIR}" \
  --assetsDir "${MC_ASSETS_DIR}" \
  --assetIndex "${MC_ASSET_INDEX}" \
  --uuid "${PLAYER_UUID}" \
  --accessToken 0 \
  --width "${FRAME_WIDTH}" --height "${FRAME_HEIGHT}" \
  "${QUICK_PLAY_ARGS[@]}" \
  >"${TELEM_DIR}/mc_stdout.log" 2>&1 &
MC_PID=$!

wait "${MC_PID}"
cleanup
