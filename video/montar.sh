#!/bin/bash
# Junta os blocos renderizados, converte para yuv420p (compatível com celulares) e masteriza o áudio em -14 LUFS.
cd "$(dirname "$0")/out"; : > lista.txt
for b in kelvin1 ester julio micael kaike kelvin2; do echo "file '$b.mp4'" >> lista.txt; done
ffmpeg -y -v error -f concat -safe 0 -i lista.txt -vf "scale=in_range=full:out_range=tv,format=yuv420p" -c:v libx264 -crf 19 -preset medium -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 192k -movflags +faststart bruto.mp4 \
 && python3 ~/.claude/skills/super-editor/scripts/motor_audio.py master bruto.mp4 --out ENADE_Busca_demonstracao.mp4 > master.log 2>&1 && ffprobe -v error -show_entries format=duration,size:stream=codec_name,pix_fmt,width,height,r_frame_rate -of default=nw=1 ENADE_Busca_demonstracao.mp4
