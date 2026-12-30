#!/bin/sh
# Backs up and restores the library: "make backup" and "make restore FILE=..." in the main folder.
# Needs only Docker. The work is done by server/src/face/backup.py, inside the app's image.
set -eu
umask 077 # backups hold private photos and names, so only their owner may read them

started_in=$PWD
cd "$(dirname "$0")"
export COMPOSE_FILE="${FACE_COMPOSE_FILE:-compose.yaml}"

fail() {
  echo "$1" >&2
  exit 1
}

full_path() {
  # Some shells leave the ~ in FILE=~/backup.tar as it is.
  # shellcheck disable=SC2088
  case $1 in
    /*) echo "$1" ;;
    "~/"*) echo "$HOME/${1#??}" ;;
    *) echo "$started_in/$1" ;;
  esac
}

# Runs face-backup in a container of its own, on the network without internet access. Without the
# photo folder, which is not needed and may be on a disk that is not connected.
tool() {
  FACE_PHOTO_FOLDER='' docker compose --progress quiet run --rm --no-deps -T update face-backup "$@"
}

is_running() {
  [ -n "$(docker compose ps --status running --quiet "$1")" ]
}

stop_database=no
start_database() {
  is_running database || stop_database=yes
  docker compose --progress quiet up --detach --wait --no-recreate database \
    || fail "The database does not start."
}

part=
start_app=no
clean_up() {
  [ -z "$part" ] || rm -f "$part"
  if [ $start_app = yes ]; then
    docker compose --progress quiet start server scanner || true
  fi
  [ $stop_database = no ] || docker compose --progress quiet stop database
}
trap clean_up EXIT
trap 'exit 1' HUP INT TERM

back_up() {
  folder=$(full_path "$1")
  mkdir -p "$folder" || fail "Cannot create the folder $folder"
  # Only an image that is missing or too old is built, so that a backup works without internet.
  docker run --rm --network none "${FACE_IMAGE:-face:local}" sh -c 'command -v face-backup' \
    >/dev/null 2>&1 </dev/null || docker compose build update
  start_database

  file="$folder/face-backup-$(date +%Y-%m-%d-%H%M%S).tar"
  [ ! -e "$file" ] || fail "There is already a file $file"
  # It gets its real name only when it is complete and has been read again.
  part="$file.part"
  echo "Backing up. The app can stay open."
  tool create >"$part" </dev/null || fail "There is no new backup."
  tool check <"$part" || fail "There is no new backup."
  mv "$part" "$file"
  part=
  echo "Saved and checked: $file ($(du -h "$file" | awk '{ print $1 }'))"
  echo "It holds photos and names, and is not encrypted. The connected photo folder is not in it."
}

restore() {
  [ -n "$1" ] || fail "Say which backup: make restore FILE=path/to/face-backup-....tar"
  file=$(full_path "$1")
  if [ ! -f "$file" ] || [ ! -r "$file" ]; then fail "Cannot read the file $file"; fi
  docker compose build update || fail "Nothing was changed."
  echo "Checking the backup."
  tool check <"$file" || fail "Nothing was changed."
  start_database
  held=$(tool library </dev/null) || fail "Nothing was changed."

  replace=
  if [ -n "$held" ]; then
    echo
    echo "There is a library here already. It holds:"
    echo "  $held"
    echo "The backup replaces all of it, and everything added since that backup is lost."
    echo "To keep it, stop here and run \"make backup\" first."
    if [ "${REPLACE:-}" != yes ]; then
      [ -t 0 ] || fail "Nothing was changed. To replace the library without a question, add REPLACE=yes"
      printf 'Type "yes" to replace it: '
      read -r answer || answer=
      [ "$answer" = yes ] || fail "Nothing was changed."
    fi
    replace=--replace
  fi

  echo "Restoring."
  # Whatever happens from here on, the app runs again afterwards if it does now.
  if is_running server || is_running scanner; then start_app=yes; fi
  docker compose --progress quiet stop server scanner
  # shellcheck disable=SC2086 # nothing at all when it is empty
  tool restore $replace <"$file" >/dev/null || fail "The backup was not restored."
  start_app=no
  stop_database=no
  docker compose --progress quiet up --detach --wait \
    || fail "The backup is restored, but the app does not start. Solve that, then run \"make up\"."
  echo "The backup is restored, and the app is running. Everyone has to log in again,"
  echo "with the password from the time of the backup."
}

docker info >/dev/null 2>&1 || fail "Docker is not running. Start it first."
case ${1:-} in
  backup) back_up "${2:-$HOME/face-backups}" ;;
  restore) restore "${2:-}" ;;
  *) fail "Use: backup.sh backup [folder], or backup.sh restore file" ;;
esac
