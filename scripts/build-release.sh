#!/bin/sh
# Build only. Publishing is intentionally a separate, manual step.
set -eu
image=${1:-seatsync-release:local}
if [ "$#" -gt 0 ]; then shift; fi
archive=$(mktemp "${TMPDIR:-/tmp}/seatsync-image.XXXXXX")
trap 'rm -f "$archive"' EXIT
docker buildx build --target release --platform linux/amd64 \
  --build-arg SOURCE_DATE_EPOCH=1767268800 --provenance=false \
  --output "type=docker,rewrite-timestamp=true,dest=$archive" --tag "$image" "$@" .
docker load --input "$archive"
docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$image"
