#!/bin/sh
# Stage 1B version 3: re-run the runs that hit the repair scope stop (A I5 and B I3 in version 1,
# A I6 in version 2) with the corrective-retry guard on top of the version 2 prompts.
cd /Users/andrewodonnell/GitRepos/dev-orchestration || exit 1
set -a; . ./.env; set +a
P=".venv/bin/python -I docs/open-weight/stage1b/replay.py --cap-usd 3 --max-hours 3"
L=~/.dev-orchestration/open-weight-screen/stage1b-runs
$P --config a --label a-v3 --test I5-095-providers > $L/a-v3-i5.log 2>&1 &
$P --config b --label b-v3 --test I3-093-policy-captures > $L/b-v3-i3.log 2>&1 &
$P --config a --label a-v3 --test I6-091-contract-app > $L/a-v3-i6.log 2>&1 &
wait
echo "v3 re-runs done"
