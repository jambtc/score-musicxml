#!/bin/bash
# Install outside the checkout as a forced SSH command for the deploy user.
set -euo pipefail
umask 022
export PATH=/usr/local/bin:/usr/bin:/bin
root=/opt/score-musicxml
export UV_PYTHON_INSTALL_DIR="$root/python" UV_MANAGED_PYTHON=1
cd "$root"
exec 9>deploy.lock
flock -n 9
sha=${SSH_ORIGINAL_COMMAND:?Missing revision}
[[ $sha =~ ^[0-9a-f]{40}$ ]]
release=$(mktemp -d "$root/release.$sha.XXXXXX")
chmod 755 "$release"
git clone --depth 1 --single-branch -b main https://github.com/jambtc/score-musicxml.git "$release"
cd "$release"
test "$(git rev-parse HEAD)" = "$sha"
uv sync --locked --no-dev
npm ci --ignore-scripts
.venv/bin/homr --init --no-title
sha256sum --quiet -c models.sha256

activate() {
    ln -s "$1" "$root/next.$$" || return 1
    mv -Tf "$root/next.$$" "$root/current" || return 1
    sudo -n /usr/bin/systemctl restart score-musicxml.service
}
healthy() {
    for attempt in {1..20}; do
        if curl -fsS --max-time 2 -H 'X-Score: 1' http://127.0.0.1:8097/api/limits |
            .venv/bin/python -c 'import json,sys; v=json.load(sys.stdin); sys.exit(v != dict(bytes=10485760,pages=5,ttl=600,beta=True))'
        then return 0; fi
        sleep 1
    done
    return 1
}

previous=$(readlink "$root/current" || true)
if activate "$release" && healthy; then
    echo "Deployed $sha"
    exit 0
fi
if [[ -n $previous ]]; then
    echo "Restoring previous release" >&2
    activate "$previous"
    healthy
fi
exit 1
