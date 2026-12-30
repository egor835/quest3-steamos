#ifdef ON_PC
#include "on_pc.h"
#else
#include "small.h"
#endif
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <drm/drm_fourcc.h>
#include "../../qscreen/qfont.h"
#include "lens.h"

enum { WIDTH = 4128, HEIGHT = 2208, EYE = WIDTH / 2, STRIPS = 4, STRIP = WIDTH / STRIPS, VIEW = 4096, PER_TANGENT = 1412, LEAST = 0, MOST = 300, STEP = 7 };

static int card;
static uint32_t *views[2];

static void say(const char *text, ...)
{
	char line[256];
	size_t n = 0;
	va_list more;
	va_start(more, text);
	for (const char *p = text; *p && n < sizeof line - 24; p++) {
		if (*p != '%') {
			line[n++] = *p;
			continue;
		}
		p++;
		if (*p == 's') {
			for (const char *s = va_arg(more, const char *); *s && n < sizeof line - 24; s++)
				line[n++] = *s;
		} else {
			long value = va_arg(more, int);
			char digits[12];
			int k = 0;
			if (value < 0) {
				line[n++] = '-';
				value = -value;
			}
			do
				digits[k++] = '0' + value % 10;
			while (value /= 10);
			while (k)
				line[n++] = digits[--k];
		}
	}
	va_end(more);
	line[n++] = '\n';
	os_write(1, line, n);
}

static int drm(unsigned long request, void *data)
{
	int result;
	do
		result = os_ioctl(card, request, data);
	while (result == -4 || result == -11);
	return result;
}

static uint32_t property(uint32_t object, uint32_t type, const char *name)
{
	uint32_t ids[128];
	uint64_t values[128];
	struct drm_mode_obj_get_properties all = { .props_ptr = (uintptr_t)ids, .prop_values_ptr = (uintptr_t)values, .count_props = 128, .obj_id = object, .obj_type = type };
	if (drm(DRM_IOCTL_MODE_OBJ_GETPROPERTIES, &all) < 0)
		return 0;
	for (uint32_t i = 0; i < all.count_props && i < 128; i++) {
		struct drm_mode_get_property one = { .prop_id = ids[i] };
		if (drm(DRM_IOCTL_MODE_GETPROPERTY, &one) < 0)
			continue;
		int k = 0;
		while (name[k] && name[k] == one.name[k])
			k++;
		if (!name[k] && !one.name[k])
			return ids[i];
	}
	return 0;
}

static float sine(float turn)
{
	turn -= (int)turn;
	float sign = 1;
	if (turn >= 0.5f) {
		turn -= 0.5f;
		sign = -1;
	}
	if (turn > 0.25f)
		turn = 0.5f - turn;
	float x = turn * 6.2831853f, s = x * x;
	return sign * x * (1 - s / 6 * (1 - s / 20 * (1 - s / 42)));
}

static void box(uint32_t *view, int left, int top, int right, int bottom, uint32_t color)
{
	for (int y = top; y < bottom; y++)
		for (int x = left; x < right; x++)
			view[(y + VIEW / 2) * VIEW + x + VIEW / 2] = color;
}

static void words(uint32_t *view, int middle, int top, const char *text, int scale, uint32_t color)
{
	int length = 0;
	while (text[length])
		length++;
	int left = middle - length * QF_W * scale / 2;
	for (int i = 0; i < length; i++)
		for (int row = 0; row < QF_H; row++)
			for (int column = 0; column < QF_W; column++)
				if (qfont[(text[i] - 32) * QF_H + row] >> (QF_W - 1 - column) & 1)
					box(view, left + (i * QF_W + column) * scale, top + row * scale, left + (i * QF_W + column + 1) * scale, top + (row + 1) * scale, color);
}

static void draw(int right_eye)
{
	static unsigned char line[VIEW];
	uint32_t *view = views[right_eye];
	for (int degrees = -50; degrees <= 50; degrees += 10) {
		int at = VIEW / 2 + (int)(PER_TANGENT * sine(degrees / 360.0f) / sine(degrees / 360.0f + 1.25f));
		for (int i = -2; i < 2; i++)
			line[at + i] = 1;
	}
	for (int y = 0; y < VIEW; y++)
		for (int x = 0; x < VIEW; x++)
			view[y * VIEW + x] = line[x] | line[y] ? 0x4868a0 : 0x101828;
	words(view, 0, -330, "Press volume up or down until", 2, 0xffffff);
	words(view, 0, -250, "there is only one cross", 2, 0xffffff);
	box(view, -60, -5, 60, 5, 0xffffff);
	box(view, -5, -60, 5, 60, 0xffffff);
	words(view, right_eye ? 500 : -500, -48, right_eye ? "R" : "L", 3, right_eye ? 0x40ffff : 0xff70ff);
}

static void show(unsigned char *shown, uint32_t pitch, int shift)
{
	static uint32_t line[EYE];
	char value[] = "shift 000";
	value[6] += shift / 100;
	value[7] += shift / 10 % 10;
	value[8] += shift % 10;
	for (int right_eye = 0; right_eye < 2; right_eye++) {
		uint32_t *view = views[right_eye];
		box(view, -230, 170, 230, 170 + 3 * QF_H, 0x101828);
		words(view, 0, 170, value, 3, 0xffe040);
		int left = right_eye ? 0 : EYE;
		float turn = 0.5f + (right_eye ? LENS_TILT : -LENS_TILT), down = sine(turn), across = sine(turn + 0.25f), aside = right_eye ? shift : -shift;
		for (int y = 0; y < HEIGHT; y++) {
			float dy = y - HEIGHT / 2 + 0.5f;
			for (int x = 0; x < EYE; x++) {
				float dx = x - EYE / 2 + 0.5f, a = (dx * across + dy * down + aside) / FOCAL_PIXELS, b = (dy * across - dx * down) / FOCAL_PIXELS, r2 = a * a + b * b;
				line[x] = 0;
				if (r2 > 1)
					continue;
				float scale = lens_scale(r2) * PER_TANGENT;
				int u = (int)(a * scale + VIEW / 2 + VIEW) - VIEW, v = (int)(b * scale + VIEW / 2 + VIEW) - VIEW;
				if (u >= 0 && v >= 0 && u < VIEW && v < VIEW)
					line[x] = view[v * VIEW + u];
			}
			memcpy(shown + (size_t)y * pitch + left * 4, line, sizeof line);
		}
	}
}

struct press {
	long time[2];
	uint16_t type, code;
	int32_t value;
};

static int pressed(void)
{
	static int files[8], ready;
	char path[] = "/dev/input/event0";
	int change = 0;
	for (int i = 0; i < 8; i++) {
		if (!ready) {
			path[sizeof path - 2] = '0' + i;
			files[i] = os_open(path, 0x800);
		}
		struct press one;
		while (files[i] >= 0 && os_read(files[i], &one, sizeof one) == sizeof one)
			if (one.type == 1 && one.value && (one.code == 114 || one.code == 115))
				change += one.code == 115 ? STEP : -STEP;
	}
	ready = 1;
	return change;
}

static int number(const char *path)
{
	char text[16];
	int file = os_open(path, 0), value = 0;
	if (file < 0)
		return -1;
	long size = os_read(file, text, sizeof text);
	os_close(file);
	for (long i = 0; i < size && text[i] >= '0' && text[i] <= '9'; i++)
		value = value * 10 + text[i] - '0';
	return size > 0 ? value : -1;
}

static void brightness(void)
{
	int most = number("/sys/class/backlight/panel0-backlight/max_brightness");
	say("backlight: %d of %d", number("/sys/class/backlight/panel0-backlight/brightness"), most);
	if (most <= 0)
		return;
	char text[12];
	int value = most * 2 / 5, n = 0, k = 0;
	char digits[12];
	do
		digits[k++] = '0' + value % 10;
	while (value /= 10);
	while (k)
		text[n++] = digits[--k];
	int file = os_open("/sys/class/backlight/panel0-backlight/brightness", 1);
	if (file < 0)
		return;
	say("backlight set to 40 percent: %d", (int)os_write(file, text, n));
	os_close(file);
}

struct request {
	uint32_t objects[8], counts[8], properties[64];
	uint64_t values[64];
	int object, total;
	int lost;
};

static void add(struct request *r, uint32_t object, uint32_t type, const char *name, uint64_t value)
{
	uint32_t id = property(object, type, name);
	if (!id) {
		say("object %d has no %s", (int)object, name);
		r->lost++;
		return;
	}
	if (!r->object || r->objects[r->object - 1] != object) {
		r->counts[r->object] = 0;
		r->objects[r->object++] = object;
	}
	r->counts[r->object - 1]++;
	r->properties[r->total] = id;
	r->values[r->total++] = value;
}

static int commit(uint32_t connector, uint32_t crtc, uint32_t mode, uint32_t frame, const uint32_t *planes, uint32_t flags)
{
	struct request r = { .object = 0 };
	add(&r, connector, DRM_MODE_OBJECT_CONNECTOR, "CRTC_ID", crtc);
	add(&r, crtc, DRM_MODE_OBJECT_CRTC, "MODE_ID", mode);
	add(&r, crtc, DRM_MODE_OBJECT_CRTC, "ACTIVE", 1);
	for (int i = 0; i < STRIPS; i++) {
		const struct { const char *name; uint64_t value; } wanted[] = {
			{ "FB_ID", frame }, { "CRTC_ID", crtc },
			{ "SRC_X", (uint64_t)(i * STRIP) << 16 }, { "SRC_Y", 0 }, { "SRC_W", (uint64_t)STRIP << 16 }, { "SRC_H", (uint64_t)HEIGHT << 16 },
			{ "CRTC_X", i * STRIP }, { "CRTC_Y", 0 }, { "CRTC_W", STRIP }, { "CRTC_H", HEIGHT }, { "zpos", 0 },
		};
		for (size_t k = 0; k < sizeof wanted / sizeof *wanted; k++)
			add(&r, planes[i], DRM_MODE_OBJECT_PLANE, wanted[k].name, wanted[k].value);
	}
	if (r.lost)
		return -22;
	struct drm_mode_atomic all = { .flags = flags, .count_objs = r.object, .objs_ptr = (uintptr_t)r.objects, .count_props_ptr = (uintptr_t)r.counts, .props_ptr = (uintptr_t)r.properties, .prop_values_ptr = (uintptr_t)r.values };
	return drm(DRM_IOCTL_MODE_ATOMIC, &all);
}

static int stop(const char *what, int result)
{
	say("%s failed: %d", what, result);
	return 1;
}

static int start(void)
{
	static struct drm_mode_modeinfo modes[1024];
	static uint32_t crtcs[16], connectors[16], encoders[16], planes[64], usable[64];
	int result;

	card = os_open("/dev/dri/card0", 2);
	if (card < 0)
		return stop("opening the display", card);
	struct drm_set_client_cap all_planes = { DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1 }, atomic = { DRM_CLIENT_CAP_ATOMIC, 1 };
	drm(DRM_IOCTL_SET_MASTER, NULL);
	if ((result = drm(DRM_IOCTL_SET_CLIENT_CAP, &all_planes)) < 0 || (result = drm(DRM_IOCTL_SET_CLIENT_CAP, &atomic)) < 0)
		return stop("asking for atomic commits", result);

	struct drm_mode_card_res found = { .crtc_id_ptr = (uintptr_t)crtcs, .count_crtcs = 16, .connector_id_ptr = (uintptr_t)connectors, .count_connectors = 16 };
	if ((result = drm(DRM_IOCTL_MODE_GETRESOURCES, &found)) < 0)
		return stop("listing the display's parts", result);

	uint32_t connector = 0, possible = 0;
	struct drm_mode_modeinfo mode = { 0 };
	for (uint32_t i = 0; i < found.count_connectors && i < 16 && !connector; i++) {
		struct drm_mode_get_connector ask = { .connector_id = connectors[i] };
		if (drm(DRM_IOCTL_MODE_GETCONNECTOR, &ask) < 0 || ask.connector_type != DRM_MODE_CONNECTOR_DSI || ask.connection != 1)
			continue;
		if (ask.count_modes > 1024)
			ask.count_modes = 1024;
		ask.modes_ptr = (uintptr_t)modes;
		ask.encoders_ptr = (uintptr_t)encoders;
		ask.count_encoders = ask.count_encoders < 16 ? ask.count_encoders : 16;
		ask.count_props = 0;
		if (drm(DRM_IOCTL_MODE_GETCONNECTOR, &ask) < 0 || !ask.count_encoders)
			continue;
		struct drm_mode_get_encoder encoder = { .encoder_id = ask.encoder_id ? ask.encoder_id : encoders[0] };
		if (drm(DRM_IOCTL_MODE_GETENCODER, &encoder) < 0)
			continue;
		for (uint32_t k = 0; k < ask.count_modes && !connector; k++)
			if (modes[k].hdisplay == WIDTH && modes[k].vdisplay == HEIGHT && modes[k].vrefresh == 90) {
				connector = ask.connector_id;
				possible = encoder.possible_crtcs;
				mode = modes[k];
			}
	}
	if (!connector || !possible)
		return stop("finding the 4128x2208 screen", -2);
	int at = 0;
	while (!(possible >> at & 1))
		at++;
	if (at >= (int)found.count_crtcs)
		return stop("finding its display pipe", -2);
	uint32_t crtc = crtcs[at];
	say("connector %d, pipe %d, mode %s", (int)connector, (int)crtc, mode.name);

	struct drm_mode_get_plane_res list = { .plane_id_ptr = (uintptr_t)planes, .count_planes = 64 };
	if ((result = drm(DRM_IOCTL_MODE_GETPLANERESOURCES, &list)) < 0)
		return stop("listing the planes", result);
	int count = 0;
	for (uint32_t i = 0; i < list.count_planes && i < 64; i++) {
		struct drm_mode_get_plane plane = { .plane_id = planes[i] };
		if (drm(DRM_IOCTL_MODE_GETPLANE, &plane) >= 0 && plane.possible_crtcs >> at & 1)
			usable[count++] = planes[i];
	}
	say("%d planes", count);

	struct drm_mode_create_dumb buffer = { .width = WIDTH, .height = HEIGHT, .bpp = 32 };
	if ((result = drm(DRM_IOCTL_MODE_CREATE_DUMB, &buffer)) < 0)
		return stop("making a picture buffer", result);
	struct drm_mode_map_dumb where = { .handle = buffer.handle };
	if ((result = drm(DRM_IOCTL_MODE_MAP_DUMB, &where)) < 0)
		return stop("reaching the picture buffer", result);
	unsigned char *shown = os_map(card, buffer.size, where.offset);
	views[0] = os_map(-1, (size_t)VIEW * VIEW * 4, 0);
	views[1] = os_map(-1, (size_t)VIEW * VIEW * 4, 0);
	if (!shown || !views[0] || !views[1])
		return stop("mapping the picture buffer", -12);
	int shift = LENS_SHIFT;
	lens_start();
	draw(0);
	draw(1);
	show(shown, buffer.pitch, shift);
	struct drm_mode_fb_cmd2 frame = { .width = WIDTH, .height = HEIGHT, .pixel_format = DRM_FORMAT_XRGB8888, .handles = { buffer.handle }, .pitches = { buffer.pitch } };
	if ((result = drm(DRM_IOCTL_MODE_ADDFB2, &frame)) < 0)
		return stop("registering the picture", result);
	struct drm_mode_create_blob blob = { .data = (uintptr_t)&mode, .length = sizeof mode };
	if ((result = drm(DRM_IOCTL_MODE_CREATEPROPBLOB, &blob)) < 0)
		return stop("registering the mode", result);

	for (int first = 0; first + STRIPS <= count; first++) {
		uint32_t *four = usable + first;
		result = commit(connector, crtc, blob.blob_id, frame.fb_id, four, DRM_MODE_ATOMIC_ALLOW_MODESET | DRM_MODE_ATOMIC_TEST_ONLY);
		say("planes %d %d %d %d: test %d", (int)four[0], (int)four[1], (int)four[2], (int)four[3], result);
		if (result < 0)
			continue;
		result = commit(connector, crtc, blob.blob_id, frame.fb_id, four, DRM_MODE_ATOMIC_ALLOW_MODESET);
		say("shown: %d", result);
		if (result < 0)
			continue;
		brightness();
		say("the picture is up");
		while (os_wait()) {
			int change = pressed();
			if (!change)
				continue;
			shift += change;
			shift = shift < LEAST ? LEAST : shift > MOST ? MOST : shift;
			show(shown, buffer.pitch, shift);
			say("shift %d", shift);
		}
		return 0;
	}
	return stop("showing the picture", result);
}
