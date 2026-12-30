#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>

static const char *const names[] = { "CRTC_ID", "MODE_ID", "ACTIVE", "FB_ID", "SRC_X", "SRC_Y", "SRC_W", "SRC_H", "CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H", "zpos" };
static unsigned char *buffer;
static int refuse, shows;

static void need(int fine, const char *what)
{
	if (!fine) {
		fprintf(stderr, "WRONG: %s\n", what);
		exit(3);
	}
}

static long fake_commit(struct drm_mode_atomic *all)
{
	uint32_t *objects = (void *)(uintptr_t)all->objs_ptr, *counts = (void *)(uintptr_t)all->count_props_ptr, *properties = (void *)(uintptr_t)all->props_ptr;
	uint64_t *values = (void *)(uintptr_t)all->prop_values_ptr;
	uint32_t before = 0, end = 0;
	int connector = 0;
	need(all->count_objs == 6, "connector, pipe and four planes");
	for (uint32_t i = 0; i < all->count_objs; i++) {
		uint64_t got[13] = { 0 };
		for (uint32_t k = 0; k < counts[i]; k++)
			got[*properties++ - 1] = *values++;
		if (objects[i] == 30)
			connector = got[0] == 40;
		else if (objects[i] == 40)
			need(got[1] == 77 && got[2] == 1, "mode and active");
		else {
			need(objects[i] > before, "planes from left to right have rising numbers");
			before = objects[i];
			need(got[3] == 66 && got[0] == 40 && got[8] == end && got[10] == 1032 && got[11] == 2208 && got[12] == 0, "strips side by side");
			need(got[4] == (uint64_t)end << 16 && got[6] == 1032ull << 16 && got[7] == 2208ull << 16, "strips of the picture");
			need(got[8] / 2064 == (got[8] + got[10] - 1) / 2064, "a strip lies on one panel");
			end += got[10];
		}
	}
	need(connector && end == 4128, "whole screen with its connector");
	if (refuse) {
		refuse--;
		return -EINVAL;
	}
	shows += !(all->flags & DRM_MODE_ATOMIC_TEST_ONLY);
	return 0;
}

static int os_ioctl(int file, unsigned long request, void *data)
{
	(void)file;
	if (request == DRM_IOCTL_MODE_GETRESOURCES) {
		struct drm_mode_card_res *r = data;
		uint32_t *c = (void *)(uintptr_t)r->connector_id_ptr, *p = (void *)(uintptr_t)r->crtc_id_ptr;
		c[0] = 29, c[1] = 30, p[0] = 39, p[1] = 40;
		r->count_connectors = r->count_crtcs = 2;
	} else if (request == DRM_IOCTL_MODE_GETCONNECTOR) {
		struct drm_mode_get_connector *c = data;
		c->connector_type = c->connector_id == 30 ? DRM_MODE_CONNECTOR_DSI : DRM_MODE_CONNECTOR_DisplayPort;
		c->connection = 1;
		if (c->modes_ptr) {
			struct drm_mode_modeinfo *m = (void *)(uintptr_t)c->modes_ptr;
			m[0] = (struct drm_mode_modeinfo){ .hdisplay = 3104, .vdisplay = 1664, .vrefresh = 90 };
			m[1] = (struct drm_mode_modeinfo){ .hdisplay = 4128, .vdisplay = 2208, .vrefresh = 90, .name = "4128x2208x90vid" };
			*(uint32_t *)(uintptr_t)c->encoders_ptr = 50;
		}
		c->count_modes = 2;
		c->count_encoders = 1;
	} else if (request == DRM_IOCTL_MODE_GETENCODER) {
		((struct drm_mode_get_encoder *)data)->possible_crtcs = 2;
	} else if (request == DRM_IOCTL_MODE_GETPLANERESOURCES) {
		struct drm_mode_get_plane_res *r = data;
		for (int i = 0; i < 6; i++)
			((uint32_t *)(uintptr_t)r->plane_id_ptr)[i] = 60 + i;
		r->count_planes = 6;
	} else if (request == DRM_IOCTL_MODE_GETPLANE) {
		((struct drm_mode_get_plane *)data)->possible_crtcs = 2;
	} else if (request == DRM_IOCTL_MODE_OBJ_GETPROPERTIES) {
		struct drm_mode_obj_get_properties *g = data;
		for (int i = 0; i < 13; i++)
			((uint32_t *)(uintptr_t)g->props_ptr)[i] = i + 1;
		g->count_props = 13;
	} else if (request == DRM_IOCTL_MODE_GETPROPERTY) {
		struct drm_mode_get_property *g = data;
		strcpy(g->name, names[g->prop_id - 1]);
	} else if (request == DRM_IOCTL_MODE_CREATE_DUMB) {
		struct drm_mode_create_dumb *d = data;
		d->handle = 5, d->pitch = d->width * 4 + 256, d->size = (uint64_t)d->pitch * d->height;
	} else if (request == DRM_IOCTL_MODE_ADDFB2) {
		need(((struct drm_mode_fb_cmd2 *)data)->pitches[0] == 4128 * 4 + 256, "pitch");
		((struct drm_mode_fb_cmd2 *)data)->fb_id = 66;
	} else if (request == DRM_IOCTL_MODE_CREATEPROPBLOB) {
		((struct drm_mode_create_blob *)data)->blob_id = 77;
	} else if (request == DRM_IOCTL_MODE_ATOMIC) {
		return fake_commit(data);
	}
	return 0;
}

static int os_open(const char *path, int flags)
{
	return open(strstr(path, "card0") ? "/dev/null" : path, flags);
}
static int os_open_in(int folder, const char *path, int flags)
{
	need(folder >= 0 && !strcmp(path, "quest3-message"), "message in /run");
	return getenv("MESSAGE") ? open(getenv("MESSAGE"), flags) : -1;
}

static long os_read(int file, void *data, size_t size) { return read(file, data, size); }
static long os_write(int file, const void *data, size_t size) { return write(file, data, size); }
static void os_close(int file) { close(file); }

static void *os_map(int file, size_t size, uint64_t offset)
{
	(void)offset;
	void *at = calloc(1, size);
	if (file >= 0)
		buffer = at;
	return at;
}

static int os_wait(void)
{
	static int waits;
	if (!waits++)
		return 1;
	need(shows == 1, "shown once");
	FILE *out = fopen(getenv("PICTURE"), "wb");
	fprintf(out, "P6 4128 2208 255\n");
	for (int y = 0; y < 2208; y++)
		for (int x = 0; x < 4128; x++) {
			unsigned char *p = buffer + y * (4128 * 4 + 256) + x * 4;
			fwrite((unsigned char[]){ p[2], p[1], p[0] }, 1, 3, out);
		}
	fclose(out);
	return 0;
}

static int start(void);

int main(void)
{
	refuse = atoi(getenv("REFUSE") ? getenv("REFUSE") : "0");
	return start();
}
