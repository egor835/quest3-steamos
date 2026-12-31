#ifdef __ANDROID__
#include <android/log.h>
#endif
#include <dlfcn.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "loud.h"

enum { FRAMES = 960, QUIET = 150, PLAY = 100, LISTEN = 101 };
#define QUIET_LEVEL 0.1f
#define PHONES_LEVEL 0.2f
#define MIC_GAIN 8.0f

struct media { uint32_t rate, channels, format, data_format; };
struct aif { char name[32]; uint32_t direction; };
struct buffers { uint32_t count; size_t size, metadata; };

static struct {
	int (*init)(void), (*list)(struct aif *, size_t *), (*aif_media)(uint32_t, struct media *), (*aif_keys)(uint32_t, uint32_t, void *);
	int (*keys)(uint32_t, uint32_t, void *), (*pair_keys)(uint32_t, uint32_t, uint32_t, void *), (*connect)(uint32_t, uint32_t, bool), (*open)(uint32_t, int, uint64_t *);
	int (*config)(uint64_t, void *, struct media *, struct buffers *), (*prepare)(uint64_t), (*start)(uint64_t), (*stop)(uint64_t), (*close)(uint64_t);
	int (*write)(uint64_t, void *, size_t *), (*read)(uint64_t, void *, size_t *);
} agm;

struct line {
	const char *title, *name;
	uint32_t session, direction;
	struct media stream, device;
	uint32_t keys[8], device_keys[6], pair_keys[8];
	uint32_t id;
	uint64_t handle;
};
static struct line speakers = { "speakers", "TDM-LPAIF_WSA-RX-PRIMARY", PLAY, 1, { 48000, 2, 2, 1 }, { 48000, 2, 5, 1 },
	{ 2, 0xA1000000, 0xA100000E, 0xAB000000, 1 }, { 1, 0xA2000000, 0xA2000001 }, { 2, 0xA2000000, 0xA2000001, 0xAC000000, 0xAC000002 }, 0, 0 };
static struct line phones = { "headphone socket", "MI2S-LPAIF-RX-PRIMARY", PLAY, 1, { 48000, 2, 2, 1 }, { 48000, 2, 2, 1 },
	{ 2, 0xA1000000, 0xA100000E, 0xAB000000, 1 }, { 1, 0xA2000000, 0xA2000002 }, { 2, 0xA2000000, 0xA2000002, 0xAC000000, 0xAC000002 }, 0, 0 };
static struct line mic = { "microphone", "CODEC_DMA-LPAIF_RXTX-TX-3", LISTEN, 2, { 48000, 1, 2, 1 }, { 48000, 1, 2, 1 },
	{ 1, 0xB1000000, 0xB1000009 }, { 1, 0xA3000000, 0xA3000004 }, { 0 }, 0, 0 };
static struct aif list[256];
static size_t listed;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static const char *folder = "/dev/shm/q3s-audio";
static const struct media mic_ways[] = { { 48000, 3, 3, 1 }, { 48000, 3, 2, 1 }, { 48000, 1, 2, 1 } };

static bool set(const char *name)
{
	char path[256];
	snprintf(path, sizeof path, "%s/%s", folder, name);
	return !access(path, F_OK);
}
static bool failed(const char *name)
{
	char path[256];
	struct stat info;
	snprintf(path, sizeof path, "%s/%s.failed", folder, name);
	return !stat(path, &info) && info.st_size >= 3;
}
static void works(const char *name)
{
	char path[256];
	snprintf(path, sizeof path, "%s/%s.failed", folder, name);
	unlink(path);
}
static void trying(const char *name)
{
	char path[256];
	snprintf(path, sizeof path, "%s/%s.failed", folder, name);
	int file = open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (file < 0) return;
	if (write(file, "x", 1) != 1) printf("error: %s\n", path);
	close(file);
}
static void gave_up(const char *name)
{
	if (failed(name)) printf("error: %s is left out from now on\n", name);
}
static double now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec * 1e-9;
}
static bool load(void)
{
	void *library = dlopen("libagm.so", RTLD_NOW);
	if (!library) { printf("error: %s\n", dlerror()); return false; }
	const struct { const char *name; void *place; } all[] = {
		{ "agm_init", &agm.init }, { "agm_get_aif_info_list", &agm.list }, { "agm_aif_set_media_config", &agm.aif_media }, { "agm_aif_set_metadata", &agm.aif_keys },
		{ "agm_session_set_metadata", &agm.keys }, { "agm_session_aif_set_metadata", &agm.pair_keys }, { "agm_session_aif_connect", &agm.connect }, { "agm_session_open", &agm.open },
		{ "agm_session_set_config", &agm.config }, { "agm_session_prepare", &agm.prepare }, { "agm_session_start", &agm.start }, { "agm_session_stop", &agm.stop },
		{ "agm_session_close", &agm.close }, { "agm_session_write", &agm.write }, { "agm_session_read", &agm.read } };
	for (size_t i = 0; i < sizeof all / sizeof *all; i++) {
		void *found = dlsym(library, all[i].name);
		if (!found) { printf("error: no %s\n", all[i].name); return false; }
		memcpy(all[i].place, &found, sizeof found);
	}
	int r = agm.init();
	if (!r) r = agm.list(NULL, &listed);
	if (listed > 256) listed = 256;
	if (!r) r = agm.list(list, &listed);
	if (r) printf("error: the sound library did not start (%d)\n", r);
	return !r;
}
static void close_line(struct line *l)
{
	if (!l->handle) return;
	pthread_mutex_lock(&lock);
	agm.stop(l->handle);
	agm.close(l->handle);
	l->handle = 0;
	pthread_mutex_unlock(&lock);
}
static bool open_line(struct line *l)
{
	static const char *const steps[] = { "device", "device keys", "keys", "both", "connect", "open", "config", "prepare", "start" };
	uint8_t config[1024] = { 0 };
	struct buffers buffers = { 4, FRAMES * 2 * l->stream.channels, 0 };
	bool found = false;
	for (size_t i = 0; i < listed; i++) if (!strcmp(list[i].name, l->name)) { l->id = i; found = true; }
	if (!found) { printf("error: %s: %s is not there\n", l->title, l->name); return false; }
	if (list[l->id].direction != l->direction) printf("error: %s: direction %u, expected %u\n", l->title, list[l->id].direction, l->direction);
	memcpy(config, &l->direction, 4);
	pthread_mutex_lock(&lock);
	int step = 0, r = agm.aif_media(l->id, &l->device);
	if (!r) { step++; r = agm.aif_keys(l->id, sizeof l->device_keys, l->device_keys); }
	if (!r) { step++; r = agm.keys(l->session, sizeof l->keys, l->keys); }
	if (!r) { step++; r = l->pair_keys[0] ? agm.pair_keys(l->session, l->id, sizeof l->pair_keys, l->pair_keys) : 0; }
	if (!r) { step++; r = agm.connect(l->session, l->id, true); }
	if (!r) { step++; r = agm.open(l->session, 0, &l->handle); }
	if (!r) { step++; r = agm.config(l->handle, config, &l->stream, &buffers); }
	if (!r) { step++; r = agm.prepare(l->handle); }
	if (!r) { step++; r = agm.start(l->handle); }
	pthread_mutex_unlock(&lock);
	if (r) { printf("error: %s: %s failed (%d)\n", l->title, steps[step], r); close_line(l); return false; }
	printf("now: %s, %u channels, format %u\n", l->title, l->device.channels, l->device.format);
	return true;
}
static volatile bool listening, broken;
static volatile double heard;
static void *listen_thread(void *arg)
{
	int16_t sound[FRAMES];
	uint64_t blocks = 0, lost = 0;
	double power = 0; float peak = 0, before = 0;
	(void)arg;
	while (read(3, sound, sizeof sound) > 0) {}
	trying("mic");
	size_t way = 0;
	for (; way < sizeof mic_ways / sizeof *mic_ways; way++) {
		mic.device = mic_ways[way];
		if (open_line(&mic)) break;
	}
	if (way == sizeof mic_ways / sizeof *mic_ways) { gave_up("mic"); broken = true; listening = false; return NULL; }
	heard = now();
	while (set("mic")) {
		size_t size = sizeof sound;
		int r = agm.read(mic.handle, sound, &size);
		if (r || !size) { printf("error: the microphone gives nothing (%d, %zu)\n", r, size); if (blocks) trying("mic"); gave_up("mic"); broken = true; break; }
		if (!blocks) works("mic");
		heard = now();
		for (size_t i = 0; i < size / 2; i++) {
			float x = sound[i] / 32768.0f, y = x - before;
			before += y * 0.01f;
			peak = fmaxf(peak, fabsf(y)); power += y * y;
			y *= MIC_GAIN;
			sound[i] = (int16_t)(32000 * (y / sqrtf(1 + y * y)));
		}
		if (write(3, sound, size) != (ssize_t)size) lost++;
		blocks++;
	}
	heard = 0;
	close_line(&mic);
	printf("loudness: microphone %.1f s, peak %.4f, average %.5f, %llu of %llu pieces not taken\n", blocks / 50.0, peak, blocks ? sqrt(power / (blocks * FRAMES)) : 0, (unsigned long long)lost, (unsigned long long)blocks);
	listening = false;
	return NULL;
}
int main(int argc, char **argv)
{
	if (argc > 1) folder = argv[1];
	setvbuf(stdout, NULL, _IONBF, 0);
#ifdef __ANDROID__
	__android_log_set_logger(__android_log_stderr_logger);
#endif
	fcntl(3, F_SETFL, fcntl(3, F_GETFL) | O_NONBLOCK);
	struct pollfd more = { STDIN_FILENO, POLLIN, 0 };
	if (!geteuid()) mlockall(MCL_CURRENT | MCL_FUTURE);
	while (poll(&more, 1, 200) <= 0 && !(set("mic") && !failed("mic"))) {}
	if (!load()) return 1;

	static int16_t pcm[FRAMES * 2];
	static struct loud loud;
	struct line *out = NULL;
	bool no_phones = false, first = false;
	int quiet = 0, idle = 0, refused = 0, sent = 0;
	loud_start(&loud);
	pthread_attr_t small;
	pthread_attr_init(&small);
	pthread_attr_setstacksize(&small, 256 * 1024);
	while (idle < 60) {
		if (heard && now() - heard > 3) {
			printf("error: the microphone is silent since 3 s\n");
			gave_up("mic");
			return 1;
		}
		if (!listening && !broken && set("mic") && !failed("mic")) {
			pthread_t thread;
			listening = true;
			if (pthread_create(&thread, &small, listen_thread, NULL)) {
				printf("error: no thread for the microphone\n");
				listening = false;
				broken = true;
			} else pthread_detach(thread);
		}
		if (!out && poll(&more, 1, 50) <= 0) { idle = listening ? 0 : idle + 1; continue; }
		idle = 0;
		struct line *want = !no_phones && set("headphones") && !failed("headphones") ? &phones : &speakers;
		if (out != want) {
			if (out) close_line(out);
			out = NULL;
			if (want == &phones) trying("headphones");
			if (!open_line(want)) {
				if (want != &phones) { sleep(1); return 1; }
				gave_up("headphones");
				no_phones = true;
				continue;
			}
			out = want;
			first = true;
		}
		size_t got = 0;
		ssize_t c = 1;
		memset(pcm, 0, sizeof pcm);
		while (got < sizeof pcm && poll(&more, 1, 10) > 0 && (c = read(STDIN_FILENO, (char *)pcm + got, sizeof pcm - got)) > 0) got += c;
		quiet = got ? 0 : quiet + 1;
		if (c <= 0) break;
		if (quiet > QUIET) { close_line(out); out = NULL; quiet = 0; continue; }
		if (out == &phones) for (int i = 0; i < FRAMES * 2; i++) pcm[i] *= PHONES_LEVEL;
		else if (set("quiet")) for (int i = 0; i < FRAMES * 2; i++) pcm[i] *= QUIET_LEVEL;
		else for (int i = 0; i < FRAMES * 2; i += LOUD_STEP * 2) loud_step(&loud, pcm + i);
		size_t size = sizeof pcm;
		if (agm.write(out->handle, pcm, &size)) refused++;
		else if (first && out == &phones) works("headphones");
		first = false;
		sent++;
		if (refused > 25) { printf("error: the audio processor refuses the sound\n"); break; }
	}
	if (out) close_line(out);
	printf("loudness: %d of %d pieces refused, peak %.2f, heat at most %.4f of %.4f\n", refused, sent, loud.peak, loud.heat_max, LOUD_HEAT);
	for (int i = 0; listening && i < 20; i++) usleep(50000);
	return refused > 25;
}
