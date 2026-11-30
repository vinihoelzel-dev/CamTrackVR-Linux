#!/usr/bin/env bash
# Tests the SPIR-V rewrite of VK_LAYER_CAMTRACKVR_viewport_compat.
# Needs gcc, glslc and spirv-val/spirv-dis (shaderc, spirv-tools).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

gcc -O1 -Wall -Wextra -o "$work/test" "$here/test_spirv_strip.c"

cat >"$work/layer.vert" <<'EOF'
#version 450
#extension GL_ARB_shader_viewport_layer_array : require
layout(location = 0) in vec2 pos;
layout(location = 0) out vec2 uv;
layout(push_constant) uniform P { int eye; } p;
void main() { uv = pos; gl_Layer = p.eye; gl_Position = vec4(pos, 0.0, 1.0); }
EOF
cat >"$work/viewport.vert" <<'EOF'
#version 450
#extension GL_ARB_shader_viewport_layer_array : require
layout(location = 0) in vec2 pos;
void main() { gl_ViewportIndex = gl_InstanceIndex; gl_Position = vec4(pos, 0.0, 1.0); }
EOF
cat >"$work/eyes.hlsl" <<'EOF'
struct VSOut { float4 pos : SV_Position; float2 uv : TEXCOORD0; uint layer : SV_RenderTargetArrayIndex; };
VSOut main(float2 p : POSITION, uint inst : SV_InstanceID) {
    VSOut o; o.pos = float4(p, 0, 1); o.uv = p; o.layer = inst; return o;
}
EOF
cat >"$work/plain.vert" <<'EOF'
#version 450
layout(location = 0) in vec2 pos;
void main() { gl_Position = vec4(pos, 0.0, 1.0); }
EOF
cat >"$work/reads_layer.frag" <<'EOF'
#version 450
layout(location = 0) out vec4 color;
void main() { color = vec4(float(gl_Layer)); }
EOF
cat >"$work/writes_layer.geom" <<'EOF'
#version 450
layout(triangles) in;
layout(triangle_strip, max_vertices = 3) out;
void main() { for (int i = 0; i < 3; ++i) { gl_Layer = 1; gl_Position = gl_in[i].gl_Position; EmitVertex(); } }
EOF

glslc --target-env=vulkan1.2 -o "$work/layer.spv" "$work/layer.vert"
glslc --target-env=vulkan1.0 -o "$work/layer10.spv" "$work/layer.vert"
glslc --target-env=vulkan1.2 -o "$work/viewport.spv" "$work/viewport.vert"
glslc --target-env=vulkan1.2 -x hlsl -fshader-stage=vert -o "$work/hlsl.spv" "$work/eyes.hlsl"
glslc --target-env=vulkan1.2 -o "$work/plain.spv" "$work/plain.vert"
glslc --target-env=vulkan1.2 -o "$work/frag.spv" "$work/reads_layer.frag"
glslc --target-env=vulkan1.2 -o "$work/geom.spv" "$work/writes_layer.geom"

failures=0
check_rewrite() {
    local name="$1"
    "$work/test" rewritten "$work/$name.spv" "$work/$name.out.spv" || { echo "FAIL: $name not rewritten"; failures=$((failures+1)); return; }
    spirv-val --target-env vulkan1.2 "$work/$name.out.spv" || { echo "FAIL: $name invalid after rewrite"; failures=$((failures+1)); return; }
    if spirv-dis "$work/$name.out.spv" | grep -qE "ShaderViewportIndexLayer|ShaderLayer|ShaderViewportIndex|BuiltIn Layer|BuiltIn ViewportIndex|SPV_EXT_shader_viewport_index_layer"; then
        echo "FAIL: $name still requests the feature"; failures=$((failures+1)); return
    fi
    echo "ok: $name rewritten and valid"
}
check_unchanged() {
    local name="$1"
    "$work/test" unchanged "$work/$name.spv" || { echo "FAIL: $name should be unchanged"; failures=$((failures+1)); return; }
    echo "ok: $name unchanged"
}

check_rewrite layer
check_rewrite viewport
check_rewrite layer10
check_rewrite hlsl
check_unchanged plain
check_unchanged frag
check_unchanged geom

if [[ $failures -ne 0 ]]; then
    echo "$failures failure(s)"
    exit 1
fi
echo "all SPIR-V rewrite tests passed"
