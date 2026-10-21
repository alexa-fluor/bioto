#!/usr/bin/env bash
# Serves the dashboard. The page CANNOT work by double-clicking it (file:// blocks fetch).
#   ./serve.sh                    only you (127.0.0.1)
#   BIND=0.0.0.0 ./serve.sh       others on your network can watch too (read-only page,
#                                 but it serves the project directory - secrets are blocked below)
cd "$(dirname "$0")"
source scripts/_env.sh
PORT="${PORT:-8000}"; BIND="${BIND:-127.0.0.1}"
if [[ $BIND == 0.0.0.0 ]]; then HOST="$(host_ip)"; else HOST=localhost; fi
echo "Dashboard:  http://$HOST:$PORT/dashboard.html"
echo "Ctrl-C to stop."
exec "$BIOTO_PY" - "$PORT" "$BIND" <<'PY'
import http.server, sys
class H(http.server.SimpleHTTPRequestHandler):
    # never serve secrets, credentials or the holdout manifest, even on a LAN bind
    BLOCK = ("keys.env", ".env", "/.claude", "/config/orchestrator", "/data/",
             ".git", "kaggle.json", "/.venv")
    def do_GET(self):
        if any(b in self.path for b in self.BLOCK):
            self.send_error(403); return
        super().do_GET()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer((sys.argv[2], int(sys.argv[1])), H).serve_forever()
PY
