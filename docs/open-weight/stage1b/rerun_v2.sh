#!/bin/sh
# Queued re-run of the three runs that escalated (A I5 and B I3 on repair scope, A I6 on a scratch
# file), with the revised reviewer and worker prompts. Waits for the version-1 launcher to finish so the in-flight
# runs keep their frozen framework, then applies and commits the prompts and runs all three in parallel.
cd /Users/andrewodonnell/GitRepos/dev-orchestration || exit 1
set -a; . ./.env; set +a
LAUNCHER=$1
while kill -0 "$LAUNCHER" 2>/dev/null; do sleep 30; done
cp docs/open-weight/stage1b/v2/implementation_reviewer.md src/dev_orchestration/roles/implementation_reviewer.md
cp docs/open-weight/stage1b/v2/implementation_worker.md src/dev_orchestration/roles/implementation_worker.md
git add src/dev_orchestration/roles/implementation_reviewer.md src/dev_orchestration/roles/implementation_worker.md
git commit -q -m "Role prompts: reviewer names a needed test as its own finding; worker keeps scratch files out of the repo

A repair may touch only the files its findings name, and a finding names one file, so a
fix that also needs a test escalated two runs. A scratch file left outside the scope fence
escalated a third. Stage 1B version 2.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>" || exit 1
P=".venv/bin/python -I docs/open-weight/stage1b/replay.py --cap-usd 3 --max-hours 3"
$P --config a --label a-v2 --test I5-095-providers > ~/.dev-orchestration/open-weight-screen/stage1b-runs/a-v2.log 2>&1 &
$P --config b --label b-v2 --test I3-093-policy-captures > ~/.dev-orchestration/open-weight-screen/stage1b-runs/b-v2.log 2>&1 &
$P --config a --label a-v2 --test I6-091-contract-app > ~/.dev-orchestration/open-weight-screen/stage1b-runs/a-v2-i6.log 2>&1 &
wait
echo "v2 re-runs done"
