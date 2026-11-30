#!/usr/bin/env bash
# Starts SteamVR with VK_LAYER_CAMTRACKVR_viewport_compat so vrcompositor can
# create its VkDevice on the GTX 750 Ti (see tools/vulkan_compat/*.c).
#
# Usage: tools/start_steamvr_compat.sh
# Steam must already be running. Close SteamVR before running this script.
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_file="$repo_dir/tools/vulkan_compat/vk_layer_camtrackvr_viewport_compat.c"
# Installed outside the repo: the repo path has spaces/accents and the layer
# must be readable from inside the Steam Linux Runtime container.
layer_dir="${CAMTRACKVR_LAYER_DIR:-$HOME/.local/share/camtrackvr/vulkan-layer}"
library="$layer_dir/libVkLayer_camtrackvr_viewport_compat.so"
steamvr_dir="${STEAMVR_DIR:-$HOME/.local/share/Steam/steamapps/common/SteamVR}"
layer_name="VK_LAYER_CAMTRACKVR_viewport_compat"

if pgrep -x vrserver >/dev/null || pgrep -x vrmonitor >/dev/null; then
    echo "SteamVR is already running. Close it first, then run this script again." >&2
    exit 1
fi
if [[ ! -x "$steamvr_dir/bin/vrmonitor.sh" ]]; then
    echo "SteamVR not found at $steamvr_dir (set STEAMVR_DIR)." >&2
    exit 1
fi

mkdir -p "$layer_dir/implicit"
if [[ ! -f "$library" || "$source_file" -nt "$library" || "$repo_dir/tools/vulkan_compat/spirv_layer_strip.h" -nt "$library" || "$0" -nt "$library" ]]; then
    echo "Building $library"
    # -Bsymbolic: the layer exports vk* names; without it the loader's own
    # symbols interpose them in processes linked to libvulkan (infinite
    # recursion in vkCreateInstance).
    gcc -O2 -shared -fPIC -Wl,-Bsymbolic -o "$library" "$source_file" -ldl
fi

write_manifest() {
    local target="$1" extra="$2"
    cat >"$target" <<EOF
{
    "file_format_version": "1.2.1",
    "layer": {
        "name": "$layer_name",
        "type": "GLOBAL",
        "library_path": "$library",
        "api_version": "1.3.0",
        "implementation_version": "1",
        "description": "Advertises VK_EXT_shader_viewport_index_layer and strips it before vkCreateDevice (GTX 750 Ti workaround for vrcompositor)",
        "functions": {
            "vkNegotiateLoaderLayerInterfaceVersion": "vkNegotiateLoaderLayerInterfaceVersion"
        },
        "device_extensions": [
            { "name": "VK_EXT_shader_viewport_index_layer", "spec_version": "1", "entrypoints": [] }
        ]$extra
    }
}
EOF
}
write_manifest "$layer_dir/$layer_name.json" ""
write_manifest "$layer_dir/implicit/$layer_name.json" ',
        "enable_environment": { "ENABLE_CAMTRACKVR_VIEWPORT_COMPAT": "1" },
        "disable_environment": { "DISABLE_CAMTRACKVR_VIEWPORT_COMPAT": "1" }'

# Replace both layer search paths so only this layer is loaded (this matches
# the 2026-11-29 17:30 session where the compositor ran in direct mode).
export VK_LAYER_PATH="$layer_dir"
export VK_IMPLICIT_LAYER_PATH="$layer_dir/implicit"
export ENABLE_CAMTRACKVR_VIEWPORT_COMPAT=1
# Shader rewrite log and copies of the original modules that needed it.
mkdir -p "$layer_dir/shaders"
export CAMTRACKVR_LAYER_LOG="${CAMTRACKVR_LAYER_LOG:-$layer_dir/compat.log}"
export CAMTRACKVR_LAYER_DUMP_DIR="${CAMTRACKVR_LAYER_DUMP_DIR:-$layer_dir/shaders}"
echo "Layer log: $CAMTRACKVR_LAYER_LOG"

# Direct-mode capture (driver build with CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE).
# The driver has no default phone address; pass it explicitly, e.g.
#   CAMTRACKVR_STREAM_HOST=192.168.18.140 tools/start_steamvr_compat.sh
if [[ -z "${CAMTRACKVR_STREAM_HOST:-}" ]]; then
    echo "Note: CAMTRACKVR_STREAM_HOST is not set; the driver will not stream to the phone" \
         "unless driver_camtrackvr/streamHost is set in steamvr.vrsettings."
else
    export CAMTRACKVR_STREAM_HOST
    echo "Streaming to $CAMTRACKVR_STREAM_HOST:${CAMTRACKVR_STREAM_PORT:-9006}"
fi
# Capture evidence: eyes_first.ppm, eyes_latest.ppm and 10 s of stream.h264.
capture_dir="${CAMTRACKVR_CAPTURE_DUMP_DIR:-$HOME/.local/share/camtrackvr/capture}"
mkdir -p "$capture_dir"
export CAMTRACKVR_CAPTURE_DUMP_DIR="$capture_dir"
echo "Capture dump: $capture_dir"

echo "Starting SteamVR with $layer_name"
echo "Compositor log: ~/.local/share/Steam/logs/vrcompositor.txt"
exec "$steamvr_dir/bin/vrmonitor.sh" "$@"
