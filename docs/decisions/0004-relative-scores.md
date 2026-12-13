# 0004 — Scores relative to a reference run

- Status: Proposed
- Date: 2026-12-13
- Decided by: the agent, from the maintainer's request for scores comparable at a glance

## Context

[0002](0002-architecture.md) rejected a single 0–1000 score because it hides what is good or bad.
The maintainer asked for a dashboard with scores that compare PCs at a glance. No public data set
covers all our metrics, so an absolute scale would be invented.

## Decision

A score is 100 × the goodness ratio to a **reference run** chosen by the user, one per level (by
default the first full run made while the level has no reference, announced). Ratios are combined with unweighted geometric
means: metrics → benchmark → domain → overall. The overall score is always shown with the domain
scores and the name of the reference. Domains about the state of the PC (`DomainKind.STATE`) have
no score; the network (`CONNECTION`) has one that stays out of the overall score. Without a
reference there are no scores.

## Consequences

Scores of two PCs compare only against the same reference: to compare elsewhere, copy the runs
into one results folder. The overall score covers the modules both runs measured; tests with a
different workload are left out and listed next to it. A metric that
is zero in either run has no ratio and is left out, so deadline misses show in findings and
tables, not in the score. A reference measured on a busy PC raises every later score: the page
says so.

## Alternatives considered

- Absolute scale or fixed baseline shipped in the repository: needs clean runs on a known
  machine (BASE-01 in the [roadmap](../roadmap.md)); possible later, same formula.
- Weights per domain: no objective source for them.
- Arithmetic mean of ratios: its result depends on which run is the reference.
