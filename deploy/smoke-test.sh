#!/bin/sh
# Starts a separate copy of the app, checks it, and stops it. Never touches the real app's data.
set -eu
cd "$(dirname "$0")"

export COMPOSE_PROJECT_NAME=face-smoke-test
export FACE_PORT="${SMOKE_PORT:-18080}"
export FACE_DB_PASSWORD=smoke-test
FACE_PHOTO_FOLDER=$(mktemp -d)
export FACE_PHOTO_FOLDER
chmod 755 "$FACE_PHOTO_FOLDER" # the app runs as a different user
cp ../server/tests/fixtures/rotated.heic "$FACE_PHOTO_FOLDER/one.heic"
echo "not a photo" >"$FACE_PHOTO_FOLDER/notes.txt"

compose() {
  docker compose --env-file /dev/null --file compose.yaml --file compose.smoke-test.yaml "$@"
}

fail() {
  echo "Failed: $1" >&2
  compose logs --tail 30 >&2
  exit 1
}

can_reach_internet() {
  compose exec -T "$1" python -c \
    "import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)" >/dev/null 2>&1
}

trap 'compose down --volumes --timeout 2 >/dev/null 2>&1; rm -r "$FACE_PHOTO_FOLDER"' EXIT

compose up --build --detach --wait --wait-timeout 120 || fail "the app did not start"

address="http://127.0.0.1:$FACE_PORT"
curl --fail --silent "$address/api/health" | grep -q '"ok"' || fail "the server is not healthy"
curl --fail --silent "$address/" | grep -q 'id="root"' || fail "the page does not open"

compose exec -T database psql --username face --tuples-only --command '\dt' | grep -q answers \
  || fail "the database has no tables"

status=$(curl --silent --output /dev/null --write-out '%{http_code}' --request POST "$address/api/logout")
[ "$status" = 401 ] || fail "the server answers without a login"

compose exec -T scanner python -c "
import sys, pillow_heif
from face.photos import read
assert read(sys.stdin.buffer.read()).image.size == (64, 128)
assert pillow_heif.libheif_info()['HEIF'] == '', 'contains an encoder, probably x265'
" <../server/tests/fixtures/rotated.heic || fail "HEIC support is not as expected"

# The scanner has no way to the internet, so this also shows that the models are part of the image.
compose exec -T scanner python -c "
import sys
from face.photos import read
from face.recognition import load
from face.settings import Settings
faces = load(Settings().models_dir).find(read(sys.stdin.buffer.read()).image)
assert len(faces) == 1, f'found {len(faces)} faces'
" <../server/tests/fixtures/astronaut.jpg || fail "the scanner does not find a face"

for service in server scanner; do
  compose exec -T --user root "$service" python -c "
import errno, pathlib
assert pathlib.Path('/photos/one.heic').exists()
try:
    pathlib.Path('/photos/new').touch()
except OSError as error:
    assert error.errno == errno.EROFS
else:
    raise SystemExit('written')
" || fail "the photo folder is not connected read-only to the $service"
done

for image in $(compose config --images | sort -u); do
  architecture=$(docker image inspect --format '{{.Architecture}}' "$image")
  [ "$architecture" = arm64 ] || fail "$image is $architecture, not arm64"
done

if can_reach_internet scanner; then
  fail "the scanner can reach the internet"
fi

published=$(docker ps --filter label=com.docker.compose.project=face-smoke-test --format '{{.Ports}}')
if echo "$published" | grep -q -- '->5432'; then
  fail "the database can be reached from outside the app"
fi
if echo "$published" | grep -q '0\.0\.0\.0:'; then
  fail "the app can be reached from other computers"
fi

(cd ../web && FACE_ADDRESS="$address" pnpm test:journeys "$@") || fail "a journey does not work"

echo "The app starts and works"
