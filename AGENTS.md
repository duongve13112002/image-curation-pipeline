# Agent Working Rules and Project Mission

Release 0.2, 2026-11-10. **This file is the single rule source** for Claude Code (through `@AGENTS.md` in [CLAUDE.md](CLAUDE.md)), Codex and Antigravity (`agy`), which read it directly. Edit only this file; keep sections 1-13 numbered. Apply parent-workspace instructions too, reconciling, never overwriting another repository's rules. Provenance of rules: [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); the seed text is archived verbatim in [tasks/archive/seed-2026-11-09/](tasks/archive/seed-2026-11-09/).

## Non-negotiable gates

> [!IMPORTANT]
> **Before any runtime edit:** copy [.agents/policy/AGENT_TASK_TEMPLATE.md](.agents/policy/AGENT_TASK_TEMPLATE.md) into the task file and complete `Configuration impact`.
> **Before completion:** give the row-by-row `Configuration audit` and its tests. A missing row, ignored setting, hidden material default or unclassified literal fails the task.
> **Code starts only after an explicit user command** (`BẮT ĐẦU IMPLEMENTATION <task>`, from T-005). Read-only and documentation tasks (T-002, T-003) start when the user approves their Step 0 plan with any message.

## 1. Language

- With the user: the conversation's language (Vietnamese). Everything in the repository is English: docs, notes, code, identifiers, comments, configuration, test names, commit messages, briefs, runtime prompts.
- Other languages only where the task needs them (multilingual fixtures, quotations, proper names, folder names, concept text files and the mapping CSV), kept verbatim; never translate user evidence or data.

## 2. Understand before changing

- Analyse behaviour, inputs/outputs, constraints, acceptance criteria, risks and missing information first; give a short analysis and a plan with reasons.
- Never silently guess product semantics, edit permissions, model identity, API behaviour or deployment settings; ask, and meanwhile do only independent, clear work.
- **Step 0:** every task not marked `trivial` starts with the template's Step 0 (unknowns, at most 5 ranked questions, a plan with a checkable finish line). A file-changing task then stops until its plan is read; read-only roles, lite-lane tasks and user-approved scopes continue (decision 329).
- **User away (the default, decision 78): never block.** Take the conservative reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", ask in chat, continue. Only a plan the user must read waits.
- **Check settled points first:** before asking, search `tasks/DECISIONS_INDEX.md`, `tasks/STATUS.md` and `recall.py search`; never re-ask a settled point.

## 3. Research and evidence

- Read relevant code, callers, tests, configuration and docs before changing; never invent modules or claim to have read missing files.
- **Research gate:** every brief lists `Research required before code`; every handoff has a `Research evidence` table (template). Verify every external API in the installed version (arguments, return types, device, dtype, lifecycle).
- Classify claims: documented, source-verified, experiment, assumption. Record each external claim in [docs/note/](docs/note/README.md) and update its index. A research agent's number is a lead until the primary source is re-read (R-008).
- Plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); keep [tasks/STATUS.md](tasks/STATUS.md) current.

## 4. Environments and platforms

- **Install nothing outside the project.** Python packages go only into the project `.venv` (`python -m pip` there); never system, user-site, global (`pip --user`, `npm -g`, `pipx`) or another project's packages, and never system tools (`apt`, `winget`, `choco`, `brew`, installers, drivers). A missing tool or runtime is reported to the user, never installed outside the root. Production model servers are not part of this repository: the VLM runs on the user's own backend or a cloud provider (decision 51). CPU and GPU dependency profiles stay separate; never fabricate a lockfile ([docs/dependencies-and-environments.md](docs/dependencies-and-environments.md)).
- **Windows and Linux are supported.** Shared logic embeds no OS-specific separators, shell syntax, signals or temp behaviour; native artifacts name their platform.
- Worktrees, builds, CI, temp cleanup, GPU scaling: read [docs/rules/PLATFORM_GPU_RULES.md](docs/rules/PLATFORM_GPU_RULES.md) first.
- CI (decisions 75-77): every run covers `ubuntu-latest` and `windows-latest` and the whole suite; the repository is public only while a run is in progress and private again after it, green or red; defects CI reveals in this repository's code are fixed unasked; hardware-specific tests are `not_run` where unavailable.

## 5. Complete, configurable behaviour

- **No hardcoded deployment or user choices.** Models, providers, endpoints, devices, workers, precision, thresholds, budgets, seeds, timeouts, retries, directories and inference settings are validated profile values. Source never pins one with a single-value `Literal`, never caps it with a constant and never hard-wires a route; a missing field is refused.
- **Allowed literals:** wire/schema constants, immutable artifact identity, bounded parser/protocol limits, real safety invariants. Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent. Classify every retained literal in the changed path: `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only` or `defect`.
- **Configuration audit:** every user value has validated config, an example profile, a non-default override test and a refusal test (columns in the template).
- **No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behaviour; test doubles only in labelled tests. Report missing information and unfinished work truthfully.
- Comments: concise English on intent and tradeoffs. Self-review every acceptance criterion and audit row before handoff; never claim an unperformed review.

## 6. Artifacts, storage and secrets

- **Everything stays under the project root** (`models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/`, build and output directories); never the user home, OS temp or a global cache. Working data (thumbnails, embeddings, tables, manifests) lives under `data_root`: default `data/` (Git-ignored); a relative path must resolve inside the project, an absolute path or object-store URI is the user's choice (decisions 56, 366); input roots are read only.
- Validate configurable paths after resolving links; an outside path fails clearly. Configure every library and subprocess so it cannot fill global caches.
- **Models:** configured local artifacts first, verified by repository, revision, file, size, hash and platform; acquire only from the pinned source when policy permits; never substitute ([docs/model-storage.md](docs/model-storage.md)).
- **Finished agents (decision 73):** when an agent is done and unneeded, the orchestrator deletes its worktree and branch, its scratch and junk files and its chat history in its CLI (Claude Code, Codex, Antigravity), per [ORCHESTRATION](.agents/ORCHESTRATION.md) section 4.
- **Temp files:** remove your own `.tmp/` trees before handoff, keeping small cited reports; never delete `models/`, `.venv*/`, `.secrets/`, `runs/` evidence or a tree in use; never recurse through links.
- **Secrets:** only in Git-ignored `.secrets/`; agents, shells and review tools never open, list, search, copy or print them. Only project Python loads a credential at runtime and passes it straight to the SDK, never logging or persisting it; tests use owned dummies, never real or relocated credentials ([.secrets/README.md](.secrets/README.md)).

## 7. Testing

- Test all behaviour. The agent environment is CPU-only unless a GPU is detected and the task authorizes it; production GPU jobs run only when the user authorizes them; the dev machine runs smoke tests only ([docs/dev-machine.md](docs/dev-machine.md)).
- Default suite: bounded CPU tests, tiny synthetic fixtures, labelled doubles; no large downloads, heavy inference or paid calls. Tool tests run through `tools/agent-workflow/test_slot.py`.
- **Targeted mutation testing:** the implementer mutates only changed lines and fixed findings (about 3-10); the reviewer adds at most 3. Parsers, grammars and validators get Hypothesis property tests (derandomized `ci` profile; reviewers hunt with `explore`).
- If training enters scope, add a tiny CPU smoke-training test of the real loop.
- GPU smoke scripts run real implementations and fail or skip transparently; compilation or HTTP 200 proves nothing ([docs/test-plan.md](docs/test-plan.md)).

## 8. GPU, concurrency and services

- **No fixed hardware.** Every GPU stage runs on one or many GPUs without source edits (auto-discovery or explicit IDs from the profile); one machine with one GPU and a multi-GPU server use the same scheduler. Device count, VRAM budget and workers are profile values.
- **VRAM discipline (every machine, the dev machine first):** before a GPU job record the VRAM in use per device and the processes holding it (`nvidia-smi`); if another session holds it, wait (standing rule S07). After the job, VRAM must return to that baseline and no process of yours may hold a GPU; a difference is a defect to report, never ignored (clearing a cache is not proof).
- **Parallel by default:** independent work (decode, embedding, scoring, index blocks, VLM requests, file copies) runs concurrently through a dynamic queue and worker pool over shards with bounded retries; never process items one by one while others wait. Stages that do not depend on each other run at the same time.
- **Resumable:** every stage is idempotent per (stage, shard, config hash, model revision) and records its state, so an interrupted run resumes at the first unfinished shard (R-031).
- **VLM stage:** the client calls the configured provider over HTTP: the user's backend in OpenAI Chat Completions style (or `llama-server` on the dev machine), or a cloud API (Claude, Gemini) when the profile selects it and the user set a call budget. A backend without token logprobs uses the structured-answer fallback with a warning; unsupported parameters are dropped with a warning; keys live in files under `.secrets/`. Requests run concurrently; speed-ups are measured, never claimed ([docs/gpu-execution.md](docs/gpu-execution.md)).
- **Lifecycle:** load on demand; stop as soon as the owned queue drains, after any outcome. Agents stop every server, worker and subprocess they start. A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout.

## 9. Documentation and decisions

- Maintain one `requirements.txt` per environment profile with no conflicting duplicate lists ([docs/dependencies-and-environments.md](docs/dependencies-and-environments.md)).
- Update affected docs in the same change as the code; `tasks/STATUS.md` keeps done, blocked, failed, skipped and `not_run` distinct.
- Record unspecified decisions, deviations, assumptions and rejected alternatives in [docs/implementation-notes.md](docs/implementation-notes.md). Never present a proposal as approved or an unrun test as evidence.
- Every user decision enters [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md) in the same session with an `applied:` marker.
- Read the digest of [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) before a task; a recurring mistake adds a prevention rule.
- **Token economy:** state each fact once, in its owning file, and link; no narrative or history in live files (closed history goes verbatim to `tasks/archive/`). Character budgets per live document: [tools/agent-workflow/doc_budgets.json](tools/agent-workflow/doc_budgets.json), checked by the session hooks.

## 10. Project requirements

- **Scope:** implement [docs/architecture.md](docs/architecture.md) and the [plan](tasks/IMPLEMENTATION_PLAN.md): crawled images of any number become a curated, provenance-tracked dataset for text-to-image training, written as a manifest. Never assume a dataset size or folder count (R-037). Cite R-IDs from [tasks/REQUIREMENTS.md](tasks/REQUIREMENTS.md) in every brief, plan and report. Training, cropping, bucketing and captioning are out of scope.
- **Input modes (R-011, R-013):** per source, free-style (folder names ignored, general filters only) or folder mode (each folder that directly holds images is a concept; its keywords (one or more, split on a configurable separator, default `|`) and one description come from an optional text file, else the mapping CSV, else the folder name; a tag is one keyword). Text files and CSV rows may be in any language; keep them verbatim.
- **Output (R-029):** a Parquet or Arrow manifest with `relative_path`, `remove` and `tags`; the pipeline never moves, copies or deletes images; a separate parallel apply script copies or moves kept files by tag and quarantines removed ones. Data shapes: [contracts/README.md](contracts/README.md); runs and resume: [docs/execution.md](docs/execution.md).
- **Data rules (R-030 to R-032):** every table and intermediate is Parquet or Arrow; every stage resumes; no brute force (approximate nearest-neighbour search, never all pairs) and no hand-written rules (no keyword lists, regular expressions or per-language rules for content): decisions come from models and calibrated thresholds.
- **R-001 Recall first:** losing a correct image is worse than keeping a wrong one; auto-reject only when two independent signals agree; doubt left after calibration is kept with an `uncertain` flag, and only a bounded monitoring sample goes to review (decision 291); every excluded image keeps a reason code.
- **R-002 Decide, then act:** stages write scores; policy is a pure function of scores and configuration; the manifest is the truth, folders are views.
- **R-003 Hard versus soft:** only technical facts are hard reasons (undecodable, truncated, animated GIF/APNG/WebP, zero-variance, too small, duplicate); everything else maps levels to `flag`, `review` or `reject` with fitted thresholds.
- **R-004 Thresholds come from experiments:** never guess or type a threshold; run the experiment (`fit` mode) on ground truth or a benchmark and commit the evidence report with the value; until then the profile holds a `fit_from_*` sentinel.
- **R-005 Clusters:** near-duplicates (pHash and SSCD agree) are clustered first; decisions run on the representative and propagate; all members' folders are candidate concepts.
- **R-006 VLM verifier:** the configured VLM (never named in the repository), thinking off, only on the uncertain and partial bands and candidate concepts, under a call budget; a probability from first-token logprobs or, without them, a structured answer, calibrated per mode and model on ground truth, never thresholded at 0.5. Read [docs/rules/VLM_VERIFIER_RULES.md](docs/rules/VLM_VERIFIER_RULES.md) before changing S7 or a verifier prompt.
- **R-007 Ground truth:** the user's labelled subset `dataset/` is gold; agents mix and merge its folders into test scenarios; AI labels are silver; never score a verifier on its own family's labels; AI-generated labels come from provenance.
- **R-034 Review:** runs on the dev machine: the pipeline exports review batches, agent CLIs judge them within quota (PM_POLICY sections 1 and 2), verdicts are imported and S8 reruns. **R-040:** everything must work on the dev machine first; the user runs the server from the agent's run guide.
- **R-008 Claims:** every external number, benchmark or API behaviour has a note with URL and class; never invent or round a benchmark; FLOP timing is an estimate.
- **R-009 Safety:** no known-content hash list exists, so there is no hash screening; the NSFW model flags and agent review judges. Say so in reports; never claim CSAM screening.
- Policy defaults (R-035, R-036) are profile values; the user's answers of 2026-11-10 are in [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md).

## 11. Commit and push

- The orchestrator commits and pushes (workers never do). Before committing: inspect the diff, confirm no secrets or model files; push to the configured remote and branch (`git.integration_branch` in [.agents/project.json](.agents/project.json)). With no remote configured, commit locally and say so; never claim a push.
- Never guess the remote, create a public repository, change visibility (except the CI toggle of decision 75, which always ends private), force-push, rewrite shared history or bypass protection. Missing destination or permission: ask, record the blocker.
- Commit messages are English with no `Co-Authored-By:` trailer or automatic agent attribution; never falsify the author.

## 12. Start and finish

- **Start:** read this file, [tasks/STATUS.md](tasks/STATUS.md) and the documents your task names. Orchestrator only: also [.agents/ORCHESTRATION.md](.agents/ORCHESTRATION.md) and [.agents/policy/PM_POLICY.md](.agents/policy/PM_POLICY.md). If hooks, skills or tools misbehave, or on a new machine or a fresh copy, run `python tools/agent-workflow/setup_project.py check` (skill `agent-setup`).
- **Finish** with a scoped report: behaviour, actual commands and tests, `not_run`, changed files, open issues, Git status.

## 13. Project management and multi-agent policy

- Dispatch (models per CLI and role, effort, review routing, quotas): [.agents/policy/PM_POLICY.md](.agents/policy/PM_POLICY.md). Briefs follow the [template](.agents/policy/AGENT_TASK_TEMPLATE.md) and end with the verbatim [footer](.agents/policy/AGENT_BRIEF_FOOTER.md). The user's standing rules: [.agents/policy/USER_STANDING_RULES.md](.agents/policy/USER_STANDING_RULES.md).
- **Reports:** the short reply to the PM uses the assignment's format (ORCHESTRATION section 8.4); the full report goes in the task file with the [handoff-report](.agents/skills/handoff-report/SKILL.md) sections. **Handoffs** report work done, result and evidence, changes and reasons, risks, the Configuration audit, and four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.
- Distinguish user requirements, PM proposals, agent findings and live evidence; never promote a proposal without the user; never claim a model or effort that was not explicitly set.
- **Review:** a fresh agent that did not write the change reviews it once, covering correctness, failure paths, security, configuration audit, lifecycle, tests and docs. Findings carry severity, file:line, reproduction, observed vs expected and a minimal fix; only proven P0-P2 defects block. The implementer fixes the full list in one attempt; re-review covers the delta only. High-risk work (security, evidence binding, authorization, GPU/process lifecycle, architecture) gets a pre-mortem and two reviewers. At most three counted fix rounds, then one question to the user.
- **No redundant verification:** run each check once on the same bytes; reviewers test the delta and their probes; worktrees never run the full suite. **Docs once, at acceptance;** intermediate attempts record changes only in their task file, and no attempt leaves a document that contradicts the code. **One-page handoffs:** result, checks, audit summary, `not_run` and the four labels; full commands and audit rows go in the task file.

<!-- ORCHESTRATION:START -->
### Agent orchestration (orchestrator only; if you are an assigned agent, skip this block)
- CURRENT MODE: DELEGATE
  - DELEGATE (default): delegate to Claude/Codex/Antigravity agents following `.agents/ORCHESTRATION.md`.
  - SOLO: the orchestrator does everything itself, creates no agent and delegates nothing.
  - Only the user changes the mode. On a permanent change request, update the "CURRENT MODE" line in AGENTS.md (CLAUDE.md imports it).
- In DELEGATE mode: before assigning work, read `.agents/ORCHESTRATION.md` and follow it. After a compaction, or when unsure of a rule, read it again.
- Agent state: `.agents/registry.json`. Log: `.agents/log.md`.
<!-- ORCHESTRATION:END -->

<!-- AGENT-WORKER:START -->
### When you are an assigned agent (dev or QA)
- You may receive several consecutive tasks in one session. Each message starting with [NEW TASK], [QA FEEDBACK], [EVALUATE] or [RETEST] is a separate piece of work.
- Work only within the current task's scope. Do not change earlier work unless the message asks (if you must, give the reason in the report).
- Report in the format the assignment message asks for.
- Never change your own model, effort or session configuration.
- Never create sub-agents unless the assignment message asks for it.
<!-- AGENT-WORKER:END -->
