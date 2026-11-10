# Image curation pipeline

A documentation-first repository for designing and then building a funnel that curates crawled images (any number, any folder layout) for text-to-image training. **Status: design documents, configuration examples, a backlog and the multi-agent tooling. No pipeline code yet**; implementation starts only on the user's explicit command ([AGENTS.md](AGENTS.md)).

## Layout

| Path | What lives there |
| --- | --- |
| [AGENTS.md](AGENTS.md) | The single rule file for every agent (Codex and Antigravity read it; [CLAUDE.md](CLAUDE.md) imports it) |
| [docs/](docs/README.md) | The pipeline design: [architecture](docs/architecture.md), [stages S0-S9 and G](docs/stages/README.md), storage, GPU, environments, [engineering rules](docs/rules/), [research notes](docs/note/README.md) |
| [contracts/](contracts/README.md), [configs/](configs/curation.example.yaml), [prompts/](prompts/README.md) | Data contracts and schemas, example profiles, VLM prompt contracts |
| [tasks/](tasks/STATUS.md) | Project state: status, requirements, plan, decisions, lessons, active task briefs, archive |
| [.agents/](.agents/ORCHESTRATION.md) | How agents work: [project binding](.agents/project.json), orchestration, [policy](.agents/policy/PM_POLICY.md), [skills](.agents/skills/) |
| [tools/agent-workflow/](tools/agent-workflow/README.md) | Multi-agent tooling: worker launcher (Claude, Codex), hooks, brief lint, usage and quota, setup |
| `models/`, `.secrets/` | Local model artifacts and credentials, Git-ignored |

## Start here

1. Set up the agent tooling on this machine: `python -m venv .venv`, then `.venv/bin/python -B tools/agent-workflow/setup_project.py apply` and `... check` (Windows: `.venv\Scripts\python.exe`). Guide: [docs/agents/README.md](docs/agents/README.md).
2. Read [tasks/STATUS.md](tasks/STATUS.md) for the current state and the questions waiting for you.
3. Open Claude Code in this folder and paste the opening prompt kept outside the repository (`../user-prompts/session-start.vi.md`).

## Provenance

The pipeline design is the PM's proposal ([N000](docs/note/N000-proposal-provenance.md)) reviewed against the user's DOCX design. The agent tooling and policies came from a sibling project and were rebound on 2026-11-10; the seed text is archived verbatim in [tasks/archive/seed-2026-11-09/](tasks/archive/seed-2026-11-09/).
