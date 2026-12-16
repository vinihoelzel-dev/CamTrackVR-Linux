# Próximos passos — CamTrackVR

> Atualizado em 2026-12-16. O plano de 2026-12-05 (vazamento do Monado, perf, deblock, braços pela
> webcam) já foi executado. O foco agora é **levar o MediaPipe Hand do PC para o celular** (seção 1),
> que devolve ~0,9 núcleo do i5-3570. As seções 2–5 e as pendências continuam na ordem indicada.

## Onde estamos (estado medido)

- Stream atual: 1600×768 a 8000 kbps, 60 Hz, comp 110 / `screen_scale` 1.0. Uso no VRChat (README):
  CPU total ~64% (mãos ~0,9 núcleo a ~15 fps; `monado-service` ~0,7 núcleo), GPU ~80% (p95 93%, o
  recurso mais apertado), rede PC→celular ~8,5 Mbit/s, vídeo decodificado no celular ~57 fps.
- Vazamento de `VkCommandBuffer` corrigido (patch 0006); `monado-service` estável em ~118 MB após >1 h.
- **Mãos no PC:** celular → JPEG UDP 5505 (encode por software no celular: **30,3 ms/frame** a 864×480;
  18–25 kB/frame, 2,2–3,0 Mbit/s a 12–15 fps) → `camtrackvr/hands/` (decode 1,9 ms + MediaPipe 44–60 ms/
  frame, slots, One Euro, calibração) → `HandPacket` UDP 5504 → Monado/xrizer.
- **Mãos no celular (já existe no app):** `HandTracker.kt` (MediaPipe, delegate GPU, `LIVE_STREAM`) +
  `Camera2HandSource.kt` → `HandsPacket` direto na 5504. `hand_landmarker.task` já está no assets e o
  toggle *Tracking de mãos no PC* já alterna os modos. Falta a paridade com o pós-processamento do PC.
- Braços pela webcam (patch 0009) em modo experimental. Body tracking por OSC existe; falta validar
  junto com o HMD.

**Regra:** a CPU/GPU não tem folga. Qualquer recurso novo (body tracking, pose) precisa da economia
da seção 1 ou de outra equivalente.

---

## 1. Mãos: MediaPipe Hand do PC para o celular (prioridade; libera ~0,9 núcleo)

**Por que:** o PC hoje gasta ~0,9 núcleo só com o serviço de mãos (inferência de 44–60 ms/frame + decode
JPEG + Python). O celular já tem o caminho de inferência pronto; falta levá-lo ao nível do PC.

**Ganho esperado:**

- **CPU do PC:** ~0,85–0,9 núcleo liberado (total de ~64% para ~42% na medição de referência); com relay
  no PC, sobra só ~0,02–0,05 núcleo; tudo no celular, zero processo de mãos no PC.
- **Rede celular→PC:** 2,2–3,0 Mbit/s → 0,06–0,12 Mbit/s (261 B/mão; 513 B com duas mãos, 15–30 fps).
- **Latência:** somem encode JPEG (30,3 ms) + decode no PC (1,9 ms); a inferência de 44–60 ms no i5 vira
  GPU no Adreno 610 (a medir). Ganho provável de 30–60 ms.
- **Celular:** sai o encode JPEG de software (30,3 ms/frame) e entra a inferência na GPU. O saldo térmico
  é incerto (o aparelho já bate 40→48 °C com câmera + decode 60 fps); medir em sessão de 30 min.

**O que só existe no PC e precisa ser levado (ou mantido num relay):**

- [ ] 1.1 **`HandSlotTracker` (bloqueante).** `camtrackvr/hands/slots.py` (119 linhas): escolhe o slot
      Left/Right pela continuidade do pulso (≤0,15 m, ≤0,8 s) + votos de rótulo (`HandSlotTracker`).
      Sem ele voltam as trocas de rótulo do MediaPipe (medido: 38% dos pacotes mudavam de flag; com o
      tracker, 6%; trocas de lado de 111 para 0) e a mão pula ~40 cm / as duas se sobrepõem no xrizer.
      Portar para Kotlin com testes JUnit espelhando `tests/test_hands_slots.py` (9 testes).
- [ ] 1.2 **One Euro.** `camtrackvr/hands/smoothing.py` (90 linhas) com os mesmos parâmetros dos níveis do
      `start.sh euro` (`muito-suave` 0.5/6 — padrão; `suave` 0.65/7; `padrao` 0.8/8; `sensivel` 1.2/12;
      `smooth_depth_scale` 0.6). Portar para Kotlin ou aplicar no relay; testes espelhando
      `tests/test_hands_smoothing.py` (6 testes).
- [ ] 1.3 **Conversão métrica e eixos.** Igualar `convert_landmarks` do PC: focal = preset da câmera ×
      largura (câmera 20 → 0.693; 21 → 0.454), `tilt_compensation` pelos world landmarks, `palm_length_m`
      calibrada (0,05–0,14 m; padrão 0,09) e eixos (x, −y, −z). Hoje o `MonadoDriver.kt` usa focal fixa =
      864 (largura) e palma fixa de 0,09 m, sem compensar inclinação. Conferir o timestamp (ns) e as
      flags Left/Right.
- [ ] 1.4 **Câmera e ajustes no app.** Padrões: câmera **20** em 864×480 (a 20 tem imagem limpa; a 21 é
      ultra-wide com a lente interna suja), `useArCore=false`, `swap_handedness=false`. Alternativa
      640×360 se esquentar (~23% menos CPU no celular, ~35% mais erro com a mão a mais de ~40 cm).
      Levar nível One Euro, câmera, `swap` e palma para SharedPreferences/tela de ajustes (sem rebuild de
      APK). `calibrate-palm` vira um modo no app (palma aberta a X m) ou um valor único configurado.
- [ ] 1.5 **Desempenho e robustez no app.** Manter `Delegate.GPU` + `LIVE_STREAM`; processar só o frame
      mais recente (nunca enfileirar); já existem o lock de `setup/close/processImage` contra use-after-free,
      `ensureStarted()` no `surfaceCreated` e `screenOrientation=landscape`; acrescentar tratamento de
      câmera perdida/negada e fallback para CPU se o delegate GPU falhar. Medir inferência (ms), fps e
      temperatura no Adreno 610.
- [ ] 1.6 **Validação em etapas.**
      (a) Só desligar o toggle *Tracking de mãos no PC* e rodar sessão curta: mede inferência, latência,
      fps e temperatura no celular; espera-se que a troca de mão volte (sem 1.1).
      (b) Com 1.1–1.4: `hello_xr` + VRChat/xrizer — sem troca de mão, sem pulo, perda e recuperação,
      mão única e duas mãos; conferir `Hand-Tracking Left/Right` no `hello_xr`.
      (c) Sessão ≥ 30 min registrando temperatura/fps do celular (ver *Qualidade e manutenção*).
      (d) Braços pela webcam (5507) e body tracking continuam funcionando junto.
- [ ] 1.7 **Remover o caminho PC (só depois de validado; manter o toggle como fallback até lá).** Apagar
      `camtrackvr/hands/` (1.540 linhas + 8 arquivos de teste/467 linhas), `ui/hands_preview.py` e
      `ui/phone_preview.py` (371 linhas), o despacho `--phone-hands` no `main.py`, a gestão de mãos no
      `start.sh` (~100 linhas), `models/hand_landmarker.task` do PC (7,5 MB) e a regra da porta 5505 no
      firewall. No app, apagar `PhoneFrameSender.kt` (286 linhas), o modo PC e os campos
      `handFrameFps`/`handJpegQuality`/`handFramePort`. `mediapipe` e OpenCV **continuam** no
      `requirements.txt` por causa do pose (body tracking e `--pose-arms`).

**Duas formas de fazer:**

| Caminho | O que muda | Esforço | Resultado |
|---|---|---|---|
| **A. Tudo no celular (alvo)** | portar slots + One Euro + conversão (~300 linhas Kotlin + testes JUnit) e apagar o serviço do PC | 1–3 dias + validação | zero processo de mãos no PC; ~1.500 linhas líquidas a menos; ajustes exigem rebuild do APK (ou SharedPreferences) |
| **B. Relay no PC (passo intermediário)** | celular manda landmarks; relay Python (~100–150 linhas) aplica slots, One Euro e calibração → 5504 | 0,5–1 dia | mesmos ~0,85 núcleo livres; mantém um processo leve no PC e o tuning em Python |

Recomendação: fazer 1.6(a) já (custo zero), decidir entre B e A com os números de CPU/temperatura, e
terminar em A.

**Feito quando:** o PC não roda mais o MediaPipe Hand (ou só o relay, ≤0,05 núcleo); mãos estáveis em
jogo (sem troca de lado, pulo ou sumiço); rede celular→PC ≤ 0,12 Mbit/s; sessão ≥ 30 min com
temperatura registrada; caminho PC removido.

---

## 2. Outras otimizações de CPU (enquanto as mãos ainda rodarem no PC)

| # | Mudança | Ganho estimado | Esforço | Onde |
|---|---|---|---|---|
| 2.1 | Mãos com prioridade menor (`nice -n 10`) | não reduz uso, mas o VRChat ganha a vez | minúsculo | `start.sh` (`spawn hands`) |
| 2.2 | `--num-hands 1` se usar uma mão; o app já limita `hand_frame_fps` (padrão 20) | até ~0,3 núcleo | pequeno | `camtrackvr/hands/cli.py` / app |
| 2.3 | Conversão RGBA→I420 na **GPU** (compute shader ou blit para planos YUV) em vez de `videoconvert` | ~0,25 núcleo, GPU tem folga | médio | `phone_stream.c` + pipeline em `phone_net.c` |
| 2.4 | x264: testar `sliced-threads=false` + `threads=2` (menos trocas de contexto: ~50 mil/s hoje) | incerto, medir | pequeno | `phone_net.c` (novo patch) |
| 2.5 | Desligar `picom` durante o jogo | pouco de CPU e GPU | minúsculo | `start.sh` (opcional) |

Medir antes/depois de cada item com `tools/measure_bottleneck.py`. Não juntar tudo num teste só. A
inferência das mãos já roda em thread própria e descarta fila (`pipeline.py`), então isso não é mais
pendência.

## 3. Body tracking e full body (o decisivo depois das mãos)

### O que já existe
- Webcam do PC → MediaPipe Pose (`camtrackvr/core/pose_estimator.py`, modelo `lite` por padrão) →
  trackers OSC do VRChat (`camtrackvr/osc/vrchat_protocol.py`): `/tracking/trackers/1..8/position|rotation`
  (quadril, pés, peito, cotovelos). Funcionava no VRChat **desktop**; nunca foi validado junto com o HMD
  Monado. A mesma webcam atende os braços (`./start.sh arms`); rodar pelo `./start.sh headless` para não
  disputar a câmera com a interface.
- O código não envia pose de cabeça ("never invent a head pose").

### O problema central: cabeça 3DOF × corpo
Com o HMD só em 3DOF, a cabeça fica parada no espaço enquanto quadril/pés se movem. Isso tende a esticar
ou desalinhar o avatar. **Primeiro passo é verificar no jogo como o VRChat alinha os trackers OSC com
uma cabeça sem posição** (com e sem enviar `/tracking/trackers/head`).

### A ideia que junta tudo
A **mesma webcam** pode dar:
1. quadril/pés/peito → OSC para o VRChat (já existe), e
2. **posição da cabeça** → Monado, via o receptor UDP proposto em `deepseek-alt-rev/06` itens 4–5
   (`position_source=webcam`, porta 5506, pacote `CTVX`), mantendo a orientação do celular.

Assim corpo e cabeça ficam no **mesmo referencial** (a câmera), e o 6DOF aproximado sai "de graça" do
body tracking. Ver `deepseek-alt-rev/05-6dof-pose-corporal.md` (escala pela largura dos ombros) e `04`
(marcador ArUco, mais preciso, se a pose corporal não bastar).

### Etapas
- [x] 2.0 **Enquadramento da webcam (Logitech C270, FOV diagonal ~55°, estreito).** Resolvido em
      2026-12-05: webcam de lado + `--rotate 270` + 640×480 (corpo inteiro no quadro; quadril fora só 2%).
      Altura da webcam: ~1,0–1,2 m, levemente inclinada.
- [ ] 2.1 Rodar o body tracking atual **junto** com Monado + mãos + VRChat em VR; medir CPU e FPS.
- [ ] 2.2 Testar o alinhamento com a cabeça 3DOF (com/sem `head`) e documentar o comportamento.
- [ ] 2.3 Orçamento de CPU para a pose: modelo `lite`, 15–20 fps, resolução reduzida; confirmar o custo
      (referência: ~0,4–0,6 núcleo e ~292 MB com VRChat aberto).
- [ ] 2.4 Receptor de posição no driver (`position_source=webcam`) + envio da cabeça a partir da pose.
- [ ] 2.5 Calibração única "fique em pé em T" que alinha câmera, chão e altura.
- [ ] 2.6 Tratamento de perda (pessoa sai do quadro): segurar ~250 ms, depois parar de enviar.
- [ ] 2.7 Validar: sentar/levantar, agachar, andar de lado, girar 90°.

**Feito quando:** dá para andar, agachar e dançar no VRChat com quadril e pés seguindo, sem o avatar
esticar, e o jogo continua acima de 45 fps.

## 4. Mãos + Pose trabalhando juntos (ideia do usuário, 2026-12-05)

**Divisão de papéis (nenhum substitui o outro):**
- **MediaPipe Hands (câmera do celular):** mãos e pulsos, como hoje. Continua sendo a fonte principal
  sempre que a mão está no campo de visão do celular (mais precisa perto do rosto, e dá os dedos).
- **MediaPipe Pose (webcam):** pose geral do corpo (seção 3). **A vantagem:** o Pose estima onde o braço
  está mesmo **fora do campo de visão do celular** (braço abaixado, do lado, atrás). Nesses casos, a
  mão continua no lugar certo em vez de sumir ou teleportar.

**Por que funciona:** o Pose já vai rodar para o body tracking, então a posição dos braços sai sem um
segundo modelo (custo extra de CPU ~zero). Ele também quase nunca troca esquerda/direita, porque sabe
qual braço é qual.

**Limites conhecidos:**
- As duas câmeras olham de frente para o usuário, então as duas erram mais no eixo frente/trás. A
  fusão ganha em **cobertura**, não em profundidade.
- O "norte" (yaw) do giroscópio do celular deriva em relação à webcam. Quando a mão aparece nas duas
  câmeras, dá para medir a diferença e corrigir automaticamente.
- Os dedos vêm no referencial da cabeça e o pulso do Pose no da webcam. Juntar os dois precisa de um
  patch no driver.
- Braços cruzados na frente do corpo e usuário de lado para a webcam confundem o Pose.
- A CPU continua sendo o limite: só depois da seção 1 (e das mãos fora do PC).

**O que já existe e ajuda:**
- O driver já aceita posições sem a rotação da cabeça: `flags` bit 2, "external", em `phone_controller.c`
  e `phone_hmd.c`.
- O Monado tem `XR_HTCX_vive_tracker_interaction`, e o binário do xrizer v0.6 menciona trackers Vive.
  Trackers do corpo via xrizer (em vez de OSC) são plausíveis, mas **não validados**.

**Fases (cada uma é um módulo separado: porta UDP própria, liga/desliga por config, mãos e body não
dependem um do outro):**
- [x] **A. Validar sem mexer em nada:** gravar ao mesmo tempo o pulso do Pose e o das mãos, e comparar
      offline tremor, cobertura e diferença entre as duas fontes. Ferramentas: `tools/record_pose.py`,
      `tools/analyze_pose_hands.py` e `--trace-slots` nas mãos (se a seção 1 for concluída, o trace vem
      do app/relay).
      **Resultado (2026-12-05):** o celular perdeu cada mão em 56–66% do tempo e o Pose cobriu ~95%
      disso; os dois juntos perderam a mão só ~3% do tempo. Tremor: Pose 0,7 cm, celular 0,7–0,8 cm.
      Discordâncias de esquerda/direita (7,5%) só com as mãos a menos de ~5 cm uma da outra, não são
      trocas reais — a fase B perdeu prioridade. **A ideia se confirmou.**
- [ ] **B. Pose decide esquerda/direita** no `HandSlotTracker` (hoje Python no PC; vira Kotlin se a
      seção 1 for feita; opcional). Ataca o bug de troca de mão.
- [x] **C. Patch 0009 no driver:** porta nova para os pulsos do Pose. Mão fora da câmera do celular
      fica onde o Pose diz, em vez de sumir (`phone_arms.c`, `camtrackvr/arms/`, `./start.sh arms`).
      Orientação no fallback pela direção do antebraço (cotovelo → pulso); alinhamento automático e
      transição suave já entraram.
      **Falta validar em jogo:** sair e voltar da câmera do celular, braços abaixados/atrás, olhar o
      `phone-webcam gap` no log (meta: < ~8 cm) e se o VRChat aceita controle sem esqueleto de dedos.
      Pendências conhecidas: inclinação (pitch) da webcam não é compensada (manter a webcam nivelada);
      os dedos ficam "inativos" no fallback (o xrizer usa o esqueleto padrão).
- [x] **C2. Cotovelo (pedido do usuário, 2026-12-05):** escala pela altura (`arms altura`, `BodyScale`)
      para o braço do Pose não ficar curto. **Confirmar em jogo.** Trackers de cotovelo de verdade vão
      junto com o full body (seção 3): o serviço `arms` vira o "serviço da webcam" e manda, além dos
      pulsos ao Monado, quadril/pés/peito/cotovelos ao VRChat por OSC (código em
      `tracker_generator.py`), uma webcam só e um processo só.
- [ ] **D. Fusão:** a transição suave e a correção de yaw já existem (fase C). Falta: misturar as
      fontes quando as duas veem a mão (hoje o celular sempre vence), compensar o pitch da webcam e usar
      o Pose para rejeitar detecções do celular claramente erradas.
- [ ] **E. (experimento)** Trackers do corpo via xrizer em vez de OSC.

**Feito quando:** dá para baixar o braço, levar a mão atrás das costas e voltar sem a mão sumir ou
pular, sem regressão na precisão perto do rosto e sem trocar esquerda/direita.

## 5. Interface do launcher

Hoje tudo passa pelo menu de terminal do `start.sh` (perf, euro, start/stop, status, logs). A interface
Qt (`camtrackvr/ui/`, ~4 mil linhas) é só do body tracking.

Proposta: **uma aba "Launcher" na interface Qt existente**, chamando os comandos do `start.sh` (sem
duplicar lógica), em vez de um app novo.

- [ ] Iniciar/parar o stack (mãos + Monado + xrizer) com estado ao vivo (`./start.sh status`).
- [ ] Desempenho: compositor, `screen_scale`, Hz (30/45/60), bitrate, deblock, com aviso "reinicie o Monado".
- [ ] Mãos: nível One Euro, câmera 20/21, reiniciar só as mãos (depois da seção 1, esses ajustes vão
      para o app do celular).
- [ ] Botão "copiar opções de inicialização do Steam" (`./start.sh launch-options`).
- [ ] Indicadores: celular conectado, fps das mãos, CPU/GPU/RAM (reaproveitar `measure_bottleneck.py`).
- [ ] Logs do Monado/mãos numa aba.

**Feito quando:** dá para jogar uma sessão inteira sem abrir o terminal.

---

## Higiene e medições pendentes

- [ ] **Curva de memória:** 10–15 min amostrando `VmRSS` do `monado-service` a cada 10 s e registrar em
      `deepseek-alt-rev/06-mudancas-no-codigo.md` §10 (hoje marcado como pendente; a sessão de >1 h já
      mostrou ~118 MB estáveis).
- [ ] **Comparar 45 Hz × 60 Hz** com `tools/measure_bottleneck.py` (FPS do jogo, CPU, temperatura).
      Decidir o padrão do `start.sh perf hz`.
- [ ] **Bitrate:** testar 14 / 18 / 22 Mbit/s olhando texto fino e movimento rápido; anotar se o celular
      perde quadros (principalmente no Wi-Fi).
- [ ] Atualizar os padrões do `start.sh perf` com o que for medido (hoje: comp 90, scale 0.90, 60 Hz,
      18000, `0,0`; o usuário está usando comp 110 / scale 1.0).

---

## Outras ideias (quando sobrar tempo)

### Mãos
- **Predição entre quadros:** extrapolar a pose a 60 Hz com a velocidade filtrada (o tracking roda a ~15 fps).
- **Perda de tracking:** segurar a última pose por pouco tempo e fazer fade, em vez de teleportar.

### 6DOF
- **Testar ARCore** (`deepseek-alt-rev/03`): o toggle já existe. Atenção: ARCore usa a câmera traseira
  principal e as mãos usam a auxiliar (ID 20/21); o Redmi talvez não abra as duas ao mesmo tempo.
  Conferir se o Redmi Note 8 está na lista oficial do ARCore antes de descartar.

### Vídeo
- Preset `superfast` + perfil `main` (CABAC): melhor imagem, mas ~1,5–2× mais CPU no x264. Só depois da
  seção 2.
- NVENC exigiria o CUDA toolkit (decisão anterior: evitar).

### Qualidade e manutenção
- Testes automatizados para o protocolo CTHP.
- `tests/test_osc.py::test_pipeline_sends_without_calibration_profile` é instável sob carga.
- Sessão longa (≥ 30 min) com temperatura do celular, latência e frames descartados registrados
  (vale também como critério da seção 1).
- Build para Windows (já prometido no README).

### Dicas de uso (para o README / guia do usuário)
- VRChat em mapas lotados: bloquear avatares "Very Poor", limitar avatares visíveis (10–15), limite de
  tamanho descompactado, culling por distância. Com 2 GB de VRAM, texturas transbordam para a RAM.
