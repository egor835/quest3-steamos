#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

#define PICTURES V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE
#define PACKETS V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE
#define FAIL(what) do { printf("%s: %s\n", what, strerror(errno)); return 1; } while (0)

struct one { struct v4l2_buffer b; struct v4l2_plane p; unsigned char *at; int used; };

static double now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static int set(int v, uint32_t id, int32_t value)
{
	struct v4l2_control c = { .id = id, .value = value };
	int r = ioctl(v, VIDIOC_S_CTRL, &c);
	if (r) printf("setting %#x = %d: %s\n", id, value, strerror(errno));
	return r;
}

static int prepare(int v, uint32_t type, struct one *all, uint32_t *count, uint32_t size)
{
	struct v4l2_requestbuffers r = { .count = 8, .type = type, .memory = V4L2_MEMORY_MMAP };
	if (ioctl(v, VIDIOC_REQBUFS, &r)) FAIL("REQBUFS");
	if (r.count > 8) {
		printf("%u buffers, Steam has room for 8\n", r.count);
		return 1;
	}
	*count = r.count;
	for (uint32_t i = 0; i < r.count; i++) {
		struct one *o = &all[i];
		memset(o, 0, sizeof(*o));
		o->b = (struct v4l2_buffer){ .index = i, .type = type, .memory = V4L2_MEMORY_MMAP, .m.planes = &o->p, .length = 1 };
		if (ioctl(v, VIDIOC_QUERYBUF, &o->b)) FAIL("QUERYBUF");
		o->at = mmap(NULL, o->p.length, PROT_READ | PROT_WRITE, MAP_SHARED, v, o->p.m.mem_offset);
		if (o->at == MAP_FAILED) FAIL("mmap");
		if (type == PICTURES) o->p.bytesused = size;
	}
	return 0;
}

static int done_picture(int v, struct one *in, int wait)
{
	struct pollfd p = { v, POLLPRI | POLLOUT | POLLWRNORM | POLLWRBAND, 0 };
	if (poll(&p, 1, wait) < 0) FAIL("poll");
	if (!(p.revents & p.events)) return 0;
	struct v4l2_plane plane = { 0 };
	struct v4l2_buffer b = { .type = PICTURES, .memory = V4L2_MEMORY_MMAP, .m.planes = &plane, .length = 1 };
	if (!ioctl(v, VIDIOC_DQBUF, &b)) in[b.index].used = 0;
	return 0;
}

int main(int argc, char **argv)
{
	uint32_t w = argc > 1 ? atoi(argv[1]) : 3840, h = argc > 2 ? atoi(argv[2]) : 2160, frames = argc > 3 ? atoi(argv[3]) : 120, nin, nout;
	const char *path = argc > 4 ? argv[4] : "/tmp/quest3-recorder.h264";
	int hevc = argc > 5 && !strcmp(argv[5], "hevc");
	static struct one in[8], out[8];
	int v = open("/dev/video-enc0", O_RDWR), type;
	if (v < 0) FAIL("/dev/video-enc0");
	FILE *file = fopen(path, "wb");
	if (!file) FAIL(path);
	struct v4l2_format f = { .type = PICTURES };
	f.fmt.pix_mp.width = w, f.fmt.pix_mp.height = h, f.fmt.pix_mp.pixelformat = V4L2_PIX_FMT_NV12;
	if (ioctl(v, VIDIOC_S_FMT, &f)) FAIL("the pictures' format");
	uint32_t line = f.fmt.pix_mp.plane_fmt[0].bytesperline, rows = f.fmt.pix_mp.height, size = f.fmt.pix_mp.plane_fmt[0].sizeimage;
	struct v4l2_format c = { .type = PACKETS };
	c.fmt.pix_mp.width = w, c.fmt.pix_mp.height = h, c.fmt.pix_mp.pixelformat = hevc ? V4L2_PIX_FMT_HEVC : V4L2_PIX_FMT_H264;
	if (ioctl(v, VIDIOC_S_FMT, &c)) FAIL("the packets' format");
	struct v4l2_selection crop = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .target = V4L2_SEL_TGT_CROP, .r = { 0, 0, w, h } };
	if (ioctl(v, VIDIOC_S_SELECTION, &crop)) printf("crop: %s\n", strerror(errno));
	struct v4l2_streamparm rate = { .type = PICTURES };
	rate.parm.output.timeperframe = (struct v4l2_fract){ 1, 60 };
	if (ioctl(v, VIDIOC_S_PARM, &rate)) printf("rate: %s\n", strerror(errno));
	set(v, V4L2_CID_MPEG_VIDEO_FRAME_RC_ENABLE, 1);
	set(v, V4L2_CID_MPEG_VIDEO_BITRATE_MODE, V4L2_MPEG_VIDEO_BITRATE_MODE_VBR);
	set(v, V4L2_CID_MPEG_VIDEO_GOP_SIZE, 0x7fffffff);
	set(v, 0x990b84, 1);
	if (!hevc) set(v, V4L2_CID_MPEG_VIDEO_H264_PROFILE, V4L2_MPEG_VIDEO_H264_PROFILE_HIGH);
	if (!hevc) set(v, V4L2_CID_MPEG_VIDEO_H264_LEVEL, V4L2_MPEG_VIDEO_H264_LEVEL_5_1);
	if (prepare(v, PICTURES, in, &nin, size) || prepare(v, PACKETS, out, &nout, 0)) return 1;
	type = PICTURES;
	if (ioctl(v, VIDIOC_STREAMON, &type)) FAIL("start of the pictures");
	type = PACKETS;
	if (ioctl(v, VIDIOC_STREAMON, &type)) FAIL("start of the packets");
	for (uint32_t i = 0; i < nout; i++) {
		if (ioctl(v, VIDIOC_QBUF, &out[i].b)) FAIL("a buffer for packets");
		out[i].used = 1;
	}
	set(v, V4L2_CID_MPEG_VIDEO_BITRATE, 38000000);
	set(v, V4L2_CID_MPEG_VIDEO_BITRATE_PEAK, 45600000);
	double took = 0, longest = 0, copied = 0;
	uint64_t bytes = 0;
	uint32_t keys = 0, n;
	for (n = 0; n < frames; n++) {
		done_picture(v, in, 0);
		done_picture(v, in, 0);
		uint32_t i = 0;
		while (i < nin && in[i].used) i++;
		if (i == nin) {
			printf("picture %u: no free buffer\n", n);
			return 1;
		}
		double a = now();
		for (uint32_t y = 0; y < h; y++) memset(in[i].at + (size_t)y * line, 16 + (y / 8 + n * 2) % 200, w);
		for (uint32_t y = 0; y < (h + 1) / 2; y++) memset(in[i].at + ((size_t)rows + y) * line, 64 + (n + y / 16) % 128, w);
		copied += now() - a;
		if (!n && set(v, V4L2_CID_MPEG_VIDEO_FORCE_KEY_FRAME, 1)) return 1;
		in[i].b.timestamp.tv_sec = n / 60, in[i].b.timestamp.tv_usec = n % 60 * 1000000 / 60;
		a = now();
		if (ioctl(v, VIDIOC_QBUF, &in[i].b)) FAIL("a picture");
		in[i].used = 1;
		struct pollfd p = { v, POLLIN | POLLRDNORM | POLLRDBAND | POLLERR, 0 };
		int ready = poll(&p, 1, 100);
		if (ready <= 0 || !(p.revents & (POLLIN | POLLRDNORM | POLLRDBAND))) {
			printf("picture %u: nothing came back within 100 ms, events %#x\n", n, p.revents);
			return 1;
		}
		struct v4l2_plane plane = { 0 };
		struct v4l2_buffer b = { .type = PACKETS, .memory = V4L2_MEMORY_MMAP, .m.planes = &plane, .length = 1 };
		if (ioctl(v, VIDIOC_DQBUF, &b)) FAIL("a packet");
		a = now() - a;
		took += a;
		if (n && a > longest) longest = a;
		if (b.flags & V4L2_BUF_FLAG_KEYFRAME) keys++;
		bytes += plane.bytesused;
		fwrite(out[b.index].at, 1, plane.bytesused, file);
		out[b.index].used = 0;
		struct one *next = &out[(b.index + 1) & 7];
		if (!next->used) {
			if (ioctl(v, VIDIOC_QBUF, &next->b)) FAIL("a used buffer");
			next->used = 1;
		}
	}
	type = PACKETS;
	ioctl(v, VIDIOC_STREAMOFF, &type);
	type = PICTURES;
	ioctl(v, VIDIOC_STREAMOFF, &type);
	for (uint32_t i = 0; i < nin; i++) munmap(in[i].at, in[i].p.length);
	for (uint32_t i = 0; i < nout; i++) munmap(out[i].at, out[i].p.length);
	close(v);
	fclose(file);
	struct rusage use;
	getrusage(RUSAGE_SELF, &use);
	double cpu = (use.ru_utime.tv_sec + use.ru_stime.tv_sec) * 1e3 + (use.ru_utime.tv_usec + use.ru_stime.tv_usec) / 1e3;
	printf("%u pictures of %ux%u: %.1f ms each to encode, %.1f ms at most, %.1f ms to draw, %.1f ms of the processor; %u key pictures, %llu bytes\n", n, w, h, took / n, longest, copied / n, cpu / n, keys, (unsigned long long)bytes);
	return 0;
}
