# Revisão técnica — memória, FPS e 6DOF

> **Revisão:** 2026-12-04
> **Escopo:** diagnóstico do pipeline atual (phone + Monado + xrizer + VRChat) e propostas priorizadas.
> **Público:** usuário do projeto e qualquer pessoa que clone o repositório público.
> **Estado do código:** **nenhuma alteração de código foi aplicada nesta revisão**. Este pacote documenta o estado anterior, as hipóteses e as propostas. As mudanças efetivamente aplicadas depois devem ser registradas em `06-mudancas-no-codigo.md`.

## Resumo executivo

O projeto hoje entrega imagem estéreo no celular e tracking de mãos, mas convive com três problemas:

1. **Memória:** o `monado-service` cresce até ~3 GB em sessões longas. A causa mais provável é um `VkCommandBuffer` criado por frame e nunca liberado em `phone_stream.c`.
2. **FPS:** o VRChat fica em ~30 fps enquanto o celular exibe ~57 fps (o compositor repete frames). O cenário é GPU limitada (GTX 750 Ti) com CPU disputada por x264 e MediaPipe.
3. **6DOF:** o HMD é 3DOF. O caminho ARCore já existe no app e no driver, mas o Redmi Note 8 provavelmente não é certificado. A alternativa confiável é um marcador ArUco na frente do HMD + webcam do PC.

## Ordem de prioridade

| Prioridade | Assunto | Impacto na experiência | Arquivo |
|---|---|---|---|
| **P0** | Vazamento de memória do Monado | Sessões longas deixam de engasgar/travar; evita swap e queda de FPS | `01-memoria-monado.md` |
| **P0** | Alavancas de FPS sem código | Jogo mais fluido com mudança de 1 variável | `02-fps-e-desempenho.md` |
| **P0** | Teste do ARCore | Se funcionar, 6DOF real sem código novo | `03-6dof-arcore.md` |
| **P1** | Marcador ArUco + webcam | 6DOF confiável com o hardware atual | `04-6dof-marcador-aruco.md` |
| **P1** | Medição e validação | Evita “achismo”; permite comparar antes/depois | `07-medicao-e-validacao.md` |
| **P2** | Pose corporal da webcam | Efeito *lean/peek* sem marcador; não é 6DOF real | `05-6dof-pose-corporal.md` |
| **P0** | Registro de mudanças | Rastreabilidade para o repositório público | `06-mudancas-no-codigo.md` |

## Legenda

- **P0:** fazer primeiro; risco alto se ignorado ou ganho muito grande.
- **P1:** ganho relevante, esforço moderado.
- **P2:** experimental ou dependente de decisão de produto.

## Hardware de referência

- CPU: Intel Core i5-3570 (4 núcleos, 3,4 GHz)
- RAM: 12 GB
- GPU: NVIDIA GeForce GTX 750 Ti (2 GB), driver 580.196.07
- Celular: Redmi Note 8 com **tela paralela low cost**; painel nativo ~**1582×756**; o Android reporta 1080×2340 e o app usa 2260×1080 (área segura, sem o cutout de 80 px)
- Runtime: Monado (fork `monado-phone`) + xrizer + VRChat
- GStreamer 1.28.9; `opencv-contrib-python` 5.1.0; MediaPipe 0.10.35

## Configuração no momento da revisão

`~/.config/monado-phone/config.cfg`:

```ini
stream_w=1600
stream_h=768
screen_w=2260
screen_h=1080
codec=h264
bitrate_kbps=8000
keyint=30
```

## Resolução real do painel

Medição via ADB em 2026-12-04:

| Origem | Valor |
|---|---|
| Painel físico (tela paralela) | ~**1582 × 756** |
| Android (`wm size`) | 1080 × 2340 (retrato); 2340 × 1080 (paisagem) |
| Área do app em `reverseLandscape` | 2260 × 1080 (2340 − 80 px do cutout) |
| Taxa de atualização | 60 Hz |

O Android reporta 1080×2340, mas o painel replacement só mostra ~1582×756. O app envia `screen 2260 1080` ao PC, então a config atual renderiza/transmite **acima** da resolução nativa do painel. O alvo correto é ~1582×756 (mesma proporção 2,0926:1; é exatamente 0,7× a config atual). Detalhes em `02-fps-e-desempenho.md`.

## Como ler

1. Se o objetivo é **parar de vazar memória**, leia `01` e `06`.
2. Se o objetivo é **ganhar FPS agora**, leia `02` e `07`.
3. Se o objetivo é **6DOF**, leia `03` (teste rápido) e depois `04` ou `05`.
4. Se você for **alterar o código**, leia `06` antes e registre o “depois” lá.

## O que esta revisão não fez

- Não executou sessão ao vivo com celular + Monado + VRChat.
- Não mediu RSS real do `monado-service`.
- Não aplicou patch no driver.
- Não testou ARCore no aparelho.
- Não instalou CUDA/NVENC (decisão do usuário: evitar pacote pesado).

Todas as conclusões marcadas como “provável” ou “estimado” precisam da medição descrita em `07`.
