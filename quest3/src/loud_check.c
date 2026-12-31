#include <stdio.h>
#include <stdlib.h>
#include "loud.h"
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static struct { double peak, power, start; } result;
static void play(double hz, double loud, int noise, double seconds)
{
	struct loud l; loud_start(&l);
	int steps = seconds * 1000; double sum = 0, first = 0; result.peak = 0;
	int16_t pcm[LOUD_STEP * 2];
	for (int s = 0; s < steps; s++) {
		for (int i = 0; i < LOUD_STEP; i++) {
			double x = noise ? rand() / (RAND_MAX / 2.0) - 1 : sin(2 * M_PI * hz * (s * LOUD_STEP + i) / LOUD_RATE);
			pcm[2 * i] = pcm[2 * i + 1] = 32767 * loud * x;
		}
		loud_step(&l, pcm);
		for (int i = 0; i < LOUD_STEP; i++) {
			double y = pcm[2 * i] / 32767.0;
			result.peak = fmax(result.peak, fabs(y));
			if (s >= steps / 2) sum += y * y;
			if (s < 1000) first += y * y;
		}
	}
	result.power = sum / (steps - steps / 2) / LOUD_STEP; result.start = first / 1000 / LOUD_STEP;
}
int main(void)
{
	double now = 0.1 * 0.1 / 2;
	for (double hz = 20; hz < 20000; hz *= 1.3) {
		play(hz, 1, 0, 8);
		CHECK(result.power <= now * 1.03); CHECK(result.start <= now * 4);
		CHECK(result.peak <= LOUD_LOW_PEAK + LOUD_HIGH_PEAK);
		if (hz <= 100) CHECK(result.peak <= 0.15);
	}
	play(0, 1, 1, 8); CHECK(result.power <= now * 1.03);
	play(1000, 0.1, 0, 8); CHECK(fabs(result.peak - 0.04) < 0.008);
	play(300, 0.1, 0, 8); CHECK(fabs(result.peak - 0.04) < 0.008);
	play(80, 0.1, 0, 8); CHECK(fabs(result.peak - 0.04) < 0.008);
	play(1000, 0.25, 0, 8); printf("a normal loud tone: %.1f times the old size\n", sqrt(result.power * 2) / 0.025);
	CHECK(sqrt(result.power * 2) / 0.025 > 3.9);
	struct loud l; loud_start(&l); int16_t pcm[LOUD_STEP * 2] = { 0 };
	for (int s = 0; s < 100; s++) { loud_step(&l, pcm); for (int i = 0; i < LOUD_STEP * 2; i++) CHECK(!pcm[i]); }
	printf("the speakers stay as cool as before\n");
	return 0;
}
