# P1 — 6DOF com marcador ArUco + webcam

> **Prioridade:** P1 (plano B confiável se o ARCore não funcionar)
> **Impacto na experiência:** posição métrica estável para agachar, inclinar e andar de lado, mantendo a orientação rápida da phone. É o caminho mais previsível com o hardware atual.
> **Status:** proposta de implementação; **nada aplicado**.
> **Dependências:** `opencv-contrib-python` (já instalado, com `cv2.aruco`), webcam fixa, marcador impresso.

## Ideia

Colocar um marcador ArUco rígido na **frente do HMD** (a face que olha para a sala) e usar a **webcam do PC** para estimar a posição 3D do marcador. A orientação continua vindo da phone (rápida e precisa); a webcam entra só com a translação.

```
phone (orientação 60 Hz) ─┐
                          ├─► fusão no driver ─► pose do HMD (6DOF)
webcam + ArUco (30 Hz) ───┘
```

## Por que marcador, e não pose corporal

- O marcador tem **tamanho físico conhecido** → profundidade métrica direta, sem depender da largura dos ombros.
- Não sofre com o HMD cobrindo o rosto.
- Custo de CPU baixo (detecção de 1 marcador é muito mais leve que MediaPipe Pose).
- Jitter baixo com filtro simples.

## Hardware

| Item | Recomendação |
|---|---|
| Marcador | ArUco `DICT_4X4_50`, 10 cm de lado, impresso em papel rígido/matte |
| Montagem | Colado no centro da frente do HMD, sem cobrir a câmera traseira da phone |
| Webcam | 640×480 ou 1280×720 a 30 fps, fixa, olhando para o usuário |
| Iluminação | Luz difusa; evitar contraluz e reflexo no papel |
| Distância | 1–3 m da webcam |

Para cobrir mais ângulos, usar um **cubo com 4 marcadores** (frente, esquerda, direita, cima) ou uma placa em “L”. O detector informa qual ID foi visto.

## Calibração da webcam (uma vez)

1. Imprimir um tabuleiro de xadrez (ex.: 9×6, quadrados de 25 mm).
2. Capturar 15–20 imagens em ângulos variados.
3. Rodar `cv2.calibrateCamera` e salvar:
   - matriz intrínseca `K`
   - coeficientes de distorção `D`
   - resolução usada
4. Guardar em `~/.config/camtrackvr/webcam_calib.json` (ou equivalente).
5. Se não quiser calibrar, usar uma aproximação por FOV, mas a precisão cai.

## Detecção e pose

```python
import cv2

dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
params = cv2.aruco.DetectorParameters()
detector = cv2.aruco.ArucoDetector(dictionary, params)

corners, ids, _ = detector.detectMarkers(frame)
if ids is not None:
    # 4 cantos do marcador, em pixels
    image_points = corners[0].reshape(4, 2)

    # objeto: quadrado de 10 cm centrado na origem, Z=0
    s = 0.05
    object_points = np.array([
        [-s,  s, 0], [ s,  s, 0],
        [ s, -s, 0], [-s, -s, 0],
    ], dtype=np.float32)

    ok, rvec, tvec = cv2.solvePnP(
        object_points, image_points, K, D,
        flags=cv2.SOLVEPNP_IPPE_SQUARE,
    )
```

- `tvec` é a posição do **centro do marcador** no frame da câmera (metros).
- `rvec` pode ser convertido em quaternion, mas **não deve substituir** a orientação da phone; use só para validar/fallback.

## Conversão de coordenadas

A câmera usa o frame óptico:

- `+X` direita
- `+Y` para baixo
- `+Z` para frente (para dentro da cena)

O OpenXR local usa:

- `+X` direita
- `+Y` para cima
- `−Z` para frente

Conversão:

```python
p_openxr = np.array([tvec[0], -tvec[1], -tvec[2]])
```

Depois:

1. Aplicar a transformação da webcam para o espaço de jogo (posição/orientação da webcam na sala), calibrada uma vez com um “set origin”.
2. Subtrair o offset do marcador para o **centro do HMD**:
   - o marcador fica na frente do HMD; o centro fica atrás dele ao longo do “para frente” do usuário;
   - em OpenXR, “para frente” é `−Z`, então o centro é `p_openxr + (0, 0, +offset)` (offset ≈ metade da profundidade do HMD + espessura do marcador).
3. Aplicar o recenter do usuário (mesmo botão/ação que a phone já usa).

> Os sinais exatos do offset precisam ser validados empiricamente com o HMD parado: mover o marcador 10 cm para a direita deve mover a posição 10 cm para a direita no jogo.

## Transporte para o Monado

Recomendação: **pacote novo**, sem mexer no pacote da phone.

```
magic   "CTVX" (4 bytes)
version 1      (1 byte)
flags          (1 byte)
seq            (2 bytes)
timestamp_ns   (8 bytes)
x, y, z        (3 × float32)
confidence     (float32)
```

- UDP para `127.0.0.1:5506` (ou outra porta livre).
- Enviado a 30 Hz pelo processo Python da webcam.
- O driver escuta, guarda a última posição e o timestamp.

### No driver

Adicionar uma config:

```ini
position_source=phone   # phone | webcam
```

Comportamento:

- `phone`: mantém o caminho atual (ARCore/sensores).
- `webcam`: ignora `tx/ty/tz` do pacote da phone e usa a posição mais recente da webcam.
- Orientação: **sempre** da phone.
- Timeout: se não chegar posição em 250 ms, manter a última por mais 500 ms e depois marcar `POSITION_VALID` como falso (ou congelar, dependendo do comportamento desejado no VRChat).

## Fusão e filtro

- A posição da webcam chega a 30 Hz, com latência de 30–60 ms (exposição + USB + detecção).
- Aplicar **One Euro** na posição (`min_cutoff≈0.5`, `beta≈0.01`) para reduzir jitter sem atrasar demais.
- Predição simples: `p_pred = p + v * dt`, com `v` suavizado; limitar a velocidade para evitar “teleporte”.
- A orientação **não** passa por esse filtro: continua direto da phone, a 60 Hz.

## Perda do marcador

- Usuário vira de costas → marcador some.
- Estratégias:
  1. Segurar a última posição por 0,5–1 s.
  2. Depois, manter a posição congelada (evita “voar”).
  3. Opcional: fallback para pose corporal (`05`) ou para ARCore (`03`), se disponível.
- Um cubo com marcadores laterais amplia a cobertura, mas não resolve 360°.

## Precisão esperada

- Marcador de 10 cm a 2 m, webcam 640×480: ~20–25 px de lado.
- Erro de canto ~0,2 px → erro de profundidade ~1–2 cm; com filtro, jitter sub-centimétrico.
- A 3 m, o erro sobe para ~3–5 cm.
- Giro do marcador em relação à câmera afeta a precisão; manter o marcador razoavelmente frontal.

## Etapas de implementação

1. **Calibrar** a webcam e salvar `K`/`D`.
2. **Módulo Python** `camtrackvr/pose/aruco_tracker.py`:
   - captura, detecção, `solvePnP`, conversão, filtro, envio UDP.
3. **CLI** `python main.py --hmd-marker` (ou similar) para rodar em paralelo ao stack.
4. **Driver**: receptor UDP + config `position_source` + timeout.
5. **Teste de bancada**: HMD parado, mover 10 cm em X/Y/Z e conferir no jogo.
6. **Teste de uso**: agachar, inclinar, andar; medir jitter e latência.
7. **Documentar** no README: impressão do marcador, calibração, limitações.

## Riscos

| Risco | Mitigação |
|---|---|
| Marcador coberto pela mão/controller | Segurar posição; reposicionar o marcador |
| Reflexo/brilho no papel | Papel matte, luz difusa |
| Motion blur | Exposição curta; webcam 30 fps |
| Auto-exposição “caçando” | Fixar exposição/ganho, se a webcam permitir |
| Montagem torta | Offset calibrado; validar com movimento conhecido |
| Usuário de costas | Aceitar limitação ou adicionar marcadores laterais |

## Impacto na experiência do usuário

- **Antes:** 3DOF; o usuário só gira a cabeça, mas não se desloca no mundo.
- **Depois:** agachar, inclinar o tronco e andar de lado funcionam; a sensação de presença sobe bastante.
- **Limitação:** cobertura frontal (~180°); ao virar de costas, a posição congela.
- **Custo:** impressão de um marcador + calibração de 5 min + um processo Python a mais.
