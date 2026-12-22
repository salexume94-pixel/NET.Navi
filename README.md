# NET.Navi
Offline-first, operator-controlled personal AI companion inspired by Mega Man Battle Network. This is a development prototype, not a completed autonomous assistant.

## Windows Nora (current development target)
The root nora_local.py uses portable llama.cpp and Qwen3.5-4B Q4_K_M. Model and runtime binaries are local dependencies, not included in Git. The Control Center uses Python Tkinter. Existing installations can update from main:

```powershell
git pull --ff-only origin main
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Create Nora Shortcut.ps1"
```

The desktop shortcut is designed to open the Control Center without a console. Chat currently opens separately. Run python nora_local.py for direct console chat. A fresh checkout is not yet a verified complete installer.

## Evidence and limitations
| Capability | Status |
|---|---|
| Local inference, explicit encrypted notes, manual goal tracking | Operator-reported baseline tests passed |
| Offline unit tests | 53 passed at earlier baseline, not current revision certification |
| Whisper microphone recognition | Operator-reported successful transcription |
| Piper TTS, expanded context, personality settings, Control Center, shortcut | Implemented, current Windows verification pending |
| Conversation history | Bounded session context; persistent transcripts not implemented |
| Online lookup | Explicit commands; not autonomous research |
| Skill registry, supervisor, durable workers, swarm, animated avatar, controlled learning | Planned, not complete |
| Model refusal behavior and current performance | Not yet certified |

Windows notes use DPAPI via local_memory.py; private data stays outside Git. Personality instructions are local plaintext. Close chat before editing notes in the Control Center to avoid conflicting writes. Voice is turn-based, not full duplex. Account helpers and credentials are not distributed with this repository.

## Development governance
- [Windows execution roadmap](docs/WINDOWS_EXECUTION_ROADMAP.md): sequential implementation and acceptance gates.
- [Integration audit](docs/INTEGRATION_AUDIT.md): baseline findings and historical test evidence.
- [Phase development](docs/PHASE_DEVELOPMENT.md): original cross-platform and learning research direction.
- [Architecture](docs/ARCHITECTURE_AND_ROADMAP.md): canonical interfaces and trust boundaries.
- [NET.Navi reference](docs/NETNAVI_REFERENCE.md): franchise concepts and research.

## Legacy independent prototype
apps/desktop/netnavi_cli.py and core/inference/runtime.py implement a separate Ollama/local-cloud streaming prototype. Its SQLite memory is plaintext, not the Windows Nora DPAPI store. Do not migrate private notes without explicit authorization and encryption safeguards.
See [streaming inference](docs/STREAMING_INFERENCE_MVP.md), [legacy memory](docs/LOCAL_MEMORY.md), and [benchmark tools](tools/benchmark/README.md). Historical small-model benchmarks are not measurements of the selected Windows 4B model.

## Verification
```powershell
python -m unittest discover -s tests -p "test_*.py" -v
python nora_local.py --self-test
python nora_local.py --test-goals
python nora_local.py --test-mic
```
Run with required local dependencies installed. Report actual results and failures; CI does not certify Windows speech, DPAPI or real model behavior. No phase is complete without its acceptance evidence.
