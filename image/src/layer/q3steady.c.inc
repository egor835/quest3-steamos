enum { STEADY_CELLS = 64, STEADY_NODES = STEADY_CELLS + 1, STEADY_BYTES = 69632, STEADY_POSES = 64 };
#define STEADY_FOCAL (0.0301937f / (0.0430344f / 2064.0f))
#define STEADY_SHIFT 147.0f
#define STEADY_DEADLINE 10500000ull
#define STEADY_SIN 0.35836795f
#define STEADY_COS 0.93358043f

static struct { float dir[2], at[2]; } g_steady[2][STEADY_NODES * STEADY_NODES];
static float g_steady_lut[2048], tw_tmax_q3 = 1.0f;
static struct { uint64_t t; double o[8], acc[3]; } g_steady_pose[STEADY_POSES];
static unsigned g_steady_n;

static VkFormat fmt_plain(VkFormat f)
{
	return f == VK_FORMAT_B8G8R8A8_SRGB ? VK_FORMAT_B8G8R8A8_UNORM : f == VK_FORMAT_R8G8B8A8_SRGB ? VK_FORMAT_R8G8B8A8_UNORM :
	       f == VK_FORMAT_A8B8G8R8_SRGB_PACK32 ? VK_FORMAT_A8B8G8R8_UNORM_PACK32 : f;
}
static float steady_sqrt(float x)
{
#ifdef __aarch64__
	__asm__("fsqrt %s0, %s1" : "=w"(x) : "w"(x));
	return x;
#elif defined(__x86_64__)
	__asm__("sqrtss %1, %0" : "=x"(x) : "x"(x));
	return x;
#else
	return __builtin_sqrtf(x);
#endif
}
static void steady_place(int side, float tx, float ty, float out[2])
{
	float down = side ? STEADY_SIN : -STEADY_SIN, across = -STEADY_COS, shift = side ? -STEADY_SHIFT : STEADY_SHIFT;
	float t = steady_sqrt(tx * tx + ty * ty), k = STEADY_FOCAL, f = t * (1023.0f / tw_tmax_q3);
	if (t > 1e-6f) {
		int i = f >= 1022.0f ? 1022 : (int)f;
		float r = g_steady_lut[1024 + i] + (g_steady_lut[1025 + i] - g_steady_lut[1024 + i]) * (f - (float)i);
		k *= r / t;
	}
	float x = tx * k - shift, y = ty * k;
	out[0] = across * x - down * y; out[1] = down * x + across * y;
}
static void steady_lens(void)
{
	tw_lut(g_steady_lut);
	tw_tmax_q3 = tw_tmax();
	for (int side = 0; side < 2; side++) for (int n = 0; n < STEADY_NODES * STEADY_NODES; n++) {
		float dx = ((float)(n % STEADY_NODES) / STEADY_CELLS - 0.5f) * 2064.0f, dy = ((float)(n / STEADY_NODES) / STEADY_CELLS - 0.5f) * 2208.0f;
		float down = side ? STEADY_SIN : -STEADY_SIN, across = -STEADY_COS, shift = side ? -STEADY_SHIFT : STEADY_SHIFT;
		float x = (dx * across + dy * down + shift) / STEADY_FOCAL, y = (dy * across - dx * down) / STEADY_FOCAL, s = tw_cr10(x * x + y * y);
		g_steady[side][n].dir[0] = x * s; g_steady[side][n].dir[1] = y * s;
		steady_place(side, x * s, y * s, g_steady[side][n].at);
	}
}
static void steady_grid(float *grid, const double r[4], float width, float height)
{
	float w = (float)r[0], x = (float)r[1], y = (float)r[2], z = (float)r[3];
	float m[3][3] = { { 1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y) }, { 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x) },
	                  { 2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y) } };
	for (int side = 0; side < 2; side++) for (int n = 0; n < STEADY_NODES * STEADY_NODES; n++) {
		float a = g_steady[side][n].dir[0], b = -g_steady[side][n].dir[1], d[3], to[2];
		float *move = grid + 2 * (side * STEADY_NODES * STEADY_NODES + n);
		for (int k = 0; k < 3; k++) d[k] = m[k][0] * a + m[k][1] * b - m[k][2];
		if (d[2] > -0.05f) { move[0] = move[1] = 1e5f; continue; }
		steady_place(side, d[0] / -d[2], d[1] / d[2], to);
		move[0] = (to[0] - g_steady[side][n].at[0]) * (width / 2.0f / 2064.0f);
		move[1] = (to[1] - g_steady[side][n].at[1]) * (height / 2208.0f);
	}
}
static void steady_tell(const double o[8])
{
	static uint8_t *map; static int tried; static unsigned n;
	if (!map) {
		if (tried++) return;
		int fd = open("/dev/shm/q3heads", Q_O_RDWR | Q_O_CREAT | Q_O_CLOEXEC, 0666);
		if (fd < 0) return;
		ftruncate(fd, 28672);
		void *m = mmap(0, 28672, 3, 1, fd, 0); close(fd);
		if (m == (void *)-1) return;
		map = m;
	}
	uint8_t *at = map + 64 + 24 * (n++ % 1024); float q[4] = { (float)o[0], (float)o[1], (float)o[2], (float)o[3] };
	memcpy(at, &o[4], 8); memcpy(at + 8, q, 16);
}
static void steady_sample(void)
{
	double o[8];
	if (!tw_newest(o)) return;
	unsigned last = (g_steady_n - 1) % STEADY_POSES;
	if (g_steady_n && g_steady_pose[last].o[4] == o[4]) return;
	unsigned k = g_steady_n % STEADY_POSES;
	g_steady_pose[k].t = now_ns();
	for (int i = 0; i < 8; i++) g_steady_pose[k].o[i] = o[i];
	for (int i = 0; i < 3; i++) g_steady_pose[k].acc[i] = g_aacc[i];
	g_steady_n++;
	steady_tell(o);
}
static int steady_turn(uint64_t taken, uint64_t meant, uint64_t light, double r[4])
{
	unsigned have = g_steady_n < STEADY_POSES ? g_steady_n : STEADY_POSES;
	if (!have) return 0;
	unsigned new = (g_steady_n - 1) % STEADY_POSES;
	for (unsigned j = 0; j < have; j++) {
		unsigned k = (g_steady_n - 1 - j) % STEADY_POSES;
		if (g_steady_pose[k].t > taken) continue;
		double drawn[4], now[4];
		tw_predict_with(g_steady_pose[k].o, g_steady_pose[k].acc, (double)meant * 1e-9, drawn);
		tw_predict_with(g_steady_pose[new].o, g_steady_pose[new].acc, (double)light * 1e-9, now);
		for (int i = 1; i < 4; i++) drawn[i] = -drawn[i];
		q_mul(drawn, now, r);
		if (r[0] < 0) for (int i = 0; i < 4; i++) r[i] = -r[i];
		return 1;
	}
	return 0;
}
static qmutex g_steady_lock;
static volatile int g_steady_mode = 0, g_steady_ahead = 26, g_steady_game;
static struct { uint64_t pictures, still, blind, again; double sum, most; } g_steady_count;

static int steady_write(struct swapchain *c, int kk, int first)
{
	double r[4] = { 1, 0, 0, 0 }, degrees = 0;
	float *grid = (float *)((char *)c->tgrid + (size_t)kk * STEADY_BYTES);
	int known = steady_turn(c->ktaken[kk], c->kmeant[kk], c->kref[kk], r);
	if (known) degrees = 2 * tw_sqrt(r[1] * r[1] + r[2] * r[2] + r[3] * r[3]) * 57.29578;
	if (degrees < 0.02 || degrees > 15) memset(grid, 0, STEADY_BYTES);
	else steady_grid(grid, r, (float)c->ext.width, (float)c->ext.height);
	if (!first) { g_steady_count.again++; return known; }
	g_steady_count.pictures++;
	if (!known) g_steady_count.blind++;
	if (degrees < 0.02 || degrees > 15) g_steady_count.still++;
	else { g_steady_count.sum += degrees; if (degrees > g_steady_count.most) g_steady_count.most = degrees; }
	return known;
}
static void steady_start(struct swapchain *c, uint32_t i, int kk)
{
	uint64_t now = now_ns(), T = c->acq_tns[i], P = g_panel_P, after = (uint64_t)g_steady_ahead * 1000000ull, ref = g_tick_ns + g_vblead;
	int mode = g_steady_mode, turn;
	while (ref < now + STEADY_DEADLINE) ref += P;
	pthread_mutex_lock(&g_steady_lock);
	steady_sample();
	c->kref[kk] = ref + after - P;
	if (mode == 2 && g_steady_game) { c->ktaken[kk] = T + 800000 - P; c->kmeant[kk] = T + after; }
	else { c->ktaken[kk] = now - 2000000; c->kmeant[kk] = T + P + after; }
	c->ktsub[kk] = now;
	turn = mode && steady_write(c, kk, 1);
	((volatile int32_t *)c->tumap[kk])[34] = turn;
	__atomic_thread_fence(__ATOMIC_SEQ_CST);
	c->kturn[kk] = turn;
	pthread_mutex_unlock(&g_steady_lock);
}
static void *steady_thread(void *arg)
{
	struct swapchain *c = arg;
	uint64_t settings = 0, logged = now_ns();
	rt_thread("steady", 71);
	while (!c->dead) {
		uint64_t now = now_ns(); int busy = 0;
		if (now - settings > 500000000ull) {
			settings = now;
			g_steady_mode = file_int("/var/lib/q2/steady", envi("Q2VR_STEADYMODE", 0)); g_steady_ahead = file_int("/var/lib/q2/aheadms", envi("Q2VR_PHOTON_MS", 26));
			g_steady_game = file_int("/run/q3sgame", 0) > 0;
		}
		pthread_mutex_lock(&g_steady_lock);
		steady_sample();
		for (int k = 0; k < c->kn; k++) if (c->kturn[k] && c->kstate[k] == 1) { steady_write(c, k, 0); busy = 1; }
		pthread_mutex_unlock(&g_steady_lock);
		if (now - logged > 10000000000ull) {
			uint64_t n = c->sdone_n, turned = g_steady_count.pictures - g_steady_count.still;
			qlog("steady: %llu pictures, setting %d%s, %d ms ahead: turned by %.3f degrees on average, %.2f at most; %llu not turned, %llu without a head position",
			     (unsigned long long)g_steady_count.pictures, g_steady_mode, g_steady_game ? " in a game" : "", g_steady_ahead, turned ? g_steady_count.sum / (double)turned : 0.0,
			     g_steady_count.most, (unsigned long long)g_steady_count.still, (unsigned long long)g_steady_count.blind);
			qlog("steady: the graphics chip was done after %.2f ms, %.2f at most, corrected again %llu times meanwhile", n ? (double)c->sdone_sum / (double)n / 1e6 : 0.0,
			     (double)c->sdone_max / 1e6, (unsigned long long)g_steady_count.again);
			c->sdone_sum = c->sdone_n = c->sdone_max = 0; memset(&g_steady_count, 0, sizeof g_steady_count); logged = now;
		}
		sleep_ns(busy ? 700000 : 2000000);
	}
	return 0;
}
