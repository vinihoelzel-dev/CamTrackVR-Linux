# Arquitetura do CamTrackVR-Linux

> **Atualizado em 2026-12-23.** Descreve o código efetivamente presente no
> repositório e no fork `third_party/monado-phone`. Para o estado resumido e as
> tarefas abertas, consulte [STATE.md](STATE.md) e [ROADMAP.md](ROADMAP.md).

## 1. Visão de sistema

```text
┌──────────────────────── CELULAR ────────────────────────┐
│ App monado-phone (org.tom.monadophone)                   │
│                                                         │
│  PoseSource                                             │
│   ├─ SensorPose (rotation vector, 3DOF)                  │
│   └─ ArCorePose (câmera traseira, 6DOF)                  │
│                                                         │
│  Mãos                                                   │
│   ├─ Camera2HandSource → HandTracker → 5504              │
│   ├─ PhoneFrameSender → JPEG PHF1 → 5505                 │
│   └─ frames ARCore → HandTracker → 5504                  │
│                                                         │
│  Vídeo: RTP 5502 → MediaCodec → SurfaceView/LensRenderer │
└─────────────────────────────────────────────────────────┘
         │ 5500 descoberta  5501 config TCP
         │ 5503 pose        5504 mãos        5505 JPEG
         │ 5502 vídeo PC→celular
┌──────────────────────── PC ─────────────────────────────┐
│ monado-service (fork monado-phone)                      │
│  driver phone + compositor Vulkan + runtime OpenXR       │
│                                                         │
│ Python CamTrackVR                                       │
│  ├─ mãos no PC (5505 → MediaPipe → 5504)                 │
│  ├─ braços por webcam (CTVA 5507)                        │
│  ├─ body tracking → OSC 9000                             │
│  └─ UI Qt                                                │
│                                                         │
│ xrizer v0.6 → VRChat                                    │
└─────────────────────────────────────────────────────────┘
```

## 2. Fluxos principais

### 2.1 Descoberta e pareamento

1. O app envia beacons em `239.1.1.1:5500`, broadcast e, se configurado,
   unicast para o IP do PC (`MonadoDriver.discoveryLoop`).
2. O `phone_prober` do Monado escuta na 5500. Ele só procura o celular **na
   inicialização**: se o app não estiver aberto, o serviço sobe com HMD
   simulado e não abre as portas depois.
3. O PC responde; o app conecta via TCP na 5501 (`configLoop`).
4. O app envia `screen <largura> <altura>`. O driver grava a configuração e, se
   o tamanho mudou, encerra o serviço de propósito para reiniciar com a nova
   geometria (`phone_net.c`).
5. O app mantém a conexão TCP com heartbeat `ping` e reconecta se cair.

### 2.2 Vídeo PC → celular

1. O compositor Monado renderiza o frame estéreo.
2. `phone_stream.c` copia o alvo para um readback host-visible, com fila
   limitada de 8 frames e descarte quando cheia.
3. O GStreamer converte para I420, redimensiona para `stream_w × stream_h` e
   codifica com x264 (`tune=zerolatency`, `ultrafast`, bitrate e keyint
   configuráveis) → RTP H.264 (MTU 1200) → UDP 5502.
4. No app, `MonadoDriver.receiveVideo` recebe RTP numa thread, remonta access
   units pelo bit marker e enfileira em uma `ArrayBlockingQueue` de capacidade 3.
5. Uma segunda thread alimenta o `MediaCodec`, que decodifica para a Surface.
6. Com a lente ligada, `LensRenderer` desenha o frame num `SurfaceTexture` e
   aplica a distorção por olho; com a lente desligada, o `SurfaceView` exibe o
   frame direto.

Um watchdog recria a UI ou a sessão se pacotes continuam chegando mas nenhum
frame novo é exibido por 5 s, com no máximo 2 recuperações seguidas.

### 2.3 Pose celular → PC

- `PosePacket.encode()` gera 40 bytes little-endian:
  `int64 timestamp_ns | int32 tracking_state | float qx,qy,qz,qw | float tx,ty,tz`.
- `SensorPose` preenche a orientação pelo sensor de rotação e **posição zero**.
- `ArCorePose` preenche quaternion e translação da câmera do ARCore.
- `MonadoDriver.sendPose` envia a pose mais recente a cada 5 ms (até ~200 Hz;
  a mesma pose é repetida enquanto não há amostra nova).
- `phone_net.c` recebe na 5503, aceita apenas `tracking_state == 0` e empurra a
  relação para `m_relation_history` com o timestamp de recepção do PC.
- `phone_hmd_get_tracked_pose` lê a relação no timestamp pedido pelo Monado.

### 2.4 Mãos

**Caminho PC (validado):**

```text
Camera2 (ID escolhido no app)
  → YUV_420_888 → NV21 → JPEG (CPU)
  → PHF1 5505
  → camtrackvr/hands: decode JPEG → MediaPipe HandLandmarker
  → HandSlotTracker → One Euro → calibração métrica
  → HandPacket 5504
  → phone_hmd_get_hand_tracking → XR_EXT_hand_tracking
```

**Caminho celular (experimental):**

```text
Camera2 → YUV→RGBA → HandTracker (MediaPipe GPU, LIVE_STREAM)
  → MonadoDriver.processHandsResult (conversão simples)
  → HandsPacket 5504
```

O caminho celular não tem `HandSlotTracker`, One Euro, compensação de tilt,
calibração de palma nem preset de focal; usa `focal = largura` e palma fixa de
0,09 m.

### 2.5 Braços por webcam

```text
webcam → MediaPipe Pose → pulsos/cotovelos relativos à cabeça
  → pacote CTVA 5507 → phone_arms.c
  → usado no controle enquanto a câmera do celular não vê aquela mão
```

O alinhamento webcam ↔ espaço do jogo é estimado por yaw + translação e
refinado quando as duas fontes veem a mesma mão. É experimental.

### 2.6 Body tracking + OSC

```text
webcam → CameraCapture (frame mais recente)
  → MediaPipe Pose → validação geométrica → normalização pelo quadril
  → conversão VRChat → filtros → TrackerSet
  → thread OSC limitada por taxa → UDP 9000 → VRChat
```

Trackers padrão: quadril (1), pés (2/3). Peito (4) e cotovelos (7/8) são
opcionais. O código não envia pose de cabeça ao VRChat.

### 2.7 Posição da cabeça pela webcam (experimental)

```text
webcam → MediaPipe Pose (mesmo pipeline do corpo)
  → posição da cabeça (modelo pinhole: largura aparente dos ombros = profundidade)
  → One Euro + offset de origem ("set origin" no primeiro quadro válido)
  → CTVX UDP 5506 (loopback) → phone_position.c no driver
  → phone_hmd_head_relation(): substitui a translação da pose do celular
```

Com `position_source=webcam`, a orientação continua vindo do celular e a
translação vem da webcam. Se o CTVX expirar (`position_timeout_ms`, padrão
250 ms), os bits de posição são limpos e a orientação permanece válida. É um
caminho de lean/peek com pose monocular, não 6DOF real; requer validação física.

## 3. App Android atual

Local: `third_party/monado-phone/app/app/src/main/java/org/tom/monadophone/`.

| Arquivo | Responsabilidade |
|---|---|
| `MainActivity.kt` | UI Compose, permissões, superfícies de vídeo, instalação do ARCore |
| `MonadoDriver.kt` | Sessão: descoberta, config, pose, mãos, vídeo, watchdog e locks de Wi-Fi |
| `Pose.kt` | `ArPose`, `PosePacket` e `ArCorePose` |
| `SensorPose.kt` | `PoseSource` e pose 3DOF por rotation vector |
| `HandTracker.kt` | MediaPipe HandLandmarker (GPU, `LIVE_STREAM`) e `HandsPacket` |
| `Camera2HandSource.kt` | Enumeração de câmeras e captura Camera2 para mãos |
| `PhoneFrameSender.kt` | Captura YUV, JPEG em CPU e envio `PHF1` na 5505 |
| `LensRenderer.kt` | Distorção radial por olho sobre o vídeo decodificado |
| `H264Depacketizer.kt` | Depacketização RTP H.264 (single NAL, STAP-A, FU-A) |
| `Depacketizer.kt` | Depacketização RTP H.265 |
| `Settings.kt` | Preferências persistidas, defaults e validação |

O app usa `AndroidManifest.xml` com câmera e ARCore opcionais
(`required=false` / `com.google.ar.core=optional`) e orientação
`reverseLandscape`.

## 4. Driver Monado

Local: `third_party/monado-phone/src/xrt/drivers/phone/`.

| Arquivo | Responsabilidade |
|---|---|
| `phone_prober.c` | Descoberta do celular na 5500 e criação do HMD |
| `phone_net.c` | Sockets de config/pose/mãos/stream, pipeline GStreamer |
| `phone_hmd.c` | HMD OpenXR, relação de pose, mãos, distorção, refresh e escala |
| `phone_stream.c` | Readback do compositor → fila → sink de vídeo |
| `phone_controller.c` | Controles virtuais e fallback de braços |
| `phone_arms.c` | Receptor `CTVA`, alinhamento webcam ↔ jogo |
| `phone_config.c` | Configuração `key=value`, defaults, validação e persistência |
| `phone_position.c` | Parser `CTVX` e frescor da posição da cabeça vinda da webcam |

O driver declara `orientation_tracking` e `position_tracking`; em 3DOF a posição
vem zerada, mas o pacote ainda marca `POSITION_VALID|POSITION_TRACKED`.

## 5. Runtime e compositor

O `monado-service` do fork contém o runtime OpenXR, o compositor Vulkan e o
driver phone. Ele usa:

- projeção e distorção Cardboard calculadas no driver;
- views por olho com metade da largura da tela;
- IPC com o cliente OpenXR;
- `libopenxr_monado.so` no `bin/`, carregada pelo manifesto
  `openxr_monado-dev.json`;
- `xrizer` como camada de compatibilidade OpenVR → OpenXR para o VRChat.

Os patches do fork alteram compositor, driver e app; ver
[DEVELOPMENT.md](DEVELOPMENT.md#4-preparar-o-fork-apply_patchsh).

## 6. Stack Python do PC

| Área | Caminhos | Função |
|---|---|---|
| Aplicação/UI | `main.py`, `camtrackvr/app.py`, `camtrackvr/ui/` | Ponto de entrada e interface Qt |
| Captura | `camtrackvr/core/camera.py` | OpenCV/V4L2 com reconexão e slot único |
| Pose corporal | `camtrackvr/core/pose_estimator.py` | MediaPipe Pose |
| Geometria | `camtrackvr/core/landmark_processor.py`, `engine.py`, `tracker_generator.py` | Normalização, validação e trackers |
| Filtros | `camtrackvr/core/filtering.py` | One Euro do corpo |
| OSC | `camtrackvr/osc/` | Protocolo VRChat e transmissor limitado |
| Mãos | `camtrackvr/hands/` | Recepção, inferência, slots, suavização e calibração |
| Braços | `camtrackvr/arms/` | Pose da webcam → pacote `CTVA` |
| SteamVR legado | `camtrackvr/steamvr/` | CTHP, relay, bridge e vídeo antigo |
| xrizer | `camtrackvr/xrizer.py` | Download verificado, instalação isolada e ambiente |

Threads principais do body tracking: captura, inferência, OSC e UI. As filas
são single-slot (frame mais recente), nunca ilimitadas.

## 7. Protocolos e formatos

### 7.1 Caminho atual

| Protocolo | Porta | Formato |
|---|---|---|
| Descoberta | 5500 UDP | Strings `MONADO_PHONE_DISCOVER_PHONE` / `_PC` |
| Configuração | 5501 TCP | `screen W H\n`, `ping\n` |
| Vídeo | 5502 UDP | RTP H.264, payload 96, MTU 1200 |
| Pose | 5503 UDP | 40 bytes LE (timestamp, estado, quat, posição) |
| Mãos | 5504 UDP | 9 bytes + 252 bytes por mão |
| JPEG das mãos | 5505 UDP | `PHF1` (24 bytes) + JPEG |
| Braços | 5507 UDP | `CTVA` 72 bytes |
| Posição da cabeça | 5506 UDP loopback | `CTVX` 32 bytes (só com `position_source=webcam`) |

Detalhes dos pacotes:

- **Pose:** `int64 timestamp_ns`, `int32 tracking_state`, 4 floats do
  quaternion, 3 floats de posição. `tracking_state == 0` significa tracking.
- **Mãos:** `int64 timestamp_ns`, `int8 flags`, depois 63 floats por mão.
  Flags: bit 0 esquerda, bit 1 direita, bit 2 “external” (não rotacionar pela
  cabeça). Cada mão tem 21 landmarks × 3 coordenadas.
- **PHF1:** magic `PHF1`, `uint32 seq`, `int64 timestamp_ns`, `uint16 width`,
  `uint16 height`, seguido de um JPEG completo.
- **CTVA:** `"CTVA"`, `uint8 version=1`, `uint8 flags`, `uint16 reserved`,
  `int64 timestamp_ns`, e dois lados com `wrist[3]`, `elbow[3]`,
  `confidence`.
- **CTVX:** `"CTVX"`, `uint8 version=1`, `uint8 flags` (bit 0 = posição
  válida), `uint16 seq`, `int64 timestamp_ns`, `float x,y,z` e
  `float confidence` (32 bytes, little-endian). Enviado pelo PC a
  127.0.0.1:5506.

### 7.2 Caminho legado (SteamVR)

| Porta | Uso |
|---|---|
| 9000 UDP | OSC do VRChat |
| 9002 UDP loopback | Controles virtuais (CTV1, 62 bytes) |
| 9003 UDP loopback | Pose do HMD (CTHP v1, 34 bytes) |
| 9004 UDP LAN | Relay de pose do celular |
| 9005 UDP LAN | Vídeo POV H.264/RTP do celular |
| 9006 UDP LAN | Vídeo estéreo H.264/RTP para o celular |

Formato CTHP: `!4sBBIQ4f` (magic `CTHP`, versão, flags, sequência,
timestamp, quaternion wxyz), big-endian. Essa pilha está congelada; ver
[REFERENCE.md](REFERENCE.md#e-decisões-arquiteturais-preservadas).

## 8. Sistemas de coordenadas e domínios de tempo

### 8.1 Coordenadas

- **SensorPose:** rotation vector em mundo tipo ENU → remap da tela →
  conversão para OpenXR (Y up) por −90° em X → recenter só de yaw. Posição
  sempre zero.
- **ARCore:** `displayOrientedPose`, com recenter que subtrai yaw e
  translação. O driver aplica quaternion e `tx/ty/tz` sem conversão adicional.
  Os eixos não foram validados no headset.
- **Mãos:** landmarks da câmera de mãos convertidos para x direita, y para
  cima, z negativo para frente; o driver rotaciona pelos quatérnios da cabeça
  e soma a posição da cabeça. O offset físico entre a câmera de mãos e o
  centro dos olhos não é modelado.
- **Braços:** frame da webcam alinhado ao usuário; o driver gira para o espaço
  de tracking.
- **Vídeo:** o stream cobre a tela inteira lado a lado; cada olho usa metade da
  largura.

### 8.2 Tempo

- O relógio do celular (`System.nanoTime`) **não é sincronizado** com o do PC.
- O timestamp da pose é ignorado pelo driver; a pose é datada na chegada.
- O timestamp das mãos é usado para `is_active`/braços, não para alinhar a
  cabeça.
- O vídeo usa `predicted_display_time_ns` do compositor.

Consequência: jitter de rede entra na latência da pose e não há correlação
temporal fina entre mãos, cabeça e vídeo.

## 9. Concorrência e recursos

- **App:** recepção e decodificação de vídeo em threads separadas; fila de 3
  frames com descarte do mais antigo; watchdog de vídeo; locks de Wi-Fi.
- **Driver:** threads separadas para config, pose, mãos e stream; `hand_packet`
  protegido por mutex; `m_relation_history` é thread-safe; fila do stream com 8
  posições; configuração com mutex + `flock` desde o CT-02.
- **Python:** captura, inferência, OSC e UI com handoffs single-slot.
- **Riscos abertos:** N-01 (primeira criação da configuração), CT-06 (ciclo de
  vida de câmera), CT-05 (dados velhos permanecem válidos), CT-07 (backpressure
  das mãos no celular).

## 10. Restrições de hardware e câmera

- Redmi Note 8 de referência: câmera principal quebrada, ultra-wide (ID 21)
  desfocada e câmera ID 20 limpa. O ARCore usa a câmera traseira principal;
  por isso o caminho ARCore não é viável nesta unidade.
- Câmera de mãos e ARCore podem disputar o subsistema de câmera; suporte a
  múltiplas câmeras simultâneas é dependente do aparelho.
- GTX 750 Ti/2 GB e i5-3570 são o limite de GPU/CPU do projeto de referência.
- O painel replacement pode ter resolução nativa menor que 1080p; o Android
  reporta 2340×1080 e o app envia esse valor.
- A geometria óptica do Shinecon G06 é provisória.

## 11. Legado

`android_hmd/`, `steamvr_driver/`, `camtrackvr/steamvr/` e as ferramentas
`tools/stream_steamvr_x11.py`, `tools/start_steamvr_compat.sh`,
`tools/vulkan_compat/` pertencem ao caminho SteamVR/OpenVR. Ele não é o caminho
atual e não deve ser usado como solução de produção nesta GPU. O motivo, as
evidências e as descobertas históricas estão em
[REFERENCE.md](REFERENCE.md#e-decisões-arquiteturais-preservadas).
