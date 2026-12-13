#!/bin/sh
set -eu
export QT_QPA_PLATFORM=offscreen
for name in ode multi piano scan chords poor; do
  for ext in musicxml mxl; do
    path="samples/$name/score.$ext"
    timeout 30 "${MUSESCORE:-mscore3}" -o "$path.mscx" "$path"
    grep -c '<Note>' "$path.mscx"
  done
done
