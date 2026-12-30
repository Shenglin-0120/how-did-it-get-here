CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -std=gnu11 -D_GNU_SOURCE

all: capture_d audio_d input_d

capture_d: capture_d.c gethere_ipc.h
	$(CC) $(CFLAGS) -o $@ $< -lX11 -lXext -lXfixes -lm

audio_d: audio_d.c gethere_ipc.h
	$(CC) $(CFLAGS) -o $@ $< -lpulse-simple -lpulse -lm

input_d: input_d.c gethere_ipc.h
	$(CC) $(CFLAGS) -o $@ $< -lX11 -lXtst -lm

clean:
	rm -f capture_d audio_d input_d

.PHONY: all clean
