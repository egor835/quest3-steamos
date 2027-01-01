#define HAND_STORE 5
#define HAND_IMPORT 7
#define HAND_PACKED 0x500000000000001ULL
#define HAND_NV12 0x3231564e

struct hand_plane { uint32_t offset, line; int32_t fd; };
struct hand_picture {
	void *more;
	uint32_t wide, high, deep, mips, layers, samples, format;
	uint64_t layout;
	uint32_t planes;
	struct hand_plane plane[4];
};
typedef _Bool (*hand_import)(void *self, int kind, struct hand_picture *picture, uint64_t *handle);

typedef void *(*hand_store)(void *self);

static hand_import hand_real;
static hand_store hand_client;
static uint32_t hand_line, hand_colours;
static unsigned hand_count;

static _Bool hand_over(void *self, int kind, struct hand_picture *picture, uint64_t *handle)
{
	uint32_t line = __atomic_load_n(&hand_line, __ATOMIC_ACQUIRE);
	if (!line || !picture || picture->layout != HAND_PACKED || picture->format != HAND_NV12 || picture->planes != 2) return hand_real(self, kind, picture, handle);
	struct hand_picture plain = *picture;
	plain.layout = 0;
	plain.plane[0].offset = 0;
	plain.plane[1].offset = hand_colours;
	plain.plane[0].line = plain.plane[1].line = line;
	_Bool answer = hand_real(self, kind, &plain, handle);
	if (!hand_count++ || !answer) say("SteamVR %s a plain picture of %ux%u, line %u, colours at %u", answer ? "took" : "refused", plain.wide, plain.high, line, hand_colours);
	return answer;
}

static void hand_plain(uint32_t line, uint32_t colours)
{
	hand_colours = colours;
	hand_count = 0;
	__atomic_store_n(&hand_line, line, __ATOMIC_RELEASE);
}

static void *hand_stored(void *self)
{
	void ***store = hand_client(self);
	if (!store) return store;
	void **entry = *store + HAND_IMPORT;
	if (*entry == (void *)hand_over || __atomic_load_n(&hand_real, __ATOMIC_ACQUIRE)) return store;
	hand_real = (hand_import)*entry;
	if (!hand_set(entry, (void *)hand_over)) say("the description of plain pictures cannot be corrected");
	return store;
}

static void hand(void *face, const char *name)
{
	if (!face || hand_client || strcmp(name, "IVRClientInternal_XXX")) return;
	void **entry = *(void ***)face + HAND_STORE;
	hand_client = (hand_store)*entry;
	if (!hand_set(entry, (void *)hand_stored)) say("the way to SteamVR's pictures cannot be followed");
}
