#!/bin/sh
# Makes a library in one copy of the app, backs it up while photos are scanned, and restores it into
# another, empty copy with volumes of its own. "use" keeps it away from the real app.
set -eu
cd "$(dirname "$0")"

old=face-backup-test-old
new=face-backup-test-new
export FACE_COMPOSE_FILE=compose.yaml:compose.backup-test.yaml
export COMPOSE_FILE=$FACE_COMPOSE_FILE
export COMPOSE_ENV_FILES=/dev/null # not the settings of the real app
export FACE_IMAGE=face:backup-test
export FACE_DB_PASSWORD=backup-test # the real database would refuse it
export FACE_PHOTO_FOLDER=
unset REPLACE

files=$(mktemp -d)
chmod 755 "$files" # the app runs as a different user
mkdir "$files/photos"
cp ../server/tests/fixtures/astronaut.jpg "$files/photos/"

fail() {
  echo "Failed: $1" >&2
  exit 1
}

# Chooses the copy that all commands after it use, including backup.sh. Then asks Docker Compose
# which project, networks and volumes that means, and stops if a single one is not from this test.
use() {
  case $1 in face-backup-test-*) ;; *) fail "$1 is not a copy for tests" ;; esac
  export COMPOSE_PROJECT_NAME="$1"
  names=$(docker compose config | sed -n 's/^ *name: //p')
  [ "$(echo "$names" | grep -c "^$1")" -ge 5 ] || fail "$1 is not a separate copy"
  if echo "$names" | grep -qv "^$1"; then fail "$1 would use something of another app"; fi
}

# As the user, in the main folder, and without a terminal.
backup() {
  ./backup.sh backup "$files/backups" </dev/null
}
restore() {
  ./backup.sh restore "$1" </dev/null
}

person() {
  docker compose exec -T server python - "$1" <backup-test.py
}

# Directly from the database, without the code that made the backup.
answers() {
  docker compose exec -T database psql --username face --csv --command "
    SELECT a.id, a.face_id, a.person_id, p.name, a.answer, u.name, a.answered_at
    FROM answers a JOIN people p ON p.id = a.person_id JOIN users u ON u.id = a.user_id
    ORDER BY a.id"
}

no_backup_files() {
  [ -z "$(ls "$files/backups")" ]
}

clean_up() {
  code=$?
  for copy in $old $new; do
    use "$copy"
    [ $code = 0 ] || docker compose logs --tail 20 >&2
    docker compose --progress quiet down --volumes --timeout 2
  done
  docker image rm $FACE_IMAGE >/dev/null 2>&1 || true
  rm -r "$files"
}
use $old # before anything is started, and before anything can be removed
use $new
trap clean_up EXIT
trap 'exit 1' HUP INT TERM

use $old
docker compose build update
if backup 2>/dev/null; then fail "an empty library was backed up"; fi
no_backup_files || fail "a failed backup left a file"

FACE_PHOTO_FOLDER="$files/photos" docker compose --progress quiet up --detach --wait
person fill
docker compose --progress quiet stop scanner
person add-more
docker compose --progress quiet start scanner & # now it has work to do during the backup
backup
file=$(ls "$files"/backups/face-backup-????-??-??-??????.tar)
[ "$(ls "$files/backups")" = "$(basename "$file")" ] || fail "there are other files too"
# shellcheck disable=SC2012 # find has no way to print permissions that works on a Mac too
case $(ls -ld "$files/backups" "$file" | cut -c 1-10 | tr '\n' ' ') in
  "drwx------ -rw------- ") ;;
  *) fail "others can read the backup" ;;
esac
person look >"$files/before"
answers >"$files/answers"
docker compose --progress quiet stop --timeout 2

# On another computer, where the photo folder is not connected
use $new
restore "$file"
person look | diff "$files/before" - || fail "something is missing after the restore"
answers | diff "$files/answers" - || fail "an answer is missing after the restore"
grep -q "Anna Testowa" "$files/answers" || fail "the test has no answers"
[ "$(grep -c ^upload "$files/before")" = 12 ] || fail "the test has no uploads"

head -c 400000 "$file" >"$files/half.tar"
if REPLACE=yes restore "$files/half.tar" 2>/dev/null; then fail "half a backup was restored"; fi
if restore "$file" 2>/dev/null; then fail "a library was replaced without a question"; fi
answers | diff "$files/answers" - || fail "a refused restore changed something"
REPLACE=yes restore "$file"
person look | diff "$files/before" - || fail "something is missing after replacing a library"

for copy in $old $new; do
  use "$copy"
  if docker compose logs | grep -q Testow; then fail "people's names are in the logs"; fi
done
echo "Backing up and restoring works"
