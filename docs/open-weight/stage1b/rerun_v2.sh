#!/bin/sh
# Queued re-run of the two runs that escalated on repair scope (A I5, B I3), with the revised
# implementation reviewer prompt. Waits for the version-1 launcher to finish so the in-flight
# runs keep their frozen framework, then applies and commits the prompt and runs both in parallel.
cd /Users/andrewodonnell/GitRepos/dev-orchestration || exit 1
set -a; . ./.env; set +a
LAUNCHER=$1
while kill -0 "$LAUNCHER" 2>/dev/null; do sleep 30; done
cp docs/open-weight/stage1b/v2/implementation_reviewer.md src/dev_orchestration/roles/implementation_reviewer.md
git add src/dev_orchestration/roles/implementation_reviewer.md
git commit -q -m "Reviewer prompt: raise a needed test as its own finding naming the test file

A repair may touch only the files its findings name, and a finding names one file, so a
fix that also needs a test escalated the run. Stage 1B version 2.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>" || exit 1
P=".venv/bin/python -I docs/open-weight/stage1b/replay.py --cap-usd 3 --max-hours 3"
$P --config a --label a-v2 --test I5-095-providers > ~/.dev-orchestration/open-weight-screen/stage1b-runs/a-v2.log 2>&1 &
$P --config b --label b-v2 --test I3-093-policy-captures > ~/.dev-orchestration/open-weight-screen/stage1b-runs/b-v2.log 2>&1 &
wait
echo "v2 re-runs done"
