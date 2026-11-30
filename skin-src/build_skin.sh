#!/bin/sh
# Redraws the whole skin into ../skins/. Run from anywhere; needs python3 and Pillow.
# Run it again whenever the layout (layout.py), the pattern maths (src/pattern.h) or the
# parameter list changes, then run tools/build.py as usual.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
SDK="$HERE/../../.."
[ -f "$HERE/../build/params.json" ] || python3 "$SDK/tools/build.py" "$HERE/.." --target native
python3 "$HERE/make_skin.py" --fonts "$HERE/fonts" ${1:+--preview "$1"}
