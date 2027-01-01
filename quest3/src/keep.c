#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <net/if.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/klog.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifdef __ARM_FEATURE_CRC32
#include <arm_acle.h>
#endif

enum { PAGE = 4096, PIECE = 1 << 20, PAGES = PIECE / PAGE, BUFFERS = 8, PATIENCE = 300 };
enum { LIST = 1, READ = 2, LOG = 3, END = 4 };
static const uint32_t MAGIC = 0x334b5031;

struct request { char magic[8]; uint32_t kind, unused; char device[32]; uint64_t from, count; } __attribute__((packed));
struct head { uint32_t magic, error; uint64_t from, size; uint32_t length, crc; } __attribute__((packed));
struct buffer { uint8_t *data; uint64_t from; uint32_t size; int error, full; };

static const char *sys = "/sys/class/block", *dev = "/dev";
static int real = 1;

static uint32_t crc32_of(uint32_t crc, const uint8_t *data, size_t size)
{
	crc = ~crc;
#ifdef __ARM_FEATURE_CRC32
	for (; size >= 8; size -= 8, data += 8) { uint64_t word; memcpy(&word, data, 8); crc = __crc32d(crc, word); }
	for (; size; size--) crc = __crc32b(crc, *data++);
#else
	static uint32_t table[256];
	if (!table[1])
		for (uint32_t i = 0; i < 256; i++) {
			uint32_t value = i;
			for (int bit = 0; bit < 8; bit++) value = value >> 1 ^ (value & 1 ? 0xedb88320u : 0);
			table[i] = value;
		}
	for (; size; size--) crc = table[(crc ^ *data++) & 255] ^ crc >> 8;
#endif
	return ~crc;
}

static int put(int s, const void *data, size_t size)
{
	for (const char *p = data; size;) {
		ssize_t n = send(s, p, size, MSG_NOSIGNAL);
		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) return 0;
		p += n; size -= n;
	}
	return 1;
}

static int plain_name(const char *name)
{
	size_t n = strlen(name);
	if (n < 3 || n > 15 || strncmp(name, "sd", 2)) return 0;
	for (size_t i = 0; i < n; i++) if (!isalnum((unsigned char)name[i])) return 0;
	return 1;
}

static char *text(const char *device, const char *file, char *out, size_t room)
{
	char path[256];
	int f;
	ssize_t n = 0;

	snprintf(path, sizeof path, "%s/%s/%s", sys, device, file);
	if ((f = open(path, O_RDONLY | O_CLOEXEC)) >= 0) { n = read(f, out, room - 1); close(f); }
	out[n > 0 ? n : 0] = 0;
	return out;
}

static int locked(const char *device)
{
	char value[16];
	return text(device, "ro", value, sizeof value)[0] == '1';
}

static int devices(char names[][16], int room)
{
	DIR *folder = opendir(sys);
	struct dirent *entry;
	int n = 0;

	if (!folder) return 0;
	while ((entry = readdir(folder)) && n < room)
		if (plain_name(entry->d_name)) strcpy(names[n++], entry->d_name);
	closedir(folder);
	qsort(names, n, 16, (int (*)(const void *, const void *))strcmp);
	return n;
}

static int lock_all(void)
{
	static char names[512][16];
	int n = devices(names, 512), bad = 0;

	for (int i = 0; i < n; i++) {
		char path[256];
		int f, yes = 1;

		snprintf(path, sizeof path, "%s/%s", dev, names[i]);
		if (real && (f = open(path, O_RDONLY | O_CLOEXEC)) >= 0) { (void)!ioctl(f, BLKROSET, &yes); close(f); }
		if (!locked(names[i])) { fprintf(stderr, "quest3-keep: %s is not locked\n", names[i]); bad++; }
	}
	fprintf(stderr, "quest3-keep: %d disks and partitions, %d of them can be written\n", n, bad);
	return n && !bad;
}

static void list(int s)
{
	static char names[512][16];
	int n = devices(names, 512);

	for (int i = 0; i < n; i++) {
		char line[256], info[1024], size[32], *label;
		int length;

		label = strstr(text(names[i], "uevent", info, sizeof info), "PARTNAME=");
		if (label) { label += 9; label[strcspn(label, "\n")] = 0; }
		length = snprintf(line, sizeof line, "%s\t%s\t%llu\t%d\n", names[i], label ? label : "", strtoull(text(names[i], "size", size, sizeof size), NULL, 10) * 512, locked(names[i]));
		if (!put(s, line, length)) return;
	}
}

static struct buffer ring[BUFFERS];
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t change = PTHREAD_COND_INITIALIZER;
static int source, stop;
static uint64_t next, last;

static void *fill(void *nothing)
{
	for (int at = 0;; at = (at + 1) % BUFFERS) {
		struct buffer *b = &ring[at];

		pthread_mutex_lock(&lock);
		while (b->full && !stop) pthread_cond_wait(&change, &lock);
		pthread_mutex_unlock(&lock);
		if (stop) return nothing;
		b->from = next; b->error = 0;
		b->size = last - next < PIECE ? last - next : PIECE;
		for (uint32_t done = 0; done < b->size;) {
			ssize_t n = pread(source, b->data + done, b->size - done, b->from + done);
			if (n < 0 && errno == EINTR) continue;
			if (n <= 0) { b->error = n ? errno : EIO; break; }
			done += n;
		}
		next += b->size;
		pthread_mutex_lock(&lock);
		b->full = 1;
		pthread_cond_broadcast(&change);
		pthread_mutex_unlock(&lock);
		if (!b->size || b->error) return nothing;
	}
}

static int same(const uint8_t *page, uint8_t value)
{
	return page[0] == value && !memcmp(page, page + 1, PAGE - 1);
}

static void send_pieces(int s)
{
	static uint8_t map[PAGES], small[PIECE];
	struct head zeros = { MAGIC, 0, 0, 0, 0, 0 };

	for (int at = 0;; at = (at + 1) % BUFFERS) {
		struct buffer *b = &ring[at];
		struct head head;
		uint32_t pages, used = 0, plain = 0, length = 0;
		int go;

		pthread_mutex_lock(&lock);
		while (!b->full) pthread_cond_wait(&change, &lock);
		pthread_mutex_unlock(&lock);
		pages = b->size / PAGE;
		for (uint32_t i = 0; i < pages && !b->error; i++) {
			const uint8_t *page = b->data + i * PAGE;
			map[i] = same(page, 0) ? 0 : same(page, 0xff) ? 2 : 1;
			plain += !map[i];
			if (map[i] == 1) memcpy(small + PAGE * used++, page, PAGE);
		}
		if (b->size && !b->error && plain == pages) {
			if (!zeros.size) zeros.from = b->from;
			zeros.size += b->size;
			go = zeros.size < (64u << 20) || put(s, &zeros, sizeof zeros);
			if (zeros.size >= (64u << 20)) zeros.size = 0;
		} else {
			go = !zeros.size || put(s, &zeros, sizeof zeros);
			zeros.size = 0;
			if (b->size && !b->error) length = pages + used * PAGE;
			head = (struct head){ MAGIC, b->error, b->from, b->error ? 0 : b->size, length, length ? crc32_of(crc32_of(0, map, pages), small, used * PAGE) : 0 };
			go = go && put(s, &head, sizeof head) && (!length || (put(s, map, pages) && put(s, small, used * PAGE)));
			if (!b->size || b->error) go = 0;
		}
		pthread_mutex_lock(&lock);
		b->full = 0;
		if (!go) stop = 1;
		pthread_cond_broadcast(&change);
		pthread_mutex_unlock(&lock);
		if (!go) return;
	}
}

static void send_partition(int s, const struct request *request)
{
	struct head problem = { MAGIC, EINVAL, 0, 0, 0, 0 };
	char path[256], size[32];
	uint64_t whole;
	pthread_t reader;

	if (!plain_name(request->device) || !locked(request->device)) { problem.error = EPERM; put(s, &problem, sizeof problem); return; }
	whole = strtoull(text(request->device, "size", size, sizeof size), NULL, 10) * 512;
	if (request->from % PAGE || request->count % PAGE || request->from > whole || request->count > whole - request->from) { put(s, &problem, sizeof problem); return; }
	snprintf(path, sizeof path, "%s/%s", dev, request->device);
	if ((source = open(path, O_RDONLY | O_CLOEXEC | (real ? O_DIRECT : 0))) < 0) { problem.error = errno; put(s, &problem, sizeof problem); return; }
	next = request->from; last = request->from + request->count; stop = 0;
	for (int i = 0; i < BUFFERS; i++) ring[i].full = 0;
	if (!pthread_create(&reader, NULL, fill, NULL)) { send_pieces(s); pthread_join(reader, NULL); }
	close(source);
}

static void send_log(int s)
{
	static char records[1 << 20];
	int n = klogctl(3, records, sizeof records);
	if (n > 0) put(s, records, n);
}

static int door(const char *interface, int port)
{
	struct sockaddr_in6 a = { .sin6_family = AF_INET6, .sin6_port = htons(port) };
	struct sockaddr_in here = { .sin_family = AF_INET, .sin_addr = { htonl(INADDR_LOOPBACK) } };
	socklen_t size = sizeof here;
	int one = 1, l = socket(real ? AF_INET6 : AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);

	setsockopt(l, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
	if (real && setsockopt(l, SOL_SOCKET, SO_BINDTODEVICE, interface, strlen(interface) + 1)) return -1;
	if (bind(l, real ? (void *)&a : (void *)&here, real ? sizeof a : sizeof here) || listen(l, 2)) return -1;
	if (!real) { getsockname(l, (void *)&here, &size); printf("%d\n", ntohs(here.sin_port)); fflush(stdout); }
	return l;
}

#ifndef KEEP_PART
int main(int argc, char **argv)
{
	int l, safe;

	if (argc != 3 && argc != 5) { fprintf(stderr, "usage: q3keep <interface> <port> [<sys folder> <dev folder>]\n"); return 2; }
	if (argc == 5) { real = 0; sys = argv[3]; dev = argv[4]; }
	safe = lock_all();
	for (int i = 0; i < BUFFERS; i++) if (posix_memalign((void **)&ring[i].data, PAGE, PIECE)) return 1;
	if ((l = door(argv[1], atoi(argv[2]))) < 0) { perror("quest3-keep"); return 1; }
	for (;;) {
		struct pollfd wait = { l, POLLIN, 0 };
		struct timeval limit = { 60, 0 };
		struct request request;
		int s, one = 1;

		if (poll(&wait, 1, PATIENCE * 1000) == 0) break;
		if ((s = accept4(l, NULL, NULL, SOCK_CLOEXEC)) < 0) continue;
		setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
		setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
		setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
		if (recv(s, &request, sizeof request, MSG_WAITALL) == sizeof request && !memcmp(request.magic, "Q3KEEP01", 8)) {
			request.device[sizeof request.device - 1] = 0;
			if (request.kind == LIST) { safe = lock_all(); list(s); }
			if (request.kind == LOG) send_log(s);
			if (request.kind == READ && safe) send_partition(s, &request);
			if (request.kind == END) { close(s); break; }
		}
		shutdown(s, SHUT_WR);
		close(s);
	}
	if (real) { sleep(1); reboot(RB_AUTOBOOT); }
	return 0;
}
#endif
