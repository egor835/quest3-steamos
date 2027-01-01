#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int lines, failed;
static char line[300];
static void say(const char *format, ...)
{
	va_list list;
	va_start(list, format);
	vsnprintf(line, sizeof(line), format, list);
	va_end(list);
	lines++;
}
static int hand_set(void **entry, void *value)
{
	*entry = value;
	return 1;
}
#include "decoder_hand.h"

_Static_assert(sizeof(struct hand_picture) == 104 && __builtin_offsetof(struct hand_picture, layout) == 40 && __builtin_offsetof(struct hand_picture, plane) == 52, "the layout of OpenVR's description");

static struct hand_picture got;
static int accepts = 1;
static _Bool import(void *self, int kind, struct hand_picture *picture, uint64_t *handle)
{
	got = *picture;
	*handle = self != NULL && kind == 2 ? 9 : 0;
	return accepts;
}
static void *store;
static void *stored(void *self) { return self ? store : NULL; }
static int other(void) { return 77; }
static void expect(int fine, const char *what)
{
	if (fine) return;
	printf("failed: %s\n", what);
	failed = 1;
}

int main(void)
{
	void *table[12], *shop[12];
	for (int i = 0; i < 12; i++) table[i] = shop[i] = (void *)other;
	table[7] = (void *)import;
	shop[5] = (void *)stored;
	struct { void **table; int rest; } face = { table, 5 }, client = { shop, 6 };
	store = &face;
	hand(NULL, "IVRClientInternal_XXX");
	hand(&client, "IVRCompositor_029");
	expect(shop[5] == (void *)stored, "only the known way is changed");
	hand(&client, "IVRClientInternal_XXX");
	hand(&client, "IVRClientInternal_XXX");
	expect(shop[5] != (void *)stored && table[7] == (void *)import, "the way is followed");
	store = NULL;
	expect(!((hand_store)shop[5])(&client), "nothing there yet");
	store = &face;
	expect(((hand_store)shop[5])(&client) == &face && ((hand_store)shop[5])(&client) == &face, "the client gets what it asked for");
	for (int i = 0; i < 12; i++) expect((i == 7 || table[i] == (void *)other) && (i == 5 || shop[i] == (void *)other), "all other calls stay");
	struct hand_picture p = { .wide = 1216, .high = 4864, .deep = 1, .mips = 1, .layers = 1, .samples = 1, .format = HAND_NV12, .layout = HAND_PACKED, .planes = 2, .plane = { { 0, 1280, 7 }, { 6324224, 1280, 8 } } }, same = p;
	uint64_t handle = 0;
	hand_import call = (hand_import)table[7];
	expect(call(&face, 2, &p, &handle) && handle == 9 && !memcmp(&got, &p, sizeof(p)) && !lines, "packed pictures stay as they are");
	hand_plain(1280, 1280 * 4864);
	expect(call(&face, 2, &p, &handle) && !got.layout && got.plane[1].offset == 1280 * 4864 && got.plane[1].line == 1280 && got.plane[0].fd == 7 && got.plane[1].fd == 8 && got.wide == 1216, "a plain picture is called plain");
	expect(!memcmp(&p, &same, sizeof(p)), "the client's own description stays");
	call(&face, 2, &p, &handle);
	expect(lines == 1 && strstr(line, "took a plain picture of 1216x4864"), "one line for all of them");
	p.format = 0x30313050;
	call(&face, 2, &p, &handle);
	expect(got.layout == HAND_PACKED, "other formats stay");
	p = same;
	accepts = 0;
	expect(!call(&face, 2, &p, &handle) && lines == 2 && strstr(line, "refused"), "a refusal is told");
	hand_plain(0, 0);
	call(&face, 2, &p, &handle);
	expect(got.layout == HAND_PACKED, "packed again");
	puts(failed ? "the description of the pictures is wrong" : "SteamVR is told how the pictures lie in memory");
	return failed;
}
