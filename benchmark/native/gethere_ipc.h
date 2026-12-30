#ifndef GETHERE_IPC_H
#define GETHERE_IPC_H

#include <stdint.h>
#include <stddef.h>
#include <time.h>

#define GH_FB_MAGIC     0x47484642u  /* "GHFB" */
#define GH_AUDIO_MAGIC  0x47484155u  /* "GHAU" */
#define GH_CLOCK_MAGIC  0x4748434Bu  /* "GHCK" */
#define GH_IPC_VERSION  1u

/* Unified match lifecycle phases (strictly monotonic) */
#define GH_PHASE_BOOTING   0u  /* MC starting; inputs blocked; wall_elapsed_ms = 0 */
#define GH_PHASE_READY     1u  /* First playable Survival HUD confirmed */
#define GH_PHASE_RUNNING   2u  /* Clock ticking; inputs allowed until deadline_mono_ns */
#define GH_PHASE_TIMEOUT   3u  /* Budget/target cutoff; inputs hard-blocked */
#define GH_PHASE_SETTLING  4u  /* Flushing final save & authoritative reconciliation */
#define GH_PHASE_FINISHED  5u  /* Final score frozen */

#define GH_FB_SLOTS     4u
#define GH_DEFAULT_W    1280u
#define GH_DEFAULT_H    720u
#define GH_BPP          4u           /* BGRA32 from X11 ZPixmap */

#define GH_AUDIO_RATE   48000u
#define GH_AUDIO_CH     2u           /* Interleaved Left, Right */
#define GH_AUDIO_FMT_S16LE 1u
#define GH_AUDIO_RING_FRAMES (GH_AUDIO_RATE * 5u) /* 5 seconds stereo */

/* 128-byte aligned atomic header at offset 0 of fb.shm */
typedef struct __attribute__((aligned(64))) {
    uint32_t magic;
    uint32_t version;
    uint32_t width;
    uint32_t height;
    uint32_t stride;          /* width * 4 */
    uint32_t slot_count;      /* GH_FB_SLOTS (4) */
    uint32_t pixel_format;    /* 1 = BGRA8888, 2 = RGBA8888 */
    uint32_t match_phase;     /* GH_PHASE_* mirrored from clock.shm */

    uint64_t write_seq;       /* atomic monotonically increasing capture count */
    uint64_t active_slot;     /* index [0..slot_count-1] of latest completed frame */
    uint64_t new_frame_seq;   /* increments only when sampled pixel hash changed */
    uint64_t pixel_hash;      /* 64-bit FNV-1a sampled pixel hash of active_slot */
    uint64_t host_mono_ns;    /* CLOCK_MONOTONIC_RAW timestamp of active_slot */
    uint64_t wall_elapsed_ms; /* wall clock elapsed since run start */
    uint64_t wall_budget_ms;  /* total run wall clock budget */
    uint64_t last_new_dt_us;  /* microseconds since previous changed frame */
    /* Optional v1 tail in previous alignment padding. Zero on older hosts. */
    uint64_t slot_mono_ns[GH_FB_SLOTS]; /* published slot time, 0 while being written */
} GhFrameHeader;

/* 128-byte aligned atomic header at offset 0 of audio.shm */
typedef struct __attribute__((aligned(64))) {
    uint32_t magic;
    uint32_t version;
    uint32_t sample_rate;     /* 48000 */
    uint32_t channels;        /* 2 (L, R interleaved) */
    uint32_t sample_format;   /* 1 = S16LE */
    uint32_t ring_frames;     /* GH_AUDIO_RING_FRAMES (240000) */
    float    rms_left;        /* recent ~20ms RMS [0.0..1.0] */
    float    rms_right;       /* recent ~20ms RMS [0.0..1.0] */

    uint64_t total_frames;    /* atomic total stereo frames written */
    uint64_t host_mono_ns;    /* CLOCK_MONOTONIC_RAW timestamp of latest chunk */
    uint64_t underrun_count;  /* stream glitches/restarts */
    uint64_t reserved[5];
} GhAudioHeader;

/* 128-byte host-owned lifecycle & unified clock block (telemetry/clock.shm, NEVER in agent sandbox) */
typedef struct __attribute__((aligned(64))) {
    uint32_t magic;            /* GH_CLOCK_MAGIC */
    uint32_t version;          /* GH_IPC_VERSION */
    uint32_t phase;            /* atomic GH_PHASE_* */
    uint32_t stop_reason;      /* 0=none, 1=timeout, 2=target_reached, 3=manual, 4=integrity */
    uint64_t budget_ms;
    uint64_t start_mono_ns;
    uint64_t start_utc_ns;
    uint64_t deadline_mono_ns;
    uint64_t deadline_utc_ns;
    uint64_t end_mono_ns;
    uint64_t end_utc_ns;
    uint64_t reserved[5];
} GhMatchClock;

static inline uint64_t gh_mono_ns(void) {
    struct timespec ts;
#ifdef CLOCK_MONOTONIC_RAW
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
#else
    clock_gettime(CLOCK_MONOTONIC, &ts);
#endif
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static inline size_t gh_fb_shm_size(uint32_t w, uint32_t h) {
    return sizeof(GhFrameHeader) + (size_t)GH_FB_SLOTS * (size_t)w * (size_t)h * GH_BPP;
}

static inline size_t gh_audio_shm_size(void) {
    return sizeof(GhAudioHeader) + (size_t)GH_AUDIO_RING_FRAMES * GH_AUDIO_CH * sizeof(int16_t);
}

#endif /* GETHERE_IPC_H */
