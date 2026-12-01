#!/usr/bin/env bash
set -euo pipefail

: "${APPLE_CERTIFICATE_P12_BASE64:?Set the Apple signing secrets}"
: "${APPLE_CERTIFICATE_PASSWORD:?Set the Apple signing secrets}"
: "${KEYCHAIN_PASSWORD:?Set the Apple signing secrets}"
: "${APPLE_TEAM_ID:?Set the Apple signing secrets}"
: "${APPLE_ID:?Set the Apple signing secrets}"
: "${APPLE_APP_SPECIFIC_PASSWORD:?Set the Apple signing secrets}"

certificate="$RUNNER_TEMP/gated-developer-id.p12"
keychain="$RUNNER_TEMP/gated-signing.keychain-db"
trap 'rm -f "$certificate"; security delete-keychain "$keychain" >/dev/null 2>&1 || true' EXIT
(umask 077; printf '%s' "$APPLE_CERTIFICATE_P12_BASE64" | base64 --decode -o "$certificate")
security create-keychain -p "$KEYCHAIN_PASSWORD" "$keychain"
security set-keychain-settings -lut 21600 "$keychain"
security unlock-keychain -p "$KEYCHAIN_PASSWORD" "$keychain"
security import "$certificate" -P "$APPLE_CERTIFICATE_PASSWORD" -A -t cert -f pkcs12 -k "$keychain"
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KEYCHAIN_PASSWORD" "$keychain"
security list-keychains -d user -s "$keychain"
rm -f "$certificate"

identity="$(security find-identity -v -p codesigning "$keychain" | python3 -c '
import re, sys
pattern = r"^\s*\d+\)\s+([0-9A-Fa-f]{40})\s+\"Developer ID Application: .+ \(([^)]+)\)\"$"
matches = [match[1] for line in sys.stdin if (match := re.match(pattern, line.strip())) and match[2] == sys.argv[1]]
if len(matches) != 1:
    sys.exit("Expected exactly one Developer ID Application identity for the configured team.")
print(matches[0])
' "$APPLE_TEAM_ID")"

mkdir -p build/gated-submission artifacts/gated-check
bash scripts/sign-notarize-macos-artifact.sh \
  --mode sign-and-submit \
  --input-archive artifacts/RCMetaStudio-macos-arm64.zip \
  --output-archive "build/gated-submission/$ASSET" \
  --signing-identity "$identity" \
  --signing-inventory artifacts/gated-check/signing-inventory.json \
  --submission-result build/gated-submission/submission.json
bash scripts/sign-notarize-macos-artifact.sh \
  --mode finalize \
  --input-archive "build/gated-submission/$ASSET" \
  --output-archive "artifacts/$ASSET" \
  --submission-result build/gated-submission/submission.json \
  --notarization-result artifacts/gated-check/notarization.json \
  --verification-result artifacts/gated-check/gatekeeper.txt
