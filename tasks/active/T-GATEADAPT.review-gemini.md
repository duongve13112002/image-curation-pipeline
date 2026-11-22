# T-GATEADAPT review (Gemini Flash, job gem-gate, 2026-11-23)

Scope: `b263be8..af46148`, workspace notes (brief, delta.diff, task file). Read-only review; no commands run by the reviewer.

**Verdict: PASS.** 0 P0, 0 P1, 0 P2, 2 P3 (left open, recorded here):

- P3-1 `tests/profile/test_approval_adapter.py:25`: `sys.modules[spec.name] = gate` is never removed; `monkeypatch.setitem(sys.modules, spec.name, gate)` would avoid leaking the dynamically loaded gate module across tests.
- P3-2 `tools/agent-workflow/run_approval_gate.py:236`: the `--profile` help says "project-relative profile under configs/", but any project-relative profile is accepted (the test records an overlay under the project's `.tmp/`). Profiles outside the project root are refused: `normalize_profile` raises `GateError` (exit 2) and `src/curation/profile/load.py:102-105` checks every parent in the `extends` chain is under the project. The help text is a protected tool file; change it in a tooling task.

The reviewer confirmed that the adapter reuses `load_profile` (no second parser), that the flattened dump covers the whole resolved profile including `extends`, and that no profile key or source constant was added.
