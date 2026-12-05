# P0/P1 — FPS e desempenho

> **Prioridade:** P0 para as alavancas sem código; P1 para as que exigem patch.
> **Impacto na experiência:** jogo mais fluido, menos stutter, menor latência de movimento e sessões longas sem degradação.
> **Status:** diagnóstico e plano de testes; **nenhuma alteração aplicada**.
> **Arquivos relevantes:** `comp_settings.c`, `comp_compositor.c`, `phone_hmd.c`, `phone_net.c`, `phone_target.c`, `start.sh`.

## Sintoma

- VRChat em ~30 fps.
- Celular exibe ~57 fps, mas isso é o compositor repetindo frames, não o jogo renderizando mais rápido.
- GTX 750 Ti com p95 de uso ~93%.
- CPU de 4 núcleos disputada por VRChat, x264 e MediaPipe.

## Leitura do gargalo

O pipeline tem dois consumidores de GPU e dois de CPU:

| Recurso | Consumidor | Custo |
|---|---|---|
| GPU | VRChat (render dos olhos) | Alto; resolução recomendada por olho = `screen_w/2 × screen_h` = 1130×1080 |
| GPU | Monado (passada de camadas/scratch + distorção) | Alto; por padrão roda a **140%** da resolução de cada olho |
| CPU | `x264enc` + `videoconvert` + `videoscale` | Médio; ~1600×768 a 60 fps |
| CPU | MediaPipe Hands no PC | ~0,9 núcleo |
| CPU | VRChat | Alto; 1–2 threads principais |

Com 4 núcleos, qualquer combinação de x264 + MediaPipe + VRChat satura a CPU. Na GPU, a 750 Ti precisa renderizar o jogo **e** a passada de composição do Monado.

## Alavancas, em ordem de prioridade

### P0 — Corrigir o vazamento de memória

- **O que:** ver `01-memoria-monado.md`.
- **Ganho esperado:** indireto, mas importante. Com 3 GB de RSS, o sistema entra em swap e o FPS cai ao longo da sessão.
- **Risco:** baixo.
- **Esforço:** ~10 linhas.

### P0 — `XRT_COMPOSITOR_SCALE_PERCENTAGE` (sem código)

- **O que:** `comp_settings.c:34` define o default como **140**. O valor é aplicado em `comp_settings.c:175` e usado em `comp_compositor.c:1148-1152` para calcular `view_extents` a partir de `views[].display`.
- **Efeito:** a passada de camadas/scratch do Monado renderiza a 1,4× da resolução de cada olho (1130×1080 → 1582×1512 por olho; ~4,8 MP no total).
- **Teste:**
  ```bash
  export XRT_COMPOSITOR_SCALE_PERCENTAGE=100   # ou 70
  ./start.sh
  ```
  O `start.sh` herda o ambiente ao subir o `monado-service`.
- **Ganho esperado:** se a GPU for o limite, 100 pode dar +20–40%; 70 dá mais, com perda de nitidez.
- **Risco:** baixo; é só uma variável de ambiente.
- **Observação:** não afeta a resolução que o VRChat recebe, só a passada interna do Monado.

### P1 — `render_scale` para a resolução do jogo (código)

- **Problema:** baixar `screen_w/screen_h` no `config.cfg` não gruda. O app envia `screen W H` no connect e o driver reescreve a config (`phone_net.c:196-212`).
- **Solução:** adicionar uma config `render_scale` (default `1.0`) que multiplica **apenas** `views[].display.w_pixels/h_pixels` em `phone_hmd.c:375-376`, mantendo `screens[]` para o alvo e o stream.
- **Efeito:** o VRChat recebe uma resolução recomendada menor; o Monado continua compondo e transmitindo no tamanho real da tela do celular.
- **Exemplo:** `render_scale=0.7` → 791×756 por olho em vez de 1130×1080 (~49% dos pixels).
- **Ganho esperado:** grande se o VRChat for GPU-bound.
- **Risco:** médio; precisa validar que a distorção e o `calc_viewport_data` continuam corretos (o `viewport` não é escalado, só o `display`).
- **Esforço:** 5–10 linhas + teste visual.

### P1 — Reduzir o stream (config)

- **O que:** `stream_w/h` de 1600×768 para 1280×720 ou 1280×600; `bitrate_kbps` de 8000 para 4000–6000.
- **Efeito:** menos blit, menos readback, menos `videoconvert`/`videoscale`, menos x264, menos rede e menos decodificação no celular.
- **Ganho no FPS do jogo:** pequeno a moderado; o ganho maior é na fluidez do stream e na temperatura/bateria do celular.
- **Risco:** baixo; é config, mas exige reiniciar o Monado.
- **Observação:** o stream é criado uma vez em `phone_target.c:226`; não dá para mudar em runtime.

### P1 — Tracking de mãos

- **O que:** o pipeline de mãos no PC usa 640×360, 30 fps, delegate CPU, até 2 mãos, e consome ~0,9 núcleo.
- **Teste:** desligar as mãos em uma rodada para isolar o custo.
- **Ganho esperado:** até ~1 núcleo livre, o que pode destravar o VRChat em cenas CPU-bound.
- **Risco:** baixo para o teste; o usuário perde as mãos durante a rodada.
- **Alternativas:** reduzir para 480×270, 15–20 fps, ou `--num-hands 1`.

### P1 — Configurações do VRChat

- **O que:** preset de qualidade baixo, espelhos desligados, MSAA off, distância de sombra curta, avatar culling agressivo.
- **Ganho esperado:** grande e gratuito, especialmente em mundos com muitos avatares.
- **Risco:** nenhum para o código.

### P2 — NVENC (descartado nesta revisão)

- **Situação:** o plugin `libgstnvcodec.so` existe, mas não inicializa porque falta `libnvrtc.so` (CUDA toolkit). `nvh264enc` não aparece no `gst-inspect-1.0`.
- **Alternativa VA-API:** o Intel HD 2500 não tem encoder H.264; só decode. Não resolve.
- **Decisão do usuário:** evitar pacote pesado. Portanto, **não instalar CUDA** nesta rodada.
- **Consequência:** o x264 continua na CPU; compensar com stream menor e/ou mãos mais leves.

### P2 — Pacing e present mode

- **O que:** `XRT_COMPOSITOR_PRESENT_MODE` (default `fifo`) e a taxa nominal de 60 Hz.
- **Efeito:** principalmente latência/frame pacing, não FPS médio.
- **Risco:** baixo para testar, mas pode piorar tearing.
- **Prioridade:** só depois das alavancas acima.

## O que **não** resolve

- Baixar `screen_w/screen_h` no `config.cfg`: o app sobrescreve no próximo connect.
- Aumentar `bitrate_kbps`: só melhora qualidade, não FPS.
- Trocar `codec=h265`: o caminho HEVC usa `vah265enc`, que não existe no HD 2500; quebra o stream.
- `XRT_COMPOSITOR_SCALE_PERCENTAGE` acima de 100: piora o FPS; o default 140 já é supersampling.

## Estratégia de teste com HDD lento

O usuário indicou que o tempo de leitura do HDD pesa. Para minimizar reinícios:

1. **Sessão A — baseline (sem mudanças):** 5 min. Medir RSS, GPU, CPU e fps.
2. **Sessão B — P0 sem código:** aplicar `XRT_COMPOSITOR_SCALE_PERCENTAGE=100` **e** `stream_w/h=1280x720` de uma vez; reiniciar Monado + VRChat **uma vez**. Medir 5 min.
3. **Dentro da Sessão B:** testar mãos on/off (o processo de mãos é independente; não precisa reiniciar Monado/VRChat).
4. **Sessão C — patch do leak:** rebuild incremental (só `phone_stream.c`), reiniciar Monado + VRChat. Medir 10–15 min para a curva de RSS.
5. **Sessão D — `render_scale`:** só se as anteriores não bastarem; rebuild + reinício.

Cada reinício de VRChat no HDD é caro; agrupar mudanças por sessão é melhor do que uma variável por reinício.

## Impacto na experiência do usuário

- **Imediato (P0 sem código):** menos trabalho de GPU no Monado; imagem um pouco mais suave, porém mais fluida.
- **Curto prazo (P1):** jogo em resolução menor, porém estável; menos stutter; celular mais frio e com menos drops.
- **Longo prazo (P0 leak):** sessões de 1 h+ sem degradação progressiva.
- **Trade-off:** reduzir resolução demais deixa o texto do VRChat borrado. O ponto ideal provavelmente é `SCALE_PERCENTAGE=100` + `render_scale` entre 0,8 e 0,9, não 70.
