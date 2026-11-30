/*
 * VK_LAYER_CAMTRACKVR_viewport_compat
 *
 * The GTX 750 Ti (Maxwell 1) driver does not expose
 * VK_EXT_shader_viewport_index_layer, and SteamVR vrcompositor refuses to
 * create its VkDevice without it (VRInitError_Compositor_UnableToCreateDevice,
 * surfaced to apps as VR_Init error 307). This layer advertises the extension
 * and strips it from vkCreateDevice. It is a workaround: shaders that really
 * write gl_Layer/ViewportIndex from the vertex stage make the GPU fault
 * (NVRM Xid 13 "Shader Program Header 9 Error", confirmed 2026-11-29), so
 * vkCreateShaderModule is intercepted and such outputs are turned into plain
 * outputs (spirv_layer_strip.h). Those draws then land on layer/viewport 0.
 *
 * Environment: CAMTRACKVR_LAYER_REWRITE=0 disables the rewrite;
 * CAMTRACKVR_LAYER_LOG=<file> logs rewrites; CAMTRACKVR_LAYER_DUMP_DIR=<dir>
 * saves the original modules that needed it.
 *
 * Origin: written by an earlier agent session in /tmp/opencode/vkcompat on
 * 2026-11-29; copied here unchanged so it survives a reboot.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <vulkan/vulkan.h>
#include <vulkan/vk_layer.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "spirv_layer_strip.h"

#define CAMTRACKVR_LAYER_NAME "VK_LAYER_CAMTRACKVR_viewport_compat"
#define CAMTRACKVR_MISSING_EXT "VK_EXT_shader_viewport_index_layer"

typedef struct InstanceRecord {
    VkInstance instance;
    PFN_vkGetInstanceProcAddr next;
    struct InstanceRecord *next_record;
} InstanceRecord;

typedef struct DeviceRecord {
    VkDevice device;
    PFN_vkGetDeviceProcAddr next;
    struct DeviceRecord *next_record;
} DeviceRecord;

static InstanceRecord *g_instances = NULL;
static DeviceRecord *g_devices = NULL;
static PFN_vkVoidFunction (VKAPI_CALL *g_next_gipa)(VkInstance, const char *) = NULL;

static PFN_vkVoidFunction next_proc(VkInstance instance, const char *name)
{
    if (!g_next_gipa) {
        g_next_gipa = (PFN_vkVoidFunction (VKAPI_CALL *)(VkInstance, const char *))
            dlsym(RTLD_NEXT, "vkGetInstanceProcAddr");
    }
    if (!g_next_gipa) return NULL;
    return g_next_gipa(instance, name);
}

static void store_instance(VkInstance instance, PFN_vkGetInstanceProcAddr next)
{
    InstanceRecord *record = (InstanceRecord *)malloc(sizeof(*record));
    if (!record) return;
    record->instance = instance;
    record->next = next;
    record->next_record = g_instances;
    g_instances = record;
}

static PFN_vkGetInstanceProcAddr find_next(VkInstance instance)
{
    for (InstanceRecord *record = g_instances; record; record = record->next_record) {
        if (record->instance == instance) return record->next;
    }
    return NULL;
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateInstance(
    const VkInstanceCreateInfo *create_info,
    const VkAllocationCallbacks *allocator,
    VkInstance *instance)
{
    VkLayerInstanceCreateInfo *layer_info = NULL;
    for (const VkBaseInStructure *item = (const VkBaseInStructure *)create_info->pNext;
         item; item = item->pNext) {
        if (item->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO) {
            VkLayerInstanceCreateInfo *candidate = (VkLayerInstanceCreateInfo *)item;
            if (candidate->function == VK_LAYER_LINK_INFO && candidate->u.pLayerInfo) {
                layer_info = candidate;
                break;
            }
        }
    }
    if (!layer_info || !layer_info->u.pLayerInfo) return VK_ERROR_INITIALIZATION_FAILED;

    PFN_vkGetInstanceProcAddr next = layer_info->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    layer_info->u.pLayerInfo = layer_info->u.pLayerInfo->pNext;
    PFN_vkCreateInstance create = (PFN_vkCreateInstance)next(NULL, "vkCreateInstance");
    if (!create) return VK_ERROR_INITIALIZATION_FAILED;

    VkResult result = create(create_info, allocator, instance);
    fprintf(stderr, "CAMVR create result=%d inst=%p next=%p\n", result, (void *)*instance, (void *)next);
    if (result == VK_SUCCESS) store_instance(*instance, next);
    return result;
}

static VkBool32 has_extension(uint32_t count, const VkExtensionProperties *properties,
                              const char *name)
{
    for (uint32_t i = 0; i < count; ++i) {
        if (strcmp(properties[i].extensionName, name) == 0) return VK_TRUE;
    }
    return VK_FALSE;
}

VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateDeviceExtensionProperties(
    VkPhysicalDevice physical_device,
    const char *layer_name,
    uint32_t *property_count,
    VkExtensionProperties *properties)
{
    fprintf(stderr, "CAMVR enum called layer=%s\n", layer_name ? layer_name : "(null)");
    PFN_vkVoidFunction enum_proc = NULL;
    for (InstanceRecord *record = g_instances; record; record = record->next_record) {
        enum_proc = record->next(record->instance, "vkEnumerateDeviceExtensionProperties");
        if (enum_proc) break;
    }
    if (!enum_proc) enum_proc = next_proc(NULL, "vkEnumerateDeviceExtensionProperties");
    PFN_vkEnumerateDeviceExtensionProperties enumerate =
        (PFN_vkEnumerateDeviceExtensionProperties)enum_proc;
    fprintf(stderr, "CAMVR enum proc=%p\n", (void *)enumerate);
    if (!enumerate) return VK_ERROR_INITIALIZATION_FAILED;

    const VkBool32 wants_our_layer = layer_name &&
        strcmp(layer_name, CAMTRACKVR_LAYER_NAME) == 0;
    if (wants_our_layer) {
        if (!properties) {
            *property_count = 1;
            return VK_SUCCESS;
        }
        if (*property_count < 1) return VK_INCOMPLETE;
        memset(&properties[0], 0, sizeof(properties[0]));
        snprintf(properties[0].extensionName, sizeof(properties[0].extensionName),
                 "%s", CAMTRACKVR_MISSING_EXT);
        properties[0].specVersion = 1;
        *property_count = 1;
        return VK_SUCCESS;
    }

    if (!properties) {
        VkResult result = enumerate(physical_device, layer_name, property_count, NULL);
        fprintf(stderr, "CAMVR enum null result=%d count=%u\n", result, *property_count);
        if (result != VK_SUCCESS) return result;
        (*property_count)++;
        return VK_SUCCESS;
    }

    uint32_t available = *property_count;
    VkResult result = enumerate(physical_device, layer_name, &available, properties);
    if (result != VK_SUCCESS) return result;
    if (has_extension(available, properties, CAMTRACKVR_MISSING_EXT) || available >= *property_count) {
        *property_count = available;
        return result;
    }
    memset(&properties[available], 0, sizeof(properties[available]));
    snprintf(properties[available].extensionName, sizeof(properties[available].extensionName),
             "%s", CAMTRACKVR_MISSING_EXT);
    properties[available].specVersion = 1;
    (*property_count)++;
    return VK_SUCCESS;
}

VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateDeviceLayerProperties(
    VkPhysicalDevice physical_device,
    uint32_t *property_count,
    VkLayerProperties *properties)
{
    (void)physical_device;
    const VkBool32 wants_our_layer = properties && property_count && *property_count > 0 &&
        strcmp(properties[0].layerName, CAMTRACKVR_LAYER_NAME) == 0;
    if (!properties) {
        *property_count = 1;
        return VK_SUCCESS;
    }
    if (*property_count < 1) return VK_INCOMPLETE;
    memset(&properties[0], 0, sizeof(properties[0]));
    snprintf(properties[0].layerName, sizeof(properties[0].layerName), "%s", CAMTRACKVR_LAYER_NAME);
    snprintf(properties[0].description, sizeof(properties[0].description),
             "Advertises %s for GTX 750 Ti probing", CAMTRACKVR_MISSING_EXT);
    properties[0].specVersion = VK_MAKE_VERSION(1, 3, 0);
    properties[0].implementationVersion = 1;
    *property_count = 1;
    return VK_SUCCESS;
}

static void store_device(VkDevice device, PFN_vkGetDeviceProcAddr next)
{
    DeviceRecord *record = (DeviceRecord *)malloc(sizeof(*record));
    if (!record) return;
    record->device = device;
    record->next = next;
    record->next_record = g_devices;
    g_devices = record;
}

static PFN_vkGetDeviceProcAddr find_device_next(VkDevice device)
{
    for (DeviceRecord *record = g_devices; record; record = record->next_record) {
        if (record->device == device) return record->next;
    }
    return NULL;
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateDevice(
    VkPhysicalDevice physical_device,
    const VkDeviceCreateInfo *create_info,
    const VkAllocationCallbacks *allocator,
    VkDevice *device)
{
    fprintf(stderr, "CAMVR createDevice called\n");
    VkLayerDeviceCreateInfo *layer_info = NULL;
    for (VkBaseInStructure *item = (VkBaseInStructure *)create_info->pNext;
         item; item = item->pNext) {
        if (item->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO) {
            VkLayerDeviceCreateInfo *candidate = (VkLayerDeviceCreateInfo *)item;
            if (candidate->function == VK_LAYER_LINK_INFO && candidate->u.pLayerInfo) {
                layer_info = candidate;
                break;
            }
        }
    }
    if (!layer_info || !g_instances) return VK_ERROR_INITIALIZATION_FAILED;

    PFN_vkGetInstanceProcAddr next_gipa = layer_info->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr next_gdpa = layer_info->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    layer_info->u.pLayerInfo = layer_info->u.pLayerInfo->pNext;

    VkDeviceCreateInfo filtered = *create_info;
    const char **extensions = NULL;
    uint32_t kept = 0;

    if (create_info->enabledExtensionCount) {
        extensions = (const char **)malloc(sizeof(*extensions) * create_info->enabledExtensionCount);
        if (!extensions) return VK_ERROR_OUT_OF_HOST_MEMORY;
        for (uint32_t i = 0; i < create_info->enabledExtensionCount; ++i) {
            const char *name = create_info->ppEnabledExtensionNames[i];
            if (name && strcmp(name, CAMTRACKVR_MISSING_EXT) == 0) continue;
            extensions[kept++] = name;
        }
        filtered.enabledExtensionCount = kept;
        filtered.ppEnabledExtensionNames = extensions;
    }

    PFN_vkVoidFunction create_proc = next_gipa(g_instances->instance, "vkCreateDevice");
    PFN_vkCreateDevice create = (PFN_vkCreateDevice)create_proc;
    VkResult result = create ? create(physical_device, &filtered, allocator, device)
                             : VK_ERROR_INITIALIZATION_FAILED;
    if (result == VK_SUCCESS) store_device(*device, next_gdpa);
    free(extensions);
    return result;
}

/* ---- Shader rewrite (see spirv_layer_strip.h) ---------------------------- */

static void compat_log(const char *format, ...)
{
    static FILE *log_file = NULL;
    static int opened = 0;
    if (!opened) {
        opened = 1;
        const char *path = getenv("CAMTRACKVR_LAYER_LOG");
        if (path && *path) log_file = fopen(path, "a");
    }
    FILE *target = log_file ? log_file : stderr;
    va_list args;
    va_start(args, format);
    fprintf(target, "CAMVR ");
    vfprintf(target, format, args);
    fputc('\n', target);
    va_end(args);
    fflush(target);
}

static int rewrite_enabled(void)
{
    const char *value = getenv("CAMTRACKVR_LAYER_REWRITE");
    return !(value && strcmp(value, "0") == 0);
}

static uint32_t fnv1a(const uint32_t *code, size_t size)
{
    uint32_t hash = 2166136261u;
    const unsigned char *bytes = (const unsigned char *)code;
    for (size_t i = 0; i < size; ++i) hash = (hash ^ bytes[i]) * 16777619u;
    return hash;
}

/* Keeps the original module for later analysis (e.g. a geometry-shader fix). */
static void dump_module(const uint32_t *code, size_t size, uint32_t hash)
{
    const char *dir = getenv("CAMTRACKVR_LAYER_DUMP_DIR");
    if (!dir || !*dir) return;
    char path[1024];
    snprintf(path, sizeof(path), "%s/shader_%08x.spv", dir, hash);
    FILE *file = fopen(path, "wb");
    if (!file) return;
    fwrite(code, 1, size, file);
    fclose(file);
}

VKAPI_ATTR VkResult VKAPI_CALL camvr_vkCreateShaderModule(
    VkDevice device,
    const VkShaderModuleCreateInfo *create_info,
    const VkAllocationCallbacks *allocator,
    VkShaderModule *module)
{
    PFN_vkGetDeviceProcAddr next = find_device_next(device);
    PFN_vkCreateShaderModule create =
        next ? (PFN_vkCreateShaderModule)next(device, "vkCreateShaderModule") : NULL;
    if (!create) return VK_ERROR_INITIALIZATION_FAILED;
    if (!create_info || !rewrite_enabled()) return create(device, create_info, allocator, module);

    uint32_t *patched = NULL;
    size_t patched_size = 0;
    uint32_t outputs = 0;
    const CamvrStripResult status = camvr_strip_viewport_layer(
        create_info->pCode, create_info->codeSize, &patched, &patched_size, &outputs);
    if (status == CAMVR_STRIP_UNCHANGED) return create(device, create_info, allocator, module);

    const uint32_t hash = fnv1a(create_info->pCode, create_info->codeSize);
    dump_module(create_info->pCode, create_info->codeSize, hash);
    if (status != CAMVR_STRIP_REWRITTEN) {
        compat_log("shader %08x uses Layer/ViewportIndex but could not be rewritten (status %d); "
                   "passing it through unchanged", hash, (int)status);
        return create(device, create_info, allocator, module);
    }
    VkShaderModuleCreateInfo patched_info = *create_info;
    patched_info.pCode = patched;
    patched_info.codeSize = patched_size;
    const VkResult result = create(device, &patched_info, allocator, module);
    compat_log("shader %08x: %u Layer/ViewportIndex output(s) turned into plain outputs, "
               "%zu -> %zu bytes, vkCreateShaderModule=%d",
               hash, outputs, create_info->codeSize, patched_size, (int)result);
    free(patched);
    return result;
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(
    VkInstance instance,
    const char *name)
{
    if (!name) return NULL;
    fprintf(stderr, "CAMVR GIPA %s inst=%p\n", name, (void *)instance);
    if (strcmp(name, "vkGetInstanceProcAddr") == 0)
        return (PFN_vkVoidFunction)vkGetInstanceProcAddr;
    if (strcmp(name, "vkGetDeviceProcAddr") == 0)
        return (PFN_vkVoidFunction)vkGetDeviceProcAddr;
    if (strcmp(name, "vkCreateShaderModule") == 0)
        return (PFN_vkVoidFunction)camvr_vkCreateShaderModule;
    if (strcmp(name, "vkCreateInstance") == 0)
        return (PFN_vkVoidFunction)vkCreateInstance;
    if (strcmp(name, "vkEnumerateDeviceLayerProperties") == 0)
        return (PFN_vkVoidFunction)vkEnumerateDeviceLayerProperties;
    if (strcmp(name, "vkCreateDevice") == 0)
        return (PFN_vkVoidFunction)vkCreateDevice;
    if (strcmp(name, "vkEnumerateDeviceExtensionProperties") == 0) {
        Dl_info info; dladdr((void *)vkEnumerateDeviceExtensionProperties, &info);
        fprintf(stderr, "CAMVR returning enum %s %p\n", info.dli_fname ? info.dli_fname : "?", (void *)vkEnumerateDeviceExtensionProperties);
        return (PFN_vkVoidFunction)vkEnumerateDeviceExtensionProperties;
    }

    PFN_vkGetInstanceProcAddr next = instance ? find_next(instance) : NULL;
    if (next) return next(instance, name);
    return next_proc(instance, name);
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetDeviceProcAddr(
    VkDevice device,
    const char *name)
{
    if (!name) return NULL;
    if (strcmp(name, "vkGetDeviceProcAddr") == 0)
        return (PFN_vkVoidFunction)vkGetDeviceProcAddr;
    if (strcmp(name, "vkCreateShaderModule") == 0)
        return (PFN_vkVoidFunction)camvr_vkCreateShaderModule;
    PFN_vkGetDeviceProcAddr next = find_device_next(device);
    if (next) return next(device, name);
    return NULL;
}

VKAPI_ATTR VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(
    VkNegotiateLayerInterface *interface)
{
    fprintf(stderr, "CAMVR negotiate called sType=%d version=%d\n", interface ? (int)interface->sType : -1, interface ? (int)interface->loaderLayerInterfaceVersion : -1);
    if (!interface || interface->sType != LAYER_NEGOTIATE_INTERFACE_STRUCT)
        return VK_ERROR_INITIALIZATION_FAILED;
    if (interface->loaderLayerInterfaceVersion > CURRENT_LOADER_LAYER_INTERFACE_VERSION)
        interface->loaderLayerInterfaceVersion = CURRENT_LOADER_LAYER_INTERFACE_VERSION;
    interface->pfnGetInstanceProcAddr = vkGetInstanceProcAddr;
    interface->pfnGetDeviceProcAddr = vkGetDeviceProcAddr;
    interface->pfnGetPhysicalDeviceProcAddr = NULL;
    return VK_SUCCESS;
}
