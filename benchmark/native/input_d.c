/*
 * input_d: Native 5-primitive X11 XTest input gateway for GetHere.
 * Listens on a Unix Domain Socket (JSON-Lines), enforces strict key whitelist
 * (blocking WM/OS escape combos), sliding-window mouse-speed & click-rate
 * guardrails, injects native XTest events into Xvfb, and logs every event
 * with CLOCK_MONOTONIC_RAW timestamps for full replay auditability.
 *
 * Supported JSON-Line commands:
 *   {"op":"key","code":"w","down":true}
 *   {"op":"mouse_button","btn":"left","down":true}
 *   {"op":"mouse_move_rel","dx":15,"dy":-3}
 *   {"op":"mouse_move_abs","x":640,"y":360}
 *   {"op":"mouse_scroll","delta":1}
 *   {"op":"release_all"}
 *   {"op":"ping"}
 */
#include "gethere_ipc.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <X11/Xlib.h>
#include <X11/keysym.h>
#include <X11/extensions/XTest.h>

static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

typedef struct {
    const char *name;
    KeySym keysym;
} KeyMapEntry;

/* Strict game-safe whitelist: NO Super/Alt/Ctrl+Alt+Fn/SysReq escape keys */
static const KeyMapEntry KEY_MAP[] = {
    {"w", XK_w}, {"a", XK_a}, {"s", XK_s}, {"d", XK_d},
    {"e", XK_e}, {"q", XK_q}, {"f", XK_f}, {"r", XK_r},
    {"t", XK_t}, {"l", XK_l}, {"c", XK_c}, {"b", XK_b},
    {"g", XK_g}, {"h", XK_h}, {"i", XK_i}, {"j", XK_j},
    {"k", XK_k}, {"m", XK_m}, {"n", XK_n}, {"o", XK_o},
    {"p", XK_p}, {"u", XK_u}, {"v", XK_v}, {"x", XK_x},
    {"y", XK_y}, {"z", XK_z},
    {"0", XK_0}, {"1", XK_1}, {"2", XK_2}, {"3", XK_3}, {"4", XK_4},
    {"5", XK_5}, {"6", XK_6}, {"7", XK_7}, {"8", XK_8}, {"9", XK_9},
    {"space", XK_space},
    {"shift", XK_Shift_L}, {"lshift", XK_Shift_L}, {"rshift", XK_Shift_R},
    {"ctrl", XK_Control_L}, {"lctrl", XK_Control_L},
    {"esc", XK_Escape}, {"escape", XK_Escape},
    {"tab", XK_Tab}, {"enter", XK_Return}, {"return", XK_Return},
    {"backspace", XK_BackSpace},
    {"up", XK_Up}, {"down", XK_Down}, {"left", XK_Left}, {"right", XK_Right},
    {"f1", XK_F1}, {"f2", XK_F2}, {"f3", XK_F3}, {"f5", XK_F5},
    {"minus", XK_minus}, {"equal", XK_equal}, {"period", XK_period},
    {"slash", XK_slash}, {"comma", XK_comma}, {"underscore", XK_underscore},
    {NULL, NoSymbol}
};

static KeySym lookup_keysym(const char *code) {
    for (int i = 0; KEY_MAP[i].name != NULL; i++) {
        if (strcasecmp(KEY_MAP[i].name, code) == 0) {
            return KEY_MAP[i].keysym;
        }
    }
    return NoSymbol;
}

/* Minimal safe JSON field extractors (avoids external C JSON dependency) */
static int json_get_str(const char *line, const char *key, char *out, size_t out_sz) {
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(line, pat);
    if (!p) return 0;
    p += strlen(pat);
    while (*p && (*p == ' ' || *p == '\t' || *p == ':')) p++;
    if (*p != '"') return 0;
    p++;
    size_t n = 0;
    while (*p && *p != '"' && n + 1 < out_sz) {
        out[n++] = *p++;
    }
    out[n] = '\0';
    return (*p == '"');
}

static int json_get_double(const char *line, const char *key, double *out) {
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(line, pat);
    if (!p) return 0;
    p += strlen(pat);
    while (*p && (*p == ' ' || *p == '\t' || *p == ':')) p++;
    char *endp = NULL;
    double v = strtod(p, &endp);
    if (endp == p) return 0;
    *out = v;
    return 1;
}

static int json_get_bool(const char *line, const char *key, int *out) {
    char pat[64];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(line, pat);
    if (!p) return 0;
    p += strlen(pat);
    while (*p && (*p == ' ' || *p == '\t' || *p == ':')) p++;
    if (strncmp(p, "true", 4) == 0) { *out = 1; return 1; }
    if (strncmp(p, "false", 5) == 0) { *out = 0; return 1; }
    if (*p == '1') { *out = 1; return 1; }
    if (*p == '0') { *out = 0; return 1; }
    return 0;
}

/* Sliding 1s window rate limiter */
#define HIST_CAP 2048
typedef struct {
    uint64_t ts_ns;
    double   val;
} HistItem;

typedef struct {
    HistItem items[HIST_CAP];
    int head;
    int tail;
} WindowTracker;

static void win_prune(WindowTracker *w, uint64_t now_ns, uint64_t span_ns) {
    while (w->head != w->tail && (now_ns - w->items[w->head].ts_ns) > span_ns) {
        w->head = (w->head + 1) % HIST_CAP;
    }
}

static double win_sum(WindowTracker *w, uint64_t now_ns, uint64_t span_ns) {
    win_prune(w, now_ns, span_ns);
    double s = 0.0;
    for (int i = w->head; i != w->tail; i = (i + 1) % HIST_CAP) {
        s += w->items[i].val;
    }
    return s;
}

static void win_add(WindowTracker *w, uint64_t now_ns, double val) {
    int next = (w->tail + 1) % HIST_CAP;
    if (next == w->head) {
        w->head = (w->head + 1) % HIST_CAP;
    }
    w->items[w->tail].ts_ns = now_ns;
    w->items[w->tail].val = val;
    w->tail = next;
}

static uint8_t g_key_down[256];
static uint8_t g_btn_down[8];

static void release_all_inputs(Display *dpy) {
    for (int kc = 8; kc < 256; kc++) {
        if (g_key_down[kc]) {
            XTestFakeKeyEvent(dpy, (unsigned int)kc, False, CurrentTime);
            g_key_down[kc] = 0;
        }
    }
    for (int b = 1; b < 8; b++) {
        if (g_btn_down[b]) {
            XTestFakeButtonEvent(dpy, (unsigned int)b, False, CurrentTime);
            g_btn_down[b] = 0;
        }
    }
    XFlush(dpy);
}

static void write_resp(int fd, const char *buf) {
    /* Non-blocking write prevents a stalled sandbox client from blocking input_d's poll loop */
    (void)send(fd, buf, strlen(buf), MSG_DONTWAIT | MSG_NOSIGNAL);
}

static int check_clock_gate(const GhMatchClock *clk, uint64_t now_ns, uint32_t *out_phase) {
    /* Returns 0 if RUNNING & within deadline; -1 if BOOTING/READY; 1 if TIMEOUT/SETTLING/FINISHED */
    if (!clk || clk->magic != GH_CLOCK_MAGIC) {
        *out_phase = GH_PHASE_RUNNING;
        return 0;
    }
    uint32_t p = __atomic_load_n(&clk->phase, __ATOMIC_ACQUIRE);
    uint64_t dm = __atomic_load_n(&clk->deadline_mono_ns, __ATOMIC_RELAXED);
    if (p == GH_PHASE_RUNNING && dm > 0 && now_ns >= dm) {
        *out_phase = GH_PHASE_TIMEOUT;
        return 1;
    }
    *out_phase = p;
    if (p < GH_PHASE_RUNNING) return -1;
    if (p >= GH_PHASE_TIMEOUT) return 1;
    return 0;
}

static void handle_command(Display *dpy, int client_fd, const char *line, FILE *audit_fp,
                           WindowTracker *mouse_win, WindowTracker *click_win,
                           double max_mouse_px_s, double max_cps, int allow_f3,
                           int screen_w, int screen_h, double *last_abs_x, double *last_abs_y,
                           const GhMatchClock *clk, int *released_on_cutoff) {
    char op[32] = {0};
    uint64_t now = gh_mono_ns();
    char resp[256];

    if (!json_get_str(line, "op", op, sizeof(op))) {
        snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"missing_op\",\"ts_ns\":%llu}\n",
                 (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "ping") == 0) {
        uint32_t p = GH_PHASE_RUNNING;
        (void)check_clock_gate(clk, now, &p);
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"op\":\"ping\",\"phase\":%u,\"ts_ns\":%llu}\n",
                 p, (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    /* Enforce unified match lifecycle gate BEFORE touching XTest */
    uint32_t cur_phase = GH_PHASE_RUNNING;
    int gate = check_clock_gate(clk, now, &cur_phase);
    if (gate < 0) {
        snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"match_not_running\",\"phase\":%u,\"ts_ns\":%llu}\n",
                 cur_phase, (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }
    if (gate > 0) {
        if (!(*released_on_cutoff)) {
            release_all_inputs(dpy);
            *released_on_cutoff = 1;
            if (audit_fp) {
                fprintf(audit_fp, "{\"ts_ns\":%llu,\"op\":\"budget_cutoff_release_all\",\"phase\":%u}\n",
                        (unsigned long long)now, cur_phase);
            }
        }
        snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"budget_expired\",\"phase\":%u,\"ts_ns\":%llu}\n",
                 cur_phase, (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "release_all") == 0) {
        release_all_inputs(dpy);
        if (audit_fp) fprintf(audit_fp, "{\"ts_ns\":%llu,\"op\":\"release_all\"}\n", (unsigned long long)now);
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "key") == 0) {
        char code[32] = {0};
        int down = 0;
        if (!json_get_str(line, "code", code, sizeof(code)) || !json_get_bool(line, "down", &down)) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"bad_key_args\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        if (!allow_f3 && strcasecmp(code, "f3") == 0) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"f3_disabled\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        KeySym ks = lookup_keysym(code);
        if (ks == NoSymbol) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"key_not_allowed\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        KeyCode kc = XKeysymToKeycode(dpy, ks);
        if (kc == 0) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"unmapped_keycode\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        XTestFakeKeyEvent(dpy, kc, down ? True : False, CurrentTime);
        XFlush(dpy);
        g_key_down[kc] = (uint8_t)(down ? 1 : 0);
        if (audit_fp) {
            fprintf(audit_fp, "{\"ts_ns\":%llu,\"dispatch_ns\":%llu,\"op\":\"key\",\"code\":\"%s\",\"down\":%s}\n",
                    (unsigned long long)now, (unsigned long long)gh_mono_ns(), code, down ? "true" : "false");
        }
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "mouse_button") == 0) {
        char btn[16] = {0};
        int down = 0;
        if (!json_get_str(line, "btn", btn, sizeof(btn)) || !json_get_bool(line, "down", &down)) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"bad_btn_args\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        unsigned int bnum = 0;
        if (strcmp(btn, "left") == 0) bnum = 1;
        else if (strcmp(btn, "middle") == 0) bnum = 2;
        else if (strcmp(btn, "right") == 0) bnum = 3;
        else {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"unknown_btn\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        if (down) {
            double cps = win_sum(click_win, now, 1000000000ull);
            if (cps >= max_cps) {
                snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"cps_limit\"}\n");
                write_resp(client_fd, resp);
                return;
            }
            win_add(click_win, now, 1.0);
        }
        XTestFakeButtonEvent(dpy, bnum, down ? True : False, CurrentTime);
        XFlush(dpy);
        g_btn_down[bnum] = (uint8_t)(down ? 1 : 0);
        if (audit_fp) {
            fprintf(audit_fp, "{\"ts_ns\":%llu,\"dispatch_ns\":%llu,\"op\":\"mouse_button\",\"btn\":\"%s\",\"down\":%s}\n",
                    (unsigned long long)now, (unsigned long long)gh_mono_ns(), btn, down ? "true" : "false");
        }
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "mouse_move_rel") == 0) {
        double dx = 0.0, dy = 0.0;
        if (!json_get_double(line, "dx", &dx) || !json_get_double(line, "dy", &dy) ||
            !isfinite(dx) || !isfinite(dy)) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"bad_rel_args\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        double dist = hypot(dx, dy);
        double recent = win_sum(mouse_win, now, 1000000000ull);
        if (!isfinite(dist) || recent + dist > max_mouse_px_s) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"mouse_speed_limit\",\"recent\":%.1f}\n", recent);
            write_resp(client_fd, resp);
            return;
        }
        win_add(mouse_win, now, dist);
        int idx = (int)llround(dx);
        int idy = (int)llround(dy);
        XTestFakeRelativeMotionEvent(dpy, idx, idy, CurrentTime);
        XFlush(dpy);
        if (audit_fp) {
            fprintf(audit_fp, "{\"ts_ns\":%llu,\"dispatch_ns\":%llu,\"op\":\"mouse_move_rel\",\"dx\":%d,\"dy\":%d}\n",
                    (unsigned long long)now, (unsigned long long)gh_mono_ns(), idx, idy);
        }
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "mouse_move_abs") == 0) {
        double x = 0.0, y = 0.0;
        if (!json_get_double(line, "x", &x) || !json_get_double(line, "y", &y) ||
            !isfinite(x) || !isfinite(y)) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"bad_abs_args\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        int ix = (int)llround(x);
        int iy = (int)llround(y);
        if (ix < 0) ix = 0;
        if (iy < 0) iy = 0;
        if (ix >= screen_w) ix = screen_w - 1;
        if (iy >= screen_h) iy = screen_h - 1;
        double dist = hypot((double)ix - *last_abs_x, (double)iy - *last_abs_y);
        double recent = win_sum(mouse_win, now, 1000000000ull);
        if (!isfinite(dist) || recent + dist > max_mouse_px_s) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"mouse_speed_limit\",\"recent\":%.1f}\n", recent);
            write_resp(client_fd, resp);
            return;
        }
        win_add(mouse_win, now, dist);
        *last_abs_x = (double)ix;
        *last_abs_y = (double)iy;
        XTestFakeMotionEvent(dpy, DefaultScreen(dpy), ix, iy, CurrentTime);
        XFlush(dpy);
        if (audit_fp) {
            fprintf(audit_fp, "{\"ts_ns\":%llu,\"dispatch_ns\":%llu,\"op\":\"mouse_move_abs\",\"x\":%d,\"y\":%d}\n",
                    (unsigned long long)now, (unsigned long long)gh_mono_ns(), ix, iy);
        }
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    if (strcmp(op, "mouse_scroll") == 0) {
        double delta = 0.0;
        if (!json_get_double(line, "delta", &delta) || !isfinite(delta)) {
            snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"bad_scroll_args\"}\n");
            write_resp(client_fd, resp);
            return;
        }
        int steps = (int)llround(delta);
        if (steps > 10) steps = 10;
        if (steps < -10) steps = -10;
        unsigned int b = steps > 0 ? 4 : 5;
        int n = steps > 0 ? steps : -steps;
        for (int i = 0; i < n; i++) {
            XTestFakeButtonEvent(dpy, b, True, CurrentTime);
            XTestFakeButtonEvent(dpy, b, False, CurrentTime);
        }
        XFlush(dpy);
        if (audit_fp) {
            fprintf(audit_fp, "{\"ts_ns\":%llu,\"dispatch_ns\":%llu,\"op\":\"mouse_scroll\",\"delta\":%d}\n",
                    (unsigned long long)now, (unsigned long long)gh_mono_ns(), steps);
        }
        snprintf(resp, sizeof(resp), "{\"ok\":true,\"ts_ns\":%llu}\n", (unsigned long long)now);
        write_resp(client_fd, resp);
        return;
    }

    snprintf(resp, sizeof(resp), "{\"ok\":false,\"err\":\"unknown_op\"}\n");
    write_resp(client_fd, resp);
}

/* Trusted launcher only, never exposed on the input socket. Let SDL release
 * its EGL context on the render thread before terminating the JVM. */
static int close_window(void) {
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) return 1;
    Window window;
    int revert, sent = 0;
    XGetInputFocus(dpy, &window, &revert);
    if (window != None && window != PointerRoot && window != DefaultRootWindow(dpy)) {
        XEvent event = {0};
        event.xclient.type = ClientMessage;
        event.xclient.window = window;
        event.xclient.message_type = XInternAtom(dpy, "WM_PROTOCOLS", False);
        event.xclient.format = 32;
        event.xclient.data.l[0] = XInternAtom(dpy, "WM_DELETE_WINDOW", False);
        event.xclient.data.l[1] = CurrentTime;
        sent = XSendEvent(dpy, window, False, NoEventMask, &event);
    }
    XCloseDisplay(dpy);
    return sent ? 0 : 1;
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--close-window")) return close_window();
    const char *display_name = getenv("DISPLAY");
    const char *sock_path = NULL;
    const char *audit_path = NULL;
    const char *clock_path = NULL;
    double max_mouse_px_s = 6000.0;
    double max_cps = 25.0;
    int allow_f3 = 1;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--display") == 0 && i + 1 < argc) display_name = argv[++i];
        else if (strcmp(argv[i], "--sock") == 0 && i + 1 < argc) sock_path = argv[++i];
        else if (strcmp(argv[i], "--audit-log") == 0 && i + 1 < argc) audit_path = argv[++i];
        else if (strcmp(argv[i], "--clock") == 0 && i + 1 < argc) clock_path = argv[++i];
        else if (strcmp(argv[i], "--max-mouse-px-s") == 0 && i + 1 < argc) max_mouse_px_s = atof(argv[++i]);
        else if (strcmp(argv[i], "--max-cps") == 0 && i + 1 < argc) max_cps = atof(argv[++i]);
        else if (strcmp(argv[i], "--no-f3") == 0) allow_f3 = 0;
        else {
            fprintf(stderr, "Usage: %s --display :100 --sock /path/input.sock [--clock /path/clock.shm] [--audit-log path] [--no-f3]\n", argv[0]);
            return 2;
        }
    }
    if (!display_name || !sock_path) {
        fprintf(stderr, "Missing --display or --sock\n");
        return 2;
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    Display *dpy = NULL;
    for (int retry = 0; retry < 50 && !g_stop; retry++) {
        dpy = XOpenDisplay(display_name);
        if (dpy) break;
        usleep(100000);
    }
    if (!dpy) {
        fprintf(stderr, "[input_d] Failed to open display %s\n", display_name);
        return 1;
    }
    int ev, er, maj, min;
    if (!XTestQueryExtension(dpy, &ev, &er, &maj, &min)) {
        fprintf(stderr, "[input_d] XTest extension not available on %s\n", display_name);
        return 1;
    }

    unlink(sock_path);
    int srv = socket(AF_UNIX, SOCK_STREAM, 0);
    if (srv < 0) { perror("[input_d] socket"); return 1; }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, sock_path, sizeof(addr.sun_path) - 1);
    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        perror("[input_d] bind");
        return 1;
    }
    chmod(sock_path, 0666);
    if (listen(srv, 16) != 0) {
        perror("[input_d] listen");
        return 1;
    }

    FILE *audit_fp = NULL;
    if (audit_path) {
        audit_fp = fopen(audit_path, "a");
        if (audit_fp) setvbuf(audit_fp, NULL, _IOLBF, 0);
    }

    int clk_fd = -1;
    const GhMatchClock *clk = NULL;
    if (clock_path) {
        clk_fd = open(clock_path, O_RDONLY);
        if (clk_fd >= 0) {
            void *p = mmap(NULL, sizeof(GhMatchClock), PROT_READ, MAP_SHARED, clk_fd, 0);
            if (p != MAP_FAILED) clk = (const GhMatchClock *)p;
        }
    }
    int released_on_cutoff = 0;

    int screen_w = DisplayWidth(dpy, DefaultScreen(dpy));
    int screen_h = DisplayHeight(dpy, DefaultScreen(dpy));
    double last_abs_x = screen_w / 2.0;
    double last_abs_y = screen_h / 2.0;

    WindowTracker mouse_win = {0}, click_win = {0};
    fprintf(stderr, "[input_d] READY display=%s %dx%d sock=%s allow_f3=%d max_px_s=%.0f max_cps=%.0f\n",
            display_name, screen_w, screen_h, sock_path, allow_f3, max_mouse_px_s, max_cps);

    /* Multi-client poll loop (max 16 simultaneous clients) */
    struct pollfd pfds[17];
    char bufs[17][4096];
    size_t blens[17];
    memset(pfds, 0, sizeof(pfds));
    memset(blens, 0, sizeof(blens));
    pfds[0].fd = srv;
    pfds[0].events = POLLIN;
    int nfds = 1;

    while (!g_stop) {
        /* Proactively release held keys/buttons the instant deadline expires even if client stops sending */
        if (clk && !released_on_cutoff) {
            uint32_t cur_phase = GH_PHASE_RUNNING;
            uint64_t now_chk = gh_mono_ns();
            if (check_clock_gate(clk, now_chk, &cur_phase) > 0) {
                release_all_inputs(dpy);
                released_on_cutoff = 1;
                if (audit_fp) {
                    fprintf(audit_fp, "{\"ts_ns\":%llu,\"op\":\"budget_cutoff_release_all\",\"phase\":%u}\n",
                            (unsigned long long)now_chk, cur_phase);
                }
            }
        }

        int r = poll(pfds, (nfds_t)nfds, 50);
        if (r < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (r == 0) continue;

        if (pfds[0].revents & POLLIN) {
            int cfd = accept(srv, NULL, NULL);
            if (cfd >= 0) {
                if (nfds < 17) {
                    int flags = fcntl(cfd, F_GETFL, 0);
                    if (flags >= 0) fcntl(cfd, F_SETFL, flags | O_NONBLOCK);
                    pfds[nfds].fd = cfd;
                    pfds[nfds].events = POLLIN;
                    pfds[nfds].revents = 0;
                    blens[nfds] = 0;
                    nfds++;
                } else {
                    close(cfd);
                }
            }
        }

        for (int i = 1; i < nfds; i++) {
            if (!(pfds[i].revents & (POLLIN | POLLHUP | POLLERR))) continue;
            ssize_t n = read(pfds[i].fd, bufs[i] + blens[i], sizeof(bufs[i]) - 1 - blens[i]);
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
                continue;
            }
            if (n <= 0) {
                close(pfds[i].fd);
                pfds[i] = pfds[nfds - 1];
                memcpy(bufs[i], bufs[nfds - 1], blens[nfds - 1]);
                blens[i] = blens[nfds - 1];
                nfds--;
                i--;
                continue;
            }
            blens[i] += (size_t)n;
            bufs[i][blens[i]] = '\0';

            char *start = bufs[i];
            char *nl = NULL;
            while ((nl = strchr(start, '\n')) != NULL) {
                *nl = '\0';
                if (nl > start) {
                    handle_command(dpy, pfds[i].fd, start, audit_fp,
                                   &mouse_win, &click_win, max_mouse_px_s, max_cps, allow_f3,
                                   screen_w, screen_h, &last_abs_x, &last_abs_y,
                                   clk, &released_on_cutoff);
                }
                start = nl + 1;
            }
            size_t rem = strlen(start);
            if (rem > 0 && start != bufs[i]) memmove(bufs[i], start, rem);
            blens[i] = rem;
            if (blens[i] >= sizeof(bufs[i]) - 2) blens[i] = 0; /* drop oversized junk line */
        }
    }

    release_all_inputs(dpy);
    if (clk) munmap((void *)clk, sizeof(GhMatchClock));
    if (clk_fd >= 0) close(clk_fd);
    for (int i = 1; i < nfds; i++) close(pfds[i].fd);
    close(srv);
    unlink(sock_path);
    if (audit_fp) fclose(audit_fp);
    XCloseDisplay(dpy);
    return 0;
}
