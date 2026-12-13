#!/bin/sh
set -eu
cd "$(dirname "$0")"
uv sync --locked
npm ci --ignore-scripts
.venv/bin/homr --init --no-title
sha256sum -c models.sha256
