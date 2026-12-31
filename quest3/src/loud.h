#include <math.h>
#include <stdint.h>
#include <string.h>

enum { LOUD_RATE = 48000, LOUD_STEP = 48 };
#define LOUD_LOW_PEAK 0.10f
#define LOUD_HIGH_PEAK 0.40f
#define LOUD_GAIN 0.40f
#define LOUD_HEAT 0.005f
#define LOUD_SPLIT 300.0f

struct loud_filter { float b0, b1, b2, a1, a2, x1, x2, y1, y2; };
struct loud_limit { float gain, line[LOUD_STEP * 2]; };
struct loud {
	struct loud_filter low[2], high[2];
	struct loud_limit lows, highs;
	float heat[2], cool, heat_max, peak;
	uint64_t steps, eased;
};

static float loud_filter(struct loud_filter *f, float x)
{
	float y = f->b0 * x + f->b1 * f->x1 + f->b2 * f->x2 - f->a1 * f->y1 - f->a2 * f->y2;
	f->x2 = f->x1; f->x1 = x; f->y2 = f->y1; f->y1 = y;
	return y;
}
static void loud_start(struct loud *l)
{
	memset(l, 0, sizeof *l);
	l->lows.gain = l->highs.gain = l->cool = 1;
	double w = 2 * M_PI * LOUD_SPLIT / LOUD_RATE, c = cos(w), al = sin(w), a0 = 1 + al;
	for (int k = 0; k < 2; k++) {
		struct loud_filter low = { (1 - c) / 2 / a0, (1 - c) / a0, (1 - c) / 2 / a0, -2 * c / a0, (1 - al) / a0 };
		struct loud_filter high = { (1 + c) / 2 / a0, -(1 + c) / a0, (1 + c) / 2 / a0, -2 * c / a0, (1 - al) / a0 };
		l->low[k] = low; l->high[k] = high;
	}
}
static void loud_limit(struct loud_limit *l, float *x, float peak)
{
	float most = 0, before = l->gain, after;
	for (int i = 0; i < LOUD_STEP * 2; i++) most = fmaxf(most, fmaxf(fabsf(x[i]), fabsf(l->line[i])));
	after = fminf(most > peak ? peak / most : 1, before * 1.003f);
	if (after > 1) after = 1;
	for (int i = 0; i < LOUD_STEP * 2; i++) {
		float out = l->line[i] * (before + (after - before) * (i / 2 + 1) / LOUD_STEP);
		l->line[i] = x[i];
		x[i] = out > peak ? peak : out < -peak ? -peak : out;
	}
	l->gain = after;
}
static void loud_step(struct loud *l, int16_t *pcm)
{
	float low[LOUD_STEP * 2], high[LOUD_STEP * 2], sum[2] = { 0, 0 };
	for (int i = 0; i < LOUD_STEP * 2; i++) {
		float x = pcm[i] / 32768.0f * LOUD_GAIN;
		low[i] = loud_filter(&l->low[i & 1], x);
		high[i] = -loud_filter(&l->high[i & 1], x);
	}
	loud_limit(&l->lows, low, LOUD_LOW_PEAK);
	loud_limit(&l->highs, high, LOUD_HIGH_PEAK);
	for (int i = 0; i < LOUD_STEP * 2; i++) { low[i] += high[i]; sum[i & 1] += low[i] * low[i]; }
	float hot = 0, before = l->cool, after;
	for (int k = 0; k < 2; k++) {
		l->heat[k] += (sum[k] / LOUD_STEP - l->heat[k]) * (2.0f * LOUD_STEP / LOUD_RATE);
		hot = fmaxf(hot, l->heat[k]);
	}
	after = hot > LOUD_HEAT ? sqrtf(LOUD_HEAT / hot) : 1;
	for (int i = 0; i < LOUD_STEP * 2; i++) {
		float out = low[i] * (before + (after - before) * (i / 2 + 1) / LOUD_STEP);
		l->peak = fmaxf(l->peak, fabsf(out));
		pcm[i] = (int16_t)lrintf(out * 32767);
	}
	l->cool = after; l->heat_max = fmaxf(l->heat_max, hot * after * after);
	l->steps++; l->eased += after < 1;
}
