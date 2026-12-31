#define main leak_main
#include "../../tools/quest3_leak.c"
#undef main
extern double sin(double), cos(double);

static struct dev *run = &devs[0];
static int turned, copied, sent;
static void *token = &token;
static struct swapchain *shown;
static volatile int stop;
static uint64_t start;

static VkResult submit(VkQueue q, uint32_t n, const VkSubmitInfo *s, VkFence f)
{
	struct swapchain *c = shown;
	if (c && s && s->commandBufferCount) {
		for (int k = 0; c->tw && k < c->kn; k++) if (c->kstate[k] == 1) { if (((int32_t *)c->tumap[k])[34]) turned++; else copied++; }
	}
	return VK_SUCCESS;
}
static void *clock_thread(void *arg)
{
	uint64_t P = g_panel_P;
	for (uint64_t k = 1; !stop; k++) {
		uint64_t at = start + k * P, now = now_ns();
		if (at > now) sleep_ns(at - now);
		g_tick_ns = at; __atomic_add_fetch(&g_tick, 1, __ATOMIC_SEQ_CST);
	}
	return 0;
}
static void *head_thread(void *arg)
{
	int fd = open("/dev/shm/q2pose", Q_O_RDWR | Q_O_CREAT, 0666); ftruncate(fd, 4096);
	uint8_t *m = mmap(0, 4096, 3, 1, fd, 0); uint32_t n = 2;
	while (!stop) {
		double t = now_ns() * 1e-9, a = 0.5 * sin(12 * t), w = 6 * cos(12 * t), o[8] = { cos(a / 2), 0, sin(a / 2), 0, t, 0, w, 0 };
		__atomic_store_n((uint32_t *)m, n + 1, __ATOMIC_SEQ_CST); memcpy(m + 8, o, 64); __atomic_store_n((uint32_t *)m, n += 2, __ATOMIC_SEQ_CST);
		sleep_ns(1000000);
	}
	return 0;
}
static struct { int k; uint64_t shown; } orders[1024];
static volatile unsigned came;
static void *order_thread(void *arg)
{
	char b[256]; uint64_t P = g_panel_P, last = 0;
	recv(srv, b, sizeof b, 0);
	while (!stop) {
		long n = recv(srv, b, sizeof b, 0); if (n <= 0) break;
		for (long at = 0; at + 4 <= n; at += 4) {
			uint64_t next = start + ((now_ns() + 9100000 - start) / P + 1) * P;
			if (next <= last) next = last + P;
			orders[came % 1024].k = b[at + 2] - '0'; orders[came % 1024].shown = last = next;
			__atomic_add_fetch(&came, 1, __ATOMIC_SEQ_CST);
		}
	}
	return 0;
}
static void *screen_thread(void *arg)
{
	while (!stop) {
		if (sent == came) { sleep_ns(200000); continue; }
		uint64_t now = now_ns(), at = orders[sent % 1024].shown;
		if (at > now) sleep_ns(at - now);
		char m[64]; int l = snprintf(m, sizeof m, "D %d %llu\n", orders[sent % 1024].k, (unsigned long long)at); write(srv, m, l); sent++;
	}
	return 0;
}
int main(void)
{
	setenv("Q2VR_QUEST3", "1", 1); int steady = !getenv("PLAIN"); setenv("Q2VR_STEADY", steady ? "1" : "0", 1); setenv("Q2VR_PANEL_HZ", "72", 1); setenv("Q2VR_KMSTRIM", "0", 1); setenv("Q2VR_STEADYMODE", "1", 1);
	qthread a, b, h; pthread_create(&h, 0, head_thread, 0); sleep_ns(50000000);
	leak_main();
	*run = *(struct dev *)the_device; run->key = token; run->queue = (void *)&token; run->QueueSubmit = (void *)submit; g_panel_P = 13888889; start = now_ns();
	VkSwapchainCreateInfoKHR ci = { VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR }; ci.minImageCount = 3; ci.imageExtent.width = 3264; ci.imageExtent.height = 1744;
	ci.imageFormat = VK_FORMAT_B8G8R8A8_SRGB; ci.imageArrayLayers = 1;
	VkSwapchainKHR s = 0; offer = 1; fail_at = 0;
	pthread_create(&a, 0, clock_thread, 0); sleep_ns(50000000);
	CHECK(create_swapchain(run, &ci, &s) == VK_SUCCESS, "%s", "swapchain");
	struct swapchain *c = shown = sc_of(s); CHECK(!c->tw == !steady, "%s", "the late turn is set up");
	pthread_create(&b, 0, order_thread, 0); pthread_create(&b, 0, screen_thread, 0);
	for (int k = 0; k < 288; k++) {
		uint32_t i = 9; uint64_t t = g_tick, due;
		while (g_tick == t) sleep_ns(200000);
		CHECK(acquire(run, c, 1000000000ull, 0, 0, &i) == VK_SUCCESS, "picture %d: none free", k);
		sleep_ns(8000000);
		VkPresentInfoKHR pi = { VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, 0, 0, 0, 1, &s, &i };
		CHECK(q_QueuePresentKHR((VkQueue)&token, &pi) == VK_SUCCESS, "%s", "present");
	}
	uint64_t on = 0, all = 0; for (int k = 0; k < 48; k++) { all += c->t2p_hist[k]; if (k == 13 || k == 14 || k == 27 || k == 28) on += c->t2p_hist[k]; }
	printf("%d pictures shown, %d turned, %d as they were, %llu of %llu on time\n", sent, turned, copied, (unsigned long long)on, (unsigned long long)all);
	double late = 0; for (int k = 0; k < 48; k++) late += (double)k * c->t2p_hist[k] / all; printf("%.1f ms from the tick to the screen\n", late);
	CHECK(late < 28.1, "%.1f", late); CHECK(!steady || turned > 270, "%d", turned);
	CHECK(sent > 270, "%d", sent); CHECK(on * 10 > all * 9, "%s", "late");
	stop = 1; destroy_swapchain(run, c);
	printf("the late turn runs\n");
	return 0;
}
