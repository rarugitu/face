#!/bin/sh
# Builds Face on this computer, copies it to the Pi and starts it there: deploy.sh user@pi
# This computer needs Docker and ssh, and the Pi needs k3s. See docs/PI.md.
# For tests: HOME_FOLDER is another folder like "example", FACE_IMAGE another name for the image
# here, NEWEST=no uses the base images that are here already, and BUILD_OPTIONS go to "docker build".
set -eu
cd "$(dirname "$0")"

pi=${1:-}
settings=${HOME_FOLDER:-mine}
image=${FACE_IMAGE:-face:pi}
postgres=pgvector/pgvector:pg18-trixie # the same as in ../compose.yaml

say() { echo "==> $1"; }

fail() {
  echo "Failed: $1" >&2
  exit 1
}

[ -n "$pi" ] || fail "say where the Pi is, such as: make deploy PI=anna@raspberrypi.local"
[ -e "$settings/kustomization.yaml" ] \
  || fail "there are no settings for your home yet. Copy deploy/k3s/example to deploy/k3s/mine and change it there, see docs/PI.md"

work=$(mktemp -d /tmp/face-deploy.XXXXXX) # a short path, because ssh needs one

# One connection for everything, so that ssh asks for a password only once.
on_pi() {
  ssh -o ControlMaster=auto -o ControlPersist=60 -o "ControlPath=$work/ssh" "$pi" "$@"
}

finish() {
  ssh -o "ControlPath=$work/ssh" -O exit "$pi" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 1' INT TERM

# Everything that can be wrong with the Pi, before the long part.
say "Looking at the Pi"
on_pi true || fail "ssh cannot log in to $pi"
[ "$(on_pi uname -m)" = aarch64 ] || fail "$pi is not a 64-bit ARM computer"
k3s="k3s"
[ "$(on_pi id -u)" = 0 ] || k3s="sudo -n k3s"
on_pi "$k3s --version" >/dev/null \
  || fail "$pi has no k3s, or sudo asks for a password there. See \"Prepare the Pi\" in docs/PI.md"
on_pi "$k3s kubectl get nodes" >/dev/null || fail "k3s does not answer on $pi"

for folder in photos uploads backups; do
  place=/mnt/face/$folder/nas
  # Looking into it connects the NAS, if it is on. A NAS that is off does not stop us.
  on_pi "timeout 60 ls $place" >/dev/null 2>&1 || true
  mounts=$(on_pi "grep ' $place ' /proc/mounts" || true)
  [ -n "$mounts" ] || fail "the Pi does not connect $place. See \"Connect the NAS\" in docs/PI.md"
  # The last line is the NAS itself. "autofs" is the part of Linux that waits for it.
  now=$(echo "$mounts" | tail -n 1)
  case $now in
    *" autofs "*) say "The NAS does not answer for $place now. Going on without it" ;;
    *" ro,"* | *" ro "*) ;;
    *) [ "$folder" != photos ] || fail "the Pi could change your photos. $place must be read-only (ro)" ;;
  esac
done

say "Building Face"
if [ "${NEWEST:-yes}" = yes ]; then # with the newest security updates
  for base in "$postgres" $(awk '$1 == "FROM" && $2 ~ /:/ { print $2 }' ../Dockerfile | sort -u); do
    docker pull --quiet "$base" >/dev/null || docker image inspect "$base" >/dev/null 2>&1 \
      || fail "$base cannot be downloaded"
  done
fi
# Without a note of when it was built, so that the same image keeps the same number.
# shellcheck disable=SC2086 # a list
docker build --quiet --provenance=false ${BUILD_OPTIONS:-} --tag "$image" --file ../Dockerfile ../.. >/dev/null \
  || fail "the image cannot be built. \"docker build --file deploy/Dockerfile .\" shows why"

commit=$(git rev-parse --short=10 HEAD)
[ -z "$(git status --porcelain --untracked-files=no)" ] || commit=$commit-changed

number() {
  docker image inspect --format '{{.Architecture}} {{.Id}}' "$1" \
    | sed -n 's/^arm64 sha256:\(.\{12\}\).*/\1/p'
}
app_number=$(number "$image")
database_number=$(number "$postgres")
[ -n "$app_number" ] || fail "the image of Face is not for ARM64"
[ -n "$database_number" ] || fail "the image of Postgres is not for ARM64"
# With the number, because newer base images change the image without a new commit.
app="face:$commit-$app_number"
database="face-database:$database_number"

is_there() { on_pi "$k3s ctr images ls -q" | grep -qxF "docker.io/library/$1"; }

copy() {
  is_there "$2" && return
  say "Copying $2"
  docker tag "$1" "$2"
  docker save "$2" | on_pi "$k3s ctr images import -" >/dev/null || true
  docker image rm "$2" >/dev/null # only this name
  is_there "$2" || fail "$2 did not arrive. Is the disk of the Pi full?"
  # Otherwise k3s may delete it when the disk gets full, and nobody could download it again.
  on_pi "$k3s ctr images label docker.io/library/$2 io.cri-containerd.pinned=pinned" >/dev/null
}
copy "$postgres" "$database"
copy "$image" "$app"

say "Starting $app"
cp -R base address "$work/"
cp -R "$settings" "$work/home"
cat >"$work/kustomization.yaml" <<END
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: [home]
components: [address]
images:
  - { name: face, newName: docker.io/library/face, newTag: $commit-$app_number }
  - { name: face-database, newName: docker.io/library/face-database, newTag: "$database_number" }
END

kubectl="$k3s kubectl --namespace face"
send() { # runs a command there, in a folder with these files
  # COPYFILE_DISABLE: otherwise a Mac adds files of its own
  COPYFILE_DISABLE=1 tar -C "$work" --exclude ssh -cf - . \
    | on_pi "set -e; folder=\$(mktemp -d); trap 'rm -rf \"\$folder\"' EXIT; cd \"\$folder\"; tar -xf -; $1"
}
send "$k3s kubectl apply --filename base/namespace.yaml" >/dev/null || fail "k3s refuses the namespace"

# Made once, on the Pi, and never shown. "create" cannot overwrite one.
secret=$(on_pi "$kubectl get secret database --ignore-not-found --output name") \
  || fail "k3s does not say whether there is a password for the database"
if [ -z "$secret" ]; then
  volume=$(on_pi "$kubectl get pvc database-database-0 --ignore-not-found --output name") \
    || fail "k3s does not say whether there is a database"
  [ -z "$volume" ] \
    || fail "there is a database, but its password is gone: the Secret \"database\" in the namespace \"face\""
  on_pi "head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' \
    | $kubectl create secret generic database --from-file=password=/dev/stdin" >/dev/null \
    || fail "the password for the database cannot be stored"
fi

# First without changing anything, so that a mistake in the settings does not stop a running Face.
send "$k3s kubectl apply --dry-run=server --kustomize ." >/dev/null \
  || fail "k3s refuses these settings, and nothing has changed. If it does not know a kind, cert-manager (Certificate) or Traefik (IngressRoute) is missing"
send "$k3s kubectl apply --kustomize ." >/dev/null || fail "k3s did not take all of the settings"

explain() {
  {
    echo "--- What runs"
    on_pi "$kubectl get pods --output wide"
    echo "--- Warnings"
    on_pi "$kubectl get events --field-selector type=Warning --sort-by .lastTimestamp | tail -n 10"
    for part in "$@"; do
      echo "--- The last lines of $part"
      on_pi "$kubectl logs $part --all-containers --tail 15"
    done
  } >&2 || true
}
for part in statefulset/database deployment/server deployment/scanner; do
  on_pi "$kubectl rollout status $part --timeout 10m" >/dev/null || {
    explain "$part"
    fail "$part did not start"
  }
done

on_pi "$kubectl wait certificate/website --for condition=Ready --timeout 3m" >/dev/null || {
  on_pi "$kubectl describe certificate website | tail -n 15" >&2 || true
  fail "Face runs, but cert-manager has no certificate for it yet"
}

# Asked again in the containers. When somebody makes the folder read-only later, that does not reach
# those that run already.
for part in server scanner; do
  mounts=$(on_pi "$kubectl exec deployment/$part -- grep ' /photos/nas ' /proc/mounts" || true)
  case $(echo "$mounts" | tail -n 1) in
    "" | *" autofs "* | *" ro,"* | *" ro "*) ;;
    *) fail "Face runs, but the $part could change your photos. Restart the Pi, and run this again" ;;
  esac
done

# This depends on how the Linux of the Pi was built.
on_pi "$kubectl exec deployment/server --container server -- python -c \
  'from face.confined import leave_others_alone as leave; raise SystemExit(not leave())'" \
  >/dev/null 2>&1 \
  || say "Note: this Linux has no Landlock, one of several protections against harmful photos"

# Only after everything works. A running container keeps its image anyway.
for old in $(on_pi "$k3s ctr images ls -q" | grep -E '^docker\.io/library/face(-database)?:'); do
  case $old in
    "docker.io/library/$app" | "docker.io/library/$database") ;;
    *) on_pi "$k3s ctr images rm $old" >/dev/null || true ;;
  esac
done

address=$(on_pi "$kubectl get ingressroute website --output jsonpath='{.spec.routes[0].match}'" \
  | cut -d '`' -f 2)
say "Face runs at https://$address"
