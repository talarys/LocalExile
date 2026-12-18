#!/usr/bin/env sh
# Fetches the two headless support files from the LocalExile/evryBuild source tree at the package's sourceRevision.
# They are not part of the evryBuild install folder, so they are not committed (see .gitignore).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
pob=${1:?usage: fetch-support.sh <evryBuild folder>}
rev=$(sed -n 's/.*"sourceRevision": *"\([0-9a-f]*\)".*/\1/p' "$pob/evryBuild-package.json")
mkdir -p "$here/support"
for f in HeadlessWrapper.lua _SimpleGraphic.def.lua; do
	gh api "repos/LocalExile/evryBuild/contents/src/$f?ref=$rev" --jq .content | base64 -d > "$here/support/$f"
done
echo "fetched support files at $rev into $here/support"
