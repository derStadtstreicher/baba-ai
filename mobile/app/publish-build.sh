#!/bin/bash
# Puts a saved release build on GitHub Releases, so another machine can download it.
# The local build folder stays as it is. An existing release is never overwritten.
# usage: ./publish-build.sh <build folder>     e.g. .../builds/20261227-1124_1b8e3e66_v0.9.1
set -euo pipefail
REPO=derStadtstreicher/BABA_AI
ANDROID=/media/stadtstreicher/Volume/android
. "$ANDROID/env.sh"
export PATH="$JAVA_HOME/bin:$PATH"
TOOLS=$ANDROID/sdk/build-tools/36.0.0

DIR=$(cd "${1:?usage: publish-build.sh <build folder>}" && pwd)
AAB=$DIR/app-release.aab; APK=$DIR/app-release.apk
[ -f "$AAB" ] && [ -f "$APK" ] || { echo "no app-release.aab/.apk in $DIR" >&2; exit 1; }

INFO=$("$TOOLS/aapt2" dump badging "$APK" | grep '^package:')
CODE=$(sed -E "s/.*versionCode='([^']*)'.*/\1/" <<<"$INFO")
NAME=$(sed -E "s/.*versionName='([^']*)'.*/\1/" <<<"$INFO")
SHORT=$(basename "$DIR" | cut -d_ -f2)
COMMIT=$(git rev-parse --verify "$SHORT^{commit}")
TAG=app-v$NAME-$CODE

# both files must be signed, or Play / the phone refuses them
"$TOOLS/apksigner" verify "$APK"
SIGNED=$(jarsigner -verify "$AAB" 2>&1 || true)
grep -q '^jar verified' <<<"$SIGNED" || { echo "AAB is not signed" >&2; exit 1; }
if gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
  echo "$TAG is already on GitHub; raise appVersionCode for a new build" >&2; exit 1
fi

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
cp "$AAB" "$TMP/baba-ai-$NAME-$CODE.aab"
cp "$APK" "$TMP/baba-ai-$NAME-$CODE.apk"
(cd "$TMP" && sha256sum baba-ai-* > SHA256SUMS)
gh release create "$TAG" -R "$REPO" --target "$COMMIT" --prerelease \
  --title "BABA.AI $NAME (versionCode $CODE)" \
  --notes "Commit $SHORT. AAB: upload to the Play Console. APK: website download." \
  "$TMP"/*
