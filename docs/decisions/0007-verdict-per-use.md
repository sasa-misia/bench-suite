# 0007 — A verdict per use, with limits from outside

- Status: Proposed
- Date: 2026-12-28
- Decided by: the agent, from the maintainer's request for a base metric that says whether a PC
  is good enough

## Context

Scores ([0004](0004-relative-scores.md)) say how a PC compares with a reference, never whether it
is enough. With four PCs measured there are too few data for a ranking ("better than 70% of
PCs"), and an average PC of ours as the yardstick would be an invented scale.

## Decision

Next to the scores, five uses (live audio, recent games, video, local AI, programming) each get
**suitable, borderline or not suitable**, from a few metrics held against limits that come from
outside the suite: published specifications, studies, or real time by definition. The limits,
their sources and the assumptions are in `parameters/uses.py`; the report shows the numbers that
decided and the sources. A missing measure, or one taken on a busy PC, gives no verdict.

## Consequences

One run on one PC gives an answer without a reference. The scores do not change. A verdict rests
on one to three numbers, so it is called a first indication; the games one compares raw GPU power
with two consoles and is not a frame rate. Limits age: a new console or model size means
reviewing them.

## Alternatives considered

- One overall "good or bad" number: a PC fine for audio can be useless for games.
- Percentiles over collected runs: needs many more PCs, and clean ones (BASE-01 in the
  [roadmap](../roadmap.md)).
- Frame rates of `gpu.raster` as limits: nobody publishes what our scene should reach.
