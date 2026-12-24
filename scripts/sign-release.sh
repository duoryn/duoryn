#!/bin/sh
# Maintainers run this only for an approved tag with a configured signing key.
# Nothing is uploaded. Consumers must verify against a separately trusted key.
set -eu
test "$#" = 2 || { echo "Usage: sign-release.sh OUTPUT_DIR KEY_FINGERPRINT" >&2; exit 2; }
root=$(git rev-parse --show-toplevel)
cd "$root"
version=$(./duoryn --version | cut -d' ' -f2)
case "$version" in *-*) echo 'Development builds are unsigned' >&2; exit 1;; esac
test -s LICENSE
test -z "$(git status --porcelain)"
test "$(git describe --exact-match --tags HEAD)" = "v$version"
python3 scripts/package.py "$1"
cd "$1"
sha256sum --check SHA256SUMS
gpg --batch --armor --local-user "$2" --detach-sign SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS
