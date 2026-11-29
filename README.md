# CamTrackVR (Linux)

CamTrackVR reúne duas frentes no mesmo repositório:

1. **Rastreamento corporal por webcam** com saída OSC para o VRChat.
2. **HMD experimental para SteamVR**, usando um smartphone Android como tela e
   fonte de orientação 3DOF.

O projeto foi desenvolvido para Linux (Arch/CachyOS), com hardware modesto:
Intel Core i5-3570, 12 GB de RAM e NVIDIA GTX 750 Ti de 2 GB.

> **Estado atual:** o rastreamento corporal e o HMD 3DOF funcionam em nível de
> protótipo. A transmissão estéreo dos olhos do SteamVR para o telefone ainda
> **não está concluída**. Leia a seção [Limitações](#limitações) antes de testar.

---

## O que funciona hoje

- Captura de webcam e rastreamento corporal com MediaPipe Pose.
- Envio de trackers corporais por OSC para o VRChat.
- Interface Qt com prévia, calibração, diagnósticos e configurações.
- Driver OpenVR Linux que registra um HMD 3DOF e dois controles virtuais.
- Envio de pose do Android para o PC por UDP, com recentralização.
- App Android com enumeração/seleção de câmeras, prévia Camera2 e envio H.264/RTP
  da câmera POV.
- Receptor Android de H.264/RTP estéreo com MediaCodec e renderização lado a lado.
- Ferramentas de teste: simulador de pose, monitor, relay, sender estéreo de
  teste e receptor GStreamer da câmera POV.

## O que ainda não funciona

- Captura dos frames estéreo compostos pelo SteamVR.
- Envio real desses frames ao telefone.
- Rastreamento de mãos e dedos.
- Trackers corporais dentro do SteamVR (o OSC vai apenas para o VRChat).
- Calibração óptica real do headset Shinecon G06.
- 6DOF: a cabeça é apenas 3DOF (orientação), sem posição absoluta.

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

### Telefone

- Android 7.0 (API 24) ou superior.
- O app é compilado com SDK 35 e JDK 17.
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

O script usa o toolchain fixo em `~/.cache/camtrackvr-android-toolchain` e o SDK
em `~/Android/Sdk`:

```sh
./android_hmd/build.sh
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

2. No app, informe o IP local do PC.
3. Toque em **Entrar no modo VR (HMD)** para enviar pose e abrir o receptor
   estéreo, ou use os botões separados de pose, câmera e teste estéreo.
4. O app mantém a tela ligada, usa modo imersivo e aceita Wi-Fi na mesma rede.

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

---

## Driver SteamVR (experimental)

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
- O vídeo POV ainda não foi validado ao vivo em Wi-Fi com medições de perda e
  latência.
- Não há rastreamento de mãos/dedos.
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

---

## Documentação técnica

- `AGENT.md` — instruções de engenharia, estado atual e plano de correção para
  o agente de IA.
- `docs/TECHNICAL_REPORT.md` — relatório técnico histórico do pipeline corporal e
  do driver (estado anterior à auditoria de 2026-11-29).
- `docs/` — auditorias, decisões e bloqueios registrados durante o
  desenvolvimento.
