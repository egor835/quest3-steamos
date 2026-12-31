#include "../../image/src/layer/q2vrdisplay.c"
extern int printf(const char *, ...);
extern void exit(int);
#define CHECK(x) do { if (!(x)) { printf("FAILED line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static struct { int plain; uint64_t size; } made[64];
static int count;
static VkResult create(VkDevice device, const VkImageCreateInfo *info, const void *allocator, VkImage *image)
{
	int list = 0;
	for (const VkBaseInStructure *p = info->pNext; p; p = p->pNext) list |= p->sType == VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO;
	made[++count].plain = !list;
	made[count].size = (list ? 9285632ull : 9162752ull) * info->arrayLayers;
	*image = (VkImage)(uintptr_t)count;
	return VK_SUCCESS;
}
static void needs(VkDevice device, VkImage image, VkMemoryRequirements *out) { out->size = made[(uintptr_t)image].size; out->alignment = 4096; out->memoryTypeBits = 7; }
static VkResult allocate(VkDevice device, const VkMemoryAllocateInfo *info, const void *allocator, VkDeviceMemory *memory) { *memory = (VkDeviceMemory)1; return VK_SUCCESS; }

static struct dev *d = &devs[0];
static int key;
static void *handle = &key;

static int share(uint32_t flags, uint32_t layers, uint64_t given)
{
	VkFormat formats[] = { VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R8G8B8A8_SRGB };
	VkImageFormatListCreateInfo list = { VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO, 0, 2, formats };
	VkExternalMemoryImageCreateInfo outside = { VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO, &list, VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT };
	VkImageCreateInfo info = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, &outside, flags, VK_IMAGE_TYPE_2D, VK_FORMAT_R8G8B8A8_SRGB, { 1440, 1556, 1 }, 1, layers, VK_SAMPLE_COUNT_1_BIT, VK_IMAGE_TILING_OPTIMAL, 0x17 };
	VkImage image;
	CHECK(q_CreateImage((VkDevice)&handle, &info, 0, &image) == VK_SUCCESS);
	int number = count;
	VkMemoryDedicatedAllocateInfo own = { VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO, 0, image, 0 };
	VkImportMemoryFdInfoKHR import = { VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR, &own, VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT, 0 };
	VkMemoryAllocateInfo memory = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &import, given, 0 };
	VkDeviceMemory result;
	CHECK(q_AllocateMemory((VkDevice)&handle, &memory, 0, &result) == VK_SUCCESS);
	return made[number].plain;
}

int main(void)
{
	setenv("SteamGameId", "999999991", 1);
	setenv("Q2VR_EXTLINEAR", "0", 1);
	setenv("Q2VR_GAMELINEAR", "2", 1);
	unlink("/tmp/q2share-999999991-0");
	unlink("/tmp/q2share-999999991-1");
	d->key = handle; d->dev = (VkDevice)&handle;
	d->CreateImage = (void *)create; d->GetImageMemoryRequirements = (void *)needs; d->AllocateMemory = (void *)allocate;
	CHECK(dev_of(&handle) == d);
	for (int k = 0; k < 3; k++) CHECK(share(0x8, 1, 9285632) == 0);
	for (int k = 0; k < 3; k++) CHECK(share(0x108, 2, 18325504) == 1);
	CHECK(open("/tmp/q2share-999999991-1", 0) < 0);
	CHECK(share(0x108, 2, 18571264) == 1);
	for (int k = 0; k < 3; k++) CHECK(share(0x108, 2, 18571264) == 0);
	g_sh_plain[1] = -1;
	CHECK(share(0x108, 2, 18571264) == 0);
	g_sh_plain[1] = 1;
	CHECK(share(0x108, 2, 18325504) == 1);
	VkImage again;
	VkExternalMemoryImageCreateInfo outside = { VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO, 0, VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT };
	VkImageCreateInfo depth = { VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, &outside, 0, VK_IMAGE_TYPE_2D, VK_FORMAT_D24_UNORM_S8_UINT, { 1440, 1556, 1 }, 1, 2, VK_SAMPLE_COUNT_1_BIT, VK_IMAGE_TILING_OPTIMAL, 0x24 };
	count--;
	CHECK(q_CreateImage((VkDevice)&handle, &depth, 0, &again) == VK_SUCCESS);
	VkMemoryDedicatedAllocateInfo own = { VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO, 0, again, 0 };
	VkImportMemoryFdInfoKHR import = { VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR, &own, VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT, 0 };
	VkMemoryAllocateInfo memory = { VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, &import, 18923520, 0 };
	VkDeviceMemory result;
	CHECK(q_AllocateMemory((VkDevice)&handle, &memory, 0, &result) == VK_SUCCESS);
	CHECK(share(0x108, 2, 18325504) == 1);
	CHECK(share(0x8, 1, 9162752) == 0);
	CHECK(share(0x8, 1, 9162752) == 1);
	unlink("/tmp/q2share-999999991-0");
	unlink("/tmp/q2share-999999991-1");
	printf("shared pictures: OK\n");
	return 0;
}
