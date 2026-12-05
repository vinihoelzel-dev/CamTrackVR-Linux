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

## Resolução real do painel (fator decisivo)

O celular tem uma **tela paralela low cost** cujo painel nativo é ~**1582×756**. O Android, porém, reporta 1080×2340 e o app envia `screen 2260 1080` ao PC. Ou seja, a config atual renderiza e transmite **acima** da resolução que o painel consegue mostrar.

| Grandeza | Atual | Nativo do painel | Redução |
|---|---|---|---|
| Alvo/composição | 2260×1080 (2,44 MP) | 1582×756 (1,20 MP) | ~51% |
| Por olho (jogo) | 1130×1080 (1,22 MP) | 791×756 (0,60 MP) | ~51% |
| Scratch do Monado a 140% | 1582×1512 por olho (4,78 MP) | 791×756 por olho (1,20 MP) | ~75% |
| Stream | 1600×768 (1,23 MP) | 1582×756 (1,20 MP) | ~3% |

A proporção é idêntica (2260/1080 = 1582/756 = 2,0926), então **a óptica e o FOV não mudam**; é só uma escala uniforme de 0,7. O ganho grande está no alvo/composição e no render do jogo, não no stream.

> **Ressalva:** o ADB **não** expõe a resolução nativa do painel replacement; ele reporta 1080×2340. O valor 1582×756 é a informação do hardware/tela paralela. Antes de fixar `screen_scale=0.7`, faça o teste visual de `07-medicao-e-validacao.md` (texto fino em 1582×756 vs 2260×1080). Se não houver diferença, o painel está limitando; se 2260×1080 for mais nítido, o painel é 1080×2340 e a escala 0,7 não se aplica.

## Leitura do gargalo

O pipeline tem dois consumidores de GPU e dois de CPU:

| Recurso | Consumidor | Custo |
|---|---|---|
| GPU | VRChat (render dos olhos) | Alto; resolução recomendada por olho = `screen_w/2 × screen_h` = 1130×1080 (o painel só mostra 791×756) |
| GPU | Monado (passada de camadas/scratch + distorção) | Alto; por padrão roda a **140%** da resolução de cada olho (1582×1512 por olho, contra 791×756 nativos) |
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

### P0 — `XRT_COMPOSITOR_SCALE_PERCENTAGE=100` (sem código)

- **O que:** `comp_settings.c:34` define o default como **140**. O valor é aplicado em `comp_settings.c:175` e usado em `comp_compositor.c:1148-1152` para calcular `view_extents` a partir de `views[].display`.
- **Efeito com o alvo atual (2260×1080):** a passada de camadas/scratch renderiza 1582×1512 por olho (~4,8 MP), contra 791×756 nativos do painel — quase **4×** o necessário.
- **Efeito com o alvo nativo (1582×756):** 100% dá 791×756 por olho, exatamente o painel.
- **Teste:**
  ```bash
  export XRT_COMPOSITOR_SCALE_PERCENTAGE=100
  ./start.sh
  ```
  O `start.sh` herda o ambiente ao subir o `monado-service`.
- **Ganho esperado:** se a GPU for o limite, 100 pode dar +20–40%; combinado com o alvo nativo, o ganho é maior.
- **Risco:** baixo; é só uma variável de ambiente.
- **Observação:** não afeta a resolução que o VRChat recebe, só a passada interna do Monado.

### P0/P1 — `screen_scale=0.7` para casar com o painel (código)

- **Problema:** baixar `screen_w/screen_h` no `config.cfg` não gruda. O app envia `screen 2260 1080` no connect e o driver reescreve a config (`phone_net.c:196-212`).
- **Solução:** adicionar uma config `screen_scale` (default `1.0`) que multiplica `screen_w` e `screen_h` em `phone_hmd.c:363-371`, **antes** de preencher `screens[]` e `views[]`. Manter `screen_w_m`/`screen_h_m` (dimensões físicas) intactos.
- **Efeito:** alvo, composição, stream e render do jogo caem juntos para 1582×756; por olho, 791×756.
- **Config recomendada:**
  ```ini
  screen_scale=0.7
  stream_w=1582
  stream_h=756
  ```
  ```bash
  export XRT_COMPOSITOR_SCALE_PERCENTAGE=100
  ```
- **Ganho esperado:** ~51% menos pixels no alvo/jogo e ~75% menos no scratch; deve ser o maior ganho de FPS.
- **Risco:** médio; validar nitidez e alinhamento da distorção. A proporção é idêntica (2,0926), então FOV/óptica não mudam.
- **Esforço:** ~8 linhas + teste visual.

### P1 — `render_scale` (alternativa, só o jogo)

- **Quando usar:** se você quiser manter o alvo/stream em 2260×1080 e reduzir **apenas** a resolução que o VRChat recebe.
- **Solução:** multiplicar somente `views[].display.w_pixels/h_pixels` em `phone_hmd.c:375-376`.
- **Efeito:** `render_scale=0.7` → 791×756 por olho; o Monado continua compondo em 2260×1080.
- **Ganho:** grande no VRChat, mas não reduz a composição nem o stream; com o painel de 1582×756, `screen_scale` é a opção mais completa.
- **Risco:** médio; validar distorção e `calc_viewport_data` (o `viewport` não é escalado).

### P1 — Reduzir o stream (config)

- **O que:** com o alvo em 1582×756, usar `stream_w=1582`, `stream_h=756` (ou 1280×612 para mais economia); `bitrate_kbps` de 8000 para 4000–6000.
- **Efeito:** menos blit, menos readback, menos `videoconvert`/`videoscale`, menos x264, menos rede e menos decodificação no celular.
- **Ganho no FPS do jogo:** pequeno a moderado; o ganho maior é na fluidez do stream e na temperatura/bateria do celular.
- **Risco:** baixo; é config, mas exige reiniciar o Monado.
- **Observação:** o stream é criado uma vez em `phone_target.c:226`; não dá para mudar em runtime. Se `screen_scale=0.7` já reduziu o alvo para 1582×756, manter `stream` em 1600×768 estaria **upscalando** o blit — evitar.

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

- Baixar `screen_w/screen_h` no `config.cfg`: o app sobrescreve no próximo connect. Use `screen_scale` no driver.
- Aumentar `bitrate_kbps`: só melhora qualidade, não FPS.
- Trocar `codec=h265`: o caminho HEVC usa `vah265enc`, que não existe no HD 2500; quebra o stream.
- `XRT_COMPOSITOR_SCALE_PERCENTAGE` acima de 100: piora o FPS; o default 140 já é supersampling.
- Renderizar acima de 1582×756: o painel replacement não mostra mais que isso; é desperdício de GPU, CPU e rede.

## Estratégia de teste com HDD lento

O usuário indicou que o tempo de leitura do HDD pesa. Para minimizar reinícios:

1. **Sessão A — baseline (sem mudanças):** 5 min. Medir RSS, GPU, CPU e fps.
2. **Sessão B — P0 sem código:** `XRT_COMPOSITOR_SCALE_PERCENTAGE=100` **e** `stream_w/h=1582x756`; reiniciar Monado + VRChat **uma vez**. Medir 5 min. (O alvo ainda fica em 2260×1080; o stream já cai para o nativo.)
3. **Dentro da Sessão B:** testar mãos on/off (o processo de mãos é independente; não precisa reiniciar Monado/VRChat).
4. **Sessão C — código (leak + `screen_scale`):** aplicar o patch do leak e `screen_scale=0.7` no mesmo rebuild incremental; reiniciar Monado + VRChat. Medir 10–15 min para a curva de RSS **e** o FPS com alvo/jogo em 1582×756.
5. **Sessão D — `render_scale`:** só se a Sessão C não bastar ou se você quiser manter o alvo em 2260×1080; rebuild + reinício.

Cada reinício de VRChat no HDD é caro; agrupar mudanças por sessão é melhor do que uma variável por reinício.

## Impacto na experiência do usuário

- **Imediato (P0 sem código):** menos trabalho de GPU no Monado; imagem um pouco mais suave, porém mais fluida.
- **Curto prazo (P1):** alvo/jogo em 1582×756, que é o máximo que o painel replacement mostra; sem perda visual real, com menos stutter e celular mais frio.
- **Longo prazo (P0 leak):** sessões de 1 h+ sem degradação progressiva.
- **Trade-off:** como o painel é 1582×756, renderizar acima disso é desperdício; o ponto ideal é `screen_scale=0.7` + `SCALE_PERCENTAGE=100`. Se o texto ainda parecer borrado, testar `render_scale=0.8` mantendo o alvo nativo.
