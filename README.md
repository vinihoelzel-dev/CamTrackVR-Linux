# CamTrackVR (Linux)

CamTrackVR reúne duas frentes no mesmo repositório:

1. **Rastreamento corporal por webcam** com saída OSC para o VRChat.
2. **HMD com smartphone Android**: o celular, num headset tipo cardboard
   (Shinecon G06), funciona como tela e fonte de orientação 3DOF para jogos VR
   no PC.

O projeto foi desenvolvido para Linux (Arch/CachyOS), com hardware modesto:
Intel Core i5-3570, 12 GB de RAM e NVIDIA GTX 750 Ti de 2 GB (driver 580).

> **Estado atual (2026-11-30, fim do dia):** o HMD **funciona de ponta a ponta**
> pelo **Monado** (runtime OpenXR aberto), usando o fork
> [monado-phone](https://github.com/ttomf/monado-phone) com as adaptações do
> CamTrackVR (patches em `orig_patch/monado-phone/`). Testado com `hello_xr`:
> imagem fluida no celular e rotação da cabeça correta. O **tracking de mãos
> roda no PC** e foi validado no celular real com mão detectada (21 landmarks
> chegando na UDP 5504 e aparecendo no `hello_xr`). O caminho antigo pelo
> SteamVR foi **abandonado**: o compositor do SteamVR derruba a GTX 750 Ti
> (erros `Xid 13` da GPU e, no driver 580, congelamento do PC). Veja
> [HMD via Monado](#hmd-via-monado-caminho-principal).
>
> **Commits:** repo principal `255c71a`, fork `1d22ab3`. Backups preservados nas
> tags `backup-before-pc-hands` e `backup-before-yuv-fix` nos dois repos.
> Estado de engenharia detalhado: `AGENT.md` (§0).

---

## Escopo e plataformas

- **Plataforma:** hoje o projeto roda **somente em Linux**. A **build para Windows ainda está por vir**
  (os scripts, o Monado do fork e o `start.sh` são Linux).
- **Jogos testados:** **todos os testes foram feitos no VRChat** (Steam/Proton, via xrizer + Monado).
  Outros jogos OpenVR/OpenXR não foram testados e podem não funcionar.
- **Contexto:** o desenvolvimento foi feito em hardware modesto e fora do comum (GPU antiga), o que
  explica as escolhas de CPU/stream abaixo.

## Requisitos de hardware

Os valores **recomendados** são o hardware em que o projeto foi desenvolvido e usado, e rodam o VRChat de
forma aceitável (jogável, não fluida: numa captura o contador do VRChat marcava ~31 fps). Os **mínimos**
são uma **estimativa** do que deve apenas abrir e conectar; **não foram testados** em hardware mais fraco.

| | Recomendado (testado) | Mínimo (estimativa, não testado) |
|---|---|---|
| **CPU** | Intel Core i5-3570 (4 núcleos, 3,4 GHz) | 4 núcleos a ~3 GHz (x264, MediaPipe e o jogo disputam CPU) |
| **RAM** | 12 GB | 8 GB |
| **GPU** | NVIDIA GTX 750 Ti, 2 GB, driver proprietário 580 | GPU com Vulkan 1.1 e 2 GB de VRAM |
| **Sistema** | Manjaro/Arch Linux, kernel 7.3 | Linux x86_64 com Vulkan, GStreamer e Python 3.11+ |
| **Rede** | PC em cabo (Ethernet) + celular em Wi-Fi no mesmo roteador | celular em Wi-Fi 5 GHz na mesma sub-rede |
| **Celular** | Redmi Note 8, Android 10+ | Android 10 (API 29), giroscópio, câmera com saída YUV via Camera2 |
| **Headset** | Shinecon G06 (cardboard com abertura para a câmera) | qualquer suporte de celular tipo Cardboard com abertura para a câmera |

Uso medido na sessão de referência (VRChat aberto, 60 s). Antes, com o stream de 1280x720 a 4000 kbps,
e depois, com o stream atual de 1600x768 a 8000 kbps e câmera de mãos a ~15 fps:

| | Antes | Depois |
|---|---|---|
| CPU total | ~55% | ~64% |
| GPU (GTX 750 Ti) | ~74% (p95 78%) | ~80% (p95 93%) — o recurso mais apertado |
| `monado-service` | ~0,5 núcleo | ~0,7 núcleo |
| Serviço de mãos | ~0,7 núcleo, ~10 fps | ~0,9 núcleo, ~15 fps |
| Rede PC→celular | ~4,3 Mbit/s | ~8,5 Mbit/s (no teto configurado) |
| Vídeo decodificado no celular (tela a 60) | 50 fps (p5 45) | **57 fps (p5 47)** |

A GPU varia bastante com a cena: em duas medições com o stream atual deu 80% (p95 93%) e 57% (p95 67%).
O FPS interno do jogo **não foi medido** (o contador do VRChat marcou 31 numa captura).

## O que você precisa fazer (passo a passo)

1. **Preparar o PC** (Linux): `./install_deps.sh` instala os pacotes de sistema (pacman; apt não foi
   testado), confere o Android SDK e cria o `.venv` com MediaPipe e demais dependências Python.
   Instale você mesmo o **Android SDK** com a plataforma `android-36` ou mais nova e o JDK, e
   exporte `ANDROID_HOME` (o script só confere e explica).
2. **Baixar e compilar o Monado:** `./apply_patch.sh && ./compile.sh`. O resultado fica em `bin/`
   (a primeira compilação demora).
3. **Instalar o app no celular:** ative as *Opções do desenvolvedor* e a *Depuração USB*, conecte por
   cabo e rode `adb install -r bin/MonadoPhone-camtrackvr.apk`.
4. **Configurar o app** (Configurações → Rastreamento): ligue *Tracking de mãos no PC*, escolha a câmera
   (no Redmi Note 8, ID 20) e confirme o endereço do PC. Conceda a permissão de câmera. Celular e PC
   precisam estar na **mesma rede**.
5. **Liberar o firewall do PC** (ajuste a faixa de IP da sua rede):
   `sudo ufw allow from 192.168.18.0/24 to any port 5500:5505 proto udp` e
   `sudo ufw allow from 192.168.18.0/24 to any port 5501 proto tcp`.
6. **Configurar o VRChat no Steam** (VRChat → Propriedades → Opções de inicialização). O jeito fácil:
   `./start.sh launch-options` imprime a linha pronta, com o caminho resolvido (e cria o atalho fixo
   `~/.local/share/camtrackvr/monado-bin -> bin/`, que não muda se você mover o repositório; nesse caso rode
   o comando de novo). Sem GPU NVIDIA híbrida use `--no-nvidia`. Manualmente, troque `<REPO>` pelo caminho
   deste repositório. O `XR_RUNTIME_JSON` **precisa apontar para o `bin/` atual**;
   apontar para um build antigo faz o jogo cair no modo desktop (`Init_InterfaceNotFound`):

   ```text
   __NV_PRIME_RENDER_OFFLOAD=1 __VK_LAYER_NV_optimus=NVIDIA_only __GLX_VENDOR_LIBRARY_NAME=nvidia PRESSURE_VESSEL_IMPORT_OPENXR_1_RUNTIMES=1 XR_RUNTIME_JSON="<REPO>/bin/openxr_monado-dev.json" PRESSURE_VESSEL_FILESYSTEMS_RW="$XDG_RUNTIME_DIR/monado_comp_ipc" VR_OVERRIDE="$HOME/.local/share/camtrackvr/compat/xrizer/current" gamemoderun %command%
   ```

   (Sem GPU NVIDIA híbrida, retire as três variáveis `__NV_*`/`__VK_*`/`__GLX_*`.) O `gamemoderun`
   (pacote `gamemode`) põe a CPU no clock máximo só enquanto o jogo roda; o `launch-options` o inclui
   quando está instalado (`--no-gamemode` tira).
7. **Subir tudo, nesta ordem:** abra o app no celular → `./start.sh` (instala o xrizer sozinho na
   primeira vez; o Monado só descobre o celular ao iniciar) → abra o VRChat → coloque o celular no
   headset.
8. **Calibrar a palma** (uma vez, com o serviço de mãos parado): `./start.sh calibrate-palm 0.40`,
   com uma mão espalmada a 40 cm da câmera. Ajuste a lente no app até a imagem ficar confortável.
9. **Escolher a suavização das mãos** (One Euro): `./start.sh euro` lista os níveis e `./start.sh euro NIVEL`
   salva a escolha (`muito-suave` é o padrão: `--smooth-min-cutoff 0.5 --smooth-beta 6`; `suave` 0.65/7;
   `padrao` 0.8/8; `sensivel` 1.2/12). Aplique sem derrubar o Monado com `./start.sh restart-hands`.
   Também há a opção `e` no menu. Argumentos em `CAMTRACKVR_HANDS_ARGS` prevalecem sobre o nível.
10. **Ajustar o desempenho** (opção `p` no menu): `./start.sh perf` mostra e `./start.sh perf CHAVE VALOR`
   salva. `comp` (padrão 90) é a escala interna do compositor (`XRT_COMPOSITOR_SCALE_PERCENTAGE`;
   o Monado puro usa 140). `scale` (padrão 0.90) é o `screen_scale` do driver e reduz juntos a
   resolução do alvo, a resolução por olho do jogo e a origem do stream, sem mudar FOV nem distorção.
   `hz` (30, 45 ou 60; padrão 60) é o ritmo do compositor: um jogo que não segura 60 cai direto para
   30, e 45 dá um degrau intermediário. Faixa sugerida para `comp` e `scale`: 86–92.
   `bitrate` (padrão 18000 kbit/s, sugerido 14000–22000) e `deblock` (padrão `0,0`; `off` desliga)
   controlam a qualidade do vídeo no celular: o `ultrafast` do x264 desliga o filtro de blocos, e o
   `deblock` o religa por ~3–5% a mais de CPU. Aplique com `./start.sh restart-monado` e reabra o jogo.
11. **Braços pela webcam (opcional, experimental):** quando a câmera do celular perde uma mão, o
   MediaPipe Pose na webcam do PC diz onde ela está, e o controle continua no lugar em vez de sumir.
   Os dedos continuam vindo só do celular. Ligue com `./start.sh arms on`; para a webcam de lado,
   `./start.sh arms rotate 270` (ou 90); informe sua altura com `./start.sh arms altura 175` (o MediaPipe
   encolhe o corpo, e sem isso o braço esticado fica curto e o avatar dobra o cotovelo); depois
   `./start.sh restart-monado` e `./start.sh restart-arms`.
   A webcam precisa ver você da cabeça ao quadril. O alinhamento é automático: comece de frente
   para a webcam e mexa as mãos na frente do rosto por alguns segundos. O log do Monado
   (`phone arms:`) mostra o giro estimado e a distância média entre as duas fontes. Usa a mesma
   webcam do body tracking da interface: rode pelo `./start.sh headless`.
12. **Proteção contra travamento por falta de memória** (recomendado com zram grande): instale o
   `earlyoom` (`sudo pacman -S earlyoom`) e rode `./start.sh oom-setup` para ver e
   `./start.sh oom-setup --apply` para aplicar (pede sudo e guarda o original). Ele decide só pela
   RAM disponível (5%), porque com zram e texturas pouco compressíveis a RAM acaba antes do swap.
   Quando ela acaba, mata o VRChat primeiro e poupa o Monado, as mãos e o desktop.
13. Se algo falhar: `./start.sh status`, `./start.sh logs` e a seção
   [Solução de problemas](#solução-de-problemas). Para medir onde está o gargalo:
   `python3 tools/measure_bottleneck.py --seconds 60 --phone-ip IP_DO_CELULAR --adb`.

## Capturas

Dentro do VRChat, pelo headset de celular (mãos rastreadas no PC e raio do ponteiro na interface):

![Mãos e menu do VRChat](imagens/vrchat-maos-menu.png)

![Configurações gráficas do VRChat](imagens/vrchat-graficos.png)

## Dependências, patches e compilação

O Monado (driver `phone` + app do celular) vem do fork de terceiros `ttomf/monado-phone` e **não é
versionado aqui**. O repositório guarda só as nossas alterações, como patches:

```
orig_patch/monado-phone/   SOURCE (URL + commit-base) e 000N-*.patch
third_party/               clones das dependências (ignorado pelo git)
bin/                       resultado das compilações (ignorado pelo git)
```

```sh
./install_deps.sh        # pacotes de sistema (pacman; apt não testado), Android SDK (confere) e venv
./apply_patch.sh         # clona monado-phone em third_party/ e aplica os patches (idempotente)
./compile.sh             # monado-service + libopenxr_monado.so + APK -> bin/   (monado|app|all)
adb install -r bin/MonadoPhone-camtrackvr.apk
./start.sh               # usa bin/ se existir; senão o build antigo em ~/src/monado-phone/build
```

Para criar um novo patch depois de mexer em `third_party/monado-phone` (branch `camtrackvr`):
commite lá e rode `git -C third_party/monado-phone format-patch -o "$PWD/orig_patch/monado-phone"
b7c244e..HEAD` (apague os `000*.patch` antigos antes). Origens e licenças: `NOTICE.md`.

## O que funciona hoje

- **HMD via Monado:** pose 3DOF pelos sensores do celular (sem câmera/ARCore),
  compositor do Monado em compute shaders, vídeo H.264 (x264) por RTP/Wi-Fi,
  decodificação MediaCodec com recepção e decodificação em threads separadas.
- **Lente no celular:** distorção (k1, k2), separação e zoom ajustáveis ao vivo
  no app, salvos entre sessões.
- **Mãos no PC:** o celular envia JPEG da câmera auxiliar escolhida (ex.:
  ultra-wide ID 21); o PC roda MediaPipe HandLandmarker e publica os landmarks
  em UDP 5504 para o Monado. O celular não roda MediaPipe nem esquenta com isso.
- Captura de webcam e rastreamento corporal com MediaPipe Pose, com envio OSC
  para o VRChat.
- Interface Qt com prévia, calibração, diagnósticos e configurações.
- App CamTrackVR Android original (sensores, Camera2, H.264/RTP, teste
  estéreo) e ferramentas de teste (simulador de pose, relay, receptores).

## O que ainda não funciona / não foi validado

- Jogos além do VRChat (via xrizer/Monado) — não testados. Build para Windows — por vir.
- Ajuste fino da lente no Shinecon G06 — os controles existem, os valores
  ideais ainda não foram encontrados.
- Rastreamento de mãos no PC — validado com webcam, emissor JPEG simulado e
  celular real (câmera 21 → 5505 → MediaPipe → 5504), inclusive com mão detectada
  e landmarks chegando ao `hello_xr`, e agora também em jogo (VRChat; ver capturas).
- Sessão longa (≥ 30 min) com medição de latência e temperatura.
- Trackers corporais dentro do VR (o OSC vai apenas para o VRChat).
- 6DOF: a cabeça é apenas 3DOF (orientação), sem posição.

---

## HMD via Monado (caminho principal)

O PC roda o `monado-service` (compilado do fork) e o celular roda o app do
fork adaptado (pacote `org.tom.monadophone`, separado do app CamTrackVR).

### 1. Preparar o código (uma vez)

```sh
# Forma manual (o ./apply_patch.sh faz isto em third_party/monado-phone):
git clone https://github.com/ttomf/monado-phone.git ~/src/monado-phone
cd ~/src/monado-phone
git checkout b7c244e
git am "<caminho do CamTrackVR>"/orig_patch/monado-phone/0*.patch
```

Dependências do PC (Arch): `cmake`, `ninja`, `eigen`, `glslang`, `vulkan-headers`,
`gstreamer`, `gst-plugins-ugly` (x264enc) e `openxr` (traz o `hello_xr`).

### 2. Compilar o Monado

```sh
cd ~/src/monado-phone
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
nice cmake --build build -j3
```

### 3. Compilar e instalar o app

Precisa do Gradle 9.7.1 (baixado pelo `gradlew`), JDK 17 e Android SDK 37 em
`~/Android/Sdk`:

```sh
cd ~/src/monado-phone/app
export JAVA_HOME=<JDK 17> ANDROID_HOME=~/Android/Sdk
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### 4. Rede

- Libere as portas no firewall: `sudo ufw allow from 192.168.18.0/24 to any port 5500:5505 proto udp`
  e `sudo ufw allow from 192.168.18.0/24 to any port 5501 proto tcp`. A 5505 é
  usada apenas pelo envio de imagens para o tracking de mãos no PC.
- Muitos roteadores não repassam multicast do Wi-Fi para o cabo. No app, abra
  as configurações e preencha **PC address** com o IP do PC (ex.: `192.168.18.3`).

### 5. Usar

1. Abra o app no celular (ele fica procurando o PC).
2. No PC, suba o serviço (precisa de uma entrada aberta no stdin):

   ```sh
   cd ~/src/monado-phone/build
   tail -f /dev/null | ./src/xrt/targets/service/monado-service
   ```

   Na primeira conexão o celular informa o tamanho da tela; o serviço grava
   em `~/.config/monado-phone/config.cfg` e **encerra de propósito**. Rode o
   comando de novo.
3. Rode um app OpenXR, por exemplo:

   ```sh
   sleep 600 | XR_RUNTIME_JSON=~/src/monado-phone/build/openxr_monado-dev.json hello_xr -g Vulkan2 -s Local
   ```

4. No celular, toque na tela para mostrar os controles de lente (separação,
   k1, k2, zoom, recentralizar, óptica padrão). Em **Configurações → Tela** o
   brilho fica em 65% por padrão (ajustável de 20% a 100%) — pretos mais
   profundos e menos calor/bateria que o antigo 100% forçado.

### Rastreamento de mãos no PC

No app do fork, abra **Configurações → Rastreamento** e:

1. Deixe **Rastreamento de mãos** ligado.
2. Ative **Tracking de mãos no PC**.
3. Escolha a câmera com **Escolher câmera** (no Redmi Note 8, use a auxiliar
   `ID 21 · AUX · ultra-wide`).
4. Ajuste, se quiser, `Imagens (PC)` em **Rede** (padrão `5505`).

No PC, inicie o processo de mãos **antes** de parear o celular:

```sh
cd "<caminho do CamTrackVR>"
.venv/bin/python main.py --phone-hands
```

Para abrir uma visualização ao vivo com a imagem recebida, os landmarks 2D do
MediaPipe e o esqueleto 3D já convertido para o espaço enviado ao Monado:

```sh
.venv/bin/python main.py --phone-hands --preview
```

A janela separa a imagem com detecção do painel pós-conversão em metros. Assim,
é possível conferir se a mão está sendo detectada e se a posição, escala e eixos
resultantes parecem coerentes antes de atribuir o problema ao runtime ou ao jogo.

O fluxo é:

```
celular (JPEG/UDP 5505) → HandLandmarker no PC → UDP 5504 → monado-service
                         → XR_EXT_hand_tracking → jogo OpenXR
```

Para testar sem o celular (webcam local):

```sh
.venv/bin/python main.py --phone-hands --source local
```

Opções úteis: `--delegate gpu`, `--min-tracking-confidence 0.3`,
`--palm-length 0.09`, `--focal-scale 1.0`, `--report-interval 2`.
O modelo `models/hand_landmarker.task` é baixado pelo `install.sh`.

O celular captura YUV e comprime o JPEG no próprio app (padrão 20 fps, q50; a câmera
entrega ~15 fps reais, ver `AGENT.md`): o encoder
JPEG de hardware do Redmi Note 8 aceita só 1 job e travava a câmera 21 após
~80 frames. Não se esqueça de liberar a UDP 5505 no firewall do PC
(`sudo ufw allow from 192.168.18.0/24 to any port 5505 proto udp`).

> Jogos SteamVR/OpenVR ainda dependem de xrizer/OpenComposite; as mãos chegam
> como `XR_EXT_hand_tracking`, não como botões de controle.

### Prévia da câmera do celular (somente imagem)

O mesmo stream JPEG da UDP 5505 pode ser visto no PC sem MediaPipe, sem
esqueleto e sem sobreposições:

```sh
.venv/bin/python main.py --phone-camera
```

A janela mostra apenas o quadro recebido, ajustado à janela. Use
`--phone-port 5505` ou `--phone-host 0.0.0.0` para mudar a escuta. O celular
precisa estar com o app do HMD pareado e **Tracking de mãos no PC** ativo para
enviar os quadros. Não rode junto com `--phone-hands`: os dois disputam a mesma
porta UDP.

### Configuração do PC (`~/.config/monado-phone/config.cfg`)

- `codec=h264` (padrão do CamTrackVR; `h265` exige VA-API HEVC), `bitrate_kbps`,
  `keyint`, `stream_w`/`stream_h`. Valores atuais: `bitrate_kbps=8000`,
  `stream_w=1600`, `stream_h=768` (antes 4000 e 1280x720; o aspecto 1600x768 fica
  próximo ao da tela do celular, 2260x1080). Os padrões do app (`Settings.kt`)
  acompanham. Se a GPU não aguentar, volte para 1440x688.
- Medição do gargalo (somente leitura, rode com o jogo aberto):
  `python3 tools/measure_bottleneck.py --seconds 60 --phone-ip IP_DO_CELULAR --adb`.
- Com a lente no celular ligada, use `k1=0` e `k2=0` para não distorcer duas
  vezes (backup do valor antigo: `config.cfg.bak-20261129-lens`).

---

## Requisitos

### PC

- Linux x86_64. O ambiente testado é CachyOS/Arch.
- Python 3.11 a 3.14.
- Webcam (a Logitech C270 é a referência do projeto).
- Opcional, para o HMD: SteamVR instalado.
- Opcional, para o driver: CMake 3.24+, compilador C++17 e headers OpenVR
  (baixados pelo CMake).
- Opcional, para os fluxos de vídeo: GStreamer com `gst-plugins-good`,
  `gst-plugins-ugly` e `gst-libav`.
- Opcional, para o diagnóstico de captura do desktop: FFmpeg com `x11grab` e
  `libx264`. O `h264_nvenc` não está utilizável nesta máquina (driver NVIDIA
  550 expõe NVENC API 12.2; o FFmpeg instalado pede 13.1).

### Telefone

- Android 10 (API 29) ou superior para o app do Monado (o app CamTrackVR original aceita API 24).
- O app é compilado com o SDK Android 36+ e um JDK (o Gradle usa o toolchain 21).
- No aparelho de referência (Redmi Note 8), a câmera principal está quebrada; a
  ultra-wide é acessada pelo ID auxiliar 21 e tem imagem desfocada.

---

## Instalação rápida

```sh
./install.sh
```

O script cria o `.venv`, instala as dependências, instala o pacote em modo
editável e baixa o modelo `models/pose_landmarker_lite.task` quando necessário.

Para rodar:

```sh
./run.sh              # webcam + interface
./run.sh --synthetic  # esqueleto animado, sem câmera
./run.sh --no-osc     # somente prévia, sem enviar OSC
```

### VRChat OSC

1. No VRChat, ative `Action Menu > Options > OSC > Enabled`.
2. Mantenha o destino padrão: host `127.0.0.1`, porta `9000`.
3. Os endereços usados são
   `/tracking/trackers/{1..8}/position` e
   `/tracking/trackers/{1..8}/rotation`.
4. O padrão envia quadril (1) e pés (2/3). Peito (4) e cotovelos/braços (7/8)
   são opcionais nas configurações.

Para inspecionar as mensagens:

```sh
.venv/bin/python tools/osc_listen.py --port 9000
```

---

## App Android (HMD)

### Compilar

O script usa o toolchain fixo em `~/.cache/camtrackvr-android-toolchain` e, por
padrão, o SDK em `~/Android/Sdk`. Nesta máquina `ANDROID_HOME` aponta para
`/opt/android-sdk`, que não tem as licenças aceitas; por isso use:

```sh
env -u ANDROID_HOME android_hmd/build.sh assembleDebug
```

O APK fica em:

```text
android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

Instale com:

```sh
adb install -r android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

Também é possível compilar manualmente com Gradle 8.11.1, JDK 17 e
`ANDROID_HOME` definido:

```sh
cd android_hmd
gradle --no-daemon assembleDebug
```

### Usar

1. No PC, inicie o relay de pose:

   ```sh
   .venv/bin/python -m camtrackvr.steamvr.head_pose_relay
   ```

2. No app, use a tela inicial rolável. O status fica fixo no topo e os controles
   estão divididos em seções:
   - **Conexão**: informe o IP local do PC.
   - **Pose 3DOF**: **Iniciar envio de pose** e **Recentralizar orientação**.
   - **Modos de visualização**: **Abrir teste estéreo do Shinecon** e **Entrar
     no modo VR (HMD)**.
   - **Câmera / vídeo**: **Buscar câmeras / atualizar**, seletor de câmera e
     **Enviar vídeo ao PC (UDP 9005)**.
3. Toque em **Entrar no modo VR (HMD)** para enviar pose e abrir o receptor
   estéreo, ou use os botões separados de pose, câmera e teste estéreo.
4. Se algum controle não aparecer na tela, role o painel de configurações.
5. O app mantém a tela ligada, usa modo imersivo e aceita Wi-Fi na mesma rede.

### Câmera POV no PC

No PC:

```sh
.venv/bin/python -m camtrackvr.steamvr.phone_camera_receiver --port 9005
```

No app, selecione a câmera e toque em **Enviar vídeo ao PC (UDP 9005)**. O
receptor usa GStreamer para decodificar e mostrar a imagem.

### Teste estéreo PC → telefone

Este teste **não** usa a saída do SteamVR; ele valida apenas transporte,
decodificação e renderização:

```sh
.venv/bin/python -m camtrackvr.steamvr.phone_stereo_test_sender --host IP_DO_TELEFONE
```

No app, abra o teste estéreo e toque em **Receber PC**.

### Diagnóstico: captura do desktop X11

Quando o compositor do SteamVR não sobe, é possível testar o transporte e o
decodificador com uma captura do desktop. Isso **não** é a imagem estéreo real
do SteamVR e não substitui a integração com o compositor:

```sh
.venv/bin/python tools/stream_steamvr_x11.py \
  --host IP_DO_TELEFONE \
  --encoder libx264 \
  --layout sbs
```

Opções úteis: `--layout duplicate` repete a mesma imagem nos dois olhos,
`--layout sbs` separa as metades de um desktop já side-by-side,
`--capture-size WIDTHxHEIGHT`, `--fps`, `--bitrate-kbps` e `--dry-run`. Nesta
máquina use `libx264`: o `h264_nvenc` falha porque o FFmpeg pede NVENC API 13.1
e o driver instalado expõe 12.2.

---

## Driver SteamVR (legado, não recomendado nesta GPU)

> O caminho pelo SteamVR foi substituído pelo Monado. Nesta GTX 750 Ti o
> compositor do SteamVR exige `VK_EXT_shader_viewport_index_layer` (ausente) e,
> mesmo com a camada `tools/vulkan_compat/`, derruba a GPU ao compor uma app.
> Detalhes no `AGENT.md` (Correções 13, 14 e 17).

O driver registra um HMD 3DOF e dois controles virtuais. Ele **não** recebe os
frames estéreo do SteamVR e **não** deve ser tratado como HMD de produção.

### Compilar e instalar

```sh
cmake -S steamvr_driver -B steamvr_driver/build \
  -DCAMTRACKVR_ENABLE_VIRTUAL_DISPLAY=OFF \
  -DCAMTRACKVR_ENABLE_VIRTUAL_DISPLAY_PROBE=OFF
cmake --build steamvr_driver/build -j2
cmake --install steamvr_driver/build \
  --prefix "$HOME/.local/share/camtrackvr/steamvr-driver"
```

Se o diretório `steamvr_driver/build` já existir com opções antigas, apague-o
antes de configurar ou passe explicitamente as opções acima.

Registre no SteamVR:

```sh
"$HOME/.local/share/Steam/steamapps/common/SteamVR/bin/linux64/vrpathreg" \
  adddriver "$HOME/.local/share/camtrackvr/steamvr-driver/drivers/camtrackvr"
```

Para remover:

```sh
"$HOME/.local/share/Steam/steamapps/common/SteamVR/bin/linux64/vrpathreg" \
  removedriver "$HOME/.local/share/camtrackvr/steamvr-driver/drivers/camtrackvr"
```

> **Nota de diagnóstico:** para tentar o caminho de desktop, `IsDisplayOnDesktop()`
> e `Prop_IsOnDesktop_Bool` foram temporariamente marcados como `true`, e o
> `steamvr.vrsettings` recebeu `requireHmd: false` e `directMode: false` (backup:
> `steamvr.vrsettings.bak-20261129-desktop-stream`). Isso **não** fez o compositor
> subir e não deve ser entendido como suporte real a HMD de desktop.

### Testar a pose sem o telefone

```sh
.venv/bin/python -m camtrackvr.steamvr.head_pose_monitor
.venv/bin/python -m camtrackvr.steamvr.head_pose_simulator
```

O driver escreve o quaternion recebido no `vrserver.txt` a cada 100 pacotes.
Com o relay ativo, o caminho real é:

```text
telefone (UDP 9004) -> relay no PC -> driver em 127.0.0.1:9003
```

### Controles virtuais (DS4/mouse)

```sh
.venv/bin/python -m camtrackvr.steamvr.bridge
```

Requer as dependências opcionais:

```sh
.venv/bin/python -m pip install -e ".[steamvr-input]"
```

---

## Portas de rede

| Porta | Protocolo | Uso |
|---|---|---|
| 9000 | UDP | OSC do VRChat |
| 9002 | UDP loopback | Entrada dos controles virtuais (CTV1) |
| 9003 | UDP loopback | Pose do HMD (CTHP v1) |
| 9004 | UDP LAN | Relay de pose do telefone |
| 9005 | UDP LAN | Vídeo POV H.264/RTP do telefone |
| 9006 | UDP LAN | Vídeo estéreo H.264/RTP para o telefone |

As portas 9002 e 9003 escutam apenas em loopback. As portas 9004, 9005 e 9006
escutam na rede local e não têm autenticação; use-as somente em uma rede
confiável.

---

## Verificação

```sh
./test.sh
.venv/bin/python tools/verify_geometry.py --synthetic
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/ui_smoke.py
```

Os testes cobrem configuração, coordenadas, filtros, OSC, backends de plataforma,
estimador de pose e modos de entrada do SteamVR. Ainda não há testes automatizados
para o protocolo CTHP nem para o comportamento do driver nativo.

---

## Limitações

- O HMD é **3DOF**. A posição da cabeça fica fixa no ponto de origem calibrado.
- A saída estéreo do SteamVR para o telefone não existe de ponta a ponta.
- A captura X11 de diagnóstico duplica ou recorta uma janela do desktop; ela não
  prova que os buffers dos olhos do compositor foram capturados.
- Por ADB, o `HmdActivity` chegou a crashar com `port out of range:-1`. A causa
  foi corrigida em `RtpH264Receiver.kt` e o APK reinstallado, mas não houve
  reteste longo após a correção.
- O envio de pose pelo app não foi confirmado com pacotes no relay durante os
  testes por ADB.
- O vídeo POV ainda não foi validado ao vivo em Wi-Fi com medições de perda e
  latência.
- O rastreamento de mãos no PC foi validado no celular real, mas ainda não em
  jogo; a câmera auxiliar do Redmi Note 8 é desfocada, o que pode prejudicar os
  landmarks em condições de pouca luz.
- O tracking corporal atual publica OSC para o VRChat, não trackers OpenVR.
- A câmera ultra-wide do Redmi Note 8 é desfocada; isso pode inviabilizar
  landmarks de mãos.
- A GTX 750 Ti e o i5-3570 limitam encode, composição e tracking simultâneos.
- Em algumas sessões Linux o compositor do SteamVR falha com
  `VRInitError_Compositor_CannotDRMLeaseDisplay`. Sem compositor não há imagem
  de VR para testar.
- A geometria de display do HMD é provisória e não representa uma calibração
  óptica do Shinecon G06.

---

## Solução de problemas

### Qt não abre

Instale as bibliotecas de sistema necessárias (libGL, libglib2.0,
libxcb-cursor0 e afins) e tente novamente com:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/ui_smoke.py
```

### O SteamVR não mostra imagem

Verifique os logs:

```sh
tail -n 40 ~/.local/share/Steam/logs/vrcompositor.txt
tail -n 40 ~/.local/share/Steam/logs/vrserver.txt
```

Se aparecer `Failed to create direct mode surface` ou
`CannotDRMLeaseDisplay`, o problema é do compositor/GPU, não do app Android.

### O telefone não conecta

- Confirme que o PC e o telefone estão na mesma rede Wi-Fi.
- Libere as portas UDP 9004, 9005 e 9006 no firewall.
- Confirme o IP local do PC no app.
- Verifique se o relay está rodando antes de iniciar o envio de pose.

### A câmera ultra-wide não abre

O fabricante pode bloquear IDs auxiliares para apps fora da lista permitida.
Use **Buscar câmeras / atualizar** e teste os IDs listados. No Redmi Note 8, o
ID 21 abriu a ultra-wide.

### O app HMD crasha ao abrir

Verifique o logcat:

```sh
adb -s SEU_SERIAL logcat -d -t 200 | grep -i camtrackvr
```

Se aparecer `port out of range:-1` em `RtpH264Receiver.start`, recompile e
reinstale o APK; a correção já está aplicada no fonte:

```sh
env -u ANDROID_HOME android_hmd/build.sh assembleDebug
adb install -r android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

---

## Documentação técnica

- `AGENT.md` — instruções de engenharia, estado atual e plano de correção para
  o agente de IA.
- `docs/TECHNICAL_REPORT.md` — relatório técnico histórico do pipeline corporal e
  do driver (estado anterior à auditoria de 2026-11-29).
- `docs/` — auditorias, decisões e bloqueios registrados durante o
  desenvolvimento.

---

## Diagnóstico seguro da camada OpenVR/xrizer/OpenComposite

Para ajudar na solução de problemas, é possível forçar a saída de logs detalhados
da camada OpenVR/xrizer/OpenComposite. Isso não afeta o funcionamento normal do
sistema e pode ser revertido a qualquer momento.

1. Edite o arquivo `~/.config/monado-phone/config.cfg` e adicione ou modifique a
   seguinte linha:

   ```ini
   [openvr]
   log_level=debug
   ```

2. Reinicie o serviço do Monado para aplicar a mudança:

   ```sh
   cd ~/src/monado-phone/build
   tail -f /dev/null | ./src/xrt/targets/service/monado-service
   ```

3. Os logs detalhados serão gravados em `~/.local/share/Steam/logs/vrserver.txt`
   e `~/.local/share/Steam/logs/vrcompositor.txt`. Eles podem ser grandes, então
   use com cautela.

4. Para reverter a mudança, basta remover ou comentar a linha adicionada no
   `config.cfg` e reiniciar o serviço do Monado.

> **Atenção:** logs detalhados podem conter informações sensíveis. Evite compartilhar
> os arquivos de log publicamente.

### Diagnóstico seguro de compatibilidade OpenVR

O diagnóstico abaixo não inicia SteamVR, não inicia jogos e não altera runtime,
registro ou arquivos de instalação:

```sh
.venv/bin/python tools/probe_openvr_compat.py \
  --runtime-json ~/src/monado-phone/build/openxr_monado-dev.json
```

Use `--json` para saída estruturada. O resultado confirma se o runtime Monado,
o `monado-service` e uma instalação local de xrizer/OpenComposite foram encontrados.
Ele não prova compatibilidade de um jogo específico e bloqueia a bridge enquanto
processos `vrserver`, `vrmonitor` ou `vrcompositor` estiverem ativos.

---

## Para iniciar com o menu interativo

```sh
./start.sh
```

O menu permite webcam, modo sintético, prévia sem OSC, tracking de mãos,
prévia do celular, Monado, `hello_xr`, diagnóstico da compatibilidade OpenVR e
execução dos testes. Também aceita opções diretas:

```sh
./start.sh webcam
./start.sh synthetic
./start.sh hands
./start.sh phone-camera
./start.sh monado
./start.sh hello-xr
./start.sh probe
./start.sh test
./start.sh install
```

O modo padrão instala o ambiente e o xrizer oficiais quando necessário, abre a
webcam, inicia o tracking de mãos no PC e inicia o Monado. Ele não inicia SteamVR.
Os processos em segundo plano são encerrados ao fechar a interface ou ao receber Ctrl+C.

```sh
./start.sh            # menu interativo
./start.sh default    # modo completo automático
./start.sh all        # alias de default
./start.sh headless   # o mesmo fluxo, sem a interface Qt (Ctrl+C encerra)
./start.sh restart-monado   # reinicia o Monado (abra o app do celular antes)
./start.sh calibrate-palm 0.40   # mede a sua palma (pare o serviço de mãos antes)
```

O menu também permite opções individuais:

```sh
./start.sh webcam
```

## xrizer com Monado

O xrizer oficial estável **v0.6** pode ser instalado exclusivamente no diretório
`~/.local/share/camtrackvr/compat/xrizer/current`. A instalação usa a archive
SHA-256 `9b2105433e48a20f789e20a14113dbd98650afd116bd232419725a4438dd2149`.

```sh
./start.sh xrizer-install
./start.sh xrizer-check
./start.sh xrizer-remove
```

Para iniciar um executável OpenVR/Linux nativo sem SteamVR:

```sh
./start.sh xrizer-launch -- /caminho/para/jogo
```

O launcher configura somente o processo: `VR_OVERRIDE`, `XR_RUNTIME_JSON` para o
runtime Monado usado pelo CamTrackVR e `PRESSURE_VESSEL_FILESYSTEMS_RW` com os
caminhos necessários. Não modifica `openvrpaths.vrpath` global. O SteamVR não é
iniciado e deve estar fechado antes do teste.

Exemplo de Steam Launch Options baseado na configuração oficial do xrizer:

```text
VR_OVERRIDE=$HOME/.local/share/camtrackvr/compat/xrizer/current XR_RUNTIME_JSON=<REPO>/bin/openxr_monado-dev.json PRESSURE_VESSEL_FILESYSTEMS_RW=$HOME/.local/share/camtrackvr/compat/xrizer/current:<REPO>/bin %command%
```

Para Proton, mantenha inicialmente o mesmo `XR_RUNTIME_JSON`, mas use o caminho
real da biblioteca/libdo Monado dentro do container e valide jogo por jogo. O
sucesso com Proton não foi declarado nem testado automaticamente.
