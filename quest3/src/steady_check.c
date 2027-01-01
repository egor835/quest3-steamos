#define connect steady_connect
#include "../../image/src/layer/q2vrdisplay.c"
#undef connect
extern int printf(const char *, ...);
extern void exit(int);
int steady_connect(int s, const void *a, unsigned n) { return -1; }
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static float grid[2 * 2 * STEADY_NODES * STEADY_NODES];
static double away(double a) { return a < 0 ? -a : a; }

static void view(int eye, double u, double v, double *x, double *y)
{
	double dx = (u - 0.5) * 2064, dy = (v - 0.5) * 2208, down = eye ? -STEADY_SIN : STEADY_SIN, across = -STEADY_COS;
	*x = (dx * across + dy * down + (eye ? 147 : -147)) / STEADY_FOCAL; *y = (dy * across - dx * down) / STEADY_FOCAL;
	double s = tw_cr10((float)(*x * *x + *y * *y));
	*x *= s; *y *= s;
}
static double error(const double r[4], double *most_moved)
{
	double worst = 0; *most_moved = 0;
	double w = r[0], a = r[1], b = r[2], c = r[3];
	steady_grid(grid, r, 3264, 1744);
	for (int side = 0; side < 2; side++) for (int row = 100; row < 1700; row += 37) for (int col = 100; col < 1532; col += 37) {
		float fx = (col + 0.5f) * STEADY_CELLS / 1632, fy = (row + 0.5f) * STEADY_CELLS / 1744; int i = (int)fx, j = (int)fy; fx -= i; fy -= j;
		float *g = grid + 2 * (side * STEADY_NODES * STEADY_NODES + j * STEADY_NODES + i), move[2];
		for (int k = 0; k < 2; k++) move[k] = (g[k] * (1 - fx) + g[2 + k] * fx) * (1 - fy) + (g[2 * STEADY_NODES + k] * (1 - fx) + g[2 * STEADY_NODES + 2 + k] * fx) * fy;
		double x, y, x2, y2, u = (col + 0.5 + move[0]) / 1632, v = (row + 0.5 + move[1]) / 1744;
		if (u < 0.02 || u > 0.98 || v < 0.02 || v > 0.98) continue;
		view(!side, (col + 0.5) / 1632, (row + 0.5) / 1744, &x, &y); view(!side, u, v, &x2, &y2);
		double d[3] = { x, -y, -1 }, m[3] = { (1 - 2 * (b * b + c * c)) * d[0] + 2 * (a * b - w * c) * d[1] + 2 * (a * c + w * b) * d[2],
			2 * (a * b + w * c) * d[0] + (1 - 2 * (a * a + c * c)) * d[1] + 2 * (b * c - w * a) * d[2], 2 * (a * c - w * b) * d[0] + 2 * (b * c + w * a) * d[1] + (1 - 2 * (a * a + b * b)) * d[2] };
		double off = away(m[0] / -m[2] - x2) + away(-m[1] / -m[2] - y2);
		if (off > worst) worst = off;
		double moved = away(move[0]) + away(move[1]); if (moved > *most_moved) *most_moved = moved;
	}
	return worst * STEADY_FOCAL;
}
int main(void)
{
	setenv("Q2VR_QUEST3", "1", 1); setenv("Q2VR_STEADY", "1", 1);
	CHECK(tw_mode() == 3);
	steady_lens();
	uint64_t each = 13888889ull, from = 483000000000ull;
	CHECK(refreshes(0, from, each) == 1);
	CHECK(refreshes(from, from + each, each) == 1);
	CHECK(refreshes(from, from + each * 6 / 10, each) == 1);
	CHECK(refreshes(from, from + each * 14 / 10, each) == 1);
	CHECK(refreshes(from, from + 2 * each, each) == 2);
	CHECK(refreshes(from, from + 141300000000ull, each) == 10174);
	CHECK(refreshes(from, from, each) == 1 && refreshes(from, from - each, each) == 1);
	double moved, none[4] = { 1, 0, 0, 0 };
	CHECK(error(none, &moved) < 0.02 && moved < 0.02);
	for (int axis = 1; axis < 4; axis++) for (int way = -1; way < 2; way += 2) {
		double r[4] = { 0.99984770, 0, 0, 0 }; r[axis] = way * 0.01745241;
		double e = error(r, &moved);
		printf("2 degrees around axis %d: %.3f pixels off, moved by up to %.1f\n", axis, e, moved);
		CHECK(e < 4 && moved > 10);
	}
	double left[4] = { 0.99984770, 0, 0.01745241, 0 };
	steady_grid(grid, left, 3264, 1744);
	CHECK(grid[2 * (STEADY_NODES * STEADY_NODES / 2)] > 20);
	uint64_t t0 = 1000000000ull; double turn[4];
	for (int k = 0; k < 60; k++) {
		double at = (t0 + k * 3000000ull) * 1e-9, angle = 2 * at, o[8] = { 0, 0, 0, 0, at, 0, 2, 0 };
		extern double cos(double), sin(double);
		o[0] = cos(angle / 2); o[2] = sin(angle / 2);
		unsigned n = g_steady_n++; g_steady_pose[n].t = t0 + k * 3000000ull;
		for (int i = 0; i < 8; i++) g_steady_pose[n].o[i] = o[i];
	}
	CHECK(steady_turn(t0 + 100000000, t0 + 140000000, t0 + 190000000 + 0, turn));
	CHECK(away(2 * turn[2] - 2 * 0.05) < 0.002);
	CHECK(steady_turn(t0 + 150000000, t0 + 190000000, t0 + 190000000, turn) && away(turn[2]) < 0.0005);
	CHECK(!steady_turn(t0 - 1, t0, t0, turn));
	printf("the late turn fits the lens\n");
	return 0;
}
