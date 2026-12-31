#!/usr/bin/env bash
# Two phases: host without the early connect, let the server
# load, then join it with the game's own connect. Recorders on.
set -u
cd "$(dirname "$0")/.." || exit 1
R="python3 -m tools.repl --timeout 8"
LVL="Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope"
MODE="Conquest0;OverallGameMode=StandAlone"
# capsave writes through Wine, so this has to be absolute
CAP="${BF2042_TRACE_OUT:-$(pwd)/joincap.bin}"
# an optional reader for the register capture
WALK="${BF2042_REGWALK:-}"

arm() { $R regcap "$1" "$2" "$3" | grep -E "hooked|fail|far|already|full|cannot"; }

$R capclear | grep -v "^BF2042\|^type"
arm 142592690 7 3
arm 14e99f400 6 16
arm 142561bc0 6 17
arm 142562920 5 18
$R hostlocal "$LVL" "$MODE" retail noconnect | grep -E "sent|patched|unexpected"
for i in 1 2 3 4 5 6 7 8; do
  out=$($R serverstate | grep -E "loadstate")
  echo "$out"
  case "$out" in *"loadstate=7"*) break;; esac
done
$R serverstate | grep -E "c9=|cur="
$R clientstate | grep state
$R joinlocal | grep -E "conn|connect|no "
for i in 1 2 3 4 5 6; do $R clientstate | grep state; done
$R levels | grep -E "^ *[PC]"
$R capsave "Z:$CAP" | grep -v "^BF2042\|^type"
echo "capture written to $CAP"
[ -n "$WALK" ] && python3 "$WALK" "$CAP"
