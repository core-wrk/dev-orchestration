#!/bin/sh
# Planted-flaw plan-review test: 14 plans x 2 models x 3 repeats = 84 reviews, in four parallel
# lanes (two per model) through the Stage 1B presets. Run only after the answer key is approved.
cd /Users/andrewodonnell/GitRepos/dev-orchestration || exit 1
set -a; . ./.env; set +a
export SCREEN_PARALLEL=1  # shared spend counter: cost comes from tokens
R="--round plan-review --route dsflash=@preset/dorch-deepseek --route qwen=@preset/dorch-qwen --repeat 3"
S=".venv/bin/python -I docs/open-weight/screen/run_screen.py"
L=~/.dev-orchestration/open-weight-screen/stage1b-runs
G1="PC1-092-clean,PF1-092-planted,PC2-094-clean,PF2-094-planted,PC3-093-clean,PF3-093-planted,PR1-094-flawed-plan"
G2="PC4-093-clean,PF4-093-planted,PC5-095-clean,PF5-095-planted,PC6-091-clean,PF6-091-planted,PR2-094-clean-plan"
for m in dsflash qwen; do
  $S $R --models $m --tests $G1 > $L/pr-$m-1.log 2>&1 &
  $S $R --models $m --tests $G2 > $L/pr-$m-2.log 2>&1 &
done
wait
echo "plan review runs done"
