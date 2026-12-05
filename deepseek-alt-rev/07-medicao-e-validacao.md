# P1 — Medição e validação

> **Prioridade:** P1 (necessário para não otimizar no escuro)
> **Impacto na experiência:** evita mudanças “no achismo”; permite provar que o leak parou e que o FPS subiu, com números antes/depois.
> **Status:** plano; **nenhuma alteração aplicada**.
> **Ferramentas:** `tools/measure_bottleneck.py`, `nvidia-smi`, `pidstat`, `adb`, `/proc`.

## Objetivo

Responder, com números:

1. O `monado-service` cresce linearmente? A que taxa?
2. O gargalo é GPU, CPU ou os dois?
3. Qual alavanca de FPS dá o maior ganho com o menor custo?
4. O patch do leak estabiliza o RSS?
5. O 6DOF (ARCore ou marcador) funciona e com qual latência/jitter?

## 0. Confirmar a resolução real do painel

O Android reporta a resolução que o controlador envia, não necessariamente o painel nativo. Em telas replacement com scaler, o valor do sistema pode ser maior que o painel.

```bash
adb shell wm size
adb shell wm density
adb shell dumpsys display | grep -m4 -E "mBaseDisplayInfo|mOverrideDisplayInfo"
adb shell dumpsys SurfaceFlinger | grep -m4 -i "resolution="
adb shell getprop ro.device.display_resolution
```

Resultado no Redmi Note 8 desta revisão (2026-12-04):

| Origem | Valor |
|---|---|
| Painel físico (tela paralela) | ~1582 × 756 (informado pelo usuário) |
| `wm size` | 1080 × 2340 |
| `dumpsys display` | 1080 × 2340, 60 Hz, 440 dpi |
| Área do app (`reverseLandscape`) | 2260 × 1080 |
| `ro.device.display_resolution` | `6.3" IPS LCD 1080x2340` |

Conclusão: o sistema **não** expõe a resolução nativa do painel replacement. O alvo prático é 1582×756, que tem a mesma proporção da config atual (2,0926) e é 0,7× menor. Validar visualmente com um padrão de listras finas ou texto pequeno: se 1582×756 e 2260×1080 parecerem iguais, o painel está limitando; se 2260×1080 for visivelmente mais nítido, o painel é 1080×2340 e a informação de 1582×756 está incorreta.

## 1. Medir o vazamento

### Comando rápido (sem alterar código)

```bash
pid=$(pgrep -f monado-service | head -1)
while true; do
  ts=$(date +%H:%M:%S)
  rss=$(awk '/VmRSS/{print $2}' /proc/$pid/status 2>/dev/null)
  hwm=$(awk '/VmHWM/{print $2}' /proc/$pid/status 2>/dev/null)
  fds=$(ls /proc/$pid/fd 2>/dev/null | wc -l)
  echo "$ts rss_kb=$rss hwm_kb=$hwm fds=$fds"
  sleep 10
done
```

- Rodar 10–15 min com o stack ativo.
- **Antes:** `rss_kb` cresce ~linearmente.
- **Depois:** estável.
- Calcular a taxa: `(rss_fim - rss_inicio) / minutos`.

### Critério de aceite

- RSS no fim da sessão próximo do início (ex.: < 500 MB).
- Sem crescimento monotônico por mais de 15 min.
- Número de FDs estável.

## 2. Estender o `measure_bottleneck.py`

Hoje o script mede CPU total, CPU por processo, GPU, rede, threads do Monado, fps do celular e fps/inferência das mãos. Falta memória.

### Proposta

Adicionar:

```python
def proc_mem(pid: int) -> tuple[int, int, int] | None:
    """Retorna (VmRSS_kb, VmHWM_kb, n_fds)."""
    try:
        with open(f"/proc/{pid}/status") as f:
            rss = hwm = 0
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1])
                elif line.startswith("VmHWM:"):
                    hwm = int(line.split()[1])
        fds = len(os.listdir(f"/proc/{pid}/fd"))
        return rss, hwm, fds
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
```

E incluir no loop:

```python
for name, pat in PROCS.items():
    for pid in pids_for(pat):
        mem = proc_mem(pid)
        if mem:
            samples.setdefault(f"{name}_rss", []).append(mem[0] / 1024)
            samples.setdefault(f"{name}_fds", []).append(mem[2])
```

E imprimir no resumo:

```python
for n in PROCS:
    if found[n]:
        summarize(f"RSS {n}", samples.get(f"{n}_rss", []), "MB")
        summarize(f"FDs {n}", samples.get(f"{n}_fds", []), "")
```

### Saída esperada

```
RSS monado-service     mín 210  méd 240  máx 3100 MB
RSS VRChat             mín ...
FDs monado-service     mín 80   méd 82   máx 85
```

## 3. Medir GPU e CPU

```bash
# GPU: uso e memória por segundo
nvidia-smi dmon -s um -d 1

# CPU por thread do Monado
pidstat -t -p $(pgrep -f monado-service | head -1) 5

# CPU do VRChat
pidstat -p $(pgrep -f VRChat | head -1) 5

# Threads mais quentes do sistema
top -H -b -n 1 | head -30
```

Interpretação:

| Sinal | Conclusão |
|---|---|
| GPU ~95–100% e CPU < 80% | GPU-bound → reduzir resolução (`SCALE_PERCENTAGE`, `render_scale`) |
| GPU < 80% e CPU ~100% | CPU-bound → mãos, x264, VRChat settings |
| GPU ~100% e CPU ~100% | os dois → atacar resolução **e** mãos/x264 |
| GPU baixa, CPU baixa, fps baixo | pacing/driver/limite do jogo |

## 4. Medir o fps do jogo

O celular mostra o fps do **stream** (compositor repetindo frames), não o fps do VRChat. Para o fps real:

- `nvidia-smi dmon` mostra a utilização, não o fps.
- O VRChat pode exibir fps no HUD (configuração de debug) ou no log.
- O Monado pode logar frame timing com `XRT_LOG=debug` / `XRT_COMPOSITOR_LOG=debug`; verificar linhas de “frame” e “missed”.
- O `tools/measure_bottleneck.py` já lê `hands.log` e o logcat do celular; o fps do jogo precisa de uma fonte separada.

Sugestão prática: usar o **contador de fps do VRChat** (HUD) e anotar manualmente no início/fim de cada rodada, junto com o `nvidia-smi`.

## 5. Matriz de testes com o mínimo de reinícios

O HDD é lento; agrupar mudanças.

### Sessão A — baseline

- Config atual: `screen 2260×1080`, `stream 1600×768`, `SCALE_PERCENTAGE=140`, mãos ligadas.
- 5 min.
- Coletar: RSS, GPU, CPU, fps do VRChat, fps do celular, fps das mãos.

### Sessão B — P0 sem código

- `XRT_COMPOSITOR_SCALE_PERCENTAGE=100`
- `stream_w=1582`, `stream_h=756`
- Reiniciar Monado + VRChat **uma vez**.
- 5 min.
- Dentro da mesma sessão:
  - mãos ligadas 2 min;
  - mãos desligadas 2 min (o processo é independente; não reinicia Monado/VRChat).

### Sessão C — patch do leak + `screen_scale`

- Rebuild incremental de `phone_stream.c` + `phone_hmd.c`.
- Config: `screen_scale=0.7`, `stream_w=1582`, `stream_h=756`.
- `XRT_COMPOSITOR_SCALE_PERCENTAGE=100`.
- Reiniciar Monado + VRChat.
- 10–15 min para a curva de RSS **e** para o FPS com alvo/jogo em 1582×756.

### Sessão D — `render_scale` (se necessário)

- `render_scale=0.8` (depois 0.7).
- Rebuild + reinício.
- Comparar nitidez vs fps.

### Sessão E — 6DOF

- ARCore (sem reiniciar PC): 5 min.
- Se falhar: marcador ArUco (processo Python + driver): 10 min.

## 6. Critérios de aceite

| Item | Critério |
|---|---|
| Leak | RSS estável por 15 min; sem crescimento > 10% |
| FPS | ganho ≥ 20% em pelo menos uma alavanca, sem stutter perceptível |
| Qualidade | texto do VRChat legível; sem blur excessivo |
| 6DOF ARCore | `tx/ty/tz` variam e o jogo translada |
| 6DOF marcador | erro < 5 cm a 2 m; jitter < 1 cm após filtro |
| Estabilidade | sem crash/travamento em 15 min |

## 7. Cuidados com o HDD

- Evitar rebuild completo do Monado; usar `ninja` incremental.
- Não reiniciar o VRChat a cada variável; agrupar.
- Manter o modelo de mãos carregado entre rodadas (evita ~40 s de leitura).
- Se possível, medir com o jogo já aberto e apenas reiniciar o serviço quando a mudança exigir.

## 8. O que registrar

Para cada sessão, salvar em `deepseek-alt-rev/medicoes/AAAA-MM-DD-sessao-X.md` (ou anexar no `06`):

- config usada;
- duração;
- RSS início/fim;
- GPU média/p95;
- CPU média/p95;
- fps do VRChat;
- fps do celular;
- observações subjetivas (stutter, blur, latência).

## Impacto na experiência do usuário

- **Sem medição:** o usuário sente que “melhorou” ou “piorou”, mas não sabe por quê; otimizações podem trocar um gargalo por outro.
- **Com medição:** cada mudança tem número, o que permite escolher o melhor trade-off de nitidez vs fluidez e provar que o leak foi corrigido.
