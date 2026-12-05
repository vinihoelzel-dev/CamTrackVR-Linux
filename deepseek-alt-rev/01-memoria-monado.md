# P0 — Vazamento de memória do `monado-service`

> **Prioridade:** P0 (crítico)
> **Impacto na experiência:** sessões longas deixam de consumir ~3 GB de RAM, de pressionar os 12 GB do sistema e de cair em swap. Isso afeta diretamente estabilidade e FPS depois de 20–30 minutos de uso.
> **Status:** vazamento confirmado no código (`vkAllocateCommandBuffers` por frame, sem `Free`); correção **aplicada em 2026-12-05** no patch `0006` (ver `06-mudancas-no-codigo.md` §10). Curva de RSS ainda não medida.
> **Arquivo principal:** `third_party/monado-phone/src/xrt/drivers/phone/phone_stream.c`

## Sintoma

O `monado-service` chega a ~3 GB de RSS durante uma sessão. O crescimento parece linear com o tempo, não com o número de conexões ou de frames recebidos do celular.

## Causa provável

A cada frame apresentado, `stream_frame()` aloca um `VkCommandBuffer` novo no pool e o submete com um fence. O fence é esperado e destruído na thread de readback, mas o command buffer **nunca é liberado**.

### Fluxo atual, linha por linha

| Etapa | Local | O que acontece |
|---|---|---|
| Criação do pool | `phone_stream.c:152` | `vk_cmd_pool_init_for_queue(..., VK_COMMAND_POOL_CREATE_TRANSIENT_BIT, ...)` |
| Alocação por frame | `phone_stream.c:242` | `vk_cmd_pool_create_and_begin_cmd_buffer_locked(...)` → novo `VkCommandBuffer` |
| Submissão | `phone_stream.c:321` | `vk_cmd_submit_locked(..., fence)` |
| Enfileiramento | `phone_stream.c:329-334` | guarda `wrap`, `fence`, timestamp e sequence |
| Espera | `phone_stream.c:91-95` | `vkWaitForFences` + `vkDestroyFence`; **não libera `cmd`** |
| Destruição | `phone_stream.c:357-364` | drena a fila, destrói fences e devolve frames; **não libera `cmd`** |
| Destruição do pool | `phone_stream.c:367` | `vk_cmd_pool_destroy` só no shutdown |

O pool é `TRANSIENT`, então os command buffers só seriam reciclados em um `vkResetCommandPool` ou na destruição do pool. Nenhum dos dois acontece durante a sessão.

### Por que isso bate com ~3 GB

- O compositor apresenta a ~60 Hz, mesmo quando o jogo renderiza a 30 fps (o celular mostra ~57 fps porque o compositor repete frames).
- 60 alocações/s × 30 min = ~108 mil command buffers.
- 3 GB / 108 mil ≈ 28 KB por buffer — compatível com o overhead de driver/objeto Vulkan no NVIDIA.
- O vazamento é proporcional ao **tempo de apresentação**, não ao tráfego de rede nem ao número de frames do jogo. É exatamente o padrão observado.

> **Importante:** a estimativa acima é plausível, mas ainda **não confirmada**. A confirmação é a curva de RSS descrita em `07-medicao-e-validacao.md`. Se o RSS não crescer linearmente, o próximo suspeito é o pool de readback ou o `g_net_stream`, mas ambos têm limites ou destruição explícita.

## Correção proposta

Adicionar o command buffer ao item da fila e liberá-lo depois que o fence sinalizar.

### Antes

```c
struct phone_stream_entry
{
    struct vk_image_readback_to_xf *wrap;
    VkFence fence;
    int64_t timestamp_ns;
    uint64_t sequence;
};
```

### Depois

```c
struct phone_stream_entry
{
    struct vk_image_readback_to_xf *wrap;
    VkFence fence;
    VkCommandBuffer cmd;   /* novo */
    int64_t timestamp_ns;
    uint64_t sequence;
};
```

### Em `stream_frame()`

```c
/* depois do submit bem-sucedido */
ps->queue[tail].cmd = cmd;
```

E, nos caminhos de erro depois da criação do command buffer, liberar antes de retornar:

```c
vk_cmd_pool_lock(&ps->cmd_pool);
vk->vkFreeCommandBuffers(vk->device, ps->cmd_pool.pool, 1, &cmd);
vk_cmd_pool_unlock(&ps->cmd_pool);
```

### Na thread de readback

```c
VkResult ret = vk->vkWaitForFences(vk->device, 1, &entry.fence, VK_TRUE, UINT64_MAX);
if (ret != VK_SUCCESS) {
    U_LOG_W("phone: vkWaitForFences: %s", vk_result_string(ret));
}
vk->vkDestroyFence(vk->device, entry.fence, NULL);

/* novo: o fence garante que o buffer não está mais em uso */
vk_cmd_pool_lock(&ps->cmd_pool);
vk->vkFreeCommandBuffers(vk->device, ps->cmd_pool.pool, 1, &entry.cmd);
vk_cmd_pool_unlock(&ps->cmd_pool);
```

### Em `stream_destroy()`

Ao drenar a fila, liberar também `entry.cmd` (defensivo; em teoria a thread já esvaziou):

```c
ps->vk->vkDestroyFence(ps->vk->device, entry.fence, NULL);
ps->vk->vkFreeCommandBuffers(ps->vk->device, ps->cmd_pool.pool, 1, &entry.cmd);
```

## Bug secundário encontrado no mesmo caminho

Se `vkEndCommandBuffer` ou `vk_cmd_submit_locked` falhar, o código atual apenas loga e **continua enfileirando** o frame com um fence que pode nunca sinalizar. A thread de readback então fica presa em `vkWaitForFences(..., UINT64_MAX)`.

Correção recomendada junto com o leak:

```c
if (submit_ret != VK_SUCCESS) {
    vk_cmd_pool_unlock(&ps->cmd_pool);
    vk->vkDestroyFence(vk->device, fence, NULL);
    vk_cmd_pool_lock(&ps->cmd_pool);
    vk->vkFreeCommandBuffers(vk->device, ps->cmd_pool.pool, 1, &cmd);
    vk_cmd_pool_unlock(&ps->cmd_pool);
    struct xrt_frame *xframe = &wrap->base_frame;
    xrt_frame_reference(&xframe, NULL);
    os_mutex_unlock(&ps->mutex);
    return;
}
```

Isso evita um travamento difícil de diagnosticar, além do vazamento.

## Alternativas consideradas

| Alternativa | Por que não |
|---|---|
| `vkResetCommandPool` a cada frame | A fila tem até 8 frames em voo (`PHONE_STREAM_QUEUE_SIZE`); resetar o pool invalidaria command buffers ainda pendentes. |
| `vk_cmd_pool_end_submit_wait_and_free_cmd_buffer_locked()` | Essa função submete, espera e libera no mesmo thread; mudaria o design assíncrono e bloquearia a thread de apresentação. |
| Um pool por slot da fila | Funciona, mas é mais código e mais memória; liberar por entry é suficiente. |

## Validação

1. Subir o stack e rodar 10–15 min.
2. Amostrar `VmRSS` do `monado-service` a cada 10 s (comando em `07`).
3. **Antes:** reta crescente (~60 buffers/s).
4. **Depois:** curva estável, com pequenas oscilações do alocador.
5. Critério de aceite: RSS no fim da sessão próximo do início (ex.: < 500 MB), sem crescimento monotônico.

## Risco da correção

- Baixo. A liberação ocorre somente depois do fence, quando o buffer não está mais em uso.
- O pool já é protegido por `vk_cmd_pool_lock`; a liberação usa o mesmo lock.
- Se o driver NVIDIA tiver alguma restrição com `vkFreeCommandBuffers` concorrente a outros buffers pendentes do mesmo pool, o teste de 15 min com fila cheia vai expor. Se expor, migrar para um pool por slot.

## Impacto na experiência do usuário

- **Antes:** após 20–30 min, o sistema começa a usar swap; o jogo engasga, o celular perde frames e o usuário precisa reiniciar o Monado.
- **Depois:** memória estável; sessões longas viáveis; menos stutter; menor risco de o OOM killer derrubar o VRChat.
- Para um repositório público, é uma correção pequena, localizada e fácil de revisar — bom candidato a PR.
