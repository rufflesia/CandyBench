#!/usr/bin/env bash
set -euo pipefail

ARCH="${1:-arm64}"
VERSION="${2:-0.3.8}"
APP_BUNDLE="dist/macos-${ARCH}/CandyBench.app"
OUT_DIR="dist/installers"
LABEL="AppleSilicon-arm64"
[[ "${ARCH}" == "x64" ]] && LABEL="Intel-x64"
DMG_PATH="${OUT_DIR}/CandyBench-${VERSION}-macOS-${LABEL}.dmg"

mkdir -p "${OUT_DIR}"
if [[ ! -d "${APP_BUNDLE}" ]]; then
  echo "Error: ${APP_BUNDLE} not found."
  exit 1
fi

if [[ -n "${APPLE_SIGN_IDENTITY:-}" ]]; then
  echo "Signing ${APP_BUNDLE}..."
  codesign --deep --force --options runtime --timestamp --sign "${APPLE_SIGN_IDENTITY}" "${APP_BUNDLE}"
  codesign --verify --deep --strict --verbose=2 "${APP_BUNDLE}"
fi

STAGE="build/dmg_stage_${ARCH}"
rm -rf "${STAGE}"
mkdir -p "${STAGE}"
cp -R "${APP_BUNDLE}" "${STAGE}/CandyBench.app"
ln -s /Applications "${STAGE}/Applications"

hdiutil create -volname "CandyBench ${VERSION}" -srcfolder "${STAGE}" -ov -format UDZO "${DMG_PATH}"
echo "Created macOS DMG: ${DMG_PATH}"

if [[ -n "${APPLE_NOTARY_PROFILE:-}" ]]; then
  echo "Notarizing ${DMG_PATH}..."
  xcrun notarytool submit "${DMG_PATH}" --keychain-profile "${APPLE_NOTARY_PROFILE}" --wait
  xcrun stapler staple "${DMG_PATH}"
fi
