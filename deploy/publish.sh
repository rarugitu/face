#!/bin/sh
# Builds the same two images as "make deploy", and uploads them: publish.sh ghcr.io/someone
# Without a name it only builds them. GitHub runs this, see .github/workflows/images.yaml.
# It needs Docker with buildx, and "docker login" before it. BUILD_OPTIONS go to "docker build".
set -eu
cd "$(dirname "$0")"

to=${1:-}
postgres=$(sed -n 's/^postgres=\([^ ]*\).*/\1/p' k3s/deploy.sh) # the same as on the Pi

say() { echo "==> $1"; }

fail() {
  echo "Failed: $1" >&2
  exit 1
}

[ -n "$postgres" ] || fail "k3s/deploy.sh does not name the image of Postgres"
[ -z "$(git status --porcelain --untracked-files=no)" ] || [ -z "$to" ] \
  || fail "there are changes without a commit, so nobody could tell what is in the image"
commit=$(git rev-parse --short=10 HEAD)

say "Building Face"
# shellcheck disable=SC2086 # a list
docker build --pull --provenance=false ${BUILD_OPTIONS:-} --platform linux/arm64 \
  --label org.opencontainers.image.source=https://github.com/rarugitu/face \
  --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" \
  --tag face:publish --file Dockerfile .. || fail "the image cannot be built"
app_number=$(docker image inspect --format '{{.Architecture}} {{.Id}}' face:publish \
  | sed -n 's/^arm64 sha256:\(.\{12\}\).*/\1/p')
[ -n "$app_number" ] || fail "the image of Face is not for ARM64"

# Postgres stays as its makers built it. Only the part for ARM64 is taken.
digest=$(docker buildx imagetools inspect --raw "$postgres" | python3 -c '
import json, sys
for image in json.load(sys.stdin)["manifests"]:
    if (image["platform"]["os"], image["platform"]["architecture"]) == ("linux", "arm64"):
        print(image["digest"])')
case $digest in
  sha256:*) ;;
  *) fail "$postgres has no image for ARM64" ;;
esac
database_number=$(printf '%s' "$digest" | cut -c 8-19)

# With the numbers, because newer base images change an image without a new commit.
app=face:$commit-$app_number
database=face-database:$database_number
if [ -z "$to" ]; then
  say "Built $app, to go with $database. Nothing was uploaded"
  exit 0
fi

# deploy.sh asks for the image of a commit, so there is a tag without the number too.
# Postgres first, and "latest" last, so that nobody gets half of a new version.
say "Uploading $to/$database"
docker buildx imagetools create --tag "$to/$database" --tag "$to/face-database:latest" \
  "${postgres%:*}@$digest" || fail "$database cannot be uploaded"
for name in "$app" "face:$commit" face:latest; do
  say "Uploading $to/$name"
  docker tag face:publish "$to/$name"
  docker push --quiet "$to/$name" || fail "$name cannot be uploaded"
  docker image rm "$to/$name" >/dev/null # only this name
done
