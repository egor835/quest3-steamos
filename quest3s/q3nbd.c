/* q3nbd: SteamOS's disk over the USB cable. Waits for tools/q3s_serve.py on the PC and makes /dev/nbd0 from its
 * connection. The PC connects to the headset, so nothing has to be opened in the PC's firewall.
 * The port after it gives the PC the kernel log, from the start and as it grows (SteamOS's services log there too).
 *
 * q3nbd <network interface> <port> <minutes>
 * q3nbd bootloader     restarts the headset into its boot menu; busybox can't
 *
 * A PC that says Q3SDISK2 may lose the connection for 5 minutes: open requests are kept and asked again (keep_the_disk).
 * After a replug nothing else in this system starts the USB port again, so care_for_usb does what Android does then.
 *
 * Exits with 0 once the disk is there; a process stays behind that restarts the headset (into Quest OS, nothing is
 * flashed) when the connection ends, when the PC leaves a request unanswered for 90 s, or after <minutes>. It keeps working after switch_root: it is static and needs no file. */
#include <arpa/inet.h>
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/nbd.h>
#include <net/if.h>
#include <poll.h>
#include <pthread.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define BLOCK 4096

static void die(const char *what) { perror(what); exit(1); }

static void lively(int s)
{
	int one = 1, idle = 3, every = 2, count = 3, limit = 10000;

	setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	setsockopt(s, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof(one));
	setsockopt(s, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
	setsockopt(s, IPPROTO_TCP, TCP_KEEPINTVL, &every, sizeof(every));
	setsockopt(s, IPPROTO_TCP, TCP_KEEPCNT, &count, sizeof(count));
	setsockopt(s, IPPROTO_TCP, TCP_USER_TIMEOUT, &limit, sizeof(limit));
}

struct hello { char magic[8]; uint64_t size; };
struct request { uint32_t magic, kind; uint64_t handle, from; uint32_t length; } __attribute__((packed));
struct reply { uint32_t magic, error; uint64_t handle; } __attribute__((packed));
struct slot { struct request request; char *data; size_t room; unsigned long number; int used; };

enum { SLOTS = 256, ROOM = 128 << 10, PATIENCE = 300 };
static const uint32_t REQUEST_MAGIC = 0x25609513, REPLY_MAGIC = 0x67446698, GOODBYE = 0x51334259;
static struct slot slots[SLOTS];
static pthread_mutex_t slots_lock = PTHREAD_MUTEX_INITIALIZER, send_lock = PTHREAD_MUTEX_INITIALIZER;
static int kernel_side, pc_side = -1, door, bell, messages = -1;
static unsigned generation;
static uint64_t disk_size;

static void tell(const char *format, long a, long b)
{
	char line[200];
	int n = snprintf(line, sizeof(line), format, a, b);

	if (messages >= 0) (void)!write(messages, line, n);
}

static long seconds(void)
{
	struct timespec t;

	clock_gettime(CLOCK_BOOTTIME, &t);
	return t.tv_sec;
}

static int put(int s, const void *data, size_t size)
{
	for (const char *p = data; size; ) {
		ssize_t n = send(s, p, size, MSG_NOSIGNAL);

		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) return 0;
		p += n; size -= n;
	}
	return 1;
}

static int get(int s, void *data, size_t size, int watch)
{
	for (char *p = data; size; ) {
		struct pollfd wait[2] = { { s, POLLIN, 0 }, { watch, POLLIN, 0 } };
		ssize_t n;

		if (watch >= 0 && poll(wait, 2, -1) > 0 && wait[1].revents) return 0;
		if (watch >= 0 && !wait[0].revents) continue;
		n = recv(s, p, size, 0);
		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) return 0;
		p += n; size -= n;
	}
	return 1;
}

static int fits(struct slot *slot, size_t size)
{
	char *more;

	if (slot->room >= size) return 1;
	if (!(more = realloc(slot->data, size))) return 0;
	slot->data = more; slot->room = size;
	return 1;
}

static int send_slot(struct slot *slot)
{
	uint32_t kind = be32toh(slot->request.kind) & 0xffff;

	return put(pc_side, &slot->request, sizeof(slot->request)) && (kind != NBD_CMD_WRITE || put(pc_side, slot->data, be32toh(slot->request.length)));
}

static void *to_the_pc(void *nothing)
{
	unsigned long number = 0;
	unsigned known = generation;

	for (;;) {
		struct pollfd wait[2] = { { kernel_side, POLLIN, 0 }, { bell, POLLIN, 0 } };
		struct slot *fresh = NULL;
		uint64_t rings;

		if (poll(wait, 2, -1) < 0) continue;
		if (wait[1].revents) (void)!read(bell, &rings, sizeof(rings));
		if (wait[0].revents) {
			struct request request;

			if (!get(kernel_side, &request, sizeof(request), -1) || request.magic != htobe32(REQUEST_MAGIC)) _exit(0);
			while (!fresh) {
				pthread_mutex_lock(&slots_lock);
				for (int i = 0; i < SLOTS && !fresh; i++) if (!slots[i].used) fresh = &slots[i];
				pthread_mutex_unlock(&slots_lock);
				if (!fresh) usleep(1000);
			}
			fresh->request = request;
			if ((be32toh(request.kind) & 0xffff) == NBD_CMD_WRITE && (!fits(fresh, be32toh(request.length)) || !get(kernel_side, fresh->data, be32toh(request.length), -1))) _exit(1);
			pthread_mutex_lock(&slots_lock);
			fresh->number = ++number;
			fresh->used = 1;
			pthread_mutex_unlock(&slots_lock);
		}
		pthread_mutex_lock(&send_lock);
		if (known != generation) {
			unsigned long after = 0;
			long again = 0;

			known = generation;
			for (;;) {
				struct slot *next = NULL;

				pthread_mutex_lock(&slots_lock);
				for (int i = 0; i < SLOTS; i++)
					if (slots[i].used && slots[i].number > after && (!next || slots[i].number < next->number)) next = &slots[i];
				pthread_mutex_unlock(&slots_lock);
				if (!next) break;
				after = next->number;
				again++;
				if (!send_slot(next)) { shutdown(pc_side, SHUT_RDWR); break; }
			}
			tell("<4>quest3-disk: asked the PC again for %ld open requests\n", again, 0);
		} else if (fresh && pc_side >= 0 && !send_slot(fresh))
			shutdown(pc_side, SHUT_RDWR);
		pthread_mutex_unlock(&send_lock);
	}
	return nothing;
}

static int one_answer(char **data, size_t *room)
{
	struct reply reply;
	struct slot *slot = NULL;
	size_t size = 0;

	if (!get(pc_side, &reply, sizeof(reply), door)) return 0;
	if (reply.magic == htobe32(GOODBYE)) { tell("<4>quest3-disk: the PC has ended SteamOS\n", 0, 0); _exit(0); }
	if (reply.magic != htobe32(REPLY_MAGIC)) return 0;
	pthread_mutex_lock(&slots_lock);
	for (int i = 0; i < SLOTS && !slot; i++) if (slots[i].used && slots[i].request.handle == reply.handle) slot = &slots[i];
	pthread_mutex_unlock(&slots_lock);
	if (!slot) return 0;
	if (!reply.error && (be32toh(slot->request.kind) & 0xffff) == NBD_CMD_READ) size = be32toh(slot->request.length);
	if (size + sizeof(reply) > *room) {
		char *more = realloc(*data, size + sizeof(reply));

		if (!more) _exit(1);
		*data = more; *room = size + sizeof(reply);
	}
	memcpy(*data, &reply, sizeof(reply));
	if (!get(pc_side, *data + sizeof(reply), size, door)) return 0;
	pthread_mutex_lock(&slots_lock);
	slot->used = 0;
	pthread_mutex_unlock(&slots_lock);
	if (!put(kernel_side, *data, sizeof(reply) + size)) _exit(0);
	return 1;
}

static void send_log(int l, int k)
{
	char record[8192];	/* the kernel gives one record per read */
	ssize_t n;

	for (;;) {
		int s = accept4(l, NULL, NULL, SOCK_CLOEXEC);

		if (s < 0) continue;
		lively(s);
		lseek(k, 0, SEEK_SET);
		while ((n = read(k, record, sizeof(record))) > 0 || (n < 0 && errno == EPIPE))	/* EPIPE: some were overwritten */
			if (n > 0 && send(s, record, n, MSG_NOSIGNAL) != n) break;
		close(s);
	}
}

static int usb_state = -1, usb_role = -1, lights[3] = { -1, -1, -1 }, beat = 1000;
enum { RED, GREEN, BLUE, OFF_FOR = 4, AGAIN = 12, SILENT_FOR = 25 };

static void light(int color)
{
	for (int i = 0; i < 3; i++) if (lights[i] >= 0) (void)!pwrite(lights[i], i == color ? "60" : "0", i == color ? 2 : 1, 0);
}

static void role(const char *name)
{
	if (usb_role >= 0) (void)!pwrite(usb_role, name, strlen(name), 0);
}

static void *care_for_usb(void *nothing)
{
	char state[32] = "", before[32] = "";
	int off = 0, silent = 0, shown = GREEN, turns = 0;

	for (;;) {
		ssize_t n;
		int attached, connected, wanted;

		usleep(beat * 1000);
		if (lseek(usb_state, 0, SEEK_SET) || (n = read(usb_state, state, sizeof(state) - 1)) <= 0) continue;
		state[n] = 0;
		state[strcspn(state, "\n")] = 0;
		if (strcmp(state, before) && messages >= 0) dprintf(messages, "<4>quest3-disk: USB: %s\n", state);
		strcpy(before, state);
		attached = !strcmp(state, "configured");
		pthread_mutex_lock(&send_lock);
		connected = pc_side >= 0;
		pthread_mutex_unlock(&send_lock);
		off = attached ? 0 : off + 1;
		silent = attached && !connected ? silent + 1 : 0;
		wanted = attached && connected ? GREEN : attached ? BLUE : off >= 2 ? RED : shown;
		if (wanted != shown) light(shown = wanted);
		if (attached && connected) turns = 0;
		if (off == OFF_FOR || (off > OFF_FOR && !((off - OFF_FOR) % AGAIN)) || (silent && !(silent % SILENT_FOR))) {
			tell("<4>quest3-disk: USB is switched off and on, time %ld\n", ++turns, 0);
			role("none");
			usleep(beat * 1500);
			role("peripheral");
		}
	}
	return nothing;
}

static void keep_the_disk(void)
{
	size_t room = ROOM + sizeof(struct reply);
	char *data = malloc(room);
	pthread_t sender, carer;

	if (!data) _exit(1);
	memset(data, 0, room);
	for (int i = 0; i < SLOTS; i++) {
		if (!fits(&slots[i], ROOM)) _exit(1);
		memset(slots[i].data, 0, ROOM);
	}
	mlockall(MCL_CURRENT | MCL_FUTURE);
	lively(pc_side);
	if (pthread_create(&sender, NULL, to_the_pc, NULL)) _exit(1);
	if (usb_state >= 0 && usb_role >= 0 && pthread_create(&carer, NULL, care_for_usb, NULL)) _exit(1);
	for (;;) {
		long lost, left;
		uint64_t ring = 1;

		while (one_answer(&data, &room)) ;
		lost = seconds();
		shutdown(pc_side, SHUT_RDWR);
		pthread_mutex_lock(&send_lock);
		close(pc_side);
		pc_side = -1;
		pthread_mutex_unlock(&send_lock);
		tell("<4>quest3-disk: the connection to the PC is gone, SteamOS waits %ld s for it\n", PATIENCE, 0);
		while ((left = PATIENCE - (seconds() - lost)) > 0) {
			struct pollfd wait = { door, POLLIN, 0 };
			struct timeval limit = { 5, 0 }, none = { 0, 0 };
			struct hello hello;
			int s;

			if (poll(&wait, 1, left * 1000) <= 0 || (s = accept4(door, NULL, NULL, SOCK_CLOEXEC)) < 0) continue;
			setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit));
			if (!get(s, &hello, sizeof(hello), -1) || memcmp(hello.magic, "Q3SDISK2", 8) || hello.size != disk_size) { close(s); continue; }
			setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &none, sizeof(none));
			lively(s);
			pthread_mutex_lock(&send_lock);
			pc_side = s;
			generation++;
			pthread_mutex_unlock(&send_lock);
			(void)!write(bell, &ring, sizeof(ring));
			break;
		}
		if (left <= 0) { tell("<4>quest3-disk: the PC did not come back\n", 0, 0); _exit(0); }
		tell("<4>quest3-disk: the PC is back after %ld s\n", seconds() - lost, 0);
	}
}

static const char *cable_power = "class/power_supply/usb/online";
static int sys = -1, usb_link = -1;

static int power_on_the_cable(void)
{
	char value[8] = "";
	int f = openat(sys, cable_power, O_RDONLY | O_CLOEXEC), known;

	if (f < 0) return -1;
	known = read(f, value, sizeof(value) - 1) > 0;
	close(f);
	return known ? value[0] == '1' : -1;
}

static void port(int on)
{
	if (on) {
		role("peripheral");
		usleep(beat * 1000);
		if (usb_link >= 0) (void)!pwrite(usb_link, "connect", 7, 0);
	} else {
		if (usb_link >= 0) (void)!pwrite(usb_link, "disconnect", 10, 0);
		role("none");
	}
}

static void *come_back(void *nothing)
{
	static const int after[] = { 8, 12, 20, 30, 60, 120 };
	enum { TRIES = sizeof(after) / sizeof(after[0]), BLIND = 30, GONE = 3 };
	char state[32], before[32] = "";
	int silent = 0, tries = 0, gone = 0, seen = 0, on = 1;

	for (;;) {
		ssize_t n;
		int power;

		usleep(beat * 1000);
		if (lseek(usb_state, 0, SEEK_SET) || (n = read(usb_state, state, sizeof(state) - 1)) <= 0) continue;
		state[n] = 0;
		state[strcspn(state, "\n")] = 0;
		if (strcmp(state, before)) dprintf(messages, "<4>quest3-usb: %s\n", state);
		strcpy(before, state);
		power = power_on_the_cable();
		if (power > 0) seen = 1;
		if (!power) {
			silent = tries = 0;
			if (seen && on && ++gone == GONE) {
				dprintf(messages, "<4>quest3-usb: the cable is out, the port is off\n");
				port(on = 0);
			}
			continue;
		}
		gone = 0;
		if (!on) {
			dprintf(messages, "<4>quest3-usb: the cable is in, the port is on\n");
			port(on = 1);
			silent = 0;
			continue;
		}
		if (!strcmp(state, "configured")) { silent = tries = 0; continue; }
		if (power > 0 && tries == TRIES) continue;
		if (++silent < (power > 0 ? after[tries] : BLIND)) continue;
		silent = 0;
		if (power > 0) tries++;
		dprintf(messages, "<4>quest3-usb: no PC on the cable%s, the port is switched off and on\n", power > 0 ? " that gives power" : "");
		port(0);
		usleep(beat * 1500);
		port(1);
	}
	return nothing;
}

#ifdef Q3NBD_TEST
int main(int argc, char **argv)
{
	struct sockaddr_in a = { .sin_family = AF_INET, .sin_addr = { htonl(INADDR_LOOPBACK) } };
	struct hello hello;
	socklen_t size = sizeof(a);
	int one = 1;

	if (argc == 3) {
		int records = open(argv[2], O_RDONLY);

		door = socket(AF_INET, SOCK_STREAM, 0);
		if (bind(door, (void *)&a, sizeof(a)) || listen(door, 4) || getsockname(door, (void *)&a, &size)) die("bind");
		printf("%d\n", ntohs(a.sin_port));
		fflush(stdout);
		send_log(door, records);
	}
	messages = 2;
	if (argc == 6) {
		usb_state = open(argv[1], O_RDONLY); usb_role = open(argv[2], O_WRONLY | O_APPEND); cable_power = argv[3]; beat = atoi(argv[4]); usb_link = open(argv[5], O_WRONLY | O_APPEND);
		come_back(NULL);
	}
	kernel_side = atoi(argv[1]);
	if (argc > 3) { usb_state = open(argv[2], O_RDONLY); usb_role = open(argv[3], O_WRONLY | O_APPEND); beat = 20; }
	bell = eventfd(0, EFD_CLOEXEC);
	door = socket(AF_INET, SOCK_STREAM, 0);
	setsockopt(door, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	if (bind(door, (void *)&a, sizeof(a)) || listen(door, 4) || getsockname(door, (void *)&a, &size)) die("bind");
	printf("%d\n", ntohs(a.sin_port));
	fflush(stdout);
	pc_side = accept(door, NULL, NULL);
	if (!get(pc_side, &hello, sizeof(hello), -1)) return 1;
	disk_size = hello.size;
	keep_the_disk();
	return argc;
}
#else
static void restart(int sig) { (void)sig; reboot(RB_AUTOBOOT); _exit(1); }

static int open_first(const char *pattern, int how)
{
	glob_t found;
	int f = -1;

	if (!glob(pattern, 0, NULL, &found) && found.gl_pathc) f = open(found.gl_pathv[0], how | O_CLOEXEC);
	globfree(&found);
	return f;
}

/* on the cable only, never Wi-Fi */
static int listen_on(const char *interface, int port)
{
	struct sockaddr_in6 a = { .sin6_family = AF_INET6, .sin6_port = htons(port) };
	int one = 1, l = socket(AF_INET6, SOCK_STREAM | SOCK_CLOEXEC, 0);

	if (l < 0) die("socket");
	if (setsockopt(l, SOL_SOCKET, SO_BINDTODEVICE, interface, strlen(interface) + 1)) die(interface);
	setsockopt(l, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	if (bind(l, (void *)&a, sizeof(a)) || listen(l, 1)) die("bind");
	return l;
}


int main(int argc, char **argv)
{
	struct hello hello;
	int pair[2], patient, records;
	int one = 1, ready[2], minutes, l, log, s, n;
	pthread_t carer;
	char ok = 0;

	if (argc == 2 && !strcmp(argv[1], "bootloader")) {
		sync();
		syscall(SYS_reboot, 0xfee1dead, 672274793, 0xa1b2c3d4, "bootloader");
		die("reboot");
	}
	if (argc == 4 && !strcmp(argv[1], "log")) {
		if ((records = open("/dev/kmsg", O_RDONLY | O_CLOEXEC)) < 0) die("/dev/kmsg");
		log = listen_on(argv[2], atoi(argv[3]));
		if (fork()) return 0;
		setsid();
		argv[0][0] = '@';
		signal(SIGHUP, SIG_IGN);
		mlockall(MCL_CURRENT);
		messages = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
		usb_state = open_first("/sys/class/udc/*/state", O_RDONLY);
		usb_role = open_first("/sys/bus/platform/devices/*.ssusb/mode", O_WRONLY);
		usb_link = open_first("/sys/class/udc/*/soft_connect", O_WRONLY);
		sys = open("/sys", O_PATH | O_DIRECTORY | O_CLOEXEC);
		if (messages >= 0 && usb_state >= 0 && usb_role >= 0) (void)!pthread_create(&carer, NULL, come_back, NULL);
		send_log(log, records);
	}
	if (argc != 4 || (minutes = atoi(argv[3])) < 1) {
		fprintf(stderr, "usage: q3nbd <interface> <port> <minutes>\n");
		return 2;
	}
	log = listen_on(argv[1], atoi(argv[2]) + 1);
	l = listen_on(argv[1], atoi(argv[2]));
	if ((s = accept4(l, NULL, NULL, SOCK_CLOEXEC)) < 0) die("accept");
	if (recv(s, &hello, sizeof(hello), MSG_WAITALL) != sizeof(hello) || (memcmp(hello.magic, "Q3SDISK1", 8) && memcmp(hello.magic, "Q3SDISK2", 8))) {
		fprintf(stderr, "q3nbd: not our server\n");
		return 1;
	}
	setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	patient = hello.magic[7] == '2';
	if (patient) {
		if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair)) die("socketpair");
		pc_side = s; kernel_side = pair[1]; door = l; disk_size = hello.size;
		bell = eventfd(0, EFD_CLOEXEC);
		messages = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
		usb_state = open_first("/sys/class/udc/*/state", O_RDONLY);
		usb_role = open_first("/sys/bus/platform/devices/*.ssusb/mode", O_WRONLY);
		lights[RED] = open_first("/sys/class/leds/red/brightness", O_WRONLY);
		lights[GREEN] = open_first("/sys/class/leds/green/brightness", O_WRONLY);
		lights[BLUE] = open_first("/sys/class/leds/blue/brightness", O_WRONLY);
		s = pair[0];
	} else close(l);
	if ((n = open("/dev/nbd0", O_RDWR | O_CLOEXEC)) < 0) die("/dev/nbd0");
	if (ioctl(n, NBD_SET_BLKSIZE, (unsigned long)BLOCK) ||
	    ioctl(n, NBD_SET_SIZE_BLOCKS, (unsigned long)(be64toh(hello.size) / BLOCK)) ||
	    ioctl(n, NBD_SET_FLAGS, (unsigned long)(NBD_FLAG_HAS_FLAGS | NBD_FLAG_SEND_FLUSH)) ||
	    ioctl(n, NBD_SET_TIMEOUT, patient ? 600UL : 90UL) ||	/* closes the connection, which ends NBD_DO_IT below; a full SSD in the PC was seen to freeze for 56 s */
	    ioctl(n, NBD_SET_SOCK, (unsigned long)s)) die("nbd");

	if ((records = open("/dev/kmsg", O_RDONLY | O_CLOEXEC)) < 0) die("/dev/kmsg");	/* after switch_root there is no such path here */
	if (fork() == 0) {
		setsid();
		argv[0][0] = '@';	/* see below */
		signal(SIGHUP, SIG_IGN);
		close(s); close(n);
		if (patient) { close(pair[1]); close(pc_side); close(l); }
		send_log(log, records);
	}
	if (patient && fork() == 0) {
		setsid();
		argv[0][0] = '@';
		signal(SIGHUP, SIG_IGN);
		close(log); close(n); close(s);
		keep_the_disk();
	}
	if (patient) { close(pair[1]); close(pc_side); close(l); }
	if (pipe(ready)) die("pipe");
	if (fork() == 0) {
		setsid();
		argv[0][0] = '@';	/* systemd leaves processes named like this alone when it shuts down */
		mlockall(MCL_CURRENT);
		signal(SIGHUP, SIG_IGN);
		signal(SIGALRM, restart);
		alarm(minutes * 60);
		(void)!write(ready[1], "1", 1);
		close(ready[0]); close(ready[1]);
		ioctl(n, NBD_DO_IT);	/* returns when the connection ends */
		restart(0);
	}
	close(ready[1]);
	return read(ready[0], &ok, 1) == 1 ? 0 : 1;
}
#endif
