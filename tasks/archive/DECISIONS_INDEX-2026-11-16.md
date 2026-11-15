# Decisions index archive, 2026-11-16

Condensed rows 23-100 of `tasks/DECISIONS_INDEX.md` as of 2026-11-16, verbatim and in their original order (same id, date and `applied:` marker as the live rows were; the full rows are in [the 2026-11-15 archive](DECISIONS_INDEX-2026-11-15.md)). Moved by T-DOCS-CONDENSE-2.

| ID | Date | Decision | Source | Applied |
| --- | --- | --- | --- | --- |
| 23 | 2026-11-10 | Keep `tools/agent-workflow` (multi-agent tooling) and make it ... | user answer ("giữ để agent sử ... | applied: .agents/project.json, tools/agent-workflow/setup_project.py, .agents/skills/agent-setup/SKILL.md |
| 24 | 2026-11-10 | Agent CLIs in use: Claude Code, Codex CLI and Antigravity (`agy`) | user answer | applied: .agents/project.json, .agents/policy/PM_POLICY.md |
| 25 | 2026-11-10 | Keep the PM / DELEGATE orchestration model, condensed | user answer | applied: AGENTS.md, .agents/ORCHESTRATION.md, .agents/policy/PM_POLICY.md |
| 26 | 2026-11-10 | Fable 5.1 becomes Fable 5.2; follow Anthropic's model-choice ... | user message | applied: .agents/policy/PM_POLICY.md, tools/agent-workflow/codex_profiles.json, docs/note/N093-claude-model-selection.md |
| 27 | 2026-11-10 | The Vietnamese user prompts live outside the repository, next to ... | user message | applied: README.md, docs/README.md |
| 28 | 2026-11-10 | All three agent CLIs run on subscriptions: agents check 5-hour and ... | user message | applied: .agents/policy/PM_POLICY.md, .agents/policy/USER_STANDING_RULES.md |
| 29 | 2026-11-10 | Agents (orchestrator included) must keep context, stay on the main ... | user message | applied: .agents/policy/PM_POLICY.md, .agents/policy/AGENT_BRIEF_FOOTER.md, .agents/policy/AGENT_TASK_TEMPLATE.md |
| 30 | 2026-11-10 | Deliver the result as a zip; no remote push | user answer | applied: README.md |
| 31 | 2026-11-10 | Do not write the dataset scale (number of images or keyword folders) ... | user message | applied: tasks/REQUIREMENTS.md, docs/architecture.md, docs/gpu-execution.md |
| 32 | 2026-11-10 | Two input modes: free-style (folder names are ignored; no concept ... | user answer | applied: tasks/REQUIREMENTS.md, docs/architecture.md, configs/curation.example.yaml |
| 33 | 2026-11-10 | Without a text file the folder name is the concept name | user answer | applied: tasks/REQUIREMENTS.md, docs/stages/S3-concept-scores.md |
| 34 | 2026-11-10 | No fixed hardware in rules or design: check VRAM before GPU use and ... | user message | applied: AGENTS.md, docs/gpu-execution.md, docs/dev-machine.md |
| 35 | 2026-11-10 | Open questions are answered in one table with the PM's proposals ... | user answer | applied: tasks/DECISIONS_INDEX.md |
| 36 | 2026-11-10 | Mapping CSV has three columns: folder name, proper name (optional ... | user answer 3 | applied: tasks/REQUIREMENTS.md, configs/curation.example.yaml |
| 37 | 2026-11-10 | Animated images are excluded from the output | user answer 6 and follow-up | applied: docs/stages/S0-integrity.md, configs/curation.example.yaml |
| 38 | 2026-11-10 | Inputs are images only: no source URL or licence handling | user answer 7 | applied: tasks/REQUIREMENTS.md, contracts/README.md |
| 39 | 2026-11-10 | Review is done by agent CLIs. The user will provide a labelled subset ... | user answer 8 and follow-up | applied: docs/stages/S8-policy.md, docs/stages/G-ground-truth.md |
| 40 | 2026-11-10 | NSFW and watermark handling as proposed (questions 9, 10), from model ... | user answers 9, 10 | applied: docs/stages/S5-soft-flags.md, configs/curation.example.yaml |
| 41 | 2026-11-10 | Text-heavy: excluding screenshots and documents is optional, default ... | user answer 11 | applied: docs/stages/S5-soft-flags.md |
| 42 | 2026-11-10 | AI-generated: as proposed, plus model detection where possible | user answer 12 | applied: docs/stages/S5-soft-flags.md, configs/curation.example.yaml |
| 43 | 2026-11-10 | No limit on concepts per image; a configurable limit defaults to none ... | user answer 13 | applied: tasks/REQUIREMENTS.md, configs/curation.example.yaml |
| 44 | 2026-11-10 | No move; a Parquet or Arrow manifest relative to the input root with ... | user answer 14 | applied: docs/stages/S9-export.md, contracts/README.md |
| 45 | 2026-11-10 | Operating point as proposed (recall at least 0.98, review at most 5%) | user answer 15 | applied: tasks/REQUIREMENTS.md, configs/curation.example.yaml |
| 46 | 2026-11-10 | Everything is stored in Arrow or Parquet; every stage is resumable | user message | applied: AGENTS.md, tasks/REQUIREMENTS.md |
| 47 | 2026-11-10 | No brute force and no rule-based logic: approximate neighbour search ... | user message and follow-up | applied: AGENTS.md, docs/stages/S4-dedup.md, docs/stages/S6-router.md |
| 48 | 2026-11-10 | Policy does not name the orchestrator's model | user message ("đừng nói agent ... | applied: .agents/policy/PM_POLICY.md |
| 49 | 2026-11-10 | A mock `dataset/` folder with a README lives in the repository so ... | user message | applied: dataset/README.md, configs/curation.example.yaml |
| 50 | 2026-11-10 | No known-content hash list is available | user answer | applied: tasks/STATUS.md |
| 51 | 2026-11-10 | The VLM runs on the user's own backend, called over HTTP in OpenAI ... | user answers 1, 3, 4 | applied: docs/stages/S7-vlm.md, configs/curation.example.yaml, AGENTS.md |
| 52 | 2026-11-10 | The repository names no production VLM; the model is a profile value | user answer 10 | applied: docs/stages/S7-vlm.md, docs/rules/VLM_VERIFIER_RULES.md |
| 53 | 2026-11-10 | Without token logprobs the scorer switches to a structured answer ... | user answer | applied: docs/stages/S7-vlm.md, contracts/vlm-request.md |
| 54 | 2026-11-10 | A VLM parameter the provider does not support is dropped with a ... | user answer 5 | applied: contracts/vlm-request.md, configs/curation.example.yaml |
| 55 | 2026-11-10 | Silver labels: try the test model for real; if it fails against gold ... | user answer | applied: docs/stages/G-ground-truth.md, configs/curation.example.yaml |
| 56 | 2026-11-10 | Working data stays in the repository for now, under a configurable ... | user answer 2 | applied: AGENTS.md, configs/curation.example.yaml |
| 57 | 2026-11-10 | The agent never uses kubectl and never asks about storage: the user ... | user answers 12, 13 | applied: docs/storage-backends.md, tasks/IMPLEMENTATION_PLAN.md |
| 58 | 2026-11-10 | Quota: no threshold by default; use each provider until its quota ... | user answers 8 and follow-up | applied: .agents/policy/PM_POLICY.md, .agents/policy/USER_STANDING_RULES.md |
| 59 | 2026-11-10 | Cloud API keys live in files under `.secrets/` | user answer 7 | applied: configs/curation.example.yaml, docs/rules/VLM_VERIFIER_RULES.md |
| 60 | 2026-11-10 | Accepted as proposed: storage layer, overlays and scratch tier (6) ... | user answers 6, 9, 11, 14 and ... | applied: .agents/policy/PM_POLICY.md, docs/gpu-execution.md, docs/stages/S5-soft-flags.md |
| 61 | 2026-11-10 | Everything must work on the dev machine first, end to end; the user ... | user answers 2 and 5 | applied: docs/execution.md, tasks/active/T-002-environment-report.md, tasks/REQUIREMENTS.md |
| 62 | 2026-11-10 | A read-only or documentation task (T-002, T-003) starts when the user ... | user answer 1 | applied: AGENTS.md |
| 63 | 2026-11-10 | The user reads Step 0 only for tasks touching product meaning ... | user answer 3 | applied: .agents/policy/PM_POLICY.md |
| 64 | 2026-11-10 | The orchestrator commits and pushes, without an AI attribution ... | user answer 4 | applied: AGENTS.md |
| 65 | 2026-11-10 | Items left unsure or unreviewed after agent review stay in the output ... | user answer 6 | applied: contracts/README.md, configs/curation.example.yaml, docs/stages/S9-export.md |
| 66 | 2026-11-10 | `no_match` is configurable and by default kept with empty tags; kept ... | user answer 7 | applied: contracts/README.md, configs/curation.example.yaml, docs/execution.md |
| 67 | 2026-11-10 | Non-image files appear in the manifest with `remove=true` (concept ... | user answers 8 and 9 | applied: contracts/README.md, docs/execution.md, configs/curation.example.yaml |
| 68 | 2026-11-10 | A tag is the concept name verbatim: line 1 of the concept text file ... | user answer 11 | applied: contracts/README.md, docs/stages/S3-concept-scores.md |
| 69 | 2026-11-10 | Calibration uses a cloud API under a user-given call budget until the ... | user answer 12 | applied: configs/curation.example.yaml, docs/stages/S7-vlm.md |
| 70 | 2026-11-10 | Animated means several frames in GIF, APNG or WebP only; other ... | user answer 10 | applied: docs/stages/S0-integrity.md, contracts/README.md |
| 71 | 2026-11-10 | No threshold is guessed: agents run an experiment on ground truth or ... | user message | applied: tasks/REQUIREMENTS.md, AGENTS.md, docs/execution.md |
| 72 | 2026-11-10 | Agent review runs on the dev machine: the pipeline exports review ... | user answer 5 | applied: docs/execution.md, docs/stages/S8-policy.md |
| 73 | 2026-11-10 | When an agent is finished and no longer needed, the orchestrator ... | user message | applied: .agents/ORCHESTRATION.md, .agents/policy/PM_POLICY.md, AGENTS.md |
| 74 | 2026-11-10 | The Vietnamese user prompts outside the repository are reduced to the ... | user message | applied: README.md |
| 75 | 2026-11-11 | CI visibility toggle: for every GitHub Actions run the repository is ... | user message ("khi github ... | applied: AGENTS.md, docs/rules/PLATFORM_GPU_RULES.md |
| 76 | 2026-11-11 | Every CI run covers the latest Linux and Windows runners ... | user message, answer 3 | applied: AGENTS.md, docs/rules/PLATFORM_GPU_RULES.md |
| 77 | 2026-11-11 | CI runs everything regardless of failures that existed before ... | user message ("github action ... | applied: AGENTS.md, docs/rules/PLATFORM_GPU_RULES.md |
| 78 | 2026-11-11 | Ask mode: the user is often away, so the PM decides (conservative ... | user message, answer 5 | applied: AGENTS.md |
| 79 | 2026-11-11 | A concept may carry several keywords: line 1 of the concept text file ... | này dc config default") | applied: contracts/README.md, configs/curation.example.yaml, tasks/REQUIREMENTS.md |
| 80 | 2026-11-11 | The test set is `dataset/real_dataset/` (supplied by the user); the ... | user message | applied: tasks/STATUS.md |
| 81 | 2026-11-11 | Multi-keyword concepts: the folder is one composite concept checked ... | user answers 1 to 5 of ... | applied: contracts/README.md, docs/stages/S6-router.md, docs/stages/S7-vlm.md, docs/stages/S8-policy.md, docs/stages/G-ground-truth.md, dataset/README.md |
| 82 | 2026-11-11 | On the dev machine the PM downloads the model files (and the ... | user answer 2 ("bạn tự tải và ... | applied: models/README.md |
| 83 | 2026-11-11 | Letter case does not distinguish keywords: two keywords that differ ... | user answer 3 ("Tui nghĩ ko ... | applied: contracts/README.md, docs/stages/S3-concept-scores.md, docs/implementation-notes.md |
| 84 | 2026-11-11 | Approved PM proposals of T-KW: an image of a multi-keyword folder ... | user answers 4 and 5 ("Ok ... | applied: docs/implementation-notes.md, docs/stages/S7-vlm.md, contracts/README.md |
| 85 | 2026-11-11 | Smoke tests on the dev machine's GPU may run while the user is away ... | user answer 1 | applied: tasks/STATUS.md |
| 86 | 2026-11-11 | Implementation is started for T-003 (code part), T-005 to T-013c ... | user message ("BẮT ĐẦU ... | applied: tasks/STATUS.md |
| 87 | 2026-11-11 | Model downloads on the dev machine are capped at 40 GB (PM default ... | user answer 2 | applied: tasks/STATUS.md |
| 88 | 2026-11-11 | Paid cloud VLM calls are allowed only to test that the pipeline ... | user answer 3 | applied: tasks/STATUS.md |
| 89 | 2026-11-11 | Every VLM request has an image preparation step set by one profile ... | user answer 3 ("resize keep ... | applied: docs/stages/S7-vlm.md, contracts/vlm-request.md, configs/curation.example.yaml, configs/curation.dev.example.yaml |
| 90 | 2026-11-11 | `dataset/real_dataset/` is the default data for tests and the pilot ... | user answer 4 | applied: tasks/STATUS.md |
| 91 | 2026-11-11 | The write guard may be loosened so the PM can delete the chat history ... | user answer 5 | applied: tools/agent-workflow/agy_purge.py, tools/agent-workflow/README.md, tasks/STATUS.md |
| 92 | 2026-11-11 | Running on several machines (multi-node) is not built now but will ... | user message ("Hiện tại thì ... | applied: tasks/STATUS.md |
| 93 | 2026-11-11 | The three credential files the user placed in `.secrets/` (Hugging ... | user answer 1 ("đúng nha") | applied: tasks/STATUS.md |
| 94 | 2026-11-11 | Decision 91 as carried out is approved: the shell guard stays ... | user answer 2 ("ok nha") | applied: tasks/STATUS.md |
| 95 | 2026-11-11 | T-014 pilot: the main VLM is `llama-server` on the dev GPU; the two ... | user answer 3 ("đúng rùi nha") | applied: tasks/STATUS.md |
| 96 | 2026-11-11 | T-TOOL-4 (the list of small tooling defects) is done in parallel with ... | user answer 4 ("nếu dc triển ... | applied: tasks/STATUS.md, tasks/active/T-TOOL-4-tooling-list.md |
| 97 | 2026-11-11 | If T-005a (storage layer) still fails its review after the third ... | user message ("tui ok với câu ... | applied: tasks/STATUS.md |
| 98 | 2026-11-11 | Temp trees of Codex jobs on Windows: the Codex sandbox mode stays ... | user message ("Chọn cách 1 ... | applied: tasks/active/T-TOOL-4-tooling-list.md, tasks/STATUS.md |
| 99 | 2026-11-11 | Codex may be used until its usage is exhausted (no need to save the ... | user message ("Bạn cứ dùng ... | applied: tasks/STATUS.md |
| 100 | 2026-11-11 | PM supervisor: while the PM waits for a quota reset the supervisor ... | user message ("nếu bạn chờ ... | applied: .agents/policy/USER_STANDING_RULES.md |
