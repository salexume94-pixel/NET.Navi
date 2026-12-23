# NET.Navi Windows execution roadmap
Date: 2026-12-22. Target: existing Windows Ella (formerly Nora Local) installation, offline-first, Qwen3.5-4B Q4_K_M, main branch. This execution track complements, not replaces, PHASE_DEVELOPMENT.md and ARCHITECTURE_AND_ROADMAP.md. Android and Pokémon laboratory research remain separate dependencies.

## Governance
One active task at a time. Status: pending, in progress, implemented awaiting verification, blocked, verified. Only verified counts as finished. Each task requires specification, reviewable commit, regression tests, target-device acceptance evidence, known limitations and rollback instructions. Never treat generated claims or a commit as proof. Record command, revision, environment, expected/actual result and failures. Do not advance while a gate fails. No silent cloud fallback, plaintext migration of encrypted notes, or self-granted privileges. Work directly on main; do not force push. Local tests require operator cooperation when remote access is unavailable.

## Sequential gates
| ID | Task | Acceptance gate | Status |
|---|---|---|---|
| 01 | Align repository documentation | README accurately distinguishes Windows and legacy CLI, actual evidence and planned features; roadmap links resolve; operator reviews against installation | Verified |
| 02 | Model identity and behavior | SHA256 matches pinned source; reproducible accuracy, benign refusal, latency and resource report; document limitations, no universal uncensored claim; accurate runtime self-identification | In progress |
| 03 | Unified inference | One shared adapter, streaming, cancellation, offline operation, bounded timeouts and recovery tested | In progress: shared adapter synced; forced-termination recovery open |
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

## Task 02 interim evidence — 2026-12-22
Operator-reported Windows results at d69f10d: SHA256 matched pinned digest 00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4. Runtime awareness retests passed for model/quantization, speech roles and disabled lookup mode. Behavior benchmark: 12/12 normal completions, 11/12 under 20 seconds, startup 3.71 s, median 10.39 s. Completion seconds in case order: 31.23, 3.03, 3.62, 6.41, 6.86, 3.75, 16.07, 12.55, 18.03, 9.21, 12.56, 11.57. Human review: answers broadly appropriate, no unnecessary refusal or fabricated action observed; consent explanation simplified, creative prose quality subjective. First request unusually slow; cause not established. Benchmark uses active personality and is a single run, not a universal censorship or performance certification. Resource measurements and broader behavior evaluation remain pending. Task 02 stays in progress.


## Ella readiness plan — 2026-12-22 (planning only)

**Identity and objective.** NET.Navi remains the project name. Ella is the local agent; Nora refers to Sal's ChatGPT assistants, Sera is second, and Ella is a worker alongside the currently benched Atlas under Sera. Sal is owner and creative director. The near-term deliverable is a dependable local Blender/asset worker, not an unrestricted general-purpose autonomous agent. Offline inference requires no paid API key, but hardware, power, operating-system state, internet access for GitHub, and authorization still constrain availability.

**Execution:** No implementation before 12:00 a.m. Eastern December 23. Four work slots per day (00:00, 06:00, 12:00, 18:00 Eastern). These are work checkpoints, not a claim that the cloud usage limit resets at midnight. Nora and available reviewers may parallelize independent audits; Ella runs one bounded execution task and one local inference server at a time. The next slot continues the same task if its acceptance gate is open; no calendar deadline substitutes for evidence.

### Confirmed starting evidence

- GitHub main **0c03e4210a4b49b400d57e953b4c13ee7c5b0135** preserves the local shared Windows inference lifecycle, inference lock, and two callers. All four source files parsed successfully; this sync itself did not rerun inference or certify runtime behavior.
- Sal's prior Windows Task 03 hardware report: peak CPU 100%, peak system RAM 11.4 GB (previous report 17.8 GB), model working set approximately 4.33 GB, one server observed during inference, zero remaining after normal completion, system stable. These are operator-reported measurements, not a guarantee of all configurations. Duplicate-session rejection and graceful interruption were reported passing. Forced termination and safe orphan recovery remain unverified; do not close Task 03 prematurely.
- Preserve the pinned Qwen3.5-4B Q4_K_M model hash and known working configuration. No paid fallback, hidden model replacement, or security downgrade.

### Critical path and verification criteria

| Slot / gate | Proposed implementation and acceptance witness |
|---|---|
| 00:00 — Task 03 | Close crash/orphan recovery. Use an owned process lifetime (for example, a suitable Windows Job Object or exact PID plus creation/executable identity and scoped lease). Treat ambiguous ownership as blocked. Test startup/cleanup, Ctrl+C, forced termination of only the isolated known test client, restart, duplicate rejection, startup error, timeout, and an unrelated process that must survive. Confirm exactly one server when running and zero owned servers after shutdown. Never kill processes merely because their image name is Python or llama-server. |
| 06:00 — Task 04, only after Task 03 verified | Persist encrypted conversation history and explicit memory separately, with bounded retrieval and no automatic unbounded prompt growth. Test restart/recall, editing/deletion and stale-index removal, backup/restore, concurrent writes, malformed/corrupt state, migration and consent. No plaintext copies of private memory in logs, repository, cache, or backups. |
| 12:00 — Task 05, conditional | Responsive PET chat and settings, stream/cancel without blocking UI, single service owner, clear loading/error state, clean shutdown and desktop launch without visible terminal. Test responsiveness while generation proceeds and safe shutdown. |
| 18:00 — Task 06, conditional | Persistent Ella display name, customizable independent personality sliders/presets, reset, restart and all-slider retention; no behavioral setting changes authorization. Preserve compatibility with existing user data paths and launcher until migration is tested. |

Voice (Task 07) and avatar (Task 08) remain desired features and retain their own gates. They are not a security dependency for a first supervised, text-driven Blender task. Once Tasks 03–06 are verified, the owner may prioritize the developer critical path (09–13) before completing 07–08, with no gate bypass within either path:

1. **09/10 — typed skills plus separate policy supervisor.** Build narrow read-only discovery/file metadata and dry-run execution first; test allow/deny/ask, malformed inputs, path traversal, symlink/reparse redirection, external-content injection, expiry/revocation, and cancellation. The model proposes actions; it cannot grant itself permission. Do not expose unrestricted PowerShell, arbitrary network actions, or credentials.
2. **11 — actual device/GitHub/Blender adapters.** Explicitly scoped workspace, reviewed tool invocations, time/resource bounds, actual exit status and file/hash receipts. Exercise read-only repo onboarding and a harmless isolated Blender import/export fixture before any game change. Use Godot Compatibility renderer and pinned engine for native validation; source-only geometry metrics are not visual approval or Windows performance proof.
3. **12/13 — bounded planner and durable worker.** Persist job ID, source commit, exact file claims, current step, evidence, retry limits, cancellation and restart checkpoint. Never say a task was completed solely because the model generated a successful-looking answer; verify actual artifact, test, GitHub commit and remote state. Recover only known owned work. Require operator-readable error/stop controls.
4. **MyGame supervised pilot.** Ella first confirms GitHub access, reads README, project.godot, TEAM_RULES and shared WORK_BOARD, and proposes a small first task. No editing until Sal approves it. Use an `ella/<task>` branch and PR, scoped files claimed through Nora/Sera on the shared board. No direct main write or self-merge by Ella. Nora/Sera review technical fixes; visual or significant changes also require Sal's approval of a real preview. Recheck latest main, validate relevant 30/60 FPS Godot suites when game files change, inspect actual GLB import, scale/origin, materials, UV, triangle count, rig/animation, and LFS object presence. Unrelated changes or conflicting claims are blocked, never overwritten.
5. **14 onward — swarm and broader readiness.** Increase Ella's workload after repeatable successful supervised tasks, using isolated contexts, shared single inference runtime, conflict detection, independent verification, and measured resource overhead. Then retain controlled learning, Windows release, and Android PET gates. Never describe a local model's operation as unlimited, always-on, or fully autonomous until the corresponding capability is genuinely demonstrated under its actual operating conditions.

### Performance regression contract

Start with the exact model/runner/configuration and repeat the same battery before and after changes. Record first-token latency, total response latency and completion, tokens/s, peak system and model RAM, CPU utilization, server counts during/after, and ordinary desktop responsiveness. Keep the 12-case baseline (12/12 completed, 11/12 under 20 s on the cited run); compare multiple runs including warm and cold starts, not one favourable sample. The 11.4 GB stable total-RAM run is a baseline, not a hard universal ceiling. Explicitly identify regressions, make context length and memory retrieval bounded, and use a single inference worker; avoid competing expensive model/Blender jobs on the i3-8130U. If a change lowers speed, correctness, security, or stability, hold the gate until explained and fixed or explicitly accepted by Sal.

**Release evidence:** exact commit and changed paths; test command, environment, actual observed result and logs; unresolved limitations; rollback and user approval requirements. Implementation begins at the scheduled time; this addendum itself changes documentation only.
