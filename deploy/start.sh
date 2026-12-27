#!/bin/sh
# Container entry point for the demo: drop root, load the demo tenant if needed, serve the HTTP API.
# Env: FALKORDB_* (connection), HM_DEMO_TENANT (default quillfield), PORT (default 8080),
# HM_WRITE_TOKEN (writes need it; without it they are locked, see docs/DEPLOY.md).
set -eu

# The platform may ignore the Dockerfile USER line, so the switch happens here.
if [ "$(id -u)" = "0" ]; then
    exec setpriv --reuid=10001 --regid=10001 --clear-groups sh "$0" "$@"
fi

cd /app
if [ -f deploy/COMMIT ]; then
    echo "start: code from commit $(cat deploy/COMMIT)"
fi

python deploy/bootstrap.py --corpus data/corpus/42 --tenant "${HM_DEMO_TENANT:-quillfield}"

# Public demo: writes need a token nobody holds, unless a token is configured. The API also refuses on its own.
if [ -z "${HM_WRITE_TOKEN:-}" ]; then
    HM_WRITE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
    export HM_WRITE_TOKEN
    echo "start: writes are locked (HM_WRITE_TOKEN is not set)"
fi

exec python -m uvicorn honest_memory.api:app --host 0.0.0.0 --port "${PORT:-8080}"
