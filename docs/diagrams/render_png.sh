#!/usr/bin/env bash
# PNG copies of every SVG (for places that cannot show SVG, e.g. slides or some wikis).
# The PNGs are git-ignored: the SVGs are the sources, regenerate these when you need them.
# Uses headless Chrome, which renders the fonts and arrowheads exactly as a browser does.
#   docs/diagrams/render_png.sh [scale]      default 2x
set -euo pipefail
cd "$(dirname "$0")"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
[[ -x "$CHROME" ]] || CHROME="$(command -v google-chrome chromium chromium-browser 2>/dev/null | head -1 || true)"
[[ -n "${CHROME:-}" ]] || { echo "Chrome/Chromium not found. Set CHROME=/path/to/chrome" >&2; exit 1; }
SCALE="${1:-2}"
for svg in [0-9]*.svg; do
  dims=$(grep -o -m1 ' width="[0-9]*" height="[0-9]*"' "$svg" | head -1)   # root <svg> comes first
  w=$(echo "$dims" | sed 's/.*width="\([0-9]*\)".*/\1/'); h=$(echo "$dims" | sed 's/.*height="\([0-9]*\)".*/\1/')
  "$CHROME" --headless --disable-gpu --hide-scrollbars --force-device-scale-factor="$SCALE" \
    --window-size="$w,$h" --screenshot="$PWD/${svg%.svg}.png" "file://$PWD/$svg" >/dev/null 2>&1
  echo "wrote ${svg%.svg}.png (${w}x${h} @${SCALE}x)"
done
