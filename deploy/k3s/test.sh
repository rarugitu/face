#!/bin/sh
# Starts a k3s of its own in Docker, deploys Face to it as if it was the Pi, and tries it out.
# The NAS is a few disks that this script connects and disconnects. Real SMB and ./pi/face-nas are not
# part of the test.
# With little space for Docker, TEST_DISK can name a file with an empty ext4 file system for k3s.
set -eu
cd "$(dirname "$0")"

name=face-k3s-test
k3s_image=${K3S_IMAGE:-rancher/k3s:v1.34.3-k3s1}
export FACE_IMAGE=face-k3s-test:local
# The kind Certificate, from cert-manager v1.19.2
certificates=https://raw.githubusercontent.com/cert-manager/cert-manager/v1.19.2/deploy/crds/cert-manager.io_certificates.yaml
certificates_sha256=7c99af3441710ffb4c0988c87a36a1448b293d4c99bf4e5ca8d3adbfc1f63b3e

work=$(mktemp -d /tmp/face-k3s-test.XXXXXX)

clean_up() {
  docker rm --force --volumes "$name" "$name-second" "$name-outside" "$name-client" "$name-store" >/dev/null 2>&1 || true
  docker volume rm "$name" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
  docker image rm "$FACE_IMAGE" ${store:+"$store/face-database:latest"} >/dev/null 2>&1 || true
  rm -rf "$work"
}

on_node() { docker exec -i "$name" sh -ec "$1"; }
kubectl() { docker exec -i "$name" kubectl --namespace face "$@"; }
apply() { docker exec -i "$name" kubectl apply "$@" --filename - >/dev/null; }
step() { echo "--- $1 ($(($(date +%s) - started)) s)"; }

fail() {
  echo "Failed: $1" >&2
  {
    kubectl get pods --all-namespaces --output wide
    kubectl get events --field-selector type=Warning --sort-by .lastTimestamp | tail -n 15
    for part in server scanner; do kubectl logs "deployment/$part" --all-containers --tail 20; done
  } </dev/null >&2 || true
  exit 1
}

finish() {
  [ -z "$certificates_come" ] || kill "$certificates_come" 2>/dev/null || true
  [ "${KEEP:-no}" = yes ] || clean_up # KEEP=yes leaves it running, to look into it
}
certificates_come=
trap finish EXIT
trap 'exit 1' INT TERM
started=$(date +%s)
clean_up
mkdir -p "$work/bin" "$work/certificate" "$work/home"

step "Starting k3s"
docker network create "$name" >/dev/null
# The settings of a proxy and its certificates count here too, if this computer needs them. What
# stays between the parts of k3s does not go through the proxy.
trust=/etc/ssl/certs/ca-certificates.crt
export NO_PROXY="${NO_PROXY:-localhost},127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.svc,.cluster.local,$name"
export K3S_TOKEN=test
set -- --env HTTP_PROXY --env HTTPS_PROXY --env NO_PROXY --env K3S_TOKEN
[ -z "${HTTPS_PROXY:-}" ] || [ ! -e "$trust" ] || set -- "$@" --volume "$trust:$trust:ro"
[ -z "${TEST_DISK:-}" ] || set -- "$@" --volume "$TEST_DISK:/disk.img"
# As systemd does it on the Pi, "rshared" passes on to the containers what is connected later. The
# lines about "cgroup" let k3s limit its containers: that needs a group without processes in it.
# Some computers hide the messages of Linux (kmsg) from Docker, and k3s wants to read them. Others
# lack a part of Linux (nft_limit) without which k3s quietly ignores all network policies, unless it
# uses the older "legacy" way.
start_node() { # the container, its name in k3s, and options for Docker. The rest is for "k3s".
  container=$1
  host=$2
  shift 2
  docker run --detach --name "$container" --hostname "$host" --network "$name" --privileged \
    --tmpfs /run --tmpfs /var/run --tmpfs /nas:mode=755 "$@" >/dev/null
}
# shellcheck disable=SC2016 # meant for the shell there
start_k3s='
    mount --make-rshared /
    mkdir -p /sys/fs/cgroup/init
    for process in $(cat /sys/fs/cgroup/cgroup.procs); do
      echo "$process" >/sys/fs/cgroup/init/cgroup.procs || true
    done 2>/dev/null
    [ -e /dev/kmsg ] || ln -s /dev/null /dev/kmsg
    if [ -e /disk.img ]; then
      mount -o loop /disk.img /var/lib/rancher/k3s
      mkdir -p /var/lib/rancher/k3s/kubelet /var/lib/kubelet
      mount --bind /var/lib/rancher/k3s/kubelet /var/lib/kubelet
    fi
    iptables-nft --new-chain test
    iptables-nft --append test --match limit --limit 10/m 2>/dev/null \
      || xtables-set-mode.sh --mode legacy
    iptables-nft --flush test; iptables-nft --delete-chain test
    exec k3s "$@" --kubelet-arg "eviction-hard=nodefs.available<1%,imagefs.available<1%"'
start_node "$name" pi --volume "$name:/var/lib/rancher/k3s" "$@" \
  --entrypoint sh "$k3s_image" -c "$start_k3s" k3s server --disable metrics-server
address=$(docker inspect --format "{{(index .NetworkSettings.Networks \"$name\").IPAddress}}" "$name")

# The NAS. Its folders are on disks of their own, as with SMB. Those with photos are read-only from the
# first moment, which only "overlay" can do here. Making them read-only a moment later would count for
# the Pi, but not for the containers.
photos=/mnt/face/photos/nas
connect() { # a folder on the NAS, and its name in Face
  on_node "mkdir -p '$photos/$2' && mount -t overlay -o ro,lowerdir=/nas/$1:/nas/empty overlay '$photos/$2'"
}
turn_nas_on() {
  connect family Family
  connect anna "Zdjęcia Anny"
  on_node 'mount --bind /nas/uploads /mnt/face/uploads/nas
    mount --bind /nas/backups /mnt/face/backups/nas'
}
turn_nas_off() { on_node "umount $photos/Family '$photos/Zdjęcia Anny' /mnt/face/uploads/nas /mnt/face/backups/nas"; }
# shellcheck disable=SC2016 # meant for the shell there
on_node 'umask 022; mkdir -p /mnt/face/photos/nas /mnt/face/uploads/nas /mnt/face/backups/nas /nas/empty
  for folder in family anna uploads backups; do
    mkdir /nas/$folder; mount -t tmpfs $folder /nas/$folder
    chmod 777 /nas/$folder # even if the NAS would let Face change the photos
  done'
on_node 'cat >/nas/family/one.heic' <../../server/tests/fixtures/rotated.heic
on_node 'mkdir /nas/anna/2023; cat >/nas/anna/2023/two.jpg' <../../server/tests/fixtures/astronaut.jpg
turn_nas_on

wait_for() { # what, a command
  tries=0
  what=$1
  shift
  until "$@" >/dev/null 2>&1 </dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 240 ] || {
      docker logs "$name" 2>&1 | grep -E "level=(error|fatal)" | tail -n 10 >&2
      fail "$what did not start"
    }
    sleep 1
  done
}
wait_for k3s kubectl get serviceaccount default --namespace default

# iam.example.com is the same computer, as in a home where iam runs in the same k3s.
apply <<END
apiVersion: v1
kind: ConfigMap
metadata: { name: coredns-custom, namespace: kube-system }
data:
  test.server: |
    example.com {
      hosts {
        $address iam.example.com
      }
    }
END

curl --fail --silent --show-error --location --max-time 60 --output "$work/certificates.yaml" \
  "$certificates" || fail "cannot download $certificates"
sum=$(openssl dgst -sha256 "$work/certificates.yaml")
[ "${sum##* }" = "$certificates_sha256" ] || fail "$certificates has changed"
apply --server-side <"$work/certificates.yaml"

wait_for Traefik kubectl rollout status deployment/traefik --namespace kube-system --timeout 1s

step "Deploying"
cp example/* "$work/home/"
cat >>"$work/home/kustomization.yaml" <<'END'
  # Only for the test: the server trusts the certificate that the test has made.
  - target: { kind: Deployment, name: server }
    patch: |
      - op: add
        path: /spec/template/spec/volumes/-
        value: { name: trust, configMap: { name: trust } }
      - op: add
        path: /spec/template/spec/containers/0/volumeMounts/-
        value: { name: trust, mountPath: /trust }
      - op: add
        path: /spec/template/spec/containers/0/env/-
        value: { name: SSL_CERT_FILE, value: /trust/tls.crt }
END

openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=Face test" \
  -addext "subjectAltName=DNS:face.example.com,DNS:iam.example.com" \
  -addext "keyUsage=critical,digitalSignature,keyCertSign" \
  -keyout "$work/certificate/tls.key" -out "$work/certificate/tls.crt" 2>/dev/null
chmod 755 "$work" && chmod 644 "$work/certificate"/* # for the client, which is another user
docker cp --quiet "$work/certificate" "$name:/certificate"

# Takes the place of cert-manager, once Face asks for its certificate.
(
  until kubectl get namespace face; do sleep 1; done
  kubectl create secret tls website-certificate \
    --cert /certificate/tls.crt --key /certificate/tls.key
  kubectl create configmap trust --from-file /certificate/tls.crt
  until kubectl patch certificate website --subresource status --type merge --patch \
    '{"status":{"conditions":[{"type":"Ready","status":"True","reason":"Test","message":"","lastTransitionTime":"2026-01-01T00:00:00Z"}]}}'; do
    sleep 1
  done
) >/dev/null 2>&1 </dev/null &
certificates_come=$!

# In this image, k3s leaves out these two commands, because they are programs of their own.
on_node 'mkdir -p /usr/local/bin; cat >/usr/local/bin/k3s; chmod +x /usr/local/bin/k3s' <<'END'
#!/bin/sh
case $1 in
  kubectl | ctr) exec "$@" ;;
  *) exec /bin/k3s "$@" ;;
esac
END

# Takes the place of ssh: drops its options and the name of the Pi.
cat >"$work/bin/ssh" <<END
#!/bin/sh
while [ "\$1" = -o ]; do shift 2; done
[ "\$1" != -O ] || exit 0
[ "\$1" = owner@pi ] || exit 255
shift
exec docker exec -i $name sh -c "\$*"
END
chmod +x "$work/bin/ssh"

deploy() { PATH="$work/bin:$PATH" HOME_FOLDER="$work/home" NEWEST=no ./deploy.sh owner@pi; }
refuses() { # what it says, before it changes anything
  if deploy >"$work/said" 2>&1; then fail "it should have refused: $1"; fi
  grep -qF "$1" "$work/said" || { cat "$work/said" >&2; fail "it does not say: $1"; }
}
on_node "mount --bind /nas/anna $photos/Family"
refuses "\"Family\" must be read-only"
on_node "umount $photos/Family && mkdir $photos/Never"
refuses "does not connect \"Never\""
on_node "rmdir $photos/Never && umount /mnt/face/uploads/nas"
refuses "does not connect /mnt/face/uploads/nas"
on_node 'mount --bind /nas/uploads /mnt/face/uploads/nas; umount /mnt/face/backups/nas'
refuses "does not connect /mnt/face/backups/nas"
on_node 'mount --bind /nas/backups /mnt/face/backups/nas'
apply <<END
{ apiVersion: storage.k8s.io/v1, kind: StorageClass, metadata: { name: face-ssd }, provisioner: other }
END
refuses "k3s has a storageclass/face-ssd that is not from here"
kubectl delete storageclass face-ssd >/dev/null
# Another computer in the same k3s, with nothing to do and no images. k3s would like to use that one.
start_node "$name-second" pi-2 --env HTTP_PROXY --env HTTPS_PROXY --env NO_PROXY --env K3S_TOKEN \
  --env "K3S_URL=https://$name:6443" --entrypoint sh "$k3s_image" -c "$start_k3s" k3s agent
wait_for "the second computer" kubectl get node pi-2
kubectl wait node/pi-2 --for condition=Ready --timeout 120s >/dev/null
# As if Face had been started there before
apply <<END
apiVersion: v1
kind: PersistentVolume
metadata: { name: elsewhere }
spec:
  storageClassName: face-ssd
  accessModes: [ReadWriteOnce]
  capacity: { storage: 20Gi }
  claimRef: { namespace: default, name: elsewhere }
  local: { path: /tmp }
  nodeAffinity:
    required:
      nodeSelectorTerms:
        - matchExpressions: [{ key: kubernetes.io/hostname, operator: In, values: [pi-2] }]
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: elsewhere, namespace: default }
spec:
  storageClassName: face-ssd
  accessModes: [ReadWriteOnce]
  resources: { requests: { storage: 20Gi } }
END
wait_for "the volume" sh -c "docker exec $name kubectl get pv elsewhere | grep -q Bound"
refuses "Face has its library on pi-2, and not on pi"
kubectl delete pvc elsewhere --namespace default >/dev/null
kubectl delete pv elsewhere >/dev/null
# Without any photos at first. Their folders come while Face is running.
on_node "umount $photos/Family '$photos/Zdjęcia Anny' && rmdir $photos/*"
deploy >"$work/said" || { cat "$work/said"; fail "the first start does not work"; }
cat "$work/said"
grep -q "No folder with photos" "$work/said" || fail "it does not say that there are no photos"
connect family Family
connect anna "Zdjęcia Anny"
[ "$(kubectl get pods --output jsonpath='{.items[*].spec.nodeName}' | tr ' ' '\n' | sort -u)" = pi ] \
  || fail "a part of Face runs on the other computer"
docker rm --force --volumes "$name-second" >/dev/null
kubectl delete node pi-2 >/dev/null
[ "$(kubectl get secret database --output jsonpath='{.data.password}' | wc -c | tr -d ' ')" = 64 ] \
  || fail "the database has no random password"
password=$(kubectl get secret database --output jsonpath='{.data.password}')
image=$(kubectl get deployment server --output jsonpath='{.spec.template.spec.containers[0].image}')
kubectl get certificate website --output jsonpath='{.spec.dnsNames[0]} {.spec.issuerRef.name}' \
  | grep -qx 'face.example.com letsencrypt' || fail "the certificate is for something else"

# iam, in the same k3s and behind the same Traefik. It also shows what a container can reach when
# there is no network policy.
kubectl create namespace iam >/dev/null
kubectl create secret tls iam --namespace iam \
  --cert /certificate/tls.crt --key /certificate/tls.key >/dev/null
kubectl create configmap iam --namespace iam --from-file fake_iam.py=/dev/stdin \
  <../../server/tests/fake_iam.py >/dev/null
apply <<END
apiVersion: apps/v1
kind: Deployment
metadata: { name: iam, namespace: iam }
spec:
  selector: { matchLabels: { app: iam } }
  template:
    metadata: { labels: { app: iam } }
    spec:
      containers:
        - name: iam
          image: $image
          imagePullPolicy: Never
          command: [python, /iam/fake_iam.py, "8000", "https://iam.example.com"]
          volumeMounts: [{ name: iam, mountPath: /iam }]
      volumes: [{ name: iam, configMap: { name: iam } }]
---
apiVersion: v1
kind: Service
metadata: { name: iam, namespace: iam }
spec: { selector: { app: iam }, ports: [{ port: 8000 }] }
---
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata: { name: iam, namespace: iam }
spec:
  entryPoints: [websecure]
  routes: [{ kind: Rule, match: Host(\`iam.example.com\`), services: [{ name: iam, port: 8000 }] }]
  tls: { secretName: iam }
END
kubectl rollout status deployment/iam --namespace iam --timeout 60s >/dev/null || fail "no iam"
wait_for "the way from the server to iam" kubectl exec deployment/server -- python -c \
  "from urllib.request import urlopen as u; u('https://iam.example.com/jwks.json', timeout=3)"

client() {
  docker run --rm --interactive --name "$name-client" --network "$name" \
    --add-host "face.example.com:$address" --add-host "iam.example.com:$address" \
    --volume "$PWD/test_client.py:/test_client.py:ro" \
    --volume "$PWD/../../server/tests/fixtures:/fixtures:ro" \
    --volume "$work/certificate:/certificate:ro" \
    "$FACE_IMAGE" python /test_client.py "$1"
}

step "Setup, logging in, a photo from the NAS and an upload"
client start || fail "using it does not work"
# The only one so far, in the folder of its year and month
on_node 'cat /nas/uploads/uploads/[0-9][0-9][0-9][0-9]/[0-9][0-9]/*.jpg' | cmp -s - ../../server/tests/fixtures/astronaut.jpg \
  || fail "the upload is not on the NAS"
on_node 'cd /var/lib/rancher/k3s/storage && ls */previews/*/*.jpg */*previews*/previews/*/*.jpg 2>/dev/null' \
  | grep -q . || fail "the previews are not on the SSD"
on_node 'find /nas -name previews' | grep . && fail "previews are on the NAS"

step "What each container can do"
# As in ../smoke-test.sh: what someone could do who gets control of a container.
# shellcheck disable=SC2016 # meant for the shell in the container
limits='
  for process in 1 self; do
    grep -q "^NoNewPrivs:[[:space:]]*1$" /proc/$process/status || echo "can get new rights"
    grep -q "^Seccomp:[[:space:]]*2$" /proc/$process/status || echo "can use all of Linux"
    grep "^Cap.*:.*[1-9a-f]" /proc/$process/status
    grep "^Uid:.*[[:space:]]0[[:space:]]" /proc/$process/status
  done
  [ ! -e /var/run/secrets/kubernetes.io ] || echo "can talk to k3s"
  find / -path /proc -prune -o "(" -type d -o -type f ")" -writable -print -prune 2>/dev/null | sort
'
check_limits() { # part, what it may write to
  found=$(kubectl exec "$1" -- sh -c "$limits" </dev/null | tr '\n' ' ')
  [ "$found" = "$2" ] || fail "$1 can do or write more than it should, or less: $found"
}
app_writes="/dev/mqueue /dev/shm /dev/termination-log /storage /tmp"
check_limits statefulset/database \
  "/dev/mqueue /dev/shm /dev/termination-log /run/postgresql /tmp /var/lib/postgresql "
check_limits deployment/server "$app_writes /uploads/nas "
check_limits deployment/scanner "$app_writes /uploads/nas "

check_photos_are_safe() {
  for part in server scanner; do
    kubectl exec -i "deployment/$part" -- python - <<'END' || fail "the $part could change photos"
import errno, pathlib
assert (photos := pathlib.Path('/photos/nas/Family')) and (photos / 'one.heic').read_bytes()
for change in (
    lambda: (photos / 'new').touch(),
    lambda: (photos / 'one.heic').open('ab'),
    lambda: (photos / 'one.heic').unlink(),
):
    try:
        change()
    except OSError as error:
        assert error.errno == errno.EROFS, error
    else:
        raise SystemExit('written')
END
  done
}
check_photos_are_safe

kubectl exec -i deployment/server -- python - <<'END' || fail "photo processes cannot limit themselves"
import os, pathlib
from face.confined import leave_no_trace, leave_others_alone, let_others_go_first
let_others_go_first()
leave_no_trace()
assert leave_others_alone(), 'no Landlock'
assert os.nice(0) >= 10
assert pathlib.Path('/proc/self/oom_score_adj').read_text().strip() == '1000'
END

# "restricted" also refuses whatever else someone starts in this namespace.
if kubectl run root --image "$image" --image-pull-policy Never >/dev/null 2>&1; then
  fail "a container without limits can start"
fi

step "Who can reach whom"
docker run --detach --name "$name-outside" --network "$name" --user root "$FACE_IMAGE" \
  sh -c 'python -m http.server 8443 & exec python -m http.server 443' >/dev/null
outside=$(docker inspect --format \
  "{{(index .NetworkSettings.Networks \"$name\").IPAddress}}" "$name-outside")
of_service() { kubectl get service "$1" --namespace "$2" --output jsonpath='{.spec.clusterIP}'; }
k3s_api=$(of_service kubernetes default)
names=$(of_service kube-dns kube-system)
traefik=$(of_service traefik kube-system)
server=$(of_service server face)
database=$(of_service database face)
everything="$outside:443 $outside:8443 $address:6443 $address:10250 $k3s_api:443 $names:53 $traefik:443 $address:443 $server:8080 $database:5432"

# Prints those of the given places that answer. In bash, because the database has no Python.
# shellcheck disable=SC2016 # meant for the shell in the container
reach='for place in "$@"; do
  if timeout 3 bash -c "exec 3<>/dev/tcp/${place%:*}/${place#*:}" 2>/dev/null; then echo "$place"; fi
done'
check_reach() { # namespace, part, all that it may reach
  # k3s takes a moment to apply a new rule.
  for _ in 1 2 3; do
    # shellcheck disable=SC2086 # a list
    found=$(kubectl exec --namespace "$1" "$2" -- bash -c "$reach" bash $everything </dev/null | tr '\n' ' ')
    [ "$found" != "$3" ] || return 0
    sleep 3
  done
  fail "$2 can reach other places than it should, or fewer: $found"
}
# Without a policy, all of it answers. Otherwise the silence below would mean nothing. The server
# and the database refuse even that one.
check_reach iam deployment/iam "$outside:443 $outside:8443 $address:6443 $address:10250 $k3s_api:443 $names:53 $traefik:443 $address:443 "
check_reach face statefulset/database ""
check_reach face deployment/scanner "$database:5432 "
check_reach face deployment/server "$names:53 $traefik:443 $address:443 $database:5432 "
kubectl exec deployment/scanner -- timeout 5 getent hosts iam.example.com </dev/null >/dev/null 2>&1 \
  && fail "the scanner can ask for names"

# The other way to connect iam, on another computer.
sed "s/192\.0\.2\.20/$outside/" example/iam-elsewhere.yaml | apply --namespace face
check_reach face deployment/server "$outside:443 $names:53 $database:5432 "
apply --namespace face <example/iam-in-this-cluster.yaml

step "Memory"
total=0
for part in statefulset/database deployment/server deployment/scanner; do
  limit=$(kubectl exec "$part" -- cat /sys/fs/cgroup/memory.max </dev/null)
  echo "$part may use $((limit / 1024 / 1024)) MiB"
  total=$((total + limit))
done
[ "$total" -lt 4000000000 ] || fail "together they may use $total bytes, which is not under 4 GB"
[ "$(kubectl exec deployment/server -- cat /sys/fs/cgroup/memory.oom.group </dev/null)" = 1 ] \
  || echo "Note: k3s no longer stops a whole container that runs out of memory"
client memory || fail "large photos do not work"
show_most_memory() {
  most=$(kubectl exec "deployment/$1" -- cat /sys/fs/cgroup/memory.peak </dev/null)
  echo "The $1 has used up to $((most / 1024 / 1024)) MiB, with files that Linux keeps in memory"
}
show_most_memory server

# Which containers run, and how often each was started again
pods() {
  kubectl get pods --output \
    jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.containerStatuses[0].restartCount}{"\n"}{end}'
}
before=$(pods)
echo "$before" | grep -qv ' 0$' && fail "something had to start again: $before"

step "The NAS goes away and comes back"
turn_nas_off
client make-too-large | on_node 'cat >/nas/family/too-large.jpg'
client nas-is-off || fail "Face does not work without the NAS"
for folder in /photos/nas /photos/nas/Family /uploads/nas; do
  kubectl exec deployment/server -- sh -c "! touch $folder/lost 2>/dev/null" </dev/null \
    || fail "Face can write to $folder, below the NAS"
done
turn_nas_on
client nas-is-on || fail "Face does not see that the NAS is back"
check_photos_are_safe
[ "$(pods)" = "$before" ] || fail "something had to start again: $(pods)"

step "One folder goes away and comes back, and another is never connected"
on_node "umount '$photos/Zdjęcia Anny'; mkdir $photos/Never"
client make-small | on_node 'cat >/nas/family/new.jpg'
client one-is-off || fail "a folder that is off is not handled for itself"
connect anna "Zdjęcia Anny"
on_node "rmdir $photos/Never"
client nas-is-on || fail "Face does not see that the folder is back"
[ "$(pods)" = "$before" ] || fail "something had to start again: $(pods)"

step "Starting without the NAS"
turn_nas_off
kubectl delete pod --selector 'app in (server, scanner)' >/dev/null
for part in server scanner; do
  kubectl rollout status "deployment/$part" --timeout 120s >/dev/null \
    || fail "the $part does not start without the NAS"
done
client nas-is-off || fail "Face does not work without the NAS"
before=$(pods)
turn_nas_on
client nas-is-on || fail "Face does not see that the NAS is back"
client scanned || fail "not everything was scanned"
[ "$(pods)" = "$before" ] || fail "something had to start again: $(pods)"
show_most_memory scanner

step "Nightly backups"
for part in server scanner; do
  kubectl exec "deployment/$part" -- sh -c '[ ! -e /backups ] && ! grep -i backup /proc/mounts' </dev/null \
    || fail "the $part can see the backups"
done
[ "$(kubectl get cronjob backup --output jsonpath='{.spec.schedule} {.spec.timeZone} {.spec.suspend}')" = "30 7 * * * Europe/Berlin false" ] \
  || fail "there is no backup each night"

job_by_hand() { # name, changes for sed. Does not wait long for the NAS, and does not try again.
  kubectl create job "$1" --from cronjob/backup --dry-run=client --output yaml </dev/null \
    | sed -e 's/--wait=600/--wait=5/; s/backoffLimit: 2/backoffLimit: 0/' -e "$2" \
    | apply --namespace face
}
backup_by_hand() { # name, complete or failed
  job_by_hand "$1" ""
  kubectl wait "job/$1" --for "condition=$2" --timeout 120s </dev/null >/dev/null || {
    kubectl logs "job/$1" </dev/null >&2 || true
    fail "the backup $1 is not $2"
  }
}
backups() { on_node 'ls -A /nas/backups'; }

# The same pod, but asleep, to look around in it
job_by_hand look 's/- face-nightly-backup/- sleep/; s/- --wait=.*/- "300"/'
wait_for "the pod for backups" kubectl exec job/look -- true
check_limits job/look "/backups/nas /dev/mqueue /dev/shm /dev/termination-log /tmp "
check_reach face job/look "$database:5432 "
kubectl delete job look >/dev/null

client name-anna || fail "a face cannot get a name"
backup_by_hand first complete
file=$(backups)
case $file in
  face-nightly-????-??-??-??????-utc.tar) ;;
  *) fail "the NAS holds something else than one backup: $file" ;;
esac
on_node "tar -tf /nas/backups/$file" >"$work/names"
for table in people answers faces photos users; do
  grep -qx "database/$table.gz" "$work/names" || fail "the backup has no $table"
done
grep -qE '^(uploads|previews)/|sessions' "$work/names" && fail "the backup holds too much"
on_node "tar -xOf /nas/backups/$file database/people.gz | gzip -d" | grep -q Anna \
  || fail "the backup does not hold the names"
client backup-is-good || fail "the website does not know about the backup"

turn_nas_off
backup_by_hand without-nas failed
[ -z "$(on_node 'ls -A /mnt/face/backups/nas')" ] || fail "a backup is on the Pi, below the NAS"
kubectl logs job/without-nas </dev/null 2>&1 | grep -q "folder for backups" || fail "the reason is not in the log"
turn_nas_on
[ "$(backups)" = "$file" ] || fail "a failed backup changed the others"
client backup-failed || fail "the website does not warn about the failed backup"

step "Restoring a nightly backup"
restore() { PATH="$work/bin:$PATH" ./restore.sh owner@pi "$@" </dev/null; }
client change-everything || fail "the library cannot be changed"
restore | grep -q "FILE=$file" || fail "the list of backups is wrong"
restore "$file" 2>"$work/refused" && fail "a library was replaced without a question"
grep -q REPLACE=yes "$work/refused" || fail "the refusal does not say what to do: $(cat "$work/refused")"
client is-changed || fail "a refused restore changed something"
# As if the SSD was new
on_node 'rm -r /var/lib/rancher/k3s/storage/*previews*/previews'
REPLACE=yes restore "$file" || fail "the backup cannot be restored"
client is-restored || fail "something is missing after the restore"
[ "$(kubectl get cronjob backup --output jsonpath='{.spec.suspend}')" = false ] || fail "the backups stay off"
kubectl get pod restore >/dev/null 2>&1 && fail "the pod that restores is still there"
backup_by_hand second complete
[ "$(backups | wc -l | tr -d ' ')" = 2 ] || fail "there are not two backups now"

step "A new version"
BUILD_OPTIONS="--label test=2" deploy || fail "a new version does not start"
newer=$(kubectl get deployment server --output jsonpath='{.spec.template.spec.containers[0].image}')
[ "$newer" != "$image" ] || fail "the new version has the same name"
[ "$(kubectl get secret database --output jsonpath='{.data.password}')" = "$password" ] \
  || fail "the password of the database has changed"
client nas-is-on || fail "the new version does not know the old library"

step "A version that was built elsewhere"
# A small image store takes the place of ghcr.io.
docker run --detach --name "$name-store" --publish 127.0.0.1::5000 registry:2 >/dev/null
store=$(docker port "$name-store" 5000/tcp | head -n 1)/test
for try in 1 2 3 4 5 6 7 8 9 10; do
  curl --silent --fail "http://${store%/test}/v2/" >/dev/null && break
  [ "$try" != 10 ] || fail "the image store does not start"
  sleep 1
done
if FROM=$store deploy >"$work/said" 2>&1; then fail "it deployed an image that nobody has built"; fi
grep -q "cannot be downloaded" "$work/said" || fail "it does not say that there is no image"
commit=$(git rev-parse --short=10 HEAD)
echo "FROM $FACE_IMAGE" | docker build --quiet --provenance=false --label test=3 \
  --tag "$store/face:$commit" - >/dev/null
docker tag pgvector/pgvector:pg18-trixie "$store/face-database:latest"
for built in "face:$commit" face-database:latest; do
  docker push --quiet --platform linux/arm64 "$store/$built" >/dev/null || fail "$built cannot be uploaded"
  docker image rm "$store/$built" >/dev/null
done
FROM=$store deploy || fail "the downloaded version does not start"
downloaded=$(kubectl get deployment server --output jsonpath='{.spec.template.spec.containers[0].image}')
[ "$downloaded" != "$newer" ] || fail "the downloaded version does not run"
[ "$(docker image inspect --format '{{.Config.Labels.test}}' "$FACE_IMAGE")" = 3 ] \
  || fail "it did not take the downloaded image"
client nas-is-on || fail "the downloaded version does not know the old library"

step "A folder is taken away for good"
on_node "umount $photos/Family '$photos/Zdjęcia Anny' && rmdir '$photos/Zdjęcia Anny'"
client forget || fail "the photos of a folder that was taken away cannot be removed"

step "Taking Face away again"
cleanup() { PATH="$work/bin:$PATH" ./cleanup.sh owner@pi </dev/null; }
files=$(on_node 'ls /nas/uploads /nas/backups /nas/family')
certificate() { # changes when any of the two is made again
  kubectl get certificate/website secret/website-certificate --output jsonpath='{.items[*].metadata.uid}'
}
first=$(certificate)
cleanup >"$work/said" 2>&1 && fail "Face was deleted without a question"
grep -q DELETE=yes "$work/said" || fail "the refusal does not say what to do: $(cat "$work/said")"
grep -q "accounts, .* people with a name, .* photos" "$work/said" || fail "it does not say what goes: $(cat "$work/said")"
kubectl get deployment server >/dev/null || fail "a refused clean-up deleted something"
DELETE=yes cleanup >"$work/said" || { cat "$work/said"; fail "Face cannot be taken away"; }
grep -q "certificate for face.example.com is still there" "$work/said" || fail "it does not say that the certificate stays"
! kubectl get pv,storageclass --output name | grep -q face || fail "something of Face is left"
left=$(kubectl get all,pvc,networkpolicies,ingressroutes,middlewares,secrets,certificates --output name | sort | tr '\n' ' ')
[ "$left" = "certificate.cert-manager.io/website secret/website-certificate " ] || fail "this is left: $left"
[ "$(certificate)" = "$first" ] || fail "the certificate is not the same any more"
! on_node 'k3s ctr images ls -q' | grep -q library/face || fail "images of Face are left"
kubectl get namespace iam >/dev/null || fail "something that is not from Face is gone"
[ "$(on_node 'ls /nas/uploads /nas/backups /nas/family')" = "$files" ] || fail "something on the NAS has changed"
on_node "test -d '$(sed -n 's/^  on pi: \(.*database.*\)/\1/p' "$work/said")'" || fail "the files of the library are not where it says"
cleanup | grep -q "Only the HTTPS certificate" || fail "it does not notice that only the certificate is left"
[ "$(certificate)" = "$first" ] || fail "the certificate is gone after a second clean-up"

step "Starting again with the old certificate"
on_node "rmdir $photos/Family" # not connected any more
kubectl create configmap trust --from-file /certificate/tls.crt >/dev/null
deploy || fail "Face does not start again after a clean-up"
[ "$(certificate)" = "$first" ] || fail "the old certificate is not used again"
kubectl exec database-0 -- psql --username face --tuples-only --no-align --command "SELECT count(*) FROM users" \
  | grep -qx 0 || fail "the library is not a new one"
CERTIFICATE=delete DELETE=yes cleanup >/dev/null || fail "Face cannot be taken away with its certificate"
! kubectl get namespace,pv,storageclass --output name | grep -q face || fail "something of Face is left"
cleanup | grep -q "nothing of Face" || fail "it does not notice that Face is gone"

step "Done"
echo "Face starts on k3s, works with and without the NAS, and reaches only what it needs"
