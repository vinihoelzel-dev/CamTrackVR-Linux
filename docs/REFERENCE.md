# Referência técnica, medições e histórico

> **Atualizado em 2026-12-23.** Este documento preserva medições, decisões,
> diagnósticos e o conteúdo ainda relevante dos documentos antigos que foram
> consolidados em `docs/`. Estado corrente: [STATE.md](STATE.md); arquitetura:
> [ARCHITECTURE.md](ARCHITECTURE.md); plano: [ROADMAP.md](ROADMAP.md).
>
> Nada aqui é instrução de instalação. Valores antigos são registros datados,
> não necessariamente a configuração atual.

## A. Documentos substituídos

| Documento antigo | Onde o conteúdo foi preservado |
|---|---|
| `future.md` | §B (medições), §D (mãos), §E (decisões), [ROADMAP.md](ROADMAP.md) §5–§7 |
| `hands-phone.md` | §D |
| `Não_toque_antigo.md` | §F |
| `deepseek-alt-rev/00-LEIA-ME.md` | §B, §H |
| `deepseek-alt-rev/01-memoria-monado.md` | §B, §C, §E |
| `deepseek-alt-rev/02-fps-e-desempenho.md` | §B, §C, §E |
| `deepseek-alt-rev/03-6dof-arcore.md` | [ROADMAP.md](ROADMAP.md) §5, §H |
| `deepseek-alt-rev/04-6dof-marcador-aruco.md` | [ROADMAP.md](ROADMAP.md) §5 |
| `deepseek-alt-rev/05-6dof-pose-corporal.md` | [ROADMAP.md](ROADMAP.md) §5 |
| `deepseek-alt-rev/06-mudancas-no-codigo.md` | §E (patches aplicados) |
| `deepseek-alt-rev/07-medicao-e-validacao.md` | §C |
| `docs/ALVR_ANALYSIS.md` | §E |
| `docs/ALVR_LINUX_CAPTURE_DEEP_DIVE.md` | §E |
| `docs/HAND_TRACKING_STATUS.md` | §F |
| `docs/PHONE_HMD_ARCHITECTURE.md` | §F |
| `docs/TECHNICAL_REPORT.md` | §F, §G |
| `docs/VIDEO_DECISION.md` | §E |
| `docs/VIDEO_PIPELINE_STAGE1_BLOCKER.md` | §E |

## B. Medições

### B.1 Hardware e ambiente de referência

- CPU Intel Core i5-3570 (4 núcleos, 3,4 GHz), 12 GB de RAM.
- GPU NVIDIA GTX 750 Ti, 2 GB, driver proprietário (550/580 em datas
  diferentes; o estado atual usa o 580).
- Sessão X11 com a Intel HD Graphics 2500 como renderer OpenGL da sessão e a
  NVIDIA como GPU do monitor HDMI.
- Celular Redmi Note 8 com tela replacement, ROM PixelOS Android 17.
- Headset Shinecon G06.
- GStreamer 1.28.9; OpenCV 5.1.0; MediaPipe 0.10.35.

### B.2 Resolução do painel

| Origem | Valor |
|---|---|
| Painel físico da tela replacement | ~**1582 × 756** (informado pelo usuário; não exposto pelo ADB) |
| Android (`wm size`, `dumpsys display`) | 1080 × 2340, 60 Hz, 440 dpi |
| Área do app em `reverseLandscape` | 2260 × 1080 (2340 − 80 px do cutout) |
| `ro.device.display_resolution` | `6.3" IPS LCD 1080x2340` |

A proporção é a mesma (2,0926): 1582/756 = 2260/1080. Se o painel realmente for
1582×756, a config renderiza ~1,8× mais pixels que o necessário. O teste visual
com texto fino continua pendente (CT-18).

### B.3 Sessão de referência no VRChat (60 s, VRChat aberto)

Comparação registrada antes/depois de subir o stream de 1280×720@4000 kbps para
1600×768@8000 kbps e as mãos de ~10 para ~15 fps:

| Métrica | Antes | Depois |
|---|---|---|
| CPU total | ~55% | ~64% |
| GPU (GTX 750 Ti) | ~74% (p95 78%) | ~80% (p95 93%) — recurso mais apertado |
| `monado-service` | ~0,5 núcleo | ~0,7 núcleo |
| Serviço de mãos | ~0,7 núcleo, ~10 fps | ~0,9 núcleo, ~15 fps |
| Rede PC→celular | ~4,3 Mbit/s | ~8,5 Mbit/s |
| Vídeo decodificado no celular (tela a 60 Hz) | 50 fps (p5 45) | **57 fps (p5 47)** |

O fps interno do jogo não foi medido; o contador do VRChat marcou 31 numa
captura. A GPU varia com a cena: em duas medições deu 80% (p95 93%) e 57%
(p95 67%).

### B.4 Configuração usada nas medições

- `stream 1600×768`, `bitrate_kbps=8000` (medição antiga), `keyint=30`.
- Padrões do `start.sh perf` na época: comp 90, scale 0.90, 60 Hz,
  18000 kbit/s, deblock `0,0`. O usuário usou comp 110 / scale 1.0 em sessões.
- `XRT_COMPOSITOR_SCALE_PERCENTAGE` do Monado puro: 140.

### B.5 Mãos no PC

- Celular → JPEG UDP 5505: encode por software **30,3 ms/frame** a 864×480;
  18–25 kB/frame; 2,2–3,0 Mbit/s a 12–15 fps.
- PC: decode JPEG 1,9 ms + MediaPipe 44–60 ms/frame.
- O caminho PC foi validado com 1835 frames sem travar a câmera, ~10–15 fps,
  landmarks no `hello_xr` e uso no VRChat.
- Primeira gravação real (só Pose, 107 s, C270 a 640×360): 0,45 núcleo, 289 MB,
  inferência de 25 ms, ~15 amostras/s, tremor de pulso ~0,7 cm; quadril fora do
  quadro em ~78% do tempo. O trace das mãos não foi gerado nessa sessão.

### B.6 Mãos no celular (2026-12-16, 01:00–01:03)

Câmera 20 em 640×360, sem cliente OpenXR, ADB por Wi-Fi; 60 amostras em 159 s.

| Métrica | Valor |
|---|---|
| Taxa para o MediaPipe | **8,73 fps** (34 janelas de 5 s, todas 8,7) |
| Inferência implícita | ~115 ms/frame |
| CPU do app | 136–166%, média **146%** |
| CPU (`cpu-1-0-lowf`) | 57,0 → **71,2 °C**, média 62,5 |
| GPU (`gpu-usr`) | 52,8 → 59,3 °C |
| Câmera (`camera-usr`) | 52,8 → 58,3 °C |
| Display (`display-usr`) | 50,9 → 55,8 °C |
| Bateria | 34,2 → 36,5 °C (sem carregar) |

Baseline ocioso no mesmo dia: CPU 37,7/39,6 °C, GPU 36,7 °C, câmera 34,7 °C,
display 37,0 °C, bateria 29,5 °C.

Contra o caminho PC: 12–15 fps e 0,9 núcleo **no PC**; o pico de 54,5 °C no
celular foi medido na instalação/dexopt, não numa sessão instrumentada do
caminho PC. Ou seja, o custo mudou de máquina para o lado com menos folga
térmica.

### B.7 Memória do `monado-service`

- Antes do patch 0006: ~3 GB de RSS em sessões longas, com crescimento
  aparentemente linear no tempo.
- Causa: um `VkCommandBuffer` alocado por frame no pool `TRANSIENT` e nunca
  liberado (fence esperado, command buffer esquecido).
- Estimativa: 60 alocações/s × 30 min ≈ 108 mil buffers; 3 GB / 108 mil ≈ 28 kB
  por buffer.
- Depois do patch: sessão de > 1 h com ~118 MB estáveis. A curva formal de
  `VmRSS` de 10–15 min continua pendente.

### B.8 Mãos + Pose na mesma sessão (2026-12-05)

- O celular perdeu cada mão em 56–66% do tempo; o Pose cobriu ~95% disso; os
  dois juntos perderam a mão só ~3% do tempo.
- Tremor: Pose 0,7 cm; celular 0,7–0,8 cm.
- Discordâncias de esquerda/direita: 7,5%, só com as mãos a menos de ~5 cm uma
  da outra (não são trocas reais).
- Sessão anterior com as duas fontes (175 s): o celular perdeu cada mão em
  ~74% do tempo; 96% de concordância esquerda/direita; tremor ~0,8 cm nos dois.
- Sessão 2 com `--rotate 270`: corpo inteiro no quadro; o Pose cobriu ~95% do
  tempo em que o celular perdeu a mão; os dois juntos perderam só ~3%.

### B.9 Mãos: teto no celular e benchmark no PC (2026-12-23/24)

Investigação do teto no Redmi Note 8 (APK isolado `org.tom.handbench`, câmera
20, GPU delegate confirmado):

- `IMAGE` síncrono: ~151 ms/frame (~6 fps), CPU ~41%; `LIVE_STREAM`: ~6,9–7,6
  resultados/s, latência ~179–184 ms; `VIDEO` com mão em quadro: ~149–151 ms
  (~6,08 fps). Uma medição inicial de 80 ms/10,9 fps tinha 0/231 quadros com
  mão e foi descartada.
- Delegate CPU/XNNPACK: ~176 ms/frame. Clamp para 320×240, conversão YUV→RGBA
  otimizada, reuso de buffer e `convert_every`: melhores em CPU/temperatura/
  latência, sem ganho de FPS. `tasks-vision:1.0.0` exige RGBA (YUV direto falha).
- App completo com conversão otimizada (320×240, GPU): ~8,3 resultados/s,
  latência ~144 ms, CPU ~86%.
- Conclusão: o teto de ~6–8 resultados/s é do grafo MediaPipe/aparelho, não de
  rede, resolução ou sincronização. Decisão: usar **mãos no PC**; modo celular
  fica experimental.

Benchmark no PC (i5-3570, 11 GB RAM, GTX 750 Ti 2 GB; pipeline real via UDP
PHF1 com JPEG 640×360 a 30 fps e imagem de 2 mãos):

| Etapa / modo | Resultado |
|---|---|
| Decode JPEG | ~1,0 ms/frame |
| Inferência CPU isolada | ~55 ms mediana, ~17,5 fps, ~1 core, 252 MB |
| Inferência GPU isolada | ~11,5 ms mediana, ~86 fps, 305 MB |
| Pipeline CPU | 18,1 fps (~51 ms/frame), 101% de 1 core, 255 MB, 0 erros |
| Pipeline GPU | 29,0 fps (teto dos 30 fps injetados), 47% de 1 core, ~31% da GPU, 264 MB, 0 erros |

Rodada curta posterior só em CPU (2026-12-26, com carga de fundo): 11,8 fps,
inferência ~79 ms, ~98% de 1 core, 255,6 MB, 0 erros — pior que a medição
longa, mostrando sensibilidade a carga/frequência da máquina. O delegate GPU
exige `--delegate gpu` e as variáveis Prime
(`__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia`); sem elas a
inicialização cai silenciosamente para CPU. O launcher agora aplica ambos via
`./start.sh hands-delegate gpu` + `./start.sh restart-hands` (com `cpu`, não
exporta as variáveis Prime). Medição curta em 2026-12-26 com VRChat aberto e
envio do celular em ~15 fps: `delegate=gpu` na GTX 750 Ti (OpenGL ES 3.2),
inferência ~7,6–36 ms contra ~63–78 ms em CPU, processo em ~28,6% de um núcleo,
RSS ~328 MB, `errors=0/0/0`; o pipeline ficou no teto de ~15 fps do celular.
A webcam local desta máquina lê ~13 fps em 640×480.

Artefatos preservados (fora do git, em `bin/`):
`bin/hand_bench_artifacts/` (projeto isolado, APK `org.tom.handbench`, logs,
tabelas, `experiment.diff`, `pc_hand_bench/`) e os APKs de teste/estável em
`bin/`. O fonte do fork foi restaurado ao estado sem o experimento; o APK de
teste só é reproduzível aplicando `experiment.diff`, e `./compile.sh app`
sobrescreve `bin/MonadoPhone-camtrackvr.apk` com a build sem as otimizações.

### B.10 Instrumentação e gargalo (2026-12-26)

Sessão real com VRChat + Monado + mãos em GPU (GTX 750 Ti), sem mudar
pipeline/gestos/CT-16. O APK instrumentado (log `video stats` a cada 5 s no
`MonadoDriver`) foi instalado com `adb install -r`; o serviço de mãos passou a
gravar por linha em `hands.log` as métricas de inferência/decode/frame/p95,
intervalo entre frames aceitos na 5505 (`janela rolante de 60 s`) e contadores
de perda/troca de slot.

Janela combinada de 60 s (2026-12-26, 12:53:33–12:54:39; vídeo/decode em
12:53:36.361–12:54:36.377 = 60,016 s; 30 linhas de `hands.log`, 882 frames):

| Fonte | Métrica | Valor (60 s) |
|---|---|---|
| Mãos (PC) | fps | 15,3 média; mediana 15,1 (p5 14,9; p95 15,8) |
| Mãos (PC) | frame time | 14,2 ms médio; p95 23,0 ms |
| Mãos (PC) | inferência GPU | 10,8 ms médio; p95 20,7 ms (inferência total: mediana 10,1 ms, p95 18,4 ms) |
| Mãos (PC) | decode JPEG | 1,17 ms médio; p95 1,75 ms |
| Mãos (PC) | intervalo 5505 | 66,6 ms; p95 80,3 ms (~15,1 fps) |
| Mãos (PC) | slots / erros | 0 perdas e 0 trocas no período; erros 0/0/0 |
| MonadoDriver | resolução | 1600×768 |
| MonadoDriver | fps do stream | 60,0 fps (3601/60,016 s; config 60 Hz) |
| MonadoDriver | bitrate | 18,22 Mbit/s (17,22–19,14; rede 18,8 Mbit/s mediana) |
| MonadoDriver | quadros | 3601 recebidos; 3600 decodificados; 1 dropped; 0 lost |
| Celular | LensRenderer | available 41,7 fps; updates/draws 60,0 fps; 0 stalls |
| Sistema | carga | CPU 47,8% total; Monado 80,6% de 1 núcleo; VRChat 60,8%; mãos 20,6%; GPU 55,0% |

Comandos/evidências: `./.venv/bin/python tools/measure_bottleneck.py --seconds
60 --phone-ip 192.168.18.149 --adb`, `adb logcat -v time` filtrado por
`MonadoDriver`/`PhoneFrameSender` e `hands.log`; capturas brutas temporárias em
`/tmp/opencode/measure_60s_final.txt` e `/tmp/opencode/final60_logcat.txt`.
O `PhoneFrameSender` registrou 838 frames em 55,276 s = **15,16 fps**, 640×360
q=50, JPEG ~9,36 kB, conversão ~25,0 ms/frame.

**Gargalos, do maior para o menor:**

1. **Taxa de atualização das mãos (~15,2 fps)** — maior gargalo funcional e
   único com folga clara no PC. A câmera 20 escolhe a faixa AE `[30,30]` e
   entrega ~30 fps; o gate do `PhoneFrameSender` usa intervalo alvo de 20 fps
   (`50 ms`) com tolerância `0,8` (`40 ms`), então rejeita o frame de 33,3 ms e
   aceita um a cada dois (~15 fps). Evidência: 15,16 fps medidos no envio,
   15,3 fps no PC, conversão 25 ms (cabe 20–30 fps), frame do PC 14,2 ms
   médio/p95 23,0 ms, GPU 55% e mãos em 20,6% de 1 núcleo.
2. **Pressão de CPU em um núcleo no Monado/vídeo** — `monado-service` em 80,6%
   de 1 núcleo (`xr_src` ~23%, quatro threads `queue0:src` ~11% cada), mas CPU
   total 47,8% em 4 núcleos e GPU 55%; não está saturado e entrega 60 fps.
3. **Decoder/stream de vídeo** — 60,0 fps, 1 drop por `decoder behind` em 3601
   quadros (0,028%), 0 perdas RTP, draws/updates do celular a 60 fps e nenhum
   aviso `video stalled`. O `available` do LensRenderer (~41,7 fps) ficou abaixo
   do decode, mas não houve stall nem queda de `updates`/`draws`; não é o limite
   atual.

**Recomendação única:** substituir o gate fixo de `PhoneFrameSender` por um
agendador por deadline/acumulador (`nextDue += 1e9 / handFrameFps`, aceitando o
primeiro frame da câmera após o deadline) para honrar os 20 fps configurados
sobre a câmera de 30 fps. Ganho esperado: **~15,2 → ~20 fps (+32%)** e intervalo
5505 **66 → 50 ms (-24%)**, com o pipeline do PC ainda abaixo de 50 ms por frame
e a conversão do celular em ~25 ms (< 50 ms). Se depois subir a meta para 30 fps,
a conversão de ~25 ms fica próxima do período de 33,3 ms e precisa ser medida
antes.

Limitações: o `recv_interval` original usava deque cumulativo e ficou poluído
por uma pausa anterior do app em background; após limitar a estatística a 60 s,
o valor estável medido em 12:56:10–12:57:30 foi 66,6 ms (p95 80,3 ms), coerente
com os 15,1 fps. Nessa janela seguinte o VRChat já tinha saído (12:55:45) e o
stream de vídeo não estava ativo, então CPU/GPU/vídeo da tabela são da captura
de 12:53. Temperatura do celular e sessão longa continuam não validadas.

### B.11 Pacing por deadline e A/B 20/30 fps (2026-12-26)

Implementado após a recomendação de B.10, sem alterar gestos, pipeline do PC ou
CT-16:

- `FramePacer.kt`: agenda por deadline (`nextDeadline += período`); se o atraso
  passar de um período, reancora no frame atual sem rajada de catch-up;
  tolerância de `período/4` para jitter de callback da câmera.
- `PhoneFrameSender.kt`: substituiu o gate fixo `intervalo * 8/10` por
  `FramePacer(Settings.handFrameFps)`, recriado no `start()`.
- `FramePacerTest.kt`: 3 testes JUnit — 20 fps sobre 30 fps entrega 600/900
  frames, 30 fps aceita todos os 300/300 frames e pausa de 1 s não gera burst.
- Patches exportados para `orig_patch/monado-phone/`:
  `0016-android-instrument-video-stream-stats.patch` (log `video stats` no
  `MonadoDriver`) e `0017-android-deadline-based-hand-frame-pacing.patch`
  (`FramePacer`, `PhoneFrameSender`, `FramePacerTest`). A série 0001–0017,
  aplicada em clone limpo a partir de `b7c244ef1`, confere com o fork; o fork
  continua deliberadamente sujo e nada foi commitado.

Capturas de 60 s com VRChat + Monado + mãos em GPU, celular na câmera 20
(640×360, JPEG q=50), delegate GPU, `measure_bottleneck.py --seconds 60
--phone-ip 192.168.18.149 --adb`, logcat filtrado em fluxo contínuo
(`MonadoDriver`, `PhoneFrameSender`, `LensRenderer`) e amostras térmicas via
ADB a cada 5–10 s:

- **20 fps:** 13:17:02–13:18:07; vídeo 13:17:06.487–13:18:06.551; envio
  13:17:03.441–13:18:03.803.
- **30 fps:** 13:20:10–13:21:16; vídeo 13:20:12.602–13:21:12.670; envio
  13:20:13.325–13:21:13.482. Só `hand_frame_fps` foi alterado via
  SharedPreferences com `run-as`, com o app reiniciado; a chave foi removida
  depois para restaurar o padrão 20 fps.
- **Baseline:** captura de 12:53 de B.10 (sem registro térmico do celular).

| Métrica (60 s) | Baseline (15 fps) | 20 fps | 30 fps |
|---|---|---|---|
| fps das mãos (média / mediana; p5–p95) | 15,3 / 15,1; 14,9–15,8 | 19,97 / 19,90; 19,6–20,7 | 29,45 / 29,80; 27,6–30,6 |
| fps do envio no celular | 15,16 | 20,00 | 29,47 |
| intervalo 5505 (médio / p95) | 66,6 / 80,3 ms | 50,08 / 73,0 ms | 33,97 / 53,4 ms |
| frame time PC (médio / p95) | 14,2 / 23,0 ms | 16,94 / 30,7 ms | 12,82 / 20,7 ms |
| inferência GPU (média / p95) | 10,75 / 20,65 ms | 9,87 / 28,1 ms | 11,27 / 19,0 ms |
| decode JPEG (médio / p95) | 1,17 / 1,75 ms | 1,07 / 1,50 ms | 1,13 / 1,30 ms |
| slots (Δ perdas/trocas) | 0/0 | 0/0 (cumulativo 10/41 estável) | 0/0 (cumulativo 10/41 estável) |
| stream do MonadoDriver | 1600×768, 60,0 fps, 18,22 Mbit/s | 1600×768, 60,0 fps, 18,22 Mbit/s | 1600×768, 60,02 fps, 18,23 Mbit/s |
| quadros / drops / lost no período | 3601 / 1 (0,028%) / 0 | 3604 / 3 (0,083%) / 0 | 3604 / 7 (0,194%) / 0 |
| conversão do celular (média; faixa) | 25,0 ms | 25,2 ms (24,5–26,0) | 25,5 ms (24,7–28,2) |
| JPEG médio | 9,36 kB | 10,04 kB | 10,25 kB |
| CPU total / Monado / mãos / GPU | 47,8% / 80,6% / 20,6% / 55,0% | 49,0% / 83,9% / 27,5% / 60,0% | 52,1% / 84,2% / 39,5% / 63,0% |
| LensRenderer available / updates / draws | 41,7 / 60,0 / 60,0 fps | 46,6 / 59,9 / 59,9 fps | 40,4 / 60,0 / 60,0 fps |
| avisos `video stalled` | 0 | 0 | 0 |
| temperatura bateria (faixa / média) | não registrada | 42,2–42,5 °C / 42,3 °C | 43,1–43,4 °C / 43,3 °C |
| picos câmera / CPU / GPU / xo | — | 64,8 / 76,4 / 64,1 / 52,8 °C | 67,4 / 80,9 / 65,4 / 53,8 °C |

**Critérios de aceite (20 fps):** 19,97 fps (faixa pedida 19–21) ✓; intervalo
médio 50,08 ms (48–52 ms) ✓; slots sem perda/troca (Δ 0/0) ✓; drops
3/3604 = 0,083% (< 0,1%) ✓; temperatura registrada ✓.

**Recomendação:** manter **20 fps** como padrão (já é o default do app e foi
restaurado no celular). Ele cumpre a meta com folga de taxa e de intervalo,
mantém drops abaixo de 0,1%, usa menos CPU/GPU e aquece menos o celular. O
teste de 30 fps entrega ~29,5 fps (não 30 cheios), mas o custo sobe (mãos 39,5%
vs 27,5% de 1 núcleo; CPU total 52,1% vs 49,0%; GPU 63% vs 60%), a bateria fica
~0,9 °C mais quente e os drops de vídeo passam de 0,083% para 0,194% (~2,3×),
acima do critério de 0,1%; além disso a conversão de 25,5 ms fica a ~7,8 ms do
período de 33,3 ms. Só vale subir a meta padrão depois de reduzir a conversão
do celular ou o custo de decode.

**Limitações:** o A/B térmico foi sequencial, sem pausa de resfriamento, então
o cenário de 30 fps partiu ~0,9 °C mais quente; a temperatura de baseline não
foi coletada. O ADB desconectou às 13:13:07 e voltou às 13:15:29 durante a
primeira tentativa de 20 fps (que registrou 40,6–41,0 °C de bateria), por isso
a captura limpa de 20 fps foi refeita às 13:17. Os contadores cumulativos de
slots 10/41 vieram de atividade anterior (13:13–13:16) e ficaram constantes nas
duas janelas medidas. O drop de 20 fps (0,083%) está próximo do limite de 0,1%
em 60 s; sessões longas e soak térmico continuam não validados.

Validação: `./test.sh -o addopts='' -q` → **153 passed**; `./gradlew
:app:testDebugUnitTest` → **21 testes, 0 falhas** (`FramePacerTest` 3/0, 5
suítes); `./compile.sh app`, `bash -n start.sh`, `git diff --check`,
`git -C third_party/monado-phone diff --check` e aplicação da série 0001–0017
em clone temporário OK.

## C. Diagnóstico e medição

### C.1 Curva de RSS do Monado

```bash
pid=$(pgrep -f monado-service | head -1)
while true; do
  ts=$(date +%H:%M:%S)
  rss=$(awk '/VmRSS/{print $2}' /proc/$pid/status 2>/dev/null)
  hwm=$(awk '/VmHWM/{print $2}' /proc/$pid/status 2>/dev/null)
  fds=$(ls /proc/$pid/fd 2>/dev/null | wc -l)
  echo "$ts rss_kb=$rss hwm_kb=$hwm fds=$fds"
  sleep 10
done
```

Critério de aceite: RSS no fim próximo do início (ex.: < 500 MB), sem
crescimento monotônico por mais de 15 min, FDs estáveis.

### C.2 Gargalo

```bash
python tools/measure_bottleneck.py --seconds 60 --phone-ip IP_DO_CELULAR --adb
nvidia-smi dmon -s um -d 1
pidstat -t -p $(pgrep -f monado-service | head -1) 5
pidstat -p $(pgrep -f VRChat | head -1) 5
top -H -b -n 1 | head -30
```

| Sinal | Conclusão |
|---|---|
| GPU ~95–100% e CPU < 80% | GPU-bound → reduzir resolução (`comp`, `scale`, `render_scale`) |
| GPU < 80% e CPU ~100% | CPU-bound → mãos, x264, ajustes do VRChat |
| GPU ~100% e CPU ~100% | os dois → atacar resolução **e** mãos/x264 |
| GPU baixa, CPU baixa, fps baixo | pacing/driver/limite do jogo |

O celular mostra o fps do stream (o compositor repete frames), não o fps do
jogo. Use o contador do VRChat e anote manualmente.

### C.3 Matriz de testes com poucos reinícios

O HDD lento torna cada reinício caro; agrupe mudanças.

- **A — baseline (5 min):** config atual, mãos ligadas; RSS, GPU, CPU, fps.
- **B — sem código (5 min):** `XRT_COMPOSITOR_SCALE_PERCENTAGE=100` e
  `stream 1582×756`; reinicie Monado + VRChat uma vez; dentro da sessão, 2 min
  com mãos e 2 min sem.
- **C — código (10–15 min):** leak + `screen_scale=0.7`; reinicie; medir RSS e
  fps.
- **D — `render_scale`:** só se C não bastar.
- **E — 6DOF:** ARCore (5 min); se falhar, ArUco (10 min).

Critérios de aceite: leak estável (< 10% de crescimento em 15 min); FPS ≥ 20%
de ganho em pelo menos uma alavanca; texto legível; 6DOF ARCore com `tx/ty/tz`
variando; marcador com erro < 5 cm a 2 m e jitter < 1 cm; 15 min sem crash.

### C.4 Diagnóstico OpenVR/xrizer

```bash
.venv/bin/python tools/probe_openvr_compat.py --runtime-json bin/openxr_monado-dev.json
```

Não inicia SteamVR nem jogos e não altera runtime/registro. Ele confirma apenas
se runtime Monado, `monado-service` e xrizer/OpenComposite foram encontrados;
não prova compatibilidade de um jogo específico.

Em 2026-12-26, no openSUSE Tumbleweed, o VRChat abriu em modo desktop com
`Could not initialize OpenVR. Error code: Init_PathRegistryNotFound` no
`output_log`. O Proton Experimental (`setup_openvr_paths`) procura
`openvrpaths.vrpath` em `$XDG_CONFIG_HOME/openvr/` ou
`~/.config/openvr/`, mas a instalação limpa não tinha
`~/.config/openvr/openvrpaths.vrpath`; o registro isolado do xrizer existe em
`~/.local/share/camtrackvr/compat/xrizer/openvr_config/openvr/openvrpaths.vrpath`.
A linha de `launch-options` passou a exportar
`XDG_CONFIG_HOME="$HOME/.local/share/camtrackvr/compat/xrizer/openvr_config"`.
O prompt de administrador antes do jogo era do GameMode do openSUSE
(`[run0] /usr/libexec/cpugovctl set performance` e
`procsysctl split_lock_mitigate 0`), sem relação com o erro do runtime.

## D. Mãos no celular

Conteúdo consolidado de `hands-phone.md` e de `future.md` §1. **Decisão atual
(2026-12-24):** a migração está suspensa; mãos no PC é o caminho principal e o
modo no celular fica experimental. Evidências em §B.9.

### D.1 Objetivo

Tirar a inferência de mãos do PC. O serviço em Python custa ~0,9 núcleo do
i5-3570 (~22% de 4 núcleos), com CPU total ~64%; a meta é ~42% sem perder as
correções existentes (troca de mão, suavização, calibração).

Ganhos esperados: 0,85–0,9 núcleo liberado; rede celular→PC de 2,2–3,0 Mbit/s
para 0,06–0,12 Mbit/s (261 B/mão; 513 B com duas mãos); menos 30,3 ms de encode
JPEG + 1,9 ms de decode + 44–60 ms de inferência no i5 (que passa para a GPU
Adreno 610, a medir). O saldo térmico do celular é incerto.

### D.2 O que existe no celular

- `HandTracker.kt`: MediaPipe Hand Landmarker, `Delegate.GPU`,
  `RunningMode.LIVE_STREAM`.
- `Camera2HandSource.kt`: câmera 20 (AUX), alvo 640×360, gate de 30 fps,
  conversão YUV→RGBA por software, `detectAsync` por frame aceito.
- `MonadoDriver.startHandSources()`: três modos — PC (`PhoneFrameSender`),
  Camera2 no celular e ARCore. Instalações novas/sem preferência salva usam
  *Tracking de mãos no PC* **ON** por padrão desde 2026-12-26 (patch 0015;
  ainda é preciso escolher a câmera das mãos no app); com a opção desligada
  pelo usuário, roda Camera2 e envia `HandsPacket` direto na 5504.
- `HandsPacket`: 9 B de cabeçalho + 252 B por mão.
- Modelo `hand_landmarker.task` no assets; APK de 87 MB.

### D.3 O que só existe no PC

| Peça | Arquivo | O que faz | Linhas |
|---|---|---|---|
| Slots | `camtrackvr/hands/slots.py` | escolhe Left/Right por continuidade do pulso: base 0,15 m + 3 m/s·min(dt, 0,2 s), histórico ≤ 0,8 s, predição por velocidade | 170 |
| One Euro | `camtrackvr/hands/smoothing.py` | suavização com os níveis do `./start.sh euro` | 90 |
| Calibração | `camtrackvr/hands/calibration.py` | comprimento da palma (0,05–0,14 m; padrão 0,09) | 73 |
| Conversão | `camtrackvr/hands/estimator.py` | focal = preset × largura (câmera 20 → 0,693), tilt pelos world landmarks, eixos (x, −y, −z) | 360 |

Números do bug corrigido pelos slots: 38% → 6% de pacotes com rótulo trocado,
111 → 0 trocas de lado, salto de ~40 cm quando a mão troca de slot.

### D.4 Divergências do app

- `processHandsResult()` usa `focalLength = handWidth` (640 em 640×360); o PC
  usa 0,693 × largura (443,5). Como `z = f × palma / palma_px`, a mão sai ~44%
  mais longe.
- Palma fixa em 0,09 m, sem calibração.
- Sem compensação de tilt.
- Sem slots nem One Euro: a troca de lado do MediaPipe vai direto ao driver.
- Timestamp em ns ok; eixos (x, −y, −z) já conferem.

### D.5 Roteiro do teste de 1 minuto

Pré-requisitos: APK instalado, câmera 20 salva, permissão concedida, *Tracking
de mãos no PC* OFF, firewall com 5500/5501/5503/5504 abertos.

```bash
./start.sh restart-monado        # ou: ./start.sh monado -d
bash /tmp/opencode/p0_phone_hands.sh 192.168.18.149:5555 /tmp/opencode/p0_run1.tsv
```

O script guarda TSV (temperaturas + CPU do app) e logcat filtrado. A linha
`frames=N size=640×360` sai a cada 5 s, então o fps é `Δframes / 5`. Cabo é
melhor que Wi-Fi para medir.

Limitações: só `monado-service` mede câmera + MediaPipe, sem decode de vídeo e
GL; ADB por Wi-Fi divide o rádio com o stream; o cabo carrega a bateria;
`lmh-dcvs-00` é estágio de limite e `soc` reporta 89 fixo (ignorar).

### D.6 Próximos passos (plano histórico; suspenso em 2026-12-24)

O teto de ~6–8 resultados/s do MediaPipe no Redmi Note 8 (ver §B.9) tornou a
meta de paridade inviável nesta unidade; a tabela abaixo fica como registro do
plano anterior.

| # | Passo | Impacto |
|---|---|---|
| P0 | Teste de 60 s | **feito:** 8,73 fps, ~1,5 núcleo, 71,2 °C |
| P0b | Repetir a frio, mãos no quadro, VRChat aberto | fecha o número que decide o resto |
| P0c | 480×270 + limite de fps | se não descer de ~55 °C, o porte perde o sentido |
| P1 | Decidir entre otimizar o celular, manter o PC ou relay | define o resto |
| P2 | Portar `HandSlotTracker` (bloqueante) | sem ele voltam trocas de lado e pulo de 40 cm |
| P3 | Portar One Euro | tira tremor sem lag perceptível |
| P4 | Igualar conversão métrica | corrige ~44% de erro de profundidade |
| P5 | Ajustes via SharedPreferences | tuning sem rebuild do APK |
| P6 | Robustez (frame mais recente, fallback CPU, câmera perdida) | evita fila e travas |
| P7 | Validação (`hello_xr`, VRChat, ≥ 30 min) | critério de aceite |
| P8 | Remover o caminho PC | ~1.500 linhas líquidas a menos |

Dois caminhos possíveis: **A)** tudo no celular (porta ~300 linhas Kotlin +
testes, remove o serviço do PC; 1–3 dias + validação) ou **B)** relay no PC
(landmarks do celular + ~100–150 linhas Python aplicando slots/One Euro/
calibração; 0,5–1 dia). Recomendação: rodar P0b/P0c, decidir com números e
terminar em A.

### D.7 Infraestrutura

- **Firewall:** este PC usa firewalld (zona `public` em `enp3s0`), não ufw.
  `EHOSTUNREACH` no app = firewall; `ECONNREFUSED` = ninguém escutando.
  `firewall-cmd --reload` não aplicou as regras; só
  `sudo systemctl restart firewalld` carregou. Regras finais (7, restritas à
  sub-rede, mais 5555 do ADB):
  `5500/udp 5501/tcp 5503/udp 5504/udp 5505/udp 5555/tcp 9004-9006/udp`.
- **Descoberta:** `phone_prober` espera o beacon na 5500 por ~20 s; sem ele sobe
  HMD simulado e não abre as portas depois. O app precisa estar aberto antes.
- **ADB Wi-Fi:** o pareamento do Android 17 usa porta efêmera (o `adb connect`
  nela dá `Connection refused` — normal). O que funciona: `adb tcpip 5555` +
  regra 5555/tcp + `adb connect IP:5555`.

### D.8 Reversão

O P0 não muda código nem configuração além da câmera 20 nas prefs. Para
desfazer: `./start.sh stop` (e, se quiser, parar o firewalld ou remover as
regras). Commits da sessão: `e596559` (plano no `future.md`) e `d2d3c55`
(testes de mãos sem imagens de amostra).

## E. Decisões arquiteturais preservadas

### E.1 ALVR rejeitado (2026-11-29)

O ALVR quebra no sistema atual. Ele **não** é dependência, servidor, cliente,
fallback nem solução de streaming deste projeto, e não deve ser recomendado
por nenhum documento.

Contexto registrado: o runtime apontava para o ALVR (`vrcompositor` como
wrapper e `alvr_server` entre os drivers externos). A Correção 2 de 2026-11-29
restaurou o `vrcompositor` original, removeu o `alvr_server` do `vrpathreg` e
deixou apenas o driver camtrackvr.

A análise técnica do ALVR (clone `../ALVR-ref`, commit `66ffca36`, v20.14.1
local) permanece como referência:

- No Linux, o ALVR não implementa `IVRDriverDirectModeComponent` nem captura
  handle de `IVRVirtualDisplay`; usa `IVRDisplayComponent`.
- O contorno para DRM lease é uma **Vulkan WSI layer** que cria display virtual,
  surface headless e intercepta swapchain/present, mais um wrapper que executa
  o `vrcompositor.real`.
- A captura exporta VkImages da swapchain como `OPAQUE_FD` e semáforos timeline
  por Unix socket (`SCM_RIGHTS`); DMA-BUF aparece na saída para encoder/VAAPI,
  não no handle recebido.
- O shim de DRM lease é Wayland/SDL/libdrm e só é pré-carregado quando
  `WAYLAND_DISPLAY` existe; na sessão X11 ele não é selecionado.
- O encoder tenta NVENC, VAAPI e software; a GTX 750 Ti está abaixo do
  recomendado (GTX 1000+) e a viabilidade de NVENC nela é NÃO VERIFICADO.
- Módulos potencialmente reutilizáveis: WSI layer, `Renderer`/`FrameRender`/
  `CEncoder`, `client_core` (C ABI para JNI). Todos acoplados ao ALVR.

Licença do ALVR: MIT. Nenhum código foi copiado ao CamTrackVR.

### E.2 SteamVR congelado; Monado adotado (2026-11-29)

Motivo: o compositor do SteamVR não inicia de forma confiável nesta GPU. O erro
registrado é `Failed to create direct mode surface` /
`VRInitError_Compositor_CannotDRMLeaseDisplay`, porque o X server roda na Intel
e não tem DRM master na NVIDIA. Já houve também `Xid 13` da GPU e, no driver
580, congelamento do PC ao compor.

A migração para Monado foi decidida pelo usuário em 2026-11-29 ~20:30 e estava
funcionando às 21:10. `hello_xr` mostrou imagem fluida e rotação correta. O
SteamVR/OpenVR permanece no repositório apenas como legado congelado.

### E.2.1 `IVRVirtualDisplay` bloqueado (etapa 1)

- O SDK OpenVR fixado define `PresentInfo_t::backbufferTextureHandle` como
  `SharedTextureHandle_t` (`uint64_t`), sem tipo, formato, dimensão, layout ou
  sincronização.
- `IVRIPCResourceManagerClient_003` expõe `RefResource`, `ReceiveSharedFd`,
  `GetDmabufFormats` e `ImportDmabuf`, mas não especifica que o handle de
  `Present` seja um DMA-BUF exportável nem fornece metadados para importá-lo.
- O probe compila no Linux, mas não foi observado callback `Present` neste
  ambiente; a cena sintética usou o driver normal, sem `DisplayRedirect`.
- O exemplo Valve `virtual_display` é Windows/D3D11.
- Issue público ValveSoftware/SteamVR-for-Linux #409 relata falhas de
  `IVRVirtualDisplay` no Linux (303/307).
- Próxima decisão: produzir um frame com `DisplayRedirect` ativo e confirmar
  sincronização/exportação; alternativa a avaliar é captura suportada da saída
  do compositor/desktop (PipeWire/screencopy), sem presumir equivalência ao
  backbuffer por olho.

### E.3 Patches aplicados (memória e desempenho)

- **0006** (2026-12-05) libera o `VkCommandBuffer` por frame e trata falha de
  submit sem enfileirar fence morto. Ajustes em relação à proposta: restaura
  `scale_layout`/`scale_access`/`wrap->layout`; se `vkEndCommandBuffer` falha,
  nem tenta o submit; em `stream_destroy()` espera cada fence por até 1 s.
  Reverter: remover o patch e rodar `./apply_patch.sh --reset && ./compile.sh monado`
  (somente depois de preservar o CT-02).
- **0007** adiciona `screen_scale` (faixa 0.5–1.0; `start.sh` usa 0.90) e
  `refresh_hz` (30/45/60). A escala do compositor é configurada em
  `start.sh perf` (padrão 90).

### E.4 Outras decisões

- **NVENC descartado:** exigiria CUDA toolkit; decisão do usuário: evitar
  pacote pesado. O Intel HD 2500 só decodifica H.264; `h265` com `vah265enc`
  quebra o stream.
- **xrizer v0.6** instalado isoladamente, archive SHA-256
  `9b2105433e48a20f789e20a14113dbd98650afd116bd232419725a4438dd2149`.
- **`screen_scale` em vez de baixar `screen_w/h` na config:** o app reescreve a
  config no connect (`phone_net.c:196-212`).
- **`appsrc max-buffers=3`** (patch 0005): limita a fila do GStreamer; não era a
  causa dos 3 GB.

## F. Histórico do caminho SteamVR/OpenVR

### F.1 Relatório técnico (pré-auditoria de 2026-11-29)

Arquitetura do pipeline corporal: captura, inferência, filtragem, OSC e render
Qt separados; a thread de captura é dona do `VideoCapture`; a inferência lê só o
frame mais recente; handoffs de UI são single-slot; OSC transmite em thread
própria limitada por taxa. Nenhum handoff cresce sem limite.

Pipeline de coordenadas: world landmarks do MediaPipe Pose (não coordenadas
normalizadas), origem exata no meio do quadril, conversão base
`X_v=-x_mp, Y_v=-y_mp, Z_v=-z_mp`, inversões/mirror/yaw/escalas explícitas,
translação do quadril para a altura calibrada, suavização e envio ao protocolo
do VRChat.

Calibração: gates obrigatórios de orientação, escala e chão; checagens de
movimento informativas; perfil só é aplicado se os checks críticos armazenados
e a relação atual em pose neutra passarem.

O driver OpenVR registrava um HMD 3DOF de protótipo e dois controles virtuais.
Yaw, pitch e roll foram confirmados no G06: yaw no Y (≈ +0,64 → −0,64), pitch
principalmente X (≈ −0,36 → +0,27), roll principalmente Z (≈ −0,02 → +0,34).
A geometria de `IVRDisplayComponent` era provisória; o caminho estéreo do
compositor nunca foi implementado.

### F.2 Hand tracking no SteamVR

Documento de 2026-11-29: o hand tracking MediaPipe **nunca chegou ao driver
SteamVR**. O wrapper MediaPipe existente é de Pose/corpo, não de mãos; o app
Android antigo não tinha Hand Landmarker nem publicação de mãos. O driver
registrava HMD e dois `TrackedDeviceClass_Controller`, nenhum
`GenericTracker`, e não havia `CreateSkeletonComponent` nem entrada de
esqueleto. O bridge virtual recebia DS4/mouse, não mãos.

Faltas para hand tracking real no SteamVR: modelo/API de mãos alimentado por
câmera; transporte de landmarks com timestamp e validade; conversão para
poses/esqueleto e publicação como input SteamVR ou trackers, com calibração;
teste mostrando mão/controlador no SteamVR com perda e latência registradas.

Observação: o caminho OSC do VRChat não equivale a trackers registrados no
SteamVR.

### F.3 Controles virtuais e bridge DS4/mouse

- O driver OpenVR legado (`steamvr_driver/`) registra dois controles virtuais,
  nunca um HMD virtual nem trackers FBT genéricos.
- O helper Python (`python -m camtrackvr.steamvr.bridge`) envia o pacote
  binário `CTV1` de **62 bytes** (magic, sequência, modo, flags, 12 floats e
  máscara de botões) apenas para UDP loopback IPv4 **9002**. O driver rejeita
  origem não-loopback e solta os controles após 300 ms sem pacote.
- Modos: 0 interação, 1 HUD/GUI, 2 combinado com mira do mouse. Triângulo +
  D-pad cima alterna uma vez por combinação pressionada.
- O mouse usa movimento relativo global e cliques; não move o cursor do
  desktop. No modo 2, a mira do controle direito vem dos deltas do mouse; as
  mãos continuam relativas ao HMD.
- Offsets fixos dos controles: ~±0,22 m, −0,15 m vertical e −0,35 m à frente do HMD.
- O backend SDL GameController enumerou o `PS4 Controller` e uma leitura ao
  vivo retornou `connected=True`; nenhum comando foi enviado a SteamVR/VRChat.
- A DLL nativa **não foi compilada** neste ambiente (sem MSVC/Visual Studio C++
  Build Tools; CMake do WinGet fora do PATH).
- O bridge não esconde o DS4 físico do Windows/Steam Input; duplicidade de
  input deve ser tratada desabilitando o binding direto ou usando um setup de
  ocultação deliberado.
- **PadForge** (alternativa externa): stack SDL3/HIDMaestro lê o DS4, pode ocultar
  o dispositivo físico via HidHide e emite um par esquerdo/direito no SteamVR;
  tem shift layers, mas não expõe deltas do mouse como pose da mão nem gira o
  raio do ponteiro. Licença CC BY-NC-SA 4.0 (alguns arquivos com licenças de
  terceiros) — não copiar para o CamTrackVR sem revisão de licença. Não rodar
  junto com o driver do CamTrackVR (os dois registram o par de controles).
- Próximos gates de validação: instalar o VS 2022 Build Tools, compilar/
  registrar o driver, conferir exatamente dois controles e nenhum HMD
  CamTrackVR, configurar bindings do tipo `camtrackvr_controller`, evitar o DS4
  duplicado, subir o `run_ds4_bridge.bat` com o driver carregado e testar troca
  de modo e soltura no disconnect antes de abrir o VRChat.

### F.4 Protocolo OSC do VRChat (constraints)

- Endereços `/tracking/trackers/<1..8>/position` e `/rotation`.
- Posições em metros; rotações em graus Euler.
- Valores finitos; exatamente três floats por pacote.
- A ordem de aplicação das rotações é Z, X, Y.
- Slots numerados: quadril (1), pés (2/3), peito (4), joelhos e cotovelos/braços
  superiores. Por isso os IDs 7/8 usam cotovelos, não pulsos.
- IDs 5 e 6 não são gerados pelo caminho ao vivo. Sem tracking de punho, dedos
  ou grip.
- O teste em modo fixo inclui 1,2,3,4,7,8 independentemente do ajuste de
  trackers opcionais.

Ao depurar movimento ao vivo: confirmar OSC habilitado no VRChat, avatar com
FBT/IK, testar com o osc_listen (`tools/osc_listen.py --port 9000`) e o console
OSC do VRChat antes de suspeitar da matemática de coordenadas. Reconhecimento
OSC não prova movimento de FBT: depende de atribuição de trackers, escala do
avatar, calibração de chão e interpretação do IK.

## G. Calibração e geometria

- **Palma e recorte (2026-12-02, preset de câmera em 2026-12-26):** a palma é
  calibrada com `./start.sh calibrate-palm D` (mão espalmada a D metros) e fica
  em 0,05–0,14 m, padrão 0,09. Presets de focal de câmera do PC: ID 20 → 0,693,
  ID 21 → 0,454 (× largura da imagem). `./start.sh hand-camera [20|21]` salva o
  preset que o launcher passa como `--hand-camera` ao serviço e à calibração;
  as intrínsecas reais do app ainda não são transmitidas (CT-16).
- **Lente no celular:** `k1`/`k2`, separação e zoom ajustáveis ao vivo no app,
  salvos entre sessões. Com a lente ligada, zere `k1`/`k2` no driver.
- **Geometria do HMD:** projeção e distorção Cardboard calculadas no driver;
  views por olho com metade da largura; geometria óptica do G06 é provisória.
- **Webcam corporal:** C270 com FOV diagonal ~55° (estreito). Enquadramento
  resolvido em 2026-12-05 com webcam de lado, `--rotate 270` e 640×480; altura
  ~1,0–1,2 m, levemente inclinada. O relatório detecta corpo “deitado” na
  imagem e sugere `--rotate`.
- **North do giroscópio:** deriva em relação à webcam; quando a mão aparece nas
  duas câmeras, a diferença pode ser medida e corrigida.

## H. Incertezas e itens NÃO VERIFICADO

- Resolução nativa real do painel replacement (1582×756 é informação de
  hardware não confirmada visualmente).
- ARCore: **bloqueado por agora** — a unidade de referência está sem a câmera
  principal (quebrada); não é possível desenvolver/validar ARCore nem a
  coexistência dele com a câmera auxiliar das mãos enquanto isso.
- Paridade de mãos no celular: teto medido de ~6–8 resultados/s no Redmi Note 8
  (modo celular experimental; decisão de usar mãos no PC).
- Existência de `TYPE_POSE_6DOF` no aparelho.
- Sessão longa (≥ 30 min): estabilidade, temperatura e throttling.
- Body tracking rodando junto com HMD/mãos/VRChat.
- Curva formal de RSS do `monado-service` pós-patch.
- Paridade Kotlin↔C da configuração (o JUnit fixa literais).
- Comportamento do SteamVR direct mode nesta GPU (legado).
- Build para Windows (planejado, não existe).
- Correspondência exata entre o clone `ALVR-ref` e o ALVR v20.14.1 instalado.
