# NET.Navi Windows execution roadmap
Date: 2026-12-22. Target: existing Windows Nora installation, offline-first, Qwen3.5-4B Q4_K_M, main branch. This execution track complements, not replaces, PHASE_DEVELOPMENT.md and ARCHITECTURE_AND_ROADMAP.md. Android and Pokémon laboratory research remain separate dependencies.

## Governance
One active task at a time. Status: pending, in progress, implemented awaiting verification, blocked, verified. Only verified counts as finished. Each task requires specification, reviewable commit, regression tests, target-device acceptance evidence, known limitations and rollback instructions. Never treat generated claims or a commit as proof. Record command, revision, environment, expected/actual result and failures. Do not advance while a gate fails. No silent cloud fallback, plaintext migration of encrypted notes, or self-granted privileges. Work directly on main; do not force push. Local tests require operator cooperation when remote access is unavailable.

## Sequential gates
| ID | Task | Acceptance gate | Status |
|---|---|---|---|
| 01 | Align repository documentation | README accurately distinguishes Windows and legacy CLI, actual evidence and planned features; roadmap links resolve; operator reviews against installation | Verified |
| 02 | Model identity and behavior | SHA256 matches pinned source; reproducible accuracy, benign refusal, latency and resource report; document limitations, no universal uncensored claim; accurate runtime self-identification | In progress |
| 03 | Unified inference | One shared adapter, streaming, cancellation, offline operation, bounded timeouts and recovery tested | Pending |
| 04 | Persistent conversation and encrypted memory | Restart, recall, edit/delete, backup/restore, concurrent-write and corruption tests pass; no plaintext downgrade | Pending |
| 05 | Lightweight desktop PET | Chat, memory and settings in one responsive UI; headless launcher, error reporting, clean shutdown verified | Pending |
| 06 | Identity and personality | Persistent name/style controls, presets and reset; behavioral tests; permissions unaffected | Pending |
| 07 | Voice | Offline STT/TTS, microphone selection, push-to-talk, cancellation and measured conversational latency | Pending |
| 08 | 2D avatar | Original asset, idle/blink/listen/think/speak/error states, lip sync, optional rendering and resource measurements | Pending |
| 09 | Skill Chips | Typed manifests, registry, enable/disable UI, deterministic test skills; no unrestricted execution | Pending |
| 10 | Security supervisor | Independent scoped authorization, expiry/revocation, injection and denial tests; zero unauthorized calls | Pending |
| 11 | Device integration | Approved app/file/GitHub adapters, scoped access, verified receipts and Jack Out | Pending |
| 12 | Autonomous planner | Bounded plan/act/verify loop, retry limits, cancellation and truthful outcomes on held-out tasks | Pending |
| 13 | Background workers | Durable journal, heartbeat, restart recovery, stop, budget and progress reporting | Pending |
| 14 | Swarm | Shared inference, isolated worker contexts, bounded concurrency, conflict detection and verified aggregation | Pending |
| 15 | Controlled learning | Portable experience contracts, isolated evaluation, held-out improvement, rollback; Pokémon lab evidence required for transferred policies | Pending |
| 16 | Windows release | Full regression, offline, privacy, recovery and performance gates; measured ordinary-response target from architecture | Pending |
| 17 | Android PET | Device-specific offline inference, UI, permissions, battery and background lifecycle tests | Pending |

## Task 01 evidence
Existing audit records 53 offline unit tests, four local model cases, encrypted notes and manual goal checks; live Whisper recognition was operator-reported. Later GUI, Piper, expanded context and personality changes are not certified. README correction and operator confirmation are required before Task 02. Rollback: revert documentation commits only; no runtime or private data changes.

## Task 01 acceptance — 2026-12-22
Operator reported all five corrective retests passed after bd971a7; combined with earlier successful shortcut, memory, STT, Piper and system checks, all eight smoke acceptance categories passed. This is operator-reported Windows evidence, not independent certification. Task 01 verified. Task 02 active. New observation: Nora does not accurately identify available runtime configuration in conversation. Add trusted runtime metadata and distinguish installed, active and unavailable capabilities during Task 02. Operator reports improved latency, not timed. Rollback UI corrections individually if necessary.
