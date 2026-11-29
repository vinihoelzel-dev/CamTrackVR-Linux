/**
 * CamTrackVR VirtualDisplay - IVRVirtualDisplay implementation for wireless stereo streaming.
 *
 * This component receives the SteamVR compositor's final backbuffer via Present(),
 * encodes it to H.264 using FFmpeg/libx264, and streams it via RTP/UDP to the
 * Android HMD client on port 9006.
 *
 * On Linux/SteamVR, the backbufferTextureHandle in PresentInfo_t is typically
 * a Vulkan VkImage or a dmabuf fd. This implementation attempts to handle both
 * by importing the handle into a Vulkan context and blitting to a host-visible
 * staging buffer for CPU readback and encoding.
 *
 * NOTE: This is a prototype implementation. The exact handle type depends on
 * the SteamVR compositor's configuration and GPU driver. On Linux with NVIDIA
 * proprietary drivers, it's typically a VkImage with external memory support.
 */

#ifdef _WIN32
#error "VirtualDisplay implementation is Linux-only for now"
#endif

#include <openvr_driver.h>

#include <arpa/inet.h>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/mman.h>
#include <thread>
#include <unistd.h>
#include <vector>
#include <atomic>
#include <mutex>
#include <condition_variable>
#include <queue>
#include <memory>

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/avutil.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libavutil/time.h>
#include <libswscale/swscale.h>
}

// Vulkan headers for Linux GPU resource handling
#define VK_USE_PLATFORM_XCB_KHR
#include <vulkan/vulkan.h>
#include <vulkan/vulkan_xcb.h>

namespace {

constexpr uint16_t kVideoPort = 9006;
constexpr uint32_t kTargetWidth = 1920;   // Side-by-side: 960 per eye
constexpr uint32_t kTargetHeight = 1080;
constexpr uint32_t kEyeWidth = kTargetWidth / 2;
constexpr uint32_t kTargetFPS = 60;
constexpr int kBitrate = 2000000;  // 2 Mbps
constexpr int kKeyframeInterval = 60;

// RTP constants
constexpr uint8_t kRTPVersion = 2;
constexpr uint8_t kH264PayloadType = 96;
constexpr size_t kRTPHeaderSize = 12;
constexpr size_t kMaxRTPPayload = 1300;  // MTU-safe
constexpr uint8_t kFU_A = 28;
constexpr uint8_t kFU_START = 0x80;
constexpr uint8_t kFU_END = 0x40;

struct FrameTask {
    std::vector<uint8_t> data;
    uint64_t timestamp_us;
    uint32_t frame_id;
};

class RTPStreamer {
public:
    RTPStreamer(const std::string& host, uint16_t port)
        : host_(host), port_(port), sequence_(0), ssrc_(random_ssrc()), timestamp_offset_(0) {
        socket_fd_ = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (socket_fd_ < 0) {
            perror("socket");
            return;
        }
        int sndbuf = 1 << 20;
        setsockopt(socket_fd_, SOL_SOCKET, SO_SNDBUF, &sndbuf, sizeof(sndbuf));

        memset(&dest_addr_, 0, sizeof(dest_addr_));
        dest_addr_.sin_family = AF_INET;
        dest_addr_.sin_port = htons(port_);
        inet_pton(AF_INET, host_.c_str(), &dest_addr_.sin_addr);

        running_ = true;
        worker_ = std::thread(&RTPStreamer::send_loop, this);
    }

    ~RTPStreamer() {
        running_ = false;
        cv_.notify_all();
        if (worker_.joinable()) worker_.join();
        if (socket_fd_ >= 0) close(socket_fd_);
    }

    void queue_frame(const std::vector<uint8_t>& nal_data, uint64_t timestamp_us, uint32_t frame_id) {
        std::lock_guard<std::mutex> lock(mutex_);
        queue_.push({nal_data, timestamp_us, frame_id});
        cv_.notify_one();
    }

private:
    static uint32_t random_ssrc() {
        return static_cast<uint32_t>(std::chrono::steady_clock::now().time_since_epoch().count());
    }

    void send_loop() {
        while (running_) {
            FrameTask task;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                cv_.wait(lock, [this] { return !queue_.empty() || !running_; });
                if (!running_) break;
                task = std::move(queue_.front());
                queue_.pop();
            }
            send_nal_units(task.data, task.timestamp_us);
        }
    }

    void send_nal_units(const std::vector<uint8_t>& annex_b_data, uint64_t timestamp_us) {
        std::vector<std::pair<const uint8_t*, size_t>> nals;
        const uint8_t* data = annex_b_data.data();
        size_t size = annex_b_data.size();
        size_t offset = 0;

        while (offset + 3 < size) {
            if (data[offset] == 0 && data[offset + 1] == 0 &&
                ((data[offset + 2] == 1) || (offset + 3 < size && data[offset + 2] == 0 && data[offset + 3] == 1))) {
                size_t start_code_size = (data[offset + 2] == 1) ? 3 : 4;
                size_t nal_start = offset + start_code_size;
                size_t nal_end = nal_start;

                while (nal_end + 3 < size) {
                    if (data[nal_end] == 0 && data[nal_end + 1] == 0 &&
                        ((data[nal_end + 2] == 1) || (nal_end + 3 < size && data[nal_end + 2] == 0 && data[nal_end + 3] == 1))) {
                        break;
                    }
                    nal_end++;
                }

                if (nal_end > nal_start) {
                    nals.emplace_back(data + nal_start, nal_end - nal_start);
                }
                offset = nal_end;
            } else {
                offset++;
            }
        }

        if (nals.empty()) return;

        uint32_t rtp_timestamp = static_cast<uint32_t>((timestamp_us * 90) / 1000);

        for (size_t i = 0; i < nals.size(); ++i) {
            const uint8_t* nal = nals[i].first;
            size_t nal_size = nals[i].second;
            bool is_last = (i == nals.size() - 1);

            if (nal_size <= kMaxRTPPayload) {
                send_rtp_packet(nal, nal_size, rtp_timestamp, is_last);
            } else {
                send_fu_a(nal, nal_size, rtp_timestamp, is_last);
            }
        }
    }

    void send_rtp_packet(const uint8_t* payload, size_t payload_size, uint32_t timestamp, bool marker) {
        std::vector<uint8_t> packet(kRTPHeaderSize + payload_size);
        packet[0] = kRTPVersion << 6;
        packet[1] = (marker ? 0x80 : 0) | kH264PayloadType;
        packet[2] = sequence_ >> 8;
        packet[3] = sequence_ & 0xFF;
        sequence_ = (sequence_ + 1) & 0xFFFF;
        packet[4] = timestamp >> 24;
        packet[5] = timestamp >> 16;
        packet[6] = timestamp >> 8;
        packet[7] = timestamp & 0xFF;
        packet[8] = ssrc_ >> 24;
        packet[9] = ssrc_ >> 16;
        packet[10] = ssrc_ >> 8;
        packet[11] = ssrc_ & 0xFF;
        memcpy(packet.data() + kRTPHeaderSize, payload, payload_size);

        sendto(socket_fd_, packet.data(), packet.size(), 0,
               reinterpret_cast<struct sockaddr*>(&dest_addr_), sizeof(dest_addr_));
    }

    void send_fu_a(const uint8_t* nal, size_t nal_size, uint32_t timestamp, bool last_nal_marker) {
        uint8_t nal_header = nal[0];
        uint8_t fu_indicator = (nal_header & 0xE0) | kFU_A;
        uint8_t nal_type = nal_header & 0x1F;

        size_t offset = 1;
        bool first = true;
        while (offset < nal_size) {
            size_t chunk_size = std::min(kMaxRTPPayload - 2, nal_size - offset);
            bool last = (offset + chunk_size == nal_size);

            std::vector<uint8_t> packet(kRTPHeaderSize + 2 + chunk_size);
            packet[0] = kRTPVersion << 6;
            packet[1] = (last && last_nal_marker ? 0x80 : 0) | kH264PayloadType;
            packet[2] = sequence_ >> 8;
            packet[3] = sequence_ & 0xFF;
            sequence_ = (sequence_ + 1) & 0xFFFF;
            packet[4] = timestamp >> 24;
            packet[5] = timestamp >> 16;
            packet[6] = timestamp >> 8;
            packet[7] = timestamp & 0xFF;
            packet[8] = ssrc_ >> 24;
            packet[9] = ssrc_ >> 16;
            packet[10] = ssrc_ >> 8;
            packet[11] = ssrc_ & 0xFF;

            packet[kRTPHeaderSize] = fu_indicator;
            packet[kRTPHeaderSize + 1] = nal_type | (first ? kFU_START : 0) | (last ? kFU_END : 0);
            memcpy(packet.data() + kRTPHeaderSize + 2, nal + offset, chunk_size);

            sendto(socket_fd_, packet.data(), packet.size(), 0,
                   reinterpret_cast<struct sockaddr*>(&dest_addr_), sizeof(dest_addr_));

            offset += chunk_size;
            first = false;
        }
    }

    std::string host_;
    uint16_t port_;
    int socket_fd_ = -1;
    struct sockaddr_in dest_addr_;
    uint16_t sequence_;
    uint32_t ssrc_;
    uint32_t timestamp_offset_;

    std::mutex mutex_;
    std::condition_variable cv_;
    std::queue<FrameTask> queue_;
    std::thread worker_;
    std::atomic<bool> running_{false};
};

class FFmpegEncoder {
public:
    FFmpegEncoder(uint32_t width, uint32_t height, uint32_t fps, int bitrate)
        : width_(width), height_(height), fps_(fps), bitrate_(bitrate) {}

    ~FFmpegEncoder() {
        close();
    }

    bool init() {
        avformat_network_init();

        const AVCodec* codec = avcodec_find_encoder_by_name("libx264");
        if (!codec) {
            fprintf(stderr, "libx264 encoder not found\n");
            return false;
        }

        ctx_ = avcodec_alloc_context3(codec);
        if (!ctx_) return false;

        ctx_->codec_id = AV_CODEC_ID_H264;
        ctx_->codec_type = AVMEDIA_TYPE_VIDEO;
        ctx_->width = width_;
        ctx_->height = height_;
        ctx_->time_base = {1, static_cast<int>(fps_)};
        ctx_->framerate = {static_cast<int>(fps_), 1};
        ctx_->pix_fmt = AV_PIX_FMT_YUV420P;
        ctx_->bit_rate = bitrate_;
        ctx_->gop_size = kKeyframeInterval;
        ctx_->max_b_frames = 0;
        ctx_->thread_count = 1;

        av_opt_set(ctx_->priv_data, "preset", "ultrafast", 0);
        av_opt_set(ctx_->priv_data, "tune", "zerolatency", 0);
        av_opt_set(ctx_->priv_data, "profile", "baseline", 0);
        av_opt_set(ctx_->priv_data, "level", "3.1", 0);

        if (avcodec_open2(ctx_, codec, nullptr) < 0) {
            fprintf(stderr, "Failed to open encoder\n");
            return false;
        }

        frame_ = av_frame_alloc();
        if (!frame_) return false;
        frame_->format = ctx_->pix_fmt;
        frame_->width = ctx_->width;
        frame_->height = ctx_->height;
        if (av_frame_get_buffer(frame_, 32) < 0) {
            fprintf(stderr, "Failed to allocate frame buffer\n");
            return false;
        }

        sws_ctx_ = sws_getContext(
            width_, height_, AV_PIX_FMT_RGBA,
            width_, height_, AV_PIX_FMT_YUV420P,
            SWS_FAST_BILINEAR, nullptr, nullptr, nullptr);
        if (!sws_ctx_) {
            fprintf(stderr, "Failed to create swscale context\n");
            return false;
        }

        pkt_ = av_packet_alloc();
        return true;
    }

    void close() {
        if (ctx_) {
            avcodec_free_context(&ctx_);
            ctx_ = nullptr;
        }
        if (frame_) {
            av_frame_free(&frame_);
            frame_ = nullptr;
        }
        if (sws_ctx_) {
            sws_freeContext(sws_ctx_);
            sws_ctx_ = nullptr;
        }
        if (pkt_) {
            av_packet_free(&pkt_);
            pkt_ = nullptr;
        }
    }

    bool encode_rgba(const uint8_t* rgba_data, int stride, uint64_t timestamp_us, std::vector<uint8_t>& output) {
        if (!ctx_ || !frame_ || !sws_ctx_) return false;

        const uint8_t* src[4] = {rgba_data, nullptr, nullptr, nullptr};
        int src_stride[4] = {stride, 0, 0, 0};
        sws_scale(sws_ctx_, src, src_stride, 0, height_,
                  frame_->data, frame_->linesize);

        frame_->pts = static_cast<int64_t>(timestamp_us * fps_ / 1000000);

        int ret = avcodec_send_frame(ctx_, frame_);
        if (ret < 0) {
            fprintf(stderr, "avcodec_send_frame failed: %d\n", ret);
            return false;
        }

        output.clear();
        while (ret >= 0) {
            ret = avcodec_receive_packet(ctx_, pkt_);
            if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) break;
            if (ret < 0) {
                fprintf(stderr, "avcodec_receive_packet failed: %d\n", ret);
                return false;
            }
            append_annex_b(pkt_->data, pkt_->size, output);
            av_packet_unref(pkt_);
        }
        return true;
    }

private:
    static void append_annex_b(const uint8_t* data, int size, std::vector<uint8_t>& output) {
        const uint8_t start_code[4] = {0, 0, 0, 1};
        output.insert(output.end(), start_code, start_code + 4);
        output.insert(output.end(), data, data + size);
    }

    uint32_t width_, height_, fps_;
    int bitrate_;

    AVCodecContext* ctx_ = nullptr;
    AVFrame* frame_ = nullptr;
    SwsContext* sws_ctx_ = nullptr;
    AVPacket* pkt_ = nullptr;
};

class VulkanContext {
public:
    VulkanContext() = default;
    ~VulkanContext() { cleanup(); }

    bool init() {
        VkApplicationInfo app_info{};
        app_info.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
        app_info.pApplicationName = "CamTrackVR VirtualDisplay";
        app_info.apiVersion = VK_API_VERSION_1_2;

        VkInstanceCreateInfo create_info{};
        create_info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
        create_info.pApplicationInfo = &app_info;

        const char* extensions[] = {
            VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME,
            VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
            VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME,
        };
        create_info.enabledExtensionCount = 3;
        create_info.ppEnabledExtensionNames = extensions;

        if (vkCreateInstance(&create_info, nullptr, &instance_) != VK_SUCCESS) {
            fprintf(stderr, "Failed to create Vulkan instance\n");
            return false;
        }

        uint32_t device_count = 0;
        vkEnumeratePhysicalDevices(instance_, &device_count, nullptr);
        if (device_count == 0) {
            fprintf(stderr, "No Vulkan physical devices\n");
            return false;
        }
        std::vector<VkPhysicalDevice> devices(device_count);
        vkEnumeratePhysicalDevices(instance_, &device_count, devices.data());

        for (VkPhysicalDevice dev : devices) {
            VkPhysicalDeviceProperties props;
            vkGetPhysicalDeviceProperties(dev, &props);

            uint32_t queue_count = 0;
            vkGetPhysicalDeviceQueueFamilyProperties(dev, &queue_count, nullptr);
            std::vector<VkQueueFamilyProperties> queues(queue_count);
            vkGetPhysicalDeviceQueueFamilyProperties(dev, &queue_count, queues.data());

            for (uint32_t i = 0; i < queue_count; ++i) {
                if (queues[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) {
                    VkPhysicalDeviceExternalImageFormatInfo ext_info{};
                    ext_info.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_IMAGE_FORMAT_INFO;
                    ext_info.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;

                    VkPhysicalDeviceImageFormatInfo2 img_info{};
                    img_info.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2;
                    img_info.format = VK_FORMAT_R8G8B8A8_UNORM;
                    img_info.type = VK_IMAGE_TYPE_2D;
                    img_info.tiling = VK_IMAGE_TILING_OPTIMAL;
                    img_info.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
                                     VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
                    img_info.flags = 0;
                    img_info.pNext = &ext_info;

                    VkImageFormatProperties2 fmt_props{};
                    fmt_props.sType = VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2;
                    if (vkGetPhysicalDeviceImageFormatProperties2(dev, &img_info, &fmt_props) == VK_SUCCESS) {
                        physical_device_ = dev;
                        queue_family_ = i;
                        break;
                    }
                }
            }
            if (physical_device_) break;
        }

        if (!physical_device_) {
            fprintf(stderr, "No suitable Vulkan device with external memory support\n");
            return false;
        }

        float queue_priority = 1.0f;
        VkDeviceQueueCreateInfo queue_info{};
        queue_info.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
        queue_info.queueFamilyIndex = queue_family_;
        queue_info.queueCount = 1;
        queue_info.pQueuePriorities = &queue_priority;

        const char* device_extensions[] = {
            VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME,
            VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME,
        };
        VkDeviceCreateInfo device_info{};
        device_info.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
        device_info.queueCreateInfoCount = 1;
        device_info.pQueueCreateInfos = &queue_info;
        device_info.enabledExtensionCount = 2;
        device_info.ppEnabledExtensionNames = device_extensions;

        if (vkCreateDevice(physical_device_, &device_info, nullptr, &device_) != VK_SUCCESS) {
            fprintf(stderr, "Failed to create Vulkan device\n");
            return false;
        }

        vkGetDeviceQueue(device_, queue_family_, 0, &queue_);

        VkCommandPoolCreateInfo pool_info{};
        pool_info.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
        pool_info.queueFamilyIndex = queue_family_;
        pool_info.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
        if (vkCreateCommandPool(device_, &pool_info, nullptr, &cmd_pool_) != VK_SUCCESS) {
            fprintf(stderr, "Failed to create command pool\n");
            return false;
        }

        VkCommandBufferAllocateInfo alloc_info{};
        alloc_info.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
        alloc_info.commandPool = cmd_pool_;
        alloc_info.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
        alloc_info.commandBufferCount = 1;
        if (vkAllocateCommandBuffers(device_, &alloc_info, &cmd_buffer_) != VK_SUCCESS) {
            fprintf(stderr, "Failed to allocate command buffer\n");
            return false;
        }

        VkFenceCreateInfo fence_info{};
        fence_info.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
        fence_info.flags = VK_FENCE_CREATE_SIGNALED_BIT;
        if (vkCreateFence(device_, &fence_info, nullptr, &fence_) != VK_SUCCESS) {
            fprintf(stderr, "Failed to create fence\n");
            return false;
        }

        return true;
    }

    VkDevice device() const { return device_; }

    bool import_backbuffer(uint64_t handle, VkImage& out_image, VkDeviceMemory& out_memory,
                           VkImageLayout& current_layout, uint32_t& width, uint32_t& height) {
        VkImportMemoryFdInfoKHR import_info{};
        import_info.sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR;
        import_info.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;
        import_info.fd = static_cast<int>(handle);

        VkMemoryDedicatedAllocateInfoKHR dedicated_info{};
        dedicated_info.sType = VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO_KHR;
        dedicated_info.image = VK_NULL_HANDLE;

        VkMemoryAllocateInfo alloc_info{};
        alloc_info.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        alloc_info.allocationSize = 0;
        alloc_info.memoryTypeIndex = 0;
        alloc_info.pNext = &dedicated_info;

        VkImageCreateInfo img_info{};
        img_info.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
        img_info.imageType = VK_IMAGE_TYPE_2D;
        img_info.format = VK_FORMAT_R8G8B8A8_UNORM;
        img_info.extent = {kTargetWidth, kTargetHeight, 1};
        img_info.mipLevels = 1;
        img_info.arrayLayers = 1;
        img_info.samples = VK_SAMPLE_COUNT_1_BIT;
        img_info.tiling = VK_IMAGE_TILING_OPTIMAL;
        img_info.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
                         VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
        img_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        img_info.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        img_info.flags = 0;
        img_info.pNext = nullptr;

        VkExternalMemoryImageCreateInfo ext_img_info{};
        ext_img_info.sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_IMAGE_CREATE_INFO;
        ext_img_info.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_FD_BIT;
        img_info.pNext = &ext_img_info;

        if (vkCreateImage(device_, &img_info, nullptr, &out_image) != VK_SUCCESS) {
            fprintf(stderr, "Failed to create image for import\n");
            return false;
        }

        VkMemoryRequirements mem_req;
        vkGetImageMemoryRequirements(device_, out_image, &mem_req);
        alloc_info.allocationSize = mem_req.size;

        VkPhysicalDeviceMemoryProperties mem_props;
        vkGetPhysicalDeviceMemoryProperties(physical_device_, &mem_props);
        bool found = false;
        for (uint32_t i = 0; i < mem_props.memoryTypeCount; ++i) {
            if ((mem_req.memoryTypeBits & (1 << i)) &&
                (mem_props.memoryTypes[i].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) {
                alloc_info.memoryTypeIndex = i;
                found = true;
                break;
            }
        }
        if (!found) {
            vkDestroyImage(device_, out_image, nullptr);
            return false;
        }

        VkDeviceMemory imported_memory;
        if (vkAllocateMemory(device_, &alloc_info, nullptr, &imported_memory) != VK_SUCCESS) {
            vkDestroyImage(device_, out_image, nullptr);
            return false;
        }

        if (vkBindImageMemory(device_, out_image, imported_memory, 0) != VK_SUCCESS) {
            vkFreeMemory(device_, imported_memory, nullptr);
            vkDestroyImage(device_, out_image, nullptr);
            return false;
        }

        out_memory = imported_memory;
        width = kTargetWidth;
        height = kTargetHeight;
        current_layout = VK_IMAGE_LAYOUT_UNDEFINED;
        return true;
    }

    bool blit_to_staging(VkImage src_image, VkImageLayout src_layout,
                         uint32_t width, uint32_t height,
                         std::vector<uint8_t>& out_rgba) {
        VkDeviceSize buffer_size = static_cast<VkDeviceSize>(width) * height * 4;
        VkBufferCreateInfo buf_info{};
        buf_info.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
        buf_info.size = buffer_size;
        buf_info.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        buf_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;

        VkBuffer staging_buffer;
        if (vkCreateBuffer(device_, &buf_info, nullptr, &staging_buffer) != VK_SUCCESS) {
            return false;
        }

        VkMemoryRequirements mem_req;
        vkGetBufferMemoryRequirements(device_, staging_buffer, &mem_req);

        VkMemoryAllocateInfo alloc_info{};
        alloc_info.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
        alloc_info.allocationSize = mem_req.size;
        alloc_info.memoryTypeIndex = find_memory_type(mem_req.memoryTypeBits,
                                                       VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                                       VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        if (alloc_info.memoryTypeIndex == UINT32_MAX) {
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            return false;
        }

        VkDeviceMemory staging_memory;
        if (vkAllocateMemory(device_, &alloc_info, nullptr, &staging_memory) != VK_SUCCESS) {
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            return false;
        }

        if (vkBindBufferMemory(device_, staging_buffer, staging_memory, 0) != VK_SUCCESS) {
            vkFreeMemory(device_, staging_memory, nullptr);
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            return false;
        }

        vkWaitForFences(device_, 1, &fence_, VK_TRUE, UINT64_MAX);
        vkResetFences(device_, 1, &fence_);
        vkResetCommandBuffer(cmd_buffer_, 0);

        VkCommandBufferBeginInfo begin_info{};
        begin_info.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
        begin_info.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vkBeginCommandBuffer(cmd_buffer_, &begin_info);

        VkImageMemoryBarrier barrier{};
        barrier.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
        barrier.oldLayout = src_layout;
        barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        barrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.image = src_image;
        barrier.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        barrier.srcAccessMask = 0;
        barrier.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;

        vkCmdPipelineBarrier(cmd_buffer_, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                             VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &barrier);

        VkImageCreateInfo linear_img_info{};
        linear_img_info.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
        linear_img_info.imageType = VK_IMAGE_TYPE_2D;
        linear_img_info.format = VK_FORMAT_R8G8B8A8_UNORM;
        linear_img_info.extent = {width, height, 1};
        linear_img_info.mipLevels = 1;
        linear_img_info.arrayLayers = 1;
        linear_img_info.samples = VK_SAMPLE_COUNT_1_BIT;
        linear_img_info.tiling = VK_IMAGE_TILING_LINEAR;
        linear_img_info.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        linear_img_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        linear_img_info.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;

        VkImage linear_image;
        if (vkCreateImage(device_, &linear_img_info, nullptr, &linear_image) != VK_SUCCESS) {
            vkEndCommandBuffer(cmd_buffer_);
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            vkFreeMemory(device_, staging_memory, nullptr);
            return false;
        }

        VkMemoryRequirements linear_mem_req;
        vkGetImageMemoryRequirements(device_, linear_image, &linear_mem_req);
        alloc_info.allocationSize = linear_mem_req.size;
        alloc_info.memoryTypeIndex = find_memory_type(linear_mem_req.memoryTypeBits,
                                                       VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        if (alloc_info.memoryTypeIndex == UINT32_MAX) {
            vkDestroyImage(device_, linear_image, nullptr);
            vkEndCommandBuffer(cmd_buffer_);
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            vkFreeMemory(device_, staging_memory, nullptr);
            return false;
        }

        VkDeviceMemory linear_memory;
        if (vkAllocateMemory(device_, &alloc_info, nullptr, &linear_memory) != VK_SUCCESS) {
            vkDestroyImage(device_, linear_image, nullptr);
            vkEndCommandBuffer(cmd_buffer_);
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            vkFreeMemory(device_, staging_memory, nullptr);
            return false;
        }

        if (vkBindImageMemory(device_, linear_image, linear_memory, 0) != VK_SUCCESS) {
            vkFreeMemory(device_, linear_memory, nullptr);
            vkDestroyImage(device_, linear_image, nullptr);
            vkEndCommandBuffer(cmd_buffer_);
            vkDestroyBuffer(device_, staging_buffer, nullptr);
            vkFreeMemory(device_, staging_memory, nullptr);
            return false;
        }

        barrier.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        barrier.image = linear_image;
        barrier.srcAccessMask = 0;
        barrier.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd_buffer_, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                             VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &barrier);

        VkImageBlit blit{};
        blit.srcSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        blit.srcOffsets[0] = {0, 0, 0};
        blit.srcOffsets[1] = {static_cast<int32_t>(width), static_cast<int32_t>(height), 1};
        blit.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        blit.dstOffsets[0] = {0, 0, 0};
        blit.dstOffsets[1] = {static_cast<int32_t>(width), static_cast<int32_t>(height), 1};

        vkCmdBlitImage(cmd_buffer_, src_image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                       linear_image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                       1, &blit, VK_FILTER_NEAREST);

        barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        barrier.image = linear_image;
        barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cmd_buffer_, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &barrier);

        VkBufferImageCopy copy_region{};
        copy_region.bufferOffset = 0;
        copy_region.bufferRowLength = 0;
        copy_region.bufferImageHeight = 0;
        copy_region.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        copy_region.imageOffset = {0, 0, 0};
        copy_region.imageExtent = {width, height, 1};

        vkCmdCopyImageToBuffer(cmd_buffer_, linear_image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                               staging_buffer, 1, &copy_region);

        barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        barrier.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        barrier.image = linear_image;
        barrier.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        barrier.dstAccessMask = 0;
        vkCmdPipelineBarrier(cmd_buffer_, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 0, nullptr, 1, &barrier);

        vkEndCommandBuffer(cmd_buffer_);

        VkSubmitInfo submit{};
        submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &cmd_buffer_;
        vkQueueSubmit(queue_, 1, &submit, fence_);

        vkWaitForFences(device_, 1, &fence_, VK_TRUE, UINT64_MAX);

        void* mapped;
        vkMapMemory(device_, staging_memory, 0, buffer_size, 0, &mapped);
        out_rgba.resize(buffer_size);
        memcpy(out_rgba.data(), mapped, buffer_size);
        vkUnmapMemory(device_, staging_memory);

        vkDestroyImage(device_, linear_image, nullptr);
        vkFreeMemory(device_, linear_memory, nullptr);
        vkDestroyBuffer(device_, staging_buffer, nullptr);
        vkFreeMemory(device_, staging_memory, nullptr);

        return true;
    }

    void cleanup() {
        if (device_) {
            vkDeviceWaitIdle(device_);
            if (fence_) vkDestroyFence(device_, fence_, nullptr);
            if (cmd_pool_) vkDestroyCommandPool(device_, cmd_pool_, nullptr);
            vkDestroyDevice(device_, nullptr);
            device_ = VK_NULL_HANDLE;
        }
        if (instance_) {
            vkDestroyInstance(instance_, nullptr);
            instance_ = VK_NULL_HANDLE;
        }
    }

private:
    uint32_t find_memory_type(uint32_t type_bits, VkMemoryPropertyFlags properties) {
        VkPhysicalDeviceMemoryProperties mem_props;
        vkGetPhysicalDeviceMemoryProperties(physical_device_, &mem_props);
        for (uint32_t i = 0; i < mem_props.memoryTypeCount; ++i) {
            if ((type_bits & (1 << i)) && (mem_props.memoryTypes[i].propertyFlags & properties) == properties) {
                return i;
            }
        }
        return UINT32_MAX;
    }

    VkInstance instance_ = VK_NULL_HANDLE;
    VkPhysicalDevice physical_device_ = VK_NULL_HANDLE;
    VkDevice device_ = VK_NULL_HANDLE;
    VkQueue queue_ = VK_NULL_HANDLE;
    uint32_t queue_family_ = UINT32_MAX;
    VkCommandPool cmd_pool_ = VK_NULL_HANDLE;
    VkCommandBuffer cmd_buffer_ = VK_NULL_HANDLE;
    VkFence fence_ = VK_NULL_HANDLE;
};

} // namespace


namespace camtrackvr {

class VirtualDisplay final : public vr::ITrackedDeviceServerDriver,
                             public vr::IVRVirtualDisplay {
public:
    const char* GetSerial() const override { return "CamTrackVR_VirtualDisplay"; }

    vr::EVRInitError Activate(vr::TrackedDeviceIndex_t object_id) override {
        object_id_ = object_id;
        auto* props = vr::VRProperties();
        auto container = props->TrackedDeviceToPropertyContainer(object_id_);
        props->SetStringProperty(container, vr::Prop_TrackingSystemName_String, "CamTrackVR");
        props->SetStringProperty(container, vr::Prop_ModelNumber_String,
                                 "CamTrackVR Virtual Display (Wireless Stereo)");
        props->SetStringProperty(container, vr::Prop_SerialNumber_String, GetSerial());
        props->SetFloatProperty(container, vr::Prop_SecondsFromVsyncToPhotons_Float, 0.04f);

        if (!vulkan_.init()) {
            log("Failed to initialize Vulkan context for frame capture");
            return vr::VRInitError_Driver_Failed;
        }

        if (!encoder_.init()) {
            log("Failed to initialize FFmpeg encoder");
            return vr::VRInitError_Driver_Failed;
        }

        rtp_streamer_ = std::make_unique<RTPStreamer>("127.0.0.1", kVideoPort);

        active_.store(true, std::memory_order_release);
        log("VirtualDisplay activated; ready for compositor frames");
        return vr::VRInitError_None;
    }

    void Deactivate() override {
        active_.store(false, std::memory_order_release);
        rtp_streamer_.reset();
        encoder_.close();
        vulkan_.cleanup();
        object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    }

    void EnterStandby() override {}
    void DebugRequest(const char*, char* response, uint32_t size) override {
        if (size > 0) response[0] = '\0';
    }

    void* GetComponent(const char* name) override {
        if (name && std::strcmp(name, vr::IVRVirtualDisplay_Version) == 0)
            return static_cast<vr::IVRVirtualDisplay*>(this);
        return nullptr;
    }

    vr::DriverPose_t GetPose() override {
        vr::DriverPose_t pose{};
        pose.qWorldFromDriverRotation = {1.0, 0.0, 0.0, 0.0};
        pose.qDriverFromHeadRotation = {1.0, 0.0, 0.0, 0.0};
        pose.qRotation = {1.0, 0.0, 0.0, 0.0};
        pose.poseIsValid = false;
        pose.deviceIsConnected = active_.load(std::memory_order_acquire);
        pose.result = vr::TrackingResult_Uninitialized;
        return pose;
    }

    void Present(const vr::PresentInfo_t* info, uint32_t size) override {
        if (!info || size < sizeof(vr::PresentInfo_t)) return;
        if (!active_.load(std::memory_order_acquire)) return;

        uint64_t frame_id = frame_count_.fetch_add(1, std::memory_order_relaxed) + 1;
        last_frame_id_.store(info->nFrameId, std::memory_order_relaxed);
        last_present_ns_.store(now_ns(), std::memory_order_relaxed);

        if (frame_id == 1 || frame_id % 60 == 0) {
            char msg[256];
            std::snprintf(msg, sizeof(msg),
                "VirtualDisplay Present #%llu frame_id=%llu resource=0x%llx vsync=%d",
                static_cast<unsigned long long>(frame_id),
                static_cast<unsigned long long>(info->nFrameId),
                static_cast<unsigned long long>(info->backbufferTextureHandle),
                static_cast<int>(info->vsync));
            log(msg);
        }

        capture_and_encode(info, frame_id);
    }

    void WaitForPresent() override {}

    bool GetTimeSinceLastVsync(float* seconds, uint64_t* frame_counter) override {
        if (!seconds || !frame_counter || frame_count_.load(std::memory_order_relaxed) == 0) {
            return false;
        }
        uint64_t then = last_present_ns_.load(std::memory_order_relaxed);
        uint64_t now = now_ns();
        *seconds = now >= then ? static_cast<float>(now - then) / 1'000'000'000.0f : 0.0f;
        *frame_counter = last_frame_id_.load(std::memory_order_relaxed);
        return true;
    }

private:
    void log(const char* message) {
        if (auto* log = vr::VRDriverLog()) log->Log(message);
    }

    static uint64_t now_ns() {
        return static_cast<uint64_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::steady_clock::now().time_since_epoch()).count());
    }

    void capture_and_encode(const vr::PresentInfo_t* info, uint64_t frame_id) {
        uint64_t handle = info->backbufferTextureHandle;
        if (handle == 0) return;

        VkImage imported_image = VK_NULL_HANDLE;
        VkDeviceMemory imported_memory = VK_NULL_HANDLE;
        VkImageLayout current_layout = VK_IMAGE_LAYOUT_UNDEFINED;
        uint32_t width = 0, height = 0;

        if (!vulkan_.import_backbuffer(handle, imported_image, imported_memory,
                                        current_layout, width, height)) {
            static bool logged_once = false;
            if (!logged_once) {
                log("Failed to import backbuffer handle; frame capture disabled");
                logged_once = true;
            }
            return;
        }

        std::vector<uint8_t> rgba_data;
        if (!vulkan_.blit_to_staging(imported_image, current_layout, width, height, rgba_data)) {
            log("Failed to blit backbuffer to staging");
            vkDestroyImage(vulkan_.device(), imported_image, nullptr);
            vkFreeMemory(vulkan_.device(), imported_memory, nullptr);
            return;
        }

        vkDestroyImage(vulkan_.device(), imported_image, nullptr);
        vkFreeMemory(vulkan_.device(), imported_memory, nullptr);

        if (width != kTargetWidth || height != kTargetHeight) {
            static bool logged_once = false;
            if (!logged_once) {
                char msg[128];
                std::snprintf(msg, sizeof(msg), "Unexpected frame size: %ux%u (expected %ux%u)",
                              width, height, kTargetWidth, kTargetHeight);
                log(msg);
                logged_once = true;
            }
        }

        uint64_t timestamp_us = now_ns() / 1000;
        std::vector<uint8_t> encoded_data;
        if (!encoder_.encode_rgba(rgba_data.data(), width * 4, timestamp_us, encoded_data)) {
            return;
        }

        if (rtp_streamer_) {
            rtp_streamer_->queue_frame(encoded_data, timestamp_us, static_cast<uint32_t>(frame_id));
        }
    }

    std::atomic<bool> active_{false};
    vr::TrackedDeviceIndex_t object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    std::atomic<uint64_t> frame_count_{0};
    std::atomic<uint64_t> last_frame_id_{0};
    std::atomic<uint64_t> last_present_ns_{0};

    VulkanContext vulkan_;
    FFmpegEncoder encoder_;
    std::unique_ptr<RTPStreamer> rtp_streamer_;
};

} // namespace camtrackvr