#define W_TAB 2048
#define W_IMAGES 24
#define W_BUFFERS 12
#define W_KEEP 1024

struct w_entry { uint64_t key; uint64_t v[4]; uint32_t n[8]; };
enum { W_IMAGE, W_VIEW, W_FRAME, W_SHADER, W_PIPE, W_KINDS };
static struct w_entry w_tab[W_KINDS][W_TAB];
struct w_set { uint64_t key; uint8_t images, buffers; struct { uint32_t binding; uint64_t view; } image[W_IMAGES]; struct { uint32_t binding; uint64_t buffer, off; } buffer[W_BUFFERS]; };
static struct w_set w_sets[W_TAB];
static struct { uint64_t buffer, off; uint32_t size; float data[W_KEEP / 4]; } w_kept[64];
static unsigned w_nkept;
static struct w_cb { VkCommandBuffer cb; uint64_t target, pipe, sets[8]; int area[4]; float view[4]; unsigned draws; } w_cbs[16];
static qmutex w_lock;
static int w_stage, w_done, w_lines;
static uint64_t w_last, w_seen;

static int w_active(void)
{
	static int on = -1;
	if (on >= 0) return on;
	char c[32] = { 0 };
	int f = open("/proc/self/comm", 0);
	if (f >= 0) { long n = read(f, c, sizeof c - 1); c[n > 0 ? n : 0] = 0; close(f); }
	on = envi("Q2VR_WATCH", envi("Q2VR_QUEST3", 0) && strstr(c, "vrcompositor") == c);
	return on;
}
static struct w_entry *w_find(int kind, uint64_t key, int add)
{
	unsigned at = (unsigned)((key >> 4) * 2654435761u) % W_TAB;
	struct w_entry *free = 0;
	for (int i = 0; i < 32; i++) {
		struct w_entry *e = &w_tab[kind][(at + i) % W_TAB];
		if (e->key == key) return e;
		if (!e->key && !free) free = e;
	}
	if (!add) return 0;
	if (!free) free = &w_tab[kind][at];
	memset(free, 0, sizeof *free);
	free->key = key;
	return free;
}
static struct w_set *w_set_of(uint64_t key, int add)
{
	unsigned at = (unsigned)((key >> 4) * 2654435761u) % W_TAB;
	struct w_set *free = 0;
	for (int i = 0; i < 32; i++) {
		struct w_set *e = &w_sets[(at + i) % W_TAB];
		if (e->key == key) return e;
		if (!e->key && !free) free = e;
	}
	if (!add) return 0;
	if (!free) free = &w_sets[at];
	memset(free, 0, sizeof *free);
	free->key = key;
	return free;
}
static struct w_cb *w_cb_of(VkCommandBuffer cb)
{
	static unsigned next;
	for (int i = 0; i < 16; i++) if (w_cbs[i].cb == cb) return &w_cbs[i];
	struct w_cb *c = &w_cbs[next++ % 16];
	memset(c, 0, sizeof *c);
	c->cb = cb;
	return c;
}
static void w_say(const char *fmt, ...)
{
	char b[400];
	va_list ap;
	if (w_lines++ > 400) return;
	va_start(ap, fmt);
	vsnprintf(b, sizeof b, fmt, ap);
	va_end(ap);
	qlog("watch: %s", b);
}
static int w_name(char *b, int size, uint64_t image)
{
	struct w_entry *e = w_find(W_IMAGE, image, 0);
	if (!e) return snprintf(b, size, "unknown %llx", (unsigned long long)image);
	return snprintf(b, size, "#%u %ux%u/%u f%u%s%s", e->n[7], e->n[0], e->n[1], e->n[2], e->n[3], e->n[4] ? " shared" : "", e->n[5] ? " SCREEN" : "");
}
static int w_view_name(char *b, int size, uint64_t view)
{
	struct w_entry *e = w_find(W_VIEW, view, 0);
	if (!e) return snprintf(b, size, "no view %llx", (unsigned long long)view);
	int n = w_name(b, size, e->v[0]);
	if (n > size - 16) return n;
	return n + snprintf(b + n, size - n, " as f%u l%u", e->n[0], e->n[1]);
}
static int w_is_view_picture(uint64_t image)
{
	struct w_entry *e = w_find(W_IMAGE, image, 0);
	return e && e->n[4] && !e->n[5] && e->n[0] >= 1024 && e->n[1] >= 512 && e->n[2] == 1 && (e->n[6] & VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT);
}
static void w_note_image(uint64_t image, uint32_t w, uint32_t h, uint32_t layers, uint32_t fmt, uint32_t usage, int shared, int screen)
{
	static uint32_t number;
	pthread_mutex_lock(&w_lock);
	struct w_entry *e = w_find(W_IMAGE, image, 1);
	uint32_t old = e->n[5] && screen ? e->n[7] : ++number;
	uint32_t n[8] = { w, h, layers, fmt, (uint32_t)shared, (uint32_t)screen, usage, old };
	memcpy(e->n, n, sizeof n);
	pthread_mutex_unlock(&w_lock);
	if (shared && w >= 1024) { char b[120]; w_name(b, sizeof b, image); qlog("watch: new picture %s, usage 0x%x", b, usage); }
}
static void w_pass(VkCommandBuffer cb, uint64_t view, const VkRect2D *area)
{
	pthread_mutex_lock(&w_lock);
	struct w_cb *c = w_cb_of(cb);
	struct w_entry *e = w_find(W_VIEW, view, 0);
	c->target = view; c->draws = 0;
	c->area[0] = area->offset.x; c->area[1] = area->offset.y; c->area[2] = (int)area->extent.width; c->area[3] = (int)area->extent.height;
	if (e && w_is_view_picture(e->v[0])) w_seen = now_ns();
	if (w_stage == 2) { char b[160]; w_view_name(b, sizeof b, view); w_say("draw into %s, area %d %d %d %d", b, c->area[0], c->area[1], c->area[2], c->area[3]); }
	pthread_mutex_unlock(&w_lock);
}
static void w_numbers(uint64_t buffer, uint64_t off, uint32_t binding)
{
	for (unsigned k = w_nkept; k-- > 0 && k + 64 >= w_nkept;) {
		unsigned i = k % 64;
		if (w_kept[i].buffer != buffer || w_kept[i].off > off || off >= w_kept[i].off + w_kept[i].size) continue;
		unsigned from = (unsigned)(off - w_kept[i].off) / 4, to = w_kept[i].size / 4;
		if (to > from + 160) to = from + 160;
		for (unsigned at = from; at < to; at += 8) {
			char b[200]; int n = 0;
			for (unsigned j = at; j < at + 8 && j < to; j++) {
				float x = w_kept[i].data[j]; int bad = !(x > -1e7f && x < 1e7f);
				long m = bad ? 0 : (long)(x * 10000 + (x < 0 ? -.5f : .5f));
				uint32_t raw; memcpy(&raw, &x, 4);
				n += (bad || (!m && raw)) ? snprintf(b + n, sizeof b - n, " x%x", raw) : snprintf(b + n, sizeof b - n, " %s%ld.%04ld", m < 0 ? "-" : "", (m < 0 ? -m : m) / 10000, (m < 0 ? -m : m) % 10000);
			}
			w_say("  b%u +%u:%s", binding, (at - from) * 4, b);
		}
		return;
	}
	w_say("  b%u: numbers not seen", binding);
}
static void w_draw(VkCommandBuffer cb, uint32_t count)
{
	if (w_stage != 2) return;
	pthread_mutex_lock(&w_lock);
	struct w_cb *c = w_cb_of(cb);
	struct w_entry *p = w_find(W_PIPE, c->pipe, 0), *t = w_find(W_VIEW, c->target, 0);
	int ours = t && w_is_view_picture(t->v[0]);
	if (c->draws++ < 6 || ours) {
		w_say(" shaders %08x %08x, %u points, port %d %d %d %d", p ? p->n[0] : 0, p ? p->n[1] : 0, count, (int)c->view[0], (int)c->view[1], (int)c->view[2], (int)c->view[3]);
		for (int s = 0; s < 8; s++) {
			struct w_set *set = c->sets[s] ? w_set_of(c->sets[s], 0) : 0;
			if (!set) { if (c->sets[s]) w_say("  set %d not known", s); continue; }
			for (int i = 0; i < set->images; i++) { char b[160]; w_view_name(b, sizeof b, set->image[i].view); w_say("  from b%u: %s", set->image[i].binding, b); }
			if (ours) for (int i = 0; i < set->buffers; i++) w_numbers(set->buffer[i].buffer, set->buffer[i].off, set->buffer[i].binding);
		}
	}
	pthread_mutex_unlock(&w_lock);
}
static void w_frame(void)
{
	pthread_mutex_lock(&w_lock);
	uint64_t t = now_ns();
	if (w_stage == 2) { w_say("end of the frame"); w_stage = 0; w_done++; w_last = t; }
	else if (w_stage == 1) { w_stage = 2; w_lines = 0; w_nkept = 0; w_say("one frame of SteamVR, number %d", w_done + 1); }
	else if (w_done < 3 && w_seen && t - w_seen < 1000000000ull && (!w_done || t - w_last > 45000000000ull)) w_stage = 1;
	pthread_mutex_unlock(&w_lock);
}

static PFN_vkCreateImage wn_CreateImage; static PFN_vkCreateImageView wn_CreateImageView; static PFN_vkCreateFramebuffer wn_CreateFramebuffer;
static PFN_vkCreateShaderModule wn_CreateShaderModule; static PFN_vkCreateGraphicsPipelines wn_CreateGraphicsPipelines; static PFN_vkGetSwapchainImagesKHR wn_GetSwapchainImagesKHR;
static PFN_vkUpdateDescriptorSets wn_UpdateDescriptorSets; static PFN_vkCmdBeginRenderPass wn_CmdBeginRenderPass; static PFN_vkCmdBeginRenderPass2 wn_CmdBeginRenderPass2, wn_CmdBeginRenderPass2KHR;
static PFN_vkCmdBeginRendering wn_CmdBeginRendering, wn_CmdBeginRenderingKHR; static PFN_vkCmdBindPipeline wn_CmdBindPipeline; static PFN_vkCmdBindDescriptorSets wn_CmdBindDescriptorSets;
static PFN_vkCmdSetViewport wn_CmdSetViewport; static PFN_vkCmdDraw wn_CmdDraw; static PFN_vkCmdDrawIndexed wn_CmdDrawIndexed; static PFN_vkCmdUpdateBuffer wn_CmdUpdateBuffer;
static PFN_vkCmdBlitImage wn_CmdBlitImage; static PFN_vkCmdCopyImage wn_CmdCopyImage; static PFN_vkCmdResolveImage wn_CmdResolveImage; static PFN_vkQueuePresentKHR wn_QueuePresentKHR;
static PFN_vkCmdDispatch wn_CmdDispatch;

static VKAPI_ATTR VkResult VKAPI_CALL w_CreateImage(VkDevice dv, const VkImageCreateInfo *ci, const VkAllocationCallbacks *a, VkImage *im)
{
	VkResult r = wn_CreateImage(dv, ci, a, im);
	if (r) return r;
	int shared = 0;
	for (const VkBaseInStructure *p = ci->pNext; p; p = p->pNext) if (p->sType == VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO && ((const VkExternalMemoryImageCreateInfo *)p)->handleTypes) shared = 1;
	w_note_image((uint64_t)*im, ci->extent.width, ci->extent.height, ci->arrayLayers, ci->format, ci->usage, shared, 0);
	return r;
}
static VKAPI_ATTR VkResult VKAPI_CALL w_GetSwapchainImagesKHR(VkDevice dv, VkSwapchainKHR s, uint32_t *n, VkImage *img)
{
	VkResult r = wn_GetSwapchainImagesKHR(dv, s, n, img);
	struct swapchain *c = sc_of(s);
	if (img && r >= 0) for (uint32_t i = 0; i < *n; i++) w_note_image((uint64_t)img[i], c ? c->ext.width : 0, c ? c->ext.height : 0, 1, c ? c->fmt : 0, 0, 0, 1);
	return r;
}
static VKAPI_ATTR VkResult VKAPI_CALL w_CreateImageView(VkDevice dv, const VkImageViewCreateInfo *ci, const VkAllocationCallbacks *a, VkImageView *v)
{
	VkResult r = wn_CreateImageView(dv, ci, a, v);
	if (r) return r;
	pthread_mutex_lock(&w_lock);
	struct w_entry *e = w_find(W_VIEW, (uint64_t)*v, 1);
	e->v[0] = (uint64_t)ci->image; e->n[0] = ci->format; e->n[1] = ci->subresourceRange.baseArrayLayer;
	pthread_mutex_unlock(&w_lock);
	return r;
}
static VKAPI_ATTR VkResult VKAPI_CALL w_CreateFramebuffer(VkDevice dv, const VkFramebufferCreateInfo *ci, const VkAllocationCallbacks *a, VkFramebuffer *f)
{
	VkResult r = wn_CreateFramebuffer(dv, ci, a, f);
	if (r) return r;
	pthread_mutex_lock(&w_lock);
	struct w_entry *e = w_find(W_FRAME, (uint64_t)*f, 1);
	e->v[0] = !(ci->flags & VK_FRAMEBUFFER_CREATE_IMAGELESS_BIT) && ci->attachmentCount ? (uint64_t)ci->pAttachments[0] : 0;
	pthread_mutex_unlock(&w_lock);
	return r;
}
static VKAPI_ATTR VkResult VKAPI_CALL w_CreateShaderModule(VkDevice dv, const VkShaderModuleCreateInfo *ci, const VkAllocationCallbacks *a, VkShaderModule *m)
{
	VkResult r = wn_CreateShaderModule(dv, ci, a, m);
	if (r) return r;
	uint32_t h = 2166136261u;
	for (size_t i = 0; i < ci->codeSize / 4; i++) h = (h ^ ci->pCode[i]) * 16777619u;
	pthread_mutex_lock(&w_lock);
	w_find(W_SHADER, (uint64_t)*m, 1)->n[0] = h;
	pthread_mutex_unlock(&w_lock);
	return r;
}
static VKAPI_ATTR VkResult VKAPI_CALL w_CreateGraphicsPipelines(VkDevice dv, VkPipelineCache pc, uint32_t n, const VkGraphicsPipelineCreateInfo *ci, const VkAllocationCallbacks *a, VkPipeline *p)
{
	VkResult r = wn_CreateGraphicsPipelines(dv, pc, n, ci, a, p);
	if (r < 0) return r;
	pthread_mutex_lock(&w_lock);
	for (uint32_t i = 0; i < n; i++) {
		if (!p[i]) continue;
		struct w_entry *e = w_find(W_PIPE, (uint64_t)p[i], 1);
		for (uint32_t s = 0; s < ci[i].stageCount; s++) {
			struct w_entry *m = w_find(W_SHADER, (uint64_t)ci[i].pStages[s].module, 0);
			if (ci[i].pStages[s].stage == VK_SHADER_STAGE_VERTEX_BIT) e->n[0] = m ? m->n[0] : 1;
			if (ci[i].pStages[s].stage == VK_SHADER_STAGE_FRAGMENT_BIT) e->n[1] = m ? m->n[0] : 1;
		}
	}
	pthread_mutex_unlock(&w_lock);
	return r;
}
static VKAPI_ATTR void VKAPI_CALL w_UpdateDescriptorSets(VkDevice dv, uint32_t n, const VkWriteDescriptorSet *w, uint32_t nc, const VkCopyDescriptorSet *c)
{
	pthread_mutex_lock(&w_lock);
	for (uint32_t i = 0; i < n; i++) {
		int image = w[i].descriptorType >= VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER && w[i].descriptorType <= VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
		int buffer = w[i].descriptorType == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER || w[i].descriptorType == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
		if (!image && !buffer) continue;
		struct w_set *s = w_set_of((uint64_t)w[i].dstSet, 1);
		for (uint32_t k = 0; k < w[i].descriptorCount; k++) {
			uint32_t b = w[i].dstBinding * 100 + w[i].dstArrayElement + k; int at = 0;
			if (image) {
				while (at < s->images && s->image[at].binding != b) at++;
				if (at >= W_IMAGES) continue;
				if (at == s->images) s->images++;
				s->image[at].binding = b; s->image[at].view = (uint64_t)w[i].pImageInfo[k].imageView;
			} else {
				while (at < s->buffers && s->buffer[at].binding != b) at++;
				if (at >= W_BUFFERS) continue;
				if (at == s->buffers) s->buffers++;
				s->buffer[at].binding = b; s->buffer[at].buffer = (uint64_t)w[i].pBufferInfo[k].buffer; s->buffer[at].off = w[i].pBufferInfo[k].offset;
			}
		}
	}
	pthread_mutex_unlock(&w_lock);
	wn_UpdateDescriptorSets(dv, n, w, nc, c);
}
static void w_begin(VkCommandBuffer cb, const VkRenderPassBeginInfo *b)
{
	struct w_entry *f = w_find(W_FRAME, (uint64_t)b->framebuffer, 0);
	uint64_t view = f ? f->v[0] : 0;
	for (const VkBaseInStructure *p = b->pNext; p; p = p->pNext) if (p->sType == VK_STRUCTURE_TYPE_RENDER_PASS_ATTACHMENT_BEGIN_INFO && ((const VkRenderPassAttachmentBeginInfo *)p)->attachmentCount)
		view = (uint64_t)((const VkRenderPassAttachmentBeginInfo *)p)->pAttachments[0];
	w_pass(cb, view, &b->renderArea);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdBeginRenderPass(VkCommandBuffer cb, const VkRenderPassBeginInfo *b, VkSubpassContents c) { w_begin(cb, b); wn_CmdBeginRenderPass(cb, b, c); }
static VKAPI_ATTR void VKAPI_CALL w_CmdBeginRenderPass2(VkCommandBuffer cb, const VkRenderPassBeginInfo *b, const VkSubpassBeginInfo *s) { w_begin(cb, b); wn_CmdBeginRenderPass2(cb, b, s); }
static VKAPI_ATTR void VKAPI_CALL w_CmdBeginRenderPass2KHR(VkCommandBuffer cb, const VkRenderPassBeginInfo *b, const VkSubpassBeginInfo *s) { w_begin(cb, b); wn_CmdBeginRenderPass2KHR(cb, b, s); }
static VKAPI_ATTR void VKAPI_CALL w_CmdBeginRendering(VkCommandBuffer cb, const VkRenderingInfo *i) { w_pass(cb, i->colorAttachmentCount ? (uint64_t)i->pColorAttachments[0].imageView : 0, &i->renderArea); wn_CmdBeginRendering(cb, i); }
static VKAPI_ATTR void VKAPI_CALL w_CmdBeginRenderingKHR(VkCommandBuffer cb, const VkRenderingInfo *i) { w_pass(cb, i->colorAttachmentCount ? (uint64_t)i->pColorAttachments[0].imageView : 0, &i->renderArea); wn_CmdBeginRenderingKHR(cb, i); }
static VKAPI_ATTR void VKAPI_CALL w_CmdBindPipeline(VkCommandBuffer cb, VkPipelineBindPoint bp, VkPipeline p)
{
	if (bp == VK_PIPELINE_BIND_POINT_GRAPHICS) { pthread_mutex_lock(&w_lock); w_cb_of(cb)->pipe = (uint64_t)p; pthread_mutex_unlock(&w_lock); }
	wn_CmdBindPipeline(cb, bp, p);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdBindDescriptorSets(VkCommandBuffer cb, VkPipelineBindPoint bp, VkPipelineLayout pl, uint32_t first, uint32_t n, const VkDescriptorSet *s, uint32_t nd, const uint32_t *d)
{
	if (bp == VK_PIPELINE_BIND_POINT_GRAPHICS) { pthread_mutex_lock(&w_lock); struct w_cb *c = w_cb_of(cb); for (uint32_t i = 0; i < n && first + i < 8; i++) c->sets[first + i] = (uint64_t)s[i]; pthread_mutex_unlock(&w_lock); }
	wn_CmdBindDescriptorSets(cb, bp, pl, first, n, s, nd, d);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdSetViewport(VkCommandBuffer cb, uint32_t first, uint32_t n, const VkViewport *v)
{
	if (!first && n) { pthread_mutex_lock(&w_lock); struct w_cb *c = w_cb_of(cb); c->view[0] = v->x; c->view[1] = v->y; c->view[2] = v->width; c->view[3] = v->height; pthread_mutex_unlock(&w_lock); }
	wn_CmdSetViewport(cb, first, n, v);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdDraw(VkCommandBuffer cb, uint32_t vc, uint32_t ic, uint32_t fv, uint32_t fi) { w_draw(cb, vc); wn_CmdDraw(cb, vc, ic, fv, fi); }
static VKAPI_ATTR void VKAPI_CALL w_CmdDrawIndexed(VkCommandBuffer cb, uint32_t n, uint32_t ic, uint32_t fi, int32_t vo, uint32_t fin) { w_draw(cb, n); wn_CmdDrawIndexed(cb, n, ic, fi, vo, fin); }
static VKAPI_ATTR void VKAPI_CALL w_CmdDispatch(VkCommandBuffer cb, uint32_t x, uint32_t y, uint32_t z)
{
	if (w_stage == 2) { pthread_mutex_lock(&w_lock); w_say("compute %u %u %u", x, y, z); pthread_mutex_unlock(&w_lock); }
	wn_CmdDispatch(cb, x, y, z);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdUpdateBuffer(VkCommandBuffer cb, VkBuffer b, VkDeviceSize o, VkDeviceSize n, const void *p)
{
	if (w_stage == 2) {
		pthread_mutex_lock(&w_lock);
		unsigned i = w_nkept++ % 64;
		w_kept[i].buffer = (uint64_t)b; w_kept[i].off = o; w_kept[i].size = n < W_KEEP ? (uint32_t)n : W_KEEP;
		memcpy(w_kept[i].data, p, w_kept[i].size);
		pthread_mutex_unlock(&w_lock);
	}
	wn_CmdUpdateBuffer(cb, b, o, n, p);
}
static void w_copy(const char *what, VkImage s, VkImage d, const int *f, const int *t)
{
	char a[120], b[120];
	pthread_mutex_lock(&w_lock);
	if (w_is_view_picture((uint64_t)d)) w_seen = now_ns();
	if (w_stage == 2) { w_name(a, sizeof a, (uint64_t)s); w_name(b, sizeof b, (uint64_t)d); w_say("%s %s (%d %d %d %d) to %s (%d %d %d %d)", what, a, f[0], f[1], f[2], f[3], b, t[0], t[1], t[2], t[3]); }
	pthread_mutex_unlock(&w_lock);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdBlitImage(VkCommandBuffer cb, VkImage s, VkImageLayout sl, VkImage d, VkImageLayout dl, uint32_t n, const VkImageBlit *r, VkFilter q)
{
	if (n) { int f[4] = { r->srcOffsets[0].x, r->srcOffsets[0].y, r->srcOffsets[1].x, r->srcOffsets[1].y }, t[4] = { r->dstOffsets[0].x, r->dstOffsets[0].y, r->dstOffsets[1].x, r->dstOffsets[1].y }; w_copy("scale", s, d, f, t); }
	wn_CmdBlitImage(cb, s, sl, d, dl, n, r, q);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdCopyImage(VkCommandBuffer cb, VkImage s, VkImageLayout sl, VkImage d, VkImageLayout dl, uint32_t n, const VkImageCopy *r)
{
	if (n) { int f[4] = { r->srcOffset.x, r->srcOffset.y, (int)r->extent.width, (int)r->extent.height }, t[4] = { r->dstOffset.x, r->dstOffset.y, (int)r->srcSubresource.baseArrayLayer, (int)r->dstSubresource.baseArrayLayer }; w_copy("copy", s, d, f, t); }
	wn_CmdCopyImage(cb, s, sl, d, dl, n, r);
}
static VKAPI_ATTR void VKAPI_CALL w_CmdResolveImage(VkCommandBuffer cb, VkImage s, VkImageLayout sl, VkImage d, VkImageLayout dl, uint32_t n, const VkImageResolve *r)
{
	if (n) { int f[4] = { r->srcOffset.x, r->srcOffset.y, (int)r->extent.width, (int)r->extent.height }, t[4] = { r->dstOffset.x, r->dstOffset.y, 0, 0 }; w_copy("resolve", s, d, f, t); }
	wn_CmdResolveImage(cb, s, sl, d, dl, n, r);
}
static VKAPI_ATTR VkResult VKAPI_CALL w_QueuePresentKHR(VkQueue q, const VkPresentInfoKHR *p) { w_frame(); return wn_QueuePresentKHR(q, p); }

static const struct { const char *name; void *fn; void **next; } w_fns[] = {
#define W(n) { "vk" #n, (void *)w_##n, (void **)&wn_##n },
	W(CreateImage) W(CreateImageView) W(CreateFramebuffer) W(CreateShaderModule) W(CreateGraphicsPipelines) W(GetSwapchainImagesKHR) W(UpdateDescriptorSets)
	W(CmdBeginRenderPass) W(CmdBeginRenderPass2) W(CmdBeginRenderPass2KHR) W(CmdBeginRendering) W(CmdBeginRenderingKHR) W(CmdBindPipeline) W(CmdBindDescriptorSets)
	W(CmdSetViewport) W(CmdDraw) W(CmdDrawIndexed) W(CmdDispatch) W(CmdUpdateBuffer) W(CmdBlitImage) W(CmdCopyImage) W(CmdResolveImage) W(QueuePresentKHR)
#undef W
};
static PFN_vkVoidFunction w_proc(const char *name, PFN_vkVoidFunction next)
{
	if (!next || !w_active() || rm_active()) return next;
	for (size_t i = 0; i < sizeof w_fns / sizeof *w_fns; i++) if (!strcmp(w_fns[i].name, name)) { *w_fns[i].next = (void *)next; return (PFN_vkVoidFunction)w_fns[i].fn; }
	return next;
}
