#!/usr/bin/env bash
# Record the client's disconnect: state transitions, the
# disconnect handler entry (reason + caller), the failure
# branch writer. Usage: leavetrace.sh [retail]
set -u
cd "$(dirname "$0")/.." || exit 1
R="python3 -m tools.repl --timeout 8"
LVL="Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope"
MODE="Conquest0;OverallGameMode=StandAlone"
OPT="${1:-}"
# capsave writes through Wine, so this has to be absolute
CAP="${BF2042_TRACE_OUT:-$(pwd)/leavecap.bin}"
# an optional reader for the register capture
WALK="${BF2042_REGWALK:-}"

arm() { $R regcap "$1" "$2" "$3" | grep -E "hooked|fail|far|already|full|cannot"; }

$R capclear | grep -v "^BF2042\|^type"
arm 142592690 7 3
arm 1425964f0 6 5
arm 142594722 7 15
arm 14e99f400 6 16
$R hostlocal "$LVL" "$MODE" $OPT | grep -E "sent|retail|forced"
$R serverstate | grep -E "c9=|engine|loader"
$R clientstate | grep state
if [ "$OPT" != "retail" ]; then
  $R serverkick | grep kicked
fi
$R serverstate | grep -E "c9=|engine"
$R serverstate | grep -E "c9=|engine"
$R clientstate | grep state
$R capsave "Z:$CAP" | grep -v "^BF2042\|^type"
echo "capture written to $CAP"
[ -n "$WALK" ] && python3 "$WALK" "$CAP"
