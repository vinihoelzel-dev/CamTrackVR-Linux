#pragma once

#include <openvr_driver.h>

#include <cstdint>
#include <memory>

namespace camtrackvr {

// Captures the two eye textures submitted through IVRDriverDirectModeComponent,
// composes them into a 1920x900 side-by-side RGBA frame, encodes H.264 and
// sends RTP packets to the phone. GPU readback and encoding run on a worker
// thread so the SteamVR compositor thread is never blocked.
class FrameStreamer final {
public:
    FrameStreamer();
    ~FrameStreamer();

    bool Start(const char* host, uint16_t port);
    void Stop();

    // Called from CreateSwapTextureSet. Imports the three textures of one eye.
    void RegisterSwapSet(uint32_t pid, uint32_t width, uint32_t height,
                         uint32_t format,
                         const vr::SharedTextureHandle_t* handles);
    void UnregisterSwapSet(vr::SharedTextureHandle_t handle);
    void UnregisterPid(uint32_t pid);

    // Called from Present with the handles and bounds selected by SubmitLayer.
    void QueueFrame(vr::SharedTextureHandle_t left, vr::SharedTextureHandle_t right,
                    const vr::VRTextureBounds_t& left_bounds,
                    const vr::VRTextureBounds_t& right_bounds);

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

} // namespace camtrackvr
