#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

static long call(long number, long a, long b, long c, long d, long e, long f)
{
	register long x8 __asm__("x8") = number;
	register long x0 __asm__("x0") = a;
	register long x1 __asm__("x1") = b;
	register long x2 __asm__("x2") = c;
	register long x3 __asm__("x3") = d;
	register long x4 __asm__("x4") = e;
	register long x5 __asm__("x5") = f;
	__asm__ volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
	return x0;
}

void *memset(void *to, int value, size_t size)
{
	volatile unsigned char *p = to;
	while (size--)
		*p++ = value;
	return to;
}

void *memcpy(void *to, const void *from, size_t size)
{
	unsigned char *p = to;
	const unsigned char *q = from;
	for (; size >= 8; size -= 8, p += 8, q += 8)
		*(volatile uint64_t *)p = *(const uint64_t *)q;
	while (size--)
		*(volatile unsigned char *)p++ = *q++;
	return to;
}

static int os_open_in(int folder, const char *path, int flags) { return call(56, folder, (long)path, flags, 0, 0, 0); }
static int os_open(const char *path, int flags) { return os_open_in(-100, path, flags); }
static long os_read(int file, void *data, size_t size) { return call(63, file, (long)data, size, 0, 0, 0); }
static long os_write(int file, const void *data, size_t size) { return call(64, file, (long)data, size, 0, 0, 0); }
static void os_close(int file) { call(57, file, 0, 0, 0, 0, 0); }
static int os_ioctl(int file, unsigned long request, void *data) { return call(29, file, request, (long)data, 0, 0, 0); }
static void os_exit(int code) { for (;;) call(93, code, 0, 0, 0, 0, 0); }

static void *os_map(int file, size_t size, uint64_t offset)
{
	long at = call(222, 0, size, 3, file < 0 ? 0x22 : 1, file, offset);
	return at < 0 && at > -4096 ? NULL : (void *)at;
}

static int os_wait(void)
{
	long time[2] = { 0, 500000000 };
	call(101, (long)time, 0, 0, 0, 0, 0);
	return 1;
}

static int start(void);
void _start(void) { os_exit(start()); }
