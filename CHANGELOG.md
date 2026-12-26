# Changelog

Todas as mudanças notáveis deste repositório são documentadas aqui.

O formato é baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Unreleased]

### Mãos: slots com predição, padrão no PC e preset de câmera (2026-12-26)

- `HandSlotTracker`: limite de salto proporcional ao `dt` (`0,15 m + 3 m/s × min(dt, 0,2 s)`)
  e predição por velocidade suavizada do pulso; movimento rápido não cai mais no rótulo do
  MediaPipe e as mãos preservam esquerda/direita ao se cruzar. Testes novos cobrem os dois casos.
- APK: `handTrackingOnPc` passa a ser `true` por padrão quando não há preferência salva
  (instalações novas); uma escolha salva pelo usuário continua valendo. Novo patch reproduzível
  `0015-android-default-hand-tracking-to-PC.patch`.
- `start.sh`: comando `./start.sh hand-camera [20|21]` e variável `CAMTRACKVR_HAND_CAMERA`; o
  preset salvo em `~/.config/camtrackvr/hand_camera` é passado como `--hand-camera` ao serviço de
  mãos e à calibração de palma. Argumentos de `CAMTRACKVR_HANDS_ARGS` continuam vindo por último.
  Protocolo e transmissão de intrínsecos (CT-16 completo) ficaram fora deste escopo.
- Validação desta etapa: pytest 147 passed; JUnit `SettingsValueTest` 8 testes/0 falhas;
  `bash -n start.sh`; série 0001–0015 aplicada em clone temporário. Sem validação física em jogo.
- `start.sh`: novo `./start.sh hands-delegate [cpu|gpu]` (padrão `cpu`, salvo em
  `~/.config/camtrackvr/hands_delegate`, override `CAMTRACKVR_HANDS_DELEGATE`). No modo `gpu`
  o serviço sobe com `--delegate gpu` e o launcher exporta
  `__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia` só para o processo das mãos;
  sem isso o EGL do MediaPipe usava a Intel integrada, falhava (`GL_INVALID_ENUM`) e caía para
  CPU. Medição curta com VRChat aberto: `delegate=gpu` na GTX 750 Ti, inferência ~7,6–36 ms
  (CPU ~63–78 ms), ~28,6% de um núcleo, 0 erros; fps ~15 limitado pelo envio do celular.
- Launcher Steam: `./start.sh launch-options` inclui `XDG_CONFIG_HOME` apontando para o
  registro OpenVR isolado do xrizer (`openvr_config`). Sem isso, em instalação limpa sem
  `~/.config/openvr/openvrpaths.vrpath`, o Proton não encontra o registro (`Init_PathRegistryNotFound`)
  e o VRChat abre em modo desktop. O prompt de sudo no openSUSE Tumbleweed vem do GameMode
  (`cpugovctl`/`procsysctl`), não do runtime VR; `--no-gamemode` evita o prompt.

### Mãos: teto no celular, benchmark no PC e decisão de manter no PC (2026-12-23/24)

- Investigação no Redmi Note 8: teto de ~6–8 resultados/s do MediaPipe (GPU
  delegate confirmado; `IMAGE`/`LIVE_STREAM`/`VIDEO` equivalentes com mão em
  quadro; CPU/XNNPACK pior; clamp de resolução e conversão otimizada melhoram
  CPU/temperatura/latência, não FPS). Decisão: mãos no PC é o caminho principal;
  modo celular fica experimental.
- Benchmark do pipeline de mãos no PC: CPU ~18 fps (~1 núcleo, 255 MB); GPU
  NVIDIA ~30 fps (~0,47 núcleo, ~31% da GTX 750 Ti, 264 MB), 0 erros.
- Artefatos preservados fora do git em `bin/hand_bench_artifacts/` e
  `bin/MonadoPhone-camtrackvr-{teste,estavel}.apk`; resultados em
  `docs/REFERENCE.md` §B.9 e decisão em `docs/ROADMAP.md` §6.
- O APK de teste contém conversão YUV→RGBA otimizada e reuso de buffer
  (`experiment.diff`); o fonte do fork foi restaurado sem o experimento.

### Documentação e estado (2026-12-26)

- `README.md` enxugado e atualizado: requisitos mínimos/recomendados, nota de
  variação por hardware, bloqueio do ARCore no Redmi Note 8 sem câmera
  principal e resumo do que está em desenvolvimento e dos problemas atuais.
- `docs/STATE.md`, `docs/ROADMAP.md`, `docs/REFERENCE.md`,
  `docs/DEVELOPMENT.md`, `PROJECT_STATE.md` e `AGENT.md` alinhados com a
  decisão de mãos no PC, os benchmarks, o bloqueio do ARCore e o estado dos
  patches/artefatos locais.

### Braços pela webcam: fallback quando o celular perde a mão, fase 2b.C (2026-12-05)

- Novo patch `orig_patch/monado-phone/0009-driver-webcam-arm-fallback-for-the-controllers.patch`
  (novo `phone_arms.c`). Com `arms=true` no `config.cfg`, o driver recebe pulsos e cotovelos da webcam
  (UDP 5507, pacote `CTVA` de 72 bytes, relativos à cabeça) e os usa no controle só enquanto o
  celular não vê aquela mão. Detalhes:
  - Alinhamento webcam → espaço do jogo por giro + deslocamento. No começo assume que o usuário está
    de frente para a webcam; depois refina com um ajuste rígido ponderado sempre que as duas fontes
    veem a mesma mão, o que também acompanha a deriva do giroscópio.
  - A troca de fonte desliza a partir da última posição mostrada (150 ms), em vez de pular.
  - Com o fallback ligado, um pacote de mãos com mais de 300 ms é considerado velho.
  - `arms=false` (padrão) mantém o comportamento anterior.
- Novo `camtrackvr/arms/` e `python main.py --pose-arms`: MediaPipe Pose na webcam, pulsos/cotovelos
  em relação ao ponto médio das orelhas, só quando visíveis e dentro do quadro, com One Euro leve.
- `./start.sh arms [on|off|camera N|rotate 0|90|180|270|width|height]` e `./start.sh restart-arms`.
  O serviço `arms` sobe no fluxo padrão/headless quando ligado, aparece no `status` e grava
  `arms=true|false` no `config.cfg`.
- Testes:
  - Teste em C compilando o `phone_arms.c` real, com pacote gerado pelo codificador Python: giro
    estimado 74,5° (real 75°), erro de posição de 1,1 cm com ruído, transição suave e timeout corretos.
  - `tests/test_arms.py` (protocolo e conversão de eixos), 97 testes passando.
  - Série 0001–0009 aplicada sobre a base `b7c244e`: árvore idêntica ao fork.
  - Monado compilado sem avisos e instalado em `bin/`.
- Escala do corpo (`BodyScale`, `--height-cm`, `./start.sh arms altura CM`): as coordenadas de mundo
  do MediaPipe saem ~23% menores que o corpo real (braço + antebraço medidos: 44 cm; real ~57 cm
  para 1,70 m). Na T-pose a mão ficava ~13 cm curta e o avatar dobrava o cotovelo. Agora os vetores
  são escalados para o comprimento de braço esperado para a altura do usuário (0,332 × altura), com
  mediana móvel do braço medido. Escala inicial observada: 1,28.
- Primeiro teste em jogo (relato do usuário): funciona e as mãos ficaram mais estáveis; só o cotovelo
  ficava curvado na T-pose (corrigido acima, falta confirmar). No log do driver: giro convergindo
  para ~75° e `phone-webcam gap` de 10–14 cm.
- **Ainda não testado em jogo.** Os dados das sessões 2b.A não permitem estimar a precisão
  offline, porque o trace do celular é relativo à cabeça; o log do driver mostra essa distância ao vivo.

### Validação Pose + mãos, fase 2b.A (2026-12-05)

- Novo `tools/record_pose.py` (somente leitura): roda o MediaPipe Pose na webcam (ou em um vídeo, com
  `--video`) e grava em JSONL os pontos de cabeça, braços e quadril (mundo, imagem, visibilidade),
  com o custo do processo (CPU/RAM) a cada 5 s.
- Novo `tools/analyze_pose_hands.py`: alinha essa gravação com o `--trace-slots` das mãos pelo
  relógio do PC e mede cobertura (celular perdeu a mão × Pose viu), tremor, discordâncias de
  esquerda/direita e correlação/defasagem da velocidade do pulso.
- `--trace-slots` grava também `wall` (relógio do PC quando o resultado fica pronto); `t` continua
  sendo o timestamp do quadro do celular.
- `record_pose.py --rotate 90|180|270` (webcam de lado) e o relatório mostra o enquadramento (quanto
  tempo cada ponto fica fora do quadro). Trace das mãos ausente vira aviso, não erro.
- Primeira gravação real (só Pose, 107 s, C270 a 640x360): 0,45 núcleo, 289 MB, inferência de 25 ms,
  ~15 amostras/s, tremor do pulso ~0,7 cm; quadril fora do quadro em ~78% do tempo (ver docs/REFERENCE.md §G).
  O trace das mãos não foi gerado: o celular parou de enviar imagens antes da gravação.
- Sessão com as duas fontes (175 s): o celular perdeu cada mão em ~74% do tempo, e o Pose cobriu
  58–72% disso; tremor ~0,8 cm nos dois; 96% de concordância esquerda/direita. A webcam estava de lado
  sem `--rotate`: o relatório agora detecta o corpo "deitado" na imagem e indica o `--rotate`.
- Sessão 2 (webcam de lado, `--rotate 270`): corpo inteiro no quadro e o Pose cobriu ~95% do tempo em
  que o celular perdeu a mão (os dois juntos perderam só ~3%); tremor 0,7 cm em ambos.
- `record_pose.py`: o limite de taxa agora segue uma agenda (antes, com câmera de 30 fps e limite de
  20/s, só aceitava ~12/s) e grava também joelhos, tornozelos e pés.
- Testado com vídeo gerado (Pose lite: ~30 ms por quadro sem pessoa) e dados simulados (defasagem
  exata em sinal limpo, ±40 ms com ruído e movimento de alcançar e parar). **Ainda sem sessão real:**
  não havia webcam conectada.

### GameMode e earlyoom (2026-12-05)

- `./start.sh launch-options` acrescenta `gamemoderun` antes do `%command%` quando o GameMode está
  instalado (`--no-gamemode` tira): governor `performance` (i5-3570 fixo em 3,8 GHz) só durante o jogo.
- Novo `./start.sh oom-setup [--apply]`: grava em `/etc/default/earlyoom` (com cópia
  `.camtrackvr.bak`) `-m 5 -s 100,100`, que decide só pela RAM disponível, porque com zram de 2x a RAM
  pode acabar antes do swap. Também `--prefer VRChat.exe` e `--avoid` para Monado, mãos (`python`),
  X/compositor e áudio. Argumentos validados com `earlyoom --dryrun` e aspas conferidas no journal do
  serviço. Ainda não aplicado nem testado sob pressão de memória real.

### Qualidade do stream: bitrate e deblocking (2026-12-05)

- Novo patch `orig_patch/monado-phone/0008-driver-optional-x264-deblocking-for-the-phone-stream.patch`
  (`phone_net.c`): chave `deblock=A,B` (-6..6; `0,0` = força normal do x264) religa o filtro de
  blocos que o `speed-preset=ultrafast` desliga, via `option-string=deblock=A,B` (o `:` separa opções
  no `option-string`, por isso a vírgula). Sem a chave ou com `off`, nada muda.
- `./start.sh perf bitrate KBPS` (2000–40000; padrão 18000, faixa sugerida 14000–22000) e
  `./start.sh perf deblock off|A,B` (padrão `0,0`), gravados no `config.cfg` ao subir o Monado.
- Medido com `gst-launch` a 1600x768/60: antes `deblock=0:0:0` (desligado), agora `deblock=1:0:0`.
  O deblocking custa ~3–5% a mais de CPU no x264; ir de 8 para 22 Mbit/s, de 0 a ~15% no pior caso
  (ruído). Contexto: em jogo, a GPU ficou em ~40% a ~900 MHz (relato do usuário) com
  compositor 98%, `screen_scale` 0.94 e 45 Hz.

### Desempenho configurável: escala do compositor, screen_scale e Hz (2026-12-05)

- Novo patch `orig_patch/monado-phone/0007-driver-configurable-refresh-rate-and-render-scale.patch`
  (`phone_hmd.c`): `refresh_hz` (30, 45 ou 60; padrão 60) define o intervalo nominal do HMD, que
  dita o ritmo do compositor e do jogo; `screen_scale` (0.5–1.0; padrão 1.0 no driver) escala
  `screen_w/screen_h` antes de montar tela, olhos e distorção. Dimensões físicas intactas, então
  FOV e distorção não mudam. O log do Monado mostra a resolução e a taxa resultantes.
- `./start.sh perf [comp PCT | scale FATOR | hz 30|45|60]` (menu: `p`), salvo em
  `~/.config/camtrackvr/perf`. Padrões do `start.sh`: compositor 90% (em vez dos 140% do Monado),
  `screen_scale` 0.90, 60 Hz. Ao subir o Monado, exporta `XRT_COMPOSITOR_SCALE_PERCENTAGE` (um
  valor já definido no ambiente prevalece) e grava `screen_scale`/`refresh_hz` no `config.cfg`.
  `CAMTRACKVR_COMP_SCALE`, `CAMTRACKVR_SCREEN_SCALE` e `CAMTRACKVR_REFRESH_HZ` sobrepõem o salvo.
- Compilado sem avisos; série 0001–0007 validada sobre a base. Ganho de FPS e nitidez em jogo
  ainda **não medidos**.

### Vazamento de memória do stream (2026-12-05)

- Novo patch `orig_patch/monado-phone/0006-driver-free-per-frame-stream-command-buffers.patch`
  (`phone_stream.c`): o `VkCommandBuffer` alocado a cada frame apresentado (pool `TRANSIENT`, nunca
  resetado) agora é liberado depois que o fence sinaliza. Antes, o `monado-service` crescia durante
  toda a sessão (apontado em `docs/REFERENCE.md` §B.7).
- Falha em `vkEndCommandBuffer`/submit descarta o frame em vez de enfileirar um fence que nunca
  sinaliza (a thread de readback travaria) e restaura o estado de layout das imagens.
- `stream_destroy()` espera (até 1 s) as cópias em andamento antes de liberar fences e buffers.
- Compilado sem avisos e série 0001–0006 validada sobre a base `b7c244e`. Curva de RSS em sessão
  real ainda **não medida** (ver `docs/REFERENCE.md` §C).

### Opções de inicialização do Steam (2026-12-03)

- `./start.sh launch-options [--no-nvidia]` imprime a linha de inicialização do VRChat (xrizer + Monado)
  com os caminhos resolvidos, cria o atalho fixo `~/.local/share/camtrackvr/monado-bin -> bin/` e
  regenera `bin/openxr_monado-dev.json` (`tools/write_monado_manifest.sh`, também usado pelo `compile.sh`).

### Suavização das mãos selecionável (2026-12-03)

- `./start.sh euro [NIVEL]` (menu: `e`) escolhe o nível One Euro: `muito-suave` (padrão do
  `start.sh`, 0.5/6), `suave` (0.65/7), `padrao` (0.8/8, o padrão da CLI) e `sensivel` (1.2/12). Nível
  salvo em `~/.config/camtrackvr/euro_preset`; `CAMTRACKVR_EURO` sobrepõe. Novo `./start.sh restart-hands`.
- `--trace-slots FILE` (diagnóstico opt-in) grava etiquetas/pulsos/slots por quadro.
- Revertida a correção por votação de etiqueta no `HandSlotTracker` (tornou o uso impossível).

### Dependências como patches (2026-12-02)

- Novos `apply_patch.sh`, `compile.sh`, `install_deps.sh`, `orig_patch/monado-phone/` (5 patches
  sobre a base `b7c244e`), `third_party/` e `bin/` (ignorados) e `NOTICE.md`. Validado em clone
  limpo: árvore idêntica à do fork, APK e Monado compilam do zero (561 alvos).
- `start.sh` usa `bin/` quando existe (fallback para `~/src/monado-phone/build`).
- Removido `integrations/monado-phone/` (patch defasado, substituído por `orig_patch/`).

### Desempenho do headset e estabilidade das mãos (2026-12-02)

- Nova `tools/measure_bottleneck.py` (somente leitura): CPU por processo e por thread do
  `monado-service`, GPU, bitrate real, contadores do celular via adb e fps/inferência das
  mãos. Primeira medição: vídeo decodificado no celular ~50 fps (tela 60), rede 4,3 Mbit/s
  sem travamentos, CPU 55% (sem saturar), GPU 74%, mãos ~10 fps limitadas pela entrada.
- Stream PC→celular: `bitrate_kbps` 4000 → 8000 e `stream_w`/`stream_h` 1280x720 →
  1600x768 (config do PC e padrões do app). Jogabilidade confirmada pelo usuário;
  FPS do jogo e carga da GPU não foram re-medidos.
- Câmera de mãos no app (`PhoneFrameSender`): pede a maior faixa `CONTROL_AE_TARGET_FPS_RANGE`
  (até 30), filtro de intervalo com tolerância de 0,8x (o filtro estrito deixava passar
  1 de 2 quadros: 7,5 fps reais) e padrão de 12 para 20 fps. Resultado: ~15 fps reais
  na câmera e no serviço de mãos (inferência 40-46 ms).
- `HandSlotTracker`: correção de mão travada no lado errado por votação da etiqueta do
  MediaPipe (<=2 de 15 detecções concordando com o slot). Sem validação em jogo.

### Tracking de mãos no PC (2026-11-30)

- Corrigido o travamento da câmera auxiliar após ~80 frames: o app agora captura
  YUV_420_888 e comprime JPEG na CPU, em vez de usar o encoder JPEG de hardware
  do Redmi (limitado a 1 job, `ongoing job already reach max 1`). Padrão ajustado
  para 12 fps / JPEG q50.
- Corrigido `HandEstimator.convert_landmarks()` para aceitar containers de
  landmarks do MediaPipe (`NormalizedLandmark`), não apenas arrays numpy. Sem
  isso, qualquer mão detectada causava `float() argument ... not 'NormalizedLandmark'`.
- Validado no Redmi Note 8: 1835 frames seguidos sem travar câmera, ~10 fps
  estáveis, 0 erros; mão real detectada gerou pacotes de 261 bytes (21 landmarks)
  na UDP 5504, visíveis como `Hand-Tracking Left/Right` no `hello_xr`.
- Brilho da tela do app do fork reduzido de 100% para 65% por padrão,
  ajustável em Configurações → Tela (20–100%).
- Novo módulo `camtrackvr.hands`: recebe JPEG do celular (UDP 5505), executa
  MediaPipe HandLandmarker no PC e publica os 21 landmarks por mão em UDP 5504
  para o `monado-service`, sem alterar o driver.
- `python main.py --phone-hands` (ou `--source local` para testar com webcam).
- No fork do app: modo “Tracking de mãos no PC”, com envio JPEG por Camera2 em
  vez de MediaPipe no celular, reduzindo calor e consumo de bateria.
- Pipeline validada com webcam local (~24 fps) e emissor JPEG simulado (~15 fps).

### Migração para Monado (2026-11-29/30)

- HMD funcionando via Monado (fork monado-phone) — patch em
  `integrations/monado-phone/`: vídeo H.264 (x264), pose 3DOF por sensores,
  descoberta por IP/broadcast, decodificação em thread própria, lente no
  celular (k1, k2, separação, zoom) e mãos por câmera auxiliar Camera2.
- Caminho SteamVR congelado: compositor derruba a GTX 750 Ti (Xid 13).
- Camada Vulkan de compatibilidade (`tools/vulkan_compat/`) e
  `tools/start_steamvr_compat.sh`, mantidas como histórico.

### Adicionado

- Probe de direct mode do SteamVR Linux no driver OpenVR.
- Captura das texturas finais do compositor via Vulkan external memory FD.
- Cena de teste com tabuleiros diferentes por olho (`camtrackvr_scene_probe`).
- Receptor Android de H.264/RTP com MediaCodec e renderização lado a lado.

### Alterado

- Transporte de pose do Android e processamento de sequência no HMD virtual.
- Cálculo do timestamp RTP para o clock de 90 kHz.
- Parser Annex-B e fronteiras de NALs do stream H.264.

### Corrigido

- Receptor Android usando a porta UDP configurada.
- Descarte incorreto do primeiro frame quando o timestamp anterior era zero.

### Em validação

- Estabilidade do `vrcompositor` após a conexão de um app: ainda há watchdog em
  `WaitForPresent`. Não considere o fluxo de vídeo concluído até uma sessão longa
  e estável no celular.
