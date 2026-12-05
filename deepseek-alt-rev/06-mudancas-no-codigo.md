# P0 — Registro de mudanças no código (antes → depois)

> **Prioridade:** P0 (rastreabilidade para um repositório público)
> **Impacto na experiência:** permite que qualquer pessoa entenda o que mudou, por quê e como reverter; evita “correções fantasmas”.
> **Status desta revisão:** **nenhuma alteração de código foi aplicada em 2026-12-04**. Este documento registra o estado anterior (“antes”) e as propostas (“depois”). Quando um patch for aplicado, ele deve ser registrado aqui com diff, data e commit.

## Regra deste documento

Para cada mudança, registrar:

1. **Arquivo e linhas**
2. **Antes** (código/comportamento atual)
3. **Depois** (código/comportamento proposto)
4. **Motivo**
5. **Risco**
6. **Como reverter**
7. **Status:** `existente` / `proposto` / `aplicado`

## Visão geral

| # | Mudança | Arquivo | Status | Prioridade |
|---|---|---|---|---|
| 1 | Liberar `VkCommandBuffer` por frame | `phone_stream.c` | **aplicado** (patch 0006) | P0 |
| 2 | Tratar falha de submit sem enfileirar fence morto | `phone_stream.c` | **aplicado** (patch 0006) | P0 |
| 3 | `screen_scale` para casar com o painel (1582×756) | `phone_hmd.c` | **aplicado** (patch 0007; faixa 0.5–1.0, `start.sh` usa 0.90) | P0/P1 |
| 3c | `refresh_hz` configurável (30/45/60) | `phone_hmd.c` | **aplicado** (patch 0007) | P1 |
| 3d | Escala do compositor configurável | `start.sh` (`perf comp`) | **aplicado** (padrão 90%) | P0 |
| 3b | `render_scale` (alternativa, só o jogo) | `phone_hmd.c` | **proposto** | P1 |
| 4 | Receptor UDP de posição da webcam | `phone_net.c` / novo | **proposto** | P1 |
| 5 | `position_source` (phone/webcam) | `phone_config.c` / `phone_hmd.c` | **proposto** | P1 |
| 6 | Caminho ARCore (pose com translação) | app + `phone_net.c` | **existente** | P0 |
| 7 | Stream H.264 configurável | `phone_net.c` | **existente** | — |
| 8 | `appsrc max-buffers=3` | `gst_sink.c` / patch 0005 | **existente** | — |

## 1. Liberar `VkCommandBuffer` por frame

**Arquivo:** `third_party/monado-phone/src/xrt/drivers/phone/phone_stream.c`

**Antes:**

```c
struct phone_stream_entry
{
    struct vk_image_readback_to_xf *wrap;
    VkFence fence;
    int64_t timestamp_ns;
    uint64_t sequence;
};
```

- `stream_frame()` cria o command buffer na linha 242.
- Submete na linha 321.
- A thread de readback espera o fence (linha 91) e destrói o fence (linha 95), mas não libera o command buffer.
- `stream_destroy()` (linhas 357–364) também não libera.

**Depois:**

```c
struct phone_stream_entry
{
    struct vk_image_readback_to_xf *wrap;
    VkFence fence;
    VkCommandBuffer cmd;
    int64_t timestamp_ns;
    uint64_t sequence;
};
```

- Guardar `ps->queue[tail].cmd = cmd;` ao enfileirar.
- Na thread de readback, depois de `vkWaitForFences` + `vkDestroyFence`:

```c
vk_cmd_pool_lock(&ps->cmd_pool);
vk->vkFreeCommandBuffers(vk->device, ps->cmd_pool.pool, 1, &entry.cmd);
vk_cmd_pool_unlock(&ps->cmd_pool);
```

- Em `stream_destroy()`, liberar `entry.cmd` ao drenar a fila.
- Nos caminhos de erro após a criação, liberar `cmd` antes de retornar.

**Motivo:** o pool é `TRANSIENT` e nunca é resetado; cada frame vaza um command buffer.

**Risco:** baixo. A liberação só ocorre após o fence sinalizar.

**Reverter:** remover o campo `cmd`, a liberação na thread e os `vkFreeCommandBuffers` dos caminhos de erro.

## 2. Falha de submit não pode enfileirar fence morto

**Arquivo:** `phone_stream.c` (mesmo trecho)

**Antes:**

```c
submit_ret = vk_cmd_submit_locked(vk, ps->cmd_pool.queue, 1, &submit_info, fence);
if (submit_ret != VK_SUCCESS) {
    VK_ERROR(vk, "vk_cmd_submit_locked: %s", vk_result_string(submit_ret));
}

vk_cmd_pool_unlock(&ps->cmd_pool);

/* enfileira mesmo se o submit falhou */
ps->queue[tail].wrap = wrap;
ps->queue[tail].fence = fence;
```

**Depois:**

```c
submit_ret = vk_cmd_submit_locked(vk, ps->cmd_pool.queue, 1, &submit_info, fence);
if (submit_ret != VK_SUCCESS) {
    VK_ERROR(vk, "vk_cmd_submit_locked: %s", vk_result_string(submit_ret));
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

**Motivo:** se o submit falhar, o fence pode nunca sinalizar e a thread de readback trava em `vkWaitForFences(..., UINT64_MAX)`.

**Risco:** baixo; é um caminho de erro.

**Reverter:** restaurar o fluxo antigo (não recomendado).

## 3. `screen_scale` para casar com o painel (1582×756)

**Arquivo:** `third_party/monado-phone/src/xrt/drivers/phone/phone_hmd.c` (linhas 363–383)

**Antes:**

```c
const int screen_w = screen_w_str ? atoi(screen_w_str) : 2400;
const int screen_h = screen_h_str ? atoi(screen_h_str) : 1080;

hmd->base.hmd->screens[0].w_pixels = screen_w;
hmd->base.hmd->screens[0].h_pixels = screen_h;

hmd->base.hmd->views[eye].display.w_pixels = screen_w / 2;
hmd->base.hmd->views[eye].display.h_pixels = screen_h;
```

**Depois (proposta):**

```c
char *scale_str = config_get("screen_scale");
float screen_scale = scale_str ? (float)atof(scale_str) : 1.0f;
free(scale_str);
if (screen_scale < 0.3f) screen_scale = 0.3f;
if (screen_scale > 1.0f) screen_scale = 1.0f;

const int screen_w = (int)((screen_w_str ? atoi(screen_w_str) : 2400) * screen_scale);
const int screen_h = (int)((screen_h_str ? atoi(screen_h_str) : 1080) * screen_scale);

hmd->base.hmd->screens[0].w_pixels = screen_w;
hmd->base.hmd->screens[0].h_pixels = screen_h;

hmd->base.hmd->views[eye].display.w_pixels = screen_w / 2;
hmd->base.hmd->views[eye].display.h_pixels = screen_h;
```

**Motivo:** o painel replacement mostra ~1582×756, mas o app envia 2260×1080. `screen_scale=0.7` reduz alvo, composição, stream e render do jogo de uma vez. As dimensões físicas (`screen_w_m`/`screen_h_m`) não mudam, então a óptica/FOV continuam iguais. Baixar `screen_w/h` no `config.cfg` não funciona porque o app reescreve a config (`phone_net.c:196-212`).

**Config recomendada:**

```ini
screen_scale=0.7
stream_w=1582
stream_h=756
```

**Risco:** médio. Validar:
- a distorção continua alinhada;
- o stream não está sendo upscalado (1582×756 → 1582×756);
- a imagem não fica borrada demais.

**Reverter:** remover a config e voltar a usar `screen_w/screen_h` sem escala.

## 3b. `render_scale` (alternativa, só o jogo)

**Arquivo:** `phone_hmd.c` (mesmo trecho)

**Quando usar:** se você quiser manter alvo/stream em 2260×1080 e reduzir apenas a resolução que o VRChat recebe.

**Depois (proposta):**

```c
hmd->base.hmd->views[eye].display.w_pixels = (uint32_t)((screen_w / 2) * render_scale);
hmd->base.hmd->views[eye].display.h_pixels = (uint32_t)(screen_h * render_scale);
```

**Risco:** médio; validar `calc_viewport_data` (o `viewport` não é escalado). Com o painel de 1582×756, `screen_scale` é a opção mais completa.

## 4. Receptor UDP de posição da webcam

**Arquivos:** `phone_net.c` (novo receptor) ou módulo novo; `phone_internals.h`

**Antes:** o driver só recebe pose da phone (40 bytes, porta 5503).

**Depois (proposta):**

- Novo socket UDP (ex.: 5506) com pacote versionado:
  ```
  magic "CTVX" | version | flags | seq | timestamp_ns | x | y | z | confidence
  ```
- Guardar a última posição + timestamp em uma estrutura compartilhada.
- Config `position_source=phone|webcam`.
- Com `webcam`:
  - ignorar `tx/ty/tz` do pacote da phone;
  - usar a posição da webcam;
  - manter a orientação da phone;
  - timeout de 250 ms → segurar; 750 ms → invalidar posição.

**Motivo:** permitir 6DOF por marcador ou pose corporal sem quebrar o caminho ARCore.

**Risco:** médio; precisa de sincronização e tratamento de timeout.

**Reverter:** manter `position_source=phone` (default) e não iniciar o receptor.

## 5. `position_source`

**Arquivos:** `phone_config.c` (default), `phone_hmd.c` / `phone_net.c` (consumo)

**Antes:** a posição vem sempre do pacote da phone.

**Depois:** chave `position_source=phone` no `config.cfg`; `webcam` ativa o receptor novo.

**Motivo:** tornar o comportamento explícito e reversível.

**Risco:** baixo.

**Reverter:** remover a chave e fixar `phone`.

## 6. Caminho ARCore (já existente)

**Arquivos:**

- `app/app/src/main/java/org/tom/monadophone/Pose.kt`
- `app/.../SettingsScreen.kt`
- `app/.../MonadoDriver.kt`
- `src/xrt/drivers/phone/phone_net.c`

**Estado atual:**

- `PosePacket` envia quaternion + translação (40 bytes).
- `phone_net.c:633-635` aplica `tx/ty/tz`.
- O toggle “Câmera traseira / ARCore” existe.
- `Settings.useArCore` é `false` por padrão.

**O que falta:** testar no Redmi Note 8 (ver `03`). Nenhuma mudança de código é necessária se o aparelho suportar.

## 7. Stream H.264 configurável (já existente)

**Arquivo:** `phone_net.c:340-406`

- `codec=h264` usa `x264enc tune=zerolatency speed-preset=ultrafast`.
- `codec=h265` usa `vah265enc` (não disponível no HD 2500).
- `bitrate_kbps` e `keyint` vêm da config.

**Status:** existente. Não alterar sem medir.

## 8. `appsrc max-buffers=3` (já existente)

**Arquivos:** `src/xrt/auxiliary/gstreamer/gst_sink.c`, patch `orig_patch/monado-phone/0005-...patch`

- Limita a fila do `appsrc` a 3 buffers.
- Evita crescimento ilimitado no lado GStreamer.

**Status:** existente. Não é a causa dos 3 GB.

## 9. Mudanças desta revisão

**Data:** 2026-12-04

**Código:** nenhuma alteração.

**Documentação:** criação de `deepseek-alt-rev/` com 8 arquivos:

- `00-LEIA-ME.md`
- `01-memoria-monado.md`
- `02-fps-e-desempenho.md`
- `03-6dof-arcore.md`
- `04-6dof-marcador-aruco.md`
- `05-6dof-pose-corporal.md`
- `06-mudancas-no-codigo.md`
- `07-medicao-e-validacao.md`

**Commit:** documentar no histórico com a mensagem usada (ex.: `docs: revisão de memória, FPS e 6DOF`).

## 10. Aplicação dos itens 1 e 2

**Data:** 2026-12-05
**Status:** aplicado em `orig_patch/monado-phone/0006-driver-free-per-frame-stream-command-buffers.patch`

O que foi aplicado (igual à proposta, com três ajustes):

- `phone_stream_entry.cmd` guarda o command buffer; a thread de readback o libera (com
  `vk_cmd_pool_lock`) logo depois de `vkWaitForFences` + `vkDestroyFence`.
- Falha em `vkEndCommandBuffer` **ou** em `vk_cmd_submit_locked` cai no mesmo caminho: libera o
  `cmd` (o lock do pool já está tomado, sem soltar e retomar), destrói o fence, devolve o frame.
- **Ajuste 1:** a proposta não restaurava `ps->scale_layout`, `ps->scale_access` e `wrap->layout`,
  que já foram atualizados durante a gravação; sem isso o próximo frame usaria um layout errado.
- **Ajuste 2:** se `vkEndCommandBuffer` falhar, o submit nem é tentado.
- **Ajuste 3:** em `stream_destroy()`, a proposta liberava fences e buffers possivelmente ainda em
  uso pela GPU; agora espera cada fence por até 1 s antes.

**Reverter:** remover o patch 0006 e rodar `./apply_patch.sh --reset && ./compile.sh monado`.

**Medição antes/depois:** pendente (curva de `VmRSS` de 10–15 min, seção correspondente em `07`).

## Template para mudanças futuras

~~~md
## N. Título curto

**Arquivo:** caminho:linha
**Status:** aplicado em AAAA-MM-DD (commit abc1234)
**Antes:**
```c
...
```
**Depois:**
```c
...
```
**Motivo:**
**Risco:**
**Reverter:**
**Medição antes/depois:**
~~~
