# Nora / NET.Navi integration audit

Baseline: 323aa249e2839c9728f0bd840b6796dc9b5515cb. Static review, not a runtime certification.

## Findings
- `nora_local.py`: Windows console, portable llama.cpp server, Qwen3.5-4B GGUF, streamed replies, bounded in-memory conversation, explicit online lookup, single-turn speech with transcript confirmation.
- `apps/desktop/netnavi_cli.py` and `core/inference/runtime.py`: separate CLI and local/cloud streaming abstraction. Preserve explicit backend selection; never silently switch to cloud.
- `local_memory.py`: DPAPI-protected notes with atomic replacement, bounded size and label-based retrieval. `core/memory/store.py`: separate SQLite memory with richer controls. Do not silently migrate encrypted notes into plaintext SQLite.
- `local_goals.py`: persistent manual checkpoints and operator-confirmed completion, not an autonomous scheduler or independent verifier.
- Voice is turn-based, not continuous duplex. No demonstrated durable worker, swarm coordinator or task recovery.
- Account/vault scripts, binaries and model files were excluded from the integration commit. Fresh checkout cannot be assumed fully functional.
- The existing CI workflow runs Linux offline unit tests; its push filters omit root Nora scripts and its PR filters omit core and desktop code. Windows DPAPI, speech and real model behavior need separate validation.
- Privacy gap: root private/ is not explicitly ignored in the baseline .gitignore, although the README warns against sharing it. Add exclusion before any broad staging. Audit generated data and provider configuration paths as well.

## Implementation order and acceptance gates
1. Protect local state and document reproducible Windows setup; verify fresh checkout, missing-dependency errors and offline operation.
2. Add regression coverage for root scripts, Windows memory and intent handling. Record actual test results, not inferred passes.
3. Unify inference through a backend interface with streaming, cancellation, bounded time and truthful errors. Keep both existing launchers until parity is measured.
4. Unify memory interface with encrypted Windows storage, provenance, correction and deletion. Require explicit migration and backup; no downgrade to plaintext.
5. Add durable task journal and state machine (queued/running/blocked/completed/failed/cancelled), restart recovery, leases, retry limits and verified receipts.
6. Add independent authorization supervisor and scoped skill registry before autonomous tool execution. Deny by default; require approval for destructive actions, external writes, account operations and sensitive data transfers.
7. Add bounded background worker with stop control, heartbeat, budgets and progress reports. Test process termination and restart. A powered-off laptop requires a separate running host.
8. Add multi-agent coordinator with shared task IDs, isolated workspaces, bounded concurrency, conflict detection and independent verification. On modest CPU hardware, default to sequential model inference.
9. Improve voice to cancellable speech, push-to-talk and optional duplex after latency and privacy tests. Preserve text fallback.
10. Add GitHub/development skills with explicit repository scope, reviewable diffs, tests and verified results. Never grant model unrestricted shell or credentials.
11. Benchmark actual target hardware, document failures and rollback. Preserve offline-first design and optional explicitly authorized remote compute.

## Current status
Static audit only. No runtime tests executed in this review. No production autonomy, continuous voice or swarm capability is claimed. See ARCHITECTURE_AND_ROADMAP.md for trust boundaries and PHASE_DEVELOPMENT.md for original product goals.

## Windows baseline — 2026-12-22

Operator-reported results: 53/53 offline unit tests passed; encrypted memory, recall, correction and routing checks passed; local model startup 4.26 seconds; goal tracker passed. Model integration case 1 failed to acknowledge the final requested configuration; subsequent cases were not reached. Commit f244821 adds explicit intent-versus-execution guidance without changing the test. Retest pending. Qwen3.5-4B Q4_K_M is the selected Windows local model; smaller legacy benchmark models remain historical evaluation targets, not the selected production model.

### Retest at 7dc405b
Operator-reported Windows self-test: PASS, all four integration cases. Startup 3.88 s. First-token/complete seconds: intent 23.62/25.97; recall 25.45/27.71; arithmetic 23.44/28.57; synthesized speech fixture 2.54/4.72. Mean completion 21.7425 s; three of four exceed the provisional 20-second target. This is one run, not a representative performance benchmark. Intent fix validated on this run; live microphone and continuous voice remain unverified.
