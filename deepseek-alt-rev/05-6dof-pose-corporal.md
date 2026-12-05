# P2 — 6DOF aproximado com pose corporal da webcam

> **Prioridade:** P2 (experimental; não recomendado como caminho principal)
> **Impacto na experiência:** adiciona *lean/peek* (inclinar e espiar) sem marcador, mas com jitter, deriva e cobertura limitada. Não entrega a mesma sensação de um 6DOF real.
> **Status:** análise; **nada aplicado**.
> **Dependências:** pipeline corporal atual (`camtrackvr/core/tracking_pipeline.py`, MediaPipe Pose), webcam fixa.

## Resumo

É possível estimar uma posição aproximada da cabeça com a webcam, mas **não** é 6DOF de qualidade. O resultado realista é “3DOF + translação suave com deriva”, útil para inclinar o tronco e espiar, não para andar pela sala com precisão.

## Por que a pose corporal atual não basta

O pipeline atual já calcula landmarks de cabeça/tronco (`nose`, `head_mid`, `shoulder_mid`, `hip_mid`) em `camtrackvr/core/landmark_processor.py`, mas:

1. **Os world landmarks do MediaPipe são centrados no quadril.** Eles dão a geometria do corpo em metros, mas **não** a posição do corpo em relação à câmera. O pipeline ancora o root em uma altura de quadril fixa + offset do usuário (`coordinate_transform.py`), ou seja, o avatar fica no lugar; ele não segue a pessoa pela sala.
2. **O HMD cobre o rosto.** Landmarks faciais (nariz, olhos, orelhas) falham ou ficam instáveis. Sobram ombros e tronco.
3. **Profundidade monocromática é imprecisa.** A 2 m, com 640×360, a largura dos ombros ocupa ~80 px; um erro de 2 px vira ~5 cm de profundidade. Com 1280×720, melhora para ~2,5 cm, mas ainda há jitter.
4. **A rotação do corpo engana a escala.** Quando o usuário gira, a largura aparente dos ombros diminui, e a estimativa de profundidade erra junto.
5. **Latência.** Webcam 30 fps + inferência = 30–60 ms; a posição chega atrasada em relação à orientação da phone.

## Como estimar a translação (se for tentar)

### Opção A — Largura dos ombros + modelo pinhole

```python
# yolo: usar landmarks normalizados (0..1) e a largura da imagem
f_px = width * focal_scale          # focal_scale calibrado ou ~1.0
w_px = |shoulder_left.x - shoulder_right.x| * width
W_m  = 0.40                         # largura média dos ombros (m)

z = f_px * W_m / w_px               # profundidade (m)
x = (shoulder_mid.x * width  - width  / 2) * z / f_px
y = (shoulder_mid.y * height - height / 2) * z / f_px
```

- `focal_scale` precisa ser calibrado para a webcam.
- `W_m` varia entre pessoas; usar a altura/medidas do usuário ou calibrar uma vez.
- A posição da cabeça = posição do tronco + offset fixo (altura do HMD em relação aos ombros).

### Opção B — PnP com modelo corporal

- Definir um modelo 3D simples (ombros, quadril, cabeça) e rodar `solvePnP` com os landmarks 2D.
- Mais estável que a opção A, mas exige um modelo e calibração.
- Ainda sofre com o HMD cobrindo o rosto.

### Opção C — Usar o pipeline de mãos como referência de escala

- O pipeline de mãos já faz back-projection com `focal_scale` (`camtrackvr/hands/estimator.py`).
- Reaproveitar a mesma lógica para o tronco reduz trabalho, mas não resolve a oclusão do rosto.

## Integração com o Monado

O transporte é o mesmo do marcador (`04`):

- enviar `x, y, z` + confiança por UDP ao `monado-service`;
- driver usa orientação da phone + posição da webcam;
- filtro One Euro + predição;
- timeout e fallback.

A diferença é a **fonte da posição**: pose corporal em vez de `solvePnP` de marcador.

## Qualidade esperada

| Aspecto | Resultado provável |
|---|---|
| Profundidade | ±5–15 cm a 2 m; piora com roupa larga/rotação |
| Jitter | Visível sem filtro; aceitável com One Euro |
| Latência | 30–60 ms + filtro |
| Cobertura | Boa enquanto o usuário olha para a webcam |
| Oclusão | Mãos/braços na frente do tronco degradam |
| Deriva | Sim; precisa de recenter periódico |

## Quando usar

- Como **fallback** quando o marcador ArUco some.
- Como **experimento** para *lean/peek* sem hardware extra.
- **Não** usar como fonte principal de 6DOF para andar pela sala.

## Riscos

- Expectativa frustrada: o usuário pode achar que “6DOF” vai ser igual a um headset nativo.
- Movimento do avatar “flutuando” quando a estimativa de profundidade erra.
- Competição de CPU com o VRChat (MediaPipe Pose é mais pesado que a detecção de ArUco).

## Impacto na experiência do usuário

- **Ganho:** inclinar o tronco para frente/lados passa a ter efeito; ajuda em jogos sociais e em “espiar” atrás de objetos.
- **Perda:** jitter, deriva e movimentos fantasma podem incomodar mais do que o 3DOF estável.
- **Recomendação:** manter desligado por padrão e oferecer como opção experimental, com aviso claro no README.
