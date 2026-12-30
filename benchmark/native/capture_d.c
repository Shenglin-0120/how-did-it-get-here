/*
 * capture_d: Zero-copy X11 MIT-SHM 60Hz framebuffer daemon for GetHere.
 * Captures Xvfb display into a 4-slot lock-free mmap ring buffer (fb.shm),
 * tracks true new-frame intervals via sampled pixel hashing (avoiding fake
 * static-frame FPS), and emits periodic performance telemetry JSONL.
 */
#include "gethere_ipc.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/mman.h>
#include <sys/shm.h>
#include <sys/stat.h>
#include <unistd.h>

#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/XShm.h>
#include <X11/extensions/Xfixes.h>

_Static_assert(sizeof(GhFrameHeader) == 128 && offsetof(GhFrameHeader, slot_mono_ns) == 96,
               "v1 frame layout changed");
static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static uint64_t composite_xfixes_cursor(
    Display *dpy,
    uint8_t *dst,
    uint32_t w,
    uint32_t h,
    uint32_t stride
) {
    /*
     * Alpha-composite the real X11 cursor bitmap (premultiplied ARGB in unsigned long[])
     * onto the BGRA8888 framebuffer. In 3D gameplay MC/SDL3 sets a 1x1 transparent cursor,
     * so visible_px == 0 and nothing is drawn; in Inventory/Crafting/Menus the real OS
     * arrow/hand cursor appears exactly as on a physical monitor.
     * Returns a non-zero cursor state hash when a visible cursor is composited.
     */
    XFixesCursorImage *ci = XFixesGetCursorImage(dpy);
    if (!ci) return 0;

    int cw = (int)ci->width;
    int ch = (int)ci->height;
    int x0 = (int)ci->x - (int)ci->xhot;
    int y0 = (int)ci->y - (int)ci->yhot;
    int visible_px = 0;

    for (int cy = 0; cy < ch; cy++) {
        int dy = y0 + cy;
        if (dy < 0 || dy >= (int)h) continue;
        uint8_t *row = dst + (size_t)dy * stride;
        const unsigned long *src_row = ci->pixels + (size_t)cy * (size_t)cw;
        for (int cx = 0; cx < cw; cx++) {
            int dx = x0 + cx;
            if (dx < 0 || dx >= (int)w) continue;
            uint32_t px = (uint32_t)src_row[cx];
            uint32_t a = (px >> 24) & 0xFFu;
            if (a == 0) continue;
            visible_px++;
            uint32_t r = (px >> 16) & 0xFFu;
            uint32_t g = (px >> 8) & 0xFFu;
            uint32_t b = px & 0xFFu;
            uint8_t *dp = row + (size_t)dx * 4u;
            if (a == 255) {
                dp[0] = (uint8_t)b;
                dp[1] = (uint8_t)g;
                dp[2] = (uint8_t)r;
                dp[3] = 0xFFu;
            } else {
                uint32_t inv_a = 255u - a;
                uint32_t ob = b + ((uint32_t)dp[0] * inv_a + 127u) / 255u;
                uint32_t og = g + ((uint32_t)dp[1] * inv_a + 127u) / 255u;
                uint32_t or_ = r + ((uint32_t)dp[2] * inv_a + 127u) / 255u;
                dp[0] = (uint8_t)(ob > 255u ? 255u : ob);
                dp[1] = (uint8_t)(og > 255u ? 255u : og);
                dp[2] = (uint8_t)(or_ > 255u ? 255u : or_);
                dp[3] = 0xFFu;
            }
        }
    }

    uint64_t chash = 0;
    if (visible_px > 0) {
        chash = ((uint64_t)(uint16_t)ci->x << 48)
              ^ ((uint64_t)(uint16_t)ci->y << 32)
              ^ (uint64_t)ci->cursor_serial;
        if (chash == 0) chash = 1;
    }
    XFree(ci);
    return chash;
}

static uint64_t sample_pixel_hash(const uint8_t *buf, uint32_t w, uint32_t h, uint32_t stride) {
    /* Sample a 32x18 grid (~576 pixels, <15us) with FNV-1a 64-bit */
    uint64_t hash = 14695981039346656037ull;
    uint32_t step_y = h / 18;
    uint32_t step_x = w / 32;
    if (step_y == 0) step_y = 1;
    if (step_x == 0) step_x = 1;
    for (uint32_t y = step_y / 2; y < h; y += step_y) {
        const uint32_t *row = (const uint32_t *)(buf + (size_t)y * stride);
        for (uint32_t x = step_x / 2; x < w; x += step_x) {
            uint32_t px = row[x] & 0x00FFFFFFu; /* ignore alpha */
            hash ^= (uint64_t)px;
            hash *= 1099511628211ull;
        }
    }
    return hash;
}

static int cmp_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}

static void usage(const char *prog) {
    fprintf(stderr,
            "Usage: %s --display :100 --shm /path/fb.shm [--width 1280] [--height 720] "
            "[--fps 60] [--budget-ms 0] [--clock /path/clock.shm] [--perf-log /path/capture_perf.jsonl]\n",
            prog);
}

int main(int argc, char **argv) {
    const char *display_name = getenv("DISPLAY");
    const char *shm_path = NULL;
    const char *perf_log_path = NULL;
    const char *clock_path = NULL;
    uint32_t width = GH_DEFAULT_W;
    uint32_t height = GH_DEFAULT_H;
    int target_fps = 60;
    uint64_t budget_ms = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--display") == 0 && i + 1 < argc) {
            display_name = argv[++i];
        } else if (strcmp(argv[i], "--shm") == 0 && i + 1 < argc) {
            shm_path = argv[++i];
        } else if (strcmp(argv[i], "--perf-log") == 0 && i + 1 < argc) {
            perf_log_path = argv[++i];
        } else if (strcmp(argv[i], "--clock") == 0 && i + 1 < argc) {
            clock_path = argv[++i];
        } else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) {
            width = (uint32_t)atoi(argv[++i]);
        } else if (strcmp(argv[i], "--height") == 0 && i + 1 < argc) {
            height = (uint32_t)atoi(argv[++i]);
        } else if (strcmp(argv[i], "--fps") == 0 && i + 1 < argc) {
            target_fps = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--budget-ms") == 0 && i + 1 < argc) {
            budget_ms = strtoull(argv[++i], NULL, 10);
        } else {
            usage(argv[0]);
            return 2;
        }
    }

    if (!display_name || !shm_path || target_fps <= 0) {
        usage(argv[0]);
        return 2;
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    Display *dpy = NULL;
    for (int retry = 0; retry < 50 && !g_stop; retry++) {
        dpy = XOpenDisplay(display_name);
        if (dpy) break;
        usleep(100000);
    }
    if (!dpy) {
        fprintf(stderr, "[capture_d] Failed to open X display %s\n", display_name);
        return 1;
    }

    int screen = DefaultScreen(dpy);
    Window root = RootWindow(dpy, screen);
    XWindowAttributes wa;
    XGetWindowAttributes(dpy, root, &wa);
    if ((uint32_t)wa.width != width || (uint32_t)wa.height != height) {
        fprintf(stderr, "[capture_d] Display size %dx%d != requested %ux%u; using display size\n",
                wa.width, wa.height, width, height);
        width = (uint32_t)wa.width;
        height = (uint32_t)wa.height;
    }

    int use_xshm = XShmQueryExtension(dpy);
    int xfixes_ev = 0, xfixes_err = 0;
    int use_xfixes = XFixesQueryExtension(dpy, &xfixes_ev, &xfixes_err);
    XShmSegmentInfo shminfo;
    XImage *ximg = NULL;
    memset(&shminfo, 0, sizeof(shminfo));

    if (use_xshm) {
        ximg = XShmCreateImage(dpy, DefaultVisual(dpy, screen), DefaultDepth(dpy, screen),
                               ZPixmap, NULL, &shminfo, width, height);
        if (!ximg) {
            fprintf(stderr, "[capture_d] XShmCreateImage failed\n");
            return 1;
        }
        shminfo.shmid = shmget(IPC_PRIVATE, (size_t)ximg->bytes_per_line * (size_t)ximg->height,
                               IPC_CREAT | 0600);
        if (shminfo.shmid < 0) {
            perror("[capture_d] shmget");
            return 1;
        }
        shminfo.shmaddr = ximg->data = (char *)shmat(shminfo.shmid, NULL, 0);
        if (shminfo.shmaddr == (char *)-1) {
            perror("[capture_d] shmat");
            return 1;
        }
        shminfo.readOnly = False;
        if (!XShmAttach(dpy, &shminfo)) {
            fprintf(stderr, "[capture_d] XShmAttach failed\n");
            return 1;
        }
        XSync(dpy, False);
        shmctl(shminfo.shmid, IPC_RMID, 0); /* auto-free on exit */
    }

    /* Create and mmap output ring buffer file */
    size_t total_size = gh_fb_shm_size(width, height);
    int fd = open(shm_path, O_RDWR | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        perror("[capture_d] open shm_path");
        return 1;
    }
    if (ftruncate(fd, (off_t)total_size) != 0) {
        perror("[capture_d] ftruncate");
        close(fd);
        return 1;
    }
    uint8_t *base = (uint8_t *)mmap(NULL, total_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (base == MAP_FAILED) {
        perror("[capture_d] mmap");
        close(fd);
        return 1;
    }
    memset(base, 0, sizeof(GhFrameHeader));

    GhFrameHeader *hdr = (GhFrameHeader *)base;
    uint8_t *slots_base = base + sizeof(GhFrameHeader);
    size_t frame_bytes = (size_t)width * (size_t)height * GH_BPP;

    hdr->magic = GH_FB_MAGIC;
    hdr->version = GH_IPC_VERSION;
    hdr->width = width;
    hdr->height = height;
    hdr->stride = width * GH_BPP;
    hdr->slot_count = GH_FB_SLOTS;
    hdr->pixel_format = 1; /* BGRA8888 */
    hdr->wall_budget_ms = budget_ms;
    __sync_synchronize();

    /* Optional host-managed unified match clock (clock.shm, RO) */
    int clk_fd = -1;
    const GhMatchClock *clk = NULL;
    if (clock_path) {
        clk_fd = open(clock_path, O_RDONLY);
        if (clk_fd >= 0) {
            void *p = mmap(NULL, sizeof(GhMatchClock), PROT_READ, MAP_SHARED, clk_fd, 0);
            if (p != MAP_FAILED) clk = (const GhMatchClock *)p;
        }
    }

    FILE *perf_fp = NULL;
    if (perf_log_path) {
        perf_fp = fopen(perf_log_path, "a");
        if (perf_fp) setvbuf(perf_fp, NULL, _IOLBF, 0);
    }

    uint64_t period_ns = 1000000000ull / (uint64_t)target_fps;
    uint64_t start_ns = gh_mono_ns();
    uint64_t next_tick_ns = start_ns;
    uint64_t prev_hash = 0;
    uint64_t prev_new_ns = start_ns;
    uint64_t next_slot = 0;

    /* Per-second telemetry window */
    double new_dts_ms[512];
    double capture_ms[512];
    uint64_t last_capture = start_ns;
    int new_dt_count = 0;
    double cap_ms_sum = 0.0;
    int cap_count = 0;
    uint64_t last_report_ns = start_ns;

    fprintf(stderr, "[capture_d] READY display=%s %ux%u fps=%d xshm=%d xfixes=%d shm=%s\n",
            display_name, width, height, target_fps, use_xshm, use_xfixes, shm_path);

    while (!g_stop) {
        uint64_t t0 = gh_mono_ns();
        uint8_t *dst = slots_base + next_slot * frame_bytes;
        /* Only capture_d writes here. Invalidate before recycling the slot. */
        __atomic_store_n(&hdr->slot_mono_ns[next_slot], 0, __ATOMIC_SEQ_CST);

        if (use_xshm) {
            if (!XShmGetImage(dpy, root, ximg, 0, 0, AllPlanes)) {
                usleep(5000);
                continue;
            }
            if ((uint32_t)ximg->bytes_per_line == width * GH_BPP) {
                memcpy(dst, ximg->data, frame_bytes);
            } else {
                for (uint32_t y = 0; y < height; y++) {
                    memcpy(dst + (size_t)y * width * GH_BPP,
                           ximg->data + (size_t)y * ximg->bytes_per_line,
                           (size_t)width * GH_BPP);
                }
            }
        } else {
            XImage *tmp = XGetImage(dpy, root, 0, 0, width, height, AllPlanes, ZPixmap);
            if (!tmp) {
                usleep(5000);
                continue;
            }
            for (uint32_t y = 0; y < height; y++) {
                memcpy(dst + (size_t)y * width * GH_BPP,
                       tmp->data + (size_t)y * tmp->bytes_per_line,
                       (size_t)width * GH_BPP);
            }
            XDestroyImage(tmp);
        }

        uint64_t cursor_hash = 0;
        if (use_xfixes) {
            cursor_hash = composite_xfixes_cursor(dpy, dst, width, height, width * GH_BPP);
        }

        uint64_t t1 = gh_mono_ns();
        uint64_t ph = sample_pixel_hash(dst, width, height, width * GH_BPP);
        if (cursor_hash != 0) {
            ph ^= cursor_hash * 1099511628211ull;
        }
        int is_new = (hdr->write_seq == 0) || (ph != prev_hash);
        uint64_t new_dt_us = (t1 - prev_new_ns) / 1000ull;

        uint32_t eff_phase = GH_PHASE_RUNNING;
        uint64_t eff_elapsed_ms = (t1 - start_ns) / 1000000ull;
        uint64_t eff_budget_ms = budget_ms;
        if (clk && clk->magic == GH_CLOCK_MAGIC) {
            uint32_t p = __atomic_load_n(&clk->phase, __ATOMIC_ACQUIRE);
            uint64_t sm = __atomic_load_n(&clk->start_mono_ns, __ATOMIC_RELAXED);
            uint64_t dm = __atomic_load_n(&clk->deadline_mono_ns, __ATOMIC_RELAXED);
            uint64_t em = __atomic_load_n(&clk->end_mono_ns, __ATOMIC_RELAXED);
            eff_budget_ms = __atomic_load_n(&clk->budget_ms, __ATOMIC_RELAXED);
            if (p == GH_PHASE_RUNNING && dm > 0 && t1 >= dm) {
                p = GH_PHASE_TIMEOUT;
            }
            eff_phase = p;
            if (p < GH_PHASE_RUNNING || sm == 0) {
                eff_elapsed_ms = 0;
            } else if (p == GH_PHASE_RUNNING) {
                eff_elapsed_ms = (t1 > sm) ? ((t1 - sm) / 1000000ull) : 0;
            } else {
                uint64_t ref_end = (em > 0) ? em : ((dm > 0) ? dm : t1);
                eff_elapsed_ms = (ref_end > sm) ? ((ref_end - sm) / 1000000ull) : eff_budget_ms;
                if (eff_budget_ms > 0 && eff_elapsed_ms > eff_budget_ms) eff_elapsed_ms = eff_budget_ms;
            }
        }

        __atomic_store_n(&hdr->slot_mono_ns[next_slot], t1, __ATOMIC_RELEASE);
        __atomic_store_n(&hdr->active_slot, next_slot, __ATOMIC_RELEASE);
        __atomic_store_n(&hdr->match_phase, eff_phase, __ATOMIC_RELAXED);
        __atomic_store_n(&hdr->pixel_hash, ph, __ATOMIC_RELAXED);
        __atomic_store_n(&hdr->host_mono_ns, t1, __ATOMIC_RELAXED);
        __atomic_store_n(&hdr->wall_elapsed_ms, eff_elapsed_ms, __ATOMIC_RELAXED);
        __atomic_store_n(&hdr->wall_budget_ms, eff_budget_ms, __ATOMIC_RELAXED);
        if (is_new) {
            __atomic_store_n(&hdr->last_new_dt_us, new_dt_us, __ATOMIC_RELAXED);
            __atomic_fetch_add(&hdr->new_frame_seq, 1, __ATOMIC_RELEASE);
            if (hdr->write_seq > 0 && new_dt_count < 512) {
                new_dts_ms[new_dt_count++] = (double)new_dt_us / 1000.0;
            }
            prev_hash = ph;
            prev_new_ns = t1;
        }
        __atomic_fetch_add(&hdr->write_seq, 1, __ATOMIC_RELEASE);

        next_slot = (next_slot + 1) % GH_FB_SLOTS;
        cap_ms_sum += (double)(t1 - t0) / 1e6;
        if (cap_count < 512) capture_ms[cap_count] = (double)(t1 - last_capture) / 1e6;
        last_capture = t1;
        cap_count++;

        if (perf_fp && (t1 - last_report_ns) >= 1000000000ull) {
            double win_s = (double)(t1 - last_report_ns) / 1e9;
            double cap_fps = cap_count / win_s;
            double new_fps = new_dt_count / win_s;
            int ncap = cap_count < 512 ? cap_count : 512;
            qsort(capture_ms, ncap, sizeof(double), cmp_double);
            double p50 = 0.0, p95 = 0.0, p99 = 0.0, low1_fps = 0.0;
            if (new_dt_count > 0) {
                qsort(new_dts_ms, (size_t)new_dt_count, sizeof(double), cmp_double);
                p50 = new_dts_ms[new_dt_count / 2];
                p95 = new_dts_ms[(int)ceil(.95 * (new_dt_count - 1))];
                int idx99 = (int)ceil(0.99 * (new_dt_count - 1));
                if (idx99 >= new_dt_count) idx99 = new_dt_count - 1;
                p99 = new_dts_ms[idx99];
                if (p99 > 0.0) low1_fps = 1000.0 / p99;
            }
            fprintf(perf_fp,
                    "{\"ts_ns\":%llu,\"wall_ms\":%llu,\"cap_fps\":%.2f,\"new_fps\":%.2f,"
                    "\"cap_avg_ms\":%.3f,\"p50_frame_ms\":%.2f,\"p99_frame_ms\":%.2f,"
                    "\"p95_frame_ms\":%.2f,\"capture_p50_ms\":%.2f,\"capture_p95_ms\":%.2f,\"capture_p99_ms\":%.2f,"
                    "\"low1_fps\":%.2f,\"write_seq\":%llu,\"new_seq\":%llu}\n",
                    (unsigned long long)t1,
                    (unsigned long long)((t1 - start_ns) / 1000000ull),
                    cap_fps, new_fps,
                    cap_count > 0 ? (cap_ms_sum / cap_count) : 0.0,
                    p50, p99, p95, capture_ms[ncap / 2], capture_ms[(int)ceil(.95*(ncap-1))],
                    capture_ms[(int)ceil(.99*(ncap-1))], low1_fps,
                    (unsigned long long)hdr->write_seq,
                    (unsigned long long)hdr->new_frame_seq);
            new_dt_count = 0;
            cap_ms_sum = 0.0;
            cap_count = 0;
            last_report_ns = t1;
        }

        next_tick_ns += period_ns;
        uint64_t now = gh_mono_ns();
        if (next_tick_ns > now) {
            struct timespec req;
            uint64_t diff = next_tick_ns - now;
            req.tv_sec = (time_t)(diff / 1000000000ull);
            req.tv_nsec = (long)(diff % 1000000000ull);
            nanosleep(&req, NULL);
        } else if (now - next_tick_ns > period_ns * 4) {
            next_tick_ns = now;
        }
    }

    if (perf_fp) fclose(perf_fp);
    if (clk) munmap((void *)clk, sizeof(GhMatchClock));
    if (clk_fd >= 0) close(clk_fd);
    munmap(base, total_size);
    close(fd);
    if (use_xshm && ximg) {
        XShmDetach(dpy, &shminfo);
        shmdt(shminfo.shmaddr);
        XDestroyImage(ximg);
    }
    XCloseDisplay(dpy);
    return 0;
}
