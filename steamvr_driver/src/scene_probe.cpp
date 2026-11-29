#include <openvr.h>

#include <SDL.h>
#include <SDL_opengl.h>

#include <array>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>

namespace {

constexpr uint32_t kTextureSize = 256;
constexpr auto kFramePeriod = std::chrono::milliseconds(16);
volatile std::sig_atomic_t g_running = 1;

void stop(int) { g_running = 0; }

GLuint make_test_eye(bool left_eye)
{
    std::array<uint8_t, kTextureSize * kTextureSize * 4> pixels{};
    for (uint32_t y = 0; y < kTextureSize; ++y) {
        for (uint32_t x = 0; x < kTextureSize; ++x) {
            const bool alternate = ((x / 32) + (y / 32)) % 2 != 0;
            const size_t i = (static_cast<size_t>(y) * kTextureSize + x) * 4;
            if (left_eye) {
                pixels[i + 0] = alternate ? 255 : 32;
                pixels[i + 1] = alternate ? 32 : 255;
                pixels[i + 2] = 24;
            } else {
                pixels[i + 0] = 24;
                pixels[i + 1] = alternate ? 255 : 32;
                pixels[i + 2] = alternate ? 32 : 255;
            }
            pixels[i + 3] = 255;
        }
    }

    GLuint texture = 0;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, kTextureSize, kTextureSize,
                 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
    glBindTexture(GL_TEXTURE_2D, 0);
    return texture;
}

void destroy_eye(GLuint texture)
{
    if (texture) glDeleteTextures(1, &texture);
}

int fail(const char* message)
{
    std::fprintf(stderr, "%s\n", message);
    return 1;
}

} // namespace

int main(int argc, char** argv)
{
    unsigned int duration_seconds = 30;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--seconds") == 0 && i + 1 < argc) {
            char* end = nullptr;
            const unsigned long value = std::strtoul(argv[++i], &end, 10);
            if (!end || *end != '\0' || value < 1 || value > 3600) {
                return fail("--seconds must be between 1 and 3600");
            }
            duration_seconds = static_cast<unsigned int>(value);
        } else {
            return fail("Usage: camtrackvr_scene_probe [--seconds 30]");
        }
    }

    std::signal(SIGINT, stop);
    if (SDL_Init(SDL_INIT_VIDEO) != 0) {
        std::fprintf(stderr, "SDL_Init: %s\n", SDL_GetError());
        return 1;
    }
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 2);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 1);
    SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 0);
    SDL_Window* window = SDL_CreateWindow("CamTrackVR scene probe", SDL_WINDOWPOS_UNDEFINED,
        SDL_WINDOWPOS_UNDEFINED, 64, 64, SDL_WINDOW_OPENGL | SDL_WINDOW_HIDDEN);
    if (!window) {
        std::fprintf(stderr, "SDL_CreateWindow: %s\n", SDL_GetError());
        SDL_Quit();
        return 1;
    }
    SDL_GLContext gl_context = SDL_GL_CreateContext(window);
    if (!gl_context) {
        std::fprintf(stderr, "SDL_GL_CreateContext: %s\n", SDL_GetError());
        SDL_DestroyWindow(window);
        SDL_Quit();
        return 1;
    }

    vr::EVRInitError init_error = vr::VRInitError_None;
    vr::IVRSystem* system = vr::VR_Init(&init_error, vr::VRApplication_Scene);
    if (!system) {
        std::fprintf(stderr, "VR_Init: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(init_error));
        SDL_GL_DeleteContext(gl_context);
        SDL_DestroyWindow(window);
        SDL_Quit();
        return 1;
    }
    vr::IVRCompositor* compositor = vr::VRCompositor();
    if (!compositor) {
        vr::VR_Shutdown();
        SDL_GL_DeleteContext(gl_context);
        SDL_DestroyWindow(window);
        SDL_Quit();
        return fail("VRCompositor is unavailable");
    }

    const GLuint left_texture = make_test_eye(true);
    const GLuint right_texture = make_test_eye(false);
    if (!left_texture || !right_texture || glGetError() != GL_NO_ERROR) {
        destroy_eye(left_texture);
        destroy_eye(right_texture);
        vr::VR_Shutdown();
        SDL_GL_DeleteContext(gl_context);
        SDL_DestroyWindow(window);
        SDL_Quit();
        return fail("Could not create OpenGL eye textures");
    }

    vr::Texture_t left{reinterpret_cast<void*>(static_cast<uintptr_t>(left_texture)),
                       vr::TextureType_OpenGL, vr::ColorSpace_Gamma};
    vr::Texture_t right{reinterpret_cast<void*>(static_cast<uintptr_t>(right_texture)),
                        vr::TextureType_OpenGL, vr::ColorSpace_Gamma};
    vr::TrackedDevicePose_t poses[vr::k_unMaxTrackedDeviceCount]{};
    std::printf("Submitting different checkerboards to both SteamVR eyes for %u seconds; Ctrl+C stops.\n",
                duration_seconds);
    std::fflush(stdout);

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(duration_seconds);
    auto last_report = std::chrono::steady_clock::now();
    uint64_t submitted = 0;
    while (g_running && std::chrono::steady_clock::now() < deadline) {
        vr::VREvent_t event{};
        while (system->PollNextEvent(&event, sizeof(event))) {
            if (event.eventType == vr::VREvent_Quit) g_running = 0;
        }

        const vr::EVRCompositorError pose_error = compositor->WaitGetPoses(
            poses, vr::k_unMaxTrackedDeviceCount, nullptr, 0);
        if (pose_error != vr::VRCompositorError_None) {
            std::fprintf(stderr, "WaitGetPoses failed: %d\n", static_cast<int>(pose_error));
            break;
        }
        const vr::EVRCompositorError left_error = compositor->Submit(vr::Eye_Left, &left);
        const vr::EVRCompositorError right_error = compositor->Submit(vr::Eye_Right, &right);
        if (left_error != vr::VRCompositorError_None || right_error != vr::VRCompositorError_None) {
            std::fprintf(stderr, "Submit failed: left=%d right=%d\n",
                static_cast<int>(left_error), static_cast<int>(right_error));
            break;
        }
        compositor->PostPresentHandoff();
        ++submitted;
        const auto now = std::chrono::steady_clock::now();
        if (now - last_report >= std::chrono::seconds(1)) {
            std::printf("Submitted %llu stereo frames\n", static_cast<unsigned long long>(submitted));
            std::fflush(stdout);
            last_report = now;
        }
        std::this_thread::sleep_for(kFramePeriod);
    }

    destroy_eye(left_texture);
    destroy_eye(right_texture);
    vr::VR_Shutdown();
    SDL_GL_DeleteContext(gl_context);
    SDL_DestroyWindow(window);
    SDL_Quit();
    return submitted ? 0 : 1;
}
