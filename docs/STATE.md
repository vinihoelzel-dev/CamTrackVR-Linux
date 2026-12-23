# Estado atual do CamTrackVR-Linux

> **Atualizado em 2026-12-23.** Este é o documento central de estado do projeto.
> Quando documentação e código divergirem, o código é a fonte de verdade;
> registre a divergência em vez de presumir que o documento está correto.
>
> Documentos relacionados: [Arquitetura](ARCHITECTURE.md),
> [Desenvolvimento](DEVELOPMENT.md), [Roadmap](ROADMAP.md) e
> [Referência técnica e histórico](REFERENCE.md).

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
| Patches do fork | `orig_patch/monado-phone/0001..0010*.patch` | Alterações CamTrackVR sobre `b7c244e` | 10 patches; ver §12 |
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

As portas 9000–9006 pertencem ao caminho legado (OSC, controles, pose, vídeo
POV/estéreo). Formatos completos em [ARCHITECTURE.md](ARCHITECTURE.md#7-protocolos-e-formatos).

Não há autenticação nesses canais. Use somente em rede local confiável.

## 5. Funcionalidades implementadas e validadas

| Funcionalidade | Evidência de validação |
|---|---|
| HMD 3DOF via Monado | `hello_xr` e VRChat; referência em [REFERENCE.md](REFERENCE.md#b-medições) |
| Vídeo H.264 PC → celular | Medições de fps decodificado e rede; ver [REFERENCE.md](REFERENCE.md#b-medições) |
| Correção de lente no celular | Implementada; calibração óptica ainda provisória |
| Mãos no PC | 1835 frames sem travar câmera, ~10–15 fps, landmarks no `hello_xr` e uso no VRChat |
| Body tracking + OSC | Funciona no VRChat desktop; **não** validado junto com o HMD |
| `start.sh` / xrizer | Usados nas sessões reais; testes de script existem |
| Configuração centralizada do driver | Implementada no trabalho local do CT-02; **não aprovada** (§12) |

## 6. Funcionalidades incompletas, experimentais ou planejadas

| Item | Estado | Observação |
|---|---|---|
| Mãos no celular | Implementado, experimental | 8,73 fps, ~115 ms/frame, CPU até 71,2 °C; sem paridade com o PC |
| 6DOF | Parcial | Só o caminho ARCore existe; não validado no aparelho de referência |
| 6DOF por sensores internos | **Não implementado neste repositório** | `SensorPose` publica posição zero |
| 6DOF por marcador/webcam | Planejado | Propostas em [ROADMAP.md](ROADMAP.md); nada aplicado |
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
| `pytest` completo | **113 passed** |
| Testes direcionados C/Bash | **21 passed** |
| JUnit Android (`SettingsValueTest`, em cópia temporária) | **7 testes, 0 falhas** |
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

| ID | Severidade | Problema |
|---|---|---|
| CT-01 | P1 | 6DOF ausente fora do ARCore; ARCore bloqueado pela câmera principal quebrada e pode conflitar com as mãos |
| CT-02 | Em revisão | Configuração do driver consolidada, mas N-01 (corrida na primeira criação) está pendente |
| CT-03 | P1 | Receptor UDP de pose não valida tamanho, finitude nem origem |
| CT-04 | P1 | Dois pipelines de mãos divergentes; modo padrão do APK sem paridade |
| CT-05 | P2 | Sem timeout/invalidação de pose e mãos; tracking pode congelar |
| CT-06 | P2 | Ciclo de vida de câmera com corridas; sem arbitragem entre processos |
| CT-08 | P2 | JPEG das mãos em um único datagrama UDP, sem fragmentação |
| CT-09 | P2 | Relógios não sincronizados; timestamp da pose ignorado; envio redundante |
| CT-13 | P2 | Build depende de fork externo, sem CI e sem testes Kotlin/C++ no fluxo normal |
| CT-17 | P2 | Sessão longa e comportamento térmico não validados |

Lista completa, evidências e prioridades: [ROADMAP.md](ROADMAP.md).

## 11. Roadmap priorizado (resumo)

| Prioridade | Trabalho |
|---|---|
| P1 | Corrigir CT-03 e CT-04; concluir CT-02 aprovando N-01; decidir 6DOF/ARCore |
| P2 | CT-05, CT-06, CT-08, CT-09, CT-13, CT-16, CT-17, CT-18 |
| P3 | Limpeza de legado, acoplamento, higiene de repositório e documentação |
| Plano | 6DOF por webcam/marcador ou `TYPE_POSE_6DOF`; hands no celular; UI do launcher; build Windows |

## 12. Estado das tarefas em andamento

### CT-02 — Configuration Reliability

**Status: IMPLEMENTADO / REVISÃO PENDENTE / NÃO APROVADO PARA FECHAMENTO.**

Segunda revisão independente (2026-12-23):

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

- CT-03, CT-04, CT-05, CT-06: **não implementadas**.
- 6DOF/ARCore: caminho existente, não validado; sem aprovação para tornar
  ARCore padrão.
- Nenhuma tarefa de implementação do roadmap deve começar antes do fechamento
  do CT-02.

## 13. Estado do Git e limitações de confiança

- Branch `main`, 3 commits à frente de `origin/main`, árvore com alterações
  locais do CT-02 (não commitadas).
- O fork `third_party/monado-phone` está deliberadamente modificado e sem
  commits das mudanças do CT-02.
- Não havia dispositivo Android conectado durante a consolidação; métricas de
  runtime do celular vêm das sessões registradas em [REFERENCE.md](REFERENCE.md).
- A resolução nativa do painel replacement (~1582×756) é uma informação de
  hardware ainda não confirmada visualmente; o Android reporta 2340×1080.
- O modelo Redmi Note 8 consta da lista oficial de dispositivos ARCore, mas
  isso não garante que esta unidade (ROM customizada + câmera principal
  quebrada) consiga rastrear.
