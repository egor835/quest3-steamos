#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static long long moment = 1000000;
static int lines, failed;
static char line[300];
static long long pace_clock(void) { return moment; }
static void pace_until(long long then) { if (then > moment) moment = then; }
static void say(const char *format, ...)
{
	va_list list;
	va_start(list, format);
	vsnprintf(line, sizeof(line), format, list);
	va_end(list);
	lines++;
}
#include "decoder_pace.h"

static int answer, asked;
static int wait_for_poses(void *self, void *now, uint32_t now_count, void *later, uint32_t later_count)
{
	asked += self != NULL && now == (void *)1 && now_count == 2 && later == (void *)3 && later_count == 4;
	moment += 8889000;
	return answer;
}
static int other(void) { return 77; }
static void expect(int fine, const char *what)
{
	if (fine) return;
	printf("failed: %s\n", what);
	failed = 1;
}

int main(void)
{
	static void *table[PACE_WORDS + 8];
	for (int i = 0; i < PACE_WORDS + 8; i++) table[i] = (void *)other;
	table[4] = (void *)wait_for_poses;
	struct { void **table; int rest; } face = { table + 2, 5 };
	pace(NULL, "IVRCompositor_029", "5000");
	pace(&face, "IVRCompositor_028", "5000");
	pace(&face, "IVRSystem_022", "5000");
	pace(&face, "IVRCompositor_029", NULL);
	pace(&face, "IVRCompositor_029", "0");
	pace(&face, "IVRCompositor_029", "20000");
	expect(face.table == table + 2 && !lines, "SteamVR is only changed when it is known and wanted");
	pace(&face, "IVRCompositor_029", "5000");
	void **mine = face.table;
	expect(mine != table + 2 && lines == 1, "the client's calls go through here");
	pace(&face, "IVRCompositor_029", "5000");
	expect(face.table == mine && pace_real == (pace_wait)wait_for_poses, "only once");
	for (int i = -2; i < 60; i++) expect(i == 2 || mine[i] == (void *)other, "all other calls stay");
	long long before = moment;
	expect(!((pace_wait)mine[2])(&face, (void *)1, 2, (void *)3, 4) && asked == 1, "the call arrives as it was made");
	expect(moment - before == 13889000, "the picture waits 5 ms");
	answer = 101;
	before = moment;
	expect(((pace_wait)mine[2])(&face, (void *)1, 2, (void *)3, 4) == 101 && moment - before == 8889000, "a failed call does not wait");
	answer = 0;
	for (int i = 0; i < 719; i++) ((pace_wait)mine[2])(&face, (void *)1, 2, (void *)3, 4);
	expect(lines == 1, "no line yet");
	((pace_wait)mine[2])(&face, (void *)1, 2, (void *)3, 4);
	expect(lines == 2 && strstr(line, "every 13.9 to 22.8 ms"), "one line for 720 pictures");
	puts(failed ? "the pacing is wrong" : "the streaming client's pictures wait for the right moment");
	return failed;
}
