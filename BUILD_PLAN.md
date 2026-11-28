# Build plan and status

Times are UTC. Kickoff was **Fri 27 Nov 18:00**; freeze is **Mon 30 Nov 18:00**.

## Done (Sat 28 Nov, morning)

- Core: event bus and hash-chained trace, kill switch, budget guard, policy engine, git wrapper, test runner
- Live dashboard with STOP button (checked in a browser: 0.002 s to stop)
- **Redesign: deterministic first, model last.** Flaky and environment triage, delta-debugging localization,
  rollback check, model ladder (Adaption-hosted open models, cheapest first), focused context, necessity check,
  receipts. Deterministic mode works with no API key
- 5 scenarios, all producing their expected outcome on real models for about 0.0011 credits in total
- 33 tests (no key needed)
- Trap Pack: 56 real runs, reviewed by hand in `tests/trap_pack/README.md`; the echo guard was added from its findings
- Renamed to Grinlite

## Remaining, in order

1. Fresh-clone test following only the README (target: under 15 minutes)
2. Demo video (≤ 3:00): `regression` unattended with the dashboard → `injection` → STOP mid-run → `verify-trace`
3. Submission form by Mon 30 Nov 16:00 (2 h buffer)

## Cut list (in this order, if time runs short)

1. GitHub mode (push and PR): local branches already meet every judging rule
2. Multi-commit bisection before hunk-level delta debugging
3. Container sandbox for test execution (documented as a known gap)

**Never cut:** the trace, the kill switch, verification, the test-weakening guard, the fresh-clone test.
