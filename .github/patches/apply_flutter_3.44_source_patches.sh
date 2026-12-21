#!/usr/bin/env bash
# Applies the Flutter 3.44-only source/pubspec changes on the fly, in CI only.
#
# Windows arm64 needs Flutter >= 3.44 (the first stable release shipping an arm64 Dart SDK +
# engine), and macOS arm64 builds with 3.44 for its NSTextInputContext crash fix
# (https://github.com/rustdesk/rustdesk/issues/16817). 3.44 renamed CardTheme/DialogTheme/TabBarTheme ->
# *Data and needs newer extended_text/google_fonts. Every other platform is still on Flutter
# 3.24.5, where the old names/versions are required, so these changes are kept OUT of the
# committed sources and applied here instead.
#
# 3.44 also makes desktop text fields select all their text each time they regain focus, which
# 3.24 did only on web. A dialog stacked on another (the 2FA code over the login dialog) bounces
# focus on every rebuild, so each typed digit replaced the last
# (https://github.com/rustdesk/rustdesk/issues/17143), and refreshing remote ID suggestions also
# re-selected the remote ID text (#17419). DialogTextField and ConnectionPage keep 3.24's desktop
# behavior; 3.24 has no selectAllOnFocus parameter, hence the patch.
#
# Used by BOTH arm64 builds (flutter-build.yml) and their shared bridge artifact (bridge.yml) so
# they share an identical 3.44 source state -- the generated *.freezed.dart must compile against
# the same Flutter/freezed version the arm64 builds resolve.
#
# Remove this script (and commit the changes) once upstream bumps Flutter across the board.
#
# Run from the repository root. sed is used (not a git-apply patch) because the checked-out
# sources are CRLF on the windows-11-arm runner; the substitutions below are anchor-free and
# therefore CRLF-safe. The calls are GNU sed (`sed -i` without a suffix); the macOS arm64 job
# puts GNU sed first on PATH because BSD sed rejects them.
set -euo pipefail

readonly NO_MATCHES=0
readonly SINGLE_MATCH=1
readonly THEME_SOURCE=flutter/lib/common.dart
readonly DIALOG_SOURCE=flutter/lib/common/widgets/dialog.dart
readonly CONNECTION_PAGE=flutter/lib/desktop/pages/connection_page.dart
readonly THEME_TYPES=(CardTheme DialogTheme TabBarTheme)

has_exact_count() {
  local -r expected_count="$1"
  local -r pattern="$2"
  local -r file="$3"
  local actual_count
  [[ -r "$file" ]] || return 1
  actual_count="$(grep -cF "$pattern" "$file" || true)"
  [[ "$actual_count" -eq "$expected_count" ]]
}

# The light and dark palettes use the same ThemeData constructor.
has_theme_types() {
  local suffix="$1" other_suffix="$2" type
  for type in "${THEME_TYPES[@]}"; do
    has_exact_count "$SINGLE_MATCH" ": ${type}${suffix}(" "$THEME_SOURCE" || return 1
    has_exact_count "$NO_MATCHES" ": ${type}${other_suffix}(" "$THEME_SOURCE" || return 1
  done
}

validate_patch_inputs() {
  if [[ ! -f flutter/lib/common.dart || ! -r flutter/lib/common.dart ]]; then
    echo "Flutter 3.44 source patch input is missing or unreadable: flutter/lib/common.dart" >&2
    return 1
  fi
  if [[ ! -f flutter/pubspec.yaml || ! -r flutter/pubspec.yaml ]]; then
    echo "Flutter 3.44 source patch input is missing or unreadable: flutter/pubspec.yaml" >&2
    return 1
  fi
  if [[ ! -f "$DIALOG_SOURCE" || ! -r "$DIALOG_SOURCE" ]]; then
    echo "Flutter 3.44 source patch input is missing or unreadable: $DIALOG_SOURCE" >&2
    return 1
  fi
  if [[ ! -f "$CONNECTION_PAGE" || ! -r "$CONNECTION_PAGE" ]]; then
    echo "Flutter 3.44 source patch input is missing or unreadable: $CONNECTION_PAGE" >&2
    return 1
  fi
}

is_complete_patch_state() {
  has_theme_types Data '' &&
    has_exact_count "$SINGLE_MATCH" 'extended_text: 15.0.2' flutter/pubspec.yaml &&
    has_exact_count "$SINGLE_MATCH" 'google_fonts: ^8.1.0' flutter/pubspec.yaml &&
    has_exact_count "$NO_MATCHES" 'extended_text: 14.0.0' flutter/pubspec.yaml &&
    has_exact_count "$NO_MATCHES" 'google_fonts: ^6.2.1' flutter/pubspec.yaml &&
    has_exact_count "$SINGLE_MATCH" 'selectAllOnFocus: isDesktop ? false : null,' "$DIALOG_SOURCE" &&
    has_exact_count "$SINGLE_MATCH" 'selectAllOnFocus: isDesktop ? false : null,' "$CONNECTION_PAGE"
}

is_unpatched_state() {
  has_theme_types '' Data &&
    has_exact_count "$SINGLE_MATCH" 'extended_text: 14.0.0' flutter/pubspec.yaml &&
    has_exact_count "$SINGLE_MATCH" 'google_fonts: ^6.2.1' flutter/pubspec.yaml &&
    has_exact_count "$NO_MATCHES" 'extended_text: 15.0.2' flutter/pubspec.yaml &&
    has_exact_count "$NO_MATCHES" 'google_fonts: ^8.1.0' flutter/pubspec.yaml &&
    has_exact_count "$SINGLE_MATCH" 'inputFormatters: inputFormatters,' "$DIALOG_SOURCE" &&
    has_exact_count "$NO_MATCHES" 'selectAllOnFocus' "$DIALOG_SOURCE" &&
    has_exact_count "$SINGLE_MATCH" 'controller: fieldTextEditingController,' "$CONNECTION_PAGE" &&
    has_exact_count "$NO_MATCHES" 'selectAllOnFocus' "$CONNECTION_PAGE"
}

if ! validate_patch_inputs; then
  exit 1
fi

if is_complete_patch_state; then
  echo "Flutter 3.44 source patches already applied."
  git --no-pager diff -- "$THEME_SOURCE" "$DIALOG_SOURCE" "$CONNECTION_PAGE" flutter/pubspec.yaml
  exit 0
fi

if ! is_unpatched_state; then
  echo "Flutter 3.44 source patches are partially applied or their anchors have drifted." >&2
  exit 1
fi

# ThemeData API renames (Flutter 3.27+):
for type in "${THEME_TYPES[@]}"; do
  sed -i "s/: ${type}(/: ${type}Data(/g" "$THEME_SOURCE"
done
# Dependency bumps required by the newer Dart/Flutter:
sed -i 's/extended_text: 14.0.0/extended_text: 15.0.2/' flutter/pubspec.yaml
sed -i 's/google_fonts: \^6.2.1/google_fonts: ^8.1.0/' flutter/pubspec.yaml
# DialogTextField keeps the caret when a desktop field regains focus (#17146):
sed -i 's/inputFormatters: inputFormatters,/inputFormatters: inputFormatters,\
                selectAllOnFocus: isDesktop ? false : null,/' "$DIALOG_SOURCE"
# Remote ID field keeps the caret when peer suggestions refresh (#17419):
sed -i 's/controller: fieldTextEditingController,/controller: fieldTextEditingController,\
                  selectAllOnFocus: isDesktop ? false : null,/' "$CONNECTION_PAGE"

# Fail loudly if any expected substitution did not produce the complete state.
if ! is_complete_patch_state; then
  echo "Flutter 3.44 source patches did not produce the expected state." >&2
  exit 1
fi

git --no-pager diff -- "$THEME_SOURCE" "$DIALOG_SOURCE" "$CONNECTION_PAGE" flutter/pubspec.yaml
