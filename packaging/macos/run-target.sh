#!/bin/bash
# Explicit target. Never install Rosetta, change xcode-select, or use a paid runner.
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
case "${QQ_MAC_MODE:?missing execution mode}" in
  arm64) target=arm64; host=arm64 ;;
  rosetta-primary|rosetta-mini2)
    target=x86_64; host=arm64
    if ! [[ -f /Library/Apple/usr/libexec/oah/libRosettaRuntime || -f /Library/Apple/usr/share/rosetta/rosetta ]]; then
      echo 'Rosetta unavailable. Cannot verify x86_64 on this runner.' >&2; exit 3
    fi ;;
  native-intel-online) target=x86_64; host=x86_64 ;;
  *) echo 'Unrecognized Mac runner mode' >&2; exit 2 ;;
esac
test "$(/usr/bin/uname -m)" = "$host"
test "${QQ_ARCH:-$target}" = "$target"
if [[ -d /Applications/Xcode.app/Contents/Developer ]]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
/usr/bin/xcrun --sdk macosx --show-sdk-path >/dev/null
/usr/bin/xcrun --find swiftc >/dev/null
export QQ_TARGET_ARCH="$target"
cpu=(/usr/bin/arch "-$target")
if [[ "$host" != "$target" ]]; then
  export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
fi
"${cpu[@]}" /usr/bin/python3 -B "$root/runner_mode.py"
case "$1" in
  --check) exit 0 ;;
  python3|bash) executable=$1; shift ;;
  *) echo 'Expected --check, python3 or bash' >&2; exit 2 ;;
esac
if [[ "$executable" == bash ]]; then exec "${cpu[@]}" /bin/bash "$@"; fi
exec "${cpu[@]}" /usr/bin/python3 "$@"

