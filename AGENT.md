# AGENT.md — Instruções para o agente de IA

Este é o documento de trabalho do agente de IA neste repositório. O
`README.md` da raiz é o guia do usuário comum. **Não crie novos `README.md`
dentro de subpastas.** Toda documentação de engenharia, estado atual e plano de
correção deve ficar neste arquivo ou em `docs/`.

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
- NVIDIA GTX 750 Ti, 2 GB.
- CachyOS/Arch Linux, sessão X11.
- Redmi Note 8 com câmera principal quebrada e ultra-wide desfocada (ID 21).

### Restrição de escopo importante

O `AGENT.md` original proíbe o uso do ALVR como dependência, servidor, cliente,
fallback ou solução de streaming. Essa proibição foi **confirmada em
2026-11-29**: o usuário informou que o ALVR quebra no sistema atual, portanto
adotá-lo não é uma opção. Ver `docs/VIDEO_DECISION.md`.

O ambiente ainda tem o wrapper do ALVR instalado no compositor do SteamVR e o
driver `alvr_server` registrado. Essa contradição está descrita na seção 4 e
deve ser removida após confirmação explícita do usuário (Correção 2).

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
10. Não ocupe portas já usadas: 9000 (OSC), 9002 (controles), 9003 (pose do
    driver), 9004 (relay de pose), 9005 (POV) e 9006 (estéreo).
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
| `steamvr_driver/` | Driver OpenVR em C++: HMD 3DOF, dois controles, probe de display e implementação opcional de `IVRVirtualDisplay`. |
| `tools/` | Verificação de geometria, smoke test da UI, listener OSC e download do modelo. |
| `tests/` | Testes Python do pipeline existente. |
| `docs/` | Auditorias, decisões, bloqueios e o relatório técnico histórico. Estado atual na seção 4 deste arquivo. |
| `README.md` | Guia do usuário comum (único README do repositório). |
| `AGENT.md` | Este documento. |

---

## 4. Estado atual verificado

Data da verificação: **2026-11-29**. Distinga sempre o que foi executado do que
é apenas documentado.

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
| Registro do SteamVR | `vrcompositor` é symlink para o wrapper do ALVR; `vrpathreg show` lista `alvr_server` e `camtrackvr`. O binário original existe como `vrcompositor.real` e `vrcompositor-launcher.sh`. |
| Pacotes de pose do telefone | Nenhum `Phone HMD pose` no `vrserver.txt` nesta data. |
| GStreamer | `x264enc`, `compositor`, `avdec_h264`, `rtph264pay` e `fpsdisplaysink` presentes. |
| Git | **Baseline criado em 2026-11-29**: commit `3ae1a45`, 106 arquivos rastreados, árvore limpa. Backup em bundle fora do repositório: `../camtrackvr-baseline-2026-11-29.bundle` (5,1 MB). Sem remote configurado. |

### 4.2 O que está funcional em protótipo

- Pipeline corporal por webcam e OSC para VRChat.
- Interface Qt e ferramentas de verificação.
- Driver OpenVR padrão, com HMD 3DOF e dois controles virtuais.
- Envio de pose CTHP do Android ao PC e relay UDP 9004 → 9003.
- App Android: sensores, Camera2, prévia, encoder H.264/RTP e receptor estéreo
  com MediaCodec.
- Sender de teste estéreo e receiver GStreamer da câmera POV.

### 4.3 O que está quebrado ou bloqueado

1. ~~**Git sem baseline**~~ — **resolvido em 2026-11-29** (Correção 1):
   commit `3ae1a45` com 106 arquivos e bundle de backup fora da pasta.
   Continua sem remote; o bundle é o único backup externo.
2. **Compositor SteamVR falhando** — **causa raiz identificada em 2026-11-29**:
   X server roda na Intel iGPU; monitor está na NVIDIA dGPU; o compositor
   não consegue DRM lease no display NVIDIA. Requer Xorg com NVIDIA como
   GPU primária + reinício de X (ver Correção 3).
3. **Caminho estéreo inexistente de fato**: `virtual_display.cpp` está desligado,
   não compila e a importação Vulkan é tecnicamente inválida.
4. ~~**ALVR ainda instalado no ambiente**~~ — **resolvido em 2026-11-29**
   (Correção 2): `vrcompositor` restaurado ao binário original; `alvr_server`
   removido do `vrpathreg`. Registro limpo.
5. **Sem testes do CTHP e do driver**.
6. ~~**Driver instalado desatualizado**~~ — **recompilado em 2026-11-29**:
   `driver_camtrackvr.so` atualizado (timestamp 09:40, tamanho 132552 bytes).
7. ~~**Documentação desatualizada**~~ — **corrigida em 2026-11-29**
   (Correção 10): `VIDEO_DECISION.md` registra a rejeição do ALVR;
   `TECHNICAL_REPORT.md` movido para `docs/` e marcado como histórico;
   `docs/PHONE_HMD_ARCHITECTURE.md` com aviso de documento histórico;
   referências a READMEs de subpasta removidas; só existe `README.md` na raiz.

---

## 5. Instruções de correção (executar nesta ordem)

As correções P0 são pré-requisito para qualquer avanço. Não pule etapas.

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
ALVR; `vrcompositor` aponta para o launcher do SteamVR (`vrcompositor.real`);
`alvr_server` não está mais no registro; nenhum documento recomenda uma arquitetura proibida.
mais no registro; nenhum documento recomenda uma arquitetura proibida.

---

### Correção 3 — Fazer o compositor do SteamVR iniciar (P0)

**Status: bloqueado por arquitetura de GPU (2026-11-29).**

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

**Problema:** o `.so` instalado é de 27/11; o fonte foi alterado em 28/11.

**Ações:**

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

**Resultado:** `driver_camtrackvr.so` atualizado (timestamp 09:40, 132552 bytes). Build limpo com flags `OFF`.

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
./android_hmd/build.sh
adb install -r android_hmd/app/build/outputs/apk/debug/app-debug.apk
```

### Driver

```sh
cmake -S steamvr_driver -B steamvr_driver/build
cmake --build steamvr_driver/build -j2
cmake --install steamvr_driver/build \
  --prefix "$HOME/.local/share/camtrackvr/steamvr-driver"
```

### Rede e vídeo

```sh
.venv/bin/python -m camtrackvr.steamvr.head_pose_relay
.venv/bin/python -m camtrackvr.steamvr.head_pose_monitor
.venv/bin/python -m camtrackvr.steamvr.head_pose_simulator
.venv/bin/python -m camtrackvr.steamvr.phone_camera_receiver --port 9005
.venv/bin/python -m camtrackvr.steamvr.phone_stereo_test_sender --host IP_DO_TELEFONE
```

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
