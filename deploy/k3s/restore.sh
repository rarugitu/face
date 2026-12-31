#!/bin/sh
# Restores a nightly backup on the Pi: restore.sh user@pi [file]. Without a file, it lists them.
# This computer needs only ssh. The work is done by server/src/face/backup.py, in a pod of its own.
# In a script, where nobody can answer the question, REPLACE=yes replaces the library without it.
set -eu
cd "$(dirname "$0")"

pi=${1:-}
file=${2:-}

fail() {
  echo "$1" >&2
  exit 1
}

[ -n "$pi" ] || fail "Say where the Pi is, such as: make restore-pi PI=anna@raspberrypi.local"
file=${file##*/} # the folder is always the one on the NAS
case $file in
  "" | face-nightly-????-??-??-??????-utc.tar) ;;
  *) fail "This is not the name of a nightly backup: $file" ;;
esac
case $file in *[!a-z0-9.-]*) fail "This is not the name of a nightly backup." ;; esac

work=$(mktemp -d /tmp/face-restore.XXXXXX) # a short path, because ssh needs one
on_pi() {
  ssh -o ControlMaster=auto -o ControlPersist=60 -o "ControlPath=$work/ssh" "$pi" "$@"
}

suspended=
stopped=no
start_app() {
  on_pi "$kubectl scale deployment/server deployment/scanner --replicas 1" </dev/null >/dev/null \
    || return 1
  stopped=no
}
clean_up() {
  # First, so that nothing goes on restoring while Face starts.
  on_pi "$kubectl delete pod restore --ignore-not-found --timeout 1m" </dev/null >/dev/null 2>&1 || true
  [ $stopped = no ] || start_app \
    || echo "Face is still stopped. Run \"make deploy PI=$pi\" to start it." >&2
  if [ -n "$suspended" ]; then
    pause "$suspended" || echo "Nightly backups are still off. \"make deploy PI=$pi\" helps." >&2
  fi
  ssh -o "ControlPath=$work/ssh" -O exit "$pi" >/dev/null 2>&1 || true
  rm -rf "$work"
}
pause() { # true or false
  on_pi "$kubectl patch cronjob backup --patch '{\"spec\":{\"suspend\":$1}}'" </dev/null >/dev/null
}

on_pi true </dev/null || fail "ssh cannot log in to $pi"
k3s="k3s"
[ "$(on_pi id -u </dev/null)" = 0 ] || k3s="sudo -n k3s"
kubectl="$k3s kubectl --namespace face"
image=$(on_pi "$kubectl get deployment server --output jsonpath='{.spec.template.spec.containers[0].image}'" </dev/null) \
  || fail "Face is not on $pi yet. Run \"make deploy PI=$pi\" first"
trap clean_up EXIT
trap 'exit 1' HUP INT TERM

# Whatever this runs gets nothing from the keyboard.
tool() { on_pi "$kubectl exec restore -- sh -c '$1'" </dev/null; }

on_pi "$kubectl delete pod restore --ignore-not-found" </dev/null >/dev/null
sed "s|image: face .*|image: $image|" restore/pod.yaml | on_pi "$kubectl create --filename -" >/dev/null \
  || fail "k3s cannot start what restores backups."
on_pi "$kubectl wait pod/restore --for condition=Ready --timeout 2m" </dev/null >/dev/null \
  || fail "What restores backups does not start."

backups=$(tool "face-nightly-backup --list") || fail "Nothing was changed."
[ -n "$backups" ] || fail "There are no nightly backups on the NAS."
if [ -z "$file" ]; then
  echo "These backups are on the NAS, the latest first. The times in their names are in UTC."
  echo "$backups" | sed 's/^/  /'
  echo "To restore one: make restore-pi PI=$pi FILE=$(echo "$backups" | head -n 1)"
  exit 0
fi
echo "$backups" | grep -qxF "$file" || fail "There is no backup $file on the NAS."

echo "Checking the backup."
tool "face-backup check </backups/nas/$file" || fail "Nothing was changed."
held=$(tool "face-backup library --only-database") || fail "Nothing was changed."
replace=
if [ -n "$held" ]; then
  echo
  echo "There is a library on the Pi already. It holds:"
  echo "  $held"
  echo "The backup replaces all names, answers and accounts, and those from after it are lost."
  echo "No photo is deleted. Uploads from after the backup stay in the library, without names."
  if [ "${REPLACE:-}" != yes ]; then
    [ -t 0 ] || fail "Nothing was changed. To replace the library without a question, add REPLACE=yes"
    printf 'Type "yes" to replace it: '
    read -r answer || answer=
    [ "$answer" = yes ] || fail "Nothing was changed."
  fi
  replace=--replace
fi

[ -z "$(on_pi "$kubectl get jobs --selector app=backup --output jsonpath='{.items[*].status.active}'" </dev/null)" ] \
  || fail "A backup is running right now, and nothing was changed. Try again in a few minutes."
echo "Restoring. Face is off meanwhile."
before=$(on_pi "$kubectl get cronjob backup --output jsonpath='{.spec.suspend}'" </dev/null)
suspended=${before:-false}
pause true || fail "k3s cannot pause the nightly backups. Nothing was changed."
stopped=yes
on_pi "$kubectl scale deployment/server deployment/scanner --replicas 0" </dev/null >/dev/null \
  || fail "Face cannot be stopped. Nothing was changed."
on_pi "$kubectl wait pod --selector 'app in (server, scanner)' --for delete --timeout 3m" </dev/null >/dev/null \
  || fail "Face does not stop. Nothing was changed."
tool "face-backup restore $replace </backups/nas/$file >/dev/null" || fail "The backup was not restored."
start_app || fail "The backup is restored, but Face does not start. Run \"make deploy PI=$pi\"."
for part in server scanner; do
  on_pi "$kubectl rollout status deployment/$part --timeout 5m" </dev/null >/dev/null \
    || fail "The backup is restored, but the $part does not start. Run \"make deploy PI=$pi\"."
done
echo "The backup is restored, and Face is running. Everyone has to log in again. The first account"
echo "has the password from the time of the backup. Missing previews are made again, which can take"
echo "hours for many photos. Face can be used meanwhile."
