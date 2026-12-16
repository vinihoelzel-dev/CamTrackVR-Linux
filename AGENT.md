# AGENT.md — Instruções para o agente de IA

Este é o documento de trabalho do agente de IA neste repositório. O
`README.md` da raiz é o guia do usuário comum. **Não crie novos `README.md`
dentro de subpastas.** Toda documentação de engenharia, estado atual e plano de
correção deve ficar neste arquivo ou em `docs/`.

---

## 0. Retomada rápida (atualizado 2026-12-16) — LEIA PRIMEIRO

**Estado:** o HMD funciona de ponta a ponta via **Monado** (fork monado-phone aplicado como patches):
vídeo H.264 1600×768 a 60 Hz, pose 3DOF por sensores, correção de lente no celular e mãos publicadas
em `XR_EXT_hand_tracking`. O caminho SteamVR continua congelado (derruba a GTX 750 Ti com `Xid 13`).

**Mãos: dois caminhos no app, e o padrão deste APK é o do celular.** O toggle
*Configurações → Rastreamento → Tracking de mãos no PC* vem **OFF**; com ele OFF o celular roda o
MediaPipe (GPU) e manda `HandsPacket` na 5504. Com ele **ON** o celular só manda JPEG na 5505 e o PC
roda `main.py --phone-hands`. O caminho do PC é o validado nas sessões reais; o do celular ainda não
tem paridade (falta `slots`, One Euro, tilt, focal calibrada).

**P0 medido em 2026-12-16 (01:00, caminho do celular, 60 amostras em 159 s):**

| Métrica | Caminho do PC (referência) | Caminho do celular (P0) |
|---|---|---|
| Inferência | 44–60 ms/frame no i5-3570 | ~115 ms/frame (1/8,73) no Adreno 610 com GPU |
| Taxa de mãos | 12–15 fps | **8,7 fps** (estável, limitada pela inferência) |
| CPU consumida | ~0,9 núcleo **do PC** | ~1,5 núcleo **do celular** (146–166%) |
| Temperatura do celular | pico 54,5 °C na instalação/dexopt (sessão PC não instrumentada) | **CPU 71,2 °C**, GPU 59,3 °C, câmera 58,3 °C, bateria 36,5 °C |
| Rede celular→PC | 2,2–3,0 Mbit/s (JPEG q50, 864×480) | 0,06–0,12 Mbit/s (261–513 B/pacote) |
| CPU total do PC | ~64% | ~42% (mãos fora do PC) |

**Conclusão do P0:** o caminho do celular funciona, mas neste aparelho sai **mais lento e bem mais
quente** que o do PC — o custo só muda de máquina, e vai para o lado com menos folga térmica. Antes de
portar `slots`/One Euro, decidir com número entre (a) otimizar o modo celular (480×270, limite de fps,
conversão YUV mais barata), (b) manter o PC e atacar o encode JPEG de 30,3 ms do celular, ou (c) o
relay fino no PC. Roteiro, critérios e limitações do teste: `hands-phone.md`. Plano completo: seção 1
do `future.md`.

**Layout do repositório (desde 2026-12-15; `third_party/` e `bin/` são ignorados pelo Git)**

| Item | Estado/local |
|---|---|
| Fork monado-phone | `third_party/monado-phone`, branch `camtrackvr`, base `b7c244e`; recriado por `./apply_patch.sh` |
| Patches | `orig_patch/monado-phone/0001..0009` (clone limpo + `git am` = árvore do fork) |
| Build | `./compile.sh app` → `bin/MonadoPhone-camtrackvr.apk` (87 MB); `./compile.sh monado` → `bin/monado-service` (109 MB), `bin/libopenxr_monado.so`, `bin/openxr_monado-dev.json` |
| Dependências do build | `JAVA_HOME=/usr/lib64/jvm/java-21-openjdk`, `ANDROID_HOME=$HOME/Android/Sdk` (SDK 37, plataforma `android-37.0`, build-tools 36/37) |
| APK instalado | `bin/MonadoPhone-camtrackvr.apk`, sha256 `0174a400…0dde037`, instalado em 2026-12-15 23:20 (`org.tom.monadophone` 1.0) |
| Config do PC | `~/.config/monado-phone/config.cfg` (`codec=h264`, `k1=0`, `k2=0`, tela 2260×1080) |
| Celular | Redmi Note 8 (`ginkgo`), **PixelOS Android 17 (SDK 37)**, IP `192.168.18.149`; adb USB `d79a68df` e Wi-Fi `192.168.18.149:5555`; câmera de mãos **ID 20** (lente limpa) |
| PC | `192.168.18.3` (`enp3s0`), openSUSE Tumbleweed, X11 |

**Firewall e ambiente (reverter só com OK).** O PC usa **firewalld**, não `ufw` (o README ainda
mostra `ufw`). Regras ativas, restritas à sub-rede, na zona `public` (`enp3s0`):

```text
5500/udp (descoberta)   5501/tcp (config)   5503/udp (pose)   5504/udp (mãos)
5505/udp (JPEG das mãos)   5555/tcp (adb Wi-Fi)   9004-9006/udp (caminho antigo)
```

Atenção: `firewall-cmd --reload` **não aplicou** as regras nesta máquina (ficavam só no
`--permanent`); foi preciso `sudo systemctl restart firewalld`. Conferir com
`firewall-cmd --list-rich-rules`. Driver NVIDIA 580; `steamvr.vrsettings` com
`motionSmoothing:false`; `config.cfg` com k1/k2=0; camada Vulkan em
`~/.local/share/camtrackvr/vulkan-layer/`.

**Como subir tudo (ordem importa)**

1. Abrir o app no celular primeiro (ele faz beacon em 239.1.1.1:5500 e retenta a config na 5501).
2. No PC: `./start.sh` (menu) ou `./start.sh monado -d`; esperar
   `ok: o Monado encontrou o celular (Phone HMD)`. O prober só descobre o celular **na
   inicialização**: se o app estava fechado, o serviço sobe com HMD simulado e é preciso
   `./start.sh restart-monado`.
3. Mãos no modo PC (o validado): `.venv/bin/python main.py --phone-hands` **ou** `./start.sh headless`,
   que sobe mãos + Monado + xrizer na ordem certa. No app, ligar *Tracking de mãos no PC*.
4. Jogo: `./start.sh launch-options` imprime a linha do VRChat com o `XR_RUNTIME_JSON` apontando para
   `bin/openxr_monado-dev.json` (o apontamento errado faz o jogo cair no modo desktop com
   `Init_InterfaceNotFound`).
5. Diagnóstico: `./start.sh status`, `./start.sh logs monado` / `logs hands`, e o sampler de 60 s em
   `hands-phone.md`.

Observado em 2026-12-16: sem nenhum cliente OpenXR conectado, o `monado-service` iniciado por
`restart-monado` encerrou sozinho com `Server exiting: '0'` após ~1 min (o `monado -d` seguiu de pé).
Para medir ou jogar, mantenha um cliente aberto.

**Mãos — os dois fluxos**

```text
modo PC (toggle ON, o validado):
  celular Camera2 20 @864x480 -> YUV->JPEG q50 na CPU (30,3 ms/frame, 12-15 fps) -> UDP 5505
    -> MediaPipe no PC (44-60 ms) -> slots -> One Euro -> calibracao -> UDP 5504

modo celular (toggle OFF, padrao do APK):
  celular Camera2 20 @640x360 -> MediaPipe GPU (~115 ms/frame) -> UDP 5504
    (sem slots, sem One Euro, sem tilt: paridade pendente)
```

- No app: `Configurações → Rastreamento → Tracking de mãos no PC`, câmera **ID 20**, `useArCore=false`.
- Modo PC validado em 2026-11-30/12-02: 1835 frames sem travar câmera, ~10–15 fps estáveis, 0 erros;
  pacotes de 261 B/mão na 5504; `hello_xr` mostra `Hand-Tracking Left/Right (unobstructed): 'Phone HMD'`;
  nenhum `Xid 13`. Bugs corrigidos: encoder JPEG de hardware do Redmi (travava após ~80 frames) →
  captura YUV + compressão na CPU; e `convert_landmarks()` aceitando `NormalizedLandmark`.
- Paridade que falta no modo celular (bloqueante antes de remover o PC): `slots.py`, One Euro,
  tilt e focal calibrada (`focalLength = handWidth` dá ~44% de erro contra o preset 0,693×W), palma
  fixa em 0,09 m. Números e checklist: `hands-phone.md` e `future.md` §1.
- Testes: `pytest` → 98 passando; `tools/verify_geometry.py --synthetic` e `tools/ui_smoke.py` OK.

**Recompilar e reinstalar:**

```bash
export JAVA_HOME=/usr/lib64/jvm/java-21-openjdk ANDROID_HOME=$HOME/Android/Sdk
./compile.sh app                 # -> bin/MonadoPhone-camtrackvr.apk
adb install -r -d bin/MonadoPhone-camtrackvr.apk
./compile.sh monado              # -> bin/monado-service + runtime JSON
```

O build de `monado` é demorado (o anterior levou ~4 min e passou dos 2 min padrão de timeout da
ferramenta). `third_party/` e `bin/` não entram no Git.

### Histórico técnico (2026-12-01 a 12-03) — detalhes ainda válidos

> Caminhos e IPs citados neste bloco são do layout antigo (`~/src/monado-phone`, celular
> `192.168.18.140`); o estado atual é o das tabelas acima. O conteúdo técnico (slots, suavização,
> corrida do `LensRenderer`, escolha da câmera 20, `start.sh`) continua válido.

**Atualização 2026-12-01 (VRChat via xrizer + Monado)**

- VRChat abre em VR com xrizer. Causa de `Init_InterfaceNotFound` /
  `ERROR_RUNTIME_UNAVAILABLE` no xrizer (`~/.local/state/xrizer/xrizer.txt`):
  build do Monado dessincronizado (só o `monado-service` recompilado). Sempre
  rodar `ninja -C ~/src/monado-phone/build` inteiro; o `start.sh` agora avisa.
- Mãos nas juntas OpenXR (`phone_hmd_get_hand_tracking`): o `hand_pose` não pode
  carregar o punho (o `b_hand_tracker` o compõe de novo) e as juntas precisam de
  orientação válida (o xrizer a usa sem checar flags). Corrigido; validado com
  cliente OpenXR headless + mão sintética (junta em LOCAL == grip do controle;
  relativo à cabeça == landmarks enviados). Falta validar com mão real no jogo.
- Pose da mão no jogo vem do controle `Phone Left/Right Controller`
  (`khr/simple_controller`), não do hand tracking; o controle ainda não tem botões.
- `swap_handedness` do estimador é `False` por padrão (rótulos do MediaPipe
  usados como vêm, validado pelo usuário); `--swap-handedness` inverte.
- App Android: rotação/tela apagada derrubava a sessão (pose, vídeo, config) e
  não religava no modo lente. Agora `screenOrientation=landscape` e
  `MonadoDriver.ensureStarted()` no `surfaceCreated`; verificado no aparelho
  (tela off/on religa e a pose volta a ~180 pacotes/s). APK instalado.
- Tentativa descartada (revertida a pedido): `phone_controller.c` com mão perdida
  mantendo pose/repouso. Bloqueou o hand tracking; o driver voltou a devolver
  pose inválida (`flags=0`) para mão não detectada. Hand tracking validado
  visualmente pelo usuário; o desencontro das mãos no jogo é tratado como
  problema do xrizer (v0.6 não lê `locationFlags`, `bActive` fixo em true).
- **Causa das mãos coladas no VRChat:** o rótulo `Left`/`Right` do MediaPipe oscila
  quadro a quadro para a MESMA mão (38% dos pacotes mudavam de flag; ao trocar o
  rótulo o punho saltava só ~3 cm, contra ~40 cm entre as duas mãos reais). O
  xrizer entrega certo dado sintético e o replay de quadros com duas mãos; só o
  replay da gravação completa reproduzia as mãos sobrepostas. Correção:
  `camtrackvr/hands/slots.py` (`HandSlotTracker`) escolhe o lado por continuidade do
  punho (≤15 cm, ≤0,8 s) e só usa o rótulo sem histórico; ligado por padrão em
  `HandEstimatorConfig.stabilize_handedness`, `--no-stabilize-hands` desliga.
  Medido ao vivo: trocas de lado de 111 para 0, mudanças de flag 38% -> 6%.
  Testes em `tests/test_hands_slots.py`.
- **Suavização dos landmarks** (mãos tremendo): `camtrackvr/hands/smoothing.py`
  (`HandSmoother`, filtro One Euro por lado; cutoff guiado pela velocidade média da mão
  e eixo de profundidade mais filtrado, pois é o mais ruidoso). Padrão afinado na
  gravação real: `min_cutoff=0.8 Hz`, `beta=8` (era 10; ajustado a pedido, sem validação), `depth_scale=0.6`. Reinicia em salto
  >15 cm ou lacuna >0,5 s. Flags: `--no-smoothing`, `--smooth-min-cutoff`,
  `--smooth-beta`, `--smooth-depth-scale`. Medido: tremor da mão -62% / dedos -66% na
  gravação, atraso mediano 1,9 cm em movimento rápido; ao vivo 0,95->0,50 cm (mão) e
  0,90->0,36 cm (dedos). Testes em `tests/test_hands_smoothing.py`.
- **Tela preta/congelada no celular (2026-12-02) — causa raiz: corrida no `LensRenderer`.**
  O vídeo Monado -> celular estava bom (~490 pacotes/s ≈ 4,7 Mbit/s; decoder entregando 60
  quadros/s), mas a `SurfaceTexture` parava de avisar quadros novos depois de um número
  aleatório de quadros (9, 15, 81, 269, 455...) enquanto o `onDrawFrame` seguia a 60 Hz.
  `onDrawFrame` fazia `updateTexImage()` e só depois `newFrame = false`: um quadro que
  chegasse no meio tinha o aviso apagado, a fila nunca esvaziava e os quadros seguintes só
  substituíam o pendente sem disparar `onFrameAvailable` -> imagem congelada para sempre.
  Correção: limpar a flag ANTES do `updateTexImage` e detectar quadro novo por
  `SurfaceTexture.timestamp`. Validado: 75 s contínuos, 0 travamentos (antes parava em
  segundos). Descartados: calor, câmera de mãos, rede, decoder. Reiniciar/recriar a tela
  só funcionava por sorte, por isso o "botão de recarregar" não ajudava.
  **Watchdog de vídeo** (`MonadoDriver.videoWatchdog`) fica como rede de segurança: >=20
  pacotes RTP/s sem quadro novo por 5 s (só em primeiro plano) -> recria a UI; se ainda
  travado em <25 s, reinicia a sessão; no máximo 2 recuperações seguidas (depois só avisa),
  para não ficar reiniciando decoder/câmera em laço. Logs `V/LensRenderer: diag` e
  `D/MonadoDriver: video stalled` mostram pacotes/decodificados/exibidos por segundo.
  O Steam só aceita reabrir o VRChat ~1,5 min depois de encerrá-lo.
- **Receptor de quadros do PC (`hands/receiver.py`):** a sequência do app volta a 0 a cada
  abertura e o PC descartava tudo com `seq <= última` como duplicado -> depois de reabrir o
  app o tracking de mãos ficava morto até a nova sequência passar da antiga. Agora um salto
  para trás > 64 é tratado como reinício do emissor (`stats.restarts`). Testes em
  `tests/test_hands_receiver.py`. Validado reiniciando o app.
- Observação: com câmera + decodificação 60 fps + GL, a bateria do celular sobe rápido (40
  -> 48 °C em poucas horas); cai ~1 °C/2 min com o app fechado. Não era a causa do
  congelamento, mas vale monitorar em sessões longas.
- **Câmera de mãos: ID 20 a 864x480 (decisão de 2026-12-02, medida no aparelho).**
  - 21 = ultra-wide 8 MP (HFOV 95,6°, pixel 1,12 µm) com a LENTE INTERNA SUJA: imagem
    enevoada e sem contraste. 20 = 2 MP (1600x1200, pixel 1,75 µm, lente 1,94 mm, sensor
    2,8x2,1 mm, HFOV 71,6°, RGGB, foco fixo): imagem limpa, unhas visíveis. 22 = macro com AF.
  - Hiperfocal em dioptrias: 21 = 1,79 D (0,56 m), 20 = 2,23 D (0,45 m); foco fixo nítido de
    ~0,3 m ao infinito nas duas. Ambas oferecem YUV 1280x720; usar 864x480 (nativo da 20,
    ~1,8x os pixels de 640x360; 905x509 não existe no hardware).
  - A/B (script `camab.py`, ~100 quadros/fase, mão humana: variação entre rodadas existe):
    tremor relativo (% do tamanho da palma, mão parada perto/longe): 21@640 = 3,46/5,16;
    20@640 = 2,22/3,70; **20@864x480 = 1,58/2,58** (-54%/-50% vs 21@640).
    JPEG q50: 21@640 = 16-23 kB (ruído), 20@640 = 11-15 kB, 20@864 = 18-25 kB (máx. 31,7),
    20@1280x720 = 51,8 kB médio / **63,5 kB máx. (colado no limite de ~65 kB de um datagrama
    UDP)** -> 720p é frágil sem fragmentação própria. Decodificar no PC: 0,9 / 1,9 / 4,0 ms.
    Inferência do MediaPipe praticamente igual (~44-60 ms; o detector de palma é 192x192).
    Conversão YUV->JPEG no CELULAR: 23,2 ms (640x360) -> **30,3 ms (864x480, +31%)** -> 47,1 ms
    (1280x720, +103%).
  - Cobertura: o campo estreito da 20 cobre ~±29 cm a 40 cm (a 21 cobria ±44 cm). No teste de
    mover as mãos, a detecção com a 20 foi 0,33-0,37 (a 21: 0,89), mas o movimento da mão
    variou entre rodadas (faixa de `u` do punho), então é indício, não prova.
  - Aplicado: app com `hand_camera_id=20`, `hand_frame_width=864`, `hand_frame_height=480`
    (SharedPreferences; sem UI para o tamanho); CLI `--hand-camera {20,21}` (padrão 20) escolhe
    o preset de focal: 20 -> 0,693, 21 -> 0,454; `--focal-scale` sobrescreve. Para voltar à 21:
    `hand_camera_id=21` no app e `--hand-camera 21` no PC.
- **`start.sh` (revisão de 2026-12-02):** novo `./start.sh headless` (alias `nogui`, menu `H`):
  o fluxo do `default` SEM a interface Qt (`main.py`); sobe mãos + Monado + xrizer através do
  `start_stack` compartilhado, espera o modelo de mãos e supervisiona até Ctrl+C (encerra só o
  que ele iniciou; serviços já em execução são respeitados). Também: `restart-monado` (menu
  `r`); `wait_monado_phone` verifica se o Monado achou o celular (ele só procura na
  inicialização; senão sobe com HMD simulado) e orienta a reabrir o app; `wait_hands_ready`;
  `CAMTRACKVR_HANDS_ARGS` repassa argumentos ao serviço de mãos (ex.: `--hand-camera 21`);
  `status` mostra celular no Monado, config TCP 5501, fps das mãos e VRChat; `logs` aceita
  `hands`. Validado a quente, a frio (Ctrl+C encerra tudo) e com o app fechado (aviso).
- Focal da câmera 21 (Redmi Note 8): preset `--hand-camera 21` = 0,454
  (1,66 mm / 3,656 mm, ~95,6° HFOV); com 1,0 a profundidade das mãos saía ~2,2x
  maior.
- `tests/test_osc.py::test_pipeline_sends_without_calibration_profile` é
  instável sob carga (espera 0,5 s).

**Próximas tarefas, em ordem**

1. **Fechar o P0:** repetir a medição a frio, com as mãos no quadro e com o VRChat aberto (o número de
   8,7 fps foi com o celular já quente e sem cliente OpenXR). Registrar em `hands-phone.md`.
2. **Otimizar o modo celular antes de portar nada:** 480×270, limite explícito de fps e conversão
   YUV mais barata; meta ~12 fps sem passar de ~55 °C no CPU.
3. **Decidir** entre tudo-no-celular, manter o PC (atacando o encode JPEG de 30,3 ms) ou o relay fino —
   com os números das etapas 1–2, não por estimativa.
4. Se o modo celular ficar: portar `slots` → One Euro → conversão/tilt/calibração (ordem e testes em
   `hands-phone.md` §5).
5. Ajustar a lente no Shinecon G06 e anotar os valores bons (atuais: `sep=-0.035`, `k1=0.20`,
   `k2=-0.05`, `zoom=1.00`, `lens_test_pattern=true`).
6. Sessão longa (≥ 30 min) com temperatura do celular, latência e frames descartados.
7. Body tracking/full body junto com o HMD (seção 3 do `future.md`), só depois de resolver o orçamento
   de CPU das mãos.
8. Levar mãos para OpenVR/SteamVR via xrizer/OpenComposite — **não testar sem autorização explícita**.

**Não fazer:** testar app OpenVR + pose no SteamVR nesta máquina (congela o PC no driver 580); voltar o
Monado a `codec=h265` (sem encoder HEVC aqui); alimentar o MediaCodec no loop de rede (causa perda de
pacotes); tentar root/overclock de GPU no Redmi (ginkgo/PixelOS sem root — `adb root`, `su` e Magisk
indisponíveis); commitar sem aprovação; alterar a pose 3DOF/ARCore durante o teste de mãos.

---

## 1. Objetivo do projeto

Transformar o CamTrackVR em um sistema de VR em que um smartphone Android,
montado em um headset Shinecon G06, funcione como HMD do SteamVR:

- O telefone envia orientação 3DOF e vídeo da câmera POV ao PC.
- O PC rastreia mãos e corpo, integra tudo ao SteamVR por um driver próprio e
  devolve os frames estéreo ao telefone.
- O telefone decodifica e renderiza os dois olhos com correção óptica.

O objetivo final é **um HMD funcional**, não apenas um dispositivo que aparece
na lista do SteamVR.

### Hardware de referência

- CPU Intel Core i5-3570.
- 12 GB DDR3.
- NVIDIA GTX 750 Ti, 2 GB (driver 580.196.07 desde 2026-11-29 19:40; antes 550).
- openSUSE Tumbleweed, sessão X11 (o projeto também roda em CachyOS/Arch; `install_deps.sh` não cobre
  zypper).
- Redmi Note 8 (`ginkgo`) com **PixelOS Android 17** (SDK 37); câmera principal quebrada e ultra-wide
  (ID 21) desfocada — usar a câmera **ID 20** (lente limpa).

### Restrição de escopo importante

O `AGENT.md` original proíbe o uso do ALVR como dependência, servidor, cliente,
fallback ou solução de streaming. Essa proibição foi **confirmada em
2026-11-29**: o usuário informou que o ALVR quebra no sistema atual, portanto
adotá-lo não é uma opção. Ver `docs/VIDEO_DECISION.md`.

O ambiente foi limpo em 2026-11-29: `vrcompositor` voltou ao binário original
do SteamVR e o driver `alvr_server` foi removido do `vrpathreg` (Correção 2).
Não reintroduzir o wrapper, mesmo como “teste temporário”.

---

## 2. Regras invioláveis

1. **Não use ALVR** sem uma decisão explícita do usuário alterando o escopo.
2. Não invente funções, componentes ou extensões de API.
3. Não declare algo funcional apenas porque compilou.
4. Não esconda limitações técnicas.
5. Não remova funcionalidades existentes para simplificar a implementação.
6. Não substitua código funcional por stubs.
7. Não desative testes para fazer uma implementação passar.
8. Não faça operações destrutivas no Git nem no registro do SteamVR sem
   confirmação explícita.
9. Não crie um segundo pipeline de tracking corporal: reutilize o existente.
10. Não ocupe portas já usadas: 5500 (descoberta), 5501 (config), 5502 (vídeo), 5503 (pose),
    5504 (mãos), 5505 (JPEG das mãos), 5507 (braços) — 5506 está reservada para a posição da cabeça
    proposta —, 9000 (OSC), 9002 (controles), 9003 (pose do driver), 9004 (relay de pose), 9005 (POV)
    e 9006 (estéreo).
11. Preserve filas limitadas e descarte de frames antigos.
12. Execute build e testes após cada mudança.
13. Registre comandos, resultados e evidências neste arquivo ou em `docs/`.
14. Quando depender de hardware físico, crie testes simulados para a lógica.

---

## 3. Mapa do repositório

| Caminho | Responsabilidade |
|---|---|
| `camtrackvr/app.py`, `camtrackvr/ui/` | Aplicação Qt, prévia, calibração, diagnósticos e configurações. |
| `camtrackvr/core/` | Captura, MediaPipe Pose, filtros, coordenadas, geração de trackers e pipeline corporal. |
| `camtrackvr/osc/` | Protocolo OSC do VRChat e diagnóstico. |
| `camtrackvr/steamvr/` | Protocolo CTHP, relay, simulador, monitor, bridge de controles, receivers e senders de vídeo. |
| `android_hmd/` | App Kotlin: sensores, Camera2, encoder H.264/RTP, receptor RTP/MediaCodec e renderização estéreo. |
| `steamvr_driver/` | Driver OpenVR em C++: HMD 3DOF, dois controles, probe de display, `IVRDriverDirectModeComponent` opcional (`CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE`), captura Vulkan → H.264/RTP em `src/frame_streamer.{h,cpp}` (`CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE`) e implementação legada/quebrada de `IVRVirtualDisplay`. |
| `orig_patch/monado-phone/` | Patches (`format-patch`) das mudanças CamTrackVR sobre o fork monado-phone (base `b7c244e`): H.264, pose 3DOF por sensores, descoberta por IP/broadcast, decoder em thread própria. |
| `tools/` | Verificação de geometria, smoke test da UI, listener OSC, download do modelo, `stream_steamvr_x11.py` (captura diagnóstica do desktop), `start_steamvr_compat.sh` (abre o SteamVR com a camada Vulkan de compatibilidade) e `vulkan_compat/` (fonte dessa camada). |
| `tests/` | Testes Python do pipeline existente. |
| `docs/` | Auditorias, decisões, bloqueios e o relatório técnico histórico. Estado atual na seção 4 deste arquivo. |
| `README.md` | Guia do usuário comum (único README do repositório). |
| `AGENT.md` | Este documento. |

---

## 4. Estado atual verificado

Data da verificação: **2026-11-29**. Distinga sempre o que foi executado do que
é apenas documentado.

> **Histórico.** As seções 4.1–4.4 e 5 descrevem o caminho SteamVR/driver OpenVR de 2026-11-29 e ficam
> como registro. O estado atual (Monado por patches, mãos, temperatura, firewall) está na seção 0 e em
> `hands-phone.md`; o plano, no `future.md`.

### 4.1 O que foi verificado nesta data

| Verificação | Resultado |
|---|---|
| `pytest` | 40 testes passando. |
| `compileall` em `camtrackvr`, `tools`, `tests` | OK. |
| `tools/verify_geometry.py --synthetic` | Todos os checks passaram. |
| `tools/ui_smoke.py` offscreen | OK, mas com warnings de stylesheet em `MetricTile`. |
| Build Android `assembleDebug` | Sucesso; APK em `android_hmd/app/build/outputs/apk/debug/app-debug.apk`. |
| Build padrão do driver Linux | Sucesso. |
| Build com `CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=ON` | **Falha de compilação** (2 erros). |
| SteamVR em execução | `vrserver` e `vrmonitor` ativos; HMD `camtrackvr.CamTrackVR_Phone_HMD` ativo. |
| Compositor SteamVR | **Não está rodando**; falhou com `VRInitError_Compositor_CannotDRMLeaseDisplay`. |
| GPU da sessão vs. SteamVR | Sessão X11 e `glxinfo -B` reportam **Intel HD Graphics 2500 (Mesa)**, não a GTX 750 Ti. O `vrcompositor.txt` tenta direct mode no RandR output `0x42` e falha. Causa provável: compositor/iGPU x NVIDIA sem offload explícito. |
| Registro do SteamVR | Limpo em 2026-11-29: `vrcompositor` restaurado ao binário original; `vrpathreg show` lista apenas `camtrackvr` como driver externo. |
| Pacotes de pose do telefone | Nenhum `Phone HMD pose` no `vrserver.txt` nesta data. |
| GStreamer | `x264enc`, `compositor`, `avdec_h264`, `rtph264pay` e `fpsdisplaysink` presentes. |
| Git | **Baseline criado em 2026-11-29**: commit `3ae1a45`, 106 arquivos rastreados, backup em bundle fora do repositório (`../camtrackvr-baseline-2026-11-29.bundle`, 5,1 MB) e sem remote. A árvore **não está limpa** após os trabalhos desta data (ver abaixo). |
| ADB no celular | Dispositivo `d79a68df` (Redmi Note 8, Android 13), Wi-Fi `192.168.18.140`; PC `192.168.18.3`. Permissões concedidas e câmera ID 21 enumerada/preview ativa. |
| APK via ADB | O APK instalado inicialmente tinha só `MainActivity`; `HmdActivity` não existia. APK rebuilt com `env -u ANDROID_HOME android_hmd/build.sh assembleDebug` e instalado com sucesso via `adb -s d79a68df install -r`. |
| `HmdActivity` via ADB | Encontrou crash loop: `IllegalArgumentException: port out of range:-1` em `RtpH264Receiver.start()` via `HmdActivity.startReceiver()`. Corrigido com `val udpPort = port` antes do `apply`; rebuilt e reinstallado. **Não houve reteste longo depois da correção**, por pedido do usuário. |
| UI do app | Reorganizada em `MainActivity.kt`: status fixo no topo, painel rolável, seções `Conexão`, `Pose 3DOF`, `Modos de visualização` e `Câmera / vídeo`, botões em linhas de dois. Build e instalação OK; dump rápido via ADB confirmou todos os controles na hierarquia. |
| Relay de pose | Tentativas por ADB em `MainActivity` não produziram `forwarded=... Hz` no relay; envio de pose do HMD segue não confirmado. |
| `tools/stream_steamvr_x11.py` | Criado para diagnóstico: X11 → H.264/RTP UDP 9006, 1920x900 SBS, 20 fps, 1500 kbit/s, payload 96, `pkt_size=1200`. Validado com `py_compile`, `--dry-run` e `git diff --check`; stream ativo com `--encoder libx264 --layout sbs`. É captura de desktop, não do compositor. |
| NVENC | Indisponível: `Driver does not support the required nvenc API version. Required: 13.1 Found: 12.2`. Use `libx264`. |
| Driver instalado (diagnóstico desktop) | `driver_camtrackvr.so` recompilado/reinstalado às 12:50:48, 132552 bytes. `IsDisplayOnDesktop()` e `Prop_IsOnDesktop_Bool` agora `true` para teste; `steamvr.vrsettings` com `requireHmd: false` e `directMode: false`, backup em `steamvr.vrsettings.bak-20261129-desktop-stream`. SteamVR ainda não foi reiniciado com essa combinação. |
| Compositor após mudanças | Continua sem subir: `Failed to acquire xlib display`, `Failed to create direct mode surface`, `VR requires direct mode`, `VRInitError_Compositor_CannotDRMLeaseDisplay`. |
| Git após mudanças | Modificados: `.gitignore`, `README.md`, `AGENT.md`, `MainActivity.kt`, `RtpH264Receiver.kt`, `steamvr_driver/CMakeLists.txt`, `steamvr_driver/src/driver.cpp`; não rastreados: `CHANGELOG.md`, `CONTRIBUTING.md`, `LICENSE`, `steamvr_driver/src/frame_streamer.{h,cpp}`, `tools/stream_steamvr_x11.py`. Nada commitado; sem remote. |

### 4.1.1 Revisão de 2026-11-29 (fim do dia)

Executado pelo agente nesta revisão (sem alterar runtime nem registro):

| Verificação | Resultado |
|---|---|
| `./test.sh` | 40 passed. |
| Build do driver, padrão | OK. |
| Build `DIRECT_MODE_PROBE=ON` | OK. |
| Build `DIRECT_MODE_PROBE=ON` + `DIRECT_MODE_CAPTURE=ON` | OK. |
| Build só `DIRECT_MODE_CAPTURE=ON` (sem probe) | **Compila, mas é inútil**: `SubmitLayer`/`Present` só existem com o probe, então o streamer nunca recebe frame. |
| Build `VIRTUAL_DISPLAY=ON` | **Falha** com os mesmos 2 erros da Correção 4. |
| Driver instalado | `driver_camtrackvr.so` de 17:11:57 (128896 bytes), build direct mode + captura. Backups no mesmo diretório: `.bak-desktop`, `.bak-direct`, `.bak-direct-probe`. O `steamvr_driver/build/CMakeCache.txt` **não** tem as flags de direct mode: o `.so` instalado veio de outro diretório de build, não reproduzível pelo cache atual. |
| Compositor em driver direct mode | `vrcompositor.txt`: `Headset is using driver direct mode`. **Contorna o `CannotDRMLeaseDisplay` sem mexer no Xorg.** Última sessão: 17:30:11 → 18:02:03 (~32 min) sem watchdog. Sessões anteriores (17:22–17:29) abortaram com `Watchdog timeout in thread Render in WaitForPresent` e `VRInitError_Compositor_CreateDriverDirectModeResolveTextures`. |
| Taxa real do compositor | 19140 `Present` em ~1912 s ≈ **10 Hz**, contra 60 Hz declarados. |
| `Present sync wait timed out` | 19080 ocorrências ≈ **praticamente todo frame** espera os 20 ms de `poll()` sem o dma-buf ficar legível. |
| Captura / RTP | GPU de captura: GTX 750 Ti. Swap sets `1916x1076 format=43` importados; destino `192.168.18.140:9006` (padrão hardcoded). Frames P com **16 bytes** e keyframes de ~5,8 KB: a imagem capturada é estática/uniforme (provavelmente preta ou o vazio do SteamVR). Não há prova de cena real capturada. |
| Pose do telefone | 0 linhas `Phone HMD pose` no `vrserver.txt`. `ufw` está **ativo**; as regras não foram lidas (exige root). |

### 4.2 O que está funcional em protótipo

- Pipeline corporal por webcam e OSC para VRChat.
- Interface Qt e ferramentas de verificação.
- Driver OpenVR padrão, com HMD 3DOF e dois controles virtuais.
- Envio de pose CTHP do Android ao PC e relay UDP 9004 → 9003.
- App Android: sensores, Camera2, prévia, encoder H.264/RTP e receptor estéreo
  com MediaCodec.
- Tela de configuração do app com todos os controles acessíveis por rolagem e
  seções separadas.
- Sender de teste estéreo, receiver GStreamer da câmera POV e stream diagnóstico
  de desktop para a porta 9006.
- Driver direct mode: o `vrcompositor` sobe sem DRM lease (instável, ~10 Hz).
- Captura Vulkan → x264 → RTP 9006 roda de ponta a ponta no PC, mas sem prova
  de conteúdo real (frames de 16 bytes).

### 4.3 Problemas atuais (revisão de 2026-11-29, fim do dia)

Ordenados por prioridade. Cada item aponta para a correção que o resolve.

| # | Problema | Evidência | Correção |
|---|---|---|---|
| P1 | ~~**Compositor em direct mode roda a ~10 Hz.**~~ **Resolvido 18:25: ~62 Hz.** `Present()` faz `poll()` de até 20 ms por olho no dma-buf no thread do compositor; o timeout ocorre em quase todo frame. Somado ao sleep do `PostPresent`, isso derruba o frame rate e é o candidato principal para os watchdogs em `WaitForPresent`. | 19140 presents / 1912 s; 19080 timeouts. | 13 (código feito, runtime pendente) |
| P2 | **Índice de swap errado quando os dois olhos usam o mesmo set.** `GetNextSwapTextureSetIndex` avança o contador duas vezes se `handles[0] == handles[1]`, entregando slots diferentes para cada olho. | `driver.cpp`, lambda `next_index`. | 13 (código feito, runtime pendente) |
| P3 | **Corrida de FD em `Present()`.** Os FDs são copiados sob `direct_mode_mutex_` e usados no `poll()` depois do unlock; `DestroySwapTextureSet` pode fechá-los (e o número ser reutilizado) no meio. | `driver.cpp`, `Present`. | 13 (código feito, runtime pendente) |
| P4 | **Captura sem conteúdo útil.** Frames P de 16 bytes; nenhuma cena real foi confirmada no telefone. | `RTP frame # … 16 bytes`. | 14 |
| P5 | **Cores trocadas.** `format == 43` é `VK_FORMAT_R8G8B8A8_SRGB`, mas o código o trata como `AV_PIX_FMT_BGRA`. Formatos não-8-bit (ex.: `R16G16B16A16_SFLOAT`) seriam lidos como 4 bytes/pixel sem checagem. | `frame_streamer.cpp`, loop do worker. | 14 |
| P6 | **Transição de layout a partir de `UNDEFINED`.** A primeira barreira usa `oldLayout = UNDEFINED`, que autoriza o driver a descartar o conteúdo; o layout nunca volta ao estado que o compositor espera e não há transferência de ownership de fila externa. Pode explicar a imagem uniforme. | `Gpu::copy_eyes`. | 14 |
| P7 | **Use-after-free possível no worker de captura.** `VkImage`/FD são copiados sob `impl_->mutex` e usados depois sob `gpu_mutex`; `UnregisterSwapSet` pode destruí-los entre os dois blocos. | `FrameStreamer::Start` (worker). | 14 |
| P8 | **Escala distorcida e bounds ignorados.** Olho de 1916x1076 é escalado para 960x900 sem respeitar aspecto e sem usar `SubmitLayer` bounds. | `Encoder::encode`. | 14 |
| P9 | **IP do telefone hardcoded** (`192.168.18.140`) como padrão do driver; contraria a Correção 4. | `driver.cpp`, `Activate`. | 14 |
| P10 | **`DIRECT_MODE_CAPTURE` sem `DIRECT_MODE_PROBE` compila e não faz nada.** | Build `captureonly`. | 13 (código feito, runtime pendente) |
| P11 | **Pose do telefone não chega ao driver.** `ufw` ativo pode bloquear UDP 9004 (pose) e 9005 (POV) vindos do celular. | 0 `Phone HMD pose`; `ufw` active. | 15 |
| P12 | **Build instalado não reproduzível.** O `.so` em produção não corresponde ao `steamvr_driver/build`; flags não registradas. | `CMakeCache.txt`. | 16 |
| P13 | **Trabalho não versionado.** ~1,7 mil linhas novas de driver/captura fora do Git; o bundle de backup é anterior a elas. | `git status`. | 16 |
| P14 | **`IVRVirtualDisplay` continua quebrado.** Agora é redundante com o caminho direct mode. | Build `vd`. | 4 |
| P15 | **Sem testes de CTHP, relay, parser RTP/Annex-B nem do driver.** | `tests/`. | 5 |
| P16 | **Documentação de usuário atrasada.** `README.md` ainda descreve o caminho de desktop (`IsOnDesktop=true`) e não menciona o direct mode; `CHANGELOG.md` está correto. Comentários do driver citam o ALVR como referência de comportamento: permitido apenas como leitura; se algum trecho foi copiado, manter a atribuição MIT. | `README.md`, `driver.cpp`. | 16 |
| P17 | **Thread de vsync sem destrutor.** Se `Cleanup()` destruir o HMD sem `Deactivate()`, o `std::thread` joinable chama `std::terminate`. | `VirtualHmd` sem `~VirtualHmd`. | 13 (código feito, runtime pendente) |

| P18 | **O compositor só sobe com uma camada Vulkan de compatibilidade.** A GTX 750 Ti (Maxwell 1) não expõe `VK_EXT_shader_viewport_index_layer`; sem ela o `vrcompositor` falha com `Failed to create VkDevice` / `VRInitError_Compositor_UnableToCreateDevice`, e apps recebem `VR_Init: Shared IPC Compositor Invalid Connect Response (307)`. A camada anuncia a extensão e a remove do `vkCreateDevice`. Isso é uma mentira para o compositor: **confirmado em 18:26 que os shaders `[Facet]` que usam o recurso derrubam a GPU (Xid 13) — ver P19 e Correção 17**. | Sessões 18:10 e 18:14 (sem a camada) falharam; a de 17:30 (com a camada) subiu. `vulkaninfo`: extensão ausente sem a camada, presente com ela. | 13/14 |

| P19 | **Compositor trava ~6 s depois que uma app OpenVR conecta — causa raiz: falha de GPU provocada pela camada de P18.** Ao compor a camada da app, o compositor cria pipelines `[Facet]` cujos shaders escrevem `Layer`/`ViewportIndex` no vertex shader (recurso de `VK_EXT_shader_viewport_index_layer`). A GTX 750 Ti (Maxwell 1, classe `b097`) não suporta isso; a GPU gera **`NVRM: Xid 13 … Shader Program Header 9 Error`** no `vrcompositor`, o canal morre e o render thread fica preso em `WaitForPresent`. O driver CamTrackVR não é a causa. **Resolvido 18:43 pela reescrita de shaders da camada (Correção 17): 300 s com app, sem Xid nem watchdog.** | `journalctl -k`: Xid 13 em 17:25:35, 17:28:32, 17:29:30 e **18:26:02** — mesmos instantes dos watchdogs e do `[Facet] Creating shader pipeline` no `vrcompositor.txt`; antes disso, `WaitForAcquire timed out` às 18:26:02.057. Compositor ocioso (sem app) não usa esses shaders e roda 30 min. | 17 |

| P20 | **Com pose válida, o compositor derruba a GPU (Xid 13) ~1 s depois.** Tipos vistos: `3D-CT KIND Violation` (19:08:11, com captura) e `3D HEIGHT ZT Violation` em y=0x480 (19:13:16, **sem captura** — importador descartado). No instante da falha o compositor cria os pipelines do ambiente padrão (`distort_geom_aurora_*`, `geom_*_uvs_embedded_vs`, `distort_panorama_*`). **Descartado:** (a) importador da captura; (b) a reescrita sozinha — `test_layer_draw` com `CAMVR_TEST_DEPTH=1` (cor + depth de 2 camadas, VS com `Layer` removido, instanciado) roda 120 frames sem Xid. Os 19 VS salvos usam só `BuiltIn Layer` (nenhum `ViewportIndex`); o SteamVR não tem variantes Vulkan com geometry shader (só D3D11). Causa ainda aberta: pipeline/estado específico do ambiente, bug do driver 550 na Maxwell 1, ou interação da reescrita com algo que o teste não cobre. **580: ambiente com pose ok; app + pose → mesmo Xid ZT y=0x480 às 19:47:36 e o PC congelou (19:48:39).** | Sessões 19:08 e 19:13 (550); 19:42 (580). | 17 |
| P21 | **Sem pose do celular, nada é renderizado.** `update()` marca o HMD desconectado/inválido; o compositor mostra só a cor uniforme `(79,90,100)` (luma 88). Testes de vídeo exigem pose real ou `head_pose_simulator`. Explica o VR View preto e a captura uniforme. | `eyes_first.ppm`/`eyes_latest.ppm` uniformes antes e durante o probe; `driver.cpp` `update()`. | 15 |

### 4.4 Histórico de problemas (resolvidos ou substituídos)

1. ~~**Git sem baseline**~~ — **resolvido em 2026-11-29** (Correção 1):
   commit `3ae1a45` com 106 arquivos e bundle de backup fora da pasta.
   Continua sem remote; o bundle é o único backup externo.
2. ~~**Compositor SteamVR falhando**~~ — **contornado em 2026-11-29** com
   `IVRDriverDirectModeComponent`: o compositor não precisa mais de DRM lease.
   A causa raiz (X na Intel, monitor na NVIDIA) continua válida para o modo
   não-direct, mas não bloqueia mais. Novos problemas: P1–P3 da seção 4.3.
3. **Caminho estéreo** — substituído por `frame_streamer.cpp` (direct mode +
   import Vulkan com `VkImportMemoryFdInfoKHR` corretamente encadeado). Ainda
   sem cena real comprovada (P4–P9). `virtual_display.cpp` segue quebrado (P14).
   O stream X11 continua sendo apenas diagnóstico.
4. ~~**ALVR ainda instalado no ambiente**~~ — **resolvido em 2026-11-29**
   (Correção 2): `vrcompositor` restaurado ao binário original; `alvr_server`
   removido do `vrpathreg`. Registro limpo.
5. **Sem testes do CTHP e do driver**. O envio de pose pelo app também não foi
   confirmado com pacotes no relay durante os testes por ADB.
6. ~~**Driver instalado desatualizado**~~ — **recompilado em 2026-11-29**:
   `driver_camtrackvr.so` atualizado às 12:50:48, 132552 bytes. A mudança de
   `IsDisplayOnDesktop()`/`Prop_IsOnDesktop_Bool` para `true` é diagnóstica e não
   resolveu o compositor.
7. ~~**Documentação desatualizada**~~ — **corrigida em 2026-11-29**
   (Correção 10): `VIDEO_DECISION.md` registra a rejeição do ALVR;
   `TECHNICAL_REPORT.md` movido para `docs/` e marcado como histórico;
   `docs/PHONE_HMD_ARCHITECTURE.md` com aviso de documento histórico;
   referências a READMEs de subpasta removidas; só existe `README.md` na raiz.
8. ~~**`HmdActivity` crashava ao abrir**~~ — causa encontrada por ADB
   (`port out of range:-1`) e corrigida em `RtpH264Receiver.kt`; APK
   recompilado e reinstalado. Falta validação funcional do receptor após a
   correção.
9. ~~**Controles da tela de setup inacessíveis**~~ — UI reorganizada em
   `MainActivity.kt` com painel rolável e seções; build e instalação OK.
10. ~~**Compositor bloqueado no caminho desktop**~~ — o caminho desktop
    (Correção 12) não funcionou e foi substituído pelo direct mode.
11. **Mudanças atuais não versionadas** — ver P13.

---

## 5. Instruções de correção (executar nesta ordem)

As correções P0 são pré-requisito para qualquer avanço. Não pule etapas.

**Próxima ordem recomendada (2026-11-29, atualizada 18:50):** 17 resolvida
(falta conferir os dois olhos). Agora: 14 (captura correta, que também mostra
se os olhos estão certos) → 13 (sessão longa ≥ 30 min com app) → 16 (commit/backup, só com
aprovação) → 13 (pacing direct mode) → 14 (captura correta) → 15 (pose/firewall,
pode correr em paralelo) → 11 (validar receptor no celular) → 5 (testes).
As Correções 4 e 12 ficam congeladas: o direct mode as substitui.

### Correção 1 — Criar baseline no Git (P0)

**Status: CONCLUÍDA em 2026-11-29.**

Evidência:

```text
git add -A && git commit -m "chore: baseline do codigo-fonte e documentacao"
3ae1a45 chore: baseline do codigo-fonte e documentacao
git ls-files | wc -l   -> 106
git status --short     -> vazio
git bundle create ../camtrackvr-baseline-2026-11-29.bundle --all -> 5,1 MB
```

Nenhum artefato de build, `.venv`, `*.so`, APK ou `__pycache__` foi rastreado
(verificado com `git ls-files`). O bundle fica no diretório pai do repositório.
Ainda não existe remote; criar um quando o usuário indicar o destino.

**Problema original:** `git ls-files` mostrava apenas 6 arquivos, todos em
`docs/`. O código-fonte estava untracked; um `git clean` ou uma perda de pasta
apagaria o projeto.

**Ações:**

1. Confira o `.gitignore` para não versionar `.venv/`, `build/`, `*.so`,
   `android_hmd/**/build/` e caches.
2. Adicione todo o código e faça um commit de baseline.
3. Crie um remote ou, no mínimo, um bundle de backup fora da pasta.

```sh
git status --short
git add -A
git commit -m "chore: baseline do codigo-fonte e documentacao"
git ls-files | wc -l
git status
```

**Aceite:** `git ls-files` inclui `camtrackvr/`, `android_hmd/`, `steamvr_driver/`,
`tests/`, `tools/`; `git status` fica limpo; existe um backup/remote.

**Não faça:** `git add -f` em artefatos de build; commit de `.venv` ou APK.

---

### Correção 2 — Resolver o conflito de escopo do ALVR (P0)

**Status: CONCLUÍDA em 2026-11-29.**

O usuário decidiu que o ALVR **não** será adotado, porque ele quebra no sistema
atual. `docs/VIDEO_DECISION.md` registra a rejeição.

**Executado:**

```sh
BIN="$HOME/.local/share/Steam/steamapps/common/SteamVR/bin/linux64"
ALVR="$HOME/.local/share/ALVR-Launcher/installations/v20.14.1/alvr_streamer_linux/lib64/alvr"
rm "$BIN/vrcompositor"
mv "$BIN/vrcompositor.real" "$BIN/vrcompositor"
"$BIN/vrpathreg" removedriver "$ALVR"
```

**Resultado:**

```text
/home/vinny/.local/share/Steam/steamapps/common/SteamVR/bin/linux64/vrcompositor: ELF 64-bit LSB pie executable, x86-64, version 1 (SYSV), dynamically linked
--- registro ---
Runtime path = /home/vinny/.local/share/Steam/steamapps/common/SteamVR
Config path = /home/vinny/.local/share/Steam/config
Log path = /home/vinny/.local/share/Steam/logs
External Drivers:
	camtrackvr : /home/vinny/.local/share/camtrackvr/steamvr-driver/drivers/camtrackvr
```

**Aceite:** o repositório e o runtime têm uma decisão única e documentada sobre
ALVR; `vrcompositor` é o binário original do SteamVR; `alvr_server` não está
mais no registro; nenhum documento recomenda uma arquitetura proibida.

---

### Correção 3 — Fazer o compositor do SteamVR iniciar (P0)

**Status: CONTORNADA em 2026-11-29 via driver direct mode** (build com
`CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON`). O compositor sobe com `Headset is
using driver direct mode` e ficou ~32 min ativo, mas a ~10 Hz e com watchdogs
em sessões anteriores — o aceite abaixo só é atingido junto com a Correção 13.
**Não altere o Xorg**: a solução de GPU primária abaixo deixou de ser necessária
e fica registrada só como histórico.

**Problema:** o compositor falha repetidamente com:

```text
CHmdWindowSDL: Failed to create direct mode surface
CHmdWindowSDL: VR requires direct mode.
Failed to start compositor: VRInitError_Compositor_CannotDRMLeaseDisplay
```

Sem compositor não há cena, frame ou teste de vídeo possível.

**Causa raiz identificada em 2026-11-29:**

| Componente | GPU |
|---|---|
| Sessão X11 / `glxinfo` | **Intel HD Graphics 2500 (iGPU)** |
| Monitor (HDMI-1) | **NVIDIA GTX 750 Ti (dGPU, card1)** |
| `vrcompositor` (Vulkan) | Tenta direct mode no RandR output 0x42 (NVIDIA) |

O compositor encontra o display na NVIDIA (32 modes, 1920x1080@75Hz máx), mas **não consegue obter DRM lease** porque o X server roda na Intel e não tem DRM master na NVIDIA. O `xrandr --listproviders` confirma: Provider 0 (modesetting/Intel) é "Source Output"; Provider 1 (NVIDIA-G0) é apenas "Sink Output".

Tentativas já feitas (todas falharam com `CannotDRMLeaseDisplay`):
- Offload explícito (`__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia VK_DRIVER_FILES=...`)
- `VALVE_SKIP_RUNTIME_SAFETY=1` para bypassar Steam Linux Runtime
- `preferredRefreshRate: 60` no `steamvr.vrsettings` (o compositor ainda tenta 90 Hz vindo do HMD)
- Remoção do wrapper ALVR e driver `alvr_server` (Correção 2)

**Solução necessária:** o X server deve rodar na NVIDIA como GPU primária de display. Isso exige:

1. Criar `/etc/X11/xorg.conf.d/99-nvidia-primary.conf` com layout que use NVIDIA como `Screen0` e Intel como inativo (ver arquivo em `/tmp/xorg-nvidia-primary.conf`).
2. Reiniciar o X server (logout/login ou reboot).

**Alternativas não testadas (maior risco):**
- Conectar o monitor na Intel iGPU (se houver saída de vídeo disponível).
- Usar `nvidia-xrun` ou X server dedicado para SteamVR (complexo).
- Testar se `nvidia-drm.modeset=1` no kernel cmdline muda algo (requer reboot).

**Ações imediatas (sem reiniciar X):**
- Documentar a causa raiz e a configuração necessária.
- Não avançar com vídeo estéreo até o compositor subir.
- Manter o driver CamTrackVR recompilado e registrado (feito).

**Aceite:** processo `vrcompositor` ativo por mais de 60 s; nenhum `CannotDRMLeaseDisplay`; uma cena OpenVR de teste aparece.

**Não faça:** declarar o problema resolvido apenas porque o `vrserver` subiu.

---

### Correção 4 — Corrigir ou remover o caminho `IVRVirtualDisplay` (P1)

**Problema:** `steamvr_driver/src/virtual_display.cpp` parece uma implementação,
mas:

- está desligado por padrão (`CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=OFF`);
- não compila quando ligado;
- a importação Vulkan não usa o FD de forma válida;
- o destino RTP é fixo em loopback;
- a fila de frames é ilimitada.

**Erros de compilação a corrigir:**

1. `driver.cpp` declara `namespace camtrackvr { class VirtualDisplay; }` dentro
   de um namespace anônimo, criando `{anonymous}::camtrackvr::VirtualDisplay`.
   Mova a declaração para fora do namespace anônimo ou crie um header próprio.
2. `VirtualDisplay::GetSerial()` usa `override`, mas a interface
   `ITrackedDeviceServerDriver` exige `GetId()`. Use `GetId()` e passe esse valor
   para `TrackedDeviceAdded`.

**Erros técnicos a corrigir antes de dizer que captura frames:**

1. Não presuma que o handle é uma `VkImage` pronta. Primeiro prove que o
   callback `Present` é chamado com o compositor real.
2. Se for importar um FD, use `vkGetMemoryFdPropertiesKHR` e anexe
   `VkImportMemoryFdInfoKHR` ao `pNext` de `VkMemoryAllocateInfo`. O código atual
   cria `import_info` e nunca o anexa.
3. Não hardcode formato, resolução e layout. Obtenha os metadados reais do
   recurso ou do probe.
4. Adicione barreiras de layout, semáforo/timeline e sincronização com o
   compositor.
5. Torne o host de destino configurável; não use `127.0.0.1` fixo.
6. Limite a fila de frames e descarte o frame mais antigo quando necessário.

**Estratégia recomendada:**

1. Primeiro, valide o probe (`CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE=ON`) com o
   compositor funcionando e uma cena real. Confirme `Virtual display probe
   Present` no `vrserver.txt`.
2. Só depois implemente captura/encode.
3. Se o handle continuar opaco e o callback não funcionar, documente o bloqueio
   e avalie uma captura suportada do compositor/desktop apenas como diagnóstico,
   sem tratá-la como solução final de VR.

**Aceite:** build com `CAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=ON` compila; o probe
registra `Present`; um frame real é salvo e decodificado; o telefone recebe o
frame. Nenhuma dessas etapas pode ser declarada sem evidência.

---

### Correção 5 — Adicionar testes do protocolo CTHP (P1)

**Problema:** não há testes para `head_pose_protocol`, para o relay nem para o
driver. O `AGENT.md` original exige testes de protocolo, timestamps e conversões.

**Ações:**

1. Crie `tests/test_head_pose_protocol.py` cobrindo:
   - roundtrip `encode_pose`/`decode_pose`;
   - tamanho de pacote, magic, versão e flags inválidas;
   - quaternion não normalizado, NaN e infinito;
   - sequência fora do intervalo;
   - timestamp fora do `uint64`.
2. Refatore a lógica de aceitação de sequência do relay para uma função testável
   e cubra sequência repetida/atrasada.
3. Se possível, adicione um teste nativo mínimo para o decodificador C++ do
   CTHP.

**Aceite:** `./test.sh` passa com os novos testes; o protocolo tem cobertura
automatizada.

---

### Correção 6 — Recompilar e reinstalar o driver (P1)

**Status: CONCLUÍDA em 2026-11-29.**

**Problema:** o `.so` instalado era de 27/11; o fonte foi alterado em 28/11.

**Executado:**

```sh
cmake -S steamvr_driver -B steamvr_driver/build \
  -DCAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=OFF \
  -DCAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE=OFF
cmake --build steamvr_driver/build -j2
cmake --install steamvr_driver/build \
  --prefix "$HOME/.local/share/camtrackvr/steamvr-driver"
```

**Resultado:** `driver_camtrackvr.so` recompilado em 2026-11-29 às 12:50:48,
132552 bytes. Build limpo com flags `OFF`. A última versão também inclui as
marcações de display desktop descritas na Correção 12.

**Verificação pendente:** reiniciar SteamVR (após Correção 3) e confirmar nos logs:
```sh
grep -n "CamTrackVR_Phone_HMD\|Phone HMD pose" \
  ~/.local/share/Steam/logs/vrserver.txt | tail
```

**Aceite:** o HMD é ativado; o relay envia pacotes; o quaternion muda no log.

---

### Correção 7 — Validar o vídeo POV ao vivo (P2)

**Problema:** o caminho Camera2 → H.264/RTP → GStreamer existe, mas não foi
medido em Wi-Fi real.

**Ações:**

1. No PC:

   ```sh
   .venv/bin/python -m camtrackvr.steamvr.phone_camera_receiver --port 9005
   ```

2. No app, selecione a câmera e envie o vídeo.
3. Meça resolução, FPS, perda, jitter e latência; registre os números.
4. Teste por pelo menos 5 minutos e com o telefone no headset.

**Aceite:** fluxo estável, sem crescimento de memória, com números registrados.
Se a ultra-wide não tiver qualidade suficiente, registre isso antes de prometer
hand tracking.

---

### Correção 8 — Implementar rastreamento de mãos (P2)

**Problema:** só existe MediaPipe Pose (corpo). Não há Hand Landmarker,
protocolo de landmarks nem publicação no SteamVR.

**Ações:**

1. Use MediaPipe Hand Landmarker para duas mãos sobre os frames POV.
2. Crie um protocolo versionado com timestamp, sequência, confiança e validade.
3. Filtre oclusões e perda temporária; não invente posição métrica sem
   calibração.
4. Integre ao driver como controles virtuais ou skeletal input, conforme o
   suporte real da API.
5. Meça latência e qualidade antes de integrar.

**Aceite:** landmarks chegam ao PC; mãos/controladores aparecem no SteamVR;
perda e reconexão são tratadas.

---

### Correção 9 — Publicar trackers corporais no SteamVR (P3)

**Problema:** o tracking corporal atual só publica OSC para o VRChat; o driver
não registra `TrackedDeviceClass_GenericTracker`.

**Ações:**

1. Reutilize o pipeline corporal existente; não crie um segundo.
2. Adicione trackers `GenericTracker` ao driver.
3. Calibre a relação entre webcam, POV e espaço do SteamVR.
4. Mantenha o OSC do VRChat independente.

**Aceite:** trackers aparecem no SteamVR; o tracking corporal continua
independente de mãos e cabeça.

---

### Correção 10 — Limpar a documentação (P3)

**Status: CONCLUÍDA em 2026-11-29** (com uma pendência registrada abaixo).

**Problema:** há documentos desatualizados e referências a READMEs removidos.

**Ações:**

1. Mantenha apenas `README.md` na raiz e este `AGENT.md`.
2. Não crie `README.md` em subpastas.
3. Atualize `docs/VIDEO_DECISION.md` conforme a decisão sobre ALVR.
4. Marque `TECHNICAL_REPORT.md` e `docs/PHONE_HMD_ARCHITECTURE.md` como
   históricos ou atualize-os para o estado real.
5. Remova referências a `android_hmd/README.md`, `steamvr_driver/README.md` e
   `phone_hand_tracking/README.md` (esses arquivos foram consolidados).

**Aceite:** nenhum link morto; nenhum documento recomenda uma arquitetura
proibida; o estado atual é claro para um novo agente.

**Evidência:**

- `TECHNICAL_REPORT.md` movido para `docs/TECHNICAL_REPORT.md` e marcado como
  histórico; `README.md` atualizado com o novo caminho.
- `docs/PHONE_HMD_ARCHITECTURE.md` recebeu aviso de documento histórico,
  listando as divergências ("não há app Android", "câmera/estéreo não
  implementados") e apontando para `AGENT.md` §4.
- `docs/VIDEO_DECISION.md` reescrito: ALVR rejeitado em 2026-11-29 por quebrar
  no sistema atual; recomendações A removidas.
- `docs/ALVR_ANALYSIS.md` e `docs/ALVR_LINUX_CAPTURE_DEEP_DIVE.md` marcados como
  documentos históricos, sem valor de recomendação.
- Referência morta a `steamvr_driver` "README" em `Não_toque_antigo.md` trocada
  por `README.md` e `AGENT.md`.
- `git ls-files '*README*'` retorna apenas `README.md`; não há README em
  subpastas.

**Pendência:** `Não_toque_antigo.md` continua na raiz. O nome é uma instrução do
usuário para não alterar o documento antigo; ele não é um README e está
marcado aqui como legado. Mover ou remover exige decisão do usuário.

---

### Correção 11 — Corrigir receptor RTP e organizar o setup do app (P1)

**Status: implementada em 2026-11-29; validação final pendente.**

**Problema encontrado por ADB:** o APK instalado era antigo e não continha
`HmdActivity`. Depois de instalar o APK atual, o HMD entrava em crash loop:

```text
java.lang.IllegalArgumentException: port out of range:-1
  at java.net.InetSocketAddress.checkPort(InetSocketAddress.java:144)
  at com.camtrackvr.phonehmd.RtpH264Receiver.start(RtpH264Receiver.kt:82)
  at com.camtrackvr.phonehmd.HmdActivity.startReceiver(HmdActivity.kt:263)
```

Dentro de `DatagramSocket(null).apply { ... }`, `port` resolvia para
`DatagramSocket.getPort()` (`-1` antes do bind), não para o parâmetro da classe.

**Executado:**

```kotlin
val udpPort = port
socket = DatagramSocket(null).apply {
    reuseAddress = true
    bind(InetSocketAddress(InetAddress.getByName(host), udpPort))
    // ...
}
```

Além disso, `MainActivity.kt` foi reorganizado: status fixo no topo, `ScrollView`
para o painel, seções `Conexão`, `Pose 3DOF`, `Modos de visualização` e
`Câmera / vídeo`, botões compactos em duplas e preview da câmera mantido ao lado.

```sh
env -u ANDROID_HOME android_hmd/build.sh assembleDebug
adb -s d79a68df install -r android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

**Resultado:** build `BUILD SUCCESSFUL`; instalação `Success`; dump rápido da UI
confirmou todos os controles na hierarquia. Não foi feito reteste longo de ADB
após a correção, conforme pedido do usuário.

**Aceite pendente:** abrir `HmdActivity`, confirmar `Decoder H.264 ...`,
`1920x900`, FPS/bitrate no app e pacotes no stream UDP 9006 sem crash.

---

### Correção 12 — Testar o caminho de desktop no driver (P1)

**Status: SUBSTITUÍDA pelo direct mode (Correção 13).** No build padrão o
driver ainda reporta `IsOnDesktop=true`; com o probe ligado, reporta `false`.
Ao voltar para direct mode, conferir se `steamvr.vrsettings` ainda tem
`directMode: false`/`requireHmd: false` e decidir com o usuário se restaura o
backup.

**Status original: aplicada como diagnóstico em 2026-11-29; sem efeito no compositor.**

Para contornar a falha de direct mode, `steamvr_driver/src/driver.cpp` passou a
reportar o HMD como display de desktop:

```cpp
properties->SetBoolProperty(property_container_, vr::Prop_IsOnDesktop_Bool, true);
bool IsDisplayOnDesktop() override { return true; }
```

Também foram alterados em `$HOME/.local/share/Steam/config/steamvr.vrsettings`:

```json
"directMode": false,
"requireHmd": false
```

Backup: `steamvr.vrsettings.bak-20261129-desktop-stream`.

**Executado:** driver recompilado e instalado; `.so` com timestamp 12:50:48 e
132552 bytes.

**Resultado:** compositor continua falhando com `Failed to acquire xlib display`,
`Failed to create direct mode surface`, `VR requires direct mode` e
`VRInitError_Compositor_CannotDRMLeaseDisplay`. O SteamVR ainda não foi
reiniciado depois dessa combinação driver/settings.

**Aceite não atingido:** compositor ativo por mais de 60 s e cena OpenVR real.
Não declarar esta mudança como solução; ela é apenas diagnóstico.

---

### Correção 13 — Estabilizar o pacing do driver direct mode (P0)

**Status: código implementado em 2026-11-29; validação em runtime pendente.**
Resolve P1, P2, P3, P10 e P17 da seção 4.3.

**Implementado (`steamvr_driver/src/driver.cpp`, `CMakeLists.txt`):**

- `Present()`: espera total limitada a `CAMTRACKVR_PRESENT_WAIT_MS` (padrão
  **2 ms** para os dois olhos, 0–40; antes eram 20 ms por olho). Se o FD não
  sinalizar em 300 frames seguidos, a espera é desligada e o log registra
  `Present sync fd never signalled … disabling the wait`. Os FDs passam por
  `fcntl(F_DUPFD_CLOEXEC)` sob `direct_mode_mutex_` e a cópia é fechada após o
  `poll()` (corrige P3). Log de ativação: `direct mode Present wait budget N ms`.
- `PostPresent()`: segura o frame só até o vsync declarado
  (`last_vsync_tick_ + interval*throttle`), com teto de `interval*(1+throttle)`;
  antes dormia sempre até o vsync seguinte.
- `GetNextSwapTextureSetIndex()`: com `handles[0] == handles[1]`, avança uma vez
  e devolve o mesmo índice aos dois olhos. `CAMTRACKVR_GLOBAL_INDEX` agora usa
  contador atômico (remoção fica para depois da validação).
- `~VirtualHmd()` para a thread de vsync e o streamer.
- CMake: `DIRECT_MODE_CAPTURE=ON` sem `DIRECT_MODE_PROBE=ON` é `FATAL_ERROR`.

**Verificado:** builds padrão, probe e probe+captura OK; captura-sem-probe
falha no configure como esperado; `g++ -Wall -Wextra` sem warnings no
`driver.cpp`; `./test.sh` 40 passed.

**Instalado em 2026-11-29 18:09:** `driver_camtrackvr.so` (Release, 128824 bytes) a partir de
`steamvr_driver/build-direct` (probe + captura). Backup do anterior:
`driver_camtrackvr.so.bak-pre-correcao13`. `steamvr.vrsettings` segue com
`directMode: false`/`requireHmd: false` (inalterado).

**Teste em runtime — 2026-11-29 18:25 (SteamVR via `tools/start_steamvr_compat.sh`,
`camtrackvr_scene_probe --seconds 300`):**

| Medida | Antes (17:30) | Depois (18:25) |
|---|---|---|
| Taxa do compositor sem app | ~10 Hz | **~62 Hz** (60 presents a cada 0,96 s) |
| Espera em `Present` | 20 ms/olho, timeout em ~todo frame | 2 ms; FD nunca sinalizou; espera desligada após 300 frames (18:25:21) |
| `PostPresent WAIT` | — | 0–1,7 ms |
| Índices de swap | — | compositor cicla 0,1,2 com o mesmo índice nos dois olhos |
| Compositor com app conectada | watchdog | **watchdog continua** |

**Falha restante (P19):** o probe conectou às 18:26:01 e criou dois swap sets
256x256 às 18:26:02.05/.06. O último callback do driver foi
`GetNextSwapTextureSetIndex #2417` às 18:26:02.318 (retornou normalmente);
depois disso o compositor **não chamou mais nenhum callback** e abortou às
18:26:08 com `Watchdog timeout in thread Render in WaitForPresent`. Não há
`ENTER` sem retorno, então o travamento é dentro do compositor, não num
callback nosso. A sessão de 30 min das 17:30 era o compositor ocioso, sem app.
Ou seja: P1 (taxa) está resolvido; o travamento ao conectar uma app é outro
problema, que já existia.

**Próximos experimentos (só variáveis de ambiente, sem recompilar):**

1. `CAMTRACKVR_LEGACY_PROPS=1 tools/start_steamvr_compat.sh` — desliga XR
   texture sets, app throttling e eventos de vsync.
2. `CAMTRACKVR_SEND_VSYNC=0` isolado.
3. `CAMTRACKVR_PRESENT_WAIT_MS=20` para confirmar que a espera antiga não
   evitava o travamento (os watchdogs das 17:22–17:29 sugerem que não).

**Atualização (investigação no código, 2026-11-29):** os experimentos acima
ficam sem efeito esperado — a causa de P19 é o Xid 13 da GPU (Correção 17), não
o driver. Comparando com a referência do ALVR (`/tmp/opencode/alvr-pr3398`,
apenas leitura):

- `CreateSwapTextureSet`, flags de uso e Ref/ReceiveSharedFd: iguais.
- Intervalo de vsync: o driver usava `milliseconds(1000/60)` = 16 ms
  (**62,5 Hz**, contra 60 Hz declarados). **Corrigido** para
  `microseconds(1000000/60)` no anunciador e no `PostPresent`; compilado e
  **instalado às 18:40** (troca atômica do `.so`).
- `PostPresent`: a referência segura até `last_tick + interval*(1+throttle)`;
  a Correção 13 mudou para `last_tick + interval*throttle`. Taxa medida igual
  (presa à grade). Se reaparecer free-run, voltar ao comportamento da
  referência.
- `GetNextSwapTextureSetIndex`: a referência avança antes de devolver (primeira
  chamada → 1); o nosso devolve o atual (primeira → 0, slot 0 renderizado duas
  vezes no início). Inofensivo no compositor; revisar junto da Correção 14.
Se a taxa subir mas os watchdogs voltarem, testar `CAMTRACKVR_PRESENT_WAIT_MS=20`
para isolar se a espera longa era o que mantinha o compositor vivo.

**Para validar (requer instalar o driver novo e reiniciar o SteamVR):**

```sh
cmake -S steamvr_driver -B steamvr_driver/build-direct \
  -DCMAKE_BUILD_TYPE=Release \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON -DCAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON
cmake --build steamvr_driver/build-direct -j2
cmake --install steamvr_driver/build-direct \
  --prefix "$HOME/.local/share/camtrackvr/steamvr-driver"
# depois de ≥ 5 min com uma app OpenVR rodando:
grep -c "DirectMode Present #" ~/.local/share/Steam/logs/vrserver.txt
grep -E "Present wait budget|never signalled|sync wait timed out" ~/.local/share/Steam/logs/vrserver.txt | tail
grep -E "Watchdog" ~/.local/share/Steam/logs/vrcompositor.txt | tail
```

Cada linha `DirectMode Present #N` é logada a cada 60 presents; compare o
avanço de N com o relógio para obter Hz.

**Ações:**

1. **Tirar o `poll()` bloqueante de `Present()`.** Não esperar no thread do
   compositor. Opções, em ordem de preferência:
   - exportar um sync file com `DMA_BUF_IOCTL_EXPORT_SYNC_FILE` (já existe em
     `frame_streamer.cpp`) e repassá-lo ao worker de captura, que espera nele;
   - se o compositor precisar mesmo da espera, usar timeout de 0–2 ms e medir.
   Registrar antes/depois: contagem de `Present` por segundo e de timeouts.
2. **Rever `PostPresent`.** Garantir que o sleep nunca some mais de um
   intervalo de vsync com a espera anterior; medir a taxa resultante.
3. **Corrigir `GetNextSwapTextureSetIndex`:** se `handles[0] == handles[1]`,
   avançar uma única vez e devolver o mesmo índice nos dois olhos.
4. **Corrigir a corrida de FD em `Present()`:** fazer `dup()` dos FDs sob o
   mutex e fechar a cópia depois do `poll()`, ou manter o lock durante a espera
   curta.
5. **CMake:** `CAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON` deve forçar
   `CAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON` ou falhar com `message(FATAL_ERROR)`.
6. **Adicionar `~VirtualHmd()`** que chame `stop_vsync_announcer()` e
   `streamer_->Stop()`.
7. Remover `CAMTRACKVR_GLOBAL_INDEX` (usa `static` não thread-safe) quando o
   índice por set estiver validado.

**Aceite:** `vrcompositor` ativo por ≥ 30 min com uma app OpenVR submetendo
frames (ex.: `camtrackvr_scene_probe`), `Present` ≥ 55 Hz medido no log,
nenhum `Watchdog timeout`, `Present sync wait timed out` < 1% dos frames.

---

### Correção 17 — Shaders do compositor na GTX 750 Ti (P0)

**Atualização 19:55 — o 580 NÃO resolveu; e agora a falha trava o PC.**
Sessão 19:45 (captura ligada, probe conectado às 19:46:47): a primeira pose
simulada chegou às 19:47:36.609 e no mesmo segundo veio
`Xid 13 3D HEIGHT ZT Violation (0x0, 0x480)` no `vrcompositor` — mesma
assinatura do 550. Depois: `vrcompositor` SIGABRT 19:48:15, `vrserver`
SIGABRT 19:48:37, sistema congelou às 19:48:39 e o usuário teve que
reiniciar (boot -1 do `journalctl`). No 550 só o compositor morria.

Resumo por driver:

| Cenário | 550 | 580 |
|---|---|---|
| Compositor ocioso sem pose | ok | ok |
| Ambiente com pose, sem app | Xid ZT/CT em ~1 s | **ok (40 s)** |
| App conectada + pose | Xid | **Xid ZT y=0x480 imediato + PC congela** |

A falha é determinística (mesmas coordenadas y=0x480 em dois drivers), então
parece um problema real de render target/estado, não aleatoriedade do driver.

**Regra a partir de agora:** não rodar app OpenVR + pose neste PC sem um
experimento novo que mude a hipótese — cada tentativa pode congelar o sistema
e perder trabalho não salvo. Avisar o usuário antes de cada teste desse tipo.

**20:16 — `motionSmoothing` NÃO era a causa.** Sessão 20:07 (mesmo setup,
`motionSmoothing: false` confirmado no arquivo, driver com import de sets
pequenos): probe conectado 20:09:09 (sets 256x256 importados sem erro), pose
às 20:09:27.162 → `Xid 13 ZT Violation (0x0,0x480)` no mesmo segundo → PC
congelou de novo (fim do boot -1 às 20:10:03).

Diferença observada entre o teste que passou e os que travaram:

| | Passou (20:04) | Travou (19:47, 20:09) |
|---|---|---|
| Após o probe conectar | `SubmitLayer` passou a entregar as texturas **da app** (passthrough) já sem pose | `SubmitLayer` continuou com as texturas **do compositor** (1916x1076): ele compõe a app |
| Ao chegar a pose | nada | Xid no mesmo segundo |

Hipótese atual: a falha está na composição da app **feita pelo próprio
compositor** (pipeline com depth de altura menor que a área desenhada —
`ZT HEIGHT` em y=0x480=1152 > 1076/1080), não no motion smoothing nem na
captura. Não se sabe o que faz o compositor escolher passthrough ou compor.
Suspeita a investigar: geometria inconsistente do HMD no driver
(`GetWindowBounds` 1920x1080, `GetEyeOutputViewport` 960x1080 por olho,
`GetRecommendedRenderTargetSize` 1920x1080 por olho, swap sets 1916x1076).
Cada novo teste com app + pose pode congelar o PC.

**20:05 — com `motionSmoothing: false`, app + pose NÃO derrubou a GPU** (depois
se viu que foi o caso "passthrough", não efeito da configuração).
Sessão 20:04 (driver 580, captura ligada): probe conectado às 20:04:26, pose
simulada desde 20:04:48, mais de 1 min depois: 0 Xid NVRM, 0 watchdog,
compositor e vrserver vivos, presents seguindo. Conclusão provisória: o
caminho de motion smoothing (reprojeção da app) é o que dispara o Xid ZT na
GTX 750 Ti. **Manter `motionSmoothing: false`.** Falta sessão longa.

**Achado de arquitetura (20:04:27):** com a app ativa, o `SubmitLayer` do
direct mode passa as **texturas da própria app** (sets 256x256 do probe,
pid da app) como camada 0 — o driver é quem compõe, como no ALVR. O streamer
só importava sets ≥ 960x900, então dava `QueueFrame unknown handles` e a
captura parou às 20:04:25. Corrigido em `RegisterSwapSet`: importa sets de
qualquer tamanho (mínimo 16 px, `CAMTRACKVR_CAPTURE_MIN_SIZE` ajusta);
compilado e instalado às 20:08, **não testado**. Hoje só a camada 0 é
capturada: overlays/dashboard ficam de fora até o driver compor camadas.

**19:58 — experimento 1 aplicado com aprovação do usuário:**
`"motionSmoothing" : false` na seção `steamvr` de
`~/.local/share/Steam/config/steamvr.vrsettings` (SteamVR fechado; JSON
validado). Backup: `steamvr.vrsettings.bak-20261129-motionsmoothing`. Para
desfazer, restaurar o backup com o SteamVR fechado. Resultado: pendente (o
usuário roda o teste; risco de congelar avisado). Se falhar, o usuário cogita
migrar para Windows (lá o compositor é D3D11 e tem variantes com geometry
shader, mas a captura deste driver é só Linux/Vulkan).

Experimentos candidatos (todos exigem aprovação do usuário):
1. `motionSmoothing: false` no `steamvr.vrsettings` (o caminho de reprojeção
   da app é o que roda quando app + pose estão ativos).
2. Bisect na camada pulando draws por pipeline (Correção 17, item 3) — ainda
   arriscado, mas isola o culpado.
3. Voltar ao driver 550 para os testes (falha só derruba o compositor).

**Atualização 19:43 — driver NVIDIA 580.196.07 (Vulkan 1.4.312) instalado
pelo usuário:** com a camada + reescrita e `head_pose_simulator` por 40 s
(19:42:35–19:43:15): **0 Xid, 0 watchdog**, compositor vivo a 60 presents/s,
pose chegando ao driver. O compositor criou e usou os pipelines do ambiente
(`distort_geom_aurora_vs` ×24, `distort_geom_grid_vs`, `geom_fresnel_vs`,
`distort_geom_aa_quads_vs`) — os mesmos que coincidiam com as quedas no 550.
`VK_EXT_shader_viewport_index_layer` continua **ausente** nativamente no 580
(`vulkaninfo`), então a camada segue obrigatória. Captura estava desligada:
falta ver a imagem (captura com `CAMTRACKVR_STREAM_HOST` + probe + simulador,
ou VR View) e uma sessão longa. Conclusão provisória: P20 era bug do driver
550 na Maxwell 1, exposto pela composição em camadas.

**Próximos passos possíveis (19:15), do mais barato ao mais caro:**
1. Driver NVIDIA 580 (o usuário já cogitou; última série com suporte a
   Maxwell): pode corrigir as violações se forem bug do driver. Conferir depois
   `vulkaninfo | grep shader_viewport_index_layer` e repetir o teste com
   `head_pose_simulator`.
2. Trocar/desligar o ambiente padrão do SteamVR (configuração do usuário no
   `steamvr.vrsettings`; pedir aprovação) para ver se a falha some sem os
   pipelines `aurora`.
3. Bisect na camada: interceptar `vkCmdBindPipeline`/`vkCmdDraw*` e pular os
   draws de VS específicos (por hash) até achar o pipeline culpado.

**Como reproduzir:** SteamVR via `tools/start_steamvr_compat.sh` (com ou sem
captura), depois
`timeout 40 .venv/bin/python -m camtrackvr.steamvr.head_pose_simulator --rate 90 --period 8`
e `journalctl -k --since "-2 min" | grep Xid`.

**Status (19:10): a validação de 18:43 estava MASCARADA.** Sem pose do
celular o HMD fica `poseIsValid=false`, e o compositor só pinta a cor de
rastreamento perdido — não renderiza a cena, então os shaders reescritos nem
eram exercitados de verdade. Com pose simulada (19:08:09,
`head_pose_simulator`), o compositor passou a renderizar e caiu 1,2 s depois
com **outro** erro de GPU: `Xid 13 … 3D-CT KIND Violation` (pid
`vrcompositor`, 19:08:11), e watchdog às 19:08:17. Ver P20.

**Status anterior: opção 1 "validada" no SteamVR em 2026-11-29 18:43–18:49.** Sessão:
`tools/start_steamvr_compat.sh` + `camtrackvr_scene_probe --seconds 300`.

| Medida | 18:25 (camada antiga) | 18:43 (camada com reescrita) |
|---|---|---|
| Shaders reescritos | 0 | 14 módulos distintos do compositor (log `compat.log`) |
| Xid 13 no kernel | 18:26:02 | **nenhum** desde 18:41 |
| Compositor após app conectar | watchdog em 6 s | **vivo após os 300 s do probe e depois** |
| Taxa | ~62,5 Hz (grade de 16 ms) | **59,8 Hz** (19620 presents / 328 s; grade de 16,667 ms) |
| Saída da app | — | probe saiu sozinho às 18:48:56 (`DestroyAllSwapTextureSets` do pid) |

Ainda aparecem avisos `WaitForAcquire timed out` (6 no `vrcompositor.txt`,
logo após criar pipelines) sem consequência visível. **Não verificado:** se a
imagem composta está correta nos dois olhos (efeito colateral esperado da
reescrita). Verificar pela captura (Correção 14) ou pelo VR View do SteamVR.

**Histórico deste status:** opção 1 implementada e validada na GPU às 18:40. O usuário descartou trocar a GPU; cogita OC e driver 580.
Nota: driver novo/OC não criam o recurso — a saída de `Layer`/`ViewportIndex`
no vertex shader falta no hardware Maxwell 1, e o 580 não deve expor
`VK_EXT_shader_viewport_index_layer` na GTX 750 Ti (conferir com `vulkaninfo`
se instalar).

**Implementado (`tools/vulkan_compat/`):**

- `spirv_layer_strip.h`: em módulos só de vértice/tesselação, troca
  `OpDecorate %v BuiltIn Layer|ViewportIndex` (variável `Output`) por
  `Location` livre e remove as capabilities `ShaderLayer`,
  `ShaderViewportIndex`, `ShaderViewportIndexLayerEXT` e a extensão SPIR-V.
  Fragment/geometry ficam intactos. Built-in dentro de bloco → não reescreve e
  loga.
- `vk_layer_camtrackvr_viewport_compat.c`: intercepta `vkCreateShaderModule`
  (via `vkGetDeviceProcAddr` e `vkGetInstanceProcAddr`). Variáveis:
  `CAMTRACKVR_LAYER_REWRITE=0`, `CAMTRACKVR_LAYER_LOG`,
  `CAMTRACKVR_LAYER_DUMP_DIR` (o script grava em
  `~/.local/share/camtrackvr/vulkan-layer/compat.log` e `shaders/`).
- `tools/start_steamvr_compat.sh`: compila com **`-Wl,-Bsymbolic`** (sem isso a
  camada entra em recursão infinita em `vkCreateInstance` em processos ligados
  ao `libvulkan`; o build original de `/tmp/opencode` já usava a flag) e
  recompila se o `.c`, o `.h` ou o próprio script mudarem.

**Verificado:**

- `tools/vulkan_compat/test_spirv_strip.sh`: 7 casos (GLSL `gl_Layer` SPIR-V
  1.5 e 1.0, `gl_ViewportIndex`, HLSL `SV_RenderTargetArrayIndex` reescritos e
  válidos no `spirv-val`; VS simples, FS lendo `gl_Layer` e GS escrevendo
  `gl_Layer` inalterados).
- `tools/vulkan_compat/test_layer_draw.c` (desenho em imagem de 2 camadas com
  VS que escreve `gl_Layer`, 120 submits):
  - camada original: `VK_ERROR_DEVICE_LOST` e **`Xid 13 Shader Program Header 9
    Error`** às 18:40:13 — reproduz a falha do compositor fora do SteamVR;
  - camada nova: 120 desenhos sem perda de device, sem Xid novo; log
    `1 Layer/ViewportIndex output(s) turned into plain outputs`.

**Efeito colateral esperado:** draws que escolhiam camada/viewport no VS caem
na camada/viewport 0. Se o compositor desenhar os dois olhos assim, um olho
fica vazio/sobreposto. Os módulos originais ficam em `shaders/` para a opção 2.

**Para testar no SteamVR:** feche-o e rode `tools/start_steamvr_compat.sh` e
depois `camtrackvr_scene_probe --seconds 300`; conferir `compat.log`,
`journalctl -k | grep Xid` e watchdogs.
Resolve P18 e P19. Bloqueia todo teste com app OpenVR (Correções 13 e 14).

**Evidência:** ver P19. Comando para conferir após cada teste:

```sh
journalctl -k --since "-10 min" --no-pager | grep -i "NVRM: Xid"
grep -E "Facet|WaitForAcquire|Watchdog" ~/.local/share/Steam/logs/vrcompositor.txt | tail
```

**Opções, da mais barata para a mais robusta:**

1. **Diagnóstico rápido na camada (recomendado primeiro):** interceptar
   `vkCreateShaderModule` e, em shaders de vértice que escrevem
   `BuiltIn Layer`/`ViewportIndex`, remover a capability
   `ShaderViewportIndexLayerEXT` e transformar o built-in em saída comum não
   lida. Esperado: some o Xid 13 e o watchdog; a composição pode ir toda para a
   camada/viewport 0 (um olho errado ou sobreposto). Confirma a causa e mostra
   se o resultado já serve para a captura.
2. **Correção completa na camada:** além do item 1, injetar em
   `vkCreateGraphicsPipelines` um geometry shader de passagem gerado que lê o
   valor numa location livre e escreve `gl_Layer`/`gl_ViewportIndex` (GS pode
   fazer isso na Maxwell 1). Exige reflexão de SPIR-V das saídas do VS. Trabalho
   grande e frágil a atualizações do SteamVR.
3. **Hardware:** qualquer NVIDIA Maxwell 2 ou mais nova (GTX 950/960, 1050 ou
   superior) expõe a extensão nativamente e dispensa a camada. É a solução
   definitiva; registrar como opção para o usuário, sem presumir.

**Não faça:** declarar o direct mode estável enquanto houver Xid 13 no kernel;
tentar contornar só no driver OpenVR (a falha é no shader do compositor).

**Aceite:** app OpenVR conectada por ≥ 5 min sem Xid 13 nem watchdog.

---

### Correção 14 — Tornar a captura direct mode correta (P1)

**Status: código implementado e instalado em 2026-11-29 18:58; prova com
cena real pendente.** Resolve P5, P7, P8, P9 (e reavalia P6). P4 depende do
que o compositor entrega — ver "Achado" abaixo.

**Implementado (`frame_streamer.{h,cpp}`, `driver.cpp`):**

- **Formato (P5):** `pixel_format_for()` — 37/43 → RGBA, 44/50 → BGRA;
  qualquer outro `VkFormat` é recusado no `RegisterSwapSet` com log.
- **Tempo de vida (P7):** `SwapSet::dead`, marcado sob os dois mutexes antes
  de destruir; o worker lê imagens/FDs do set só depois de pegar `gpu_mutex` e
  conferir `dead`. **Bug extra corrigido:** o `Stop()` percorria os 3 handles
  de cada set e liberava imagens, fechava FDs e dava `UnrefResource` 3 vezes.
- **Sincronização/layout (P6, reavaliado):** a referência do ALVR faz a mesma
  transição única `UNDEFINED → GENERAL` sobre essas texturas; mantida. Somada
  uma `VkMemoryBarrier` (MEMORY_WRITE → TRANSFER_READ) a cada cópia.
- **Bounds/escala (P8, reavaliado):** `QueueFrame` recebe os bounds do
  `SubmitLayer` e recorta cada olho (`crop_from_bounds`, com flip e bounds
  degenerados tratados). A escala 16:9 → 960x900 **é** a certa enquanto
  `GetProjectionRaw` for ±1 (FOV quadrado renderizado num alvo 16:9); P8
  original estava errado. Geometria real do Shinecon continua pendente.
- **Host (P9):** sem IP padrão. `CAMTRACKVR_STREAM_HOST` ou
  `driver_camtrackvr/streamHost` no `steamvr.vrsettings`; sem nenhum, o
  streamer não inicia e loga o motivo. O script repassa a variável.
- **Evidência:** `CAMTRACKVR_CAPTURE_DUMP_DIR` (o script usa
  `~/.local/share/camtrackvr/capture/`) grava `eyes_first.ppm`,
  `eyes_latest.ppm` (a cada 100 frames) e `stream.h264` (10 s). O log
  `RTP frame #` agora inclui keyframes, recorte e **luma média de cada olho**.

**Verificado:** builds padrão/probe/probe+captura; `-Wall -Wextra` limpo;
`./test.sh` 40 passed; teste das funções novas (formatos, recortes, luma);
teste do encoder com olhos sintéticos RGBA → H.264 → `ffmpeg`: esquerdo
`(228,19,19)` vermelho, direito `(20,19,229)` azul, 1920x900 lado a lado.

**Resultado do teste de 19:03–19:08:** a captura funciona — o frame lido é
a cor que o compositor pintou, `(79,90,100)`, luma 88 nos dois olhos, igual
antes e durante o probe. Causa da imagem vazia: P21 (sem pose). Com pose
simulada, P20 derruba o compositor antes de um frame com cena ser capturado.

**Achado anterior:** imagem de cor uniforme gera keyframe ~5,8 KB e P-frames ~12 B — os
mesmos tamanhos da captura real (5,8 KB / 16 B). O compositor está entregando
uma imagem uniforme, coerente com o **VR View preto** visto pelo usuário às
18:52 com o probe enviando ~43 frames/s. A luma no log e o `eyes_first.ppm`
vão dizer se é preto. Hipóteses a investigar em seguida: (a) a reescrita de
shaders da Correção 17 manda a composição para a camada/viewport errada;
(b) o compositor não recebe os frames da app (`WaitForAcquire timed out`).

**Antigo plano de ações (mantido como referência):**

**Ações:**

1. **Formato:** mapear por `VkFormat`: 37/43 (`R8G8B8A8_*`) → `AV_PIX_FMT_RGBA`;
   44/50 (`B8G8R8A8_*`) → `AV_PIX_FMT_BGRA`. Qualquer outro formato: logar e
   recusar o set (não ler como 4 bytes/pixel).
2. **Layout/sincronização:** não usar `oldLayout = UNDEFINED` em imagem
   externa com conteúdo. Usar o layout em que o compositor entrega a imagem
   (provavelmente `SHADER_READ_ONLY_OPTIMAL` ou `COLOR_ATTACHMENT_OPTIMAL`),
   transferir de `VK_QUEUE_FAMILY_EXTERNAL` para a fila local, copiar e devolver
   ao layout/fila originais. Não guardar estado de layout por importador.
3. **Tempo de vida:** manter `shared_ptr<SwapSet>` vivo durante a cópia e fazer
   `UnregisterSwapSet` adquirir `gpu_mutex` antes de destruir (ou adiar a
   destruição até o worker terminar o job atual). Não copiar `VkImage` cru para
   fora do lock.
4. **Escala/bounds:** usar os `bounds` de `SubmitLayer` como região de origem e
   preservar o aspecto (letterbox) ou ajustar `GetRecommendedRenderTargetSize`
   para 960x900 por olho.
5. **Host do stream:** sem IP padrão hardcoded. Ler de `CAMTRACKVR_STREAM_HOST`
   ou de `default.vrsettings` (`camtrackvr` section); se ausente, não iniciar o
   streamer e logar o motivo.
6. **Prova de conteúdo:** gravar um frame capturado em PNG (opt-in por env var)
   e um `.h264` de 10 s; decodificar com `ffmpeg` e confirmar a cena de teste
   com tabuleiros diferentes por olho.

**Aceite:** PNG/`.h264` com a cena do `camtrackvr_scene_probe` em cores
corretas e olhos distintos; frames P com tamanho coerente com movimento;
`HmdActivity` no celular mostra a cena por ≥ 5 min sem crash.

---

### Correção 15 — Fazer a pose do telefone chegar ao driver (P1)

**Status: pendente.** Resolve P11.

**Ações (exigem o usuário, pois envolvem root):**

1. Pedir ao usuário: `sudo ufw status verbose`.
2. Se 9004/9005 estiverem bloqueadas, o usuário libera só para a LAN:
   `sudo ufw allow from 192.168.18.0/24 to any port 9004:9005 proto udp`.
3. Rodar `head_pose_relay` e confirmar `forwarded=... Hz`; depois confirmar
   `Phone HMD pose` no `vrserver.txt`.
4. Se ainda não chegar, capturar com `tcpdump -i any udp port 9004` (usuário)
   para separar problema do app de problema de rede.

**Aceite:** relay mostra taxa > 0; quaternion muda no `vrserver.txt` ao mover o
telefone.

---

### Correção 16 — Versionar, tornar reproduzível e documentar (P1)

**Status: pendente.** Resolve P12, P13 e P16.

**Ações:**

1. Com aprovação do usuário, commitar o trabalho atual em commits separados
   (driver direct mode; captura; Android; docs) e gerar um novo bundle.
2. Usar um diretório de build dedicado e documentado para o driver instalado:

   ```sh
   cmake -S steamvr_driver -B steamvr_driver/build-direct \
     -DCAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON \
     -DCAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON
   ```

3. Atualizar o `README.md`: remover a nota de "caminho desktop" como estado
   atual, descrever o direct mode como experimental, listar as variáveis de
   ambiente do driver.
4. Se algum trecho do driver foi copiado do ALVR (MIT), registrar a atribuição
   no cabeçalho do arquivo. O ALVR continua proibido como dependência.

**Aceite:** `git status` limpo; `cmake` a partir do README reproduz o `.so`
instalado; README coerente com o AGENT.md.

---

### Migração para Monado — DECIDIDA pelo usuário em 2026-11-29 ~20:30 — FUNCIONANDO desde 21:10

> **Estado atual (21:10):** HMD funcional via Monado + app do fork adaptado:
> vídeo fluido e rotação correta confirmados pelo usuário com `hello_xr`.
> Este é o caminho principal do projeto a partir de agora.

O caminho do HMD passa a ser **Monado (fork monado-phone) em vez de SteamVR**.
O driver OpenVR deste repo, a camada Vulkan e a captura direct mode ficam
congelados como histórico/fallback (Correções 13, 14, 17); não removê-los.

**Onde está o trabalho:** clone em `~/src/monado-phone`, branch local
`camtrackvr`. Esta seção registra o estado da migração naquele momento; o
estado atual de commits e mãos no PC está na §0 (no topo deste arquivo).

**Protocolo do fork (README + `phone_net.c`):** celular faz multicast UDP
`239.1.1.1:5500`; PC responde; celular abre TCP `5501` (config); PC envia
RTP na `5502`; celular envia pose UDP `5503` (40 bytes: int64 timestamp,
int32 estado, 4 floats quatérnion, 3 floats posição); mãos UDP `5504`.
Config do PC: `~/.config/monado-phone/config.cfg` (`key=value`).

**Status dos passos:**

1. ✅ Dependências: tudo presente exceto **Eigen3** (`sudo pacman -S eigen`,
   versão 5.0.1 no repositório — conferir se fornece `Eigen3Config.cmake`).
2. ✅ Vídeo H.264 (`phone_net.c`): chave `codec` (`h264` padrão, `h265`
   mantém o VA-API HEVC original), `bitrate_kbps` (4000), `keyint` (30);
   pipeline `videoconvert ! I420 ! x264enc tune=zerolatency
   speed-preset=ultrafast … ! rtph264pay pt=96 mtu=1200 ! udpsink`. Chaves
   adicionadas ao config padrão (`phone_config.c`). **Testado com
   `gst-launch-1.0`** (videotestsrc 1280x720 → x264 → RTP → avdec_h264):
   90/90 frames decodificados. Ainda não compilado dentro do Monado.
3. ✅ Compilado em 2026-11-29 20:35–20:39 (Eigen 5.0.1 instalada pelo
   usuário; `cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo`,
   `nice cmake --build build -j3`; 672/672 alvos, 0 warnings). Artefatos:
   `build/src/xrt/targets/service/monado-service`,
   `build/src/xrt/targets/openxr/libopenxr_monado.so`,
   `build/openxr_monado-dev.json`. Driver phone + GStreamer ligados.
   Ainda não executado.
4. ✅ App Android (do fork, `app/`) — **código adaptado e compilado em
   2026-11-29 20:43–20:49** (usuário escolheu o app do fork e aprovou o
   download). Build: `cd ~/src/monado-phone/app`, `JAVA_HOME` = JDK 17 de
   `~/.cache/camtrackvr-android-toolchain`, `ANDROID_HOME=~/Android/Sdk`,
   `./gradlew --no-daemon assembleDebug` → BUILD SUCCESSFUL, APK
   `app/app/build/outputs/apk/debug/app-debug.apk` (87 MB, pacote
   `org.tom.monadophone`, não substitui o app CamTrackVR). Baixados: Gradle
   9.7.1, SDK platform 37, dependências Maven — `~/.gradle` foi de 712 MB a
   2,2 GB. Avisos só de APIs depreciadas em código original. **Não instalado**
   (nenhum aparelho no ADB às 20:50). Mudanças:
   - `SensorPose.kt` (novo): interface `PoseSource` + 3DOF por
     `TYPE_GAME_ROTATION_VECTOR`, remap de eixos para paisagem, conversão
     ENU → OpenXR (−90° em X: norte = −Z, cima = +Y), recentralização só de
     yaw, posição 0. **Eixos não validados no aparelho.**
   - `H264Depacketizer.kt` (novo): RFC 6184 (single NAL, STAP-A, FU-A) +
     interface `RtpDepacketizer` (o `Depacketizer` HEVC implementa).
   - `MonadoDriver.kt`: escolhe `SensorPose`/`ArCorePose` e `video/avc`/
     `video/hevc`; mãos só com ARCore; **bug corrigido**: o decoder era
     configurado com `streamW` como altura.
   - `Settings.kt`: `useArCore` (padrão false), `videoCodec` (padrão `h264`).
   - `MainActivity.kt`: sem ARCore/câmera no modo sensores; opções novas na
     tela de configurações.
   - `AndroidManifest.xml`: câmera/ARCore `required=false` / `optional`.
   Alternativa sem download: implementar o protocolo (multicast 5500, TCP
   5501 com `screen W H`, pose 40 B em 5503, RTP H.264 em 5502 em tela cheia)
   no nosso `android_hmd`, que já tem sensores e receptor H.264.

   Plano original deste passo: trocar ARCore por pose 3DOF de sensores
   (`TYPE_GAME_ROTATION_VECTOR`/`TYPE_ROTATION_VECTOR`, como
   `android_hmd/.../PoseSensorSource.kt`), `Depacketizer.kt` HEVC → H.264
   (RFC 6184: single NAL, STAP-A 24, FU-A 28), `MediaCodec` `video/avc`,
   remover a exigência de ARCore (`ArCoreApk`) e desligar mãos no celular
   (MediaPipe dividia a câmera com o ARCore).
5. 🟡 **Primeiro teste 2026-11-29 20:50:** APK instalado no Redmi
   (`d79a68df`, Android 13, Wi-Fi 192.168.18.140; PC no cabo `enp3s0`
   192.168.18.3). App abriu, `SensorPose: using Game Rotation Vector …
   registered=true`, `start sending beacon packets`. `monado-service`:
   (a) em segundo plano precisa de stdin pollable — com `/dev/null` falha em
   `epoll_ctl(stdin)`; usar `tail -f /dev/null | monado-service`;
   (b) `phone: recvfrom() timed out, no phone found` → o multicast do celular
   não chegou; caiu no compositor de janela (NVIDIA sem display allowlisted,
   sem Wayland, sem saída RandR não-desktop). Suspeita: `ufw` ativo.
   **20:57–21:01, PAREAMENTO OK:** usuário liberou no `ufw`
   `5500:5504/udp` e `5501/tcp` para 192.168.18.0/24. Teste com Python:
   unicast celular→PC:5500 chega, **multicast 239.1.1.1 não** (o roteador não
   repassa multicast Wi-Fi→cabo). Correção no app: o beacon também vai para
   `255.255.255.255` e para `Settings.pcAddress` (novo campo "PC address";
   gravado `192.168.18.3` via `run-as` em `shared_prefs/settings.xml`); o PC
   escuta em `INADDR_ANY:5500`, então aceita. Resultado: `phone: found phone at
   192.168.18.140`, HMD + 2 controles criados, pipeline H.264 criado. O
   celular manda `screen 2260 1080`; o driver grava em `config.cfg` e
   **encerra de propósito para reiniciar** (comportamento do fork) — subir o
   serviço de novo. Segunda subida: `stream started`, serviço estável; no
   celular `paired with 192.168.18.3`, `sending pose to …:5503`,
   `codec started: video/avc` e **`output format … 1280x720`** (frames
   decodificados — vídeo PC→celular funcionando). Falta um app OpenXR para
   gerar imagem: instalar `openxr` (Arch, traz `hello_xr`) e rodar com
   `XR_RUNTIME_JSON=~/src/monado-phone/build/openxr_monado-dev.json`.
   **21:03 — `hello_xr` no Monado (usuário instalou `openxr`):** precisa de
   stdin aberto (ele encerra com "qualquer tecla"):
   `sleep 50 | XR_RUNTIME_JSON=… hello_xr -g Vulkan2 -s Local`. Resultado:
   sistema "Monado: Phone HMD", swapchains 1582x1512 por olho, **45 s sem
   nenhum Xid (0 linhas NVRM) e serviço vivo** — primeiro app VR estável nesta
   GTX 750 Ti. Celular decodifica (`output format 1280x720`), mas com **perda
   de pacotes alta**: `RTP gap` com 200–500 pacotes perdidos por segundo
   (a 4 Mbps/MTU 1200 são ~400 pacotes/s). Causas a investigar: Wi-Fi,
   bitrate/keyframes, loop de recepção do app bloqueando em
   `dequeueInputBuffer` (10 ms por NAL; `sliced-threads` gera vários NALs por
   frame). Usuário viu **os cubos, mas travando**.
   **21:06 — causa e correção da perda:** medido no celular
   (`/proc/net/udp6`, porta 5502): +1234 descartes do kernel em 25 s e
   6,5 MB parados na fila → o app não lia a tempo (não era o Wi-Fi).
   `MonadoDriver.receiveVideo` agora separa recepção e decodificação: a thread
   de rede monta access units pelo bit *marker* do RTP numa
   `ArrayBlockingQueue` de 3 (descarta o mais antigo), e a thread
   `MonadoDecoder` entrega um frame inteiro por buffer de entrada
   (`feedCodec` espera até 5×10 ms drenando a saída; `drainOutput()` novo).
   Retestado 21:08: **0 descartes do kernel, 0 RTP gaps, 0 Xid**; 8 frames
   sem buffer de entrada só nos 2 s iniciais e 1 por fila cheia em ~30 s.
   **21:10 — CONFIRMADO PELO USUÁRIO: imagem fluida e giro da cabeça
   correto** (`hello_xr`, 2 min). Eixos do `SensorPose` (ENU → OpenXR,
   remap paisagem, recentralização de yaw) **validados no aparelho**.
   **Marco: primeiro HMD funcional de ponta a ponta** — pose 3DOF do celular
   → Monado → compositor (compute, sem Xid na GTX 750 Ti) → x264 → RTP →
   MediaCodec no Redmi Note 8.

   **Patch exportado (21:12, reexportado em 2026-11-30 com 2904 linhas):**
   (substituído em 2026-12-02 por `orig_patch/monado-phone/`; base `b7c244e` do fork, licença
   BSL-1.0 do fork). Reaplicar num clone novo: `./apply_patch.sh`.

   **Próximos passos (históricos; estado atual na §0):** (a) decidir commits —
   já feitos, ver §0; (b) ajustes de lente; (c) OpenComposite/xrizer para jogos
   SteamVR; (d) sessão longa (≥ 30 min); (e) `README.md` — já atualizado.
   Passos originais: instalar o APK (`adb install -r …/app-debug.apk`), rodar
   `~/src/monado-phone/build/src/xrt/targets/service/monado-service` (cria
   `~/.config/monado-phone/config.cfg` com `codec=h264` na 1ª execução; o
   driver espera 5 s pelo multicast do celular no probe), abrir o app no
   celular na mesma rede, depois um app OpenXR simples com
   `XR_RUNTIME_JSON=~/src/monado-phone/build/openxr_monado-dev.json`; por fim
   OpenComposite para jogos SteamVR. `ufw` ativo pode bloquear 5500–5504
   (ver Correção 15).
6. ⏳ Ajustes de lente do app CamTrackVR no app do fork (pedido do usuário):
   opção recomendada — distorção no celular com o shader do
   `StereoRenderer` e Monado com `k1=0`/`k2=0`.

### Alternativa avaliada — monado-phone (análise de 2026-11-29)

Clonado (raso) em `~/src/monado-phone` (fora deste repositório, commit
`b7c244e`, 2026-09-19; licença BSL-1.0). Apenas leitura; nada compilado ou
executado. Fork do Monado (runtime OpenXR aberto) com driver `phone` e app
Android para celular em viewer tipo cardboard. **Não é ALVR**, mas trocar o
SteamVR pelo Monado muda a arquitetura do projeto.

| Item | monado-phone | Impacto aqui |
|---|---|---|
| Compositor | Monado, composição em **compute shaders** (`layer.comp`, `distortion.comp`) | **Nenhum shader escreve `gl_Layer`/`gl_ViewportIndex`, sem multiview, sem exigir `VK_EXT_shader_viewport_index_layer`** — elimina P18/P19/P20 e a camada de compatibilidade |
| Extensões Vulkan exigidas | swapchain, dedicated_allocation, external_{fence,memory,semaphore}(+_fd), get_memory_requirements2 | **todas presentes** na GTX 750 Ti com driver 580 (`vulkaninfo`) |
| Vídeo PC→celular | GStreamer: `vah265enc` → RTP H.265 → UDP 5502 (`phone_net.c:272-282`) | não roda aqui (NVIDIA sem VA-API encode; HD 2500 não faz HEVC). Trocar para H.264: `x264enc`, ou `vah264enc` na iGPU Intel, e o app para `video/avc` (temos `RtpH264Receiver.kt`) |
| Pose | **só ARCore 6DOF** (`Pose.kt`), câmera traseira | câmera principal do Redmi quebrada; precisa de fonte 3DOF por sensores (nosso `PoseSensorSource.kt`). Pacote PC: 40 bytes, `qx,qy,qz,qw,tx,ty,tz` floats (`phone_net.c:485-523`) — 3DOF = posição 0 |
| Portas | 5500–5504 (config, stream, pose, mãos) | não colidem com 9000–9006 |
| Mãos | MediaPipe no celular → porta 5504, `phone_controller.c` | sobrepõe-se à Correção 8 |
| Jogos SteamVR | via OpenComposite/xrizer | o driver OpenVR deste repo deixa de ser o caminho do HMD; OSC/FBT seguem independentes |
| Maturidade | hobby, "still in development", testado só em Moto G85 + RTX 5060 | risco de manutenção |

Caminho se o usuário escolher: (1) compilar o Monado do fork (sem o driver
NVIDIA mexido), (2) trocar o pipeline para H.264, (3) app: decodificador AVC +
pose 3DOF por sensores no formato de 40 bytes, (4) testar com um app OpenXR
simples antes de OpenComposite.

---

## 6. Critérios de aceite por etapa

| Etapa | Critério |
|---|---|
| 0 — Auditoria | Arquitetura, riscos e plano documentados. |
| 1 — HMD 3DOF | Pose real chega ao SteamVR; recentralização funciona; yaw/pitch/roll corretos; perda de conexão tratada; sem deriva inaceitável. |
| 2 — Estéreo | Frame composto do SteamVR chega ao telefone, decodifica e aparece nos dois olhos; separação estéreo e óptica validadas. |
| 3 — POV | Stream Camera2 → PC estável, com FPS/latência/perda medidos. |
| 4 — Mãos | Duas mãos rastreadas, landmarks publicados no SteamVR, oclusão tratada. |
| 5 — FBT | Trackers corporais no SteamVR, calibrados e independentes. |
| 6 — Otimização | Latência p95/picos, uso de CPU/GPU, perda e reconexão medidos. |

---

## 7. Comandos de referência

### Python

```sh
./install.sh
./run.sh
./run.sh --synthetic
./test.sh
.venv/bin/python tools/verify_geometry.py --synthetic
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/ui_smoke.py
```

### Android

```sh
env -u ANDROID_HOME android_hmd/build.sh assembleDebug
adb -s d79a68df install -r android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

### Driver

```sh
cmake -S steamvr_driver -B steamvr_driver/build
cmake --build steamvr_driver/build -j2
cmake --install steamvr_driver/build \
  --prefix "$HOME/.local/share/camtrackvr/steamvr-driver"

# Direct mode + captura (caminho atual de vídeo, experimental)
cmake -S steamvr_driver -B steamvr_driver/build-direct \
  -DCMAKE_BUILD_TYPE=Release \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_PROBE=ON \
  -DCAMTRACKVR_ENABLE_DIRECT_MODE_CAPTURE=ON
cmake --build steamvr_driver/build-direct -j2
```

Cena de teste OpenVR (tabuleiros 256x256 diferentes por olho; com o SteamVR
já aberto):

```sh
cmake -S steamvr_driver -B steamvr_driver/build-direct -DCAMTRACKVR_BUILD_SCENE_PROBE=ON
cmake --build steamvr_driver/build-direct --target camtrackvr_scene_probe -j2
steamvr_driver/build-direct/camtrackvr_scene_probe --seconds 300
```

Variáveis de ambiente lidas pelo driver (no processo `vrserver`):

| Variável | Efeito |
|---|---|
| `CAMTRACKVR_STREAM_HOST` | IP do telefone para o RTP. Sem padrão: sem ela (ou `driver_camtrackvr/streamHost`), não há stream. |
| `CAMTRACKVR_CAPTURE_DUMP_DIR` | Grava `eyes_first.ppm`, `eyes_latest.ppm` e 10 s de `stream.h264` da captura. |
| `CAMTRACKVR_STREAM_PORT` | Porta RTP, padrão 9006. |
| `CAMTRACKVR_CAPTURE_GPU_UUID` | Força a GPU Vulkan da captura; padrão: primeira NVIDIA. |
| `CAMTRACKVR_PRESENT_WAIT_MS` | Espera máxima total em `Present()` no dma-buf da cena (padrão 2, 0 desliga, máx. 40). |
| `CAMTRACKVR_SEND_VSYNC=0` | Desliga o anunciador de vsync. |
| `CAMTRACKVR_LEGACY_PROPS=1` | Desliga vsync, app throttling e XR texture sets. |
| `CAMTRACKVR_GLOBAL_INDEX=1` | Diagnóstico: índice de swap global (não usar). |

### Rede e vídeo

```sh
.venv/bin/python -m camtrackvr.steamvr.head_pose_relay
.venv/bin/python -m camtrackvr.steamvr.head_pose_monitor
.venv/bin/python -m camtrackvr.steamvr.head_pose_simulator
.venv/bin/python -m camtrackvr.steamvr.phone_camera_receiver --port 9005
.venv/bin/python -m camtrackvr.steamvr.phone_stereo_test_sender --host IP_DO_TELEFONE
.venv/bin/python tools/stream_steamvr_x11.py --host IP_DO_TELEFONE --encoder libx264 --layout sbs
```

### SteamVR com a camada Vulkan (obrigatório nesta GPU)

O SteamVR aberto pela Steam **não** carrega a camada e o compositor falha.
Feche o SteamVR e abra assim (com a Steam aberta):

```sh
tools/start_steamvr_compat.sh
```

O script compila `tools/vulkan_compat/vk_layer_camtrackvr_viewport_compat.c`
em `~/.local/share/camtrackvr/vulkan-layer/`, gera os manifests e exporta
`VK_LAYER_PATH`, `VK_IMPLICIT_LAYER_PATH` e `ENABLE_CAMTRACKVR_VIEWPORT_COMPAT=1`
antes de executar `vrmonitor.sh`. Essas variáveis substituem os caminhos de
camadas, então Steam overlay, MangoHud etc. ficam desligados nessa sessão. A
origem da camada é `/tmp/opencode/vkcompat` (sessão anterior de agente, sem
documentação); ela foi copiada sem mudanças de lógica.

### Logs

```sh
tail -n 60 ~/.local/share/Steam/logs/vrserver.txt
tail -n 60 ~/.local/share/Steam/logs/vrcompositor.txt
```

---

## 8. O que não fazer

- Não usar ALVR sem alteração formal de escopo.
- Não criar `README.md` em subpastas.
- Não declarar o estágio 2 concluído sem um frame real do compositor no telefone.
- Não tratar `tools/stream_steamvr_x11.py` como captura do compositor.
- Não declarar a captura direct mode funcional só porque há `RTP frame #` no
  log: frames de 16 bytes indicam imagem estática.
- Não abrir o SteamVR pela Steam para testar o direct mode: sem
  `tools/start_steamvr_compat.sh` o compositor não cria o VkDevice (P18).
- Não alterar o Xorg para resolver o compositor: o direct mode já contorna o
  DRM lease.
- Não usar `poll()`/sleep longos no thread do compositor (`Present`).
- Não declarar o receptor RTP validado apenas porque a correção compilou e foi instalada.
- Não declarar 6DOF: a pose atual é 3DOF.
- Não declarar hand tracking sem landmarks reais e publicação no SteamVR.
- Não remover o OSC do VRChat para “simplificar”.
- Não substituir o pipeline corporal existente por um segundo pipeline.
- Não aumentar filas sem limite.
- Não commitar artefatos de build, `.venv`, APK ou `.so`.
- Não alterar o registro do SteamVR sem confirmação do usuário.

---

## 9. Formato de resposta ao usuário

Ao concluir uma tarefa, informe:

1. Arquivos criados ou modificados.
2. O que foi executado (build, testes, medições).
3. Evidências (logs, saídas, capturas de tela).
4. O que continua não verificado.
5. Riscos ou bloqueios encontrados.
6. Próxima tarefa concreta.

Nunca apresente como concluído algo que apenas compilou ou que foi validado
somente por simulação.

## Calibração da palma e recorte (2026-12-02)

- `smooth_beta` padrão: 10 -> 8 (pedido do usuário, sem validação em jogo).
- **Calibração do tamanho da palma** (`camtrackvr/hands/calibration.py`): a profundidade é
  `focal * palma / tamanho_aparente`, então o comprimento da palma escala toda a distância.
  `./start.sh calibrate-palm 0.40` (pare o serviço de mãos antes: ele ocupa a porta 5505) mede com
  UMA mão espalmada à distância dada e salva em `~/.local/share/camtrackvr/hand_calibration.json`.
  `--palm-length` (explícito) > valor salvo > 0.09. Reinicie o serviço de mãos depois.
  A calibração também absorve parte do erro do `focal_scale` na distância usada.
- **Recorte em volta da mão: testado e DESCARTADO.** Em frames reais do celular (cam 20, 864x480)
  e em mãos reduzidas para simular distância, o recorte não deu ganho (mesma detecção 48/48, mesmo
  tempo ~60 ms) e piorou a estabilidade (desvio do tamanho da palma 3,4 px contra 0,75 px, média
  deslocada ~7%). Motivo: em modo de rastreio o MediaPipe já recorta a mão em resolução cheia para
  o modelo de landmarks; só o detector de palma usa 192x192. Ampliar um recorte da mesma imagem não
  acrescenta informação. Não reintroduzir sem uma câmera de resolução maior.

## Clique que levantava a mão (2026-12-02)

- **Causa provável no driver:** em `phone_controller.c` a pose de APONTAR (o raio do ponteiro da
  interface do VRChat) tinha a orientação tirada do dedo indicador (junta 5 -> 8). Ao fazer o gesto
  de clicar o indicador se move e o raio sobe junto. A pose de agarrar já usava a palma.
  **Mudança:** o aim agora usa a direção da palma (pulso -> junta 9), rígida, igual ao grip. Para
  reverter: `git diff src/xrt/drivers/phone/phone_controller.c` no fork do Monado. Sem validação em jogo.
- **Profundidade com compensação de inclinação** (`estimator.tilt_factor`): inclinar a mão encurta a
  palma na imagem, o que lia como "mais longe". Os landmarks de mundo dão a fração da palma que
  continua no plano da imagem; só a razão é usada (a escala absoluta deles varia de 5 a 9 cm e não
  é confiável), normalizada para a palma plana (0,93, medido 0,89-0,95) e limitada a [0,75; 1].
  `--no-tilt-compensation` desliga. Sem validação com movimento real.

## Orientação do app e âncora da palma (2026-12-02)

- App do celular travado em paisagem **invertida** (`reverseLandscape`, câmeras à direita, preferência do usuário). O PC gira o quadro 180° antes do MediaPipe: `--phone-image-rotation` (padrão 180; use 0 para a paisagem antiga). Só afeta a fonte `phone`.
- Posição da mão no driver (`phone_controller.c`): agora é o centro da palma (média das juntas 0, 5, 9, 13, 17), não mais o pulso. A direção de apontar continua pulso → junta 9. Para reverter, volte `out_relation->pose.position = wrist`.
- Ambos **não validados** com mão real no VRChat.

## Desempenho do headset, imagem e lados das mãos (2026-12-02)

- **Medição (`tools/measure_bottleneck.py --seconds 60 --phone-ip IP --adb`, VRChat aberto):**
  antes das mudanças, vídeo decodificado no celular 50 fps (p5 45) com tela/GL a 60; rede
  4,3 Mbit/s (teto de 4000 kbps) e 0 "video stalled"; CPU total 55% e x264 fora das threads
  quentes; GPU GTX 750 Ti em 74%; mãos ~10 fps com `in==out`. Leitura: encode e rede não eram
  o gargalo; os quadros faltantes nasciam antes do encode (jogo/compositor/GPU). O FPS interno
  do VRChat não foi medido (MangoHud seria a próxima medição).
- **Mudanças aplicadas:** `bitrate_kbps=8000`, `stream_w=1600`, `stream_h=768`
  (`~/.config/monado-phone/config.cfg`, backup `config.cfg.bak-20261202`; padrões do app em
  `Settings.kt` iguais, senão o decoder abre com outro tamanho). Câmera de mãos: faixa de AE
  até 30 fps + filtro com tolerância + padrão 20 fps. Medido depois: câmera/serviço de mãos
  ~15 fps (era 7,5-10), conversão JPEG ~22 ms. Usuário: "super jogável". Não re-medido: FPS do
  jogo e GPU com o stream maior. Se a GPU limitar: 1440x688.
- **Causa dos 7,5 fps da câmera:** sem faixa de AE a câmera entregava ~15 fps e o filtro estrito
  de 12 fps descartava 1 a cada 2 quadros (hipótese consistente com o log, faixa real não lida).
- **Troca esquerda/direita (relato do usuário):** acontecia ao interagir com a interface e só
  voltava ao normal depois de tirar as mãos da vista. Causa: continuidade do pulso trava a mão no
  slot errado até o histórico expirar (0,8 s sem ver o slot). `HandSlotTracker` agora conta
  votos da etiqueta (janela 15, <=2 concordando) e desfaz o travamento (`corrections`).
  Testes em `tests/test_hands_slots.py`. **Não validado com mão real.**
- **Repositórios:** o app e o driver do Monado vivem em `~/src/monado-phone` (repo próprio, com
  mudanças ainda não commitadas, incluindo `PhoneFrameSender.kt`/`Settings.kt` desta sessão).
  o patch antigo de `integrations/` foi substituído por `orig_patch/monado-phone/` (ver abaixo).
- **Arquivos candidatos a remoção** (nada removido; ver resposta ao usuário): `Não_toque_antigo.md`
  (AGENT.md antigo do projeto OSC), `test.sh`/`run_test.sh` (redundantes com `./start.sh test`),
  `phone_hand_tracking/` (pasta vazia), `docs/ALVR_*.md` (ALVR rejeitado), `docs/HAND_TRACKING_STATUS.md` (desatualizado: diz que não há mãos), e o caminho SteamVR
  congelado (`steamvr_driver/`, `android_hmd/`, `tools/stream_steamvr_x11.py`,
  `tools/start_steamvr_compat.sh`, `tools/vulkan_compat/`, `docs/VIDEO_*`). Não apagar
  `steamvr_driver/` sem decisão do usuário: o AGENT.md o mantém como referência congelada.
- **Próxima tarefa:** com o jogo aberto, rodar de novo a medição de 60 s (+ MangoHud no VRChat)
  para confirmar FPS/GPU com 1600x768/8 Mbit e validar a correção de lados na interface.

## Dependências como patches (2026-12-02)

- Estrutura: `orig_patch/monado-phone/` (SOURCE + 5 patches de `git format-patch`, base `b7c244e` do
  `ttomf/monado-phone`), `third_party/` (clones) e `bin/` (compilados), os dois últimos no
  `.gitignore`. Scripts: `install_deps.sh` (pacman testado, apt não testado, confere Android SDK),
  `apply_patch.sh` (clona + `git am`, idempotente, `--reset`), `compile.sh [monado|app|all]`.
- **Validado em clone limpo (2026-12-02):** árvore do clone + patches idêntica ao fork local
  (branch `camtrackvr`, HEAD `b6aedfc`); APK compilou; Monado compilou do zero (561 alvos, `-j3`);
  manifesto gerado em `bin/` aponta para `bin/`. NÃO testado: rodar o stack inteiro a partir de
  `bin/` com o celular (a máquina ainda roda o build antigo em `~/src/monado-phone/build`).
- `start.sh` prefere `bin/` (precisa de `monado-service` e `openxr_monado-dev.json`); sem `bin/`,
  usa o layout antigo. Para trocar de vez: `./apply_patch.sh && ./compile.sh && ./start.sh`.
- Ao mudar o fork, commite em `third_party/monado-phone` (branch `camtrackvr`), apague os
  `000*.patch` e regenere com `format-patch` (ver README). Origens e licenças: `NOTICE.md`.


## Nota para depois: opção de inicialização do VRChat independente da pasta (2026-12-02)

- **Problema:** a opção de inicialização do VRChat no Steam tem o caminho do runtime fixo
  (`XR_RUNTIME_JSON=".../openxr_monado-dev.json"`). Ao trocar para `bin/` ela ficou apontando para
  o build antigo e o jogo caiu no modo desktop (`Init_InterfaceNotFound`: cliente OpenXR antigo +
  serviço novo). Também quebra se o repositório mudar de pasta.
- **Ideia do usuário:** um arquivo/comando que ache o Monado certo sem depender da pasta pai e gere o
  comando de execução.
- **Ajuste proposto (não implementado):** não precisa "ler todas as pastas pai". O `start.sh` já
  descobre a própria raiz por `BASH_SOURCE` (`ROOT`), e o runtime é `$ROOT/bin/openxr_monado-dev.json`
  (fallback: `~/src/monado-phone/build`). Opções: (1) `./start.sh launch-options` que imprime a linha
  completa com o caminho absoluto resolvido, para colar no Steam; (2) um atalho fixo sem espaços,
  `~/.local/share/camtrackvr/monado-bin -> <repo>/bin`, criado pelo `compile.sh`, usado no Steam
  (assim a linha nunca muda); (3) as duas. O Steam não executa lógica na opção de inicialização sem
  um script de ida (`/caminho/start.sh game %command%`), que ainda precisa de um caminho fixo.
  Recomendado: (2) + (1). O `localconfig.vdf` do Steam não deve ser editado automaticamente.

## Medição com o stream novo (2026-12-02, 23:5x)

- 1600x768 a 8000 kbps, câmera de mãos ~15 fps: CPU total 64% (era 55%), GPU 80% mediana / p95 93%
  (era 74% / 78%), `monado-service` 71% de um núcleo (era 54%), mãos 88% de um núcleo a 14,9 fps
  (inferência 59 ms; era ~10 fps), rede 8,5 Mbit/s (no teto de 8000 kbps). Threads x264 ainda longe de
  saturar; a GPU é o gargalo provável. **Não medido:** FPS decodificado no celular e FPS do jogo
  (celular no headset, `adb devices` vazio; usar `adb tcpip` + Wi-Fi para medir sem cabo). Captura do
  VRChat mostrou 31 fps no contador do jogo. Saída completa em `/tmp/claude-1000/medicao2.txt` (temporária).

## Medição com adb por USB (2026-12-03, 00:0x)

- Com o celular por cabo e o VRChat aberto (stream 1600x768 a 8000 kbps): vídeo decodificado no celular
  **57 fps** mediana (p5 47), antes 50 (p5 45); texturas e GL a 60 fps; 0 `video stalled`; rede 8,4 Mbit/s;
  CPU 63%, GPU 57% (p95 67%; outra medição, outra cena, deu 80%), `monado-service` 75% de um núcleo,
  mãos 15,0 fps com inferência 43 ms. Conclusão: o stream maior NÃO piorou o FPS do vídeo; melhorou.
  Não medido: FPS interno do VRChat. Saída em `/tmp/claude-1000/medicao3.txt` (temporária).
- adb por Wi-Fi não foi configurado (o usuário preferiu usar o cabo).

## Suavização selecionável e troca de lados (2026-12-03)

- `start.sh`: `euro [NIVEL]` / menu `e` / `restart-hands`. Níveis: muito-suave 0.5/6 (padrão do start.sh,
  pedido do usuário para teste), suave 0.65/7 e sensivel 1.2/12 (valores meus, sem validação em jogo),
  padrao 0.8/8 (padrão da CLI). Precedência: `CAMTRACKVR_EURO` > `~/.config/camtrackvr/euro_preset` >
  muito-suave; `CAMTRACKVR_HANDS_ARGS` vem depois e vence.
- Correção por votação de etiqueta REVERTIDA (e760690 mantém só o diagnóstico `--trace-slots`).
  Hipótese (não provada) para ter piorado: a etiqueta do MediaPipe erra de forma consistente justamente
  nas poses da interface, e a votação seguia a etiqueta errada. Trace de ~190 s (2486 quadros): em
  quadros de mão única a etiqueta discordou do slot em ~15%. O usuário considera a troca de lados
  tranquila agora; não aprofundado. O arquivo `slots_trace.jsonl` em `~/.local/share/camtrackvr/logs/`
  pode ser apagado.


- **Feedback do usuário (2026-12-03):** com `muito-suave` (0.5/6) o resultado "ficou incrível"; atraso máximo sentido ~50 ms (percepção, não medido).

## launch-options implementado (2026-12-03)

- `./start.sh launch-options [--no-nvidia]` (opção (1)+(2) da nota anterior): imprime a linha do Steam,
  cria o atalho `~/.local/share/camtrackvr/monado-bin -> bin/` e regenera o manifesto
  (`tools/write_monado_manifest.sh`; o `compile.sh` usa o mesmo script). Teste automatizado em
  `tests/test_start_script.py`. **Não validado no Steam:** usar o atalho como `XR_RUNTIME_JSON` dentro do
  pressure-vessel (o JSON continua com `library_path` real). A linha manual que já funciona segue válida.
  O `localconfig.vdf` continua sendo colado pelo usuário.


## Serviços sem arquivo de PID (2026-12-03)

- `start.sh`: `is_running` agora reencontra o serviço em `/proc` (`discover_pid`, compara o argv real: monado = argv[0] igual a `$MONADO_SERVICE`; hands = python main.py --phone-hands, sem --calibrate-palm) quando o `.pid` some, e regrava o arquivo; `status`, `stop`, `restart-*` e novos starts passam a enxergá-lo. A causa de o `monado.pid` ter sumido não foi identificada. Teste: `test_running_service_without_pid_file_is_rediscovered`.

## P0 — mãos no celular, medido em 2026-12-16 (01:00–01:03)

Primeira medição do caminho MediaPipe Hand **no celular** com o APK novo (`0174a400…`), câmera 20,
`Tracker de mãos no PC` desligado, sem cliente OpenXR e **sem cabo** (adb Wi-Fi `192.168.18.149:5555`).
Objetivo: saber o custo antes de portar `slots`/One Euro. Método completo em `hands-phone.md` §3.

**Comandos**

```bash
export ANDROID_SERIAL=192.168.18.149:5555
./start.sh monado -d        # espera "o Monado encontrou o celular (Phone HMD)"
adb shell pidof org.tom.monadophone
# loop de 60 amostras: temperaturas das zonas + top do app + logcat filtrado
# (script em /tmp/opencode/p0_phone_hands.sh; o essencial está em hands-phone.md §3)
```

**Resultado (60 amostras em 159 s; o adb Wi-Fi espaçou as amostras para ~2,6 s)**

| Métrica | Valor |
|---|---|
| Taxa de frames para o MediaPipe (`frames=` do `Camera2HandSource`) | **8,73 fps** (34 janelas, todas 8,7) |
| Inferência implícita | ~115 ms/frame (a taxa é limitada por ela, não pelo gate de 30 fps) |
| CPU do app (`top`) | 136–166%, média **146%** (~1,5 núcleo) |
| CPU (`cpu-1-0-lowf`) | 57,0 → **71,2 °C**, média 62,5 |
| GPU (`gpu-usr`) | 52,8 → 59,3 °C |
| Câmera (`camera-usr`) | 52,8 → 58,3 °C |
| Display (`display-usr`) | 50,9 → 55,8 °C |
| Bateria | 34,2 → 36,5 °C (sem carregar) |

**Leitura**

- O caminho do celular **funciona e é estável em taxa** (8,7 fps sem oscilar), mas entrega menos fps que
  o do PC (12–15) e esquenta muito mais: 71 °C de CPU em ~3 min, contra 54,5 °C de pico no modo PC.
- O custo saiu do PC (~0,9 núcleo) e apareceu no celular (~1,5 núcleo). Como o celular é o lado com
  menos folga térmica (e ainda vai decodificar vídeo + GL na sessão real), a migração **não é ganho
  automático**: precisa de otimização ou de outra divisão de trabalho.
- Suspeita principal do 1,5 núcleo: conversão YUV→RGBA + cópias de 0,9 MB por frame em Kotlin, somadas
  ao overhead do delegate GPU. A inferência em si está na GPU, mas o caminho de entrada é CPU.

**Limitações (não ignorar ao comparar)**

- Celular já quente no início (vinha de ~20 min com a câmera aberta); repetir a frio.
- Sem VRChat/decodificação de vídeo: a temperatura absoluta de uma sessão real é maior.
- Sem mão garantidamente no quadro; com mão detectada a inferência pode custar mais.
- adb por Wi-Fi adiciona tráfego e latência de comando; o fps de mãos em si é medido no aparelho.

**Como continuar**

1. Repetir com o aparelho frio, mãos no quadro e VRChat aberto; registrar em `hands-phone.md`.
2. Testar 480×270 e limite de fps; medir de novo temperatura e taxa.
3. Só então decidir: otimizar o modo celular × manter o PC (encode 30,3 ms) × relay fino.
   A ordem de porte (se for em frente) é `slots` → One Euro → conversão/tilt/calibração.
