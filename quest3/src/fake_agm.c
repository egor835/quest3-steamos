#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
struct aif { char name[32]; uint32_t direction; };
static const char *names[] = { "SOMETHING", "TDM-LPAIF_WSA-RX-PRIMARY", "MI2S-LPAIF-RX-PRIMARY", "CODEC_DMA-LPAIF_RXTX-TX-3" };
static int opened[200], connected[200];
static uint32_t peak[200], written[200];
static void tell(const char *what, uint32_t a, const uint32_t *k)
{
	FILE *f = fopen(getenv("FAKE_LOG"), "a");
	fprintf(f, "%s %u", what, a);
	if (k) for (uint32_t i = 0; i < k[0]; i++) fprintf(f, " %x=%x", k[1 + 2 * i], k[2 + 2 * i]);
	fprintf(f, "\n"); fclose(f);
}
int agm_init(void) { tell("init", 0, 0); return 0; }
int agm_get_aif_info_list(struct aif *l, size_t *n) { if (l) for (int i = 0; i < 4; i++) { strcpy(l[i].name, names[i]); l[i].direction = i == 3 ? 2 : 1; } *n = 4; return 0; }
int agm_aif_set_media_config(uint32_t id, uint32_t *m) { char t[64]; snprintf(t, sizeof t, "device %u:%u:%u", m[0], m[1], m[2]); tell(t, id, 0); return 0; }
int agm_aif_set_metadata(uint32_t id, uint32_t n, uint32_t *k) { tell("device-keys", id, k); return 0; }
int agm_session_set_metadata(uint32_t s, uint32_t n, uint32_t *k) { tell("keys", s, k); return 0; }
int agm_session_aif_set_metadata(uint32_t s, uint32_t id, uint32_t n, uint32_t *k) { tell("both", id, k); return 0; }
int agm_session_aif_connect(uint32_t s, uint32_t id, bool on) { connected[s] = id; return 0; }
int agm_session_open(uint32_t s, int mode, uint64_t *h) { if (opened[s]) return -16; if (s == 101 && getenv("FAKE_NO_MIC")) return -22; if (connected[s] == 2 && getenv("FAKE_NO_PHONES")) return -22; opened[s] = 1; *h = s; tell("open", s, 0); return 0; }
int agm_session_set_config(uint64_t h, uint32_t *c, uint32_t *m, uint32_t *b) { return c[0] == (h == 101 ? 2 : 1) ? 0 : -22; }
int agm_session_prepare(uint64_t h) { return 0; }
int agm_session_start(uint64_t h) { return 0; }
int agm_session_stop(uint64_t h) { return 0; }
int agm_session_close(uint64_t h) { char t[64]; opened[h] = 0; snprintf(t, sizeof t, "close peak %u pieces %u session", peak[h], written[h]); tell(t, h, 0); peak[h] = written[h] = 0; return 0; }
int agm_session_write(uint64_t h, int16_t *p, size_t *n)
{
	for (size_t i = 0; i < *n / 2; i++) { uint32_t v = abs(p[i]); if (v > peak[h]) peak[h] = v; }
	written[h]++; struct timespec t = { 0, 20000000 }; nanosleep(&t, 0); return 0;
}
int agm_session_read(uint64_t h, int16_t *p, size_t *n)
{
	if (getenv("FAKE_DEAF")) for (;;) sleep(1);
	static unsigned at; for (size_t i = 0; i < *n / 2; i++) p[i] = (at++ / 24) % 2 ? 1000 : -1000;
	struct timespec t = { 0, 20000000 }; nanosleep(&t, 0); return 0;
}
