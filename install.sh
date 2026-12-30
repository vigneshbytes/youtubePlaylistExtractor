#!/bin/sh
# Installs yt2md on macOS and Linux, in its own folder, without admin rights.
#   curl -LsSf https://vigneshbytes.github.io/youtubePlaylistExtractor/install.sh | sh
# Running it again repairs or updates. Remove it with: yt2md uninstall
#
# YT2MD_HOME      another folder for the tool
# YT2MD_NO_START  set to anything: does not offer to start at the end

# Everything is a function called on the last line, so half a download runs nothing.
main() {
  set -eu
  UV_VERSION=0.14.0
  SOURCE="${YT2MD_SOURCE:-https://github.com/vigneshbytes/youtubePlaylistExtractor/archive/refs/heads/main.zip#subdirectory=cli}"
  say "Checking your computer"

  case "$(uname -s)" in
    Darwin) HOME_DIR="${YT2MD_HOME:-$HOME/Library/Application Support/yt2md}" ;;
    Linux) HOME_DIR="${YT2MD_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/yt2md}" ;;
    *) die "This installer is for macOS and Linux. On Windows, use the Windows line from the guide." ;;
  esac
  case "$(uname -m)" in
    x86_64 | amd64 | arm64 | aarch64) ;;
    *) die "yt2md needs a 64-bit Intel, AMD or ARM computer. This one is $(uname -m)." ;;
  esac
  if [ "$(uname -s)" = Linux ] && ls /lib/ld-musl-* >/dev/null 2>&1; then
    die "Alpine and other musl-based Linux systems are not supported yet."
  fi
  if [ "$(id -u)" = 0 ]; then
    say "  Note: administrator rights are not needed. Installing for this user only."
  fi

  # Uninstalling empties this folder. So it must not be one that somebody already uses for other things.
  if [ -n "${YT2MD_HOME:-}" ] && [ -d "$HOME_DIR" ] && [ ! -f "$HOME_DIR/yt2md-home" ] && ls -A "$HOME_DIR" | grep -qvxE 'runs|raw'; then
    die "There are already other things in $HOME_DIR. Set YT2MD_HOME to a new folder. Nothing was changed."
  fi

  mkdir -p "$HOME_DIR/logs" 2>/dev/null || die "Cannot write to $HOME_DIR. Set YT2MD_HOME to another folder and try again."
  free=$(df -Pk "$HOME_DIR" | awk 'NR==2 {print $4}')
  if [ "${free:-0}" -lt 1000000 ]; then
    die "At least 1 GB of free disk space is needed. Only $((${free:-0} / 1000)) MB is free."
  fi
  echo "The yt2md installer made this folder." >"$HOME_DIR/yt2md-home"
  LOG="$HOME_DIR/logs/install.log"
  : >"$LOG"

  if [ ! -x "$HOME_DIR/uv/uv" ] || ! "$HOME_DIR/uv/uv" --version 2>/dev/null | grep -q " $UV_VERSION"; then
    say "Getting the installer's helper (uv)"
    script="$HOME_DIR/uv-installer.sh"
    download "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-installer.sh" "$script" || failed
    UV_UNMANAGED_INSTALL="$HOME_DIR/uv" sh "$script" >>"$LOG" 2>&1 || failed
    rm -f "$script"
  fi

  say "Installing Python, yt-dlp and youtube-transcript-api. This takes a minute or two"
  UV_TOOL_DIR="$HOME_DIR/tools" UV_TOOL_BIN_DIR="$HOME_DIR/bin" UV_PYTHON_INSTALL_DIR="$HOME_DIR/python" \
    UV_CACHE_DIR="$HOME_DIR/cache/uv" UV_NO_CONFIG=1 UV_LINK_MODE=copy \
    "$HOME_DIR/uv/uv" tool install --managed-python --python 3.13 --force --reinstall --refresh "yt2md @ $SOURCE" \
    </dev/null >>"$LOG" 2>&1 || failed
  rm -rf "$HOME_DIR/cache/uv"
  printf '%s\n' "$SOURCE" >"$HOME_DIR/source"

  say ""
  "$HOME_DIR/bin/yt2md" doctor --setup || true
  say ""
  say "Next time: double-click yt2md, or open a NEW terminal window and type: yt2md"
  say ""

  # With "curl | sh" the keyboard is not connected to this script, so it is asked directly.
  if [ -z "${YT2MD_NO_START:-}" ] && [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
    printf 'Start now? Press Enter, or N to finish: '
    read -r answer </dev/tty || answer=n
    case "$answer" in
      [nN]*) ;;
      *) exec "$HOME_DIR/bin/yt2md" </dev/tty ;;
    esac
  fi
}

say() { printf '%s\n' "$1"; }

die() {
  printf '\n%s\n' "$1" >&2
  exit 1
}

download() {
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf --retry 3 -o "$2" "$1" >>"$LOG" 2>&1
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$2" "$1" >>"$LOG" 2>&1
  else
    die "curl or wget is needed. Install one of them and try again."
  fi
}

failed() {
  if grep -qiE 'certificate|tls|ssl' "$LOG"; then
    die "A secure connection was refused. A company network may be in the way. Try another network, then paste the same line again."
  elif grep -qiE 'no space|os error 28' "$LOG"; then
    die "The disk is full. Free some space, then paste the same line again."
  elif grep -qiE 'dns|resolve|connect|timed out|timeout|error sending request|network' "$LOG"; then
    die "The download stopped. Check the internet connection, then paste the same line again."
  fi
  tail -n 5 "$LOG" >&2
  die "The installation did not finish. The lines above say why. The full log is $LOG"
}

main "$@"
