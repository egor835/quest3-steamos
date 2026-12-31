#include "q2vrdisplay.c"

extern void exit(int);
static int calls;
static uint64_t made = 0x100000;
#define NEW(p) (*(uint64_t *)(p) = made += 64)
static VKAPI_ATTR VkResult VKAPI_CALL f_image(VkDevice d, const VkImageCreateInfo *c, const VkAllocationCallbacks *a, VkImage *o) { NEW(o); return 0; }
static VKAPI_ATTR VkResult VKAPI_CALL f_view(VkDevice d, const VkImageViewCreateInfo *c, const VkAllocationCallbacks *a, VkImageView *o) { NEW(o); return 0; }
static VKAPI_ATTR VkResult VKAPI_CALL f_frame(VkDevice d, const VkFramebufferCreateInfo *c, const VkAllocationCallbacks *a, VkFramebuffer *o) { NEW(o); return 0; }
static VKAPI_ATTR VkResult VKAPI_CALL f_shader(VkDevice d, const VkShaderModuleCreateInfo *c, const VkAllocationCallbacks *a, VkShaderModule *o) { NEW(o); return 0; }
static VKAPI_ATTR VkResult VKAPI_CALL f_pipe(VkDevice d, VkPipelineCache p, uint32_t n, const VkGraphicsPipelineCreateInfo *c, const VkAllocationCallbacks *a, VkPipeline *o) { NEW(o); return 0; }
static VKAPI_ATTR void VKAPI_CALL f_sets(VkDevice d, uint32_t n, const VkWriteDescriptorSet *w, uint32_t m, const VkCopyDescriptorSet *c) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_begin(VkCommandBuffer c, const VkRenderPassBeginInfo *b, VkSubpassContents s) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_bindp(VkCommandBuffer c, VkPipelineBindPoint b, VkPipeline p) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_binds(VkCommandBuffer c, VkPipelineBindPoint b, VkPipelineLayout l, uint32_t f, uint32_t n, const VkDescriptorSet *s, uint32_t m, const uint32_t *o) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_port(VkCommandBuffer c, uint32_t f, uint32_t n, const VkViewport *v) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_draw(VkCommandBuffer c, uint32_t a, uint32_t b, uint32_t d, uint32_t e) { calls++; }
static VKAPI_ATTR void VKAPI_CALL f_update(VkCommandBuffer c, VkBuffer b, VkDeviceSize o, VkDeviceSize n, const void *p) { calls++; }
static VKAPI_ATTR VkResult VKAPI_CALL f_present(VkQueue q, const VkPresentInfoKHR *p) { calls++; return 0; }
#define USE(type, name, fn) type name = (type)w_proc("vk" #name, (PFN_vkVoidFunction)fn)

int main(void)
{
	USE(PFN_vkCreateImage, CreateImage, f_image); USE(PFN_vkCreateImageView, CreateImageView, f_view); USE(PFN_vkCreateFramebuffer, CreateFramebuffer, f_frame);
	USE(PFN_vkCreateShaderModule, CreateShaderModule, f_shader); USE(PFN_vkCreateGraphicsPipelines, CreateGraphicsPipelines, f_pipe); USE(PFN_vkUpdateDescriptorSets, UpdateDescriptorSets, f_sets);
	USE(PFN_vkCmdBeginRenderPass, CmdBeginRenderPass, f_begin); USE(PFN_vkCmdBindPipeline, CmdBindPipeline, f_bindp); USE(PFN_vkCmdBindDescriptorSets, CmdBindDescriptorSets, f_binds);
	USE(PFN_vkCmdSetViewport, CmdSetViewport, f_port); USE(PFN_vkCmdDraw, CmdDraw, f_draw); USE(PFN_vkCmdUpdateBuffer, CmdUpdateBuffer, f_update); USE(PFN_vkQueuePresentKHR, QueuePresentKHR, f_present);
	VkExternalMemoryImageCreateInfo ext = { VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO, 0, 1 };
	VkImageCreateInfo ii = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, &ext, 0, VK_IMAGE_TYPE_2D, 43, { 2048, 1280, 1 }, 1, 1, 1, 0, 0x17 };
	VkImage mirror, eye; CreateImage(0, &ii, 0, &mirror);
	ii.pNext = 0; ii.extent.width = 1440; ii.extent.height = 1556; ii.arrayLayers = 2; CreateImage(0, &ii, 0, &eye);
	VkImageView seen[2];
	VkImageViewCreateInfo vi = { VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, 0, 0, mirror, VK_IMAGE_VIEW_TYPE_2D, 43 }; CreateImageView(0, &vi, 0, &seen[0]);
	vi.image = eye; vi.format = 37; vi.subresourceRange.baseArrayLayer = 1; CreateImageView(0, &vi, 0, &seen[1]);
	VkFramebufferCreateInfo fi = { VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO, 0, 0, 0, 1, &seen[0], 2048, 1280, 1 }; VkFramebuffer fb; CreateFramebuffer(0, &fi, 0, &fb);
	uint32_t code[4] = { 1, 2, 3, 4 };
	VkShaderModuleCreateInfo mi = { VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, 16, code }; VkShaderModule m; CreateShaderModule(0, &mi, 0, &m);
	VkPipelineShaderStageCreateInfo st = { VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_FRAGMENT_BIT, m, "main" };
	VkGraphicsPipelineCreateInfo pi = { VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, 0, 0, 1, &st }; VkPipeline pipe; CreateGraphicsPipelines(0, 0, 1, &pi, 0, &pipe);
	VkDescriptorSet set = (VkDescriptorSet)(uintptr_t)0x7000; VkBuffer buf = (VkBuffer)(uintptr_t)0x9000; VkCommandBuffer cb = (VkCommandBuffer)(uintptr_t)0x5000;
	VkDescriptorImageInfo im = { 0, seen[1], 0 }; VkDescriptorBufferInfo bu = { buf, 16, 64 };
	VkWriteDescriptorSet w[2] = { { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, set, 9, 0, 1, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, &im }, { VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, set, 2, 0, 1, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 0, &bu } };
	UpdateDescriptorSets(0, 2, w, 0, 0);
	VkRenderPassBeginInfo bi = { VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO, 0, 0, fb, { { 0, 0 }, { 1920, 1080 } } };
	VkViewport port = { 0, 0, 960, 1080 }; float numbers[20];
	for (int i = 0; i < 20; i++) numbers[i] = i * 0.25f - 1;
	int before = calls, frames = 40;
	for (int i = 0; i < frames; i++) {
		CmdUpdateBuffer(cb, buf, 0, sizeof numbers, numbers);
		CmdBeginRenderPass(cb, &bi, 0); CmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pipe); CmdSetViewport(cb, 0, 1, &port);
		CmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, 0, 0, 1, &set, 0, 0); CmdDraw(cb, 4, 1, 0, 0);
		QueuePresentKHR(0, 0);
	}
	for (int i = 0; i < 100000; i++) { VkDescriptorSet s = (VkDescriptorSet)(uintptr_t)(0x10000000 + i * 16); w[0].dstSet = w[1].dstSet = s; UpdateDescriptorSets(0, 2, w, 0, 0); vi.image = (VkImage)(uintptr_t)(0x20000000 + i * 8); VkImageView v; CreateImageView(0, &vi, 0, &v); }
	exit(calls - before != frames * 7 + 100000 || w_done != 1);
}
