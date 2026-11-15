# Plan: one fresh run of each Stage 1B goal on configuration A (not run)

Revised 2026-11-14 to a tiny version that fits the existing key limit. The earlier version was
18 runs at about $8–9 and needed the key raised to $70. It is dropped.

## Goal

Get a firm cost for configuration A (DeepSeek V4.1 Flash in every role) and a first look at
whether its results hold up on the current, frozen framework. Every earlier A result came from
a different framework version, so none can be compared with another.

## What will run

- **Six runs, one per goal:** I1 (092), I2 (094), I3 (093 goal 1), I4 (093 goal 2), I5 (095),
  I6 (091). All start at once. Each takes 40–110 minutes, so about 2 hours in all.
- **Frozen framework** (current commit: version 2 prompts and the repair guard). Prompts, role
  file, requests and hidden tests are unchanged from the last runs. Same sandbox and presets.
- Fresh snapshot per run. Results are labelled `a-r1`.

## Cost: about $1.70, hard stop at $3.50

- **Expected:** about $1.30 by token estimate, times the 1.35 factor the last stage showed, is
  about **$1.70 billed**. That is the mean cost per goal from A's runs so far.
- **Hard stop:** a watcher checks the key's usage every minute and ends all six runs if they
  have cost more than **$3.50 together**. Each run is also capped at about $0.95 billed.
- **No key increase.** The key has $13.69 left; even the hard stop uses a quarter of it.
- **Exact figure:** nothing else will use the key while these run, so the key's movement is
  the exact cost of the six runs, not an estimate. That settles A's cost per run.

## What it will and will not tell us

- **It gives:** an exact cost per run for A; whether each goal finishes and what it scores on
  the frozen framework, set beside the earlier results; and any new escalation cause.
- **It does not give** a reliability rate. One run per goal cannot separate a real difference
  from run-to-run variation, as B's I3 showed (escalated, 11/11, escalated). Reading it as more
  than a spot check would be a mistake.
- If a result looks worth probing (I3 or I5 varied most), two more runs of that goal cost about
  $0.50 and can be added afterwards, separately.

## Needs before starting

Your go-ahead. `repeat_a.py` is written and checked; it starts nothing until it is run.
