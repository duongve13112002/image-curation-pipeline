# T-005a Storage layer

Kind: feature
R-IDs: R-025, R-002, R-030, R-031, R-040
Task file: tasks/active/T-005a-storage-layer.md
Approach note: .tmp/T-005a/approach-note.md
Test sets: not applicable: no class test set covers storage yet; this task creates `tests/storage/` (the Storage row of `docs/test-plan.md`) from labelled synthetic files written by the tests, with no image data and no network; the existing set `tests/profile` is rerun only if the task changes `src/curation/profile/`

## Brief header

- **Goal:** one storage layer that every stage uses for durable data: a backend interface with a `posix` and an `object` implementation, a capability probe recorded for the run, a node-local scratch cache with a size limit, and the shard commit protocol (data first, the stage state file last) with the resume check that goes with it. After this task a stage can write a shard's Parquet or Arrow files, commit them, be killed at any point and resume at the first unfinished shard, on local files and on an S3-style store, without knowing which one it runs on.
- **Done check:** (1) `<.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest tests/storage -q` passes on this machine; (2) ruff and mypy pass on the new package and tests with the root `pyproject.toml` settings; (3) a test kills a commit at every step between the first data file and the state file and proves a reader sees either the whole previous result or the whole new one, never a mix, on both backends; (4) a test runs two writers on one shard and proves the outcome the design promises (see decision 92 below); (5) the `Configuration audit` has one row per `storage.*` key and `runtime.resume`, each with an override test and a refusal test.
- **Scope (files the task may create or change):** `src/curation/storage/` (new), `tests/storage/` (new), `requirements-cpu.txt` (only packages approved in Step 0, exact versions), `pyproject.toml` (only settings the new package needs), `src/curation/profile/` and `contracts/schemas/` only where a `storage.*` key lacks validation the approach note or your Step 0 proves missing (list each change with its reason; rerun `tests/profile` once and regenerate the schema export), `configs/` example files only where they contradict the contract (list each change), `docs/storage-backends.md`, `docs/execution.md` and `contracts/README.md` only to remove the contradictions listed below as the PM defaults settle them, `docs/test-plan.md` (the Storage row), `docs/implementation-notes.md` (own section), `docs/dependencies-and-environments.md`, `docs/note/` (one note per external claim, plus the index), and this task file.
- **Out of scope:** any stage code (S0 onward), the `curate` command, the apply script, the storage benchmark (T-002b), listing inputs from an inventory, reading or listing `.secrets/`, any network call to a real object store, `.github/`, `tools/`, `AGENTS.md`, `tasks/STATUS.md`, `tasks/DECISIONS_INDEX.md`, Git writes. CI wiring is done by the PM at integration.
- **Output:** Step 0 reply under 25 lines, then stop. After approval: a report under 15 lines in the ORCHESTRATION 8.4 format (Status, Files changed, Self-checked with commands and results, Risks and notes for QA); details in this file.
- **Step budget:** Step 0 about 25 tool calls; build in two phases of about 40 calls each (phase 1: interface, `posix` backend, commit and resume, crash tests; phase 2: `object` backend, probe, scratch cache, documents, mutation and property tests), each closed by a 3-line note under `## Steps`.
- **Run limit:** 180 minutes in total; CPU only; no GPU; no network except `python -m pip install` of the packages approved in Step 0 into the project `.venv`; no paid calls.
- **Trivial:** no.

## User decisions this task must honour (verbatim, do not narrow)

- Decision 92: "Hiện tại thì ko nha nhưng chắc chắn tương lai thì có nha" (several machines are not built now but certainly later). Required now: concurrent requests, several processes, one or many GPUs. Therefore: one writer per shard; stage state lives on the shared durable store, never in process memory or a node-local file; no lock that only one process or one machine can see (no in-process lock, no local lock file as the correctness mechanism). Two processes that finish the same shard must leave one complete, valid result; say in Step 0 how the design guarantees it on each backend and what it does not guarantee.
- Decision 56: `data_root` is `data/` inside the repository by default and may be any path or object-store URI; containment is validated after resolving links; input roots are read only (the layer offers no write call on an input root).
- "Tránh hardcode hay rulebase brute force" (S36) and AGENTS.md section 5: every limit, retry count, timeout, part size, pool size and path is a validated profile value; a missing field is refused; no silent fallback from one backend or capability to another.
- AGENTS.md section 6 and decision 87: credentials live only in `.secrets/`; only project Python loads one at run time and passes it straight to the client library, never logging or persisting it. The worker, its shell and its tests never open, list, search, copy or print `.secrets/`; tests use owned dummy files in a temporary folder that stands in for the root.
- R-030 and R-031: every table and intermediate is Parquet or Arrow; every stage is idempotent per (stage, shard, config hash, model revision) and resumes at the first unfinished shard.

## What the layer must do (from the documents; where they disagree, the PM defaults below apply)

1. **Interface:** the calls a stage needs and no more (read a whole object, read a byte range, write an object atomically, list a prefix by pages, delete, existence and size, open a Parquet or Arrow file for reading and writing). The backend is chosen only by the profile (`storage.backend`, `storage.data_root`); a stage never branches on the backend name.
2. **Capability probe** at start (`storage.capabilities: probed_at_start`): the result is a record the run stores; a stage that needs a capability the backend lacks stops with a message that names the capability and the backend. No fallback.
3. **Commit protocol:** data files first, the stage state file `data_root/registry/state/<stage>/<shard>.json` last; a reader and the resume check trust only files the state file lists, with the size and checksum recorded there. A shard without a valid state file is unfinished and is redone; files of an interrupted attempt must never be mistaken for a result and must not accumulate without bound (say in Step 0 how they are told apart and removed).
4. **Resume check:** given (stage, shard, stage hash, input digest), answer done or not done from the state file alone, and refuse a state file whose stage hash or listed files do not match.
5. **Scratch cache** (`storage.scratch`): a node-local copy of hot shards with a size limit, least-recently-used eviction of files nobody holds, one writer per file, safe when several processes on one node share it, and never the only copy of a result.
6. **Concurrency:** reads and writes of independent objects run in parallel through a bounded pool whose size is a profile value; retries are bounded, with backoff, and counted in the probe or run record (AGENTS.md section 8).
7. **Windows and Linux:** atomic replace, open-handle sharing, long paths, reserved names and case-insensitive collisions are handled or refused with a clear message; nothing depends on a separator or a shell.

## PM defaults for the open points of the approach note (PM decisions pending the user's review; challenge one in Step 0 only with evidence)

1. The stage state file is the one commit record of a shard (keys, sizes, checksums, stage hash, input digest, status). No second manifest file per shard. The documents that say "manifest object" mean this file; reconcile `docs/storage-backends.md` principle 4, `docs/execution.md` and `contracts/README.md` in that sense.
2. The probe covers both lists: for `posix` atomic replace, append and random write; for `object` the profile's `storage.object.probes` (Range GET, multipart copy, paged listing, read-after-write) plus server-side copy. The record names each capability once; reconcile the document with the example profile.
3. On `posix` each data file is written to a temporary name in the same directory and atomically replaced, then the state file is written the same way, last.
4. Scratch evicts least-recently-used files that nobody holds; when the files in use alone exceed `storage.scratch.max_gb` the stage stops with a clear message. It never waits forever and never writes past the limit.
5. One new run-time dependency is expected: `pyarrow` (Parquet, Arrow and its file systems). Verify in Step 0, in the installed version, whether its local and S3 file systems give every call item 1 needs (atomic single-key write, byte-range read, paged listing, multipart upload, endpoint, addressing style, TLS bundle, retry settings). Propose anything else only with the reason `pyarrow` cannot do it.

## PM notes on the approach note (advice from a read-only scout; verify each item yourself)

- The hazard map in `.tmp/T-005a/approach-note.md` lists what no document covers: Windows replace with open handles, orphans after a crash, two finishers on an object store (last write wins), scratch full of files in use, long and reserved Windows names, case collisions, and `s3://` with an empty bucket accepted by `src/curation/profile/paths.py`. Step 0 lists each hazard you confirm with one proposed handling; a point that changes product meaning is a question.
- The object backend is real code, not a stub (AGENTS.md section 5). The default suite cannot reach a real store, so research in Step 0 how the real client code path can run in the default suite against a local, in-process or loopback S3-style double that is installed only into the project `.venv` and is clearly labelled a test double; if none is acceptable, the fake sits behind the same interface and the report marks the real client path `not_run` with the exact command the user runs on the target store.
- `storage.scratch.evict` is accepted as free text by the profile schema today, and trigger levels are not specified: propose the validation in Step 0 from `docs/storage-backends.md`; never invent a threshold (R-004): a value no document fixes stays a profile value with a sentinel.
- Checksums: choose the algorithm from what both backends can verify cheaply and say why; it is recorded in the state file, so it is part of the contract (`contracts/README.md`), not a hidden constant.

## Task brief

- **Task name:** T-005a storage layer.
- **Responsible role:** implementer.
- **Task difficulty and assigned model:** hard, multi-file, crash and concurrency semantics on two backends and two operating systems; Claude Code CLI worker, Sonnet 5.5.
- **Reasoning effort and reason:** high; a build every stage depends on, with data-loss failure modes.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** the profile package exists and is accepted (`src/curation/profile/`, `tests/profile/`, green on Windows and Linux with Python 3.11 and 3.12); no storage code exists; the documents are the specification.
- **What was already done:** the `storage` block and `runtime.resume` are validated by the profile schema (`src/curation/profile/model.py`); the example profile carries the keys; the scout's approach note; installed in the project `.venv`: PyYAML, jsonschema, pytest, hypothesis, ruff, mypy (versions in `requirements-cpu.txt`).
- **Expected output:** see the brief header.
- **Constraints and security cautions:** read first: `AGENTS.md` sections 4 to 8, `docs/storage-backends.md`, `docs/execution.md`, `contracts/README.md` (commit protocol and tables), `docs/test-plan.md` (Storage row), `docs/dependencies-and-environments.md`, the `storage` part of `src/curation/profile/model.py` and of `configs/curation.example.yaml`, and the approach note (advice, not a decision). You work in a Git worktree; run tests with the interpreter `<main checkout>/.venv/Scripts/python.exe` through `tools/agent-workflow/test_slot.py` with a `--basetemp` under `.tmp/T-005a/`. Install only into the project `.venv` with `python -m pip`, only what Step 0 lists and the PM approves; record exact versions; never invent a lockfile. Never open `.secrets/`. Every library and subprocess is configured so it writes no cache outside the project root. Hypothesis property tests (derandomized `ci` profile) for the state-file parser and the path and key mapping. Mutation testing: about 3 to 10 mutants on the changed lines, recorded in this file. Scratch only under `.tmp/T-005a/`; remove it before the report except small cited files. Stop every process you start.
- **What must not be repeated:** the tooling suite under `tools/agent-workflow/tests` and `tests/profile` when `src/curation/profile/` is untouched; researching claims that already have a note in `docs/note/` (N058, N059, N082 to N088: cite the note).
- **Ignored evidence paths:** `.tmp/T-005a/` (approach note, mutation log).

### Research required before code

1. `pyarrow` at the version to install: the file system API (local and S3) for the calls of item 1, thread safety, what it guarantees about atomic writes, how a partial upload is aborted, how retries and timeouts are set, and the wheel's platform support on Windows and Linux for Python 3.11 and 3.12.
2. Atomic replace in the standard library on Windows and Linux at Python 3.11 and 3.12: `os.replace` with open handles, durability (`fsync` of file and directory), behaviour on network file systems (cite N091 for NFS), long paths and reserved names.
3. How an S3-style store behaves for two writers of one key and for a conditional write (cite N059; if a conditional put is needed and not documented there, write a new note with the primary source and its class).
4. A local S3-style double for the default suite (see the PM notes): candidates, licence, size, whether it runs in process and leaves nothing running.
5. Process-safe sharing of the scratch directory on one node without a lock that hides state from other processes: what the operating systems offer and what the design relies on.

### Configuration impact

`storage.data_root`, `storage.backend`, `storage.capabilities`, `storage.object.*` (endpoint, region, addressing style, credential file name, TLS, probes, multipart, request retries), `storage.scratch.*` (tier, path, size limit, eviction, one writer per file), `storage.read.*` (parallel reads, prefetch, range size, cache), `storage.write.*` (commit, shard target size, key prefix spread), `runtime.resume`. This task owns their use; the profile package owns their schema. Complete the template's `Configuration impact` table in Step 0 for every key, including any key you propose to add.

## Step 0

(The worker writes its Step 0 here: unknowns and failure modes, at most 5 ranked questions each with the answer it will use on a bare approval, and a plan with a checkable finish line. Then it stops.)

## Steps

## Completion report

## Handoff
