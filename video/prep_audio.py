#!/usr/bin/env python3
"""Prepara as narrações: apara pausas longas entre palavras e ajusta o andamento, recalculando os tempos
de cada palavra (sem transcrever de novo).  uso: prep_audio.py <id> <entrada> <words.json> [--tempo 1.0]"""
import argparse, json, subprocess, sys
from pathlib import Path
ap = argparse.ArgumentParser(); ap.add_argument("id"); ap.add_argument("entrada"); ap.add_argument("words")
ap.add_argument("--tempo", type=float, default=1.0); ap.add_argument("--pausa-max", type=float, default=0.32)
ap.add_argument("--limiar", type=float, default=0.45)
ap.add_argument("--ini", type=int, default=0); ap.add_argument("--fim", type=int, default=None); a = ap.parse_args()
raiz = Path(__file__).parent; out = raiz / "proc"; out.mkdir(exist_ok=True)
ws = json.load(open(a.words))["words"]
dur = float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",a.entrada],capture_output=True,text=True).stdout)
if a.fim is not None or a.ini:   # só um trecho da gravação (índices de palavra)
    ws = ws[a.ini:(a.fim + 1 if a.fim is not None else None)]
# trechos mantidos (em tempo original) e deslocamento acumulado
cortes = []  # (ini_corte, fim_corte)
ant = max(0.0, ws[0]["start"] - 0.12)
if ant > 0: cortes.append((0.0, ant))
for w0, w1 in zip(ws, ws[1:]):
    gap = w1["start"] - w0["end"]
    if gap > a.limiar:
        sobra = gap - a.pausa_max
        cortes.append((w0["end"] + a.pausa_max / 2, w0["end"] + a.pausa_max / 2 + sobra))
fim = min(dur, ws[-1]["end"] + 0.22)
if fim < dur: cortes.append((fim, dur))
manter, pos = [], 0.0
for c0, c1 in cortes:
    if c0 > pos: manter.append((pos, c0))
    pos = c1
if pos < dur: manter.append((pos, dur))
def novo(t):
    acc = 0.0
    for m0, m1 in manter:
        if t <= m0: return acc
        if t <= m1: return acc + (t - m0)
        acc += m1 - m0
    return acc
filtros = ";".join(f"[0:a]atrim={m0:.3f}:{m1:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,afade=t=out:st={max(0,m1-m0-0.012):.3f}:d=0.012[s{i}]" for i,(m0,m1) in enumerate(manter))
cat = "".join(f"[s{i}]" for i in range(len(manter))) + f"concat=n={len(manter)}:v=0:a=1[c];[c]highpass=f=70,atempo={a.tempo},loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[o]"
wav = out / f"{a.id}.wav"
subprocess.run(["ffmpeg","-y","-v","error","-i",a.entrada,"-filter_complex",filtros+";"+cat,"-map","[o]","-ac","1",str(wav)],check=True)
nw = [{"w": w["word"].strip(), "s": round(novo(w["start"])/a.tempo,3), "e": round(novo(w["end"])/a.tempo,3)} for w in ws]
d2 = float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(wav)],capture_output=True,text=True).stdout)
json.dump({"id": a.id, "dur": round(d2,3), "words": nw}, open(out / f"{a.id}.json","w"), ensure_ascii=False)
print(a.id, f"original {dur:.1f}s -> {d2:.1f}s (pausas aparadas: {dur-sum(m1-m0 for m0,m1 in manter):.1f}s, andamento {a.tempo}x)")
