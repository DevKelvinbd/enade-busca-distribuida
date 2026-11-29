#!/bin/bash
# Renderiza os blocos informados (ou todos) a 30 fps já com a narração. uso: ./render.sh [bloco...]
cd "$(dirname "$0")"; R=~/.claude/skills/super-editor/scripts/motor_render.py
for b in ${@:-kelvin1 ester julio micael kaike kelvin2}; do
  [ -f build/cena_$b.html ] || continue
  d=$(python3 -c "import json;print(json.load(open('proc/$b.json'))['dur'])")
  python3 $R render build/cena_$b.html --duration $d --fps 30 --subframes 1 --crf 17 --preset medium --audio proc/$b.wav --out out/$b.mp4 > out/$b.log 2>&1 && echo "ok $b $d" || echo "FALHOU $b"
done
