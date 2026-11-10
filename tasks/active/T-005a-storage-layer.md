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

Status: written 2026-11-11; no code or install yet. Evidence so far: documents read; installed `.venv` has no `pyarrow`, `boto3`, `moto` (pip list); pyarrow `S3FileSystem` constructor read at arrow.apache.org (documented, first 100k chars; method pages for `open_output_stream`/`copy_file` not yet read, so those rows stay `assumption` until read from the installed source).

### 1. Unknowns and failure modes

**Key finding (changes the PM default 5).** `pyarrow.fs.S3FileSystem` exposes endpoint, scheme, `force_virtual_addressing`, `tls_ca_file_path`, timeouts and `retry_strategy(max_attempts)`, but (documented) no multipart threshold or part size, no `ListMultipartUploads`/abort, no `UploadPartCopy`, no page-level listing (it lists a whole selector), no conditional put, no backoff value. The profile has `object.multipart.{threshold_mb,part_mb}`, `request_retries.{max,backoff_s}` and the probes `multipart_copy`, `list_v2`: pyarrow would ignore them, which AGENTS.md section 5 forbids. So: object backend on `boto3` (client calls map 1:1 to every profile key), `pyarrow` only for Parquet/Arrow encoding over file-like objects the layer provides. Narrow design dropped: pyarrow-only object backend with hard-wired part size.

Hazards confirmed (one handling each):
1. **Windows `os.replace` with an open handle** (Python `open` lacks FILE_SHARE_DELETE; assumption until tested on this machine): layer never keeps a state file open (read whole, close); replace retried a bounded number of times with backoff (new key `storage.posix.replace_retries`).
2. **Crash leaves orphans** (data without state, `*.tmp`): every attempt writes under `<stage>/<shard>/<attempt_id>/` (random id) and temp names `<name>.<attempt_id>.tmp`; readers open only keys the state file lists, so orphans are never read. `sweep_orphans(stage, shard)` deletes attempt directories and temps that the current state file does not list and that are older than `storage.write.orphan_min_age_s`; correctness never depends on the sweep (a swept in-progress attempt makes its own state refused at the pre-commit size check or at resume, so the shard is redone, never mixed).
3. **Two finishers of one shard** (decision 92): attempts never share a key, so two writers cannot interleave bytes of one file. The state file is one atomic single-key replace/PUT, so the final state is exactly one writer's complete list; last writer wins on both backends. Guaranteed: reader sees one whole result (previous or one new attempt); no mix. Not guaranteed: which writer wins, no duplicated work, immediate removal of the loser's files (timed sweep), directory durability on Windows and NFS, a stale writer with an older stage hash overwriting a newer state (resume then reads a hash mismatch and redoes: waste, not corruption). A compare-and-swap would close the last two; `put_object` conditional headers exist in recent botocore (to verify in the installed version, and in the target MinIO) but are not used now; follow-up. Single owner of a shard stays the scheduler's job (one writer per shard); no in-process lock, no lock file.
4. **Scratch full of files in use**: LRU eviction of unheld files only; held files are leases in a per-process registry plus an on-disk claim for cross-process safety (hazard 7); if held bytes alone exceed `max_gb` the call raises a quota error naming both numbers; never waits forever, never writes past the limit.
5. **Long/reserved Windows names, case collisions**: layer keys are validated identically on both OSes (components non-empty, no `.`/`..`, no backslash, no control characters or `:`, no reserved device names with or without extension, no trailing dot or space, 255 bytes per component, 1024 bytes per key [S3 limit, protocol-bound]); on Windows a resolved path over 259 characters is refused with its length; two keys in one shard equal under case folding are refused at commit. Original `relative_path` values are never used as storage keys.
6. **`s3://` with empty bucket** is accepted by `src/curation/profile/paths.py` (confirmed by the scout; verified in `uri_parts`, line 45): refuse in the profile (scope allows) and again in the layer; backend `posix` with an `s3://` root, or `object` with a filesystem root, is refused.
7. **Scratch shared by several processes on one node**: each cache entry is complete or absent: written to a private temp name, fsynced, then atomically renamed to the final name; one writer per file via an exclusive-create claim file (`O_CREAT|O_EXCL`) with owner and age; a waiter polls until the entry appears or the claim is older than `storage.scratch.claim_stale_s`, then takes it over by atomic rename of the claim (only one taker succeeds). Eviction skips entries with a live claim or lease and removes by rename-then-unlink so a reader that already opened the file keeps its bytes on Linux; on Windows deletion of an open file fails and the file is skipped, not forced. Scratch is a cache: nothing here holds the state of a result.
8. **Probes that need data** (multipart copy needs an object over the 5 MiB minimum part, N059): probe objects live under `registry/probes/<run_id>/` and are deleted after; failures are recorded per capability, never raised unless a stage requires it.
9. **Partial multipart uploads** stay invisible but cost space if the process dies mid-upload; boto3 can abort on failure, a hard kill cannot: documented as a user-side lifecycle rule (`AbortIncompleteMultipartUpload`) in `docs/storage-backends.md`; the layer reports leftovers it can list (`ListMultipartUploads`) in `sweep_orphans`.
10. **Hooks/CI reading files**: schema export drift check (`contracts/schemas`) after any profile change; `ruff format`, mypy strict on the new package; no cache dirs outside the root (`PYTHONPYCACHEPREFIX`, `botocore` data under the installed package only, pytest `--basetemp`, `TMP`).

### 2. Questions (bare approval = my answer)

1. **Dependencies** (impact: whole design): add `boto3` (Apache-2.0, with `botocore`, `s3transfer`, `jmespath`, `python-dateutil`, `urllib3`, `six`), `pyarrow` (Apache-2.0, wheels for win_amd64 and manylinux on 3.11/3.12: to verify with pip dry-run reports, versions to read from PyPI at install), and test-only `moto[s3,server]` (Apache-2.0; `ThreadedMotoServer` serves real HTTP on loopback in a thread and is stopped by the fixture; labelled double; the boto3 code path is the real one). Answer: yes to all three, exact versions in `requirements-cpu.txt`; if moto's dependency set (flask, werkzeug, cryptography, jinja2, responses) does not install from wheels on both OSes, report and use a small labelled loopback S3 double of my own, with the real-store command marked `not_run`.
2. **New profile keys** (4, all sentinel-checked, none given a value): `storage.write.parallel_writes` (fit_from_bench, int>=1), `storage.write.orphan_min_age_s` (design_required, number>0), `storage.posix.replace_retries.{max,backoff_s}` (design_required), `storage.scratch.claim_stale_s` (design_required, number>0). Answer: add them; example profile carries the sentinels; tests use explicit values.
3. **Tighten two free-text keys:** `scratch.evict` to enum `lru` (documented policy, protocol-bound, no trigger level: eviction runs when a new file would pass `max_gb`, evicts only enough to fit, so no threshold is invented) and `write.key_prefix_spread` to enum `shard_id|none`. Answer: yes.
4. **Checksum:** `sha256` (hashlib, no dependency; same family as `content_id`; computed while streaming, recorded as `{"algo":"sha256","hex":...}` in the state file so it is a contract field; S3 additional checksums are not relied on). Resume check = state file + one size check per listed file (HEAD/stat, parallel); `verify_shard(checksum=True)` re-hashes on demand. Answer: yes; contract note in `contracts/README.md`.
5. **Probe semantics:** a `probes.<name>: false` means "not probed, recorded `not_probed`", and any caller that requires it stops with its name and the backend; commit requires `read_after_write`; server-side copy is always probed (no profile key, PM default 2). Answer: yes.

### 3. Plan

State file (`schema storage_state.v1`): `stage`, `shard`, `stage_hash`, `input_digest`, `attempt_id`, `status: complete`, `created_at`, `files: [{key, size, sha256}]`, written last.

| # | Step | Finish check |
|---|---|---|
| 1 | After approval: record research evidence (pyarrow/boto3 installed source, `os.replace`, moto) and the Configuration impact table; install approved packages | rows in task file; versions in `requirements-cpu.txt` |
| 2 | Phase 1: `StorageBackend` protocol (`read`, `read_range`, `write_atomic`, `list_pages`, `delete`, `stat`, `open_reader`), key validation, `PosixBackend`, state-file model/parser, `commit_shard`, `resume_check`, `verify_shard`, `sweep_orphans`, crash tests at every step | `pytest tests/storage` crash and two-writer tests green on posix |
| 3 | Phase 2: `ObjectBackend` (boto3), probe and run record, bounded pool with counted retries, scratch cache, prefetch, Parquet/Arrow open helpers | same crash and two-writer tests on the moto double; probe tests; scratch tests incl. multi-process |
| 4 | Profile changes (4 keys, 2 enums, empty-bucket refusal), schema export regeneration, one `tests/profile` run | `python -m curation.profile.export --dir contracts/schemas --check` clean |
| 5 | Docs (listed contradictions, Storage row, implementation notes, notes N1xx, dependencies), Hypothesis tests (state parser, key mapping), 3-10 mutants, ruff + mypy | Configuration audit with one row per `storage.*` key and `runtime.resume`, override + refusal test each |

### 4. Configuration impact (key, use in the layer, schema/profile source, new?)

| Key | Use | Schema now | Change |
|---|---|---|---|
| `storage.data_root` | root of every durable key; posix: contained after link resolution; object: `s3://bucket[/prefix]` | `location_data`, sentinel DEP | refuse empty bucket; backend/root mismatch refused in layer |
| `storage.backend` | selects `PosixBackend` / `ObjectBackend` once, in the factory | enum posix/object | none |
| `storage.capabilities` | probe at start, record stored under `registry/probes/` | enum `probed_at_start` | none (protocol-bound) |
| `storage.object.endpoint_url`, `region`, `url_style` | boto3 client `endpoint_url`, `region_name`, `addressing_style` | url/text/enum, DEP | none |
| `storage.object.credentials.key_file` | project code reads the file at client build and hands it to boto3; never logged | `secret_path` | none; tests use owned dummy file in a temp root |
| `storage.object.tls.{verify,ca_bundle}` | boto3 `verify` (False, path, or default store) | bool / nullable path | none |
| `storage.object.probes.*` | which capabilities are probed; false = `not_probed` | 4 bools | none |
| `storage.object.multipart.{threshold_mb,part_mb}` | boto3 `TransferConfig` for upload and managed copy | int, FB | none |
| `storage.object.request_retries.{max,backoff_s}` | own bounded retry loop (botocore retries off), counted in the run record | int/number, DES | none |
| `storage.scratch.{tier,path,max_gb,one_writer_per_file}` | cache root (contained), size limit, claim files on/off (false = refused when several processes share: reported, not silent) | enum FB / path DEP / number DEP / bool | none |
| `storage.scratch.evict` | `lru` | free text | enum `lru` |
| `storage.scratch.claim_stale_s` | claim takeover age | absent | **new**, DES |
| `storage.read.parallel_reads` | read pool size | int FB | none |
| `storage.read.prefetch_shards` | prefetch depth of the iterator | int FB | none |
| `storage.read.range_read_mb` | read-ahead buffer of the range reader | int FB | none |
| `storage.read.cache` | `scratch` copies whole file to scratch first; `direct` ranged reads | enum | none |
| `storage.write.commit` | `manifest_last` (state file last) | enum | none (protocol-bound) |
| `storage.write.shard_target_mb` | not used by the layer (stages pack shards); layer only refuses nonsense (<1) via schema; audit row says "stage-owned" | int FB | none |
| `storage.write.key_prefix_spread` | key layout `shard_id` or `none` | free text | enum |
| `storage.write.parallel_writes` | write pool size | absent | **new**, FB |
| `storage.write.orphan_min_age_s` | sweep age | absent | **new**, DES |
| `storage.posix.replace_retries.{max,backoff_s}` | bounded retry of `os.replace` on PermissionError | absent | **new**, DES |
| `runtime.resume` | false: resume check answers not done and every shard is redone | bool | none |

Retained literals (classes): S3 key 1024 bytes and 5 MiB minimum part (protocol-bound); 255-byte component, 259-char Windows path (artifact/OS-bound); state-file schema id and sha256 (protocol-bound); fsync of files before replace (safety-bound); random attempt id width (protocol-bound).

`not_run` at the outset: a real object store (command for the user will be given), NFS and Windows-on-network behaviour, Linux run on this machine (CI covers it).

## Steps

Progress record (written at the context nudge; PM answers of the approval applied):

- Installed into the project `.venv` (dry-run reports `.tmp/T-005a/pip-dry-run*.json`: nothing upgraded or removed; wheels also resolve for manylinux2014_x86_64 on 3.11 and 3.12 and win_amd64 on 3.11 by `--platform` dry runs): boto3 1.44.0, pyarrow 26.0.1, moto 5.2.5 (`moto[s3]` plus flask 3.1.3 and flask-cors 6.0.5 instead of `moto[s3,server]`, which would pull cfn-lint, docker, sympy, networkx, pydantic: 28 packages instead of 60). `requirements-cpu.txt` and `docs/dependencies-and-environments.md` still to update.
- Profile: schema, example, read rules, READY test values and the schema export carry 4 approved keys plus 2 more I added and the PM did not name: `storage.object.timeouts.{connect_s,read_s}` (design_required): botocore's own 60 s defaults would otherwise be hidden values. `evict` is enum `lru`, `key_prefix_spread` enum `shard_id|none`. `tests/profile` first run: 853 passed, 2 failed: (1) the owner-stage test, fixed by exempting leaves of a conditional rule that is inactive for the variant (`_inactive_by_condition` in `tests/profile/test_config_key_effect.py`); (2) `test_property_the_loader_never_accepts_what_the_profile_schema_rejects` draws `vlm.roles.scorer.reasoning.template_kwargs_key` = 0.0, which the loader accepts and the schema rejects: not a storage key; the draw moved because the leaf list changed; baseline run impossible (`git archive` denied). Reported under Noticed, not done. The empty-bucket `s3://` is already refused by `src/curation/profile/rules.py` `_check_location` (`parts[1].strip("/")`), so no profile change for it; the layer refuses it again.
- Code: `src/curation/storage/` (errors, settings, keys, state, base, pool, posix, object_store, scratch, probe, shards, tables, layer). Decisions: shard ids passed to the layer must be storable components (`shard_id_for` derives one); attempt directories `shards/<shard>/<stage>/<attempt>/` (spread `shard_id`) or `shards/<stage>/<shard>/<attempt>/`; state key `registry/state/<stage>/<shard>.json`; probe/run record `registry/storage/<run_id>.json`; key file = JSON `{access_key_id, secret_access_key, session_token?}` (proposed to the PM as a question; no document defined it); botocore config isolation (null-device config files, explicit credentials, `proxies={}`, `ignore_configured_endpoint_urls`, no dualstack/FIPS, `when_required` checksums); scratch uses `flock` on Linux and delete-sharing on Windows, poll interval = `claim_stale_s/16`; staging grants exactly the bytes written; links and Windows reparse points are never followed or listed.
- Tests so far (all green on Windows, Python 3.12): commit/kill/two-writer/resume on both backends (31), keys + state parser incl. Hypothesis (77), settings override/refusal/missing per key (122), posix + placement + sweep with a junction/foreign file (27), pool (9). In progress: `test_storage_scratch.py` (accounting fixes just applied), then probe, object (decoy environment, retries, multipart, TLS), tables, moto-double teardown, real-kill subprocess, docs, mutants, audit.
- Phase 1 (interface, posix backend, commit and resume, crash tests): done. Phase 2: in progress as listed above.
- Second record (context nudge 2): all code is in place and `tests/storage` is green: 345 passed in 30 s with `-n 2` on Windows, Python 3.12.10 (commit/kill/two-writer/resume on both backends, real-process kill, keys + state parser with Hypothesis, per-key override/refusal/missing, posix and Windows retry, placement, sweep with junction, scratch incl. 3-process fill, probes, object client isolation with decoy environment and home, retries, multipart, TLS, ranges, paging, tables, pools, prefetch, moto double teardown). `ruff check`, `ruff format --check` and `mypy` (strict, `src/curation` + `tests/profile` + storage tests) clean. Later fixes worth knowing: botocore needs `session_vars` (profile, config_file, credentials_file without environment lookup), a pinned profile name fails with ProfileNotFound; Windows `fsync` needs a writable handle; scratch size counts only `.data`, `.part` and staging files; `ShardWriter.result` returns the committed state; a record that cannot be stored because the commit capability itself is unsupported is tolerated (`Storage.record_error`), any other failure raises; `scratch.tier: pvc_rwx` requires `one_writer_per_file: true` and the tier is stored in the run record; long Windows paths are refused (tests use a short root).
- Open: docs (storage-backends Interface/guarantees/key file/real-store command, execution, contracts, test-plan Storage row, implementation-notes, dependencies, notes N107 to N111 + index), `requirements-cpu.txt`, mutation run (3 to 10 mutants), Configuration audit table, second `tests/profile` run (after the timeouts key and helper edits), cleanup of `.tmp/T-005a` scratch, final report.
- Third record (final): docs done (`docs/storage-backends.md` Layout/commit, two-writer lists word for word, Orphan sweep, Durability limits, Scratch, Interface, Object backend with key file/TLS/lifecycle rule, real-store command; `contracts/README.md` commit protocol with the `storage_state.v1` table and the size-check limit; `docs/execution.md`; `docs/test-plan.md`; `docs/implementation-notes.md`; `docs/dependencies-and-environments.md`; `requirements-cpu.txt`; notes N107 to N111 and the index). Added `tests/storage/test_real_store.py` (skipped unless `CURATION_REAL_STORE_PROFILE` is set; dry-run once on a posix profile: 1 passed). Mutation run: 10 mutants, 8 killed first time, 2 survivors (M7, M9) fixed with a stronger decoy test (`isolated_session()` extracted so the lookups are asserted directly) and a new test (`test_an_attempt_that_raises_discards_its_files...`), then killed. Final runs: `tests/storage` 347 passed, 1 skipped (real store `not_run`); `tests/profile` 855 passed, 2 skipped; ruff check and format clean; mypy clean (56 files); schema export `--check` exit 0.


## Completion report

- **Result:** one storage layer, `src/curation/storage` (backend interface with `posix` and `object` implementations, capability probe recorded per run, node-local scratch cache with a size limit, shard commit protocol with the state file last, resume check, `verify_shard`, orphan sweep, Parquet/Arrow helpers, bounded read/write pools, read-only input views).
- **Done check 1:** `<.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest tests/storage -q -n 2` gave 347 passed, 1 skipped (the real-store module, `not_run`) in 33 s on Windows 11, Python 3.12.10.
- **Done check 2:** `ruff check` and `ruff format --check` on `src/curation tests/storage tests/profile`: clean; `mypy` (strict, 56 files): no issues; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0; `tests/profile` 855 passed, 2 skipped.
- **Done check 3:** `test_a_kill_at_every_step_leaves_the_whole_previous_or_the_whole_new_result` (every step between the first data file and the state file, before and after each write, both backends) and `test_storage_crash_process.py` (a real killed process) pass.
- **Done check 4:** `test_two_writers_of_one_shard_leave_one_complete_result_in_either_finishing_order` and `test_a_writer_that_dies_after_its_data_and_before_its_state_file_publishes_nothing` (decision 92: exactly one complete list, never a mix).
- **Done check 5:** the Configuration audit below has one row per `storage.*` key and `runtime.resume`.
- **Targeted mutation testing (10 mutants on changed lines, on a scratch copy; evidence kept in `.tmp/T-005a/mutation-log.txt`):**

```
M1 resume size check inverted: killed FAILED tests/storage/test_storage_commit.py::test_commit_then_resume_is_done_and_files_are_read_back[posix] | 1 failed in 1.00s
M2 sweep spares the wrong attempt: killed FAILED tests/storage/test_storage_commit.py::test_two_writers_of_one_shard_leave_one_complete_result_in_either_finishing_order[posix-w1] | 1 failed, 8 passed in 6.20s
M3 sweep drops the attempt-name guard: killed FAILED tests/storage/test_storage_posix.py::test_the_sweep_leaves_foreign_files_and_unrelated_state_names_alone | 1 failed, 244 passed in 45.42s
M4 commit skips the capability requirement: killed FAILED tests/storage/test_storage_probe.py::test_a_commit_stops_when_read_after_write_was_not_probed | 1 failed, 260 passed in 46.52s
M5 state parser accepts keys under registry/: killed FAILED tests/storage/test_storage_state.py::test_the_parser_refuses[key under registry-data20] | 1 failed, 307 passed in 58.39s
M6 client no longer disables proxies: killed FAILED tests/storage/test_storage_object.py::test_the_client_ignores_the_machines_aws_environment_and_home | 1 failed, 195 passed in 22.55s
M7 config file read from the environment: SURVIVED  | 345 passed in 66.89s (0:01:06)
M8 verify_shard ignores the checksum: killed FAILED tests/storage/test_storage_commit.py::test_a_same_size_corruption_passes_the_resume_check_and_fails_verify_shard[posix] | 1 failed, 20 passed in 11.70s
M9 a failed attempt is not discarded: SURVIVED  | 345 passed in 63.47s (0:01:03)
M10 read_listed skips the checksum: killed FAILED tests/storage/test_storage_commit.py::test_a_same_size_corruption_passes_the_resume_check_and_fails_verify_shard[posix] | 1 failed, 20 passed in 12.71s

After strengthening the tests:
M7 config file read from the environment: SURVIVED 
M9 a failed attempt is not discarded: killed FAILED tests/storage/test_storage_commit.py::test_an_attempt_that_raises_discards_its_files_and_keeps_the_previous_result[posix]

After strengthening the tests:
M7 config file read from the environment: killed FAILED tests/storage/test_storage_object.py::test_the_client_ignores_the_machines_aws_environment_and_home
M9 a failed attempt is not discarded: killed FAILED tests/storage/test_storage_commit.py::test_an_attempt_that_raises_discards_its_files_and_keeps_the_previous_result[posix]
```

- **Test doubles:** every object-backend test uses `moto` 5.2.5 in a loopback server on an OS-chosen port, started and stopped by a fixture with a proof that nothing is left. It is a test double, not evidence for a real store.
- **`not_run`:** a real S3-compatible store, NFS and PVC (command: `docs/storage-backends.md` section "Running against a real store"); Linux and Python 3.11 on this machine (CI covers both; the Linux `flock` and directory-fsync branches are untested locally); GPU (none involved).
- **Changed files:** `src/curation/storage/*` (new), `tests/storage/*` (new), `src/curation/profile/{model,reads}.py`, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json` (regenerated), `contracts/README.md`, `docs/{storage-backends,execution,test-plan,implementation-notes,dependencies-and-environments}.md`, `docs/note/N107` to `N111` and `README.md`, `pyproject.toml`, `requirements-cpu.txt`, `tests/profile/{profile_helpers,test_config_key_effect}.py`. No Git write was made.

### Noticed, not done

- **Dev example profile:** it keeps sentinels for `storage.write.parallel_writes`, `orphan_min_age_s`, `posix.replace_retries.*`, `scratch.claim_stale_s`, `scratch.tier`, `scratch.path`, `scratch.max_gb`, `read.*`, `write.shard_target_mb` and the `object.*` deployment values; no document or measurement justifies a value (pilot task or T-002b).
- **T-005 latent defect:** `test_property_the_loader_never_accepts_what_the_profile_schema_rejects` drew `vlm.roles.scorer.reasoning.template_kwargs_key = 0.0` in one run (loader accepts, `profile.v0` rejects). The draw depends on the leaf list; the final run passed. Not fixed (out of scope).
- **Conditional put** (S3 `If-None-Match`/`If-Match`) is a follow-up, not built ([N110](../../docs/note/N110-s3-conditional-writes.md)).
- pyarrow's `S3FileSystem` is not used ([N108](../../docs/note/N108-pyarrow-s3-filesystem-limits.md)). No storage CLI, stage code, curate command, apply script or benchmark exists (out of scope).
- A baseline run of `tests/profile` before my changes was impossible (`git archive` was denied by the guard).

### PM decisions pending user review (also in `docs/implementation-notes.md`)

Two extra keys (`storage.object.timeouts.{connect_s,read_s}`); boto3 for the store and pyarrow for tables; the key-file JSON format `{access_key_id, secret_access_key, session_token?}`; `scratch.tier: pvc_rwx` requires `one_writer_per_file: true`; the shard id convention (`shard_id_for`); `CURATION_REAL_STORE_PROFILE` real-store test; TLS default is botocore's certifi bundle.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What does a botocore client read from the machine, and how is it switched off? | installed botocore 1.44.0 `configprovider.py` 54-61, `session.py` 101-160, `args.py`, `httpsession.py` 96-107; [N107](../../docs/note/N107-boto3-botocore-client-behaviour.md) | raw source | defaults read `AWS_PROFILE`, `AWS_CONFIG_FILE`, `~/.aws/*`; `session_vars` override them; `verify=True` uses certifi, not the OS store | source-verified; decoy behaviour experiment |
| Can pyarrow `S3FileSystem` be isolated from the machine? | installed pyarrow 26.0.1 docstring; [N108](../../docs/note/N108-pyarrow-s3-filesystem-limits.md) | raw docstring | no switch for env, files or instance-metadata lookup; own retries (3) | documented |
| moto server: loopback, port 0, stop | installed moto 5.2.5 `threaded_moto_server.py`; [N109](../../docs/note/N109-moto-threaded-server.md) | raw source | port 0 works; `stop()` leaves the socket open | source-verified; experiment |
| S3 conditional writes | <https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html>; [N110](../../docs/note/N110-s3-conditional-writes.md) | raw page | `If-None-Match: *` / `If-Match` on Put, CompleteMultipartUpload, Copy; first finisher wins, others 412 | documented |
| `os.replace`, `os.fsync`, `flock(2)` | Python 3.12 `os` docs; man7 `flock(2)`; [N111](../../docs/note/N111-os-replace-fsync-flock.md) | raw pages | atomic rename (POSIX requirement), `fsync`/`_commit`, advisory locks, NFS emulation since 2.6.12 | documented; Windows retry experiment |
| S3 multipart limits, listing page size, Range GET, semantics | [N058](../../docs/note/N058-s3-performance.md), [N059](../../docs/note/N059-s3-semantics.md) (existing) | cited, not re-read | 5 MiB minimum part, 1,000 keys per page | documented (agent-read, not re-read by me) |
| NFS close-to-open coherence | [N091](../../docs/note/N091-nfs-close-to-open.md) (existing) | cited, not re-read | weak coherence between clients: scratch on `pvc_rwx` needs one writer per file | documented (not re-read) |

### Configuration audit (one row per `storage.*` key and `runtime.resume`)

Tests: `C` = `tests/storage/test_storage_config.py` (per-key override list `OVERRIDES`/`POSIX_OVERRIDES`, refusal list `REFUSALS`, missing-key test over every key); others as named. Example profile: `configs/curation.example.yaml` (base, with sentinels) and the READY values in `tests/profile/profile_helpers.py`.

| Operational value | Path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| data root | `storage.data_root` | `_text` (sentinel refused); backend/root kind match; relative paths contained after links; empty bucket refused | `data` | C override; `test_a_relative_data_root_stays_inside...`, `..._reaches_outside_through_a_link_is_refused`, `test_the_backend_and_the_data_root_must_agree` | configurable |
| backend | `storage.backend` | enum `posix`/`object` | `posix` | `test_backend_and_resume_are_selected_by_the_profile` / `test_a_missing_backend_is_refused`, C refusal | configurable |
| capability probing | `storage.capabilities` | must be `probed_at_start` | `probed_at_start` | probe tests (record per run) / C refusal | protocol-bound |
| endpoint, region, url style | `storage.object.endpoint_url`, `.region`, `.url_style` | `_text`, `_enum` | `deploy_required` | `test_the_client_follows_the_profile_settings` / C refusals | configurable |
| key file | `storage.object.credentials.key_file` | `_text`; JSON format checked | `deploy_required` | `test_the_key_file_named_by_the_profile_is_the_one_that_is_read` / `test_a_missing_key_file_stops_the_run...`, `test_a_malformed_key_file_is_refused...` | configurable |
| TLS | `storage.object.tls.verify`, `.ca_bundle` | bool, nullable text | `true`, `null` | `test_tls_settings_reach_the_client` / C refusals | configurable |
| probe switches | `storage.object.probes.{range_get,multipart_copy,list_v2,read_after_write}` | bool | all `true` | `test_a_probe_the_profile_switches_off_is_recorded_not_probed...`, `test_a_commit_stops_when_read_after_write_was_not_probed`, `test_a_direct_read_stops_when_range_get_was_not_probed` / C refusals | configurable |
| multipart | `storage.object.multipart.{threshold_mb,part_mb}` | int >= 1; part >= 5 (S3 minimum) | 100 / `fit_from_bench` | `test_the_multipart_threshold_and_part_size_come_from_the_profile` / C refusals (part 4) | configurable |
| request retries | `storage.object.request_retries.{max,backoff_s}` | int >= 0, number >= 0 | `design_required` | `test_a_503_is_retried_with_backoff_and_counted`, `test_the_retry_limit_is_the_profile_value` / C refusals | configurable |
| timeouts | `storage.object.timeouts.{connect_s,read_s}` (new, not in the PM list) | number > 0 | `design_required` | `test_the_client_follows_the_profile_settings` / C refusals | configurable |
| replace retries | `storage.posix.replace_retries.{max,backoff_s}` (new) | int >= 0, number >= 0 | `design_required` | `test_the_replace_gives_up_after_the_configured_retries`, `test_the_posix_retry_count_and_backoff_come_from_the_profile` / C refusals | configurable |
| scratch tier | `storage.scratch.tier` | enum; `pvc_rwx` needs `one_writer_per_file: true` | `fit_from_bench` | `test_a_pvc_rwx_scratch_needs_one_writer_per_file_and_the_tier_is_recorded`, `test_the_tier_is_recorded_in_the_run_record` / same + C refusal | configurable |
| scratch path | `storage.scratch.path` | `_text`; contained; not nested with data root | `deploy_required` | C override; `test_scratch_and_data_root_must_not_contain_one_another` | configurable |
| scratch limit | `storage.scratch.max_gb` | number > 0 | `deploy_required` | `test_the_limit_value_decides_what_fits`, `test_scratch_max_gb_stops_an_upload...` / C refusal | configurable |
| eviction | `storage.scratch.evict` | enum `lru` | `lru` | `test_the_least_recently_used_unheld_entry_is_evicted_first` / C refusal (other value) | protocol-bound (single policy, named in the contract) |
| one writer per file | `storage.scratch.one_writer_per_file` | bool | `true` | `test_one_writer_per_file_creates_a_claim_only_when_the_profile_asks` / C refusal (non-bool) | configurable |
| claim takeover age | `storage.scratch.claim_stale_s` (new) | number > 0 | `design_required` | `test_a_claim_older_than_the_profile_value_is_taken_over`, `test_a_younger_claim_is_not_taken_over...` / C refusal | configurable |
| read pool | `storage.read.parallel_reads` | int >= 1 | `fit_from_bench` | `test_parallel_reads_and_writes_bound_the_two_pools`, `test_a_scratch_fill_reads_ranges_in_parallel...` / C refusal (0) | configurable |
| prefetch depth | `storage.read.prefetch_shards` | int >= 1 | `fit_from_bench` | `test_prefetch_keeps_prefetch_shards_loads_in_flight...` / C refusal | configurable |
| range size | `storage.read.range_read_mb` | int >= 1 | `fit_from_bench` | `test_range_read_mb_sets_the_size_of_the_ranged_requests...` / C refusal | configurable |
| read cache | `storage.read.cache` | enum `scratch`/`direct` | `scratch` | `test_the_read_cache_setting_chooses_scratch_or_direct_reads` / C refusal | configurable |
| commit mode | `storage.write.commit` | enum `manifest_last` | `manifest_last` | commit tests (state last) / C refusal | protocol-bound |
| shard size | `storage.write.shard_target_mb` | int >= 1; consumed as `Storage.shard_target_bytes` for stages | `fit_from_bench` | `test_shard_target_bytes_follows_the_profile` / C refusal | configurable (stage-packed) |
| key spread | `storage.write.key_prefix_spread` | enum `shard_id`/`none` | `shard_id` | `test_key_prefix_spread_changes_the_layout` / C refusal | configurable |
| write pool | `storage.write.parallel_writes` (new) | int >= 1 | `fit_from_bench` | `test_parallel_reads_and_writes_bound_the_two_pools` / C refusal | configurable |
| orphan age | `storage.write.orphan_min_age_s` (new) | number > 0 | `design_required` | `test_the_sweep_age_follows_the_profile_value`, `test_the_sweep_keeps_young_orphans...` / C refusal | configurable |
| resume | `runtime.resume` | bool | `true` | `test_resume_false_answers_not_done_even_with_a_valid_state`, `test_backend_and_resume_are_selected_by_the_profile` / `test_resume_must_be_a_boolean` | configurable |

**Retained literals.** S3 key limit 1,024 bytes, 255-byte component, 259-character Windows path (`keys.py`): protocol-bound / artifact-bound (platform limits). S3 5 MiB minimum part (`settings.S3_MIN_PART_MB`, `probe.S3_MIN_PART_BYTES`): protocol-bound. Retry statuses 408/429/500/502/503/504 and backoff doubling factor 2: protocol-bound (RFC 9110 semantics) and design (doubling is the documented shape of the key `backoff_s`). State parser cap 16 MiB (`MAX_STATE_BYTES`): protocol-bound parser limit. Listing page size 1,000 and `MaxKeys=2` of the paging probe: protocol-bound / test-only. Wait-poll divisor 16 of `claim_stale_s`: design, derived from a profile value (no hidden duration). sha256 and `fsync` before replace: safety-bound. `request/response_checksum "when_required"`, `proxies={}`, no dualstack/FIPS: safety-bound isolation of the client. Attempt id width (32 hex): protocol-bound. `read_s`/`connect_s` and every retry count: configurable (no botocore default is used). Test-only: moto loopback server, port 0, the `us-east-1` test region. No `defect` remains.

**Dev example profile.** It still holds sentinels for: `storage.write.parallel_writes`, `orphan_min_age_s`, `posix.replace_retries.*`, `scratch.claim_stale_s`, `scratch.tier`, `scratch.path`, `scratch.max_gb`, `read.parallel_reads`, `prefetch_shards`, `range_read_mb`, `write.shard_target_mb` and the `object.*` deployment values. No document or measurement justifies a value; the pilot task or the storage benchmark (T-002b) sets them, and the base profile refuses a real run until then.

## Handoff

- **Current status:** T-005a is complete and self-checked as listed above; awaiting QA/review and the PM's commit. Nothing is committed. The profile example, schema export and docs are consistent with the code.
- **What was already done:** profile keys and enums; the storage package; 347 storage tests plus the real-store module; docs, contract text, notes N107 to N111; `requirements-cpu.txt`; a 10-mutant run (all killed after two test fixes); scratch cleanup.
- **What the next agent must do:** review once (correctness, failure paths, security, Configuration audit, lifecycle, tests, docs); the PM records the pending decisions; the user runs the real-store check (`CURATION_REAL_STORE_PROFILE=<profile.yaml> <.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest tests/storage/test_real_store.py -q`) and reports the store vendor and version; stage tasks call `Storage.resume_check` and `shard_writer` and set `stage_hash`/`input_digest`; T-002b fits the `fit_from_bench` values.
- **What must not be repeated:** do not re-add a lock, lock file or in-process state to the commit protocol; do not use pyarrow `S3FileSystem` for the object store; do not let any client read `~/.aws`, `AWS_*` or instance metadata; do not open `.secrets/`; do not run the full suite in a worktree beyond `tests/storage` and `tests/profile`; remember `-I` hides `src` unless the script adds it, and keep the Windows path under 259 characters in tests (short `root` fixture).

## AUTO PROGRESS 2026-11-11T05:06:58+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev):
  - `## store-dev`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M pyproject.toml`
  - `M src/curation/profile/model.py`
  - `M src/curation/profile/reads.py`
  - `M tasks/active/T-005a-storage-layer.md`
  - `M tests/profile/profile_helpers.py`
  - `M tests/profile/test_config_key_effect.py`
  - `?? src/curation/storage/`
  - `?? tests/storage/`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a\progress2.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\tests\storage\test_storage_object.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\tests\storage\test_storage_tables.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a\fix_colon.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a\fix_mypy.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a\fix_lint.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a\append_tests.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\tests\storage\test_storage_probe.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\tests\storage\test_storage_crash_process.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\tests\storage\crash_child.py`
- last assistant text: Now tests for these, plus a 'RangeReader' unit test and a Windows-independent posix backoff test.
