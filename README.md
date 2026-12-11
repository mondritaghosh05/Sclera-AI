# ScleraAI

A voice-first AI co-pilot (assistant, study partner, co-researcher) built as a modular monorepo running locally on Windows using free-tier and open-source components.

## Architecture Overview

- **Small core + pluggable modules**: `core/` provides the orchestrator, event bus, tool registry, memory, persona, provider manager, and safety/audit gates.
- **Everything is a tool**: All capabilities register typed JSON-schema tools in `tool_registry.py`.
- **Everything emits events**: Modules communicate exclusively via `event_bus.py` without importing each other.
- **Verify, do not trust**: Math is verified with SymPy; claims are grounded in retrieved citations.
- **Human in the loop**: Side-effecting actions require explicit confirmation.

## Quick Start (Phase 0)

1. Copy `.env.example` to `backend/.env` and configure your keys (already pre-populated if provided).
2. Create a Python 3.11+ virtual environment and install dependencies:
   ```powershell
   python -m venv backend\.venv
   backend\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   ```
3. Run the backend server:
   ```powershell
   uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
   ```
   *(Optional: to let Sclera open new tabs directly inside your existing Microsoft Edge window alongside `http://localhost:5173`, launch Edge with `--remote-debugging-port=9222`, e.g. `msedge.exe --remote-debugging-port=9222 http://localhost:5173`.)*
4. Check health & provider status:
   - `GET http://127.0.0.1:8000/health`
   - `GET http://127.0.0.1:8000/api/status/providers`
   - `POST http://127.0.0.1:8000/api/session/hello`
5. Run tests:
   ```powershell
   pytest backend/tests
   ```
