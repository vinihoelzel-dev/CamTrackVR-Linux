cmake_minimum_required(VERSION 3.24)
project(CamTrackVRSteamVRDriver LANGUAGES CXX)

option(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY
  "Build the IVRVirtualDisplay implementation for wireless stereo streaming" OFF)
option(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE
  "Build an opt-in IVRVirtualDisplay callback probe (no frame transport)" OFF)
option(CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE
  "Build an opt-in IVRDriverDirectModeComponent callback probe (no frame transport)" OFF)
option(CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE
  "Capture direct-mode eye textures and stream them to the phone over RTP" OFF)
option(CAMTRACKVR_BUILD_SCENE_PROBE
  "Build a small OpenVR scene app that submits distinct test frames per eye" OFF)

include(FetchContent)
FetchContent_Declare(
  openvr_sdk
  URL https://github.com/ValveSoftware/openvr/archive/0924064316de3effbcd1acf1e309182a2deb1c05.zip
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE
)
FetchContent_GetProperties(openvr_sdk)
if(NOT openvr_sdk_POPULATED)
  FetchContent_Populate(openvr_sdk)
endif()

# Capture receives frames only through the direct-mode callbacks, which exist
# only in the probe build. Without it the streamer compiles but never runs.
if(CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE AND NOT CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE)
  message(FATAL_ERROR
    "CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON requires CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON")
endif()

# Find FFmpeg/Vulkan libraries for the frame streaming paths
if(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY OR CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE)
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(FFMPEG REQUIRED libavcodec libavutil libswscale)
  pkg_check_modules(X264 REQUIRED x264)
endif()
if(CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE)
  find_package(Vulkan REQUIRED)
endif()

add_library(driver_camtrackvr SHARED src/driver.cpp)
target_compile_features(driver_camtrackvr PRIVATE cxx_std_17)
target_include_directories(driver_camtrackvr PRIVATE "${openvr_sdk_SOURCE_DIR}/headers")
if(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE)
  target_compile_definitions(driver_camtrackvr PRIVATE CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE=1)
endif()
if(CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE)
  target_compile_definitions(driver_camtrackvr PRIVATE CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=1)
endif()
if(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY)
  target_compile_definitions(driver_camtrackvr PRIVATE CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=1)
  target_include_directories(driver_camtrackvr PRIVATE ${FFMPEG_INCLUDE_DIRS} ${X264_INCLUDE_DIRS})
  target_link_libraries(driver_camtrackvr PRIVATE ${FFMPEG_LIBRARIES} ${X264_LIBRARIES})
  target_sources(driver_camtrackvr PRIVATE src/virtual_display.cpp)
endif()
if(CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE)
  target_compile_definitions(driver_camtrackvr PRIVATE CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=1)
  target_include_directories(driver_camtrackvr PRIVATE ${FFMPEG_INCLUDE_DIRS} ${X264_INCLUDE_DIRS} ${Vulkan_INCLUDE_DIRS})
  target_link_libraries(driver_camtrackvr PRIVATE ${FFMPEG_LIBRARIES} ${X264_LIBRARIES} Vulkan::Vulkan)
  target_sources(driver_camtrackvr PRIVATE src/frame_streamer.cpp)
endif()

if(CAMTRACKVR_BUILD_SCENE_PROBE)
  if(NOT (UNIX AND NOT APPLE))
    message(FATAL_ERROR "The CamTrackVR OpenVR scene probe currently supports Linux only.")
  endif()
  find_package(SDL2 REQUIRED)
  find_package(OpenGL REQUIRED)
  find_library(OPENVR_API_LIBRARY NAMES openvr_api
    PATHS "${openvr_sdk_SOURCE_DIR}/lib/linux64" "${openvr_sdk_SOURCE_DIR}/bin/linux64"
    NO_DEFAULT_PATH REQUIRED)
  add_executable(camtrackvr_scene_probe src/scene_probe.cpp)
  target_compile_features(camtrackvr_scene_probe PRIVATE cxx_std_17)
  target_include_directories(camtrackvr_scene_probe PRIVATE "${openvr_sdk_SOURCE_DIR}/headers")
  target_link_libraries(camtrackvr_scene_probe PRIVATE SDL2::SDL2 OpenGL::GL "${OPENVR_API_LIBRARY}")
  set_target_properties(camtrackvr_scene_probe PROPERTIES
    BUILD_RPATH "${openvr_sdk_SOURCE_DIR}/lib/linux64;${openvr_sdk_SOURCE_DIR}/bin/linux64")
endif()
if(WIN32)
  target_compile_definitions(driver_camtrackvr PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
  target_link_libraries(driver_camtrackvr PRIVATE ws2_32)
  set(CAMTRACKVR_DRIVER_PLATFORM "win64")
elseif(UNIX AND NOT APPLE)
  target_link_libraries(driver_camtrackvr PRIVATE pthread)
  set(CAMTRACKVR_DRIVER_PLATFORM "linux64")
else()
  message(FATAL_ERROR "CamTrackVR SteamVR driver supports Windows and Linux only.")
endif()
set_target_properties(driver_camtrackvr PROPERTIES PREFIX "" OUTPUT_NAME "driver_camtrackvr")

install(TARGETS driver_camtrackvr
  RUNTIME DESTINATION drivers/camtrackvr/bin/${CAMTRACKVR_DRIVER_PLATFORM}
  LIBRARY DESTINATION drivers/camtrackvr/bin/${CAMTRACKVR_DRIVER_PLATFORM})
if(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY)
  install(FILES driver.vrdrivermanifest.virtual_display
    DESTINATION drivers/camtrackvr RENAME driver.vrdrivermanifest)
elseif(CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE)
  install(FILES driver.vrdrivermanifest.virtual_display_probe
    DESTINATION drivers/camtrackvr RENAME driver.vrdrivermanifest)
else()
  install(FILES driver.vrdrivermanifest DESTINATION drivers/camtrackvr)
endif()
install(DIRECTORY resources/ DESTINATION drivers/camtrackvr/resources)
