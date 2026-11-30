/*
 * Unit test for spirv_layer_strip.h.
 * Usage: test_spirv_strip <expect: rewritten|unchanged> <in.spv> [out.spv]
 * Run through tools/vulkan_compat/test_spirv_strip.sh.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "spirv_layer_strip.h"

int main(int argc, char **argv)
{
    if (argc < 3) {
        fprintf(stderr, "usage: %s rewritten|unchanged in.spv [out.spv]\n", argv[0]);
        return 2;
    }
    FILE *file = fopen(argv[2], "rb");
    if (!file) return 2;
    fseek(file, 0, SEEK_END);
    const long size = ftell(file);
    fseek(file, 0, SEEK_SET);
    uint32_t *code = (uint32_t *)malloc((size_t)size);
    if (!code || fread(code, 1, (size_t)size, file) != (size_t)size) return 2;
    fclose(file);

    uint32_t *out = NULL;
    size_t out_size = 0;
    uint32_t outputs = 0;
    const CamvrStripResult status =
        camvr_strip_viewport_layer(code, (size_t)size, &out, &out_size, &outputs);
    const int want_rewrite = strcmp(argv[1], "rewritten") == 0;
    printf("%s: status=%d outputs=%u %ld -> %zu bytes\n", argv[2], (int)status, outputs, size,
           status == CAMVR_STRIP_REWRITTEN ? out_size : (size_t)size);
    if (want_rewrite != (status == CAMVR_STRIP_REWRITTEN)) return 1;
    if (want_rewrite && outputs == 0) return 1;
    if (status == CAMVR_STRIP_REWRITTEN && argc > 3) {
        FILE *target = fopen(argv[3], "wb");
        if (!target) return 2;
        fwrite(out, 1, out_size, target);
        fclose(target);
    }
    free(out);
    free(code);
    return 0;
}
