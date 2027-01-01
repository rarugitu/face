#!/bin/sh
# Starts a separate copy of the app, checks it, and stops it. Never touches the real app's data.
# Nothing in it can reach the outside, and whatever tries is named and makes the check fail.
# To run two at once, give one of them another SMOKE_PROJECT, SMOKE_PORT and FACE_IMAGE.
set -eu
cd "$(dirname "$0")"

export COMPOSE_PROJECT_NAME="${SMOKE_PROJECT:-face-smoke-test}"
case $COMPOSE_PROJECT_NAME in
  face-*-test*) ;;
  *) # everything in it is removed at the end
    echo "$COMPOSE_PROJECT_NAME is not a name for tests" >&2
    exit 1
    ;;
esac
export FACE_PORT="${SMOKE_PORT:-18080}"
export FACE_IAM_PORT="$((FACE_PORT + 1))"
export FACE_IAM_ADDRESS="http://127.0.0.1:$FACE_IAM_PORT"
export FACE_DB_PASSWORD=smoke-test
FACE_PHOTO_FOLDER=$(mktemp -d)
export FACE_PHOTO_FOLDER
chmod 755 "$FACE_PHOTO_FOLDER" # the app runs as a different user
cp ../server/tests/fixtures/rotated.heic "$FACE_PHOTO_FOLDER/one.heic"
echo "not a photo" >"$FACE_PHOTO_FOLDER/notes.txt"

compose() {
  docker compose --env-file /dev/null --file compose.yaml --file compose.smoke-test.yaml "$@"
}

# What the containers tried to reach outside the app, see watch-network.py.
attempts() {
  compose logs --no-log-prefix watcher 2>/dev/null | grep '^Attempt: ' | sort | uniq -c
}

fail() {
  echo "Failed: $1" >&2
  compose logs --tail 30 >&2
  attempts >&2
  exit 1
}

# Asks for a name and sends something to an address, to see that the watcher notices both. Both
# belong to nobody.
try_outside() {
  compose "$@" bash -c 'echo >/dev/udp/198.51.100.7/9; timeout 1 getent hosts test.invalid' \
    >/dev/null 2>&1 </dev/null || true
}

trap 'compose down --volumes --timeout 2 >/dev/null 2>&1; rm -r "$FACE_PHOTO_FOLDER"' EXIT

compose build update || fail "the image cannot be built"
compose up --detach --wait --wait-timeout 120 || fail "the app did not start"

address="http://127.0.0.1:$FACE_PORT"
curl --fail --silent "$address/api/health" | grep -q '"ok"' || fail "the server is not healthy"
curl --fail --silent "$address/" | grep -q 'id="root"' || fail "the page does not open"

curl --fail --silent "$address/licences.txt" | grep -q '^## react-dom ' \
  || fail "the licences of the web interface are missing"
compose exec -T server sh -c \
  'cd /usr/local/share/licenses && test -s libheif/COPYING && test -s libde265/COPYING \
    && test -s ffmpeg/COPYING.LGPLv2.1' \
  || fail "the licence of libheif, libde265 or FFmpeg is missing"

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

compose exec -T scanner python -c "
import av
from av._core import library_meta
assert av.codecs_available == {'h264', 'hevc'}, f'contains {av.codecs_available}'
assert len(av.formats_available) == 1, f'contains {av.formats_available}'
for name in 'h264', 'hevc':
    try:
        av.Codec(name, 'w')
    except ValueError:
        pass
    else:
        raise SystemExit(f'contains an encoder for {name}')
for name, library in library_meta.items():
    assert library['license'].startswith('LGPL version 2.1'), f'{name}: {library}'
" || fail "FFmpeg contains more than it should"

# Both movies are stored on their side. Reads one without any rights, as every movie is read, and
# compares the colour at the top right.
read_movie() {
  compose exec -T scanner python -c "
import io, sys
from face import confined, movies
file = io.BytesIO(sys.stdin.buffer.read())
confined.leave_no_trace()
confined.leave_others_alone()
confined.limit_memory(1)
movies.warm_up('Europe/Berlin')
confined.open_nothing_more()
movie, pictures = movies.read(file, 'Europe/Berlin')
pictures = list(pictures)
assert (movie.width, movie.height, movie.length_ms) == (64, 128, 3000), movie
assert str(movie.taken_at) == '2023-07-01 12:30:05', movie
assert [picture.at_ms for picture in pictures] == [0, 1000, 2000], pictures
for picture in pictures:
    found = picture.image.getpixel((54, 10))
    assert all(abs(a - b) <= 8 for a, b in zip(found, ($2), strict=True)), found
" <"../server/tests/fixtures/$1"
}
read_movie movie-h264.mov "255, 0, 0" || fail "a movie with H.264 is not read as expected"
read_movie movie-hdr.mov "224, 172, 140" || fail "an HDR movie with HEVC is not read as expected"

# The whole process that reads a movie for the scanner, with the face models. It ends with a preview.
compose exec -T scanner python -c "
import json, os, subprocess, sys, tempfile
from face import movie_scan
task = {'models': os.environ['FACE_MODELS_DIR'], 'time_zone': None, 'times': None}
with tempfile.TemporaryFile() as movie:  # because it has to be a file, and not a pipe
    movie.write(sys.stdin.buffer.read())
    movie.seek(0)
    worker = subprocess.run([*movie_scan.WORKER, json.dumps(task)], stdin=movie, capture_output=True)
assert b'\"what\": \"preview\"' in worker.stdout, (worker.stdout[:200], worker.stderr[-500:])
" <../server/tests/fixtures/movie-hdr.mov || fail "the scanner cannot read a movie"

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

# What someone could do who gets control of a container. "find" tries out nothing, but knows what is
# read-only. The first process is the app itself, and the last one is this check.
# shellcheck disable=SC2016 # meant for the shell in the container
limits='
  for process in 1 self; do
    grep -q "^NoNewPrivs:[[:space:]]*1$" /proc/$process/status || echo "can get new rights"
    grep "^Cap.*:.*[1-9a-f]" /proc/$process/status
    grep "^Uid:.*[[:space:]]0[[:space:]]" /proc/$process/status
  done
  find / -path /proc -prune -o "(" -type d -o -type f ")" -writable -print -prune 2>/dev/null | sort
'
for service in database update server scanner; do
  case $service in
    database) expected="/dev/mqueue /dev/shm /run/postgresql /tmp /var/lib/postgresql " ;;
    *) expected="/dev/mqueue /dev/shm /storage /tmp " ;;
  esac
  case $service in
    update) found=$(compose run --rm --no-deps -T update sh -c "$limits" 2>/dev/null </dev/null) ;;
    *) found=$(compose exec -T "$service" sh -c "$limits" </dev/null) ;;
  esac
  [ "$(echo "$found" | tr '\n' ' ')" = "$expected" ] \
    || fail "the $service can do or write more than it should, or less: $found"
done

# The processes that open photos ignore it when this does not work, so nobody would notice.
compose exec -T server python -c "
import os, pathlib
from face.confined import leave_no_trace, let_others_go_first
let_others_go_first()
leave_no_trace()
assert os.nice(0) == 10
assert pathlib.Path('/proc/self/oom_score_adj').read_text().strip() == '1000'
try:
    pathlib.Path('/tmp/new').write_text('x')
except OSError:
    pass
else:
    raise SystemExit('written')
" || fail "the processes that open photos cannot limit themselves"

for image in $(compose config --images | sort -u); do
  architecture=$(docker image inspect --format '{{.Architecture}}' "$image")
  [ "$architecture" = arm64 ] || fail "$image is $architecture, not arm64"
done

# The changes for this test give all containers a second network. So this looks at the real settings,
# and tries the real network "inside" from a container that has nothing else.
docker compose --env-file /dev/null --file compose.yaml config --format json \
  | docker run --rm --interactive --network "${COMPOSE_PROJECT_NAME}_inside" \
    "${FACE_IMAGE:-face:local}" python -c "
import errno, json, socket, sys
settings = json.load(sys.stdin)
assert settings['networks']['inside']['internal'] is True
for name, service in settings['services'].items():
    networks = {'inside', 'outside'} if name == 'server' else {'inside'}
    assert set(service.get('networks', {})) == networks, f'{name} is on other networks'
    assert 'network_mode' not in service, f'{name} has a network mode'
    assert int(service['mem_limit']) > 0, f'{name} may use all memory'
    assert service['logging']['options'].keys() == {'max-size', 'max-file'}, f'{name} logs too much'
socket.getaddrinfo('database', 5432)
for address in '1.1.1.1', '2606:4700:4700::1111':
    try:
        socket.create_connection((address, 443), timeout=3)
    except OSError as error:
        assert error.errno in (errno.ENETUNREACH, errno.EADDRNOTAVAIL), f'{address}: {error}'
    else:
        raise SystemExit(f'connected to {address}')
try:
    socket.getaddrinfo('example.com', 443)
except socket.gaierror:
    pass
else:
    raise SystemExit('found the address of example.com')
" || fail "the database, update or scanner has a way to the internet"

published=$(docker ps --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" \
  --format '{{.Ports}}')
if echo "$published" | grep -q -- '->5432'; then
  fail "the database can be reached from outside the app"
fi
if echo "$published" | grep -q '0\.0\.0\.0:'; then
  fail "the app can be reached from other computers"
fi

# One journey runs the command of "make help-scan". Its container finds the server on this network.
export FACE_IMAGE="${FACE_IMAGE:-face:local}"
export HELP_SCAN_NETWORK="${COMPOSE_PROJECT_NAME}_outside" HELP_SCAN_REACH=server:8080
(cd ../web && FACE_ADDRESS="$address" pnpm test:journeys "$@") || fail "a journey does not work"

tried=$(attempts)
[ -z "$tried" ] || fail "a container tried to reach something outside the app"

# The watcher must still be there, and notice every container. Otherwise its silence means nothing.
for service in database server scanner; do
  try_outside exec -T "$service" &
done
try_outside run --rm --no-deps -T update &
wait
for service in database update server scanner; do
  for what in "sent something to 198.51.100.7 port 9" "asked for the address of 'test.invalid'"; do
    attempts | grep -q "$service $what" || fail "nobody noticed that the $service $what"
  done
done

echo "The app starts and works, and nothing tried to reach the outside"
