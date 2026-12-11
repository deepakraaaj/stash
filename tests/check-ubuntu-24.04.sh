#!/usr/bin/env bash
# Run Stash on Ubuntu 24.04 (GTK 4.14, libadwaita 1.5) in Docker and fail on any error.
# Catches use of GTK/libadwaita features that older Ubuntu doesn't have yet.
# Not covered: the GNOME Shell extension (there is no GNOME Shell in the container).
# Usage: tests/check-ubuntu-24.04.sh        (needs Docker; takes about a minute)
set -euo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"

docker run --rm -i -v "$REPO":/repo:ro ubuntu:24.04 timeout 300 bash -s <<'OUTER'
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
echo "Installing GTK 4 and libadwaita from Ubuntu 24.04..."
apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends \
  python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libglib2.0-bin xvfb dbus dbus-x11 xdotool >/dev/null 2>&1 \
  || { echo "FAIL: apt-get install"; exit 1; }
python3 -c "import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1')
from gi.repository import Gtk, Adw
print('GTK', Gtk.get_major_version(), Gtk.get_minor_version(), '/ libadwaita', Adw.get_major_version(), Adw.get_minor_version())"

echo "== unit tests =="
(cd /repo && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests 2>&1 | tail -1)

Xvfb :99 -screen 0 1280x1024x24 >/dev/null 2>&1 &
export DISPLAY=:99
sleep 1

cat > /tmp/inner.sh <<'INNER'
cd /repo
export PYTHONDONTWRITEBYTECODE=1 GTK_A11Y=none
FAIL=0
check() { if eval "$2"; then echo "ok:   $1"; else echo "FAIL: $1"; FAIL=1; fi; }
windows() { timeout 5 xdotool search --onlyvisible --name . 2>/dev/null | wc -l; }
key() { for k in "$@"; do timeout 5 xdotool key "$k"; sleep 0.3; done; }
C="timeout 5 gdbus call --session --dest io.github.deepakraaaj.Stash --object-path /io/github/deepakraaaj/Stash --method io.github.deepakraaaj.Stash"

timeout 60 python3 -m stash daemon > /tmp/daemon.log 2>&1 &
sleep 4
check "daemon starts" "pgrep -f 'python3 -m stash daemon' >/dev/null"
check "add three items" "$C.AddText 'first item' >/dev/null && $C.AddText 'second item' >/dev/null && $C.AddText 'third item' >/dev/null"
check "re-add an existing item" "$C.AddText 'first item' >/dev/null"
check "add and rename a group" "$C.AddGroup Work >/dev/null && $C.RenameGroup Work Office >/dev/null"
check "popup opens" "$C.Toggle >/dev/null && sleep 1.5 && [ \$(windows) -ge 1 ]"
key p Right Left Down Delete Up p
check "pin, tabs, delete keep popup open" "[ \$(windows) -ge 1 ]"
key Down Return; sleep 1.5
check "Enter pastes and closes popup" "[ \$(windows) -eq 0 ]"
( timeout 8 python3 -m stash settings >/dev/null 2>&1 & ); sleep 3
check "Settings window opens" "[ \$(windows) -ge 1 ]"
check "daemon still running" "pgrep -f 'python3 -m stash daemon' >/dev/null"
check "no Python errors in daemon log" "! grep -q Traceback /tmp/daemon.log"
if [ "$FAIL" = 1 ]; then echo "== daemon log =="; grep -v 'Theme parser error' /tmp/daemon.log; fi
exit $FAIL
INNER
timeout 120 dbus-run-session bash /tmp/inner.sh
OUTER
echo "Ubuntu 24.04 check passed."
