#define PACE_WORDS 66
#define PACE_MOST 9000000LL

typedef int (*pace_wait)(void *self, void *now, uint32_t now_count, void *later, uint32_t later_count);

static void *pace_table[PACE_WORDS];
static pace_wait pace_real;
static long long pace_rest, pace_last, pace_least, pace_longest;
static unsigned pace_count;

static int pace_waited(void *self, void *now, uint32_t now_count, void *later, uint32_t later_count)
{
	int answer = pace_real(self, now, now_count, later, later_count);
	if (answer) return answer;
	long long at = pace_clock(), gap = at - pace_last;
	if (pace_last) {
		if (!pace_least || gap < pace_least) pace_least = gap;
		if (gap > pace_longest) pace_longest = gap;
		if (++pace_count == 720) {
			say("720 pictures: SteamVR asks every %.1f to %.1f ms, each waits %.1f ms", pace_least / 1e6, pace_longest / 1e6, pace_rest / 1e6);
			pace_least = pace_longest = pace_count = 0;
		}
	}
	pace_last = at;
	pace_until(at + pace_rest);
	return answer;
}

static void pace(void *face, const char *name, const char *wish)
{
	long long rest = wish ? atoll(wish) * 1000 : 0;
	if (!face || strcmp(name, "IVRCompositor_029") || rest <= 0 || rest > PACE_MOST || pace_real) return;
	void ***object = face;
	memcpy(pace_table, *object - 2, sizeof(pace_table));
	pace_real = (pace_wait)pace_table[4];
	pace_rest = rest;
	pace_table[4] = (void *)pace_waited;
	*object = pace_table + 2;
	say("pictures wait %.1f ms before they go to SteamVR", rest / 1e6);
}
