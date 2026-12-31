#!/bin/sh
# Takes Face out of k3s again: cleanup.sh user@pi. Then "make deploy" starts from the beginning.
# The NAS stays as it is, and so do the files of the library on the SSD. It says where they are.
# The HTTPS certificate stays too, unless someone says otherwise, and the next "make deploy" uses it
# again: Let's Encrypt gives only 5 in a week for the same address.
# In a script, where nobody can answer questions, DELETE=yes does it without them. Then
# CERTIFICATE=delete also deletes the certificate.
set -eu

pi=${1:-}

fail() {
  echo "Failed: $1" >&2
  exit 1
}

[ -n "$pi" ] || fail "say where the Pi is, such as: make cleanup PI=anna@raspberrypi.local"

work=$(mktemp -d /tmp/face-cleanup.XXXXXX) # a short path, because ssh needs one
on_pi() { # gets nothing from the keyboard
  ssh -o ControlMaster=auto -o ControlPersist=60 -o "ControlPath=$work/ssh" "$pi" "$@" </dev/null
}
finish() {
  ssh -o "ControlPath=$work/ssh" -O exit "$pi" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

on_pi true || fail "ssh cannot log in to $pi"
k3s="k3s"
[ "$(on_pi id -u)" = 0 ] || k3s="sudo -n k3s"
kubectl="$k3s kubectl"
on_pi "$kubectl get nodes" >/dev/null || fail "k3s does not answer on $pi"

# Only what "make deploy" has made, which has this label. The rest belongs to something else.
label=app.kubernetes.io/part-of=face
ours() { # a kind, and more for kubectl
  on_pi "$kubectl get $1 --selector $label --output name" || fail "k3s does not list its $1"
}
namespace=$(ours namespaces)
namespace=$(echo "$namespace" | grep -x namespace/face || true)
if [ -z "$namespace" ] && [ -n "$(on_pi "$kubectl get namespace face --ignore-not-found --output name")" ]; then
  fail "the namespace \"face\" is not from here, so nothing was deleted"
fi
# The library itself. k3s makes these volumes, so they have no label.
library=$(on_pi "$kubectl get pv --output jsonpath='{range .items[?(@.spec.storageClassName==\"face-ssd\")]}{.metadata.name} {.spec.claimRef.namespace} {.spec.nodeAffinity.required.nodeSelectorTerms[0].matchExpressions[0].values[0]} {.spec.local.path}{.spec.hostPath.path}{\"\\n\"}{end}'" \
  | awk '$2 == "face"') || fail "k3s does not list its volumes"
volumes=$(ours pv)
classes=$(ours storageclasses)
others="$volumes $classes"
# Everything in the namespace that "make deploy" and k3s make, except Secrets and what belongs to
# cert-manager. Volumes come last, because they wait for the pods.
kinds=deployments.apps,statefulsets.apps,cronjobs.batch,jobs.batch,pods,services
kinds=$kinds,networkpolicies.networking.k8s.io,ingressroutes.traefik.io,middlewares.traefik.io
kinds=$kinds,persistentvolumeclaims
parts=
certificate=
until_when=
if [ -n "$namespace" ]; then
  parts=$(on_pi "$kubectl --namespace face get $kinds --output name") \
    || fail "k3s does not say what is in the namespace \"face\""
  # Also one that cert-manager is still waiting for. Asking for it again would count again.
  certificate=$(on_pi "$kubectl --namespace face get certificates.cert-manager.io website --ignore-not-found --output jsonpath='{.spec.dnsNames[0]}'") \
    || fail "k3s does not say whether there is a certificate"
  until_when=$(on_pi "$kubectl --namespace face get certificates.cert-manager.io website --ignore-not-found --output jsonpath='{.status.notAfter}'") \
    || fail "k3s does not say how long the certificate is good"
fi

ask_about_certificate() { # sets "keep"
  keep=no
  [ -n "$certificate" ] || return 0
  keep=yes
  [ "${CERTIFICATE:-}" != delete ] || keep=no
  [ -z "${CERTIFICATE:-}${DELETE:-}" ] && [ -t 0 ] || return 0
  echo
  echo "There is an HTTPS certificate for $certificate${until_when:+, good until ${until_when%T*}}."
  echo "If you keep it, the next \"make deploy\" uses it again. That is better in most cases:"
  echo "Let's Encrypt gives only 5 certificates in a week for the same address. After that, Face"
  echo "has no valid HTTPS until it gives one again."
  printf 'Type "delete certificate" to delete it too, or press Enter to keep it: '
  read -r answer || answer=
  [ "$answer" != "delete certificate" ] || keep=no
}

if [ -z "$parts$library$(echo "$others" | tr -d ' \n')" ]; then
  if [ -z "$namespace" ]; then
    echo "There is nothing of Face in this k3s."
    exit 0
  fi
  if [ -n "$certificate" ]; then
    echo "Only the HTTPS certificate of Face is left in this k3s."
    ask_about_certificate
    if [ $keep = yes ]; then
      echo "The certificate stays, and nothing was deleted."
      exit 0
    fi
  fi
  on_pi "$kubectl delete namespace face --timeout 5m" >/dev/null \
    || fail "k3s has not finished deleting. Run this again in a few minutes"
  echo "Now nothing of Face is left in this k3s."
  exit 0
fi

echo "This takes Face out of the k3s on $pi, with its accounts, names and answers."
held=$(on_pi "$kubectl --namespace face exec database-0 -- psql --username face --tuples-only --no-align --command \
  \"SELECT (SELECT count(*) FROM users) || ' accounts, ' || (SELECT count(*) FROM people WHERE name IS NOT NULL) || ' people with a name, ' || (SELECT count(*) FROM photos) || ' photos'\"" \
  2>/dev/null) || held=
if [ -n "$held" ]; then
  echo "It holds: $held"
else
  echo "Its database does not answer, so nobody can say what it holds."
fi
echo "To get a library back later, you need one of the daily backups on the NAS."
echo "Photos, uploads and backups on the NAS stay as they are."
if [ "${DELETE:-}" != yes ]; then
  [ -t 0 ] || fail "nothing was deleted. To do it without a question, add DELETE=yes"
  printf 'Type "delete" to go on: '
  read -r answer || answer=
  [ "$answer" = delete ] || fail "nothing was deleted"
fi
ask_about_certificate

if [ $keep = yes ]; then
  # The certificate never leaves its place, so it is safe even if this stops halfway.
  { on_pi "$kubectl --namespace face delete $kinds --all --timeout 5m" \
    && on_pi "$kubectl --namespace face delete configmaps --all --timeout 1m" \
    && on_pi "$kubectl --namespace face delete secret database --ignore-not-found"; } >/dev/null \
    || fail "k3s has not finished deleting. Run this again in a few minutes"
elif [ -n "$namespace" ]; then
  on_pi "$kubectl delete namespace face --timeout 5m" >/dev/null \
    || fail "k3s has not finished deleting. Run this again in a few minutes"
fi
# This only makes k3s forget the volumes. Their files stay.
for volume in $(printf '%s\n' "$library" | awk '{ print "pv/" $1 }' | grep -v '^pv/$') $others; do
  on_pi "$kubectl delete $volume --ignore-not-found --timeout 1m" >/dev/null 2>&1 \
    || fail "k3s does not delete $volume"
done
# Only names that deploy.sh makes, because k3s may have images of others.
hex='[0-9a-f]'
images="^docker\.io/library/(face:$hex{10}(-changed)?-$hex{12}|face-database:$hex{12})\$"
for image in $(on_pi "$k3s ctr images ls -q" | grep -E "$images"); do
  on_pi "$k3s ctr images rm $image" >/dev/null || true
done

echo "Face is gone from k3s. \"make deploy PI=$pi\" starts it again from the beginning."
[ $keep = no ] || echo "The HTTPS certificate for $certificate is still there, and will be used again."
if [ -n "$library" ]; then
  echo "The files of the old library are still there. Nothing uses them any more:"
  printf '%s\n' "$library" | awk '{ node = $3; $1 = $2 = $3 = ""; sub(/^ +/, ""); print "  on " node ": " $0 }'
  echo "Once you are sure that you do not need them, delete them there with \"sudo rm -r\"."
fi
