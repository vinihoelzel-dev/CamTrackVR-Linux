# Mãos no celular — P0 e próximos passos

> Registro operacional da migração do MediaPipe Hand do PC para o celular. Complementa a seção 1 do
> `future.md` (o plano); aqui ficam o estado medido, o roteiro do teste de 1 minuto, o que foi descoberto
> na infra e a ordem do que vem depois. Atualizado em 2026-12-16.

## 1. Objetivo

Tirar a inferência de mãos do PC. Hoje o serviço de mãos em Python custa **~0,9 núcleo do i5-3570**
(~22% de 4 núcleos), com CPU total em **~64%** na medição de referência; a meta é ficar em **~42%** sem
perder as correções que já existem no PC (troca de mão, suavização, calibração).

O celular já tem o caminho pronto; o que falta é **paridade de pós-processamento** e a decisão entre
fazer tudo no app ou manter um relay fino no PC.

## 2. O que já existe

### No celular (nosso APK)

- `HandTracker.kt`: MediaPipe Hand Landmarker com `Delegate.GPU` e `RunningMode.LIVE_STREAM`.
- `Camera2HandSource.kt`: câmera 20 (AUX), alvo **640×360**, gate de **30 fps** (33,3 ms), conversão
  YUV→RGBA por software e `detectAsync` a cada frame aceito.
- `MonadoDriver.startHandSources()`: três modos — PC (`PhoneFrameSender`), Camera2 no celular e ARCore.
  Com *Tracking de mãos no PC* **OFF** (padrão), roda `Camera2HandSource` e envia `HandsPacket` direto
  para a porta **5504**.
- `HandsPacket`: 9 B de cabeçalho + **252 B por mão** (513 B com duas mãos) → ~0,06–0,12 Mbit/s a 30 fps.
- Modelo `hand_landmarker.task` já no assets; o APK tem 87 MB (o modelo não aumenta nada).

### No PC (o que o celular ainda não reproduz)

| Peça | Arquivo | O que faz | Linhas |
|---|---|---|---|
| Slots | `camtrackvr/hands/slots.py` | escolhe Left/Right por continuidade do pulso (≤0,15 m, ≤0,8 s) + votos | 119 |
| One Euro | `camtrackvr/hands/smoothing.py` | suavização com os níveis do `./start.sh euro` | 90 |
| Calibração | `camtrackvr/hands/calibration.py` | comprimento da palma (0,05–0,14 m; padrão 0,09) | 73 |
| Conversão | `camtrackvr/hands/estimator.py` | focal = preset × largura (câmera 20 → 0,693), tilt pelos world landmarks, eixos (x, −y, −z) | 360 |

Números do bug que o `slots.py` corrige: **38% → 6%** de pacotes com rótulo trocado, **111 → 0** trocas
de lado, salto de **~40 cm** quando a mão troca de slot.

### Divergências já identificadas no app

- `MonadoDriver.processHandsResult()` usa **`focalLength = handWidth`** (640 em 640×360). O PC usa
  `0,693 × largura` (443,5 em 640). Como `z = f × palma / palma_px`, a mão sai **~44% mais longe** que
  no PC com o mesmo preset de câmera.
- Palma fixa em **0,09 m**, sem calibração.
- Sem compensação de inclinação (tilt).
- Sem `slots` e sem One Euro → a troca de lado do MediaPipe vai direto para o driver.
- Timestamp em ns (`timestampMs() * 1e6`), ok; eixos já conferem (x, −y, −z).

## 3. P0 — teste de 1 minuto (custo zero de código)

**Objetivo:** medir o caminho celular como ele está hoje (sem `slots`, sem One Euro) para ter números
de inferência, fps e temperatura no Adreno 610. O que interessa não é a estabilidade — é o custo.

**Pré-requisitos (todos já atendidos):**

- APK instalado e aberto (`org.tom.monadophone`, `firstInstallTime` 2026-12-15 23:20; sha256 do
  `bin/MonadoPhone-camtrackvr.apk` = `0174a400…0dde037`).
- Câmera 20 salva nas prefs; permissão de câmera concedida.
- *Tracking de mãos no PC* **OFF** (padrão deste patch; nada a mudar no app).
- Firewall com 5500/5501/5503/5504 abertos e o celular pareado.

**Roteiro:**

```bash
# 1. app aberto no celular, então:
./start.sh restart-monado        # ou: ./start.sh monado -d
# esperar no log: "o Monado encontrou o celular (Phone HMD)"
# e no logcat: "Camera2 hands: ..." (a fonte de mãos subiu)

# 2. amostragem (1 Hz pedido; na prática ~2,6 s com adb Wi-Fi)
bash /tmp/opencode/p0_phone_hands.sh 192.168.18.149:5555 /tmp/opencode/p0_run1.tsv
```

O script guarda um TSV (temperaturas + CPU do app) e o logcat filtrado. A linha
`frames=N size=640×360` do `Camera2HandSource` sai **a cada 5 s**, então o fps real é `Δframes / 5`.
Com cabo a amostragem fica perto de 1 Hz; por Wi-Fi o `adb shell` de cada amostra custa ~1,5 s.

**Baseline ocioso medido hoje (antes de qualquer sessão):**

| Zona | °C |
|---|---|
| `cpu-1-0-lowf` | 37,7 |
| `cpuss-0-usr` | 39,6 |
| `gpu-usr` | 36,7 |
| `camera-usr` | 34,7 |
| `display-usr` | 37,0 |
| `battery` | 29,5 |

**Limitações do teste (registrar junto com o resultado):**

- Só o `monado-service` (sem VRChat) mede **câmera + MediaPipe**, sem decode de vídeo e GL. É o custo
  isolado das mãos; a temperatura absoluta fica abaixo da sessão real.
- ADB por Wi-Fi divide o rádio com o stream de 18 Mbit/s; para medir, preferir o cabo.
- O cabo carrega a bateria — a `battery` sobe por causa da carga, não do MediaPipe.
- A zona `soc` reporta 89 fixo e `lmh-dcvs-00` é estágio de limite, não temperatura: ignorar as duas.

**Resultado (2026-12-16, 01:00–01:03):** rodou com a câmera 20 em 640×360, sem cliente OpenXR e sem
cabo (adb Wi-Fi). O loop de 60 amostras levou **159 s** (o adb Wi-Fi espaçou cada amostra para ~2,6 s).

| Métrica | Valor |
|---|---|
| Taxa para o MediaPipe | **8,73 fps** (34 janelas de 5 s, todas 8,7) |
| Inferência implícita | ~115 ms/frame |
| CPU do app | 136–166%, média **146%** |
| CPU (`cpu-1-0-lowf`) | 57,0 → **71,2 °C**, média 62,5 |
| GPU (`gpu-usr`) | 52,8 → 59,3 °C |
| Câmera (`camera-usr`) | 52,8 → 58,3 °C |
| Display (`display-usr`) | 50,9 → 55,8 °C |
| Bateria | 34,2 → 36,5 °C (sem carregar) |

Contra o caminho do PC: 12–15 fps, 0,9 núcleo **no PC** e pico de 54,5 °C no celular (medido na
instalação/dexopt; a sessão com o caminho PC não foi instrumentada). Ou seja, o custo
mudou de máquina e foi para o lado com menos folga térmica; o modo celular precisa de otimização
(480×270, limite de fps, conversão YUV mais barata) antes de justificar o porte. Repetir a frio, com as
mãos no quadro e com o VRChat aberto antes de decidir.

## 4. Infra — o que travou e como ficou

### Firewall (firewalld, não ufw)

O README documenta `ufw`, mas este PC usa **firewalld** com a zona `public` em `enp3s0`
(PC `192.168.18.3`, celular `192.168.18.149`).

Sintoma: `MonadoDriver: config connection ... EHOSTUNREACH` no celular. `EHOSTUNREACH` é rejeição de
firewall, não serviço fora do ar.

Armadilha: `firewall-cmd --reload` **não aplicou** as regras — elas ficavam no `--permanent` e o
runtime continuava vazio. Só `sudo systemctl restart firewalld` carregou. Estado final (7 regras
restritas à sub-rede, mais a 5555 do ADB):

```text
5500/udp  5501/tcp  5503/udp  5504/udp  5505/udp  5555/tcp  9004-9006/udp
```

Diagnóstico rápido de "é firewall ou serviço?" — `EHOSTUNREACH` = firewall; `ECONNREFUSED` = ninguém
escutando. Para testar de verdade, subir um `nc -l -p 5501` no PC e conectar do celular:

```bash
adb shell 'echo ola | toybox nc -w 3 192.168.18.3 5501'
```

### Monado só acha o celular no boot

`phone_prober` espera o beacon multicast na 5500 por ~20 s e, se não ouvir, sobe com **HMD simulado** —
e nesse modo **não abre** as portas 5500/5501, então o celular nunca conecta depois. Consequência
prática: o app precisa estar aberto **antes** de subir o `monado-service`; se subir antes, é
`./start.sh restart-monado`. (Melhoria possível: re-tentar a descoberta em vez de fixar o HMD simulado.)

### ADB Wi-Fi

- O pareamento do Android 17 usa porta efêmera (ex.: 40369) e `adb connect` nela dá `Connection
  refused` — normal.
- O que funcionou: `adb tcpip 5555` + regra 5555/tcp + `adb connect 192.168.18.149:5555`.
- `adb connect` é **PC → celular** (saída), então funcionar não prova que o inbound do PC está liberado.
- Para a medição, o cabo continua melhor.

## 5. Próximos passos

| # | Passo | Impacto | Esforço |
|---|---|---|---|
| P0 | Rodar os 60 s e registrar fps/temperatura | **feito: 8,73 fps, ~1,5 núcleo, CPU 71,2 °C** (§3) | 1 min |
| P0b | Repetir a frio, com as mãos no quadro e o VRChat aberto | fecha o número que decide o resto | 5 min |
| P0c | Testar 480×270 + limite de fps no modo celular | se não descer de ~55 °C, o porte perde o sentido | 0,5 dia |
| P1 | Decidir entre **otimizar o celular**, **manter o PC** (encode 30,3 ms) e **relay no PC** | define todo o resto | — |
| P2 | Portar `HandSlotTracker` (1.1, bloqueante) | sem ele voltam as trocas de lado e o pulo de 40 cm | 0,5 dia |
| P3 | Portar One Euro com os níveis do `start.sh euro` (1.2) | tira tremor sem lag perceptível | 0,5 dia |
| P4 | Igualar a conversão métrica (1.3): focal `0,693 × W`, tilt, palma calibrada | corrige os ~44% de erro de profundidade e a distância da mão | 0,5 dia |
| P5 | Ajustes no app via SharedPreferences (1.4): câmera, nível de suavização, `swap`, palma | tuning sem rebuild do APK | 0,5 dia |
| P6 | Robustez (1.5): processar só o frame mais recente, fallback CPU, câmera perdida | evita fila/latência e travas | 0,5 dia |
| P7 | Validação (1.6): `hello_xr`, VRChat/xrizer, sessão ≥ 30 min | critério de aceite | 1 dia |
| P8 | Remover o caminho PC (1.7) | ~1.500 linhas líquidas a menos, uma porta e um modelo de 7,5 MB a menos | 0,5 dia |

Itens de infraestrutura que valem junto (independentes da migração):

- Trocar o trecho de `ufw` do README por firewalld **e** ufw, com o aviso do `--reload` que não aplica.
- Avaliar um `./start.sh firewall` (ou checagem no `start.sh`) para não repetir esse diagnóstico.
- Fazer o driver re-tentar a descoberta do celular em vez de cair em HMD simulado.

## 6. Reversão

O P0 não muda código nem configuração do app: o toggle já está OFF por padrão e nada foi gravado nas
prefs além da câmera 20. Para desfazer, basta `./start.sh stop` (e, se quiser, parar o firewalld ou
remover as regras com `firewall-cmd --permanent --remove-rich-rule=...`).

Commits desta sessão (tudo o que não é `bin/` ou `third_party/`, que são ignorados):

```text
e596559 docs: future.md plan to move MediaPipe Hand to the phone
d2d3c55 tests: drop MediaPipe sample images from the fixtures
```
