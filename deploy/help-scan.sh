#!/bin/sh
# Lets this computer help another one that runs Face with a long scan, for "make help-scan". It
# needs only Docker. FACE is the address of that Face, and WORKERS how many photos to look at at
# once. Without WORKERS, that depends on the processor and the memory.
#
# The container gets nothing from this computer except the address. It cannot write to any disk, and
# Docker does not keep what it says.
set -eu
cd "$(dirname "$0")"

fail() {
  echo "$1" >&2
  exit 1
}

face="${FACE:-}"
face="${face%/}"
[ -n "$face" ] || fail "Say where your Face is: make help-scan FACE=https://face.example.com"
case $face in
  http://127.0.0.1 | http://127.0.0.1:* | http://localhost | http://localhost:*)
    # Only for trying it. In a container, these names mean the container itself.
    port="${face##*:}"
    case $port in *[!0-9]*) port=80 ;; esac
    reach="${HELP_SCAN_REACH:-host.docker.internal:$port}"
    ;;
  https://*) reach="" ;;
  *) fail "The address of Face has to start with https://" ;;
esac

image="${FACE_IMAGE:-face:helper}"
if [ -z "${FACE_IMAGE:-}" ]; then
  echo "Preparing the program. The first time, this takes a few minutes."
  docker build --quiet --platform linux/arm64 --tag "$image" --file Dockerfile .. >/dev/null \
    || fail "The program cannot be built."
fi

# All the memory that Docker has, which only means that nothing of it may be swapped to a disk.
memory=$(docker info --format '{{.MemTotal}}') || fail "Docker is not running."

open_page() {
  if [ -n "${HELP_SCAN_BROWSER:-}" ]; then
    "$HELP_SCAN_BROWSER" "$1"
  elif [ "$(uname)" = Darwin ]; then
    open "$1"
  fi >/dev/null 2>&1 || true
}

# Shows what the program says. How far it is stays on one line. Ends with the program's own status.
show() {
  trap '' INT # Ctrl+C is for the program, and its last words should still be seen
  on_line=""
  while IFS= read -r line; do
    case $line in
      "Progress: "*)
        if [ -t 1 ]; then
          printf '\r\033[K%s' "${line#Progress: }"
          on_line=yes
          continue
        fi
        ;;
      WARNING:*"swap limit"* | "Your kernel does not support swap limit"*) continue ;;
      "Status: "*) return "${line#Status: }" ;;
    esac
    [ -z "$on_line" ] || echo
    on_line=""
    echo "$line"
    case $line in "Open $face/help-scan,"*) open_page "$face/help-scan" ;; esac
  done
}

trap : INT # waits for the program, which gives its photos back
status=0
{
  code=0
  docker run --rm --platform linux/arm64 --log-driver none \
    --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --memory "$memory" --memory-swap "$memory" \
    ${reach:+--add-host host.docker.internal:host-gateway} \
    ${HELP_SCAN_NETWORK:+--network "$HELP_SCAN_NETWORK"} \
    "$image" face-scan-helper "$face" ${WORKERS:+--workers "$WORKERS"} \
    ${reach:+--reach "$reach"} 2>&1 || code=$?
  echo "Status: $code"
} | show || status=$?
exit "$status"
