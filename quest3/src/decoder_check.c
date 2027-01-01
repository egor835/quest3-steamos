#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <linux/videodev2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define PACKETS V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE
#define PICTURES V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE
#define PACKED v4l2_fourcc('Q', '0', '8', 'C')
#define ORDER 0x990b8d
#define ORDER_ON 0x990b8e
#define FAIL(what) do { printf("%s: %s\n", what, strerror(errno)); return 1; } while (0)

static struct { unsigned char *at; uint32_t size; int used; } in[32];
static struct { int fd; unsigned char *at; size_t size; } out[32];
static uint32_t nin, nout, line, rows, high, packed, ten, wide_ten, shown;
static double sent[4096];

static double now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static int switch_to(int v, unsigned long what, int type) { return ioctl(v, what, &type); }

static int queue_picture(int v, uint32_t i)
{
	struct v4l2_plane p = { .m.fd = out[i].fd, .length = out[i].size };
	struct v4l2_buffer b = { .index = i, .type = PICTURES, .memory = V4L2_MEMORY_DMABUF, .m.planes = &p, .length = 1 };
	return ioctl(v, VIDIOC_QBUF, &b);
}

static int picture_side(int v, int heap)
{
	struct v4l2_format f = { .type = PICTURES };
	if (ioctl(v, VIDIOC_G_FMT, &f)) FAIL("the size of the pictures");
	if (nout && switch_to(v, VIDIOC_STREAMOFF, PICTURES)) FAIL("the end of the old pictures");
	struct v4l2_requestbuffers r = { .type = PICTURES, .memory = V4L2_MEMORY_DMABUF };
	if (nout && ioctl(v, VIDIOC_REQBUFS, &r)) FAIL("giving back the old pictures");
	for (uint32_t i = 0; i < nout; i++) {
		munmap(out[i].at, out[i].size);
		close(out[i].fd);
	}
	nout = 0;
	f.fmt.pix_mp.pixelformat = packed || ten ? PACKED : wide_ten ? v4l2_fourcc('P', '0', '1', '0') : V4L2_PIX_FMT_NV12;
	if (ioctl(v, VIDIOC_S_FMT, &f)) FAIL("the pictures' format");
	uint32_t size = f.fmt.pix_mp.plane_fmt[0].sizeimage;
	line = f.fmt.pix_mp.plane_fmt[0].bytesperline, high = f.fmt.pix_mp.height, rows = (high + 31) & ~31u;
	r.count = 8;
	if (ioctl(v, VIDIOC_REQBUFS, &r)) FAIL("buffers for pictures");
	if (r.count > 32) {
		printf("%u picture buffers are too many\n", r.count);
		return 1;
	}
	for (; nout < r.count; nout++) {
		struct dma_heap_allocation_data a = { .len = (size + 4095ul) & ~4095ul, .fd_flags = O_RDWR | O_CLOEXEC };
		if (ioctl(heap, DMA_HEAP_IOCTL_ALLOC, &a)) FAIL("memory for a picture");
		out[nout].fd = a.fd, out[nout].size = a.len;
		out[nout].at = mmap(NULL, a.len, PROT_READ, MAP_SHARED, a.fd, 0);
		if (out[nout].at == MAP_FAILED) FAIL("looking at a picture");
		if (queue_picture(v, nout)) FAIL("a picture buffer");
	}
	if (switch_to(v, VIDIOC_STREAMON, PICTURES)) FAIL("start of the pictures");
	printf("%u picture buffers of %u bytes, %ux%u, line %u\n", nout, size, f.fmt.pix_mp.width, high, line);
	return 0;
}

static int near(int have, int want) { return abs(have - want) <= 6; }

static int sample(const unsigned char *d, size_t row, size_t x)
{
	return d[row * line + (wide_ten ? x * 2 + 1 : x)];
}

static int looks_right(uint32_t i, uint32_t n, uint32_t w, uint32_t h)
{
	const unsigned char *d = out[i].at;
	struct dma_buf_sync s = { .flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ };
	ioctl(out[i].fd, DMA_BUF_IOCTL_SYNC, &s);
	int good = 0, have[3] = { 0 }, should[3] = { 0 };
	for (uint32_t k = 0; k < 8; k++) {
		uint32_t y = k * (h / 8) / 8 * 8 + 4, x = (w - 1) * k / 7;
		int want = 16 + (y / 8 + n * 2) % 200;
		good += near(sample(d, y, x), want);
		if (k == 3) have[0] = sample(d, y, x), should[0] = want;
	}
	for (uint32_t k = 0; (ten || wide_ten) && k < 8; k++) {
		uint32_t y = k * (h / 2 - 1) / 7, x = (w / 2 - 1) * k / 7 * 2;
		have[1] = sample(d, rows + y, x), have[2] = sample(d, rows + y, x + 1);
		should[1] = 60 + n * 2 % 120, should[2] = 190 - n * 2 % 120;
		if (!near(have[1], should[1]) || !near(have[2], should[2])) good = 0;
	}
	if ((ten || wide_ten) && good < 7 && shown++ < 3) printf("picture %u: brightness %d, colours %d %d, should be %d, %d %d\n", n, have[0], have[1], have[2], should[0], should[1], should[2]);
	s.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
	ioctl(out[i].fd, DMA_BUF_IOCTL_SYNC, &s);
	return good >= 7;
}

static size_t next_picture(const unsigned char *d, size_t n, int hevc)
{
	int seen = 0;
	for (size_t i = 0; i + 3 < n; i++) {
		if (d[i] || d[i + 1] || d[i + 2] != 1) continue;
		int kind = hevc ? d[i + 3] >> 1 & 63 : d[i + 3] & 31, part = hevc ? kind < 32 : kind >= 1 && kind <= 5;
		size_t head = i + (hevc ? 5 : 4);
		if (seen && (!part || (head < n && d[head] & 0x80))) return i && !d[i - 1] ? i - 1 : i;
		seen |= part;
		i += 2;
	}
	return n;
}

int main(int argc, char **argv)
{
	if (argc < 6 || (argc - 3) % 3) {
		puts("decoder-check hevc|h264 packed|plain|ten|p010 FILE WIDTH HEIGHT [FILE WIDTH HEIGHT ...]");
		return 2;
	}
	int hevc = !strcmp(argv[1], "hevc"), v = open("/dev/quest3-decoder", O_RDWR | O_NONBLOCK), heap = open("/dev/dma_heap/system", O_RDWR | O_CLOEXEC), e = epoll_create1(0);
	packed = !strcmp(argv[2], "packed");
	ten = !strcmp(argv[2], "ten");
	wide_ten = !strcmp(argv[2], "p010");
	if (v < 0) FAIL("/dev/quest3-decoder");
	if (heap < 0 || e < 0) FAIL("memory for pictures");
	struct v4l2_control c = { .id = ORDER_ON, .value = 1 };
	if (ioctl(v, VIDIOC_S_CTRL, &c)) FAIL("pictures at once");
	c = (struct v4l2_control){ .id = ORDER };
	if (ioctl(v, VIDIOC_S_CTRL, &c)) FAIL("no delay");
	struct v4l2_format f = { .type = PACKETS };
	f.fmt.pix_mp.pixelformat = hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
	f.fmt.pix_mp.width = atoi(argv[4]), f.fmt.pix_mp.height = atoi(argv[5]), f.fmt.pix_mp.num_planes = 1;
	if (ioctl(v, VIDIOC_S_FMT, &f)) FAIL("the packets' format");
	struct v4l2_requestbuffers r = { .count = 8, .type = PACKETS, .memory = V4L2_MEMORY_MMAP };
	if (ioctl(v, VIDIOC_REQBUFS, &r) || r.count > 32) FAIL("buffers for packets");
	for (nin = 0; nin < r.count; nin++) {
		struct v4l2_plane p = { 0 };
		struct v4l2_buffer b = { .index = nin, .type = PACKETS, .memory = V4L2_MEMORY_MMAP, .m.planes = &p, .length = 1 };
		if (ioctl(v, VIDIOC_QUERYBUF, &b)) FAIL("a packet buffer");
		in[nin].size = p.length;
		in[nin].at = mmap(NULL, p.length, PROT_READ | PROT_WRITE, MAP_SHARED, v, p.m.mem_offset);
		if (in[nin].at == MAP_FAILED) FAIL("writing to a packet buffer");
	}
	struct v4l2_event_subscription sub = { .type = V4L2_EVENT_SOURCE_CHANGE };
	if (ioctl(v, VIDIOC_SUBSCRIBE_EVENT, &sub)) FAIL("news about the size");
	if (switch_to(v, VIDIOC_STREAMON, PACKETS)) FAIL("start of the packets");
	struct epoll_event want = { .events = EPOLLIN | EPOLLOUT | EPOLLPRI };
	if (epoll_ctl(e, EPOLL_CTL_ADD, v, &want)) FAIL("waiting for the chip");

	uint32_t serial = 0, lost = 0;
	for (int part = 3; part < argc; part += 3) {
		uint32_t w = atoi(argv[part + 1]), h = atoi(argv[part + 2]), first = serial, done = 0, right = 0, total = 0;
		FILE *file = fopen(argv[part], "rb");
		if (!file) FAIL(argv[part]);
		fseek(file, 0, SEEK_END);
		size_t n = ftell(file), at = 0;
		rewind(file);
		unsigned char *data = malloc(n);
		if (!data || fread(data, 1, n, file) != n) FAIL(argv[part]);
		fclose(file);
		for (size_t k = 0; k < n; total++) k += next_picture(data + k, n - k, hevc);
		double took = 0, longest = 0, end = now() + 3000;
		while (done < total && now() < end) {
			uint32_t i = 0;
			while (i < nin && in[i].used) i++;
			if (at < n && i < nin && serial - first < done + 3) {
				size_t size = next_picture(data + at, n - at, hevc);
				if (size > in[i].size) {
					printf("a packet of %zu bytes does not fit into %u\n", size, in[i].size);
					return 1;
				}
				memcpy(in[i].at, data + at, size);
				struct v4l2_plane p = { .bytesused = size, .length = in[i].size };
				struct v4l2_buffer b = { .index = i, .type = PACKETS, .memory = V4L2_MEMORY_MMAP, .m.planes = &p, .length = 1 };
				b.timestamp.tv_sec = serial / 1000, b.timestamp.tv_usec = serial % 1000 * 1000;
				sent[serial % 4096] = now();
				if (ioctl(v, VIDIOC_QBUF, &b)) FAIL("a packet");
				in[i].used = 1;
				serial++;
				at += size;
				continue;
			}
			struct epoll_event got;
			if (epoll_wait(e, &got, 1, 100) <= 0) continue;
			if (got.events & (EPOLLERR | EPOLLHUP)) {
				printf("the chip reports an error after %u packets and %u pictures\n", serial, done);
				return 1;
			}
			if (got.events & EPOLLPRI) {
				struct v4l2_event what;
				if (!ioctl(v, VIDIOC_DQEVENT, &what) && what.type == V4L2_EVENT_SOURCE_CHANGE && picture_side(v, heap)) return 1;
			}
			struct v4l2_plane p = { 0 };
			struct v4l2_buffer b = { .type = PACKETS, .memory = V4L2_MEMORY_MMAP, .m.planes = &p, .length = 1 };
			if ((got.events & EPOLLOUT) && !ioctl(v, VIDIOC_DQBUF, &b)) in[b.index].used = 0;
			p = (struct v4l2_plane){ 0 };
			b = (struct v4l2_buffer){ .type = PICTURES, .memory = V4L2_MEMORY_DMABUF, .m.planes = &p, .length = 1 };
			if (!(got.events & EPOLLIN) || !nout || ioctl(v, VIDIOC_DQBUF, &b)) continue;
			if (p.bytesused) {
				uint32_t number = b.timestamp.tv_sec * 1000 + (b.timestamp.tv_usec + 500) / 1000;
				if (number >= first && number < serial) {
					double one = now() - sent[number % 4096];
					done++;
					took += one;
					if (number > first && one > longest) longest = one;
					if (b.flags & V4L2_BUF_FLAG_ERROR) lost++;
					else if (!packed) right += looks_right(b.index, number - first, w, h);
				}
			}
			if (!(b.flags & V4L2_BUF_FLAG_LAST) && queue_picture(v, b.index)) FAIL("a used picture buffer");
		}
		free(data);
		printf("%s %ux%u: %u packets, %u pictures, %.1f ms each, %.1f ms at most", argv[2], w, h, total, done, done ? took / done : 0, longest);
		printf(packed ? "\n" : ", %u look right\n", right);
		if (done < total || lost || (!packed && right < total)) {
			printf("that is not right, %u damaged\n", lost);
			return 1;
		}
	}
	switch_to(v, VIDIOC_STREAMOFF, PICTURES);
	switch_to(v, VIDIOC_STREAMOFF, PACKETS);
	for (uint32_t i = 0; i < nin; i++) munmap(in[i].at, in[i].size);
	for (uint32_t i = 0; i < nout; i++) {
		munmap(out[i].at, out[i].size);
		close(out[i].fd);
	}
	close(heap);
	close(v);
	close(e);
	return 0;
}
