#!/usr/bin/env python3
"""Compare the webcam Pose recording with the phone hands trace (future.md, phase 2b.A).

Inputs, both recorded during the same session:
  * ``tools/record_pose.py --out pose.jsonl`` (webcam, MediaPipe Pose)
  * the hands service started with ``--trace-slots hands.jsonl`` (phone, MediaPipe Hands)

Both files carry ``wall`` (PC wall clock when the result was ready), so they are aligned
without any calibration. The two sources live in different frames (Pose: hip-centred,
facing the webcam; hands: the phone camera on the head), so only measures that do not
need a common frame are compared:

  * Pose cost: inference time, rate, CPU and RAM of the recorder.
  * Coverage per hand: seen by the phone, by the Pose, by both, by neither. The key
    number is how much of the time the phone lost the hand while the Pose still saw it.
  * Jitter (second difference of consecutive samples; best measured holding still).
  * Left/right: when the phone sees both hands, does its left/right order agree with
    the Pose's (wrists ordered like the shoulders)? Disagreements hint at swaps.
  * Speed correlation and lag between the pipelines (cross-correlation of wrist speed). The
    phone positions are head-relative, so head turns look like hand motion and lower the
    correlation; it is only meaningful with the head roughly still.

    python tools/analyze_pose_hands.py pose.jsonl hands.jsonl
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys

import numpy as np

PHONE_WINDOW_S = 0.12   # a phone detection this close to a Pose sample counts as "seen"
VIS_MIN = 0.5           # Pose visibility to count a wrist as seen
MAX_GAP_S = 0.15        # consecutive samples farther apart than this break jitter/speed runs
SIDES = (("Left", "l", "esquerda"), ("Right", "r", "direita"))


def _load(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


def _pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:5.1f}%" if d else "  n/d"


def _phone_tracks(rows: list[dict]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per slot: (wall times, raw wrist positions in the head frame, metres)."""
    tracks: dict[str, tuple[list, list]] = {"Left": ([], []), "Right": ([], [])}
    for row in rows:
        wall = row.get("wall")
        if wall is None:
            continue
        det = row.get("det") or []
        for slot, index in (row.get("slot") or {}).items():
            if slot in tracks and index is not None and 0 <= index < len(det):
                tracks[slot][0].append(float(wall))
                tracks[slot][1].append(det[index]["wrist"])
    return {k: (np.asarray(t, dtype=float), np.asarray(p, dtype=float).reshape(-1, 3)) for k, (t, p) in tracks.items()}


def _nearest(times: np.ndarray, t: float) -> int | None:
    if times.size == 0:
        return None
    i = int(np.searchsorted(times, t))
    best = None
    for j in (i - 1, i):
        if 0 <= j < times.size and (best is None or abs(times[j] - t) < abs(times[best] - t)):
            best = j
    return best if best is not None and abs(times[best] - t) <= PHONE_WINDOW_S else None


def _jitter_cm(times: np.ndarray, pos: np.ndarray) -> float | None:
    """Median magnitude of the second difference over evenly spaced runs, in cm."""
    if times.size < 3:
        return None
    vals = []
    for k in range(1, times.size - 1):
        if times[k] - times[k - 1] <= MAX_GAP_S and times[k + 1] - times[k] <= MAX_GAP_S:
            vals.append(float(np.linalg.norm(pos[k] - 0.5 * (pos[k - 1] + pos[k + 1]))))
    return 100.0 * statistics.median(vals) if vals else None


def _speed_series(times: np.ndarray, pos: np.ndarray, grid: np.ndarray, smooth_s: float = 0.25) -> np.ndarray:
    """Wrist speed (m/s) on ``grid``, from positions resampled and box-smoothed over ``smooth_s``
    (raw per-sample speed is dominated by landmark noise); NaN where the track has gaps."""
    out = np.full(grid.size, np.nan)
    if times.size < 2:
        return out
    idx = np.searchsorted(times, grid)
    valid = (idx > 0) & (idx < times.size)
    i1 = idx[valid]
    i0 = i1 - 1
    span = times[i1] - times[i0]
    w = ((grid[valid] - times[i0]) / np.maximum(span, 1e-6))[:, None]
    resampled = np.full((grid.size, 3), np.nan)
    values = pos[i0] * (1 - w) + pos[i1] * w
    values[span > MAX_GAP_S] = np.nan
    resampled[valid] = values
    step = grid[1] - grid[0] if grid.size > 1 else 0.02
    k = max(1, int(round(smooth_s / step)))
    kernel = np.ones(k) / k
    smooth = np.column_stack([np.convolve(resampled[:, a], kernel, mode="same") for a in range(3)])
    h = max(1, int(round(0.1 / step)))  # central difference over +-100 ms
    out[h:-h] = np.linalg.norm(smooth[2 * h:] - smooth[: -2 * h], axis=1) / (2 * h * step)
    # NaN propagates through the convolution and the difference near gaps.
    return out


def _lag(pose_t, pose_p, phone_t, phone_p) -> tuple[float, float, int] | None:
    """Best lag (s, positive = phone later), correlation and overlapping samples."""
    if pose_t.size < 10 or phone_t.size < 10:
        return None
    start, end = max(pose_t[0], phone_t[0]), min(pose_t[-1], phone_t[-1])
    if end - start < 5.0:
        return None
    step = 0.02
    grid = np.arange(start, end, step)
    a = _speed_series(pose_t, pose_p, grid)
    b = _speed_series(phone_t, phone_p, grid)
    best = None
    for shift in range(-15, 16):  # +-300 ms
        if shift >= 0:
            x, y = a[: a.size - shift or None], b[shift:]
        else:
            x, y = a[-shift:], b[: b.size + shift]
        m = ~(np.isnan(x) | np.isnan(y))
        if m.sum() < 50 or np.std(x[m]) < 1e-6 or np.std(y[m]) < 1e-6:
            continue
        r = float(np.corrcoef(x[m], y[m])[0, 1])
        if best is None or r > best[1]:
            best = (shift * step, r, int(m.sum()))
    return best


def _report_framing(det: list[dict]) -> None:
    """How often each landmark falls outside the image: tells whether the webcam sees enough."""
    if not det:
        return
    print("\nEnquadramento (fora do quadro = o Pose está chutando a posição):")
    for name, label in (("nose", "nariz"), ("shoulder_l", "ombro esq."), ("wrist_l", "pulso esq."),
                        ("wrist_r", "pulso dir."), ("hip_l", "quadril esq."), ("hip_r", "quadril dir."), ("ankle_l", "tornozelo esq."),
                        ("ankle_r", "tornozelo dir."), ("foot_l", "pé esq."), ("foot_r", "pé dir.")):
        pts = [r[name]["i"] for r in det if name in r]
        if not pts:
            continue
        arr = np.asarray(pts, dtype=float)
        out = np.mean((arr[:, 0] < 0) | (arr[:, 0] > 1) | (arr[:, 1] < 0) | (arr[:, 1] > 1))
        print(f"  {label:<14} altura mediana na imagem {np.median(arr[:, 1]):4.2f} (0 = topo, 1 = base), "
              f"fora do quadro {_pct(int(round(out * len(arr))), len(arr))}")
    # Body axis (nose -> hip mid-point) mostly horizontal = the webcam is on its side and the
    # frames were not rotated back; the Pose then works on a sideways person (worse landmarks).
    axis = np.asarray([
        np.subtract(np.add(r["hip_l"]["i"], r["hip_r"]["i"]) / 2.0, r["nose"]["i"])
        for r in det if "hip_l" in r and "hip_r" in r and "nose" in r
    ], dtype=float)
    if axis.size:
        dx, dy = np.median(axis[:, 0]), np.median(axis[:, 1])
        if abs(dx) > abs(dy):
            fix = 270 if dx < 0 else 90  # head on the right -> rotate counter-clockwise (270)
            print(f"  O corpo aparece DEITADO na imagem (cabeça à {'direita' if dx < 0 else 'esquerda'}): a webcam está\n"
                  f"  de lado e as imagens não foram giradas. Grave de novo com --rotate {fix}.")
            return
    hips = [r["hip_l"]["i"][1] for r in det if "hip_l" in r]
    if hips and np.median(hips) > 0.9:
        print("  O quadril está na borda de baixo ou fora: para o body tracking a webcam precisa ver o corpo\n"
              "  inteiro (mais longe, 640x480 em vez de 16:9, ou a webcam de lado com --rotate 90).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pose", help="JSONL from tools/record_pose.py")
    parser.add_argument("hands", nargs="?", help="JSONL from the hands service --trace-slots (optional)")
    args = parser.parse_args(argv)

    pose_rows = _load(args.pose)
    samples = [r for r in pose_rows if "wall" in r and "det" in r]
    stats = [r["stats"] for r in pose_rows if "stats" in r]
    if not samples:
        print("arquivo do Pose sem amostras", file=sys.stderr)
        return 1

    duration = samples[-1]["wall"] - samples[0]["wall"]
    det = [r for r in samples if r["det"]]
    print(f"Pose: {len(samples)} amostras em {duration:.0f} s ({len(samples) / max(duration, 1e-6):.1f}/s), "
          f"pessoa detectada em {_pct(len(det), len(samples))}")
    ms = [r["ms"] for r in samples]
    print(f"  inferência: mediana {statistics.median(ms):.1f} ms, p95 {np.percentile(ms, 95):.1f} ms")
    if stats:
        cores = [s["cpu_cores"] for s in stats[1:] or stats]  # first window includes model load
        print(f"  custo: {statistics.mean(cores):.2f} núcleo (média), RAM até {max(s['rss_mb'] for s in stats):.0f} MB")

    _report_framing(det)

    phone = None
    if args.hands:
        try:
            phone = _phone_tracks(_load(args.hands))
        except FileNotFoundError:
            print(f"\nTrace das mãos {args.hands} não existe: o serviço de mãos não detectou nenhuma mão"
                  " (o celular estava enviando imagens? veja ./start.sh status e o hands.log).")
        else:
            if not any(t.size for t, _ in phone.values()):
                print("\nTrace das mãos sem campo 'wall' ou sem detecções: grave com a versão atual do --trace-slots.")
                phone = None

    print("\nCobertura (por amostra do Pose):")
    pose_tracks = {}
    for slot, suffix, name in SIDES:
        key = f"wrist_{suffix}"
        both = phone_only = pose_only = neither = 0
        t_list, p_list = [], []
        for r in samples:
            lm = r.get(key)
            pose_seen = bool(r["det"] and lm and lm["v"] >= VIS_MIN)
            if pose_seen:
                t_list.append(r["wall"])
                p_list.append(lm["w"])
            phone_seen = bool(phone and _nearest(phone[slot][0], r["wall"]) is not None)
            if pose_seen and phone_seen:
                both += 1
            elif phone_seen:
                phone_only += 1
            elif pose_seen:
                pose_only += 1
            else:
                neither += 1
        n = len(samples)
        pose_tracks[slot] = (np.asarray(t_list, dtype=float), np.asarray(p_list, dtype=float).reshape(-1, 3))
        if phone:
            lost = pose_only + neither
            print(f"  mão {name:<8}: celular+Pose {_pct(both, n)} | só celular {_pct(phone_only, n)} | "
                  f"só Pose {_pct(pose_only, n)} | nenhum {_pct(neither, n)}")
            print(f"    celular perdeu a mão em {_pct(lost, n)} do tempo; o Pose cobriu {_pct(pose_only, lost)} disso")
        else:
            print(f"  mão {name:<8}: pulso visível ao Pose em {_pct(pose_only + both, n)}")

    print("\nTremor (mediana da 2ª diferença; meça com a mão parada):")
    for slot, _suffix, name in SIDES:
        jp = _jitter_cm(*pose_tracks[slot])
        line = f"  mão {name:<8}: Pose {jp:.2f} cm" if jp is not None else f"  mão {name:<8}: Pose n/d"
        if phone:
            jh = _jitter_cm(*phone[slot])
            line += f" | celular {jh:.2f} cm" if jh is not None else " | celular n/d"
        print(line)

    if not phone:
        return 0

    print("\nEsquerda/direita (quando o celular vê as duas mãos):")
    lt, lp = phone["Left"]
    rt, rp = phone["Right"]
    agree = disagree = crossed = 0
    for r in det:
        il, ir = _nearest(lt, r["wall"]), _nearest(rt, r["wall"])
        if il is None or ir is None:
            continue
        wl, wr = r.get("wrist_l"), r.get("wrist_r")
        sl, sr = r.get("shoulder_l"), r.get("shoulder_r")
        if not (wl and wr and sl and sr) or min(wl["v"], wr["v"]) < VIS_MIN:
            continue
        pose_normal = float(np.dot(np.subtract(wl["w"], wr["w"]), np.subtract(sl["w"], sr["w"]))) > 0.0
        phone_normal = lp[il][0] < rp[ir][0]  # head frame: x to the right
        if not pose_normal:
            crossed += 1
        if pose_normal == phone_normal:
            agree += 1
        else:
            disagree += 1
    total = agree + disagree
    if total:
        print(f"  {total} amostras: concordam {_pct(agree, total)}, discordam {_pct(disagree, total)} "
              f"(Pose vê braços cruzados em {_pct(crossed, total)})")
        print("  Discordância alta sem braços cruzados = o celular está trocando as mãos; o Pose pode corrigir (fase B).")
    else:
        print("  sem amostras com as duas mãos no celular e no Pose ao mesmo tempo")

    print("\nVelocidade do pulso, Pose × celular (o celular mede em relação à cabeça: virar a cabeça\n"
          "parece movimento da mão, então a correlação sai subestimada se a cabeça se mexeu):")
    for slot, _suffix, name in SIDES:
        res = _lag(*pose_tracks[slot], *phone[slot])
        if res is None:
            print(f"  mão {name:<8}: dados insuficientes (precisa de >5 s com a mão nas duas câmeras)")
            continue
        lag, r, n = res
        who = "celular atrasado" if lag > 0 else "Pose atrasado" if lag < 0 else "sem atraso"
        print(f"  mão {name:<8}: correlação {r:.2f} com defasagem {abs(lag) * 1000:.0f} ms ({who}), {n} pontos")
    print("  Correlação > 0,6 = as duas fontes enxergam o mesmo movimento; a defasagem é o que a fusão compensa.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
