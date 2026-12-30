enum { LENS_STEPS = 1024 };

static const float FOCAL_PIXELS = 0.0301937f / (0.0430344f / 2064);
static const float LENS_TILT = 21.0f / 360;
static const int LENS_SHIFT = 147;
static const float LENS_CURVE[11] = { 1.0f, 1.048f, 1.1061f, 1.1757f, 1.2621f, 1.3728f, 1.5371f, 1.7883f, 2.0173f, 2.2049f, 2.3636f };
static float lens_table[LENS_STEPS + 1];

static float lens_curve(float r2)
{
	float at = r2 * 10;
	int k = (int)at;
	if (k > 9)
		k = 9;
	at -= k;
	float from = LENS_CURVE[k], to = LENS_CURVE[k + 1];
	float leave = k ? (to - LENS_CURVE[k - 1]) / 2 : to - from, arrive = k < 9 ? (LENS_CURVE[k + 2] - from) / 2 : to - from, rest = 1 - at;
	return (from * (1 + 2 * at) + leave * at) * rest * rest + (to * (1 + 2 * rest) - arrive * rest) * at * at;
}

static void lens_start(void)
{
	for (int i = 0; i <= LENS_STEPS; i++)
		lens_table[i] = lens_curve((float)i / LENS_STEPS);
}

static float lens_scale(float r2)
{
	float at = r2 * LENS_STEPS;
	int i = (int)at;
	return i >= LENS_STEPS ? lens_table[LENS_STEPS] : lens_table[i] + (lens_table[i + 1] - lens_table[i]) * (at - i);
}
