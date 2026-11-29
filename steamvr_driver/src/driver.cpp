#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <cerrno>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include <openvr_driver.h>

#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <string>

namespace {

#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
// Forward declare in global namespace
namespace camtrackvr {
class VirtualDisplay;
}
using camtrackvr::VirtualDisplay;
#endif

constexpr uint16_t kInputPort = 9002;
constexpr uint16_t kHeadPosePort = 9003;
constexpr auto kInputTimeout = std::chrono::milliseconds(300);
constexpr auto kHeadPoseTimeout = std::chrono::milliseconds(300);

#ifdef _WIN32
using NativeSocket = SOCKET;
constexpr NativeSocket kInvalidSocket = INVALID_SOCKET;
void close_socket(NativeSocket socket) { closesocket(socket); }
bool socket_would_block() { return WSAGetLastError() == WSAEWOULDBLOCK; }
bool set_nonblocking(NativeSocket socket)
{
    u_long enabled = 1;
    return ioctlsocket(socket, FIONBIO, &enabled) == 0;
}
#else
using NativeSocket = int;
constexpr NativeSocket kInvalidSocket = -1;
void close_socket(NativeSocket socket) { ::close(socket); }
bool socket_would_block() { return errno == EAGAIN || errno == EWOULDBLOCK; }
bool set_nonblocking(NativeSocket socket)
{
    const int flags = fcntl(socket, F_GETFL, 0);
    return flags >= 0 && fcntl(socket, F_SETFL, flags | O_NONBLOCK) == 0;
}
#endif

bool socket_failed(NativeSocket socket) { return socket == kInvalidSocket; }

uint32_t read_be32(const uint8_t* bytes)
{
    return (static_cast<uint32_t>(bytes[0]) << 24) |
           (static_cast<uint32_t>(bytes[1]) << 16) |
           (static_cast<uint32_t>(bytes[2]) << 8) |
           static_cast<uint32_t>(bytes[3]);
}

uint64_t read_be64(const uint8_t* bytes)
{
    return (static_cast<uint64_t>(read_be32(bytes)) << 32) | read_be32(bytes + 4);
}

float read_be_float(const uint8_t* bytes)
{
    const uint32_t bits = read_be32(bytes);
    float value = 0.0f;
    static_assert(sizeof(value) == sizeof(bits), "float wire format requires 32-bit float");
    std::memcpy(&value, &bits, sizeof(value));
    return value;
}

constexpr uint8_t kConnected = 1u << 0;
constexpr uint8_t kPointerTrigger = 1u << 1;
constexpr uint8_t kPointerGrip = 1u << 2;

enum ButtonBit : uint32_t {
    Cross = 0,
    Circle = 1,
    Square = 2,
    Triangle = 3,
    Share = 4,
    Options = 5,
    L3 = 6,
    R3 = 7,
    L1 = 8,
    R1 = 9,
    DpadUp = 10,
    DpadDown = 11,
    DpadLeft = 12,
    DpadRight = 13,
    Guide = 14,
};

#pragma pack(push, 1)
struct InputPacket {
    char magic[4];
    uint32_t sequence;
    uint8_t mode;
    uint8_t flags;
    float values[12];
    uint32_t buttons;
};
#pragma pack(pop)
static_assert(sizeof(InputPacket) == 62, "Python/native packet layout mismatch");

struct InputState {
    InputPacket packet{};
    std::chrono::steady_clock::time_point received{};
    bool has_packet = false;
    bool has_sequence = false;
};

bool finite_packet(const InputPacket& packet)
{
    if (std::memcmp(packet.magic, "CTV1", 4) != 0 || packet.mode > 2 ||
        (packet.flags & ~uint8_t{0x07}) != 0 || (packet.buttons & ~uint32_t{0x7FFF}) != 0) {
        return false;
    }
    for (float value : packet.values) {
        if (!std::isfinite(value)) {
            return false;
        }
    }
    for (int i = 0; i < 8; ++i) {
        if (packet.values[i] < -1.0f || packet.values[i] > 1.0f) return false;
    }
    for (int i = 8; i < 10; ++i) {
        if (packet.values[i] < 0.0f || packet.values[i] > 1.0f) return false;
    }
    for (int i = 10; i < 12; ++i) {
        if (packet.values[i] < -1.25f || packet.values[i] > 1.25f) return false;
    }
    return true;
}

float clamp_axis(float value)
{
    return std::fmax(-1.0f, std::fmin(1.0f, value));
}

float clamp_trigger(float value)
{
    return std::fmax(0.0f, std::fmin(1.0f, value));
}

vr::HmdQuaternion_t quaternion_yaw_pitch(double yaw, double pitch)
{
    const double cy = std::cos(yaw * 0.5);
    const double sy = std::sin(yaw * 0.5);
    const double cp = std::cos(pitch * 0.5);
    const double sp = std::sin(pitch * 0.5);
    return {cy * cp, cy * sp, sy * cp, -sy * sp};
}

vr::HmdQuaternion_t multiply(const vr::HmdQuaternion_t& a, const vr::HmdQuaternion_t& b)
{
    return {
        a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z,
        a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
        a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
        a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w,
    };
}

vr::HmdVector3_t rotate(const vr::HmdQuaternion_t& q, const vr::HmdVector3_t& v)
{
    const vr::HmdQuaternion_t p{0.0, v.v[0], v.v[1], v.v[2]};
    const vr::HmdQuaternion_t inverse{q.w, -q.x, -q.y, -q.z};
    const auto rotated = multiply(multiply(q, p), inverse);
    return {{static_cast<float>(rotated.x), static_cast<float>(rotated.y),
             static_cast<float>(rotated.z)}};
}

vr::HmdQuaternion_t quaternion_from_matrix(const vr::HmdMatrix34_t& matrix)
{
    const double m00 = matrix.m[0][0], m01 = matrix.m[0][1], m02 = matrix.m[0][2];
    const double m10 = matrix.m[1][0], m11 = matrix.m[1][1], m12 = matrix.m[1][2];
    const double m20 = matrix.m[2][0], m21 = matrix.m[2][1], m22 = matrix.m[2][2];
    const double trace = m00 + m11 + m22;
    vr::HmdQuaternion_t q{};
    if (trace > 0.0) {
        const double s = std::sqrt(trace + 1.0) * 2.0;
        q.w = 0.25 * s;
        q.x = (m21 - m12) / s;
        q.y = (m02 - m20) / s;
        q.z = (m10 - m01) / s;
    } else if (m00 > m11 && m00 > m22) {
        const double s = std::sqrt(1.0 + m00 - m11 - m22) * 2.0;
        q.w = (m21 - m12) / s;
        q.x = 0.25 * s;
        q.y = (m01 + m10) / s;
        q.z = (m02 + m20) / s;
    } else if (m11 > m22) {
        const double s = std::sqrt(1.0 + m11 - m00 - m22) * 2.0;
        q.w = (m02 - m20) / s;
        q.x = (m01 + m10) / s;
        q.y = 0.25 * s;
        q.z = (m12 + m21) / s;
    } else {
        const double s = std::sqrt(1.0 + m22 - m00 - m11) * 2.0;
        q.w = (m10 - m01) / s;
        q.x = (m02 + m20) / s;
        q.y = (m12 + m21) / s;
        q.z = 0.25 * s;
    }
    return q;
}

struct HeadPoseState {
    vr::HmdQuaternion_t rotation{1.0, 0.0, 0.0, 0.0};
    std::chrono::steady_clock::time_point received{};
    uint32_t sequence = 0;
    uint64_t sender_timestamp_ns = 0;
    bool connected = false;
    bool has_sequence = false;
};

bool decode_head_pose(const uint8_t* bytes, size_t size, HeadPoseState& state)
{
    constexpr size_t kPacketSize = 34;
    if (size != kPacketSize || std::memcmp(bytes, "CTHP", 4) != 0 ||
        bytes[4] != 1 || (bytes[5] & ~uint8_t{1}) != 0) {
        return false;
    }
    const uint32_t sequence = read_be32(bytes + 6);
    const uint64_t sender_timestamp_ns = read_be64(bytes + 10);
    const float w = read_be_float(bytes + 18);
    const float x = read_be_float(bytes + 22);
    const float y = read_be_float(bytes + 26);
    const float z = read_be_float(bytes + 30);
    if (!std::isfinite(w) || !std::isfinite(x) || !std::isfinite(y) || !std::isfinite(z)) {
        return false;
    }
    const double norm = std::sqrt(static_cast<double>(w) * w + static_cast<double>(x) * x +
                                  static_cast<double>(y) * y + static_cast<double>(z) * z);
    if (!std::isfinite(norm) || std::abs(norm - 1.0) > 0.02) return false;
    if (state.has_sequence) {
        const uint32_t delta = sequence - state.sequence;
        if (delta == 0 || delta >= 0x80000000u) return false;
    }

    state.rotation = {w / norm, x / norm, y / norm, z / norm};
    state.sequence = sequence;
    state.sender_timestamp_ns = sender_timestamp_ns;
    state.received = std::chrono::steady_clock::now();
    state.connected = (bytes[5] & 1u) != 0;
    state.has_sequence = true;
    return true;
}

class VirtualHmd final : public vr::ITrackedDeviceServerDriver,
                         public vr::IVRDisplayComponent {
public:
    const char* serial() const { return "CamTrackVR_Phone_HMD"; }

    vr::EVRInitError Activate(vr::TrackedDeviceIndex_t object_id) override
    {
        object_id_ = object_id;
        property_container_ = vr::VRProperties()->TrackedDeviceToPropertyContainer(object_id_);
        auto* properties = vr::VRProperties();
        properties->SetStringProperty(property_container_, vr::Prop_TrackingSystemName_String,
                                       "CamTrackVR");
        properties->SetStringProperty(property_container_, vr::Prop_ModelNumber_String,
                                       "CamTrackVR Phone HMD (3DOF prototype)");
        properties->SetStringProperty(property_container_, vr::Prop_ManufacturerName_String,
                                       "CamTrackVR");
        properties->SetStringProperty(property_container_, vr::Prop_SerialNumber_String,
                                       serial());
        properties->SetBoolProperty(property_container_, vr::Prop_IsOnDesktop_Bool, false);
        properties->SetBoolProperty(property_container_, vr::Prop_ReportsTimeSinceVSync_Bool, false);
        properties->SetFloatProperty(property_container_, vr::Prop_DisplayFrequency_Float, 60.0f);
        properties->SetFloatProperty(property_container_, vr::Prop_UserIpdMeters_Float, 0.064f);
        properties->SetFloatProperty(property_container_, vr::Prop_SecondsFromVsyncToPhotons_Float,
                                     0.04f);
        pose_.qWorldFromDriverRotation = {1.0, 0.0, 0.0, 0.0};
        pose_.qDriverFromHeadRotation = {1.0, 0.0, 0.0, 0.0};
        pose_.qRotation = {1.0, 0.0, 0.0, 0.0};
        pose_.vecPosition[0] = 0.0;
        pose_.vecPosition[1] = 1.65;
        pose_.vecPosition[2] = 0.0;
        pose_.poseIsValid = false;
        pose_.deviceIsConnected = false;
        pose_.result = vr::TrackingResult_Uninitialized;
        active_ = true;
        return vr::VRInitError_None;
    }

    void Deactivate() override
    {
        active_ = false;
        object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    }
    void EnterStandby() override {}
    void* GetComponent(const char* name) override
    {
        return name && std::strcmp(name, vr::IVRDisplayComponent_Version) == 0
            ? static_cast<vr::IVRDisplayComponent*>(this) : nullptr;
    }
    void DebugRequest(const char*, char* response, uint32_t size) override
    {
        if (size > 0) response[0] = '\0';
    }
    vr::DriverPose_t GetPose() override { return pose_; }

    void update(const HeadPoseState& state)
    {
        if (!active_) return;
        const bool fresh = state.has_sequence && state.connected &&
            std::chrono::steady_clock::now() - state.received < kHeadPoseTimeout;
        pose_.deviceIsConnected = fresh;
        pose_.poseIsValid = fresh;
        pose_.result = fresh ? vr::TrackingResult_Running_OK : vr::TrackingResult_Uninitialized;
        pose_.shouldApplyHeadModel = true;
        if (fresh) {
            pose_.qRotation = state.rotation;
            const uint32_t delta = state.sequence - last_logged_sequence_;
            if (!has_logged_sequence_ || delta >= 100) {
                char message[192]{};
                std::snprintf(message, sizeof(message),
                    "Phone HMD pose seq=%u q(wxyz)=(%.4f, %.4f, %.4f, %.4f)",
                    state.sequence, state.rotation.w, state.rotation.x,
                    state.rotation.y, state.rotation.z);
                if (auto* log = vr::VRDriverLog()) log->Log(message);
                last_logged_sequence_ = state.sequence;
                has_logged_sequence_ = true;
            }
        }
    }
    void RunFrame()
    {
        if (active_ && object_id_ != vr::k_unTrackedDeviceIndexInvalid) {
            vr::VRServerDriverHost()->TrackedDevicePoseUpdated(object_id_, pose_, sizeof(pose_));
        }
    }

    // Initial test geometry only. Shinecon lens calibration and stereo return
    // are separate work; the current IVRDisplayComponent path is not a wireless
    // frame transport implementation.
    void GetWindowBounds(int32_t* x, int32_t* y, uint32_t* width, uint32_t* height) override
    {
        *x = 0; *y = 0; *width = 1920; *height = 1080;
    }
    bool IsDisplayOnDesktop() override { return false; }
    bool IsDisplayRealDisplay() override { return false; }
    void GetRecommendedRenderTargetSize(uint32_t* width, uint32_t* height) override
    {
        *width = 1920; *height = 1080;
    }
    void GetEyeOutputViewport(vr::EVREye eye, uint32_t* x, uint32_t* y,
                              uint32_t* width, uint32_t* height) override
    {
        *x = eye == vr::Eye_Left ? 0u : 960u;
        *y = 0; *width = 960; *height = 1080;
    }
    void GetProjectionRaw(vr::EVREye, float* left, float* right,
                          float* top, float* bottom) override
    {
        *left = -1.0f; *right = 1.0f; *top = -1.0f; *bottom = 1.0f;
    }
    vr::DistortionCoordinates_t ComputeDistortion(vr::EVREye, float u, float v) override
    {
        vr::DistortionCoordinates_t result{};
        result.rfRed[0] = result.rfGreen[0] = result.rfBlue[0] = u;
        result.rfRed[1] = result.rfGreen[1] = result.rfBlue[1] = v;
        return result;
    }
    bool ComputeInverseDistortion(vr::HmdVector2_t* result, vr::EVREye,
                                  uint32_t, float u, float v) override
    {
        if (!result) return false;
        result->v[0] = u; result->v[1] = v;
        return true;
    }

private:
    bool active_ = false;
    vr::TrackedDeviceIndex_t object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    vr::PropertyContainerHandle_t property_container_ = vr::k_ulInvalidPropertyContainer;
    vr::DriverPose_t pose_{};
    uint32_t last_logged_sequence_ = 0;
    bool has_logged_sequence_ = false;
};

// Opt-in runtime probe for SteamVR's final-composited-frame callback. It only
// records callback metadata; it deliberately does not claim to read or stream
// the shared GPU resource. Linux resource access is a separate validation step.
class VirtualDisplayProbe final : public vr::ITrackedDeviceServerDriver,
                                 public vr::IVRVirtualDisplay {
public:
    const char* serial() const { return "CamTrackVR_Virtual_Display_Probe"; }

    vr::EVRInitError Activate(vr::TrackedDeviceIndex_t object_id) override
    {
        object_id_ = object_id;
        const auto container = vr::VRProperties()->TrackedDeviceToPropertyContainer(object_id_);
        auto* properties = vr::VRProperties();
        properties->SetStringProperty(container, vr::Prop_TrackingSystemName_String, "CamTrackVR");
        properties->SetStringProperty(container, vr::Prop_ModelNumber_String,
                                       "CamTrackVR IVRVirtualDisplay Probe");
        properties->SetStringProperty(container, vr::Prop_SerialNumber_String, serial());
        properties->SetFloatProperty(container, vr::Prop_SecondsFromVsyncToPhotons_Float, 0.04f);
        active_.store(true, std::memory_order_release);
        log("Virtual display probe activated; waiting for compositor frames");
        return vr::VRInitError_None;
    }

    void Deactivate() override
    {
        active_.store(false, std::memory_order_release);
        object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    }
    void EnterStandby() override {}
    void* GetComponent(const char* name) override
    {
        return name && std::strcmp(name, vr::IVRVirtualDisplay_Version) == 0
            ? static_cast<vr::IVRVirtualDisplay*>(this) : nullptr;
    }
    void DebugRequest(const char*, char* response, uint32_t size) override
    {
        if (size > 0) response[0] = '\0';
    }
    vr::DriverPose_t GetPose() override
    {
        vr::DriverPose_t pose{};
        pose.qWorldFromDriverRotation = {1.0, 0.0, 0.0, 0.0};
        pose.qDriverFromHeadRotation = {1.0, 0.0, 0.0, 0.0};
        pose.qRotation = {1.0, 0.0, 0.0, 0.0};
        pose.poseIsValid = false;
        pose.deviceIsConnected = active_.load(std::memory_order_acquire);
        pose.result = vr::TrackingResult_Uninitialized;
        return pose;
    }

    void Present(const vr::PresentInfo_t* info, uint32_t size) override
    {
        if (!info || size < sizeof(vr::PresentInfo_t)) return;
        const uint64_t frame_number = frame_count_.fetch_add(1, std::memory_order_relaxed) + 1;
        last_frame_id_.store(info->nFrameId, std::memory_order_relaxed);
        last_present_ns_.store(now_ns(), std::memory_order_relaxed);
        if (frame_number == 1 || frame_number % 120 == 0) {
            char message[224]{};
            std::snprintf(message, sizeof(message),
                "Virtual display probe Present #%llu frame_id=%llu resource=0x%llx vsync=%d",
                static_cast<unsigned long long>(frame_number),
                static_cast<unsigned long long>(info->nFrameId),
                static_cast<unsigned long long>(info->backbufferTextureHandle),
                static_cast<int>(info->vsync));
            log(message);
        }
    }

    void WaitForPresent() override {}

    bool GetTimeSinceLastVsync(float* seconds, uint64_t* frame_counter) override
    {
        if (!seconds || !frame_counter || frame_count_.load(std::memory_order_relaxed) == 0) {
            return false;
        }
        const uint64_t then = last_present_ns_.load(std::memory_order_relaxed);
        const uint64_t now = now_ns();
        *seconds = now >= then ? static_cast<float>(now - then) / 1'000'000'000.0f : 0.0f;
        *frame_counter = last_frame_id_.load(std::memory_order_relaxed);
        return true;
    }

private:
    static uint64_t now_ns()
    {
        return static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::steady_clock::now().time_since_epoch()).count());
    }

    static void log(const char* message)
    {
        if (auto* driver_log = vr::VRDriverLog()) driver_log->Log(message);
    }

    std::atomic<bool> active_{false};
    std::atomic<uint64_t> frame_count_{0};
    std::atomic<uint64_t> last_frame_id_{0};
    std::atomic<uint64_t> last_present_ns_{0};
    vr::TrackedDeviceIndex_t object_id_ = vr::k_unTrackedDeviceIndexInvalid;
};

class VirtualController final : public vr::ITrackedDeviceServerDriver {
public:
    explicit VirtualController(bool left) : left_(left)
    {
        serial_ = left_ ? "CamTrackVR_Controller_Left" : "CamTrackVR_Controller_Right";
        pose_.poseIsValid = false;
        pose_.result = vr::TrackingResult_Uninitialized;
        pose_.deviceIsConnected = true;
        pose_.qWorldFromDriverRotation = {1, 0, 0, 0};
        pose_.qDriverFromHeadRotation = {1, 0, 0, 0};
        pose_.qRotation = {1, 0, 0, 0};
        pose_.vecPosition[0] = left_ ? -0.22 : 0.22;
        pose_.vecPosition[1] = 1.20;
        pose_.vecPosition[2] = -0.35;
    }

    const std::string& serial() const { return serial_; }

    vr::EVRInitError Activate(vr::TrackedDeviceIndex_t object_id) override
    {
        object_id_ = object_id;
        property_container_ = vr::VRProperties()->TrackedDeviceToPropertyContainer(object_id_);
        auto* properties = vr::VRProperties();
        properties->SetStringProperty(property_container_, vr::Prop_TrackingSystemName_String,
                                       "CamTrackVR");
        properties->SetStringProperty(property_container_, vr::Prop_ModelNumber_String,
                                       "CamTrackVR Virtual Controller");
        properties->SetStringProperty(property_container_, vr::Prop_ManufacturerName_String,
                                       "CamTrackVR");
        properties->SetStringProperty(property_container_, vr::Prop_ControllerType_String,
                                       "camtrackvr_controller");
        properties->SetStringProperty(property_container_, vr::Prop_SerialNumber_String,
                                       serial_.c_str());
        properties->SetInt32Property(property_container_, vr::Prop_ControllerRoleHint_Int32,
                                     left_ ? vr::TrackedControllerRole_LeftHand
                                           : vr::TrackedControllerRole_RightHand);
        properties->SetStringProperty(property_container_, vr::Prop_InputProfilePath_String,
            "{camtrackvr}/input/camtrackvr_controller_profile.json");
        properties->SetStringProperty(property_container_, vr::Prop_RenderModelName_String,
                                       "vr_controller_vive_1_5");
        properties->SetBoolProperty(property_container_, vr::Prop_NeverTracked_Bool, false);

        auto* input = vr::VRDriverInput();
        if (!input ||
            input->CreateScalarComponent(property_container_, "/input/thumbstick/x", &thumb_x_,
                vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided) != vr::VRInputError_None ||
            input->CreateScalarComponent(property_container_, "/input/thumbstick/y", &thumb_y_,
                vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided) != vr::VRInputError_None ||
            input->CreateScalarComponent(property_container_, "/input/trackpad/x", &pad_x_,
                vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided) != vr::VRInputError_None ||
            input->CreateScalarComponent(property_container_, "/input/trackpad/y", &pad_y_,
                vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedTwoSided) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/trackpad/touch", &pad_touch_) != vr::VRInputError_None ||
            input->CreateScalarComponent(property_container_, "/input/trigger/value", &trigger_,
                vr::VRScalarType_Absolute, vr::VRScalarUnits_NormalizedOneSided) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/trigger/click", &trigger_click_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/grip/click", &grip_click_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/application_menu/click", &menu_click_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/system/click", &system_click_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/trackpad/click", &trackpad_click_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/a/click", &face_a_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/b/click", &face_b_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/x/click", &face_x_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/y/click", &face_y_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/dpad_up/click", &dpad_up_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/dpad_down/click", &dpad_down_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/dpad_left/click", &dpad_left_) != vr::VRInputError_None ||
            input->CreateBooleanComponent(property_container_, "/input/dpad_right/click", &dpad_right_) != vr::VRInputError_None) {
            return vr::VRInitError_Driver_Failed;
        }
        active_ = true;
        return vr::VRInitError_None;
    }

    void Deactivate() override
    {
        active_ = false;
        object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    }
    void EnterStandby() override {}
    void* GetComponent(const char*) override { return nullptr; }
    void DebugRequest(const char*, char* response, uint32_t size) override
    {
        if (size > 0) response[0] = '\0';
    }

    vr::DriverPose_t GetPose() override { return pose_; }

    void update(const InputState& state)
    {
        if (!active_) return;
        const auto now = std::chrono::steady_clock::now();
        const bool fresh = state.has_packet && now - state.received < kInputTimeout;
        InputPacket packet{};
        if (fresh) packet = state.packet;
        const bool connected = fresh && (packet.flags & kConnected) != 0;

        const int offset = left_ ? 0 : 2;
        const int hud_offset = left_ ? 4 : 6;
        const bool interaction = connected && (packet.mode == 0 || packet.mode == 2);
        const bool hud = connected && (packet.mode == 1 || packet.mode == 2);
        float interaction_x = interaction ? clamp_axis(packet.values[offset]) : 0.0f;
        float interaction_y = interaction ? clamp_axis(packet.values[offset + 1]) : 0.0f;
        float hud_x = hud ? clamp_axis(packet.values[hud_offset]) : 0.0f;
        float hud_y = hud ? clamp_axis(packet.values[hud_offset + 1]) : 0.0f;
        const float trigger_value = connected
            ? clamp_trigger(packet.values[left_ ? 8 : 9]) : 0.0f;
        const uint32_t buttons = connected ? packet.buttons : 0;

        vr::VRDriverInput()->UpdateScalarComponent(thumb_x_, interaction_x, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(thumb_y_, interaction_y, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(pad_x_, hud_x, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(pad_y_, hud_y, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(
            pad_touch_, std::hypot(hud_x, hud_y) > 0.05f, 0.0);
        vr::VRDriverInput()->UpdateScalarComponent(trigger_, trigger_value, 0.0);

        bool trigger_click = trigger_value >= 0.55f;
        bool grip = false, menu = false, system = false, trackpad = false;
        bool face_a = false, face_b = false, face_x = false, face_y = false;
        if (left_) {
            grip = (buttons & (1u << L1)) != 0;
            menu = (buttons & (1u << Share)) != 0;
            system = false;
            trackpad = (buttons & (1u << L3)) != 0;
        } else {
            trigger_click = trigger_click || ((packet.flags & kPointerTrigger) != 0);
            grip = ((buttons & (1u << R1)) != 0) ||
                   ((packet.flags & kPointerGrip) != 0);
            menu = (buttons & (1u << Options)) != 0;
            system = (buttons & (1u << Guide)) != 0;
            trackpad = (buttons & (1u << R3)) != 0;
            face_a = (buttons & (1u << Cross)) != 0;
            face_b = (buttons & (1u << Circle)) != 0;
            face_x = (buttons & (1u << Square)) != 0;
            face_y = (buttons & (1u << Triangle)) != 0;
        }
        vr::VRDriverInput()->UpdateBooleanComponent(trigger_click_, trigger_click, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(grip_click_, grip, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(menu_click_, menu, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(system_click_, system, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(trackpad_click_, trackpad, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(face_a_, face_a, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(face_b_, face_b, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(face_x_, face_x, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(face_y_, face_y, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(dpad_up_, !left_ && (buttons & (1u << DpadUp)) != 0, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(dpad_down_, !left_ && (buttons & (1u << DpadDown)) != 0, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(dpad_left_, !left_ && (buttons & (1u << DpadLeft)) != 0, 0.0);
        vr::VRDriverInput()->UpdateBooleanComponent(dpad_right_, !left_ && (buttons & (1u << DpadRight)) != 0, 0.0);

        pose_.deviceIsConnected = true;
        vr::TrackedDevicePose_t head_pose{};
        vr::VRServerDriverHost()->GetRawTrackedDevicePoses(0.0f, &head_pose, 1);
        pose_.poseIsValid = connected && head_pose.bPoseIsValid;
        pose_.result = pose_.poseIsValid ? vr::TrackingResult_Running_OK
                                         : vr::TrackingResult_Uninitialized;
        if (!left_ && connected && packet.mode == 2) {
            pointer_yaw_ = std::remainder(
                pointer_yaw_ + static_cast<double>(packet.values[10]), 6.283185307179586);
            pointer_pitch_ = std::fmax(-1.25, std::fmin(1.25,
                pointer_pitch_ + static_cast<double>(packet.values[11])));
        }
        if (head_pose.bPoseIsValid) {
            const auto head_position = vr::HmdVector3_t{{
                head_pose.mDeviceToAbsoluteTracking.m[0][3],
                head_pose.mDeviceToAbsoluteTracking.m[1][3],
                head_pose.mDeviceToAbsoluteTracking.m[2][3],
            }};
            const auto head_rotation = quaternion_from_matrix(head_pose.mDeviceToAbsoluteTracking);
            const vr::HmdVector3_t local_offset{{
                static_cast<float>(left_ ? -0.22 : 0.22), -0.15f, -0.35f}};
            const auto world_offset = rotate(head_rotation, local_offset);
            for (int axis = 0; axis < 3; ++axis) {
                pose_.vecPosition[axis] = head_position.v[axis] + world_offset.v[axis];
            }
            const auto pointer_rotation = left_ ? vr::HmdQuaternion_t{1, 0, 0, 0}
                                                : quaternion_yaw_pitch(pointer_yaw_, pointer_pitch_);
            pose_.qRotation = multiply(head_rotation, pointer_rotation);
        }
    }

    void RunFrame()
    {
        if (object_id_ != vr::k_unTrackedDeviceIndexInvalid) {
            vr::VRServerDriverHost()->TrackedDevicePoseUpdated(object_id_, pose_, sizeof(pose_));
        }
    }

private:
    bool left_;
    std::string serial_;
    bool active_ = false;
    vr::TrackedDeviceIndex_t object_id_ = vr::k_unTrackedDeviceIndexInvalid;
    vr::PropertyContainerHandle_t property_container_ = vr::k_ulInvalidPropertyContainer;
    vr::DriverPose_t pose_{};
    vr::VRInputComponentHandle_t thumb_x_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t thumb_y_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t pad_x_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t pad_y_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t pad_touch_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t trigger_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t trigger_click_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t grip_click_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t menu_click_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t system_click_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t trackpad_click_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t dpad_up_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t dpad_down_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t dpad_left_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t dpad_right_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t face_a_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t face_b_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t face_x_ = vr::k_ulInvalidInputComponentHandle;
    vr::VRInputComponentHandle_t face_y_ = vr::k_ulInvalidInputComponentHandle;
    double pointer_yaw_ = 0.0;
    double pointer_pitch_ = 0.0;
};

class ServerProvider final : public vr::IServerTrackedDeviceProvider {
public:
    vr::EVRInitError Init(vr::IVRDriverContext* context) override
    {
        VR_INIT_SERVER_DRIVER_CONTEXT(context);
#ifdef _WIN32
        WSADATA data{};
        if (WSAStartup(MAKEWORD(2, 2), &data) != 0) {
            return vr::VRInitError_Driver_Failed;
        }
#endif
        input_socket_ = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        head_pose_socket_ = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (socket_failed(input_socket_) || socket_failed(head_pose_socket_)) {
            Cleanup();
            return vr::VRInitError_Driver_Failed;
        }
        if (!bind_loopback(input_socket_, kInputPort) ||
            !bind_loopback(head_pose_socket_, kHeadPosePort) ||
            !set_nonblocking(input_socket_) || !set_nonblocking(head_pose_socket_)) {
            Cleanup();
            return vr::VRInitError_Driver_Failed;
        }

        hmd_ = std::make_unique<VirtualHmd>();
        left_ = std::make_unique<VirtualController>(true);
        right_ = std::make_unique<VirtualController>(false);
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE
        display_probe_ = std::make_unique<VirtualDisplayProbe>();
#endif
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
        virtual_display_ = std::make_unique<camtrackvr::VirtualDisplay>();
#endif
        if (!vr::VRServerDriverHost()->TrackedDeviceAdded(hmd_->serial(),
                vr::TrackedDeviceClass_HMD, hmd_.get()) ||
            !vr::VRServerDriverHost()->TrackedDeviceAdded(left_->serial().c_str(),
                vr::TrackedDeviceClass_Controller, left_.get()) ||
            !vr::VRServerDriverHost()->TrackedDeviceAdded(right_->serial().c_str(),
                vr::TrackedDeviceClass_Controller, right_.get())
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE
            || !vr::VRServerDriverHost()->TrackedDeviceAdded(display_probe_->serial(),
                vr::TrackedDeviceClass_DisplayRedirect, display_probe_.get())
#endif
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
            || !vr::VRServerDriverHost()->TrackedDeviceAdded(virtual_display_->GetSerial(),
                vr::TrackedDeviceClass_DisplayRedirect, virtual_display_.get())
#endif
            ) {
            Cleanup();
            return vr::VRInitError_Driver_Failed;
        }
        return vr::VRInitError_None;
    }

    void Cleanup() override
    {
        hmd_.reset();
        left_.reset();
        right_.reset();
        display_probe_.reset();
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
        virtual_display_.reset();
#endif
        if (!socket_failed(input_socket_)) {
            close_socket(input_socket_);
            input_socket_ = kInvalidSocket;
        }
        if (!socket_failed(head_pose_socket_)) {
            close_socket(head_pose_socket_);
            head_pose_socket_ = kInvalidSocket;
        }
#ifdef _WIN32
        if (winsock_started_) {
            WSACleanup();
            winsock_started_ = false;
        }
#endif
    }

    const char* const* GetInterfaceVersions() override { return vr::k_InterfaceVersions; }
    void RunFrame() override
    {
        receive_packets();
        receive_head_pose();
        if (hmd_) {
            hmd_->update(head_pose_);
            hmd_->RunFrame();
        }
        if (left_) {
            left_->update(input_);
            left_->RunFrame();
        }
        if (right_) {
            right_->update(input_);
            right_->RunFrame();
        }
    }
    bool ShouldBlockStandbyMode() override { return false; }
    void EnterStandby() override {}
    void LeaveStandby() override {}

private:
    static bool bind_loopback(NativeSocket socket, uint16_t port)
    {
        sockaddr_in address{};
        address.sin_family = AF_INET;
        address.sin_port = htons(port);
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        return ::bind(socket, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0;
    }

    void receive_packets()
    {
        if (socket_failed(input_socket_)) return;
        for (int attempt = 0; attempt < 8; ++attempt) {
            InputPacket packet{};
            sockaddr_in source{};
#ifdef _WIN32
            int source_size = sizeof(source);
            const int received = recvfrom(input_socket_, reinterpret_cast<char*>(&packet),
                sizeof(packet), 0, reinterpret_cast<sockaddr*>(&source), &source_size);
#else
            socklen_t source_size = sizeof(source);
            const auto received = recvfrom(input_socket_, &packet, sizeof(packet), 0,
                reinterpret_cast<sockaddr*>(&source), &source_size);
#endif
            if (received < 0) {
                if (socket_would_block()) break;
                break;
            }
            if (received != sizeof(packet) || source.sin_family != AF_INET ||
                ntohl(source.sin_addr.s_addr) != INADDR_LOOPBACK || !finite_packet(packet)) {
                continue;
            }
            const auto now = std::chrono::steady_clock::now();
            const auto since_last = now - input_.received;
            if (input_.has_sequence && since_last < kInputTimeout) {
                const uint32_t delta = packet.sequence - input_.packet.sequence;
                if (delta == 0 || delta >= 0x80000000u) continue;
            }
            input_.packet = packet;
            input_.received = now;
            input_.has_packet = true;
            input_.has_sequence = true;
        }
    }

    void receive_head_pose()
    {
        if (socket_failed(head_pose_socket_)) return;
        for (int attempt = 0; attempt < 16; ++attempt) {
            uint8_t packet[64]{};
            sockaddr_in source{};
#ifdef _WIN32
            int source_size = sizeof(source);
            const int received = recvfrom(head_pose_socket_, reinterpret_cast<char*>(packet),
                sizeof(packet), 0, reinterpret_cast<sockaddr*>(&source), &source_size);
#else
            socklen_t source_size = sizeof(source);
            const auto received = recvfrom(head_pose_socket_, packet, sizeof(packet), 0,
                reinterpret_cast<sockaddr*>(&source), &source_size);
#endif
            if (received < 0) {
                if (socket_would_block()) break;
                break;
            }
            if (source.sin_family != AF_INET ||
                ntohl(source.sin_addr.s_addr) != INADDR_LOOPBACK) continue;
            decode_head_pose(packet, static_cast<size_t>(received), head_pose_);
        }
    }

    NativeSocket input_socket_ = kInvalidSocket;
    NativeSocket head_pose_socket_ = kInvalidSocket;
#ifdef _WIN32
    bool winsock_started_ = true;
#endif
    InputState input_{};
    HeadPoseState head_pose_{};
    std::unique_ptr<VirtualHmd> hmd_;
    std::unique_ptr<VirtualController> left_;
    std::unique_ptr<VirtualController> right_;
    std::unique_ptr<VirtualDisplayProbe> display_probe_;
#ifdef CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
    std::unique_ptr<camtrackvr::VirtualDisplay> virtual_display_;
#endif
};

ServerProvider g_provider;

} // namespace

#ifdef _WIN32
#define CAMTRACKVR_EXPORT __declspec(dllexport)
#else
#define CAMTRACKVR_EXPORT __attribute__((visibility("default")))
#endif

extern "C" CAMTRACKVR_EXPORT void* HmdDriverFactory(const char* interface_name,
                                                      int* return_code)
{
    if (std::strcmp(interface_name, vr::IServerTrackedDeviceProvider_Version) == 0) {
        if (return_code) *return_code = vr::VRInitError_None;
        return &g_provider;
    }
    if (return_code) *return_code = vr::VRInitError_Init_InterfaceNotFound;
    return nullptr;
}
