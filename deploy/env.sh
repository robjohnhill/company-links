#!/usr/bin/env bash
# Environments for a batch CLI (see docs/deployment/deployment.md). There is no
# long-running service: "deploying" pulls the release image by digest onto the
# environment's runner and checks it runs. Tests run the image as LINKS_CMD.
# last-good-<env> tags make rollback real.
set -euo pipefail
cmd="${1:?usage: env.sh deploy|health|ensure|cmd|rollback|mark-good}"
: "${FACTORY_ENV:?}" "${FACTORY_REGISTRY:?}"
MARK="${FACTORY_PHASE_DIR:-.}/rolled-back"
IMAGE="${FACTORY_DIGEST:-}"

login() { echo "${GITHUB_TOKEN:?GITHUB_TOKEN not set}" | docker login ghcr.io -u "${GITHUB_ACTOR:-factory}" --password-stdin >/dev/null; }
pull() { docker pull -q "$1" >/dev/null; echo "pulled $1"; }
health() { docker run --rm "${1:?}" --version; }

case "$cmd" in
  deploy)  login; pull "${IMAGE:?}" ;;
  health)  health "${IMAGE:?}" ;;
  ensure)  login; pull "${IMAGE:?}"; health "$IMAGE" ;;     # tests run in a later job than deploy
  cmd)     echo "docker run --rm --network host -e COMPANIES_HOUSE_API_KEY -e LINKS_DB -e LINKS_DATA -v {workdir}:/work -w /work --user $(id -u):$(id -g) ${IMAGE:?}" ;;
  rollback)
    login
    prev="$FACTORY_REGISTRY:last-good-$FACTORY_ENV"
    if docker pull -q "$prev" >/dev/null 2>&1; then health "$prev"; echo "rolled back to $prev"
    else echo "no previous good version of $FACTORY_ENV"; fi
    touch "$MARK" ;;
  mark-good)
    if [ -f "$MARK" ]; then echo "rolled back: not marking ${IMAGE:-?} as good"; exit 0; fi
    login; docker buildx imagetools create -t "$FACTORY_REGISTRY:last-good-$FACTORY_ENV" "${IMAGE:?}" ;;
  *) echo "unknown command $cmd" >&2; exit 2 ;;
esac
