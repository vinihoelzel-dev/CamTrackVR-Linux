# AGENT.md — instruções para agentes de IA

Este repositório é o CamTrackVR-Linux. Antes de agir, leia o estado atual e as
regras abaixo. A documentação de engenharia fica em `docs/`.

## 1. Ordem de leitura

1. [docs/STATE.md](docs/STATE.md) — estado atual, tarefas em andamento e testes.
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — componentes, fluxos, protocolos.
3. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — ambiente, build, execução e diagnóstico.
4. [docs/ROADMAP.md](docs/ROADMAP.md) — tarefas CT-* e dependências.
5. [docs/REFERENCE.md](docs/REFERENCE.md) — medições, decisões históricas e incertezas.

Quando documentação e código divergirem, **o código é a fonte de verdade**.
Registre a divergência em vez de presumir que o documento está correto.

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
10. Não ocupe portas já usadas: 5500 (descoberta), 5501 (config), 5502 (vídeo),
    5503 (pose), 5504 (mãos), 5505 (JPEG das mãos), 5507 (braços); 5506 está
    reservada para a posição da cabeça proposta; 9000 (OSC), 9002 (controles),
    9003 (pose do driver), 9004 (relay de pose), 9005 (POV) e 9006 (estéreo).
11. Preserve filas limitadas e o descarte de frames antigos.
12. Execute build e testes após cada mudança.
13. Registre comandos, resultados e evidências em `docs/` (não neste arquivo).
14. Quando depender de hardware físico, crie testes simulados para a lógica.

## 3. Regras de operação no workspace

- O fork `third_party/monado-phone` está **deliberadamente sujo** com trabalho
  local e os patches `0010`–`0013` estão no repositório principal (o `0014` é
  local/parcial). **Não limpe, não faça `git reset`, `git clean` nem
  `apply_patch.sh --reset`** sem preservar os patches. Veja
  [docs/STATE.md](docs/STATE.md) §12 e `PROJECT_STATE.md`.
- Preserve alterações locais preexistentes. Não faça commits, push ou operações
  destrutivas sem pedido explícito.
- Não altere código, dependências ou configurações operacionais quando a tarefa
  pede apenas documentação.
- Não comite `.venv`, APKs, `.so`, logs, dumps, `third_party/` ou `bin/`.
- Antes de mexer em configurações do SteamVR ou do registro, faça backup.
- Não crie `README.md` em subpastas; a documentação vai em `docs/`.

## 4. Mapa do repositório

| Caminho | Responsabilidade |
|---|---|
| `camtrackvr/app.py`, `camtrackvr/ui/` | Aplicação Qt, prévia, calibração, diagnóstico e configurações |
| `camtrackvr/core/` | Captura, MediaPipe Pose, filtros, coordenadas, trackers e pipeline corporal |
| `camtrackvr/hands/` | Mãos no PC: recepção JPEG, inferência, slots, One Euro, calibração |
| `camtrackvr/arms/` | Braços pela webcam (`CTVA` 5507) |
| `camtrackvr/osc/` | Protocolo OSC do VRChat |
| `camtrackvr/steamvr/` | Legado: CTHP, relay, simulador, monitor, bridge, vídeo |
| `android_hmd/` | Legado: app Kotlin do caminho SteamVR |
| `steamvr_driver/` | Legado: driver OpenVR em C++ |
| `orig_patch/monado-phone/` | Patches do fork (`format-patch`) + `SOURCE` (URL e base) |
| `third_party/` | Dependências clonadas (ignorado pelo git) |
| `bin/` | Artefatos compilados (ignorado pelo git) |
| `models/` | Modelos MediaPipe versionados |
| `tools/` | Verificação, medição, diagnóstico e utilitários |
| `tests/` | pytest (Python e testes C/Bash direcionados) |
| `docs/` | Documentação de engenharia consolidada |
| `start.sh` | Painel operacional (menu e comandos) |
| `apply_patch.sh`, `compile.sh`, `test.sh`, `install*.sh`, `run.sh` | Preparo, build, testes e execução |

## 5. Fluxo de trabalho recomendado

1. Leia `docs/STATE.md` e a tarefa em `docs/ROADMAP.md`.
2. Inspecione o código real antes de propor mudanças.
3. Faça a menor mudança consistente com o estilo existente.
4. Rode build e testes relevantes (`./test.sh`, testes direcionados,
   `verify_geometry.py`, `ui_smoke.py`).
5. Atualize `docs/STATE.md`/`docs/ROADMAP.md` se o estado mudar.
6. Relate o que foi feito, evidências e o que continua não verificado.

## 6. O que não fazer

- Não usar ALVR sem alteração formal de escopo.
- Não declarar 6DOF: a pose atual é 3DOF, exceto o caminho ARCore opt-in.
- Não declarar hand tracking sem landmarks reais e publicação no runtime.
- Não declarar a captura direct mode funcional só porque há `RTP frame #` no log.
- Não tratar `tools/stream_steamvr_x11.py` como captura do compositor.
- Não remover o OSC do VRChat para “simplificar”.
- Não substituir o pipeline corporal existente por um segundo pipeline.
- Não aumentar filas sem limite.
- Não declarar o receptor RTP validado apenas porque a correção compilou.
- Não declarar uma tarefa concluída por ter sido validada apenas por simulação.

## 7. Formato de resposta ao usuário

Ao concluir uma tarefa, informe:

1. Arquivos criados ou modificados.
2. O que foi executado (build, testes, medições).
3. Evidências (logs, saídas, capturas).
4. O que continua não verificado.
5. Riscos ou bloqueios encontrados.
6. Próxima tarefa concreta.

Nunca apresente como concluído algo que apenas compilou.
