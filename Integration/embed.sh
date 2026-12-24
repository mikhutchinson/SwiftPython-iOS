#!/bin/bash
# Run in the containing app after embedding extensions and frameworks.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
core="$here/../Python.xcframework"
app="${TARGET_BUILD_DIR:?}/${WRAPPER_NAME:?}"
[[ -d "$app" && "$app" == *.app && "$ARCHS" == arm64 ]] || { echo "error: Expected an arm64 iOS application"; exit 1; }
case "$PLATFORM_NAME" in
    iphoneos) slice=ios-arm64; platform=iPhoneOS ;;
    iphonesimulator) slice=ios-arm64_x86_64-simulator; platform=iPhoneSimulator ;;
    *) echo "error: Unsupported platform $PLATFORM_NAME"; exit 1 ;;
esac

# This phase owns python/lib and the native standard library modules only.
mkdir -p "$app/python/lib" "$app/Frameworks"
rsync -a --delete "$core/lib/" "$app/python/lib/"
rsync -a "$core/$slice/lib-arm64/" "$app/python/lib/"
for src in "$app/python/lib/python3.13/lib-dynload/"*.so; do
    file="${src##*/}"
    name="${file%%.*}"
    dst="Frameworks/$name.framework"
    folder="$app/$dst"
    if [[ -e "$folder" && ! -f "$folder/$name.origin" ]]; then
        echo "error: Python module conflicts with existing $dst"; exit 1
    fi
    mkdir -p "$folder"
    plist="$folder/Info.plist"
    # SwiftPM checkouts are read-only. Only the app's copies are mutable.
    /usr/bin/install -m 0644 "$here/Module.plist" "$plist"
    plutil -replace CFBundleExecutable -string "$name" "$plist"
    plutil -replace CFBundleIdentifier -string "$PRODUCT_BUNDLE_IDENTIFIER.${name//_/-}" "$plist"
    plutil -replace CFBundlePackageType -string FMWK "$plist"
    plutil -replace CFBundleSupportedPlatforms -json "[\"$platform\"]" "$plist"
    chmod u+w "$src"
    mv -f "$src" "$folder/$name"
    ref="${src%.so}.fwork"
    echo "$dst/$name" > "$ref"
    echo "${ref#"$app/"}" > "$folder/$name.origin"
    privacy="$(dirname "$src")/$name.xcprivacy"
    if [[ -f "$privacy" ]]; then mv -f "$privacy" "$folder/PrivacyInfo.xcprivacy"; fi
    codesign --force --sign "${EXPANDED_CODE_SIGN_IDENTITY:--}" --timestamp=none "$folder"
done
