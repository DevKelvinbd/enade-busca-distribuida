#!/bin/bash
# Prepara todas as narrações com o mesmo andamento. uso: ./prep_tudo.sh <andamento>
cd "$(dirname "$0")"; T=${1:-1.0}; P="--tempo $T --pausa-max 0.24 --limiar 0.36"
python3 prep_audio.py kelvin1 audios/a5_kelvin.m4a words/a5_kelvin.json $P --ini 0 --fim 110
python3 prep_audio.py ester   audios/a2_ester.m4a  words/a2_ester.json $P
python3 prep_audio.py julio   audios/a3_abaA.m4a   words/a3_abaA.json $P
python3 prep_audio.py micael  audios/a4_bigdata2.m4a words/a4_bigdata2.json $P
python3 prep_audio.py kaike   audios/a1_whatsapp.opus words/a1_whatsapp.json $P
python3 prep_audio.py kelvin2 audios/a5_kelvin.m4a words/a5_kelvin.json $P --ini 111 --fim 150
python3 -c "
import json; t=sum(json.load(open(f'proc/{b}.json'))['dur'] for b in ['kelvin1','ester','julio','micael','kaike','kelvin2']); print(f'TOTAL {t:.1f}s = {int(t//60)}:{t%60:04.1f}')"
