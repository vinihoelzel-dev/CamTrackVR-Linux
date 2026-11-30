/*
 * SPIR-V rewrite used by VK_LAYER_CAMTRACKVR_viewport_compat.
 *
 * Maxwell 1 GPUs (GTX 750 Ti) fault with "Xid 13: Shader Program Header 9
 * Error" when a vertex/tessellation shader writes BuiltIn Layer or
 * ViewportIndex (VK_EXT_shader_viewport_index_layer, which the hardware does
 * not support). This rewrite turns such outputs into ordinary, unread outputs
 * at a free Location and drops the capabilities/extension that request the
 * feature. Consequence: those draws all land on layer 0 / viewport 0.
 *
 * Header-only so the layer and the unit test share one implementation.
 */
#ifndef CAMTRACKVR_SPIRV_LAYER_STRIP_H
#define CAMTRACKVR_SPIRV_LAYER_STRIP_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum {
    CAMVR_SPV_MAGIC = 0x07230203u,
    CAMVR_OP_EXTENSION = 10,
    CAMVR_OP_ENTRY_POINT = 15,
    CAMVR_OP_CAPABILITY = 17,
    CAMVR_OP_VARIABLE = 59,
    CAMVR_OP_DECORATE = 71,
    CAMVR_OP_MEMBER_DECORATE = 72,
    CAMVR_DECORATION_BUILTIN = 11,
    CAMVR_DECORATION_LOCATION = 30,
    CAMVR_BUILTIN_LAYER = 9,
    CAMVR_BUILTIN_VIEWPORT_INDEX = 10,
    CAMVR_STORAGE_OUTPUT = 3,
    CAMVR_CAP_SHADER_LAYER = 69,
    CAMVR_CAP_SHADER_VIEWPORT_INDEX = 70,
    CAMVR_CAP_VIEWPORT_INDEX_LAYER_EXT = 5254,
    CAMVR_MODEL_VERTEX = 0,
    CAMVR_MODEL_TESS_CONTROL = 1,
    CAMVR_MODEL_TESS_EVAL = 2,
};

typedef enum CamvrStripResult {
    CAMVR_STRIP_UNCHANGED = 0,   /* nothing to do; use the original module */
    CAMVR_STRIP_REWRITTEN = 1,   /* *out holds a new module (free() it) */
    CAMVR_STRIP_UNSUPPORTED = 2, /* needs the feature but cannot be rewritten */
    CAMVR_STRIP_ERROR = 3,       /* malformed module or out of memory */
} CamvrStripResult;

static int camvr_is_strip_capability(uint32_t capability)
{
    return capability == CAMVR_CAP_SHADER_LAYER ||
           capability == CAMVR_CAP_SHADER_VIEWPORT_INDEX ||
           capability == CAMVR_CAP_VIEWPORT_INDEX_LAYER_EXT;
}

static int camvr_is_layer_builtin(uint32_t builtin)
{
    return builtin == CAMVR_BUILTIN_LAYER || builtin == CAMVR_BUILTIN_VIEWPORT_INDEX;
}

/* Literal string operand starting at words[i]; returns 1 if equal to name. */
static int camvr_literal_equals(const uint32_t *words, uint32_t count, const char *name)
{
    const size_t length = strlen(name);
    if ((size_t)count * 4 < length + 1) return 0;
    return memcmp(words, name, length) == 0 && ((const char *)words)[length] == '\0';
}

/*
 * code/size: SPIR-V module (size in bytes). On CAMVR_STRIP_REWRITTEN, *out and
 * *out_size receive a malloc'd module. *rewritten_outputs (optional) counts
 * the Layer/ViewportIndex outputs converted.
 */
static CamvrStripResult camvr_strip_viewport_layer(const uint32_t *code, size_t size,
                                                   uint32_t **out, size_t *out_size,
                                                   uint32_t *rewritten_outputs)
{
    if (rewritten_outputs) *rewritten_outputs = 0;
    if (!code || size < 20 || size % 4 != 0 || code[0] != CAMVR_SPV_MAGIC) {
        return CAMVR_STRIP_UNCHANGED;
    }
    const uint32_t word_count = (uint32_t)(size / 4);
    const uint32_t bound = code[3];
    if (bound == 0 || bound > (1u << 22)) return CAMVR_STRIP_ERROR;

    /* Pass 1: capabilities, entry points, output variables, used locations. */
    int needs_feature = 0;
    int vtg_only = 1;
    int has_entry = 0;
    uint32_t max_location = 0;
    int any_location = 0;
    unsigned char *is_output = (unsigned char *)calloc(bound, 1);
    if (!is_output) return CAMVR_STRIP_ERROR;
    for (uint32_t i = 5; i < word_count;) {
        const uint32_t length = code[i] >> 16;
        const uint32_t opcode = code[i] & 0xffffu;
        if (length == 0 || i + length > word_count) {
            free(is_output);
            return CAMVR_STRIP_ERROR;
        }
        if (opcode == CAMVR_OP_CAPABILITY && length >= 2 && camvr_is_strip_capability(code[i + 1])) {
            needs_feature = 1;
        } else if (opcode == CAMVR_OP_ENTRY_POINT && length >= 2) {
            has_entry = 1;
            const uint32_t model = code[i + 1];
            if (model != CAMVR_MODEL_VERTEX && model != CAMVR_MODEL_TESS_CONTROL &&
                model != CAMVR_MODEL_TESS_EVAL) {
                vtg_only = 0;
            }
        } else if (opcode == CAMVR_OP_VARIABLE && length >= 4) {
            if (code[i + 3] == CAMVR_STORAGE_OUTPUT && code[i + 2] < bound) is_output[code[i + 2]] = 1;
        } else if (opcode == CAMVR_OP_DECORATE && length >= 4 &&
                   code[i + 2] == CAMVR_DECORATION_LOCATION) {
            any_location = 1;
            if (code[i + 3] > max_location) max_location = code[i + 3];
        }
        i += length;
    }
    if (!needs_feature) {
        free(is_output);
        return CAMVR_STRIP_UNCHANGED;
    }
    /* Geometry and fragment shaders may use Layer legitimately (Geometry cap). */
    if (!has_entry || !vtg_only) {
        free(is_output);
        return CAMVR_STRIP_UNCHANGED;
    }

    uint32_t next_location = any_location ? max_location + 1 : 0;
    uint32_t *result = (uint32_t *)malloc(size);
    if (!result) {
        free(is_output);
        return CAMVR_STRIP_ERROR;
    }
    memcpy(result, code, 20);
    uint32_t written = 5;
    uint32_t converted = 0;
    CamvrStripResult status = CAMVR_STRIP_REWRITTEN;

    /* Pass 2: copy, dropping/patching the instructions that request the feature. */
    for (uint32_t i = 5; i < word_count;) {
        const uint32_t length = code[i] >> 16;
        const uint32_t opcode = code[i] & 0xffffu;
        int drop = 0;
        if (opcode == CAMVR_OP_CAPABILITY && length >= 2 && camvr_is_strip_capability(code[i + 1])) {
            drop = 1;
        } else if (opcode == CAMVR_OP_EXTENSION && length >= 2 &&
                   camvr_literal_equals(&code[i + 1], length - 1,
                                        "SPV_EXT_shader_viewport_index_layer")) {
            drop = 1;
        } else if (opcode == CAMVR_OP_MEMBER_DECORATE && length >= 5 &&
                   code[i + 3] == CAMVR_DECORATION_BUILTIN && camvr_is_layer_builtin(code[i + 4])) {
            /* Built-in inside an output block: dropping it would leave a mixed
             * built-in/user block. Not handled; keep the module untouched. */
            status = CAMVR_STRIP_UNSUPPORTED;
            break;
        }
        if (drop) {
            i += length;
            continue;
        }
        memcpy(&result[written], &code[i], (size_t)length * 4);
        if (opcode == CAMVR_OP_DECORATE && length == 4 &&
            code[i + 2] == CAMVR_DECORATION_BUILTIN && camvr_is_layer_builtin(code[i + 3])) {
            const uint32_t target = code[i + 1];
            if (target < bound && is_output[target]) {
                if (next_location > 31) {
                    status = CAMVR_STRIP_UNSUPPORTED;
                    break;
                }
                result[written + 2] = CAMVR_DECORATION_LOCATION;
                result[written + 3] = next_location++;
                ++converted;
            }
        }
        written += length;
        i += length;
    }
    free(is_output);
    if (status != CAMVR_STRIP_REWRITTEN) {
        free(result);
        return status;
    }
    if (rewritten_outputs) *rewritten_outputs = converted;
    *out = result;
    *out_size = (size_t)written * 4;
    return CAMVR_STRIP_REWRITTEN;
}

#endif
