# Roadmap e tarefas

> **Atualizado em 2026-12-23** (nota de estado em 2026-12-26). Lista
> priorizada de problemas e trabalhos planejados. A numeração CT vem da
> auditoria técnica de 2026-12-23 (Etapa 1); o estado corrente está em
> [STATE.md](STATE.md) e no snapshot operacional `PROJECT_STATE.md` (CT-02,
> CT-03 e CT-05 aprovados; CT-06 aguardando revisão independente). Nada aqui
> foi implementado além do que o status de cada item declara explicitamente.

## 1. Como ler

- **P0:** nada confirmado no caminho atual. O caminho HMD 3DOF + vídeo + mãos
  funciona; não há falha conhecida que impeça o projeto.
- **P1:** alto. Resolver antes de perseguir ARCore/6DOF como próxima
  funcionalidade.
- **P2:** médio. Correções de robustez, reprodutibilidade e validação.
- **P3:** baixo. Limpeza, higiene e itens pequenos.

Regra de trabalho: CT-02, CT-03 e CT-05 estão aprovados no snapshot
operacional; a pendência atual é a revisão independente do CT-06. Não iniciar
CT-04 nem novas implementações antes dessa revisão (`PROJECT_STATE.md`).

## 2. Lista priorizada

### P1 — Alto

#### CT-01 · P1 · 6DOF inexistente fora do ARCore; ARCore inviável no aparelho de referência

- **Descrição:** a cabeça é 3DOF; o único caminho de translação é o ARCore, que
  depende da câmera traseira principal (ausente/quebrada na unidade de
  referência) e pode conflitar com a câmera de mãos. O desenvolvimento/validação
  de ARCore está impossibilitado por agora nessa unidade.
- **Arquivos:** `SensorPose.kt`, `Pose.kt`, `MonadoDriver.kt`, `phone_net.c`,
  `phone_hmd.c`, `config.cfg`.
- **Evidências:** `SensorPose.kt:51,130`; `Pose.kt:175-188`;
  `phone_net.c:646-663`; `phone_hmd.c:350-351`; README/AGENT antigos; lista
  oficial de dispositivos ARCore (o Redmi Note 8 consta).
- **Impacto:** sem agachar/inclinar/andar de lado com posição real.
- **Dependências:** CT-02, CT-03, CT-05, CT-06.
- **Abordagem sugerida:** manter ARCore opt-in; sondar `TYPE_POSE_6DOF`;
  implementar `position_source=webcam` com ArUco no serviço único de webcam;
  adicionar flags de validade de posição por fonte. Ver §4.

#### CT-02 · P1 · Configuração do driver sem fonte única de verdade

- **Descrição:** defaults espalhados por `config_init`, fallbacks C,
  `Settings.kt` e `start.sh`. A `config.cfg` real tinha 7 chaves, o que
  desabilitava mãos/controles e reaplicava distorção (`k1=k2=0,12`), enquanto a
  documentação dizia o contrário.
- **Arquivos:** `phone_config.c`, `phone_hmd.c`, `phone_net.c`, `phone_stream.c`,
  `start.sh`, `Settings.kt`, `~/.config/monado-phone/config.cfg`.
- **Evidências:** `phone_hmd.c:299-308,420-431,478-484`; `phone_stream.c:134-140`;
  `phone_net.c:350-362`; `phone_config.c:66-89`; `start.sh:95-99`;
  `Settings.kt:21-22`; log do Monado com `hand_tracking.*` e `left/right` como
  `<none>`.
- **Impacto:** qualquer teste de ARCore/6DOF/mãos fica inválido; regressões
  silenciosas a cada edição de config.
- **Dependências:** nenhuma; deve ser o primeiro.
- **Abordagem sugerida:** schema único com defaults no código, validação e log
  da configuração efetiva, comando `./start.sh config` (doctor), remoção de
  defaults duplicados e alinhamento app/start.sh/docs.

#### CT-03 · P1 · Receptor de pose aceita datagramas inválidos

- **Status:** aprovado (`PROJECT_STATE.md`; patch `0011`).
- **Descrição:** `net_pose_thread` lê até 40 bytes em `buf[40]`, ignora `n`,
  não valida finitude, aceita qualquer origem e só descarta
  `tracking_state != 0`. Um datagrama curto lê bytes não inicializados da pilha
  e pode virar pose da cabeça.
- **Arquivos:** `third_party/monado-phone/src/xrt/drivers/phone/phone_net.c`.
- **Evidências:** `phone_net.c:632-663`.
- **Impacto:** pose corrompida e spoofing trivial na LAN.
- **Dependências:** CT-02.
- **Abordagem sugerida:** exigir `n == 40`, validar quaternion finito e
  normalizável, opcionalmente validar origem, adicionar sequência/reordenação e
  testes com pacotes malformados.

#### CT-04 · P1 · Dois pipelines de mãos divergentes

- **Descrição:** o app roda MediaPipe localmente e converte com
  `focalLength = handWidth`, palma fixa de 0,09 m, sem `HandSlotTracker`, One
  Euro, tilt ou calibração. O PC usa `0,693 × largura` (câmera 20), slots, One
  Euro, tilt e palma calibrada. Instalações novas do APK passaram a usar
  `handTrackingOnPc=true` por padrão em 2026-12-26 (patch 0015), mas ainda é
  preciso escolher a câmera das mãos (`handCameraId` vazio) e o modo celular
  continua disponível/experimental.
- **Arquivos:** `MonadoDriver.kt` (`processHandsResult`), `HandTracker.kt`,
  `Camera2HandSource.kt`, `camtrackvr/hands/`.
- **Evidências:** `MonadoDriver.kt:617-661`; `hands-phone.md` (consolidado em
  [REFERENCE.md](REFERENCE.md#d-mãos-no-celular)); `estimator.py:27-43,163-181`.
- **Impacto:** profundidade ~44% maior, tremor e trocas de lado no modo padrão;
  comparações entre modos injustas.
- **Dependências:** CT-02; decisão de produto entre “tudo no celular”, “relay
  no PC” e “manter PC”.
- **Abordagem sugerida:** A/B controlado; portar slots/One Euro/conversão (ou
  relay) com testes espelhados; só remover o PC depois de validar.
- **Decisão (2026-12-24):** o PC é o caminho principal e o modo no celular fica
  experimental. A divergência continua descrita, mas sem prioridade de paridade
  enquanto a migração estiver suspensa (ver §6 e [REFERENCE.md §B.9](REFERENCE.md#b9-mãos-teto-no-celular-e-benchmark-no-pc-2026-12-2324)).

### P2 — Médio

#### CT-05 · P2 · Sem timeout/invalidação de pose e mãos

- **Status:** aprovado (`PROJECT_STATE.md`; patch `0012`).
- **Componentes:** `phone_net.c`, `phone_hmd.c`, `phone_controller.c`,
  `MonadoDriver.kt`.
- **Evidências:** `phone_net.c:634-663` (pose antiga permanece);
  `phone_hmd.c:120-273` (`is_active` usa flags antigas);
  `phone_controller.c:48-52` (staleness só com braços);
  `MonadoDriver.kt:587-590` (nada é enviado quando o ARCore perde tracking).
- **Impacto:** cabeça e mãos congeladas e “válidas” após queda de Wi-Fi ou
  fechamento do app.
- **Dependências:** CT-03.
- **Abordagem sugerida:** timeout por fonte (ex.: 250 ms), relação inválida e
  `is_active=false`; usar `received_ns` de forma uniforme.

#### CT-06 · P2 · Ciclo de vida de câmera com corridas e sem arbitragem

- **Status:** implementado (patch `0013`), aguardando revisão independente (`PROJECT_STATE.md`).
- **Componentes:** `Camera2HandSource.kt`, `PhoneFrameSender.kt`,
  `MonadoDriver.kt`, `camtrackvr/core/camera.py`.
- **Evidências:** `Camera2HandSource.kt:182-200,272-283`;
  `PhoneFrameSender.kt:79-133,228-233`; `camera.py:81-107` (registro só por
  processo), `279-291,426-440` (`stop()` pode liberar a câmera enquanto a
  thread ainda lê).
- **Impacto:** risco de crash em rotação/restart; webcam compartilhada entre UI
  e serviço de braços falha em um dos lados.
- **Dependências:** CT-02.
- **Abordagem sugerida:** um `CameraArbiter` único com gerações, locks e
  try/catch nos callbacks; lock entre processos (`flock` no device ou arquivo
  de runtime); testes de rotação, background e restart.

#### CT-07 · P2 · Modo mãos no celular sem backpressure

- **Componentes:** `HandTracker.kt`, `Camera2HandSource.kt`, `Pose.kt`.
- **Evidências:** `HandTracker.kt:97-108` (copia o buffer inteiro e chama
  `detectAsync` sem controlar inferência em voo); `65-95` (só GPU, sem
  try/catch); `Pose.kt:311-340` (`glReadPixels` + cópia a 30 Hz).
- **Impacto:** latência crescente se a inferência (~115 ms) não acompanhar os
  30 fps; GC e banda; crash se o delegate GPU falhar.
- **Dependências:** CT-04.
- **Abordagem sugerida:** flag de inferência em andamento (processar só o mais
  recente), reutilizar buffers, fallback CPU, FBO menor; medir.

#### CT-08 · P2 · JPEG das mãos em um único datagrama UDP

- **Componentes:** `PhoneFrameSender.kt`, `camtrackvr/hands/receiver.py`.
- **Evidências:** `PhoneFrameSender.kt:98-111`; `receiver.py:111-145`
  (720p q50 ≈ 63,5 kB, perto do limite ~65 kB).
- **Impacto:** funciona em 864×480 q50; subir resolução/qualidade perde frames
  silenciosamente.
- **Dependências:** CT-04.
- **Abordagem sugerida:** fragmentação no app com reamontagem e timeout, ou
  fixar tamanhos validados com log do tamanho máximo.

#### CT-09 · P2 · Tempo não sincronizado e envio redundante

- **Componentes:** `Pose.kt`, `MonadoDriver.kt`, `phone_net.c`.
- **Evidências:** `phone_net.c:642,661`; `MonadoDriver.kt:578-601` (`delay(5ms)`
  reenvia a mesma pose); `PosePacket` usa `System.nanoTime()` do celular.
- **Impacto:** predição do Monado usa tempo de chegada com jitter; mãos e
  cabeça não alinhadas; desperdício de CPU/bateria a ~200 Hz.
- **Dependências:** CT-03.
- **Abordagem sugerida:** enviar só pose nova (sequência/timestamp), estimar
  offset de relógio por RTT (opcional), documentar os domínios de tempo.

#### CT-10 · P2 · Toggles de ARCore/6DOF incompletos

- **Componentes:** `SettingsScreen.kt`, `MonadoDriver.kt`, `MainActivity.kt`.
- **Evidências:** `MonadoDriver.kt:591-596` (zera a translação antes de subtrair
  o offset; após recenter pode enviar `-offset`); `155-167` e `1005-1018` (não
  recriam a fonte); `SettingsScreen.kt:111-112`; `MainActivity.kt:143-148`
  (ARCore sem try/catch).
- **Impacto:** desligar ARCore não volta aos sensores; “Translação 6DOF”
  desligada pode não zerar; exceções na ativação.
- **Dependências:** CT-06.
- **Abordagem sugerida:** separar seleção de fonte das preferências; recriar
  `poseSource` ao alternar; tratar exceções; indicar na UI quando reiniciar é
  necessário.

#### CT-11 · P2 · Protocolo de configuração sem autenticação e escrita não atômica

- **Componentes:** `phone_config.c`, `phone_net.c`, `start.sh`.
- **Evidências:** `phone_config.c:93-186` (`fopen(path,"w")` sem lock),
  `189-219`; `phone_net.c:194-217` (`SIGTERM`), `224-292` (aceita qualquer
  cliente); `start.sh:411-428,468-480`.
- **Impacto:** qualquer host da LAN pode desconectar/reconfigurar; queda na
  escrita perde a config; a primeira conexão derruba o serviço.
- **Dependências:** CT-02.
- **Abordagem sugerida:** escrita atômica (tmp+rename) com mutex, validação,
  vínculo ao IP do celular e tratamento do restart (relançar uma vez ou aplicar
  em runtime).

#### CT-12 · P2 · Documentação divergente do código e entre arquivos

- **Evidências (antes da consolidação):** README com estado de 30/11, mãos no PC
  como 3DOF, `ufw`, JDK 17, câmera 21; AGENT com câmera 20, firewalld, JDK 21;
  `deepseek-alt-rev/03` dizendo que ARCore não é suportado; CHANGELOG com 97
  testes; config real 2340×1080 e 18000 kbit/s.
- **Impacto:** usuário instala o app errado, usa a câmera errada ou segue
  firewall/JDK errados.
- **Dependências:** CT-02, CT-04, CT-10.
- **Abordagem sugerida:** uma fonte de verdade ([STATE.md](STATE.md)) e
  histórico em [REFERENCE.md](REFERENCE.md); corrigir ARCore.
- **Estado:** a consolidação documental de 2026-12-23 reduziu a divergência;
  o restante depende de CT-02/CT-04/CT-10.

#### CT-13 · P2 · Reprodutibilidade de build, dependências frágeis e ausência de CI

- **Evidências:** `apply_patch.sh:39-79`; `compile.sh:40-85`;
  `pyproject.toml:5-12`; `requirements.txt`; Gradle 9.7.1/AGP 9.4; ausência de
  `.github/`; nenhum teste Kotlin/C++ no fluxo normal (só `testImplementation`
  declarado).
- **Impacto:** setup depende de rede, do fork externo e do ambiente;
  regressões não são detectadas.
- **Dependências:** nenhuma.
- **Abordagem sugerida:** espelhar/vendorizar a base `b7c244e` com checksum,
  lockfile Gradle, declarar deps Python no `pyproject`, CI com pytest + build +
  testes de protocolo.

#### CT-14 · P2 · Duplicação de stacks legadas

- **Evidências:** README antigo ainda ensinava o app legado; `steamvr_driver/`
  com 4.235 linhas C++; `android_hmd/` com 3.141 linhas Kotlin.
- **Impacto:** confusão sobre qual app/driver é o atual; manutenção dobrada.
- **Dependências:** CT-12.
- **Abordagem sugerida:** marcar como legado no topo, mover para `legacy/` ou
  branch arquivada, remover do guia do usuário.

#### CT-15 · P2 · Acoplamento e testabilidade

- **Evidências:** `MonadoDriver.kt` com 1.022 linhas; `phone_net.c` 745;
  `start.sh` 1.060; `Settings` singleton global; globais `g_pose`, `g_hand`,
  `g_stream`.
- **Impacto:** difícil testar isoladamente; mudanças de ARCore/6DOF tocam
  muitas áreas.
- **Dependências:** CT-13.
- **Abordagem sugerida:** dividir `MonadoDriver` por domínio
  (pose/vídeo/mãos/rede), injetar Settings e estado do driver.

#### CT-16 · P2 · Intrínsecos da câmera de mãos não são transmitidos

- **Evidências:** `CameraCatalog` exibe focal/sensor/FOV
  (`Camera2HandSource.kt:93-127`) mas nada é enviado ao PC; `estimator.py` tem
  presets 0,454/0,693; `start.sh` agora passa o preset salvo por
  `./start.sh hand-camera [20|21]` como `--hand-camera`, mas o preset ainda é
  escolha manual e o app não transmite as intrínsecas reais.
- **Impacto:** profundidade errada se a câmera do app não corresponder ao
  preset do PC; sem calibração de ponto principal.
- **Dependências:** CT-04.
- **Abordagem sugerida:** enviar `CameraCharacteristics` (focal, sensor,
  orientação, crop) no handshake das mãos e calcular o focal em runtime.

#### CT-17 · P2 · Nenhuma validação de sessão longa/térmica

- **Evidências:** `hands-phone.md` (71,2 °C de CPU, 59,3 °C de GPU), relato de
  bateria a 48 °C.
- **Impacto:** estabilidade após 30 min desconhecida; throttling pode derrubar
  o fps.
- **Dependências:** CT-04, CT-07.
- **Abordagem sugerida:** sessão de 30–60 min com fps, temperatura, frames
  descartados, latência e RSS registrados.

#### CT-18 · P2 · Resolução efetiva do painel e escala de render não confirmadas

- **Evidências:** `deepseek-alt-rev/02` (o ADB não expõe o painel replacement);
  config real `screen_w=2340`, `screen_scale=0.90`; `AGENT.md` antigo dizia
  2260×1080; `phone_hmd.c:387-392` aplica a escala.
- **Impacto:** se o painel for ~1582×756, há ~1,8× mais pixels que o
  necessário, pressionando uma GPU já em 80–93%.
- **Dependências:** nenhuma para o teste visual.
- **Abordagem sugerida:** teste visual 1582×756 × 2340×1080 com texto fino;
  então fixar `screen_scale` e `stream_w/h`.

### P3 — Baixo

| ID | Problema | Evidência | Sugestão |
|---|---|---|---|
| CT-19 | Troca de transporte OSC sem lock; transporte antigo pode ser fechado durante envio | `osc_client.py:139-162,283-291` | Trocar sob lock e fechar no `stop()` |
| CT-20 | `TrackingPipeline`/`PhoneHandsPipeline` fecham o estimator após `join(timeout)` mesmo se a thread ainda roda | `tracking_pipeline.py:145-159`; `hands/pipeline.py:135-154` | Fechar só após término; timeout maior com aviso |
| CT-21 | Arquivo de trace das mãos nunca é fechado | `estimator.py:334-337,347-354` | Fechar em `close()` |
| CT-22 | `SurfaceTexture` do `LensRenderer` não é liberado na destruição da view | `LensRenderer.kt:180-183` | Chamar `release()` no `onDispose` |
| CT-23 | `start.sh`: risco de PID reuse, logs truncados sem rotação, sem lock entre instâncias | `start.sh:321-374` | Guardar start time em `/proc/<pid>`/pidfd; rotação |
| CT-24 | Metadados de empacotamento: `pyproject` sem deps, versão duplicada, docstrings Windows em projeto Linux | `pyproject.toml:5-12`; `config.py:3-5`; `paths.py:1-5` | Declarar deps; versão única; ajustar docs |
| CT-25 | Lógica morta/menor: `allowed=True` fixo; `_served_seq` compartilhado; custo do slot soma 0 sem histórico | `tracking_pipeline.py:371,395`; `camera.py:299-317`; `slots.py:96-107` | Limpar ou documentar |
| CT-26 | Higiene de repositório: commits não enviados, sem tags, modelos binários de 13 MB versionados | `git status`; `git tag`; `git ls-files models` | Push/tags quando aprovado; avaliar LFS |

## 3. CT-02 — Configuration Reliability

**Status: APROVADO no snapshot operacional (`PROJECT_STATE.md`).** O histórico
da revisão que antecedeu a aprovação está abaixo.

Segunda revisão independente (2026-12-23):

| Item | Estado |
|---|---|
| R-01 booleanos | **Corrigido e aprovado.** `config_get_bool()` normaliza `true/false/1/0`; todos os consumidores usam a função. |
| R-02 concorrência | **Parcialmente corrigido.** Mutex, `flock` e `pthread_once` corretos no read-modify-write existente; falta lock na primeira criação. |
| R-03 integridade de arquivo | **Corrigido e aprovado.** `getline`, CRLF, newline final, linhas longas, duplicatas e valores com `=`. Ressalvas P3: leitura truncada e erro de I/O. |
| R-04 testes | **Aprovado no essencial.** 113 testes Python, 21 C/Bash direcionados, 7 JUnit; falta automatizar Kotlin↔C e testar a primeira criação concorrente. |
| R-05 reprodutibilidade | **Corrigido e aprovado.** Patch staged, diffstat 521/170, aplica sobre os 9 patches; reconstrução de 10 patches idêntica byte a byte. |
| N-01 | **Bloqueador P2.** Corrida na primeira criação da configuração entre múltiplos escritores; perda reproduzida em **8/30** execuções só C e **3/20** mistas C+Bash. |

Outros problemas novos da revisão, todos P3: N-02 (`config_get` trunca > ~1 KB),
N-03 (erro de `getline` não checado antes do `rename`), N-04 (fd/arquivo
temporário em caminhos de erro), N-05 (`config_get_status` pode devolver `NULL`
em vez do default), N-06 (lock fd sem `O_CLOEXEC`; `pthread_once` não tenta de
novo após falha), N-07 (diagnóstico Bash diverge do C em chaves duplicadas e
formatos numéricos), N-08 (mudanças do CT-02 divididas entre staged, unstaged e
untracked).

**Correção mínima para aprovar:** adquirir mutex + `flock` **antes** de
`config_init()`/`write_default_file()` em `config_set()`; nunca criar o arquivo
a partir do caminho de leitura; adicionar teste multiprocesso partindo de
configuração inexistente.

**Estado do patch:** `orig_patch/monado-phone/0010-config-centralize-defaults-and-validation.patch`
está staged no repositório principal (`A`), mas o fork continua com 9 commits e
árvore suja de propósito. Não limpar o fork sem preservar o patch.

## 4. Dependências e ordem prática

```text
CT-02 (config confiável)
  ├─► CT-03 (validar pose) ─► CT-05 (timeout/invalidação) ─► CT-01 (6DOF com fonte de posição)
  ├─► CT-04 (decidir modo de mãos) ─► CT-07 (recursos) ─► CT-17 (sessão longa)
  └─► CT-06 (arbitragem de câmera) ─► CT-10 (toggles ARCore) ─► CT-01

CT-12 (docs) depende de CT-02/CT-04/CT-10.
CT-13 (CI/build) pode correr em paralelo.
CT-14 (legado) depende de CT-12.
CT-16 (intrínsecos) depende de CT-04.
CT-18 (painel) é independente e alimenta CT-17.
```

Ordem prática: **CT-02 → CT-03 → CT-05 → CT-06 → CT-04 → CT-10 → CT-01**.

## 5. 6DOF: opções e estado

> **Estado (2026-12-23):** o primeiro incremento foi implementado: receptor
> `CTVX` no driver (`position_source=webcam`, porta 5506, timeout de 250 ms) e
> envio da posição da cabeça pelo pipeline de pose corporal (`--hmd-position`
> ou `CAMTRACKVR_HMD_POSITION=1`). Falta validação física no headset e a
> remoção do ARCore por câmera.
>
> **ARCore (2026-12-26):** bloqueado por agora — a unidade de referência está
> sem a câmera principal; não há como desenvolver nem validar ARCore nesta
> unidade.

Nenhuma opção abaixo foi implementada além do caminho ARCore já existente no
app/driver, que não foi validado no aparelho de referência.

1. **ARCore (já existe, opt-in).** Usa a câmera traseira principal; na unidade
   de referência ela está quebrada. Pode conflitar com a câmera auxiliar das
   mãos. Testar só em aparelho com câmera traseira funcional.
2. **`TYPE_POSE_6DOF` do Android.** Sondar primeiro se o sensor está
   disponível; se estiver, é a fonte mais barata.
3. **Marcador ArUco + webcam (P1 proposto).** Marcador de 10 cm na frente do
   HMD, webcam fixa, `solvePnP`; orientação continua vindo do celular.
   Transporte proposto: pacote `CTVX` na UDP 5506, config
   `position_source=phone|webcam`, timeout de 250 ms para segurar e 750 ms para
   invalidar. Precisão esperada: ~1–2 cm a 2 m com filtro; 3–5 cm a 3 m.
4. **Pose corporal da webcam (P2, experimental).** Estima translação pela
   largura dos ombros/`solvePnP`; serve para lean/peek, não para andar pela
   sala. Profundidade ±5–15 cm a 2 m, com jitter e deriva.
5. **Fusão.** Orientação sempre do celular; posição da fonte escolhida; One
   Euro na posição; timeout e fallback documentados.

## 6. Mãos: decisão atual — manter no PC (2026-12-24)

O plano antigo de migração PC → celular está preservado em
[REFERENCE.md §D](REFERENCE.md#d-mãos-no-celular), mas foi **suspenso**. Motivo:
o MediaPipe no Redmi Note 8 fica em ~6–8 resultados/s (limite do grafo/aparelho;
GPU delegate confirmado, CPU/XNNPACK pior, clamp de resolução e modo `VIDEO` sem
ganho de FPS — ver [REFERENCE.md §B.9](REFERENCE.md#b9-mãos-teto-no-celular-e-benchmark-no-pc-2026-12-2324)).
Decisão: usar **mãos no PC** como caminho principal; o modo celular (APK de
teste com conversão otimizada) fica experimental.

- PC em CPU: ~12–18 fps, ~1 núcleo inteiro, ~255 MB.
- PC em GPU NVIDIA (`--delegate gpu` + variáveis Prime): ~30 fps, ~0,47 núcleo,
  ~31% da GTX 750 Ti, ~264 MB.
- Não remover o caminho PC. CT-04/CT-07 continuam registrados, mas a paridade
  com o celular não é prioridade enquanto essa decisão valer.

## 7. Outras funcionalidades planejadas

| Item | Estado | Notas |
|---|---|---|
| Body tracking + HMD juntos | Não validado | Falta medir CPU, FPS e alinhamento; cabeça 3DOF × corpo é o problema central |
| Cabeça 6DOF a partir do body tracking | Planejado | Mesma webcam; receptor `CTVX`; requer CT-01 |
| Interface do launcher | Planejado | Aba na UI Qt chamando `start.sh`, sem duplicar lógica |
| Build para Windows | Planejado | Não existe; scripts e Monado do fork são Linux |
| Otimização de vídeo | Planejado | RGBA→I420 na GPU (~0,25 núcleo), x264 `sliced-threads=false`, preset `superfast`+`main` |
| NVENC | Descartado nesta revisão | Exigiria CUDA toolkit; decisão: evitar pacote pesado |
| Sessão longa (≥ 30 min) | Pendente | Temperatura, latência, frames descartados e RSS |
| Curva de RSS do `monado-service` | Pendente | Sessão de > 1 h já mostrou ~118 MB estáveis; falta registrar a curva |

## 8. Recomendação técnica

1. Concluir a revisão independente do CT-06 (CT-02, CT-03 e CT-05 aprovados).
2. Decidir o escopo de CT-04/CT-07/CT-16 diante da decisão de manter mãos no PC
   (modo celular experimental).
3. 6DOF fora do ARCore (CT-01, CT-10): sondar `TYPE_POSE_6DOF`; validar a
   posição por webcam (`CTVX`/`position_source=webcam`); ARCore bloqueado
   enquanto a unidade de referência estiver sem câmera principal.
4. Validar sessão longa e desempenho (CT-17, CT-18).
5. Limpeza e sustentação (CT-12, CT-13, CT-14, CT-15).
