enum { STEADY_CELLS = 64, STEADY_NODES = STEADY_CELLS + 1, STEADY_BYTES = 69632, STEADY_POSES = 64 };
#define STEADY_FOCAL (0.0301937f / (0.0430344f / 2064.0f))
#define STEADY_SHIFT 147.0f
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
static void *steady_thread(void *arg)
{
	struct swapchain *c = arg; struct dev *d = c->d;
	const uint64_t P = g_panel_P;
	uint64_t lead = (uint64_t)envi("Q2VR_STEADYLEAD_US", 7000) * 1000ull, last = 0, settings = 0, logged = now_ns(), late0 = 0;
	int mode = 1, ahead = 26; uint64_t frames = 0, none = 0, copies = 0, lost = 0; double sum = 0, most = 0;
	rt_thread("steady", 71);
	while (!c->dead) {
		uint64_t now = now_ns(), tick = g_tick_ns;
		if (!tick) { sleep_ns(5000000); continue; }
		if (now - settings > 500000000ull) {
			settings = now;
			mode = file_int("/var/lib/q2/steady", 1); ahead = file_int("/var/lib/q2/aheadms", envi("Q2VR_PHOTON_MS", 26));
		}
		steady_sample();
		uint64_t ref = tick + g_vblead;
		while (ref < now + lead || ref < last + P / 2) ref += P;
		uint64_t wait = ref - lead - now;
		if (wait > 3000000) { sleep_ns(3000000); continue; }
		sleep_ns(wait);
		last = ref;
		steady_sample();
		pthread_mutex_lock(&c->lock);
		if (c->dead) { pthread_mutex_unlock(&c->lock); break; }
		int i = c->held, kk = -1;
		if (i >= 0 && c->state[i] == 3 && now_ns() - c->tpres[i] < 500000000ull) {
			for (int j = 0; j < c->kn && kk < 0; j++) if (c->kstate[j] == 0) kk = j;
			if (kk < 0) lost++;
		}
		if (kk >= 0) {
			uint64_t T = c->acq_tns[i], after = (uint64_t)ahead * 1000000ull, taken = T + 1000000 - (mode == 2 ? P : 0);
			double r[4] = { 1, 0, 0, 0 }, degrees = 0;
			int turn = mode && steady_turn(taken, T + P + after, ref + after - P, r);
			if (turn) degrees = 2 * tw_sqrt(r[1] * r[1] + r[2] * r[2] + r[3] * r[3]) * 57.29578; else none++;
			if (degrees < 0.02 || degrees > 15) { copies++; turn = 0; }
			else { sum += degrees; if (degrees > most) most = degrees; steady_grid((float *)((char *)c->tgrid + (size_t)kk * STEADY_BYTES), r, (float)c->ext.width, (float)c->ext.height); }
			((volatile int32_t *)c->tumap[kk])[34] = turn;
			__atomic_thread_fence(__ATOMIC_SEQ_CST);
			frames++;
			c->kstate[kk] = 1; c->state[i] = 2; c->ktns[kk] = T; c->kref[kk] = ref; c->ktsub[kk] = now_ns();
			VkSubmitInfo si = { VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 0, 0, 0, 1, &c->kcmd[i][kk], 0, 0 };
			struct qlk_e *L = qlk(d->queue, "steady"); VkResult e = d->QueueSubmit(d->queue, 1, &si, c->fence[i]); qulk(L);
			if (e) { c->kstate[kk] = 0; c->state[i] = 3; c->kref[kk] = 0; qlog("steady: the graphics chip refused (%d)", (int)e); }
			else {
				int at = c->qt % (MAXIMG * 2);
				c->q[at] = i; c->qk[at] = kk; c->qid[at] = 0; c->qr[at] = 1; c->qt++; c->rewarps++;
				pthread_cond_broadcast(&c->cond);
			}
		}
		pthread_mutex_unlock(&c->lock);
		now = now_ns();
		if (now - logged > 10000000000ull) {
			uint64_t late = c->slate - late0, n = c->sdone_n;
			qlog("steady: %llu pictures, setting %d, %d ms ahead: turned by %.3f degrees on average, %.2f at most; %llu copied as they are, %llu without a head position, %llu without a free buffer",
			     (unsigned long long)frames, mode, ahead, frames > copies ? sum / (double)(frames - copies) : 0.0, most, (unsigned long long)copies, (unsigned long long)none, (unsigned long long)lost);
			qlog("steady: started %.1f ms before the refresh, done after %.2f ms, %.2f at most, %llu shown one refresh late", (double)lead / 1e6,
			     n ? (double)c->sdone_sum / (double)n / 1e6 : 0.0, (double)c->sdone_max / 1e6, (unsigned long long)late);
			if (late > frames / 100 && lead < 11000000) lead += 1000000;
			late0 = c->slate; c->sdone_sum = c->sdone_n = c->sdone_max = 0;
			frames = none = copies = lost = 0; sum = most = 0; logged = now;
		}
	}
	return 0;
}
