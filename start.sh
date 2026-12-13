#!/bin/sh
set -eu
cd "$(dirname "$0")"
sha256sum -c models.sha256
test -s node_modules/opensheetmusicdisplay/build/opensheetmusicdisplay.min.js
exec .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8097 --no-access-log
