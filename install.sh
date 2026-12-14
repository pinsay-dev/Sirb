#!/bin/bash
# Sirb installer: renders adapters/<tool>/ into that tool's config folder (adapters/<tool>/.target) and links
# company/bin/company (as sirb and company) and agency/bin/agency into ~/.local/bin. Never replaces a file it did not
# install (or a symlink) unless --force, which moves it to $SIRB_STATE_DIR/backups/<timestamp>/ first.
#
# Usage:
#   ./install.sh                     install for every tool found, and the commands
#   ./install.sh claude codex        only these tools (add `bin` for the commands)
#   ./install.sh --dry-run           show what would happen, change nothing
#   ./install.sh --uninstall         remove what this installer put there (others' files stay)
#   ./install.sh --force             replace others' files (backed up first)
#   ./install.sh --bin-dir DIR       link the commands into DIR instead of ~/.local/bin
#   ./install.sh --deps              also install requirements.txt (python3 -m pip install --user)

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
STATE="${SIRB_STATE_DIR:-${COMPANY_STATE_DIR:-}}"
if [ -z "$STATE" ]; then
  if [ -e "$HOME/.config/sirb" ]; then
    STATE="$HOME/.config/sirb"
  elif [ -e "$HOME/.config/company" ]; then
    STATE="$HOME/.config/company"
  else
    STATE="$HOME/.config/sirb"
  fi
fi
MARK="installed by company install.sh"
BIN_DIR="$HOME/.local/bin"
ALL_TOOLS="claude opencode agy codex"

DRY=0; FORCE=0; UNINSTALL=0; DEPS=0; NAMED=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) sed -n '2,/^$/p' "$KIT_DIR/install.sh" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --dry-run) DRY=1 ;;
    --uninstall) UNINSTALL=1 ;;
    --force) FORCE=1 ;;
    --deps) DEPS=1 ;;
    --bin-dir)
      if [ $# -lt 2 ]; then echo "error: --bin-dir needs a directory" >&2; exit 1; fi
      BIN_DIR="$2"; shift ;;
    -*) echo "error: unknown option $1 (see --help)" >&2; exit 1 ;;
    claude|opencode|agy|codex|bin) NAMED="$NAMED $1" ;;
    *) echo "error: unknown tool $1 (claude, opencode, agy, codex, bin)" >&2; exit 1 ;;
  esac
  shift
done

case "$BIN_DIR" in "~"*) BIN_DIR="$HOME${BIN_DIR#\~}" ;; esac
BIN_DIR="${BIN_DIR%/}"

KIT_SED="$(printf '%s' "$KIT_DIR" | sed -e 's/[\\|&]/\\&/g')"
render() { sed "s|{{KIT}}|$KIT_SED|g" "$1"; }
render_to() { if [ -L "$2" ]; then echo "  error   $2 is a link; not written" >&2; return 1; fi; render "$1" > "$2"; }

run() {
  if [ "$DRY" = 1 ]; then echo "    [dry-run] $*"; else "$@"; fi
}

STAMP="$(date +%Y%m%d-%H%M%S)"

wanted() { # wanted <name>: is this tool/bin selected?
  [ -z "$NAMED" ] && return 0
  case "$NAMED " in *" $1 "*) return 0 ;; esac
  return 1
}

if [ "$DRY" = 0 ] && [ "$UNINSTALL" = 0 ]; then mkdir -p "$STATE"; fi

install_tool() {
  tool="$1"
  adir="$KIT_DIR/adapters/$tool"
  [ -f "$adir/.target" ] || return 0
  target="$(head -n 1 "$adir/.target" | tr -d '\r')"
  case "$target" in "~"*) target="$HOME${target#\~}" ;; esac
  target="${target%/}"
  if [ ! -d "$target" ]; then
    echo "skip $tool: $target not found (tool not installed?)"
    return 0
  fi
  echo "$tool -> $target"
  find "$adir" -type f ! -name .target ! -name .DS_Store | sort | while IFS= read -r src; do
    rel="${src#$adir/}"
    dest="$target/$rel"
    linked=0
    d="$(dirname "$dest")"
    while [ "$d" != "$target" ] && [ "$d" != "/" ] && [ "$d" != "." ]; do
      if [ -L "$d" ]; then linked=1; break; fi
      d="$(dirname "$d")"
    done
    if [ "$linked" = 1 ]; then
      echo "  skip    $rel (parent is a link, not ours)"
      continue
    fi
    ours=0
    if [ -f "$dest" ] && [ ! -L "$dest" ] && grep -qF "$MARK" "$dest"; then ours=1; fi
    if [ "$UNINSTALL" = 1 ]; then
      if [ "$ours" = 1 ]; then run rm -f "$dest"; echo "  removed $rel"; fi
      continue
    fi
    if [ "$ours" = 1 ]; then
      if render "$src" | cmp -s - "$dest"; then
        echo "  ok      $rel"
      else
        run render_to "$src" "$dest"
        echo "  updated $rel"
      fi
    elif [ -e "$dest" ] || [ -L "$dest" ]; then
      if [ "$FORCE" = 0 ]; then
        echo "  skip    $rel (exists, not ours; --force replaces it)"
      else
        bak="$STATE/backups/$STAMP/$tool/$rel"
        if ! run mkdir -p "$(dirname "$bak")" || ! run mv "$dest" "$bak"; then
          echo "  error   $rel (backup failed; left as it was)" >&2
          continue
        fi
        echo "  backup  $rel"
        if [ "$DRY" = 0 ] && { [ -e "$dest" ] || [ -L "$dest" ]; }; then
          echo "  error   $rel (still present after backup; left as it was)" >&2
          continue
        fi
        run render_to "$src" "$dest"
      fi
    else
      run mkdir -p "$(dirname "$dest")"
      run render_to "$src" "$dest"
      echo "  wrote   $rel"
    fi
  done
}

install_bin() {
  echo "commands -> $BIN_DIR"
  for pair in sirb:company/bin/company company:company/bin/company agency:agency/bin/agency; do
    name="${pair%%:*}"
    ours="$KIT_DIR/${pair#*:}"
    dest="$BIN_DIR/$name"
    if [ "$UNINSTALL" = 1 ]; then
      if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$ours" ]; then
        run rm -f "$dest"; echo "  removed $name"
      fi
      continue
    fi
    if [ -L "$dest" ] && [ "$(readlink "$dest")" = "$ours" ]; then
      echo "  ok      $name"
    elif [ -e "$dest" ] || [ -L "$dest" ]; then
      echo "  skip    $name (exists, not ours: run $KIT_DIR/${pair#*:} or pass --bin-dir)"
    else
      run mkdir -p "$BIN_DIR"
      run ln -s "$ours" "$dest"
      echo "  linked  $name"
    fi
  done
}

for t in $ALL_TOOLS; do
  if wanted "$t"; then install_tool "$t"; fi
done
if wanted bin; then install_bin; fi

if [ "$UNINSTALL" = 0 ] && ! python3 -c 'import yaml' >/dev/null 2>&1; then
  if [ "$DEPS" = 1 ]; then
    if ! run python3 -m pip install --user -r "$KIT_DIR/requirements.txt"; then
      echo "  hint    pip failed; try: python3 -m pip install --user -r $KIT_DIR/requirements.txt"
    fi
  else
    echo "  note    sirb needs PyYAML: python3 -m pip install --user -r $KIT_DIR/requirements.txt (or ./install.sh --deps)"
  fi
fi

echo "kit: $KIT_DIR · state: $STATE"
exit 0
