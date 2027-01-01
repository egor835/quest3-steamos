#define KEEP_PART
#include "keep.c"
#include <sys/syscall.h>

enum { ERASE = 10, WRITE = 11, HOME = 12, MENU = 13 };
struct answer { uint32_t magic, error; uint64_t bytes; } __attribute__((packed));

static char start_partition[16];
static int changed;

static char *label_of(const char *device, char *out, size_t room)
{
	char info[1024], *label = strstr(text(device, "uevent", info, sizeof info), "PARTNAME=");

	out[0] = 0;
	if (label) { label += 9; label[strcspn(label, "\n")] = 0; snprintf(out, room, "%s", label); }
	return out;
}

static int allowed(const char *device)
{
	static char names[512][16];
	char label[64], other[64];
	int n, same_name = 0;

	if (!plain_name(device)) return 0;
	label_of(device, label, sizeof label);
	if (strcmp(label, "userdata") && strcmp(label, "metadata") && strcmp(label, start_partition)) return 0;
	n = devices(names, 512);
	for (int i = 0; i < n; i++) same_name += !strcmp(label_of(names[i], other, sizeof other), label);
	return same_name == 1;
}

static int set_lock(const char *device, int yes)
{
	char path[256];
	int f, bad;

	if (!real) return 1;
	snprintf(path, sizeof path, "%s/%s", dev, device);
	if ((f = open(path, O_RDONLY | O_CLOEXEC)) < 0) return 0;
	bad = ioctl(f, BLKROSET, &yes);
	close(f);
	return !bad && locked(device) == yes;
}

static uint64_t size_of(const char *device)
{
	char size[32];
	return strtoull(text(device, "size", size, sizeof size), NULL, 10) * 512;
}

static int take(int s, void *data, size_t size)
{
	for (char *p = data; size;) {
		ssize_t n = recv(s, p, size, 0);
		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) return 0;
		p += n; size -= n;
	}
	return 1;
}

static void reply(int s, int error, uint64_t bytes)
{
	struct answer answer = { MAGIC, error, bytes };
	put(s, &answer, sizeof answer);
}

static void hear_out(int s)
{
	static char rest[1 << 16];
	shutdown(s, SHUT_WR);
	while (recv(s, rest, sizeof rest, 0) > 0) ;
}

static int open_to_write(const struct request *request)
{
	char path[256];

	if (!allowed(request->device) || request->from % PAGE || request->count % PAGE || request->from > size_of(request->device) || request->count > size_of(request->device) - request->from) return -EINVAL;
	if (!set_lock(request->device, 0)) return -EPERM;
	snprintf(path, sizeof path, "%s/%s", dev, request->device);
	int f = open(path, O_RDWR | O_CLOEXEC | (real ? O_DIRECT | O_EXCL : 0));
	if (f < 0) { int why = errno; set_lock(request->device, 1); return -why; }
	return f;
}

static int close_after(const struct request *request, int f, int error)
{
	if (fsync(f) && !error) error = errno;
	close(f);
	if (!set_lock(request->device, 1) && !error) error = EPERM;
	return error;
}

static void erase(int s, const struct request *request)
{
	char label[64];
	int f, error = 0;
	uint64_t done = 0;

	if (strcmp(label_of(request->device, label, sizeof label), "userdata") || request->from || request->count != size_of(request->device)) { reply(s, EINVAL, 0); return; }
	if ((f = open_to_write(request)) < 0) { reply(s, -f, 0); return; }
	changed = 1;
	while (!error && done < request->count) {
		uint64_t part[2] = { done, request->count - done < (4ull << 30) ? request->count - done : 4ull << 30 };
		if (real ? ioctl(f, BLKDISCARD, part) : fallocate(f, 3, part[0], part[1])) error = errno;
		else done += part[1];
	}
	reply(s, close_after(request, f, error), done);
}

static void write_pieces(int s, const struct request *request)
{
	static uint8_t map[PAGES], small[PIECE];
	uint8_t *data = ring[0].data;
	uint64_t at = request->from, end = request->from + request->count;
	int f = open_to_write(request), error = 0;

	if (f < 0) { reply(s, -f, 0); hear_out(s); return; }
	for (;;) {
		struct head head;
		uint32_t pages, used = 0;

		if (!take(s, &head, sizeof head) || head.magic != MAGIC) { error = EPROTO; break; }
		if (!head.size) break;
		pages = head.size / PAGE;
		if (head.size > PIECE || head.size % PAGE || head.from % PAGE || head.from < at || head.from + head.size > end || head.length < pages || head.length > pages + head.size) { error = EPROTO; break; }
		if (!take(s, map, pages) || !take(s, small, head.length - pages)) { error = EPROTO; break; }
		for (uint32_t i = 0; i < pages; i++) used += map[i] == 1;
		if (pages + used * PAGE != head.length || crc32_of(crc32_of(0, map, pages), small, used * PAGE) != head.crc) { error = EBADMSG; break; }
		used = 0;
		for (uint32_t i = 0; i < pages; i++) {
			if (map[i] == 1) memcpy(data + i * PAGE, small + PAGE * used++, PAGE);
			else memset(data + i * PAGE, map[i] ? 0xff : 0, PAGE);
		}
		changed = 1;
		for (uint32_t done = 0; done < head.size;) {
			ssize_t n = pwrite(f, data + done, head.size - done, head.from + done);
			if (n < 0 && errno == EINTR) continue;
			if (n <= 0) { error = n ? errno : EIO; break; }
			done += n;
		}
		if (error) break;
		at = head.from + head.size;
	}
	error = close_after(request, f, error);
	reply(s, error, at - request->from);
	if (error) hear_out(s);
}

int main(int argc, char **argv)
{
	int l, safe, menu = -1;

	if (argc == 3 && !strcmp(argv[1], "only")) {
		static char names[512][16];
		char label[64];
		int n = devices(names, 512), opened = 0;

		if (!lock_all()) return 1;
		for (int i = 0; i < n; i++) if (!strcmp(label_of(names[i], label, sizeof label), argv[2])) { if (opened++ || !set_lock(names[i], 0)) return 1; puts(names[i]); }
		return opened != 1;
	}
	if ((argc != 4 && argc != 6) || (strcmp(argv[3], "a") && strcmp(argv[3], "b"))) { fprintf(stderr, "usage: q3put <interface> <port> <a|b> [<sys folder> <dev folder>]\n       q3put only <partition>\n"); return 2; }
	if (argc == 6) { real = 0; sys = argv[4]; dev = argv[5]; }
	snprintf(start_partition, sizeof start_partition, "boot_%s", argv[3]);
	safe = lock_all();
	for (int i = 0; i < BUFFERS; i++) if (posix_memalign((void **)&ring[i].data, PAGE, PIECE)) return 1;
	if ((l = door(argv[1], atoi(argv[2]))) < 0) { perror("quest3-put"); return 1; }
	while (menu < 0) {
		struct pollfd wait = { l, POLLIN, 0 };
		struct timeval limit = { 60, 0 };
		struct request request;
		int s, one = 1;

		if (poll(&wait, 1, PATIENCE * 1000) == 0) { menu = changed; break; }
		if ((s = accept4(l, NULL, NULL, SOCK_CLOEXEC)) < 0) continue;
		setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
		setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
		setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
		if (recv(s, &request, sizeof request, MSG_WAITALL) == sizeof request && !memcmp(request.magic, "Q3KEEP01", 8)) {
			request.device[sizeof request.device - 1] = 0;
			if (request.kind == LIST) { safe = lock_all(); list(s); }
			else if (request.kind == LOG) send_log(s);
			else if (request.kind == READ && safe) send_partition(s, &request);
			else if (request.kind == ERASE) { if (safe) erase(s, &request); else reply(s, EPERM, 0); }
			else if (request.kind == WRITE) { if (safe) write_pieces(s, &request); else { reply(s, EPERM, 0); hear_out(s); } }
			else if (request.kind == HOME) menu = 0;
			else if (request.kind == MENU) menu = 1;
		}
		shutdown(s, SHUT_WR);
		close(s);
	}
	if (real) {
		sync();
		sleep(1);
		if (menu) syscall(SYS_reboot, 0xfee1dead, 672274793, 0xa1b2c3d4, "bootloader");
		reboot(RB_AUTOBOOT);
	}
	return menu ? 3 : 0;
}
