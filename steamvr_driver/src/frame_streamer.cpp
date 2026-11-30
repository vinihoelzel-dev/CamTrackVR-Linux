#include "frame_streamer.h"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

#include <linux/dma-buf.h>

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/error.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libswscale/swscale.h>
}

#include <vulkan/vulkan.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cstdint>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <queue>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

namespace camtrackvr {

namespace {

constexpr uint32_t kOutputWidth = 1920;
constexpr uint32_t kOutputHeight = 900;
constexpr uint32_t kEyeWidth = kOutputWidth / 2;
constexpr uint32_t kEyeHeight = kOutputHeight;
constexpr uint32_t kFps = 20;
constexpr int kBitrate = 1500000;
constexpr size_t kRtpPayloadSize = 1200;
constexpr uint8_t kH264PayloadType = 96;
constexpr size_t kMaxQueue = 2;

void log_line(const char* message)
{
    if (auto* driver_log = vr::VRDriverLog()) driver_log->Log(message);
}

// Only 8-bit, 4-channel formats are read back as 4 bytes per pixel. sRGB and
// UNORM share a byte layout; the encoder consumes the bytes as-is.
AVPixelFormat pixel_format_for(uint32_t vk_format)
{
    switch (vk_format) {
    case VK_FORMAT_R8G8B8A8_UNORM:
    case VK_FORMAT_R8G8B8A8_SRGB:
        return AV_PIX_FMT_RGBA;
    case VK_FORMAT_B8G8R8A8_UNORM:
    case VK_FORMAT_B8G8R8A8_SRGB:
        return AV_PIX_FMT_BGRA;
    default:
        return AV_PIX_FMT_NONE;
    }
}

// Pixel rectangle of one eye inside its texture, from SubmitLayer bounds.
struct CropRect {
    uint32_t x = 0;
    uint32_t y = 0;
    uint32_t width = 0;
    uint32_t height = 0;
};

CropRect crop_from_bounds(const vr::VRTextureBounds_t& bounds, uint32_t width, uint32_t height)
{
    auto clamp01 = [](float value) { return std::min(1.0f, std::max(0.0f, value)); };
    // Flipped bounds (uMin > uMax) are a valid OpenVR convention; the readback
    // ignores the flip and only uses the covered area.
    const float u0 = clamp01(std::min(bounds.uMin, bounds.uMax));
    const float u1 = clamp01(std::max(bounds.uMin, bounds.uMax));
    const float v0 = clamp01(std::min(bounds.vMin, bounds.vMax));
    const float v1 = clamp01(std::max(bounds.vMin, bounds.vMax));
    CropRect rect;
    rect.x = static_cast<uint32_t>(u0 * static_cast<float>(width));
    rect.y = static_cast<uint32_t>(v0 * static_cast<float>(height));
    const uint32_t x1 = static_cast<uint32_t>(u1 * static_cast<float>(width));
    const uint32_t y1 = static_cast<uint32_t>(v1 * static_cast<float>(height));
    rect.width = x1 > rect.x ? x1 - rect.x : 0;
    rect.height = y1 > rect.y ? y1 - rect.y : 0;
    // Degenerate bounds: fall back to the whole texture. Width stays even for
    // the 4:2:0 conversion.
    if (rect.width < 2 || rect.height < 2) rect = {0, 0, width, height};
    rect.width &= ~1u;
    rect.height &= ~1u;
    return rect;
}

// Average luma of a sparse sample, 0..255. Cheap enough to log per frame; a
// value near 0 means the compositor handed us a black eye.
uint32_t sample_luma(const uint8_t* rgba, uint32_t width, uint32_t height, bool bgra)
{
    uint64_t sum = 0;
    uint64_t count = 0;
    for (uint32_t y = 0; y < height; y += 16) {
        const uint8_t* row = rgba + static_cast<size_t>(y) * width * 4;
        for (uint32_t x = 0; x < width; x += 16) {
            const uint8_t* p = row + static_cast<size_t>(x) * 4;
            const uint32_t r = bgra ? p[2] : p[0];
            const uint32_t g = p[1];
            const uint32_t b = bgra ? p[0] : p[2];
            sum += (r * 54 + g * 183 + b * 19) >> 8;
            ++count;
        }
    }
    return count ? static_cast<uint32_t>(sum / count) : 0;
}

// Binary PPM of both eyes side by side, for checking what was captured.
void write_ppm(const std::string& path, const uint8_t* eyes, uint32_t width, uint32_t height,
               bool bgra)
{
    FILE* file = std::fopen(path.c_str(), "wb");
    if (!file) return;
    std::fprintf(file, "P6\n%u %u\n255\n", width * 2, height);
    std::vector<uint8_t> row(static_cast<size_t>(width) * 2 * 3);
    const size_t plane = static_cast<size_t>(width) * height * 4;
    for (uint32_t y = 0; y < height; ++y) {
        for (uint32_t eye = 0; eye < 2; ++eye) {
            const uint8_t* source = eyes + eye * plane + static_cast<size_t>(y) * width * 4;
            uint8_t* target = row.data() + static_cast<size_t>(eye) * width * 3;
            for (uint32_t x = 0; x < width; ++x) {
                target[x * 3 + 0] = bgra ? source[x * 4 + 2] : source[x * 4 + 0];
                target[x * 3 + 1] = source[x * 4 + 1];
                target[x * 3 + 2] = bgra ? source[x * 4 + 0] : source[x * 4 + 2];
            }
        }
        std::fwrite(row.data(), 1, row.size(), file);
    }
    std::fclose(file);
}

int export_read_sync_fd(int dmabuf_fd)
{
#ifdef DMA_BUF_IOCTL_EXPORT_SYNC_FILE
    struct dma_buf_export_sync_file request {};
    request.flags = DMA_BUF_SYNC_READ;
    request.fd = -1;
    if (ioctl(dmabuf_fd, DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &request) == 0) return request.fd;
#else
    (void)dmabuf_fd;
#endif
    return -1;
}

size_t find_start_code(const uint8_t* data, size_t size, size_t from,
                       size_t* prefix_length)
{
    for (size_t i = from; i + 2 < size; ++i) {
        if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1) {
            size_t start = i;
            size_t prefix = 3;
            if (i > from && data[i - 1] == 0) {
                start = i - 1;
                prefix = 4;
            }
            if (prefix_length) *prefix_length = prefix;
            return start;
        }
    }
    if (prefix_length) *prefix_length = 0;
    return size;
}

std::string uuid_hex(const uint8_t* uuid, bool reversed)
{
    char digits[] = "0123456789abcdef";
    std::string result;
    result.reserve(16);
    for (int i = 0; i < 8; ++i) {
        const int index = reversed ? 7 - i : i;
        result.push_back(digits[uuid[index] >> 4]);
        result.push_back(digits[uuid[index] & 0x0f]);
    }
    return result;
}

bool uuid_matches(const VkPhysicalDeviceIDProperties& id, const std::string& wanted)
{
    if (wanted.empty()) return false;
    std::string needle;
    for (char c : wanted) {
        if (c != '-' && c != ':') needle.push_back(static_cast<char>(std::tolower(c)));
    }
    if (needle.size() != 16) return false;
    return uuid_hex(id.deviceUUID, false) == needle ||
           uuid_hex(id.deviceUUID, true) == needle;
}

class RtpSender final {
public:
    RtpSender(const std::string& host, uint16_t port)
        : port_(port),
          ssrc_(static_cast<uint32_t>(
              std::chrono::steady_clock::now().time_since_epoch().count()))
    {
        fd_ = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (fd_ < 0) {
            std::perror("camtrackvr: socket");
            return;
        }
        int buffer_size = 1 << 20;
        setsockopt(fd_, SOL_SOCKET, SO_SNDBUF, &buffer_size, sizeof(buffer_size));
        std::memset(&address_, 0, sizeof(address_));
        address_.sin_family = AF_INET;
        address_.sin_port = htons(port_);
        if (inet_pton(AF_INET, host.c_str(), &address_.sin_addr) != 1) {
            std::fprintf(stderr, "camtrackvr: invalid stream host '%s'\n", host.c_str());
            close(fd_);
            fd_ = -1;
        }
    }

    ~RtpSender()
    {
        if (fd_ >= 0) close(fd_);
    }

    bool valid() const { return fd_ >= 0; }

    void send_frame(const std::vector<uint8_t>& annex_b, uint64_t timestamp_us)
    {
        struct Nal { const uint8_t* data; size_t size; };
        std::vector<Nal> nals;
        size_t position = 0;
        while (position < annex_b.size()) {
            size_t prefix_length = 0;
            const size_t start_code =
                find_start_code(annex_b.data(), annex_b.size(), position, &prefix_length);
            if (start_code >= annex_b.size()) break;
            const size_t start = start_code + prefix_length;
            const size_t next_code =
                find_start_code(annex_b.data(), annex_b.size(), start, nullptr);
            const size_t end = std::min(next_code, annex_b.size());
            if (end > start) nals.push_back({annex_b.data() + start, end - start});
            if (next_code >= annex_b.size()) break;
            position = start;
        }

        static std::atomic<uint32_t> frames {0};
        if (frames.fetch_add(1, std::memory_order_relaxed) == 0) {
            char message[256] {};
            size_t total = 0;
            for (const auto& nal : nals) total += nal.size;
            std::snprintf(message, sizeof(message),
                          "camtrackvr: RTP parser first frame %zu NALs, %zu bytes (ssrc=%08x)",
                          nals.size(), total, ssrc_);
            log_line(message);
        }

        // 90 kHz RTP clock. The old /1000000 divisor was 1000x too small.
        const uint32_t timestamp =
            static_cast<uint32_t>(timestamp_us * 90ULL / 1000ULL);
        for (size_t i = 0; i < nals.size(); ++i) {
            const bool last_nal = i + 1 == nals.size();
            const uint8_t* nal = nals[i].data;
            const size_t size = nals[i].size;
            if (!size) continue;
            if (size <= kRtpPayloadSize) {
                send_packet(nal, size, timestamp, last_nal);
            } else {
                send_fragment(nal, size, timestamp, last_nal);
            }
        }
    }

private:
    void send_packet(const uint8_t* payload, size_t size, uint32_t timestamp, bool marker)
    {
        std::vector<uint8_t> packet(12 + size);
        packet[0] = 0x80;
        packet[1] = static_cast<uint8_t>((marker ? 0x80 : 0) | kH264PayloadType);
        packet[2] = static_cast<uint8_t>(sequence_ >> 8);
        packet[3] = static_cast<uint8_t>(sequence_);
        ++sequence_;
        write_u32(&packet[4], timestamp);
        write_u32(&packet[8], ssrc_);
        std::memcpy(packet.data() + 12, payload, size);
        sendto(fd_, packet.data(), packet.size(), 0,
               reinterpret_cast<sockaddr*>(&address_), sizeof(address_));
    }

    void send_fragment(const uint8_t* nal, size_t size, uint32_t timestamp, bool last_nal)
    {
        const uint8_t header = nal[0];
        const uint8_t fu_indicator = static_cast<uint8_t>((header & 0xe0) | 28);
        const uint8_t nal_type = static_cast<uint8_t>(header & 0x1f);
        size_t offset = 1;
        bool first = true;
        while (offset < size) {
            const size_t chunk = std::min(kRtpPayloadSize - 2, size - offset);
            const bool last = offset + chunk == size;
            std::vector<uint8_t> packet(14 + chunk);
            packet[0] = 0x80;
            packet[1] = static_cast<uint8_t>(
                (last && last_nal ? 0x80 : 0) | kH264PayloadType);
            packet[2] = static_cast<uint8_t>(sequence_ >> 8);
            packet[3] = static_cast<uint8_t>(sequence_);
            ++sequence_;
            write_u32(&packet[4], timestamp);
            write_u32(&packet[8], ssrc_);
            packet[12] = fu_indicator;
            packet[13] = static_cast<uint8_t>(
                nal_type | (first ? 0x80 : 0) | (last ? 0x40 : 0));
            std::memcpy(packet.data() + 14, nal + offset, chunk);
            sendto(fd_, packet.data(), packet.size(), 0,
                   reinterpret_cast<sockaddr*>(&address_), sizeof(address_));
            offset += chunk;
            first = false;
        }
    }

    static void write_u32(uint8_t* target, uint32_t value)
    {
        target[0] = static_cast<uint8_t>(value >> 24);
        target[1] = static_cast<uint8_t>(value >> 16);
        target[2] = static_cast<uint8_t>(value >> 8);
        target[3] = static_cast<uint8_t>(value);
    }

    int fd_ = -1;
    uint16_t port_ = 9006;
    uint16_t sequence_ = 0;
    uint32_t ssrc_ = 0;
    sockaddr_in address_ {};
};

class Encoder final {
public:
    ~Encoder() { close(); }

    bool init()
    {
        const AVCodec* codec = avcodec_find_encoder_by_name("libx264");
        if (!codec) {
            log_line("camtrackvr: libx264 encoder not found");
            return false;
        }
        context_ = avcodec_alloc_context3(codec);
        if (!context_) return false;
        context_->codec_id = AV_CODEC_ID_H264;
        context_->codec_type = AVMEDIA_TYPE_VIDEO;
        context_->width = kOutputWidth;
        context_->height = kOutputHeight;
        context_->time_base = {1, static_cast<int>(kFps)};
        context_->framerate = {static_cast<int>(kFps), 1};
        context_->pix_fmt = AV_PIX_FMT_YUV420P;
        context_->bit_rate = kBitrate;
        context_->gop_size = kFps;
        context_->max_b_frames = 0;
        context_->thread_count = 1;
        av_opt_set(context_->priv_data, "preset", "ultrafast", 0);
        av_opt_set(context_->priv_data, "tune", "zerolatency", 0);
        av_opt_set(context_->priv_data, "profile", "baseline", 0);
        av_opt_set(context_->priv_data, "x264-params",
                   "repeat-headers=1:keyint=20:scenecut=0:bframes=0:sliced-threads=0", 0);
        if (avcodec_open2(context_, codec, nullptr) < 0) {
            log_line("camtrackvr: failed to open libx264");
            return false;
        }
        frame_ = av_frame_alloc();
        packet_ = av_packet_alloc();
        if (!frame_ || !packet_) return false;
        frame_->format = context_->pix_fmt;
        frame_->width = context_->width;
        frame_->height = context_->height;
        if (av_frame_get_buffer(frame_, 32) < 0) return false;
        return true;
    }

    void close()
    {
        if (packet_) av_packet_free(&packet_);
        for (auto*& sws : sws_) {
            if (sws) sws_freeContext(sws);
            sws = nullptr;
        }
        if (frame_) av_frame_free(&frame_);
        if (context_) avcodec_free_context(&context_);
        packet_ = nullptr;
        frame_ = nullptr;
        context_ = nullptr;
    }

    // eyes: two tightly packed src_width x src_height planes. crops: the area
    // of each eye that SubmitLayer bounds say is valid. Each crop is scaled to
    // one 960x900 half. The HMD's projection is square (GetProjectionRaw
    // +/-1), so a near-square eye half is the right target even though the
    // texture itself is 16:9.
    bool encode(const uint8_t* eyes, uint32_t src_width, uint32_t src_height,
                const CropRect crops[2], AVPixelFormat source_format, uint64_t timestamp_us,
                std::vector<uint8_t>& output)
    {
        if (!context_ || !frame_ || !packet_) return false;
        if (av_frame_make_writable(frame_) < 0) return false;

        const size_t plane_bytes = static_cast<size_t>(src_width) * src_height * 4;
        const int source_stride = static_cast<int>(src_width * 4);
        for (int eye = 0; eye < 2; ++eye) {
            const CropRect& crop = crops[eye];
            sws_[eye] = sws_getCachedContext(sws_[eye], static_cast<int>(crop.width),
                                             static_cast<int>(crop.height), source_format,
                                             kEyeWidth, kEyeHeight, AV_PIX_FMT_YUV420P,
                                             SWS_FAST_BILINEAR, nullptr, nullptr, nullptr);
            if (!sws_[eye]) return false;
            const uint8_t* source = eyes + eye * plane_bytes +
                                    static_cast<size_t>(crop.y) * src_width * 4 +
                                    static_cast<size_t>(crop.x) * 4;
            uint8_t* destination[4] = {
                frame_->data[0] + eye * static_cast<int>(kEyeWidth),
                frame_->data[1] + eye * static_cast<int>(kEyeWidth / 2),
                frame_->data[2] + eye * static_cast<int>(kEyeWidth / 2),
                nullptr,
            };
            int destination_stride[4] = {
                frame_->linesize[0], frame_->linesize[1], frame_->linesize[2], 0,
            };
            sws_scale(sws_[eye], &source, &source_stride, 0, static_cast<int>(crop.height),
                      destination, destination_stride);
        }

        frame_->pts = static_cast<int64_t>(timestamp_us * kFps / 1000000ULL);
        if (avcodec_send_frame(context_, frame_) < 0) return false;
        output.clear();
        while (true) {
            const int result = avcodec_receive_packet(context_, packet_);
            if (result == AVERROR(EAGAIN) || result == AVERROR_EOF) break;
            if (result < 0) return false;
            const uint8_t start_code[4] = {0, 0, 0, 1};
            output.insert(output.end(), start_code, start_code + 4);
            output.insert(output.end(), packet_->data, packet_->data + packet_->size);
            av_packet_unref(packet_);
        }
        return !output.empty();
    }

private:
    AVCodecContext* context_ = nullptr;
    AVFrame* frame_ = nullptr;
    SwsContext* sws_[2] = {nullptr, nullptr};
    AVPacket* packet_ = nullptr;
};

struct ImportedImage {
    VkImage image = VK_NULL_HANDLE;
    VkDeviceMemory memory = VK_NULL_HANDLE;
    VkImageLayout layout = VK_IMAGE_LAYOUT_UNDEFINED;
};

struct SwapSet {
    uint32_t pid = 0;
    uint32_t width = 0;
    uint32_t height = 0;
    uint32_t format = 0;
    vr::SharedTextureHandle_t handles[3] = {0, 0, 0};
    int fds[3] = {-1, -1, -1};
    bool referenced[3] = {false, false, false};
    std::array<ImportedImage, 3> images {};
    // Set (under both mutexes) right before the images are destroyed. The
    // worker re-checks it after taking gpu_mutex, so it never touches a
    // VkImage or fd that Unregister has already released.
    bool dead = false;
};

struct Job {
    uint64_t timestamp_us = 0;
    vr::SharedTextureHandle_t left = 0;
    vr::SharedTextureHandle_t right = 0;
    vr::VRTextureBounds_t bounds[2] = {{0.f, 0.f, 1.f, 1.f}, {0.f, 0.f, 1.f, 1.f}};
};

class Gpu final {
public:
    ~Gpu() { cleanup(); }

    bool init()
    {
        VkApplicationInfo app {};
        app.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
        app.pApplicationName = "CamTrackVR DirectMode Capture";
        app.apiVersion = VK_API_VERSION_1_2;

        const char* instance_extensions[] = {
            VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME,
            VK_KHR_EXTERNAL_SEMAPHORE_CAPABILITIES_EXTENSION_NAME,
            VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME,
        };
        VkInstanceCreateInfo instance_info {};
        instance_info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
        instance_info.pApplicationInfo = &app;
        instance_info.enabledExtensionCount = 3;
        instance_info.ppEnabledExtensionNames = instance_extensions;
        if (vkCreateInstance(&instance_info, nullptr, &instance_) != VK_SUCCESS) {
            log_line("camtrackvr: Vulkan instance creation failed");
            return false;
        }

        uint32_t device_count = 0;
        vkEnumeratePhysicalDevices(instance_, &device_count, nullptr);
        std::vector<VkPhysicalDevice> devices(device_count);
        vkEnumeratePhysicalDevices(instance_, &device_count, devices.data());

        std::string wanted_uuid;
        if (const char* env = std::getenv("CAMTRACKVR_CAPTURE_GPU_UUID")) {
            wanted_uuid = env;
        }
        const bool prefer_nvidia = wanted_uuid.empty();

        bool selected = false;
        for (VkPhysicalDevice device : devices) {
            uint32_t queue_count = 0;
            vkGetPhysicalDeviceQueueFamilyProperties(device, &queue_count, nullptr);
            std::vector<VkQueueFamilyProperties> queues(queue_count);
            vkGetPhysicalDeviceQueueFamilyProperties(device, &queue_count, queues.data());
            uint32_t graphics_family = UINT32_MAX;
            for (uint32_t i = 0; i < queue_count; ++i) {
                if (queues[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) {
                    graphics_family = i;
                    break;
                }
            }
            if (graphics_family == UINT32_MAX) continue;

            VkPhysicalDeviceIDProperties id {};
            id.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES;
            VkPhysicalDeviceProperties2 properties2 {};
            properties2.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
            properties2.pNext = &id;
            vkGetPhysicalDeviceProperties2(device, &properties2);

            const bool matches = wanted_uuid.empty()
                ? properties2.properties.vendorID == 0x10de
                : uuid_matches(id, wanted_uuid);
            if (!matches && !(prefer_nvidia && devices.size() == 1)) continue;

            physical_device_ = device;
            queue_family_ = graphics_family;
            selected = true;
            char message[256] {};
            std::snprintf(message, sizeof(message),
                          "camtrackvr: capture GPU '%s' vendor=0x%04x uuid=%s",
                          properties2.properties.deviceName,
                          properties2.properties.vendorID,
                          uuid_hex(id.deviceUUID, true).c_str());
            log_line(message);
            break;
        }
        if (!selected) {
            log_line("camtrackvr: no capture GPU matched (set CAMTRACKVR_CAPTURE_GPU_UUID)");
            return false;
        }

        VkPhysicalDeviceProperties physical_properties {};
        vkGetPhysicalDeviceProperties(physical_device_, &physical_properties);
        alignment_ = physical_properties.limits.optimalBufferCopyOffsetAlignment;
        if (alignment_ < physical_properties.limits.bufferImageGranularity) {
            alignment_ = physical_properties.limits.bufferImageGranularity;
        }
        if (alignment_ < 4) alignment_ = 4;

        float priority = 1.0f;
        VkDeviceQueueCreateInfo queue {};
        queue.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
        queue.queueFamilyIndex = queue_family_;
        queue.queueCount = 1;
        queue.pQueuePriorities = &priority;

        const char* device_extensions[] = {
            VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
            VK_KHR_EXTERNAL_SEMAPHORE_FD_EXTENSION_NAME,
        };
        VkDeviceCreateInfo device_info {};
        device_info.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
        device_info.queueCreateInfoCount = 1;
        device_info.pQueueCreateInfos = &queue;
        device_info.enabledExtensionCount = 2;
        device_info.ppEnabledExtensionNames = device_extensions;
        if (vkCreateDevice(physical_device_, &device_info, nullptr, &device_) != VK_SUCCESS) {
            log_line("camtrackvr: Vulkan capture device creation failed");
            return false;
        }
        vkGetDeviceQueue(device_, queue_family_, 0, &queue_);
        import_semaphore_fd_ = reinterpret_cast<PFN_vkImportSemaphoreFdKHR>(
            vkGetDeviceProcAddr(device_, "vkImportSemaphoreFdKHR"));

        VkCommandPoolCreateInfo pool {};
        pool.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
        pool.queueFamilyIndex = queue_family_;
        pool.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        if (vkCreateCommandPool(device_, &pool, nullptr, &command_pool_) != VK_SUCCESS) {
            return false;
        }
        VkCommandBufferAllocateInfo allocate {};
        allocate.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
        allocate.commandPool = command_pool_;
        allocate.commandBufferCount = 1;
        if (vkAllocateCommandBuffers(device_, &allocate, &command_buffer_) != VK_SUCCESS) {
            return false;
        }
        VkFenceCreateInfo fence {};
        fence.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
        fence.flags = VK_FENCE_CREATE_SIGNALED_BIT;
        if (vkCreateFence(device_, &fence, nullptr, &fence_) != VK_SUCCESS) return false;
        return true;
    }

    bool import_image(int fd, uint32_t format, uint32_t width, uint32_t height,
                      ImportedImage& output)
    {
        VkExternalMemoryImageCreateInfo external {};
        external.sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO;
        external.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;

        VkImageCreateInfo image_info {};
        image_info.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
        image_info.pNext = &external;
        image_info.imageType = VK_IMAGE_TYPE_2D;
        image_info.format = static_cast<VkFormat>(format);
        image_info.extent = {width, height, 1};
        image_info.mipLevels = 1;
        image_info.arrayLayers = 1;
        image_info.samples = VK_SAMPLE_COUNT_1_BIT;
        image_info.tiling = VK_IMAGE_TILING_OPTIMAL;
        image_info.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT |
                           VK_IMAGE_USAGE_INPUT_ATTACHMENT_BIT |
                           VK_IMAGE_USAGE_SAMPLED_BIT;
        image_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        image_info.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        if (vkCreateImage(device_, &image_info, nullptr, &output.image) != VK_SUCCESS) {
            return false;
        }

        VkMemoryRequirements requirements {};
        vkGetImageMemoryRequirements(device_, output.image, &requirements);
        const uint32_t type = find_memory_type(requirements.memoryTypeBits,
                                               VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        if (type == UINT32_MAX) {
            vkDestroyImage(device_, output.image, nullptr);
            output.image = VK_NULL_HANDLE;
            return false;
        }

        VkMemoryDedicatedAllocateInfo dedicated {};
        dedicated.sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO;
        dedicated.image = output.image;

        VkImportMemoryFdInfoKHR import_fd {};
        import_fd.sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR;
        import_fd.pNext = &dedicated;
        import_fd.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;
        import_fd.fd = dup(fd);
        if (import_fd.fd < 0) {
            vkDestroyImage(device_, output.image, nullptr);
            output.image = VK_NULL_HANDLE;
            return false;
        }

        VkMemoryAllocateInfo allocate {};
        allocate.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        allocate.pNext = &import_fd;
        allocate.allocationSize = requirements.size;
        allocate.memoryTypeIndex = type;
        if (vkAllocateMemory(device_, &allocate, nullptr, &output.memory) != VK_SUCCESS) {
            close(import_fd.fd);
            vkDestroyImage(device_, output.image, nullptr);
            output.image = VK_NULL_HANDLE;
            return false;
        }
        if (vkBindImageMemory(device_, output.image, output.memory, 0) != VK_SUCCESS) {
            vkFreeMemory(device_, output.memory, nullptr);
            output.memory = VK_NULL_HANDLE;
            close(import_fd.fd);
            vkDestroyImage(device_, output.image, nullptr);
            output.image = VK_NULL_HANDLE;
            return false;
        }
        return true;
    }

    void release(ImportedImage& image)
    {
        if (device_ == VK_NULL_HANDLE) {
            image = {};
            return;
        }
        if (image.memory) vkFreeMemory(device_, image.memory, nullptr);
        if (image.image) vkDestroyImage(device_, image.image, nullptr);
        image = {};
    }

    void cleanup()
    {
        if (device_ == VK_NULL_HANDLE) return;
        vkDeviceWaitIdle(device_);
        cleanup_staging();
        if (fence_) vkDestroyFence(device_, fence_, nullptr);
        if (command_pool_) vkDestroyCommandPool(device_, command_pool_, nullptr);
        vkDestroyDevice(device_, nullptr);
        vkDestroyInstance(instance_, nullptr);
        device_ = VK_NULL_HANDLE;
        instance_ = VK_NULL_HANDLE;
        queue_ = VK_NULL_HANDLE;
        fence_ = VK_NULL_HANDLE;
        command_pool_ = VK_NULL_HANDLE;
        command_buffer_ = VK_NULL_HANDLE;
        mapped_ = nullptr;
    }

    bool copy_eyes(const ImportedImage& left, const ImportedImage& right,
                   uint32_t src_width, uint32_t src_height,
                   int left_sync_fd, int right_sync_fd,
                   std::vector<uint8_t>& output)
    {
        if (!ensure_staging(src_width, src_height)) return false;

        VkSemaphore semaphores[2] = {VK_NULL_HANDLE, VK_NULL_HANDLE};
        int sync_fds[2] = {left_sync_fd, right_sync_fd};
        uint32_t wait_count = 0;
        for (int i = 0; i < 2; ++i) {
            if (sync_fds[i] < 0 || !import_semaphore_fd_) continue;
            VkSemaphoreCreateInfo semaphore_info {};
            semaphore_info.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO;
            VkSemaphore semaphore = VK_NULL_HANDLE;
            if (vkCreateSemaphore(device_, &semaphore_info, nullptr, &semaphore) != VK_SUCCESS) {
                close(sync_fds[i]);
                continue;
            }
            VkImportSemaphoreFdInfoKHR import_info {};
            import_info.sType = VK_STRUCTURE_TYPE_IMPORT_SEMAPHORE_FD_INFO_KHR;
            import_info.semaphore = semaphore;
            import_info.flags = VK_SEMAPHORE_IMPORT_TEMPORARY_BIT;
            import_info.handleType = VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT;
            import_info.fd = sync_fds[i];
            if (import_semaphore_fd_(device_, &import_info) == VK_SUCCESS) {
                semaphores[wait_count++] = semaphore;
            } else {
                vkDestroySemaphore(device_, semaphore, nullptr);
                close(sync_fds[i]);
            }
        }

        vkWaitForFences(device_, 1, &fence_, VK_TRUE, UINT64_MAX);
        vkResetFences(device_, 1, &fence_);
        vkResetCommandBuffer(command_buffer_, 0);

        VkCommandBufferBeginInfo begin {};
        begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
        begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vkBeginCommandBuffer(command_buffer_, &begin);

        const VkImage images[2] = {left.image, right.image};
        VkImageLayout* layouts[2] = {
            &const_cast<ImportedImage&>(left).layout,
            &const_cast<ImportedImage&>(right).layout,
        };
        // The compositor writes these images on its own device/queue. Make its
        // writes visible to the transfer read every frame, not only on the
        // first layout change. (The one-time UNDEFINED -> GENERAL transition
        // below follows the ALVR Linux renderer, which reads the same
        // SteamVR swap textures the same way.)
        VkMemoryBarrier visibility {};
        visibility.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER;
        visibility.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
        visibility.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(command_buffer_, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                             VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 1, &visibility, 0, nullptr,
                             0, nullptr);
        for (int eye = 0; eye < 2; ++eye) {
            if (*layouts[eye] == VK_IMAGE_LAYOUT_GENERAL) continue;
            VkImageMemoryBarrier barrier {};
            barrier.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
            barrier.oldLayout = *layouts[eye];
            barrier.newLayout = VK_IMAGE_LAYOUT_GENERAL;
            barrier.srcAccessMask = 0;
            barrier.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            barrier.image = images[eye];
            barrier.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
            vkCmdPipelineBarrier(command_buffer_, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                                 VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr,
                                 1, &barrier);
            *layouts[eye] = VK_IMAGE_LAYOUT_GENERAL;
        }

        const VkDeviceSize plane_bytes =
            static_cast<VkDeviceSize>(src_width) * src_height * 4;
        for (int eye = 0; eye < 2; ++eye) {
            VkBufferImageCopy copy {};
            copy.bufferOffset = static_cast<VkDeviceSize>(eye) * aligned_eye_bytes_;
            copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
            copy.imageExtent = {src_width, src_height, 1};
            vkCmdCopyImageToBuffer(command_buffer_, images[eye], VK_IMAGE_LAYOUT_GENERAL,
                                   staging_buffer_, 1, &copy);
        }
        vkEndCommandBuffer(command_buffer_);

        VkPipelineStageFlags wait_stages[2] = {
            VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
        };
        VkSubmitInfo submit {};
        submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
        submit.waitSemaphoreCount = wait_count;
        submit.pWaitSemaphores = wait_count ? semaphores : nullptr;
        submit.pWaitDstStageMask = wait_count ? wait_stages : nullptr;
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &command_buffer_;
        const VkResult submitted = vkQueueSubmit(queue_, 1, &submit, fence_);
        for (uint32_t i = 0; i < wait_count; ++i) {
            vkDestroySemaphore(device_, semaphores[i], nullptr);
        }
        if (submitted != VK_SUCCESS) return false;
        if (vkWaitForFences(device_, 1, &fence_, VK_TRUE, 1000000000) != VK_SUCCESS) {
            return false;
        }

        output.resize(static_cast<size_t>(plane_bytes) * 2);
        std::memcpy(output.data(), mapped_, static_cast<size_t>(plane_bytes));
        std::memcpy(output.data() + plane_bytes,
                    static_cast<const uint8_t*>(mapped_) + aligned_eye_bytes_,
                    static_cast<size_t>(plane_bytes));
        return true;
    }

private:
    uint32_t find_memory_type(uint32_t bits, VkMemoryPropertyFlags flags)
    {
        VkPhysicalDeviceMemoryProperties properties {};
        vkGetPhysicalDeviceMemoryProperties(physical_device_, &properties);
        for (uint32_t i = 0; i < properties.memoryTypeCount; ++i) {
            if ((bits & (1u << i)) &&
                (properties.memoryTypes[i].propertyFlags & flags) == flags) {
                return i;
            }
        }
        return UINT32_MAX;
    }

    void cleanup_staging()
    {
        if (!device_) return;
        if (mapped_) {
            vkUnmapMemory(device_, staging_memory_);
            mapped_ = nullptr;
        }
        if (staging_memory_) {
            vkFreeMemory(device_, staging_memory_, nullptr);
            staging_memory_ = VK_NULL_HANDLE;
        }
        if (staging_buffer_) {
            vkDestroyBuffer(device_, staging_buffer_, nullptr);
            staging_buffer_ = VK_NULL_HANDLE;
        }
        staging_size_ = 0;
        aligned_eye_bytes_ = 0;
    }

    bool ensure_staging(uint32_t width, uint32_t height)
    {
        const VkDeviceSize plane =
            static_cast<VkDeviceSize>(width) * height * 4;
        const VkDeviceSize aligned =
            ((plane + alignment_ - 1) / alignment_) * alignment_;
        if (aligned == aligned_eye_bytes_ && staging_buffer_) return true;
        cleanup_staging();

        VkBufferCreateInfo buffer_info {};
        buffer_info.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        buffer_info.size = aligned * 2;
        buffer_info.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        if (vkCreateBuffer(device_, &buffer_info, nullptr, &staging_buffer_) != VK_SUCCESS) {
            return false;
        }
        VkMemoryRequirements requirements {};
        vkGetBufferMemoryRequirements(device_, staging_buffer_, &requirements);
        const uint32_t type = find_memory_type(
            requirements.memoryTypeBits,
            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        if (type == UINT32_MAX) {
            vkDestroyBuffer(device_, staging_buffer_, nullptr);
            staging_buffer_ = VK_NULL_HANDLE;
            return false;
        }
        VkMemoryAllocateInfo allocate {};
        allocate.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        allocate.allocationSize = requirements.size;
        allocate.memoryTypeIndex = type;
        if (vkAllocateMemory(device_, &allocate, nullptr, &staging_memory_) != VK_SUCCESS) {
            vkDestroyBuffer(device_, staging_buffer_, nullptr);
            staging_buffer_ = VK_NULL_HANDLE;
            return false;
        }
        vkBindBufferMemory(device_, staging_buffer_, staging_memory_, 0);
        if (vkMapMemory(device_, staging_memory_, 0, VK_WHOLE_SIZE, 0, &mapped_) != VK_SUCCESS) {
            vkFreeMemory(device_, staging_memory_, nullptr);
            staging_memory_ = VK_NULL_HANDLE;
            vkDestroyBuffer(device_, staging_buffer_, nullptr);
            staging_buffer_ = VK_NULL_HANDLE;
            return false;
        }
        aligned_eye_bytes_ = aligned;
        staging_size_ = requirements.size;
        return true;
    }

    VkInstance instance_ = VK_NULL_HANDLE;
    VkPhysicalDevice physical_device_ = VK_NULL_HANDLE;
    VkDevice device_ = VK_NULL_HANDLE;
    VkQueue queue_ = VK_NULL_HANDLE;
    uint32_t queue_family_ = UINT32_MAX;
    VkCommandPool command_pool_ = VK_NULL_HANDLE;
    VkCommandBuffer command_buffer_ = VK_NULL_HANDLE;
    VkFence fence_ = VK_NULL_HANDLE;
    PFN_vkImportSemaphoreFdKHR import_semaphore_fd_ = nullptr;
    VkDeviceSize alignment_ = 256;
    VkBuffer staging_buffer_ = VK_NULL_HANDLE;
    VkDeviceMemory staging_memory_ = VK_NULL_HANDLE;
    VkDeviceSize staging_size_ = 0;
    VkDeviceSize aligned_eye_bytes_ = 0;
    void* mapped_ = nullptr;
};

} // namespace

struct FrameStreamer::Impl {
    std::mutex mutex;
    std::mutex gpu_mutex;
    std::condition_variable cv;
    std::unordered_map<vr::SharedTextureHandle_t, std::shared_ptr<SwapSet>> handles;
    std::queue<Job> jobs;
    std::thread worker;
    std::atomic<bool> running {false};
    Gpu gpu;
    Encoder encoder;
    std::unique_ptr<RtpSender> sender;
    std::chrono::steady_clock::time_point last_frame {};
    // Opt-in capture evidence (CAMTRACKVR_CAPTURE_DUMP_DIR): eyes_first.ppm,
    // eyes_latest.ppm (every 100 frames) and the first 10 s of H.264.
    std::string dump_dir;
    FILE* h264_dump = nullptr;
};

FrameStreamer::FrameStreamer() : impl_(std::make_unique<Impl>()) {}

FrameStreamer::~FrameStreamer()
{
    Stop();
}

bool FrameStreamer::Start(const char* host, uint16_t port)
{
    if (!host || !*host) return false;
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        if (impl_->running.load()) return true;
    }
    if (!impl_->gpu.init()) return false;
    if (!impl_->encoder.init()) return false;
    auto sender = std::make_unique<RtpSender>(host, port);
    if (!sender->valid()) return false;
    impl_->sender = std::move(sender);
    impl_->dump_dir.clear();
    if (const char* dump = std::getenv("CAMTRACKVR_CAPTURE_DUMP_DIR")) {
        if (*dump) {
            impl_->dump_dir = dump;
            const std::string path = impl_->dump_dir + "/stream.h264";
            impl_->h264_dump = std::fopen(path.c_str(), "wb");
            char message[512] {};
            std::snprintf(message, sizeof(message), "camtrackvr: capture dump to %s (%s)",
                          impl_->dump_dir.c_str(),
                          impl_->h264_dump ? "ok" : "cannot open stream.h264");
            log_line(message);
        }
    }
    impl_->running.store(true);
    impl_->worker = std::thread([this]() {
        log_line("camtrackvr: capture worker started");
        uint64_t queued = 0;
        uint64_t sent = 0;
        uint64_t copy_failures = 0;
        uint64_t encode_failures = 0;
        while (impl_->running.load()) {
            Job job {};
            {
                std::unique_lock<std::mutex> lock(impl_->mutex);
                impl_->cv.wait(lock, [this] {
                    return !impl_->jobs.empty() || !impl_->running.load();
                });
                if (!impl_->running.load()) break;
                job = impl_->jobs.front();
                impl_->jobs.pop();
            }
            ++queued;
            if (queued == 1) log_line("camtrackvr: first direct-mode frame queued");

            std::vector<uint8_t> eyes;
            uint32_t width = 0;
            uint32_t height = 0;
            uint32_t format = 0;
            uint32_t left_index = 0;
            uint32_t right_index = 0;
            std::shared_ptr<SwapSet> left_set;
            std::shared_ptr<SwapSet> right_set;
            {
                std::lock_guard<std::mutex> lock(impl_->mutex);
                auto left_entry = impl_->handles.find(job.left);
                auto right_entry = impl_->handles.find(job.right);
                if (left_entry == impl_->handles.end() ||
                    right_entry == impl_->handles.end()) {
                    static uint64_t unknown = 0;
                    ++unknown;
                    if (unknown <= 8 || unknown % 60 == 0) {
                        char message[192]{};
                        std::snprintf(message, sizeof(message),
                            "camtrackvr: QueueFrame unknown handles left=%llu right=%llu (%llu)",
                            static_cast<unsigned long long>(job.left),
                            static_cast<unsigned long long>(job.right),
                            static_cast<unsigned long long>(unknown));
                        log_line(message);
                    }
                    continue;
                }
                left_set = left_entry->second;
                right_set = right_entry->second;
                for (uint32_t i = 0; i < 3; ++i) {
                    if (left_set->handles[i] == job.left) left_index = i;
                    if (right_set->handles[i] == job.right) right_index = i;
                }
                width = left_set->width;
                height = left_set->height;
                format = left_set->format;
                if (right_set->width != width || right_set->height != height ||
                    right_set->format != format) {
                    static uint64_t mismatched = 0;
                    if (++mismatched <= 3) {
                        log_line("camtrackvr: left/right eye textures differ in size or format; frame skipped");
                    }
                    continue;
                }
            }
            {
                // GPU reads are serialized here, not under impl_->mutex, so the
                // compositor thread calling QueueFrame never waits for a fence.
                // Images and fds are read from the sets only now, after the dead
                // check, so an Unregister in between cannot leave us with freed
                // handles.
                std::lock_guard<std::mutex> gpu_lock(impl_->gpu_mutex);
                if (left_set->dead || right_set->dead) continue;
                const int sync_fds[2] = {
                    export_read_sync_fd(left_set->fds[left_index]),
                    export_read_sync_fd(right_set->fds[right_index]),
                };
                if (!impl_->gpu.copy_eyes(left_set->images[left_index],
                                          right_set->images[right_index],
                                          width, height, sync_fds[0], sync_fds[1], eyes)) {
                    ++copy_failures;
                    if (copy_failures <= 3 || copy_failures % 20 == 0) {
                        char message[160] {};
                        std::snprintf(message, sizeof(message),
                                      "camtrackvr: GPU readback failed %ux%u (#%llu)",
                                      width, height,
                                      static_cast<unsigned long long>(copy_failures));
                        log_line(message);
                    }
                    continue;
                }
            }

            // RegisterSwapSet only accepts formats with a mapping, so this is
            // never AV_PIX_FMT_NONE here.
            const AVPixelFormat source_format = pixel_format_for(format);
            const bool bgra = source_format == AV_PIX_FMT_BGRA;
            const CropRect crops[2] = {
                crop_from_bounds(job.bounds[0], width, height),
                crop_from_bounds(job.bounds[1], width, height),
            };
            const size_t plane = static_cast<size_t>(width) * height * 4;
            const uint32_t luma_left = sample_luma(eyes.data(), width, height, bgra);
            const uint32_t luma_right = sample_luma(eyes.data() + plane, width, height, bgra);
            if (!impl_->dump_dir.empty()) {
                if (sent == 0) write_ppm(impl_->dump_dir + "/eyes_first.ppm", eyes.data(),
                                         width, height, bgra);
                if (sent % 100 == 0) write_ppm(impl_->dump_dir + "/eyes_latest.ppm", eyes.data(),
                                               width, height, bgra);
            }
            std::vector<uint8_t> h264;
            if (!impl_->encoder.encode(eyes.data(), width, height, crops, source_format,
                                       job.timestamp_us, h264)) {
                ++encode_failures;
                if (encode_failures <= 3 || encode_failures % 20 == 0) {
                    char message[160] {};
                    std::snprintf(message, sizeof(message),
                                  "camtrackvr: H.264 encode failed (format=%u, #%llu)",
                                  format, static_cast<unsigned long long>(encode_failures));
                    log_line(message);
                }
                continue;
            }
            impl_->sender->send_frame(h264, job.timestamp_us);
            if (impl_->h264_dump) {
                std::fwrite(h264.data(), 1, h264.size(), impl_->h264_dump);
                if (sent + 1 >= kFps * 10) {
                    std::fclose(impl_->h264_dump);
                    impl_->h264_dump = nullptr;
                    log_line("camtrackvr: capture dump: wrote 10 s of H.264");
                }
            }
            ++sent;
            // Keyframes (every kFps frames) carry the real picture size; P
            // frames of a static scene are tiny. Log both kinds plus the eye
            // brightness so a black capture is obvious.
            if (sent <= 2 || sent % 20 == 0 || sent % 20 == 1) {
                char message[256] {};
                std::snprintf(message, sizeof(message),
                              "camtrackvr: RTP frame #%llu %ux%u crop L=%ux%u+%u+%u R=%ux%u+%u+%u "
                              "%zu bytes luma L=%u R=%u",
                              static_cast<unsigned long long>(sent), width, height,
                              crops[0].width, crops[0].height, crops[0].x, crops[0].y,
                              crops[1].width, crops[1].height, crops[1].x, crops[1].y,
                              h264.size(), luma_left, luma_right);
                log_line(message);
            }
        }
        log_line("camtrackvr: capture worker exited");
    });

    char message[256] {};
    std::snprintf(message, sizeof(message),
                  "camtrackvr: direct-mode capture streaming to %s:%u at 1920x900/%ufps",
                  host, port, kFps);
    log_line(message);
    return true;
}

void FrameStreamer::Stop()
{
    log_line("camtrackvr: capture worker stopping");
    impl_->running.store(false);
    impl_->cv.notify_all();
    if (impl_->worker.joinable()) impl_->worker.join();
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        std::lock_guard<std::mutex> gpu_lock(impl_->gpu_mutex);
        impl_->sender.reset();
        auto* resources = vr::VRIPCResourceManager();
        for (auto& entry : impl_->handles) {
            auto& set = entry.second;
            if (set->dead) continue;  // shared by three handles; release once
            set->dead = true;
            for (auto& image : set->images) impl_->gpu.release(image);
            for (int i = 0; i < 3; ++i) {
                if (set->fds[i] >= 0) close(set->fds[i]);
                if (set->referenced[i] && resources) {
                    resources->UnrefResource(set->handles[i]);
                }
            }
            set->handles[0] = set->handles[1] = set->handles[2] = 0;
        }
        impl_->handles.clear();
        while (!impl_->jobs.empty()) impl_->jobs.pop();
    }
    if (impl_->h264_dump) {
        std::fclose(impl_->h264_dump);
        impl_->h264_dump = nullptr;
    }
    impl_->encoder.close();
    {
        std::lock_guard<std::mutex> gpu_lock(impl_->gpu_mutex);
        impl_->gpu.cleanup();
    }
}

void FrameStreamer::RegisterSwapSet(uint32_t pid, uint32_t width, uint32_t height,
                                    uint32_t format,
                                    const vr::SharedTextureHandle_t* handles)
{
    if (!handles) return;
    // In driver direct mode an app's own swap textures are what SubmitLayer
    // hands the driver as layer 0 while the app runs (seen 2026-11-29: the
    // probe's 256x256 sets replaced the compositor's 1916x1076 ones), so app
    // textures of any size must be capturable. The old size filter (and its
    // "WaitForAcquire" theory) predates finding the GPU faults of P19/P20.
    // CAMTRACKVR_CAPTURE_MIN_SIZE restores a minimum edge length if needed.
    static const uint32_t min_edge = [] {
        const char* value = std::getenv("CAMTRACKVR_CAPTURE_MIN_SIZE");
        const long parsed = value ? std::strtol(value, nullptr, 10) : 0;
        return parsed > 0 ? static_cast<uint32_t>(parsed) : 16u;
    }();
    if (width < min_edge || height < min_edge) return;
    if (pixel_format_for(format) == AV_PIX_FMT_NONE) {
        char message[160] {};
        std::snprintf(message, sizeof(message),
                      "camtrackvr: swap set %ux%u has unsupported VkFormat %u; not captured",
                      width, height, format);
        log_line(message);
        return;
    }
    auto* resources = vr::VRIPCResourceManager();
    if (!resources) {
        log_line("camtrackvr: IPC resource manager unavailable for capture");
        return;
    }
    auto set = std::make_shared<SwapSet>();
    set->pid = pid;
    set->width = width;
    set->height = height;
    set->format = format;

    std::lock_guard<std::mutex> lock(impl_->mutex);
    std::lock_guard<std::mutex> gpu_lock(impl_->gpu_mutex);
    for (uint32_t i = 0; i < 3; ++i) {
        set->handles[i] = handles[i];
        uint64_t ipc = 0;
        if (!resources->RefResource(handles[i], &ipc) || !ipc ||
            !resources->ReceiveSharedFd(ipc, &set->fds[i])) {
            break;
        }
        set->referenced[i] = true;
        if (!impl_->gpu.import_image(set->fds[i], format, width, height, set->images[i])) {
            break;
        }
    }
    bool complete = true;
    for (uint32_t i = 0; i < 3; ++i) {
        complete = complete && set->referenced[i] && set->images[i].image != VK_NULL_HANDLE;
    }
    if (!complete) {
        for (uint32_t i = 0; i < 3; ++i) {
            impl_->gpu.release(set->images[i]);
            if (set->fds[i] >= 0) close(set->fds[i]);
            if (set->referenced[i]) resources->UnrefResource(set->handles[i]);
        }
        log_line("camtrackvr: failed to import direct-mode swap textures");
        return;
    }
    for (uint32_t i = 0; i < 3; ++i) {
        impl_->handles[handles[i]] = set;
    }
    char message[256] {};
    std::snprintf(message, sizeof(message),
                  "camtrackvr: imported swap set pid=%u %ux%u format=%u",
                  pid, width, height, format);
    log_line(message);
}

void FrameStreamer::UnregisterSwapSet(vr::SharedTextureHandle_t handle)
{
    std::lock_guard<std::mutex> lock(impl_->mutex);
    std::lock_guard<std::mutex> gpu_lock(impl_->gpu_mutex);
    auto it = impl_->handles.find(handle);
    if (it == impl_->handles.end()) return;
    auto set = it->second;
    auto* resources = vr::VRIPCResourceManager();
    for (uint32_t i = 0; i < 3; ++i) {
        impl_->handles.erase(set->handles[i]);
    }
    set->dead = true;
    for (auto& image : set->images) impl_->gpu.release(image);
    for (uint32_t i = 0; i < 3; ++i) {
        if (set->fds[i] >= 0) close(set->fds[i]);
        if (set->referenced[i] && resources) resources->UnrefResource(set->handles[i]);
    }
}

void FrameStreamer::UnregisterPid(uint32_t pid)
{
    std::vector<vr::SharedTextureHandle_t> keys;
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        for (auto& entry : impl_->handles) {
            if (entry.second->pid == pid) keys.push_back(entry.first);
        }
    }
    for (auto key : keys) UnregisterSwapSet(key);
}

void FrameStreamer::QueueFrame(vr::SharedTextureHandle_t left,
                               vr::SharedTextureHandle_t right,
                               const vr::VRTextureBounds_t& left_bounds,
                               const vr::VRTextureBounds_t& right_bounds)
{
    static std::atomic<uint64_t> calls {0};
    const uint64_t call = calls.fetch_add(1, std::memory_order_relaxed) + 1;
    if (call <= 5 || call % 100 == 0) {
        char message[160] {};
        std::snprintf(message, sizeof(message),
                      "camtrackvr: QueueFrame #%llu left=%llu right=%llu",
                      static_cast<unsigned long long>(call),
                      static_cast<unsigned long long>(left),
                      static_cast<unsigned long long>(right));
        log_line(message);
    }
    if (!left || !right) return;
    const auto now = std::chrono::steady_clock::now();
    {
        std::lock_guard<std::mutex> lock(impl_->mutex);
        if (!impl_->running.load()) {
            static std::atomic<uint64_t> stopped_calls {0};
            if (stopped_calls.fetch_add(1, std::memory_order_relaxed) == 0) {
                log_line("camtrackvr: QueueFrame ignored, streamer stopped");
            }
            return;
        }
        const auto interval = std::chrono::milliseconds(1000 / kFps);
        if (impl_->last_frame.time_since_epoch().count() &&
            now - impl_->last_frame < interval) {
            return;
        }
        impl_->last_frame = now;
        if (impl_->jobs.size() >= kMaxQueue) impl_->jobs.pop();
        Job job {};
        job.timestamp_us = static_cast<uint64_t>(
            std::chrono::duration_cast<std::chrono::microseconds>(
                now.time_since_epoch()).count());
        job.left = left;
        job.right = right;
        job.bounds[0] = left_bounds;
        job.bounds[1] = right_bounds;
        impl_->jobs.push(job);
        static std::atomic<uint64_t> pushes {0};
        if (pushes.fetch_add(1, std::memory_order_relaxed) == 0) {
            log_line("camtrackvr: first frame pushed to worker");
        }
    }
    impl_->cv.notify_one();
}

} // namespace camtrackvr
