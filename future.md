# Próximos passos — CamTrackVR

> Escrito em 2026-12-05, depois da sessão que corrigiu o vazamento de memória do Monado (patch 0006),
> deixou escala/Hz configuráveis (0007) e ligou o deblocking do stream (0008).
> Ordem sugerida: **0 → 1 → 2 → 2b → 3**; **amanhã (2026-12-06): interface (3) + full body tracking (2)**, ver abaixo (a fase 2b.A pode rodar junto com a 2.1). O resto é opcional ou depende de decisão.

## Onde paramos (estado medido, não suposição)

- Sessão real no VRChat com compositor 110%, `screen_scale` 1.0, 60 Hz, 18 Mbit/s, deblock `0,0`.
- **GPU sobrando:** 32% de uso a ~915 MHz (máx. 1372), 1,3 de 2 GB de VRAM.
- **CPU é o gargalo:** ~83% ocupada, load 7 em 4 núcleos. O CamTrackVR usa ~1,6 núcleo:
  - `monado-service` ~0,9 (x264 ~0,5; conversão RGBA→I420 na thread `xr_src` ~0,25)
  - mãos (Python/MediaPipe) ~0,7
- **Vazamento resolvido:** `monado-service` em ~118 MB (RAM + swap) depois de mais de 1 h, inclusive após um
  mapa com 41 pessoas. Antes chegava a ~3 GB.
- Mãos parecem mais estáveis em jogo (relato do usuário), provavelmente pela taxa de quadros mais regular
  e pelo fim do swap; nenhum código de mãos mudou.
- Mapas lotados estouram RAM/VRAM por causa dos avatares, não do CamTrackVR.

**Regra para tudo abaixo:** a CPU não tem folga. Qualquer recurso novo (principalmente body tracking)
precisa vir acompanhado de economia em outro lugar, ou o FPS do jogo cai.

---

## Amanhã (2026-12-06): interface + full body tracking

Já feito hoje (2026-12-05), base para amanhã: fase 2b.A validada, fase 2b.C (patch 0009, braços pela
webcam) em jogo, escala pela altura (C2), enquadramento da webcam (2.0), GameMode + earlyoom no `start.sh`.

- [ ] **Full body tracking (seção 2 + C2):** transformar o serviço `arms` no "serviço da webcam": um
      processo, uma webcam, mandando os pulsos ao Monado (como hoje) e quadril/pés/peito/cotovelos ao
      VRChat por OSC (`tracker_generator.py`), já com a escala pela altura. Começar pelos itens 2.1
      (rodar tudo junto e medir CPU/FPS) e 2.2 (alinhamento com a cabeça 3DOF).
- [ ] **Interface (seção 3):** aba "Launcher" na interface Qt chamando o `start.sh`, incluindo os
      controles novos (`arms on/off`, câmera, rotação, altura) e o full body.

## 0. Higiene (rápido, amanhã cedo)

- [ ] **Medição longa de memória:** 30–60 min de VRChat, amostrar `VmRSS` do `monado-service` a cada 10 s
      (comando em `deepseek-alt-rev/07-medicao-e-validacao.md`). Critério: curva estável perto de 100–200 MB.
      Registrar o resultado em `deepseek-alt-rev/06-mudancas-no-codigo.md` §10.
- [ ] **Comparar 45 Hz × 60 Hz** com `tools/measure_bottleneck.py` (FPS do jogo, CPU, temperatura).
      Decidir o padrão do `start.sh perf hz`.
- [ ] **Bitrate:** testar 14 / 18 / 22 Mbit/s olhando texto fino e movimento rápido; anotar se o celular
      perde quadros (principalmente no Wi-Fi).
- [ ] Atualizar os padrões do `start.sh perf` com o que for medido (hoje: comp 90, scale 0.90, 60 Hz,
      18000, `0,0`; o usuário está usando comp 110 / scale 1.0).
- [ ] Abrir PR de `monado-migration` → `main` quando a branch estiver estável.

## 1. Otimização de CPU (pré-requisito do body tracking)

Objetivo: liberar **pelo menos ~1 núcleo** antes de ligar o body tracking.

| # | Mudança | Ganho estimado | Esforço | Onde |
|---|---|---|---|---|
| 1.1 | Mãos com prioridade menor (`nice -n 10`) | não reduz uso, mas o VRChat ganha a vez | minúsculo | `start.sh` (`spawn hands`) |
| 1.2 | Mãos: limitar fps da inferência (ex.: 15) e/ou `--num-hands` | até ~0,3 núcleo | pequeno | `camtrackvr/hands/` |
| 1.3 | Conversão RGBA→I420 na **GPU** (compute shader ou blit para planos YUV) em vez de `videoconvert` | ~0,25 núcleo, GPU tem folga | médio | `phone_stream.c` + pipeline em `phone_net.c` |
| 1.4 | x264: testar `sliced-threads=false` + `threads=2` (menos trocas de contexto: ~50 mil/s hoje) | incerto, medir | pequeno | `phone_net.c` (novo patch) |
| 1.5 | Desligar `picom` durante o jogo | pouco de CPU e GPU | minúsculo | `start.sh` (opcional) |
| 1.6 | Inferência das mãos num thread separado do recebimento (não acumular fila) | latência menor | pequeno | `camtrackvr/hands/pipeline.py` |

Medir antes/depois de cada item com `tools/measure_bottleneck.py`. Não juntar tudo num teste só.

## 2. Body tracking (o decisivo)

### O que já existe
- Webcam do PC → MediaPipe Pose (`camtrackvr/core/pose_estimator.py`, modelo `lite` por padrão) →
  trackers OSC do VRChat (`camtrackvr/osc/vrchat_protocol.py`): `/tracking/trackers/1..8/position|rotation`
  (quadril, pés, peito, cotovelos). Funcionava no VRChat **desktop**; nunca foi validado junto com o HMD Monado.
- O código não envia pose de cabeça ("never invent a head pose").

### O problema central: cabeça 3DOF × corpo
Com o HMD só em 3DOF, a cabeça fica parada no espaço enquanto quadril/pés se movem. Isso tende a esticar ou
desalinhar o avatar. **Primeiro passo é verificar no jogo como o VRChat alinha os trackers OSC com uma
cabeça sem posição** (com e sem enviar `/tracking/trackers/head`).

### A ideia que junta tudo
A **mesma webcam** pode dar:
1. quadril/pés/peito → OSC para o VRChat (já existe), e
2. **posição da cabeça** → Monado, via o receptor UDP proposto em `deepseek-alt-rev/06` itens 4–5
   (`position_source=webcam`, porta 5506, pacote `CTVX`), mantendo a orientação do celular.

Assim corpo e cabeça ficam no **mesmo referencial** (a câmera), e o 6DOF aproximado sai "de graça" do
body tracking. Ver `deepseek-alt-rev/05-6dof-pose-corporal.md` (escala pela largura dos ombros) e `04`
(marcador ArUco, mais preciso, se a pose corporal não bastar).

### Etapas
- [x] 2.0 **Enquadramento da webcam (Logitech C270, FOV diagonal ~55°, estreito).** Primeira gravação
      (2026-12-05, 640x360, ~2,4 m): só cabeça e tronco; quadril fora do quadro em ~78% do tempo. O modo
      16:9 corta o sensor 4:3 em cima e embaixo. Opções, da mais simples: 640x480 (vê ~1,5 m de altura a
      2,4 m); webcam **de lado** (retrato), que vê ~2 m a 2,4 m, mas exige uma opção de rotação na
      interface de body tracking (o `record_pose.py` já tem `--rotate`); ou ~3,3 m de distância. Altura da
      webcam: na altura do peito/quadril (~1,0–1,2 m), levemente inclinada. Subir a câmera só desloca o
      quadro, não aumenta o campo.
      **Resolvido (2026-12-05):** webcam de lado + `--rotate 270` + 640x480 (sessão 2 da fase 2b.A: corpo
      inteiro no quadro, quadril fora só 2%).
- [ ] 2.1 Rodar o body tracking atual **junto** com Monado + mãos + VRChat em VR; medir CPU e FPS.
- [ ] 2.2 Testar o alinhamento com a cabeça 3DOF (com/sem `head`) e documentar o comportamento.
- [ ] 2.3 Orçamento de CPU para a pose: modelo `lite`, 15–20 fps, resolução reduzida; confirmar o custo.
- [ ] 2.4 Receptor de posição no driver (`position_source=webcam`) + envio da cabeça a partir da pose.
- [ ] 2.5 Calibração única "fique em pé em T" que alinha câmera, chão e altura.
- [ ] 2.6 Tratamento de perda (pessoa sai do quadro): segurar ~250 ms, depois parar de enviar.
- [ ] 2.7 Validar: sentar/levantar, agachar, andar de lado, girar 90°.

**Feito quando:** dá para andar, agachar e dançar no VRChat com quadril e pés seguindo, sem o avatar
esticar, e o jogo continua acima de 45 fps.

## 2b. Mãos + Pose trabalhando juntos (ideia do usuário, 2026-12-05)

**Divisão de papéis (nenhum substitui o outro):**
- **MediaPipe Hands (câmera do celular):** mãos e pulsos, como hoje. Continua sendo a fonte principal
  sempre que a mão está no campo de visão do celular (mais precisa perto do rosto, e dá os dedos).
- **MediaPipe Pose (webcam):** pose geral do corpo (seção 2). **A vantagem:** o Pose estima onde o braço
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
- A CPU continua sendo o limite: só depois da seção 1.

**O que já existe e ajuda:**
- O driver já aceita posições sem a rotação da cabeça: `flags` bit 2, "external", em `phone_controller.c`
  e `phone_hmd.c`.
- O Monado tem `XR_HTCX_vive_tracker_interaction`, e o binário do xrizer v0.6 menciona trackers Vive.
  Trackers do corpo via xrizer (em vez de OSC) são plausíveis, mas **não validados**.

**Fases (cada uma é um módulo separado: porta UDP própria, liga/desliga por config, mãos e body não
dependem um do outro):**
- [x] **A. Validar sem mexer em nada:** gravar ao mesmo tempo o pulso do Pose e o das mãos, e comparar
      offline tremor, cobertura e diferença entre as duas fontes. Decide se vale seguir.
      Ferramentas prontas (`tools/record_pose.py` e `tools/analyze_pose_hands.py`), ainda sem sessão real:
      ```bash
      rm -f /tmp/hands.jsonl
      CAMTRACKVR_HANDS_ARGS="--trace-slots /tmp/hands.jsonl" ./start.sh restart-hands
      .venv/bin/python tools/record_pose.py --camera 0 --width 640 --height 480 --seconds 600 --out /tmp/pose.jsonl
      # ... jogar ...
      .venv/bin/python tools/analyze_pose_hands.py /tmp/pose.jsonl /tmp/hands.jsonl
      ./start.sh restart-hands   # volta as mãos sem o trace
      ```
      O celular precisa estar **enviando imagens das mãos** durante a gravação (app conectado, Monado de pé;
      conferir `./start.sh status`, linha `mãos: ... fps`). Sem isso o trace não é criado.
      **Sessão 1 com as duas fontes (2026-12-05, 175 s, T-pose + movimentos de jogo, VRChat aberto):**
      o celular perdeu cada mão em ~74% do tempo e o Pose cobriu 58–72% dessas perdas; quando o celular
      via a mão, o Pose também via (só celular: ~0%). Tremor parecido (~0,8 cm nos dois). Esquerda/direita:
      96% de concordância (poucas trocas nesta sessão). Pose: 0,41 núcleo, 292 MB, mas só 11,9
      amostras/s com o VRChat aberto (limite 20). **Ressalva:** a webcam estava de lado sem `--rotate`
      (o Pose viu a pessoa deitada), então repetir com `--rotate 270`. A consistência de posição entre as
      fontes não dá para medir sem a orientação da cabeça (o trace do celular é relativo à cabeça).
      **Sessão 2 (webcam de lado, `--rotate 270`, 640x480, 106 s):** corpo inteiro no quadro (quadril fora
      só 2%; nariz a 0,21 e quadril a 0,57 da altura, então os pés ficam perto da borda de baixo; tornozelos
      e pés ainda não eram gravados). O celular perdeu cada mão em 56–66% do tempo e **o Pose cobriu ~95%
      disso**; os dois juntos perderam a mão só ~3% do tempo. Tremor: Pose 0,7 cm, celular 0,7–0,8 cm.
      Esquerda/direita: as discordâncias (7,5%) aconteceram com as mãos a menos de ~5 cm uma da outra
      (palmas), não são trocas reais, então a **fase B perde prioridade**. Correlação de velocidade ~0,6.
      Taxa do Pose ~11/s por causa do limitador da ferramenta (corrigido; deve chegar a 20/s, custando
      ~0,6 núcleo em vez de 0,38). **Conclusão: a ideia se confirmou; próximo passo é a fase C.**
      Roteiro da sessão: ~30 s com as mãos paradas na frente (tremor), braços abaixados, do lado e atrás
      das costas (cobertura), braços cruzados e palmas (esquerda/direita), e depois jogo normal.
      O relatório mostra: custo do Pose (CPU/RAM, que também vale para o item 2.1), quanto do tempo o
      celular perdeu cada mão e o Pose cobriu, tremor de cada fonte, discordâncias de esquerda/direita
      e a correlação/defasagem entre as duas (precisão da defasagem: ~±40 ms).
- [ ] **B. Pose decide esquerda/direita** no `HandSlotTracker` (Python, opcional). Ataca o bug de troca
      de mão.
- [x] **C. Patch 0009 no driver:** porta nova para os pulsos do Pose. Mão fora da câmera do celular
      fica onde o Pose diz, em vez de sumir. Feito em 2026-12-05 (`phone_arms.c`, `camtrackvr/arms/`,
      `./start.sh arms`). Orientação no fallback: pela direção do antebraço (cotovelo → pulso).
      Alinhamento automático e transição suave já entraram aqui (eram da fase D).
      **Falta validar em jogo:** sair e voltar da câmera do celular, braços abaixados/atrás, olhar
      o `phone-webcam gap` no log (meta: < ~8 cm) e se o VRChat aceita controle sem esqueleto de dedos.
      Pendências conhecidas: inclinação (pitch) da webcam não é compensada (manter a webcam nivelada);
      os dedos ficam "inativos" no fallback (o xrizer usa o esqueleto padrão).
- [x] **C2. Cotovelo (pedido do usuário, 2026-12-05):** na T-pose o avatar ficava com o cotovelo
      curvado. Causa: o MediaPipe encolhe o corpo (braço 44 cm em vez de ~57), então a mão do fallback
      ficava curta. Corrigido com a escala pela altura (`arms altura`, `BodyScale`); **confirmar em jogo**.
      - [ ] Trackers de cotovelo de verdade (vai junto com o full body de amanhã). Se ainda dobrar: conferir a altura configurada no VRChat (o avatar é escalado por ela) e, depois,
      **trackers de cotovelo de verdade** (posição real do cotovelo, que a webcam já vê). Pelo que se
      sabe do VRChat, cotovelo só é usado no modo full body (quadril + pés), então isso entra junto
      com o body tracking (seção 2). Caminho provável: o serviço `arms` vira o "serviço da webcam" e
      manda, além dos pulsos ao Monado, quadril/pés/peito/cotovelos ao VRChat por OSC (o código de
      trackers já existe em `tracker_generator.py`), com a cabeça para o alinhamento; uma webcam só, um
      processo só, sem conflito com a interface.
- [ ] **D. Fusão:** a transição suave e a correção de yaw já existem (fase C). Falta: misturar as
      fontes quando as duas veem a mão (hoje o celular sempre vence), compensar o pitch da webcam,
      e usar o Pose para rejeitar detecções do celular claramente erradas.
- [ ] **E. (experimento)** Trackers do corpo via xrizer em vez de OSC.

**Feito quando:** dá para baixar o braço, levar a mão atrás das costas e voltar sem a mão sumir ou
pular, sem regressão na precisão perto do rosto e sem trocar esquerda/direita.

## 3. Interface do launcher

Hoje tudo passa pelo menu de terminal do `start.sh` (perf, euro, start/stop, status, logs). A interface
Qt (`camtrackvr/ui/`, ~4 mil linhas) é só do body tracking.

Proposta: **uma aba "Launcher" na interface Qt existente**, chamando os comandos do `start.sh` (sem
duplicar lógica), em vez de um app novo.

- [ ] Iniciar/parar o stack (mãos + Monado + xrizer) com estado ao vivo (`./start.sh status`).
- [ ] Desempenho: compositor, `screen_scale`, Hz (30/45/60), bitrate, deblock, com aviso "reinicie o Monado".
- [ ] Mãos: nível One Euro, câmera 20/21, reiniciar só as mãos.
- [ ] Botão "copiar opções de inicialização do Steam" (`./start.sh launch-options`).
- [ ] Indicadores: celular conectado, fps das mãos, CPU/GPU/RAM (reaproveitar `measure_bottleneck.py`).
- [ ] Logs do Monado/mãos numa aba.

**Feito quando:** dá para jogar uma sessão inteira sem abrir o terminal.

---

## Outras ideias (quando sobrar tempo)

### Mãos
- **Predição entre quadros:** extrapolar a pose a 60 Hz com a velocidade filtrada (o tracking roda a ~15 fps).
- **Perda de tracking:** segurar a última pose por pouco tempo e fazer fade, em vez de teleportar.
- **Troca esquerda/direita:** usar posição na imagem + continuidade temporal; validar com `--trace-slots`.
- 640×360 na câmera 20: ~35% mais erro que 864×480 com a mão a mais de ~40 cm, mas ~23% menos CPU no
  celular. Útil se o celular esquentar.

### 6DOF
- **Testar ARCore** (`deepseek-alt-rev/03`): o toggle já existe. Atenção: ARCore usa a câmera traseira
  principal e as mãos usam a auxiliar (ID 20/21); o Redmi talvez não abra as duas ao mesmo tempo.
  Conferir se o Redmi Note 8 está na lista oficial do ARCore antes de descartar.

### Vídeo
- Preset `superfast` + perfil `main` (CABAC): melhor imagem, mas ~1,5–2× mais CPU no x264. Só depois da
  otimização da seção 1.
- NVENC exigiria o CUDA toolkit (decisão anterior: evitar).

### Qualidade e manutenção
- Testes automatizados para o protocolo CTHP e para o `HandSlotTracker`.
- `tests/test_osc.py::test_pipeline_sends_without_calibration_profile` é instável sob carga.
- Sessão longa (≥ 30 min) com temperatura do celular registrada.
- Build para Windows (já prometido no README).

### Dicas de uso (para o README / guia do usuário)
- VRChat em mapas lotados: bloquear avatares "Very Poor", limitar avatares visíveis (10–15), limite de
  tamanho descompactado, culling por distância. Com 2 GB de VRAM, texturas transbordam para a RAM.
