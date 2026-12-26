# Estado atual do CamTrackVR-Linux

> **Atualizado em 2026-12-23** (notas de 2026-12-24/26 sobre mãos e ARCore).
> Este é o documento central de estado do projeto.
> Quando documentação e código divergirem, o código é a fonte de verdade;
> registre a divergência em vez de presumir que o documento está correto.
>
> Documentos relacionados: [Arquitetura](ARCHITECTURE.md),
> [Desenvolvimento](DEVELOPMENT.md), [Roadmap](ROADMAP.md) e
> [Referência técnica e histórico](REFERENCE.md).
>
> **Nota (2026-12-23):** o `PROJECT_STATE.md` da raiz é o snapshot operacional
> mais recente das tarefas CT-*; este documento descreve o estado de engenharia
> e pode ficar defasado em relação a ele.

## 0. Escopo pontual de 2026-12-26

Com o CT-06 ainda aguardando revisão independente, foi autorizado e executado
somente o seguinte (sem tocar em offset/timestamp, gestos ou fragmentação CT-08):

- `HandSlotTracker` com limite de salto proporcional ao `dt` e predição por
  velocidade suavizada do pulso; testes cobrem movimento rápido e mãos se
  cruzando (`camtrackvr/hands/slots.py`, `tests/test_hands_slots.py`).
- APK com `handTrackingOnPc=true` por padrão quando não há preferência salva
  (patch `0015`, `Settings.kt`, `SettingsValueTest.kt`).
- `start.sh`: comando `hand-camera [20|21]`, override `CAMTRACKVR_HAND_CAMERA`
  e passagem de `--hand-camera` ao serviço de mãos e ao `calibrate-palm`; sem
  mudança de protocolo (CT-16 completo continua pendente).

Validação registrada: pytest **147 passed**, JUnit Android completo **18/0**
(`SettingsValueTest` 8/0), `./compile.sh app`, `bash -n start.sh`,
`git diff --check` e série de patches 0001–0015 aplicada em clone temporário.
Não houve validação física em jogo nesta etapa.

**Correção operacional de 2026-12-26 (openSUSE Tumbleweed):** o VRChat abriu em
modo desktop com `Init_PathRegistryNotFound` no `output_log`. O Proton procura
`openvrpaths.vrpath` em `$XDG_CONFIG_HOME/openvr/` ou `~/.config/openvr/`, e a
instalação limpa não tinha o registro global; o xrizer usa o registro isolado
em `~/.local/share/camtrackvr/compat/xrizer/openvr_config/openvr/openvrpaths.vrpath`.
`./start.sh launch-options` passou a emitir
`XDG_CONFIG_HOME="$HOME/.local/share/camtrackvr/compat/xrizer/openvr_config"`
(teste de `start.sh` e `test_xrizer` atualizados; **20 testes direcionados
passaram**). O prompt de sudo observado era do GameMode do openSUSE
(`cpugovctl`/`procsysctl`), não do runtime VR; `--no-gamemode` o remove.
A validação em jogo depende de colar a nova linha no Steam e reabrir o VRChat
(não feita por este agente).

**Delegate GPU das mãos (2026-12-26, autorizado após o escopo acima):**
`start.sh` ganhou `./start.sh hands-delegate [cpu|gpu]` (arquivo
`~/.config/camtrackvr/hands_delegate`, override `CAMTRACKVR_HANDS_DELEGATE`).
No modo `gpu`, o launcher passa `--delegate gpu` e exporta
`__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia` somente para o
serviço de mãos; sem isso o MediaPipe abria EGL na Intel integrada, falhava com
`GL_INVALID_ENUM` e caía para CPU. Testes direcionados: **17 passed**
(`tests/test_start_script.py` + `tests/test_hands_cli.py`). Com o serviço
reiniciado: `delegate=gpu`, GLES `NVIDIA GeForce GTX 750 Ti` (OpenGL ES 3.2),
inferência ~7,6–36 ms (contra ~63–78 ms em CPU na mesma sessão), processo em
~28,6% de um núcleo, RSS ~328 MB, `errors=0/0/0`; os ~15 fps do pipeline são o
teto do envio atual do celular (~15 fps). VRChat permaneceu rodando.

**Monitoramento durante o jogo (2026-12-26, 12:30, VRChat + Monado + mãos em
GPU):** 10 amostras a cada 2 s com `nvidia-smi` e `sensors`.
- GPU GTX 750 Ti: 47–49 °C, 64–86% de uso, 1148/2048 MiB de VRAM (VRChat
  829 MiB, Monado 267 MiB, mãos 24 MiB), 17,9–42,0 W, ventoinha inicial 34%.
- CPU (i5-3570, 4 núcleos): pacote 61–67 °C (limite alto 85 °C, crítico
  105 °C), núcleos 57–67 °C.
- Processos: VRChat ~75% de um núcleo/3,49 GB RSS; Monado ~58%/93 MB; mãos
  ~27%/297 MB. RAM do sistema 9,0 Gi/11 Gi usados (2,6 Gi disponíveis), swap
  1,7 Gi/15 Gi; carga média 5,97/6,79/5,78.
- Temperatura do celular não coletada (ADB sem dispositivo conectado).

**Instrumentação e medição de gargalo (2026-12-26, somente instrumentação):**
sem alterar pipeline, conversão do celular, gestos ou CT-16, foram adicionados:
- métricas por linha em `hands.log`: `fps`, `inference`, `gpu`, `decode`,
  `frame_mean`, `frame_p95`, `gpu_p95`, `decode_p95`, `recv_interval`,
  `recv_interval_p95` (janela rolante de 60 s), `slot_losses`, `slot_swaps` e
  `errors` (`camtrackvr/hands/{pipeline,receiver,estimator,slots}.py`);
- log cada 5 s no `MonadoDriver.kt` do fork (APK instrumentado instalado via
  `adb install -r`, sem reiniciar VRChat/Monado):
  `video stats: size=1600x768 fps=... bitrate=... frames_total=... window_frames=... dropped=... lost=... decoded=... decoded_window=...`.

Sessão combinada de 60 s com VRChat + Monado + mãos em GPU (2026-12-26
12:53:33–12:54:39; janela de vídeo/decode 12:53:36.361–12:54:36.377 = 60,016 s):

| Fonte | Métrica | Valor (60 s) |
|---|---|---|
| Mãos (PC) | fps | 15,3 média; mediana 15,1 (p5 14,9; p95 15,8) |
| Mãos (PC) | frame time | 14,2 ms médio; p95 23,0 ms |
| Mãos (PC) | inferência GPU | 10,8 ms médio; p95 20,7 ms (inferência total: mediana 10,1 ms, p95 18,4 ms) |
| Mãos (PC) | decode JPEG | 1,17 ms médio; p95 1,75 ms |
| Mãos (PC) | intervalo entre frames na 5505 | 66,6 ms; p95 80,3 ms (~15,1 fps) |
| Mãos (PC) | slots / erros | 0 perdas e 0 trocas no período; erros 0/0/0 |
| MonadoDriver | resolução do stream | 1600×768 |
| MonadoDriver | fps do stream | 60,0 fps (3601 quadros / 60,016 s; config 60 Hz) |
| MonadoDriver | bitrate | 18,22 Mbit/s (17,22–19,14; rede PC→celular 18,8 Mbit/s mediana) |
| MonadoDriver | quadros no período | 3601 recebidos; 3600 decodificados; 1 dropped; 0 lost |
| Celular | LensRenderer | available 41,7 fps mediana; updates/draws 60,0 fps; 0 avisos `video stalled` |
| Sistema | carga | CPU total 47,8%; Monado 80,6% de 1 núcleo; VRChat 60,8%; mãos 20,6%; GPU 55,0% |

Detalhes metodológicos e classificação do gargalo em
[REFERENCE.md](REFERENCE.md#b10-instrumentação-e-gargalo-2026-12-26). Em resumo:
o maior gargalo funcional é a taxa de atualização das mãos (~15,2 fps); o envio
do celular está limitado pelo gate de 50 ms × 0,8 = 40 ms do `PhoneFrameSender`
sobre uma câmera de 30 fps, descartando um quadro alternado (30 → 15 fps). O
pipeline do PC tem folga (frame 14,2 ms médio, p95 23,0 ms), o vídeo entrega
60 fps com 1 drop em 3601 quadros e a GPU total fica em 55%. Recomendação única:
trocar o gate fixo por um agendador por deadline no `PhoneFrameSender` para
respeitar os 20 fps configurados — ganho esperado ~15,2 → ~20 fps (+32%;
intervalo 66 → 50 ms), com folga no PC e conversão de ~25 ms/frame no celular.
Limitação: o intervalo da 5505 foi lido após restringir a janela do receptor
para 60 s, em janela estável seguinte (12:56:10–12:57:30), pois o deque
cumulativo anterior incluía uma pausa de app em background; nessa janela o
VRChat já tinha saído (12:55:45) e o stream de vídeo não estava ativo.

Validação desta instrumentação: `./test.sh -o addopts='' -q` → **153 passed**
(2 testes novos de slots/intervalo); `./gradlew :app:testDebugUnitTest`,
`./compile.sh app`, `bash -n start.sh` e `git diff --check` passaram.

**Pacing por deadline e A/B 20/30 fps (2026-12-26, após a medição acima):**
o gate fixo do `PhoneFrameSender` foi substituído por `FramePacer`
(`nextDeadline += período`; atraso maior que um período reancora no frame atual
sem rajada de catch-up; tolerância `período/4` para jitter). `FramePacerTest`
cobre 20 fps sobre câmera de 30 fps (600/900 frames), 30 fps aceitando todos os
frames e pausa longa sem rajada. O APK foi reconstruído (`./compile.sh app`) e
instalado com `adb install -r`; o VRChat foi reaberto via
`steam -applaunch 438100`. As janelas de 60 s foram capturadas em sequência
(13:17:02–13:18:07 para 20 fps e 13:20:10–13:21:16 para 30 fps, mudando somente
`hand_frame_fps` em SharedPreferences via `run-as` e reiniciando o app); depois
a chave foi removida para restaurar o padrão 20 fps no celular.

| Cenário | fps das mãos (média/mediana) | intervalo 5505 (médio) | slots Δ | drops de vídeo | temp. bateria |
|---|---|---|---|---|---|
| Baseline 15 fps | 15,3 / 15,1 | 66,6 ms | 0/0 | 1/3601 = 0,028% | não registrada |
| 20 fps (padrão) | 19,97 / 19,90 | 50,08 ms | 0/0 | 3/3604 = 0,083% | 42,2–42,5 °C |
| 30 fps (teste A/B) | 29,45 / 29,80 | 33,97 ms | 0/0 | 7/3604 = 0,194% | 43,1–43,4 °C |

Critérios de aceite do 20 fps atendidos: 19,97 fps (faixa 19–21), intervalo
50,08 ms (48–52), slots sem perda/troca no período, drop 0,083% (< 0,1%) e
temperatura registrada. O teste de 30 fps entregou ~29,5 fps e slots 0/0, mas
elevou drops a 0,194%, carga das mãos de 27,5% para 39,5% de 1 núcleo, CPU
total de 49,0% para 52,1%, GPU de 60% para 63% e bateria ~0,9 °C; o padrão
recomendado permanece **20 fps**. Detalhes e limitações em
[REFERENCE.md](REFERENCE.md#b11-pacing-por-deadline-e-ab-2030-fps-2026-12-26).

O diff do fork foi exportado como patches
`0016-android-instrument-video-stream-stats.patch` e
`0017-android-deadline-based-hand-frame-pacing.patch` em
`orig_patch/monado-phone/`; a série 0001–0017 foi aplicada em clone temporário
e confere com o fork. Nada foi commitado. Validação final: `./test.sh -o
addopts='' -q` → **153 passed**; JUnit Android **21 testes, 0 falhas**
(`FramePacerTest` 3/0); `./compile.sh app`, `bash -n start.sh`,
`git diff --check` e `git -C third_party/monado-phone diff --check` OK.
Limitação: o ADB desconectou brevemente às 13:13:07 e voltou às 13:15:29, então
a captura limpa de 20 fps foi refeita às 13:17; o A/B térmico foi sequencial,
sem pausa de resfriamento (30 fps partiu ~0,9 °C mais quente).

## 1. Visão geral

O CamTrackVR-Linux reúne dois produtos no mesmo repositório:

1. **Tracking corporal por webcam** com saída OSC para o VRChat.
2. **HMD com smartphone Android**: o celular, montado num headset tipo
   cardboard (Shinecon G06), funciona como tela estéreo e fonte de orientação
   para VR no PC.

O caminho principal de HMD atualmente é **Monado** (runtime OpenXR aberto),
usando o fork `monado-phone` com patches do CamTrackVR. O caminho antigo pelo
SteamVR está congelado.

**Escopo atual:** somente Linux. Todos os testes de jogo registrados foram no
VRChat (Steam/Proton, via xrizer + Monado). Build para Windows é planejada, não
existe.

## 2. Arquitetura atual (resumo)

```text
CELULAR (Redmi Note 8, PixelOS Android 17)
  app monado-phone (org.tom.monadophone)
    pose 3DOF por sensores  ──┐
    ou pose ARCore (6DOF)    │
    mãos por Camera2/MediaPipe ou JPEG
    vídeo RTP → MediaCodec → LensRenderer/SurfaceView
                             │ 5500/5501/5502/5503/5504/5505
PC (openSUSE Tumbleweed, X11)
  monado-service (fork monado-phone + 10 patches)
    driver phone: descoberta, config, vídeo H.264, pose, mãos, braços
    compositor Vulkan
  Python: mãos no PC, braços por webcam, body tracking + OSC, UI Qt
  xrizer → VRChat
  Legado: steamvr_driver + camtrackvr/steamvr + android_hmd
```

A arquitetura detalhada, os componentes e os protocolos estão em
[ARCHITECTURE.md](ARCHITECTURE.md).

## 3. Componentes e responsabilidades

| Componente | Caminho real | Responsabilidade | Estado |
|---|---|---|---|
| App Android atual | `third_party/monado-phone/app` (gerado por `apply_patch.sh`) | HMD, pose, vídeo, mãos, lente, configurações | Ativo |
| Patches do fork | `orig_patch/monado-phone/0001..0015*.patch` | Alterações CamTrackVR sobre `b7c244e` | 15 patches; `0014` local/parcial ver §12; `0015` default PC |
| Driver Monado | `third_party/monado-phone/src/xrt/drivers/phone/` | Rede, pose, mãos, braços, stream | Ativo |
| Runtime/compositor | Fork Monado | OpenXR, composição Vulkan, IPC | Ativo |
| Mãos no PC | `camtrackvr/hands/` | JPEG 5505 → MediaPipe → slots → One Euro → 5504 | Ativo e validado |
| Braços por webcam | `camtrackvr/arms/` | MediaPipe Pose → `CTVA` 5507 | Experimental |
| Corpo + OSC | `camtrackvr/core/`, `camtrackvr/osc/` | Webcam → pose → trackers → OSC 9000 | Ativo; validado só no VRChat desktop |
| UI Qt | `camtrackvr/ui/` | Prévia, calibração, diagnóstico, configurações | Ativo |
| Compatibilidade xrizer | `camtrackvr/xrizer.py`, `camtrackvr/openvr_compat.py` | Instalação isolada e ambiente de lançamento | Ativo |
| Legacy Android | `android_hmd/` | App antigo do caminho SteamVR | Congelado |
| Legacy OpenVR | `steamvr_driver/`, `camtrackvr/steamvr/` | HMD 3DOF, controles, captura direct mode, CTHP | Congelado |
| Scripts operacionais | `start.sh`, `compile.sh`, `apply_patch.sh`, `install*.sh` | Orquestração, build e instalação | Ativo |

## 4. Protocolos e comunicação

Portas do caminho Monado atual:

| Porta | Transporte | Uso |
|---|---|---|
| 5500 | UDP | Descoberta (`MONADO_PHONE_DISCOVER_*`) |
| 5501 | TCP | Configuração (`screen W H`, heartbeat `ping`) |
| 5502 | UDP/RTP | Vídeo H.264 PC → celular |
| 5503 | UDP | Pose (40 bytes) |
| 5504 | UDP | Mãos (9 bytes + 252 bytes por mão) |
| 5505 | UDP | JPEG `PHF1` das mãos |
| 5507 | UDP | Braços `CTVA` (72 bytes) |
| 5506 | UDP loopback | Posição da cabeça `CTVX` (32 bytes; só com `position_source=webcam`) |

As portas 9000–9006 pertencem ao caminho legado (OSC, controles, pose, vídeo
POV/estéreo). Formatos completos em [ARCHITECTURE.md](ARCHITECTURE.md#7-protocolos-e-formatos).

Não há autenticação nesses canais. Use somente em rede local confiável.

## 5. Funcionalidades implementadas e validadas

| Funcionalidade | Evidência de validação |
|---|---|
| HMD 3DOF via Monado | `hello_xr` e VRChat; referência em [REFERENCE.md](REFERENCE.md#b-medições) |
| Vídeo H.264 PC → celular | Medições de fps decodificado e rede; ver [REFERENCE.md](REFERENCE.md#b-medições) |
| Correção de lente no celular | Implementada; calibração óptica ainda provisória |
| Mãos no PC | 1835 frames sem travar câmera, ~10–15 fps, landmarks no `hello_xr` e uso no VRChat; benchmark PC: 18 fps em CPU / 30 fps em GPU (REFERENCE §B.9) |
| Body tracking + OSC | Funciona no VRChat desktop; **não** validado junto com o HMD |
| `start.sh` / xrizer | Usados nas sessões reais; testes de script existem |
| Configuração centralizada do driver | Implementada no trabalho local do CT-02; **não aprovada** (§12) |

## 6. Funcionalidades incompletas, experimentais ou planejadas

| Item | Estado | Observação |
|---|---|---|
| Mãos no celular | Experimental / suspenso | Teto ~6–8 resultados/s no Redmi Note 8 (MediaPipe/aparelho); decisão de usar mãos no PC (REFERENCE §B.9) |
| 6DOF | Parcial/bloqueado | ARCore depende da câmera principal, ausente/quebrada no Redmi Note 8; desenvolvimento impossibilitado por agora |
| 6DOF por sensores internos | **Não implementado neste repositório** | `SensorPose` publica posição zero |
| 6DOF por marcador/webcam | Parcial | Receptor `CTVX` 5506 e envio pela pose corporal implementados; falta validação física |
| Corpo + HMD juntos | Não validado | Falta medir CPU, FPS e alinhamento |
| Sessão longa (≥ 30 min) | Não validado | Temperatura e latência pendentes |
| Interface do launcher | Planejado | `start.sh` ainda é o painel operacional |
| Build Windows | Planejado | Não existe |
| SteamVR/OpenVR | Legacy congelado | Não recomendado nesta GPU |

## 7. Dependências e ambiente

- Python 3.11–3.14; ambiente de referência em `.venv` (Python 3.13.18).
- Dependências Python fixadas em `requirements.txt`: numpy, opencv-contrib-python,
  mediapipe, python-osc, PySide6 e pytest.
- Android: Gradle 9.7.1, AGP 9.4.0, Kotlin 2.2.10, Compose BOM 2026.02.01,
  `compileSdk 37`, `targetSdk 36`, `minSdk 29`, ARCore 1.54.0 e
  MediaPipe tasks-vision 1.0.0.
- Monado: CMake, Ninja, compilador C/C++, Eigen, GStreamer (x264), Vulkan,
  headers OpenXR, `openxr`/`hello_xr`.
- Linux: scripts de sistema cobrem `pacman` (testado) e `apt` (não testado).
  A máquina de referência é openSUSE Tumbleweed (X11), que o script não cobre
  explicitamente.
- `JAVA_HOME` no ambiente de referência: JDK 21. A documentação antiga citava
  JDK 17; o `compileOptions` do app usa Java 11.

## 8. Procedimentos de build (resumo)

```sh
./install_deps.sh                 # pacotes de sistema + venv + modelos
./apply_patch.sh                 # clona/atualiza o fork e aplica os patches
./compile.sh monado              # monado-service + libopenxr_monado.so + manifesto
./compile.sh app                 # APK do celular
adb install -r bin/MonadoPhone-camtrackvr.apk
./start.sh                       # menu
```

Detalhes, variáveis e solução de problemas: [DEVELOPMENT.md](DEVELOPMENT.md).

## 9. Testes existentes e resultados verificados

Verificado nesta árvore em 2026-12-23:

| Verificação | Resultado |
|---|---|
| `pytest` completo | **142 passed** (147 em 2026-12-26 após slots/start.sh; **153 passed** após instrumentação de mãos/receiver) |
| Testes direcionados C/Bash | **24 passed** (config/start) + pose/timeout/position |
| JUnit Android (`SettingsValueTest`, câmera e `FramePacerTest`) | **21 testes, 0 falhas** (3 novos de pacing em 2026-12-26) |
| `tools/verify_geometry.py --synthetic` | Todos os checks passaram |
| `tools/ui_smoke.py` offscreen | OK, com warnings de stylesheet em `MetricTile` |
| `pip check` | Sem conflitos |
| `bash -n start.sh` | OK |

Não existe CI configurada. O teste
`tests/test_osc.py::test_pipeline_sends_without_calibration_profile` é conhecido
como instável sob carga.

O trabalho local do CT-02 é a fonte dos 113 testes; os artefatos em `bin/` foram
recompilados em 2026-12-23 12:14.

## 10. Problemas conhecidos

Status operacional em `PROJECT_STATE.md`: CT-02, CT-03 e CT-05 aprovados;
CT-06 implementado aguardando revisão independente. A tabela mantém a
severidade original da auditoria.

| ID | Severidade | Problema |
|---|---|---|
| CT-01 | P1 | 6DOF ausente fora do ARCore; ARCore bloqueado pela câmera principal ausente/quebrada e pode conflitar com as mãos |
| CT-02 | P1 (aprovado) | Configuração do driver consolidada; ver `PROJECT_STATE.md` |
| CT-03 | P1 (aprovado) | Receptor UDP de pose endurecido (patch 0011); ver `PROJECT_STATE.md` |
| CT-04 | P1 | Dois pipelines de mãos divergentes; decisão atual: PC é o caminho principal e o modo celular fica experimental |
| CT-05 | P2 (aprovado) | Timeout/invalidação de pose, mãos e braços (patch 0012) |
| CT-06 | P2 (em revisão) | Ciclo de vida de câmera/arbitragem implementado (patch 0013), aguardando revisão |
| CT-08 | P2 | JPEG das mãos em um único datagrama UDP, sem fragmentação |
| CT-09 | P2 | Relógios não sincronizados; timestamp da pose ignorado; envio redundante |
| CT-13 | P2 | Build depende de fork externo, sem CI e sem testes Kotlin/C++ no fluxo normal |
| CT-17 | P2 | Sessão longa e comportamento térmico não validados |

Lista completa, evidências e prioridades: [ROADMAP.md](ROADMAP.md).

## 11. Roadmap priorizado (resumo)

| Prioridade | Trabalho |
|---|---|
| P1 | Revisar/aprovar CT-06; decidir escopo de CT-04/CT-07 (mãos no PC); 6DOF fora do ARCore (webcam/marcador ou `TYPE_POSE_6DOF`) |
| P2 | CT-08, CT-09, CT-13, CT-16, CT-17, CT-18 e revisão do CT-06 |
| P3 | Limpeza de legado, acoplamento, higiene de repositório e documentação |
| Plano | 6DOF por webcam/marcador ou `TYPE_POSE_6DOF`; UI do launcher; build Windows; mãos no celular só se houver mudança de modelo/algoritmo |

## 12. Estado das tarefas em andamento

### CT-02 — Configuration Reliability

**Status: APROVADO no snapshot operacional (`PROJECT_STATE.md`).** O histórico
da revisão e o bloqueador N-01 estão preservados abaixo e no `ROADMAP.md` §3.

Histórico da revisão independente que antecedeu a aprovação (2026-12-23):

| Item | Estado |
|---|---|
| R-01 booleanos | Corrigido e aprovado |
| R-02 concorrência | **Parcialmente corrigido** — N-01 ainda é bloqueador P2 |
| R-03 integridade de arquivo | Corrigido e aprovado; ressalvas P3 de leitura longa/erro de I/O |
| R-04 testes | Aprovado no essencial; falta automatizar Kotlin↔C |
| R-05 reprodutibilidade | Corrigido e aprovado |
| N-01 | Corrida na primeira criação da configuração; perda reproduzida em 8/30 execuções só C e 3/20 mistas C+Bash |

O patch `0010` está no índice do repositório principal (`A`), mas o fork continua
com 9 commits e árvore suja de propósito. Não limpar o fork sem preservar o
patch. Ver [ROADMAP.md](ROADMAP.md#3-ct-02--configuration-reliability).

### Outras tarefas

- CT-03 e CT-05: **aprovados** (`PROJECT_STATE.md`; patches 0011 e 0012).
- CT-06: implementado (patch 0013); **aguardando revisão independente**.
- CT-04, CT-07 e demais tarefas futuras: não iniciadas. Decisão de 2026-12-24:
  mãos no PC é o caminho principal; modo celular experimental.
- ARCore/6DOF: bloqueado pela ausência da câmera principal no Redmi Note 8;
  `CTVX` por webcam é parcial e sem validação física; sem aprovação para tornar
  ARCore padrão.
- Não iniciar nova implementação antes da revisão do CT-06 (recomendação em
  `PROJECT_STATE.md`).

## 13. Estado do Git e limitações de confiança

- Branch `main`, 3 commits à frente de `origin/main`, árvore com alterações
  locais não commitadas (CT-02/03/05, posição por webcam, docs/README e outros
  trabalhos preexistentes).
- O fork `third_party/monado-phone` está deliberadamente modificado e sem
  commits das mudanças locais; preservar patches `0010`–`0014`.
- Há artefatos ignorados pelo git em `bin/` (APKs estável/teste, build do
  Monado e `bin/hand_bench_artifacts/`); `./compile.sh app` sobrescreve o APK
  ativo com a build sem o experimento de conversão otimizada.
- Não havia dispositivo Android conectado durante a consolidação; métricas de
  runtime do celular vêm das sessões registradas em [REFERENCE.md](REFERENCE.md).
- A resolução nativa do painel replacement (~1582×756) é uma informação de
  hardware ainda não confirmada visualmente; o Android reporta 2340×1080.
- O modelo Redmi Note 8 consta da lista oficial de dispositivos ARCore, mas
  esta unidade está sem a câmera principal; ARCore está bloqueado por agora.
