#!/bin/bash
# Smoke test: the product installs and runs in a throwaway HOME with no old kit.
set -euo pipefail

OLD="ai""-kit"
OLD_ENV="AI""_KIT"

STEP=""
step() { STEP="$2"; echo "== $1 $2"; }
fail() { echo "SMOKE FAIL: ${1:-$STEP}"; [ -z "${2:-}" ] || echo "$2"; STEP=""; exit 1; }
SRVPID=""
trap 'rc=$?; [ -n "$SRVPID" ] && kill "$SRVPID" 2>/dev/null; [ $rc -ne 0 ] && [ -n "$STEP" ] && echo "SMOKE FAIL: $STEP (unexpected error, exit $rc)"; exit $rc' EXIT

step 1 setup
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
T="$(mktemp -d /tmp/company-smoke.XXXXXX)"
REAL_HOME="$HOME"
export HOME="$T/home"; mkdir -p "$HOME"
for _s in BG_DIR BIN COMEBACK_S DATA_ACCESS_HOLD DATA_HOME DISPATCH_SETTLE_S DISPATCH_TICK_S DOWN_FILE \
          INSTALL_PATH_NOTICE KEYSTORE KEYSTORE_SERVICE KIT PORT PROGRESS PROGRESS_OPEN ROLE RUN \
          STATE_DIR STUB STUB_PY TASK WORK; do
  unset "SIRB_$_s" "COMPANY_$_s"
done
unset "$OLD_ENV"
export SIRB_PROGRESS=0 COMPANY_PROGRESS=0 SIRB_PROGRESS_OPEN=0 COMPANY_PROGRESS_OPEN=0 CI=1
export GIT_AUTHOR_NAME=smoke GIT_AUTHOR_EMAIL=smoke@example.invalid
export GIT_COMMITTER_NAME=smoke GIT_COMMITTER_EMAIL=smoke@example.invalid

step 2 python
PY=""
for c in /usr/bin/python3 "$(command -v python3 || true)" /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if [ -n "$c" ] && [ -x "$c" ] && HOME="$REAL_HOME" "$c" -c 'import yaml' >/dev/null 2>&1; then PY="$c"; break; fi
done
[ -n "$PY" ] || fail "python with PyYAML"
# PyYAML may live in the real user's site-packages, which a throwaway HOME hides: point PYTHONPATH at it.
if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
  YDIR="$(HOME="$REAL_HOME" "$PY" -c 'import os,yaml; print(os.path.dirname(os.path.dirname(yaml.__file__)))')"
  export PYTHONPATH="$YDIR${PYTHONPATH:+:$PYTHONPATH}"
fi
mkdir -p "$T/bin"
ln -s "$PY" "$T/bin/python3"

step 3 fake-tools
for tool in claude codex agy opencode; do
  printf '#!/bin/sh\necho "smoke: fake %s ran in $(pwd)"\nexit 0\n' "$tool" > "$T/bin/$tool"
  chmod +x "$T/bin/$tool"
done
export PATH="$T/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

step 4 no-old-kit
{ [ ! -e "$HOME/$OLD" ] && [ ! -e "$HOME/.config/$OLD" ]; } || fail "no old kit (found one in the throwaway HOME)"

step 5 install
mkdir -p "$HOME/.claude" "$HOME/.codex" "$HOME/.gemini/config" "$HOME/.config/opencode"
"$KIT/install.sh" || fail "install (install.sh exit non-zero)"
[ "$(command -v company)" = "$HOME/.local/bin/company" ] || fail "install (company not on PATH at ~/.local/bin)"
[ "$(company where)" = "$KIT" ] || fail "install (company where != $KIT)"

step 6 tests
(cd "$KIT" && env -u SIRB_PROGRESS -u SIRB_PROGRESS_OPEN -u COMPANY_PROGRESS -u COMPANY_PROGRESS_OPEN python3 -m unittest discover -s company/tests) || fail "tests"

step 7 product
P="$T/product"
git init -q -b main "$P"
git -C "$P" commit -q --allow-empty -m init
echo '{product: Smoke, providers: [claude, opencode], lead_family: claude, roles: {}}' > "$T/answers.yml"
(cd "$P" && company start --answers "$T/answers.yml" --yes --files) || fail "product (company start)"
[ -f "$P/company/company.yml" ] || fail "product (no company/company.yml)"

step 8 status-seat
(cd "$P" && company status) >/dev/null || fail "status"
SEAT="$(cd "$P" && company seat lead --cmd)" || fail "seat (exit non-zero)"
case "$SEAT" in *claude*) ;; *) fail "seat (output lacks claude)" "$SEAT" ;; esac

step 9 run-dry
(cd "$P" && company run builder --tier low --task "say hi" --dry-run) || fail "run dry"

step 10 run
(cd "$P" && company run builder --tier low --task "say hi") || fail "run"
grep 'builder' "$P/company/.dispatch/RUNS.md" | grep -q 'exit 0' || fail "run (no builder 'exit 0' row in RUNS.md)"

step 11 no-old-kit-anywhere
HITS="$(grep -rIl "$OLD" "$P" "$HOME" --exclude-dir=.git 2>/dev/null || true)"
[ -z "$HITS" ] || fail "no old kit anywhere (product/home)" "$HITS"
HITS="$(grep -rIl "$OLD\|$OLD_ENV" "$KIT" --exclude-dir=.git 2>/dev/null || true)"
[ -z "$HITS" ] || fail "no old kit anywhere (kit)" "$HITS"

step 12 state
[ -d "$HOME/.config/sirb" ] || [ -d "$HOME/.config/company" ] || fail "state (no ~/.config/sirb or ~/.config/company)"
[ ! -e "$HOME/.config/$OLD" ] || fail "state (~/.config/$OLD exists)"

step 13 console
# The console's API on a free port, as the CEO's browser uses it. Keys go to a fake keychain outside HOME.
mkdir -p "$T/keychain"
cat > "$T/bin/security" <<'FAKE'
#!/bin/bash
# fake macOS `security` for the smoke: one file per account in $SMOKE_KEYCHAIN
acct() { while [ $# -gt 0 ]; do [ "$1" = "-a" ] && { echo "$2"; return; }; shift; done; }
case "$1" in
  -i) read -r line; a="$(echo "$line" | sed -n 's/.* -a \([^ ]*\) .*/\1/p')"; w="$(echo "$line" | sed -n 's/.* -w "\(.*\)"$/\1/p')"
      [ -n "$a" ] && printf '%s' "$w" > "$SMOKE_KEYCHAIN/$a" ;;
  find-generic-password) a="$(acct "$@")"; [ -f "$SMOKE_KEYCHAIN/$a" ] && { cat "$SMOKE_KEYCHAIN/$a"; echo; } || exit 44 ;;
  delete-generic-password) rm -f "$SMOKE_KEYCHAIN/$(acct "$@")" ;;
esac
FAKE
chmod +x "$T/bin/security"
export SMOKE_KEYCHAIN="$T/keychain" SIRB_KEYSTORE=keychain COMPANY_KEYSTORE=keychain
PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
export SIRB_PORT="$PORT" COMPANY_PORT="$PORT"
URL="$(cd "$P" && env -u SIRB_PROGRESS -u COMPANY_PROGRESS company open --no-browser)" || fail "console (company open)"
[ "$URL" = "http://127.0.0.1:$PORT/app/" ] || fail "console (company open printed '$URL')"
B="http://127.0.0.1:$PORT"
SRVPID="$(curl -s "$B/__company" | python3 -c 'import json,sys; print(json.load(sys.stdin)["pid"])')"
[ "$(curl -s -o /dev/null -w '%{redirect_url}' "$B/")" = "$B/app/" ] || fail "console (/ does not redirect to /app/)"
TOKEN="$(curl -s "$B/app/" | sed -n 's/.*name="company-token" content="\([^"]*\)".*/\1/p')"
[ -n "$TOKEN" ] || fail "console (no token in /app/)"
code() { curl -s -o "$T/out.json" -w '%{http_code}' "$@"; }
api() { local m="$1" path="$2"; shift 2
  code -X "$m" -H "X-Company-Token: $TOKEN" -H "Origin: $B" -H 'Content-Type: application/json' "$@" "$B/api/$path"; }
[ "$(code "$B/api/meta")" = 403 ] || fail "console (/api/meta without token is not 403)"
[ "$(api GET meta)" = 200 ] && grep -q '"product": *"Smoke"' "$T/out.json" || fail "console (/api/meta with token)" "$(cat "$T/out.json")"
[ "$(code -X POST -H "X-Company-Token: $TOKEN" -H 'Origin: http://evil.test' -H 'Content-Type: application/json' \
     -d '{}' "$B/api/roles/security/hire")" = 403 ] || fail "console (cross-origin POST is not 403)"
[ "$(api POST roles/security/hire -d '{"answers": {}}')" = 200 ] || fail "console (hire security)" "$(cat "$T/out.json")"
grep -q '^  security:' "$P/company/company.yml" || fail "console (security not in company.yml after hire)"
[ "$(api POST roles/security/fire -d '{"confirm": "nope"}')" = 422 ] || fail "console (fire with a wrong confirm is not 422)"
[ "$(api POST roles/security/fire -d '{"confirm": "security"}')" = 200 ] || fail "console (fire security)" "$(cat "$T/out.json")"
! grep -q '^  security:' "$P/company/company.yml" || fail "console (security still in company.yml after fire)"
[ "$(api POST seats/suggest)" = 200 ] || fail "console (seats suggest)" "$(cat "$T/out.json")"
python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))["proposal"]))' "$T/out.json" > "$T/proposal.json"
[ "$(api POST seats/apply -d @"$T/proposal.json")" = 200 ] || fail "console (seats apply)" "$(cat "$T/out.json")"
grep -q 'seat_family:' "$P/company/company.yml" || fail "console (no seat_family in company.yml after apply)"
SECRET="sk-ant-smoke-$(python3 -c 'import secrets; print(secrets.token_hex(12))')"
[ "$(api PUT keys/anthropic -d "{\"secret\": \"$SECRET\"}")" = 200 ] || fail "console (save a key)" "$(cat "$T/out.json")"
python3 -c 'import json,sys; m=json.load(open(sys.argv[1])).get("masked") or ""; sys.exit(not m.endswith(sys.argv[2]))' \
  "$T/out.json" "${SECRET: -4}" || fail "console (key answer is not masked to the last 4)" "$(cat "$T/out.json")"
! grep -q "$SECRET" "$T/out.json" || fail "console (the API returned the secret)"
[ "$(cat "$T/keychain/anthropic" 2>/dev/null)" = "$SECRET" ] || fail "console (the key is not in the keychain)"
HITS="$(grep -rIl "$SECRET" "$P" "$HOME" 2>/dev/null || true)"
[ -z "$HITS" ] || fail "console (the secret is written in the repo or HOME)" "$HITS"
[ "$(api DELETE keys/anthropic)" = 200 ] || fail "console (delete the key)" "$(cat "$T/out.json")"
for path in overview team providers seats runs usage settings waiting; do
  [ "$(api GET "$path")" = 200 ] || fail "console (GET /api/$path)" "$(cat "$T/out.json")"
done
kill "$SRVPID" 2>/dev/null || true
SRVPID=""

step 14 state-v2
# Recorded state on a second product: data repo with a local bare remote, links, an idea, a hand-off, a fake run,
# doctor, sync. The first product (no `state:` key) must stay as it was.
V="$T/product-v2"
git init -q -b main "$V"
git -C "$V" commit -q --allow-empty -m init
echo '{product: SmokeTwo, providers: [claude, opencode], lead_family: claude, roles: {}}' > "$T/answers2.yml"
(cd "$V" && company start --answers "$T/answers2.yml" --yes --files) >/dev/null || fail "state-v2 (company start)"
git init -q --bare "$T/data-remote.git"
printf 'state: v2\ndata_repo: %s\n' "$T/data-remote.git" >> "$V/company/company.yml"
(cd "$V" && company state init --data "$T/data-v2") >/dev/null || fail "state-v2 (state init)"
(cd "$V" && company refresh) >/dev/null || fail "state-v2 (refresh)"
for d in work handoffs; do
  [ -L "$V/company/$d" ] && [ "$(cd "$V/company/$d" && pwd -P)" = "$(cd "$T/data-v2/$d" && pwd -P)" ] \
    || fail "state-v2 (company/$d is not a link to the data repo)"
done
grep -q 'State is recorded' "$V/AGENTS.md" || fail "state-v2 (AGENTS.md lacks the v2 paragraph)"
! grep -q 'State is recorded' "$P/AGENTS.md" || fail "state-v2 (the legacy product's AGENTS.md got the v2 paragraph)"
[ ! -L "$P/company/work" ] || fail "state-v2 (the legacy product got a work link)"
(cd "$V" && company state show) | grep -q '^state: v2' || fail "state-v2 (state show)"
(cd "$V" && company idea add "smoke idea") | grep -q '^i-' || fail "state-v2 (idea add)"
(cd "$V" && company handoff qa "smoke hand-off" --as lead) | grep -q '^h-' || fail "state-v2 (handoff)"
ls "$V/company/handoffs/"*-lead-to-qa-smoke-hand-off.md >/dev/null 2>&1 || fail "state-v2 (no hand-off file)"
(cd "$V" && company run builder --tier low --task "say hi") >/dev/null || fail "state-v2 (run)"
grep 'builder' "$T/data-v2/views/RUNS.md" | grep -q 'exit 0' || fail "state-v2 (no builder 'exit 0' row in views/RUNS.md)"
OUT="$(cd "$V" && company state doctor)" || fail "state-v2 (doctor exit non-zero)" "$OUT"
case "$OUT" in "doctor: OK"*) ;; *) fail "state-v2 (doctor)" "$OUT" ;; esac
OUT="$(cd "$V" && company sync)" || fail "state-v2 (sync exit non-zero)" "$OUT"
git --git-dir="$T/data-remote.git" log --format=%s main | grep -q '^sync ' || fail "state-v2 (nothing pushed to the remote)"
(cd "$P" && company sync) >/dev/null 2>&1 && fail "state-v2 (sync ran on a legacy product)"

step 15 start-v2
# A new company starts on recorded state by default: a local data repo with no remote, links, the board as a view.
N="$T/product-new"
git init -q -b main "$N"
git -C "$N" commit -q --allow-empty -m init
echo '{product: SmokeNew, providers: [claude, opencode], lead_family: claude, roles: {}}' > "$T/answers3.yml"
(cd "$N" && company start --answers "$T/answers3.yml" --yes) >/dev/null || fail "start-v2 (company start)"
D="$HOME/company-data/smokenew"
[ -d "$D/.git" ] || fail "start-v2 (no data repo at $D)"
[ -z "$(git -C "$D" remote)" ] || fail "start-v2 (the data repo has a remote)"
grep -q '^state: v2' "$N/company/company.yml" || fail "start-v2 (company.yml lacks state: v2)"
! grep -q '^data_repo:' "$N/company/company.yml" || fail "start-v2 (company.yml names a remote)"
[ -L "$N/company/work" ] && [ -L "$N/company/STATUS.md" ] || fail "start-v2 (no links)"
OUT="$(cd "$N" && company state doctor)" || fail "start-v2 (doctor exit non-zero)" "$OUT"
case "$OUT" in "doctor: OK"*) ;; *) fail "start-v2 (doctor)" "$OUT" ;; esac
OUT="$(cd "$N" && company sync)" || fail "start-v2 (sync exit non-zero)" "$OUT"

STEP=""
echo "SMOKE OK"
if [ "${SMOKE_CLEAN:-0}" = 1 ]; then rm -rf "$T"; else echo "kept: $T"; fi
