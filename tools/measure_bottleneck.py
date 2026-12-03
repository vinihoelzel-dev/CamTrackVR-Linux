#!/usr/bin/env python3
"""Mede, sem alterar nada, onde está o gargalo do headset (somente leitura).

Rode durante uma sessão real (Monado + celular + VRChat) por 60 s:

    python3 tools/measure_bottleneck.py --seconds 60 --phone-ip 192.168.18.140

Amostra 1x/s e imprime um resumo (mediana, p5, p95) por estágio:

  CPU     uso total e por processo (monado-service, VRChat/Proton, serviço de mãos)
          + threads mais quentes do monado-service (x264 / compositor).
  GPU     utilização da GPU NVIDIA (nvidia-smi).
  Rede    bytes/s enviados pela interface que roteia até o celular (bitrate real).
  Celular (opcional, via adb) contadores do LensRenderer/MonadoDriver:
          available = quadros de vídeo decodificados/s, updates = texturas
          atualizadas/s, draws = quadros GL/s.
  Mãos    fps/inferência lidos de hands.log durante a janela.

Nada aqui escreve em serviços, config ou driver.
"""
from __future__ import annotations

import argparse
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

CLK = os.sysconf("SC_CLK_TCK")
NCPU = os.cpu_count() or 1
HANDS_LOG = Path.home() / ".local/share/camtrackvr/logs/hands.log"

# nome -> regex aplicada ao cmdline completo
PROCS = {
    "monado": r"monado-service",
    "vrchat": r"VRChat\.exe|VRChat",
    "hands": r"main\.py --phone-hands|camtrackvr\.hands",
}


def pids_for(pattern: str) -> list[int]:
    rx = re.compile(pattern)
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
        except OSError:
            continue
        if cmd and rx.search(cmd) and "measure_bottleneck" not in cmd:
            out.append(int(p.name))
    return out


def proc_ticks(pid: int) -> int | None:
    try:
        f = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])  # utime + stime
    except (OSError, IndexError):
        return None


def thread_ticks(pid: int) -> dict[str, tuple[str, int]]:
    out = {}
    try:
        for t in (Path("/proc") / str(pid) / "task").iterdir():
            raw = (t / "stat").read_text()
            name = raw.split("(", 1)[1].rsplit(")", 1)[0]
            f = raw.rsplit(")", 1)[1].split()
            out[t.name] = (name, int(f[11]) + int(f[12]))
    except OSError:
        pass
    return out


def total_ticks() -> tuple[int, int]:
    f = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
    vals = list(map(int, f))
    return sum(vals) - vals[3] - vals[4], sum(vals)  # busy, total


def iface_for(ip: str) -> str | None:
    try:
        r = subprocess.run(["ip", "route", "get", ip], capture_output=True, text=True, timeout=3)
        m = re.search(r"dev (\S+)", r.stdout)
        return m.group(1) if m else None
    except Exception:
        return None


def tx_bytes(iface: str) -> int | None:
    try:
        return int(Path(f"/sys/class/net/{iface}/statistics/tx_bytes").read_text())
    except OSError:
        return None


def gpu_util() -> float | None:
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3)
        return float(r.stdout.split()[0])
    except Exception:
        return None


class PhoneLog(threading.Thread):
    """Lê o logcat do celular: contadores cumulativos do LensRenderer."""

    DIAG = re.compile(r"diag: draws=(\d+) available=(\d+) updates=(\d+)")
    STALL = re.compile(r"video stalled: \+(\d+) packets, \+(\d+) decoded, \+(\d+) displayed")

    def __init__(self, serial: str | None):
        super().__init__(daemon=True)
        self.rows: list[tuple[float, int, int, int]] = []
        self.stalls = 0
        cmd = ["adb"] + (["-s", serial] if serial else []) + [
            "logcat", "-T", "1", "LensRenderer:V", "MonadoDriver:D", "*:S"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def run(self) -> None:
        for line in self.proc.stdout:  # type: ignore[union-attr]
            m = self.DIAG.search(line)
            if m:
                self.rows.append((time.time(), *map(int, m.groups())))
            elif self.STALL.search(line):
                self.stalls += 1

    def stop(self) -> None:
        self.proc.terminate()


def summarize(name: str, xs: list[float], unit: str = "") -> None:
    if not xs:
        print(f"  {name:<34} sem dados")
        return
    s = sorted(xs)
    p = lambda q: s[min(len(s) - 1, int(q * len(s)))]
    print(f"  {name:<34} mediana {statistics.median(s):8.1f}  p5 {p(.05):8.1f}  p95 {p(.95):8.1f} {unit}")


def hands_window(t0: float, t1: float) -> tuple[list[float], list[float]]:
    fps, inf = [], []
    if not HANDS_LOG.exists():
        return fps, inf
    rx = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ .*hands in=\d+ out=\d+ fps=([\d.]+) inference=([\d.]+)ms")
    for line in HANDS_LOG.read_text(errors="ignore").splitlines()[-4000:]:
        m = rx.match(line)
        if not m:
            continue
        ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        if t0 <= ts <= t1:
            fps.append(float(m.group(2)))
            inf.append(float(m.group(3)))
    return fps, inf


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--phone-ip", help="IP do celular (acha a interface de rede e mede o bitrate)")
    ap.add_argument("--adb", nargs="?", const="", metavar="SERIAL",
                    help="lê o logcat do celular (opcional: serial do adb)")
    a = ap.parse_args()

    iface = iface_for(a.phone_ip) if a.phone_ip else None
    phone = PhoneLog(a.adb or None) if a.adb is not None else None
    if phone:
        phone.start()

    samples: dict[str, list[float]] = {k: [] for k in
                                       ["cpu_total", "gpu", "tx_mbps", *PROCS]}
    hot: dict[str, list[float]] = {}  # "nome-da-thread" -> % de um núcleo por amostra
    found: dict[str, set[int]] = {k: set() for k in PROCS}

    t_start = time.time()
    prev_busy, prev_tot = total_ticks()
    prev_tx = tx_bytes(iface) if iface else None
    prev_proc: dict[int, int] = {}
    prev_thr: dict[str, tuple[str, int]] = {}
    prev_t = time.time()

    print(f"Medindo {a.seconds}s (interface: {iface or 'n/d'}, adb: {'sim' if phone else 'não'})...")
    for _ in range(a.seconds):
        time.sleep(1)
        now = time.time()
        dt = now - prev_t
        prev_t = now

        busy, tot = total_ticks()
        samples["cpu_total"].append(100.0 * (busy - prev_busy) / max(tot - prev_tot, 1))
        prev_busy, prev_tot = busy, tot

        g = gpu_util()
        if g is not None:
            samples["gpu"].append(g)
        if iface:
            tx = tx_bytes(iface)
            if tx is not None and prev_tx is not None:
                samples["tx_mbps"].append((tx - prev_tx) * 8 / dt / 1e6)
            prev_tx = tx

        for name, pat in PROCS.items():
            pids = pids_for(pat)
            found[name].update(pids)
            ticks = 0
            for pid in pids:
                tk = proc_ticks(pid)
                if tk is None:
                    continue
                if pid in prev_proc:
                    ticks += tk - prev_proc[pid]
                prev_proc[pid] = tk
            if pids:  # % de UM núcleo (pode passar de 100)
                samples[name].append(100.0 * ticks / CLK / dt)

        for pid in pids_for(PROCS["monado"]):
            cur = thread_ticks(pid)
            for tid, (nm, tk) in cur.items():
                key = f"{pid}:{tid}"
                if key in prev_thr:
                    hot.setdefault(f"{nm}[{tid}]", []).append(100.0 * (tk - prev_thr[key][1]) / CLK / dt)
                prev_thr[key] = (nm, tk)

    t_end = time.time()
    if phone:
        phone.stop()

    print(f"\n=== Resultado ({a.seconds}s, {NCPU} núcleos; CPU por processo em % de UM núcleo) ===")
    print("CPU / GPU")
    summarize("CPU total (todos os núcleos)", samples["cpu_total"], "%")
    for n in PROCS:
        if found[n]:
            summarize(f"processo {n}", samples[n], f"% de 1 núcleo (máx {100 * NCPU})")
        else:
            print(f"  processo {n:<26} NÃO ENCONTRADO")
    summarize("GPU NVIDIA", samples["gpu"], "%")

    print("Threads mais quentes do monado-service (x264 / compositor / gstreamer)")
    top = sorted(hot.items(), key=lambda kv: -statistics.mean(kv[1]))[:6]
    for nm, xs in top:
        summarize(nm, xs, "% de 1 núcleo")

    print("Rede PC -> celular")
    summarize(f"envio em {iface or '(sem --phone-ip)'}", samples["tx_mbps"], "Mbit/s")

    if phone:
        print("Celular (logcat)")
        rows = [r for r in phone.rows if t_start <= r[0] <= t_end]
        if len(rows) >= 3:
            d = [(rows[i][1] - rows[i - 1][1], rows[i][2] - rows[i - 1][2], rows[i][3] - rows[i - 1][3],
                  rows[i][0] - rows[i - 1][0]) for i in range(1, len(rows))]
            summarize("vídeo decodificado (available)", [x[1] / x[3] for x in d], "fps")
            summarize("texturas atualizadas (updates)", [x[2] / x[3] for x in d], "fps")
            summarize("quadros GL desenhados (draws)", [x[0] / x[3] for x in d], "fps")
        else:
            print("  sem linhas 'diag' (adb conectado? app em primeiro plano?)")
        print(f"  avisos 'video stalled': {phone.stalls}")

    hf, hi = hands_window(t_start, t_end)
    print("Tracking de mãos (hands.log)")
    summarize("fps das mãos", hf, "fps")
    summarize("inferência", hi, "ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
