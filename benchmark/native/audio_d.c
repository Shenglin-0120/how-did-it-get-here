/*
 * audio_d: Headless 48kHz stereo PCM capture daemon for GetHere.
 * Reads from a PulseAudio null-sink monitor (front-left, front-right S16LE)
 * into a 5-second lock-free mmap ring buffer (audio.shm), computing live L/R RMS
 * for binaural/stereo integrity telemetry on the shared CLOCK_MONOTONIC_RAW clock.
 */
#include "gethere_ipc.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include <pulse/error.h>
#include <pulse/simple.h>

static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static void usage(const char *prog) {
    fprintf(stderr,
            "Usage: %s --source mc_stereo.monitor --shm /path/audio.shm "
            "[--perf-log /path/audio_perf.jsonl]\n",
            prog);
}

int main(int argc, char **argv) {
    const char *source = "mc_stereo.monitor";
    const char *shm_path = NULL;
    const char *perf_log_path = NULL;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--source") == 0 && i + 1 < argc) {
            source = argv[++i];
        } else if (strcmp(argv[i], "--shm") == 0 && i + 1 < argc) {
            shm_path = argv[++i];
        } else if (strcmp(argv[i], "--perf-log") == 0 && i + 1 < argc) {
            perf_log_path = argv[++i];
        } else {
            usage(argv[0]);
            return 2;
        }
    }
    if (!shm_path) {
        usage(argv[0]);
        return 2;
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    size_t total_size = gh_audio_shm_size();
    int fd = open(shm_path, O_RDWR | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        perror("[audio_d] open shm_path");
        return 1;
    }
    if (ftruncate(fd, (off_t)total_size) != 0) {
        perror("[audio_d] ftruncate");
        close(fd);
        return 1;
    }
    uint8_t *base = (uint8_t *)mmap(NULL, total_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (base == MAP_FAILED) {
        perror("[audio_d] mmap");
        close(fd);
        return 1;
    }
    memset(base, 0, total_size);

    GhAudioHeader *hdr = (GhAudioHeader *)base;
    int16_t *ring = (int16_t *)(base + sizeof(GhAudioHeader));

    hdr->magic = GH_AUDIO_MAGIC;
    hdr->version = GH_IPC_VERSION;
    hdr->sample_rate = GH_AUDIO_RATE;
    hdr->channels = GH_AUDIO_CH;
    hdr->sample_format = GH_AUDIO_FMT_S16LE;
    hdr->ring_frames = GH_AUDIO_RING_FRAMES;
    __sync_synchronize();

    FILE *perf_fp = NULL;
    if (perf_log_path) {
        perf_fp = fopen(perf_log_path, "a");
        if (perf_fp) setvbuf(perf_fp, NULL, _IOLBF, 0);
    }

    const pa_sample_spec ss = {
        .format = PA_SAMPLE_S16LE,
        .rate = GH_AUDIO_RATE,
        .channels = GH_AUDIO_CH
    };
    const pa_buffer_attr attr = {
        .maxlength = (uint32_t)-1,
        .tlength = (uint32_t)-1,
        .prebuf = (uint32_t)-1,
        .minreq = (uint32_t)-1,
        .fragsize = 960 * GH_AUDIO_CH * sizeof(int16_t) /* 20ms chunks */
    };

    pa_simple *pa = NULL;
    int pa_err = 0;
    for (int retry = 0; retry < 50 && !g_stop; retry++) {
        pa = pa_simple_new(NULL, "gethere_audio_d", PA_STREAM_RECORD, source,
                           "stereo_capture", &ss, NULL, &attr, &pa_err);
        if (pa) break;
        usleep(100000);
    }
    if (!pa) {
        fprintf(stderr, "[audio_d] pa_simple_new(%s) failed: %s\n", source, pa_strerror(pa_err));
        return 1;
    }

    fprintf(stderr, "[audio_d] READY source=%s rate=%u ch=%u shm=%s\n",
            source, GH_AUDIO_RATE, GH_AUDIO_CH, shm_path);

    const uint32_t chunk_frames = 960; /* 20ms @ 48kHz */
    int16_t chunk[960 * GH_AUDIO_CH];
    uint64_t total_frames = 0;
    uint64_t last_report_ns = gh_mono_ns();
    uint64_t frames_in_win = 0;
    double win_sq_l = 0.0, win_sq_r = 0.0;

    while (!g_stop) {
        if (pa_simple_read(pa, chunk, sizeof(chunk), &pa_err) < 0) {
            fprintf(stderr, "[audio_d] pa_simple_read error: %s\n", pa_strerror(pa_err));
            __atomic_fetch_add(&hdr->underrun_count, 1, __ATOMIC_RELAXED);
            usleep(50000);
            continue;
        }

        double sq_l = 0.0, sq_r = 0.0;
        uint32_t pos = (uint32_t)(total_frames % GH_AUDIO_RING_FRAMES);
        for (uint32_t i = 0; i < chunk_frames; i++) {
            int16_t l = chunk[i * 2];
            int16_t r = chunk[i * 2 + 1];
            uint32_t dst_idx = (pos + i) % GH_AUDIO_RING_FRAMES;
            ring[dst_idx * 2] = l;
            ring[dst_idx * 2 + 1] = r;
            double fl = (double)l / 32768.0;
            double fr = (double)r / 32768.0;
            sq_l += fl * fl;
            sq_r += fr * fr;
        }

        total_frames += chunk_frames;
        frames_in_win += chunk_frames;
        win_sq_l += sq_l;
        win_sq_r += sq_r;

        uint64_t now = gh_mono_ns();
        hdr->rms_left = (float)sqrt(sq_l / (double)chunk_frames);
        hdr->rms_right = (float)sqrt(sq_r / (double)chunk_frames);
        __atomic_store_n(&hdr->host_mono_ns, now, __ATOMIC_RELAXED);
        __atomic_store_n(&hdr->total_frames, total_frames, __ATOMIC_RELEASE);

        if (perf_fp && (now - last_report_ns) >= 1000000000ull) {
            double win_s = (double)(now - last_report_ns) / 1e9;
            double eff_rate = (double)frames_in_win / win_s;
            double rms_l = frames_in_win > 0 ? sqrt(win_sq_l / (double)frames_in_win) : 0.0;
            double rms_r = frames_in_win > 0 ? sqrt(win_sq_r / (double)frames_in_win) : 0.0;
            fprintf(perf_fp,
                    "{\"ts_ns\":%llu,\"eff_hz\":%.1f,\"rms_l\":%.5f,\"rms_r\":%.5f,"
                    "\"total_frames\":%llu,\"underruns\":%llu}\n",
                    (unsigned long long)now, eff_rate, rms_l, rms_r,
                    (unsigned long long)total_frames,
                    (unsigned long long)hdr->underrun_count);
            frames_in_win = 0;
            win_sq_l = 0.0;
            win_sq_r = 0.0;
            last_report_ns = now;
        }
    }

    if (perf_fp) fclose(perf_fp);
    pa_simple_free(pa);
    munmap(base, total_size);
    close(fd);
    return 0;
}
