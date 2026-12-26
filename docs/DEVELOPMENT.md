# Desenvolvimento, build e operação

> **Atualizado em 2026-12-23.** Passo a passo para preparar o ambiente,
> compilar, rodar, testar e diagnosticar o CamTrackVR-Linux. Estado atual e
> tarefas abertas: [STATE.md](STATE.md); arquitetura: [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Requisitos

### PC

- Linux x86_64 (o ambiente de referência é openSUSE Tumbleweed com X11; os
  scripts de sistema foram escritos para Arch/Manjaro com `pacman` e para
  Debian/Ubuntu com `apt`).
- Python 3.11–3.14 (o `.venv` de referência usa 3.13).
- Webcam (a Logitech C270 é a referência do projeto).
- Para o HMD: `cmake`, `ninja`, `eigen`, `glslang`, `vulkan-headers`,
  `gstreamer` com `gst-plugins-ugly` (x264enc) e `openxr` (traz o `hello_xr`).
- Para o app Android: JDK e Android SDK com a plataforma exigida pelo projeto
  (`compileSdk 37`). No ambiente de referência `JAVA_HOME` aponta para JDK 21;
  documentações antigas citavam JDK 17, e o `compileOptions` do app usa Java 11.
  Se o Gradle reclamar, confira a versão exigida pelo `gradlew` em uso.
- Opcional: `gamemode`, `earlyoom`, FFmpeg com `x11grab` para diagnóstico.

### Celular

- Android 10 (API 29) ou superior.
- Giroscópio e câmera acessível via Camera2.
- Redmi Note 8 com ROM customizada (PixelOS Android 17) é a unidade de
  referência. Nela a câmera principal está quebrada, a ultra-wide (ID 21) tem
  imagem desfocada e a ID 20 é limpa.
- Mesma rede do PC (Wi-Fi 5 GHz preferível).

### Headset

Shinecon G06 ou qualquer suporte tipo cardboard com abertura para a câmera.

## 2. Ambiente Python

```sh
./install_deps.sh        # pacotes do sistema (pede sudo) + confere Android SDK + ./install.sh
./install_deps.sh --check    # só relata o que falta
./install_deps.sh --no-python  # não cria/atualiza o venv
./install.sh             # só o ambiente Python: .venv, dependências, pacote editável e modelos
```

O `install_deps.sh` cobre `pacman` (testado) e `apt` (não testado); em outras
distribuições ele apenas lista o que instalar. O Android SDK não vem dos
repositórios: instale-o você mesmo e exporte `ANDROID_HOME`.

Execução da stack Python:

```sh
./run.sh                # webcam + interface
./run.sh --synthetic    # esqueleto animado, sem câmera
./run.sh --no-osc       # só prévia, sem OSC
```

## 3. Layout do repositório

```text
camtrackvr/          código Python (core, hands, arms, osc, ui, steamvr legado)
android_hmd/         app Android legado do caminho SteamVR
steamvr_driver/      driver OpenVR legado (C++)
orig_patch/          patches do fork monado-phone + SOURCE (URL e commit-base)
third_party/         dependências clonadas (ignorado pelo git)
bin/                 artefatos compilados (ignorado pelo git)
models/              modelos MediaPipe versionados
tools/               utilitários de diagnóstico, medição e verificação
tests/               pytest (Python, C/Bash direcionados)
docs/                 esta documentação
start.sh             painel operacional (menu e comandos)
apply_patch.sh       prepara o fork e aplica os patches
compile.sh           compila Monado e/ou APK para bin/
test.sh              executa o pytest
install*.sh, run.sh  ambiente e execução
```

## 4. Preparar o fork (`apply_patch.sh`)

O Monado adaptado vem do fork público `ttomf/monado-phone` (base `b7c244e`) e
é clonado em `third_party/monado-phone`; o repositório guarda apenas os patches
em `orig_patch/monado-phone/`.

```sh
./apply_patch.sh          # clona se preciso e aplica; não faz nada se já aplicado
./apply_patch.sh --reset  # volta ao commit-base e reaplica (descarta commits locais)
```

**Atenção:** `--reset` descarta commits locais da branch `camtrackvr` e é
recusado se houver alterações não commitadas. Hoje o fork está
deliberadamente sujo com o trabalho do CT-02 (patch `0010` staged no
repositório principal). **Não rode `--reset` nem limpe o fork antes de
preservar esse patch.** Ver [STATE.md](STATE.md#12-estado-das-tarefas-em-andamento).

### Criar um novo patch

Depois de alterar o fork, commite na branch `camtrackvr` e regenere:

```sh
git -C third_party/monado-phone format-patch -o "$PWD/orig_patch/monado-phone" b7c244e..HEAD
# apague os 000*.patch antigos antes de regenerar
```

## 5. Compilar (`compile.sh`)

```sh
./compile.sh monado      # monado-service, libopenxr_monado.so, libmonado.so e manifesto
./compile.sh app         # APK do celular -> bin/MonadoPhone-camtrackvr.apk
./compile.sh             # all (padrão)
./compile.sh monado --jobs 2 --clean
```

O build do Monado é incremental em `third_party/monado-phone/build`; `--clean`
apaga o diretório antes. O manifesto `bin/openxr_monado-dev.json` é gerado com
caminhos apontando para `bin/`. Variáveis: `THIRD_PARTY_DIR`, `BIN_DIR`,
`ANDROID_HOME`.

Instalação do app:

```sh
adb install -r bin/MonadoPhone-camtrackvr.apk
```

O APK ativo em `bin/` pode ser o build de teste com conversão otimizada
(`bin/MonadoPhone-camtrackvr-teste.apk`, também copiado para o nome acima); o
build estável anterior está em `bin/MonadoPhone-camtrackvr-estavel.apk`. O
fonte atual do fork não contém o experimento de conversão (`experiment.diff` em
`bin/hand_bench_artifacts/`), então `./compile.sh app` gera a build sem essas
otimizações e sobrescreve o APK ativo.

## 6. Rodar (`start.sh`)

```sh
./start.sh               # menu interativo
./start.sh default       # instala se preciso + mãos + Monado + xrizer + interface
./start.sh headless      # o mesmo fluxo, sem a janela Qt (Ctrl+C encerra)
./start.sh webcam        # interface Qt com rastreamento corporal
./start.sh synthetic     # interface Qt com esqueleto sintético
./start.sh preview       # interface Qt sem OSC
./start.sh hands         # mãos no PC (celular 5505 -> 5504)
./start.sh phone-camera  # prévia apenas da câmera do celular
./start.sh monado [-d]   # monado-service em primeiro plano (-d = segundo plano)
./start.sh hello-xr      # hello_xr no runtime do Monado
./start.sh status        # serviços, celular conectado e estado das mãos
./start.sh logs [monado|hands]
./start.sh stop          # para os serviços em segundo plano
```

Ordem de uma sessão: **abra o app no celular** → `./start.sh` → abra o VRChat
→ coloque o celular no headset. O `monado-service` só descobre o celular na
inicialização; se o app não estiver aberto antes, ele sobe com HMD simulado e
não abre as portas depois. Nesse caso use `./start.sh restart-monado`.

Mãos no PC usam por padrão o delegate CPU (~1 núcleo inteiro, ~12–18 fps). Para
usar a GPU NVIDIA neste PC (Prime), salve o delegate e reinicie só as mãos:

```sh
./start.sh hands-delegate gpu   # salva em ~/.config/camtrackvr/hands_delegate
./start.sh restart-hands
```

Com `gpu`, o launcher passa `--delegate gpu` e exporta
`__NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia` apenas para o
processo do serviço de mãos. Sem essas variáveis o EGL do MediaPipe escolhe a
Intel integrada, falha com `GL_INVALID_ENUM` e cai silenciosamente para CPU.
Use `./start.sh hands-delegate cpu` para voltar ao CPU;
`CAMTRACKVR_HANDS_DELEGATE=cpu|gpu` sobrepõe o valor salvo.

Ajustes operacionais:

```sh
./start.sh euro                 # nível de suavização das mãos (muito-suave, suave, padrao, sensivel)
./start.sh hand-camera          # mostra o preset de câmera das mãos usado em --hand-camera (padrão 20)
./start.sh hand-camera 21       # escolhe o preset 21 (ultra-wide); aplicar com restart-hands
./start.sh hands-delegate       # mostra o delegate do MediaPipe das mãos (cpu ou gpu)
./start.sh restart-hands        # aplica suavização/câmera/delegate sem derrubar o Monado
./start.sh calibrate-palm 0.40  # palma espalmada a 40 cm da câmera (usa o preset de câmera atual)
./start.sh perf                # mostra comp/scale/hz/bitrate/deblock
./start.sh perf hz 45          # exemplo; aplicar com restart-monado e reabrir o jogo
./start.sh arms on             # braços pela webcam (experimental)
./start.sh arms rotate 270     # webcam de lado
./start.sh arms altura 175     # sua altura em cm
./start.sh restart-arms
./start.sh config              # configuração efetiva do driver (somente leitura)
./start.sh launch-options      # linha pronta para as Opções de inicialização do Steam
./start.sh oom-setup --apply   # earlyoom ajustado para zram (pede sudo)
./start.sh position on        # position_source=webcam no driver (aplique com restart-monado)
CAMTRACKVR_HMD_POSITION=1 ./start.sh webcam   # envia a posição da cabeça estimada pela webcam
```

A posição pela webcam reaproveita o pipeline corporal (uma webcam só). O driver
substitui a translação da pose do celular pela posição recebida; a orientação
continua no celular. Sem o envio, ou após 250 ms sem pacotes, a posição é
invalidada e a orientação permanece.

Variáveis úteis: `MONADO_BUILD`, `CAMTRACKVR_BIN_DIR`, `MONADO_SERVICE`,
`MONADO_RUNTIME`, `PYTHON`, `XRT_LOG`, `CAMTRACKVR_LOG_DIR`,
`CAMTRACKVR_RUN_DIR`, `CAMTRACKVR_EURO`, `CAMTRACKVR_HAND_CAMERA`,
`CAMTRACKVR_HANDS_ARGS`, `CAMTRACKVR_COMP_SCALE`, `CAMTRACKVR_SCREEN_SCALE`, `CAMTRACKVR_REFRESH_HZ`,
`CAMTRACKVR_BITRATE`, `CAMTRACKVR_DEBLOCK`.

## 7. Configuração do driver

Arquivo: `~/.config/monado-phone/config.cfg` (formato `chave=valor`).

| Chave | Uso | Default efetivo (após o CT-02) |
|---|---|---|
| `stream_w`, `stream_h` | Resolução do vídeo PC → celular | 1600×768 |
| `screen_w`, `screen_h` | Resolução informada pelo app | vem do app |
| `screen_scale` | Escala do alvo/render/stream | 0.90 |
| `refresh_hz` | Ritmo do compositor | 60 |
| `bitrate_kbps` | Bitrate do x264 | 18000 |
| `keyint` | Intervalo de keyframe | 30 |
| `deblock` | Filtro de deblock do x264 | `0,0` |
| `k1`, `k2` | Distorção radial do driver | 0 |
| `codec` | `h264` (o `h265` exige VA-API HEVC) | h264 |
| `hand_emulation` | Publica mãos no Monado | true |
| `controller_emulation` | Publica controles virtuais | true |
| `arms` | Braços pela webcam | false |
| `arm_autocal` | Alinhamento automático dos braços | true |
| `position_source` | Fonte da translação da cabeça: `phone` (pacote do celular) ou `webcam` (`CTVX` 5506) | phone |
| `position_port` | Porta UDP loopback do `CTVX` | 5506 |
| `position_timeout_ms` | Validade da posição da webcam (50–2000) | 250 |

O `./start.sh config` mostra os valores efetivos. Com a lente do app ligada,
mantenha `k1=k2=0` para não distorcer duas vezes. O `./start.sh perf` é o
caminho recomendado para ajustar desempenho.

## 8. Rede e firewall

Portas do caminho Monado: 5500/UDP (descoberta), 5501/TCP (configuração),
5502/UDP (vídeo), 5503/UDP (pose), 5504/UDP (mãos), 5505/UDP (JPEG das mãos),
5507/UDP (braços) e 5506/UDP loopback (posição da cabeça pela webcam). Portas do
caminho legado: 9000 (OSC), 9002/9003 (loopback),
9004–9006 (LAN). Detalhes em [ARCHITECTURE.md](ARCHITECTURE.md#7-protocolos-e-formatos).

Não há autenticação nesses canais; use só em rede local confiável.

Firewall:

- **ufw:** `sudo ufw allow from 192.168.18.0/24 to any port 5500:5505 proto udp`
  e `sudo ufw allow from 192.168.18.0/24 to any port 5501 proto tcp`.
- **firewalld** (usado no PC de referência): as regras precisam estar na zona
  correta e ativas no runtime. `firewall-cmd --reload` não aplicou as regras;
  foi preciso `sudo systemctl restart firewalld`.

Diagnóstico rápido de “é firewall ou serviço?”: `EHOSTUNREACH` no celular =
firewall; `ECONNREFUSED` = ninguém escutando.

Muitos roteadores não repassam multicast do Wi-Fi para o cabo. Nesse caso,
preencha o **PC address** nas configurações do app com o IP do PC.

## 9. VRChat, xrizer e opções de inicialização

O xrizer oficial estável é instalado isoladamente em
`~/.local/share/camtrackvr/compat/xrizer/current`:

```sh
./start.sh xrizer-install
./start.sh xrizer-check
./start.sh xrizer-remove
./start.sh xrizer-launch -- /caminho/para/jogo
```

O `launcher` configura apenas o processo (`VR_OVERRIDE`, `XR_RUNTIME_JSON`,
`XDG_CONFIG_HOME`, `PRESSURE_VESSEL_FILESYSTEMS_RW`) e não altera o
`openvrpaths.vrpath` global. O SteamVR deve estar fechado durante o teste.

Nas Opções de inicialização do VRChat no Steam, use o que o
`./start.sh launch-options` imprime:

```text
__NV_PRIME_RENDER_OFFLOAD=1 __VK_LAYER_NV_optimus=NVIDIA_only __GLX_VENDOR_LIBRARY_NAME=nvidia PRESSURE_VESSEL_IMPORT_OPENXR_1_RUNTIMES=1 XR_RUNTIME_JSON="<REPO>/bin/openxr_monado-dev.json" PRESSURE_VESSEL_FILESYSTEMS_RW="$XDG_RUNTIME_DIR/monado_comp_ipc" VR_OVERRIDE="$HOME/.local/share/camtrackvr/compat/xrizer/current" XDG_CONFIG_HOME="$HOME/.local/share/camtrackvr/compat/xrizer/openvr_config" gamemoderun %command%
```

Sem GPU NVIDIA híbrida, remova as três variáveis `__NV_*`/`__VK_*`/`__GLX_*`
(`--no-nvidia`). O `--no-gamemode` remove o `gamemoderun`. O `XR_RUNTIME_JSON`
precisa apontar para o `bin/` atual; um build antigo faz o jogo cair no modo
desktop (`Init_InterfaceNotFound`). O `XDG_CONFIG_HOME` aponta para o registro
isolado criado por `./start.sh xrizer-install`; sem ele, o Proton só encontra o
registro se existir `~/.config/openvr/openvrpaths.vrpath`, e em instalação
limpa o VRChat cai em modo desktop com `Init_PathRegistryNotFound`.

No openSUSE Tumbleweed, `gamemoderun` pode pedir autorização via polkit/`run0`
para `cpugovctl`/`procsysctl` (governor e `split_lock_mitigate`). Esse prompt é
do pacote GameMode da distro, não do Monado/Proton; remova com `--no-gamemode`
se não quiser a alteração de desempenho.

## 10. Testes

```sh
./test.sh                 # pytest completo
./test.sh tests/test_phone_config.py tests/test_start_script.py   # C/Bash direcionados
.venv/bin/python tools/verify_geometry.py --synthetic
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/ui_smoke.py
.venv/bin/pip check
bash -n start.sh
```

O JUnit do app roda no diretório do fork (não altere o workspace principal):

```sh
cd third_party/monado-phone/app
./gradlew :app:testDebugUnitTest
```

Não existe CI configurada. O teste
`tests/test_osc.py::test_pipeline_sends_without_calibration_profile` é
conhecido como instável sob carga. Resultados da última verificação:
[STATE.md](STATE.md#9-testes-existentes-e-resultados-verificados).

## 11. Diagnóstico e medição

```sh
./start.sh status
./start.sh logs monado
./start.sh logs hands
.venv/bin/python tools/measure_bottleneck.py --seconds 60 --phone-ip IP_DO_CELULAR --adb
.venv/bin/python tools/probe_openvr_compat.py --runtime-json bin/openxr_monado-dev.json
adb logcat -s ArCorePose MonadoDriver AndroidRuntime
tail -n 40 ~/.local/share/Steam/logs/vrserver.txt
```

O `measure_bottleneck.py` mede CPU total e por processo, GPU, rede, threads do
Monado, fps do celular e fps/inferência das mãos. Ele não mede o fps interno do
jogo nem o RSS do `monado-service`; para o RSS, use o laço de
`/proc/<pid>/status` descrito em [REFERENCE.md](REFERENCE.md#c-diagnóstico-e-medição).

## 12. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| Qt não abre | Bibliotecas de sistema ausentes | Instale libGL, libglib2.0, libxcb-cursor0 etc.; teste com `QT_QPA_PLATFORM=offscreen` |
| Celular não conecta | Firewall, rede ou app não estava aberto antes do serviço | Libere as portas; preencha o IP do PC; reabra o app e rode `restart-monado` |
| `EHOSTUNREACH` no app | Firewall | Ajuste ufw/firewalld |
| `ECONNREFUSED` no app | Ninguém escutando | Confira `./start.sh status` e os logs |
| Monado não acha o celular | `phone_prober` só procura na inicialização | Abra o app antes e reinicie o serviço |
| Câmera ultra-wide não abre | Fabricante bloqueia IDs auxiliares | Use “Buscar câmeras” e teste os IDs listados |
| App antigo crasha com `port out of range:-1` | Bug já corrigido no fonte | Recompile e reinstale o APK |
| Imagem sem foco/borrada | Câmera auxiliar do Redmi é desfocada | Teste outros IDs; melhore a luz |
| SteamVR sem imagem | Compositor/GPU | Veja `vrcompositor.txt`; `CannotDRMLeaseDisplay` é do compositor, não do app |
| Distorção dupla | Lente do app + `k1/k2` do driver | Zere `k1` e `k2` na config |
| Tracking “congelado” | Sem timeout de pose/mãos (CT-05) | Reinicie o serviço; é limitação conhecida |

## 13. Cuidados com o repositório

- `third_party/` e `bin/` são ignorados pelo git.
- O fork está sujo de propósito com o CT-02; não limpe, não faça `reset` e não
  rode `apply_patch.sh --reset` sem preservar o patch `0010`.
- Não comite `.venv`, APKs, `.so`, logs, dumps ou configurações locais.
- Antes de alterar configurações do SteamVR ou do registro, faça backup.
- O caminho SteamVR (`android_hmd/`, `steamvr_driver/`, `camtrackvr/steamvr/`)
  é legado congelado; não o trate como o caminho atual.
