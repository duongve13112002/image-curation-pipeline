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

- Installed into the project `.venv` (dry-run summary `.tmp/T-005a/pip-dry-run-summary.txt`, the two 970 kB JSON reports were removed in QA round 1: nothing upgraded or removed; wheels also resolve for manylinux2014_x86_64 on 3.11 and 3.12 and win_amd64 on 3.11 by `--platform` dry runs): boto3 1.44.0, pyarrow 26.0.1, moto 5.2.5 (`moto[s3]` plus flask 3.1.3 and flask-cors 6.0.5 instead of `moto[s3,server]`, which would pull cfn-lint, docker, sympy, networkx, pydantic: 28 packages instead of 60). `requirements-cpu.txt` and `docs/dependencies-and-environments.md` still to update.
- Profile: schema, example, read rules, READY test values and the schema export carry 4 approved keys plus 2 more I added and the PM did not name: `storage.object.timeouts.{connect_s,read_s}` (design_required): botocore's own 60 s defaults would otherwise be hidden values. `evict` is enum `lru`, `key_prefix_spread` enum `shard_id|none`. `tests/profile` first run: 853 passed, 2 failed: (1) the owner-stage test, fixed by exempting leaves of a conditional rule that is inactive for the variant (`_inactive_by_condition` in `tests/profile/test_config_key_effect.py`); (2) `test_property_the_loader_never_accepts_what_the_profile_schema_rejects` draws `vlm.roles.scorer.reasoning.template_kwargs_key` = 0.0, which the loader accepts and the schema rejects: not a storage key; the draw moved because the leaf list changed; baseline run impossible (`git archive` denied). Reported under Noticed, not done. The empty-bucket `s3://` is already refused by `src/curation/profile/rules.py` `_check_location` (`parts[1].strip("/")`), so no profile change for it; the layer refuses it again.
- Code: `src/curation/storage/` (errors, settings, keys, state, base, pool, posix, object_store, scratch, probe, shards, tables, layer). Decisions: shard ids passed to the layer must be storable components (`shard_id_for` derives one); attempt directories `shards/<shard>/<stage>/<attempt>/` (spread `shard_id`) or `shards/<stage>/<shard>/<attempt>/`; state key `registry/state/<stage>/<shard>.json`; probe/run record `registry/storage/<run_id>.json`; key file = JSON `{access_key_id, secret_access_key, session_token?}` (proposed to the PM as a question; no document defined it); botocore config isolation (null-device config files, explicit credentials, `proxies={}`, `ignore_configured_endpoint_urls`, no dualstack/FIPS, `when_required` checksums); scratch uses `flock` on Linux and delete-sharing on Windows, poll interval = `claim_stale_s/16`; staging grants exactly the bytes written; links and Windows reparse points are never followed or listed.
- Tests so far (all green on Windows, Python 3.12): commit/kill/two-writer/resume on both backends (31), keys + state parser incl. Hypothesis (77), settings override/refusal/missing per key (122), posix + placement + sweep with a junction/foreign file (27), pool (9). In progress: `test_storage_scratch.py` (accounting fixes just applied), then probe, object (decoy environment, retries, multipart, TLS), tables, moto-double teardown, real-kill subprocess, docs, mutants, audit.
- Phase 1 (interface, posix backend, commit and resume, crash tests): done. Phase 2: in progress as listed above.
- Second record (context nudge 2): all code is in place and `tests/storage` is green: 345 passed in 30 s with `-n 2` on Windows, Python 3.12.10 (commit/kill/two-writer/resume on both backends, real-process kill, keys + state parser with Hypothesis, per-key override/refusal/missing, posix and Windows retry, placement, sweep with junction, scratch incl. 3-process fill, probes, object client isolation with decoy environment and home, retries, multipart, TLS, ranges, paging, tables, pools, prefetch, moto double teardown). `ruff check`, `ruff format --check` and `mypy` (strict, `src/curation` + `tests/profile` + storage tests) clean. Later fixes worth knowing: botocore needs `session_vars` (profile, config_file, credentials_file without environment lookup), a pinned profile name fails with ProfileNotFound; Windows `fsync` needs a writable handle; scratch size counts only `.data`, `.part` and staging files; `ShardWriter.result` returns the committed state; a record that cannot be stored because the commit capability itself is unsupported is tolerated (`Storage.record_error`), any other failure raises; `scratch.tier: pvc_rwx` requires `one_writer_per_file: true` and the tier is stored in the run record; long Windows paths are refused (tests use a short root).
- Open: docs (storage-backends Interface/guarantees/key file/real-store command, execution, contracts, test-plan Storage row, implementation-notes, dependencies, notes N107 to N111 + index), `requirements-cpu.txt`, mutation run (3 to 10 mutants), Configuration audit table, second `tests/profile` run (after the timeouts key and helper edits), cleanup of `.tmp/T-005a` scratch, final report.
- Third record (final): docs done (`docs/storage-backends.md` Layout/commit, two-writer lists word for word, Orphan sweep, Durability limits, Scratch, Interface, Object backend with key file/TLS/lifecycle rule, real-store command; `contracts/README.md` commit protocol with the `storage_state.v1` table and the size-check limit; `docs/execution.md`; `docs/test-plan.md`; `docs/implementation-notes.md`; `docs/dependencies-and-environments.md`; `requirements-cpu.txt`; notes N107 to N111 and the index). Added `tests/storage/test_real_store.py` (skipped unless `CURATION_REAL_STORE_PROFILE` is set; dry-run once on a posix profile: 1 passed). Mutation run: 10 mutants, 8 killed first time, 2 survivors (M7, M9) fixed with a stronger decoy test (`isolated_session()` extracted so the lookups are asserted directly) and a new test (`test_an_attempt_that_raises_discards_its_files...`), then killed. Final runs: `tests/storage` 347 passed, 1 skipped (real store `not_run`); `tests/profile` 855 passed, 2 skipped; ruff check and format clean; mypy clean (56 files); schema export `--check` exit 0.


## Completion report

- **Result:** one storage layer, `src/curation/storage` (backend interface with `posix` and `object` implementations, capability probe recorded per run, node-local scratch cache with a size limit, shard commit protocol with the state file last, resume check, `verify_shard`, orphan sweep, Parquet/Arrow helpers, bounded read/write pools, read-only input views).
- **Done check 1:** `<.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest tests/storage -q -n 2` gave 347 passed, 1 skipped (the real-store module, `not_run`) in 33 s on Windows 11, Python 3.12.10 (attempt 1). **After QA round 1 (final bytes): 389 passed, 1 skipped in 43 s.**
- **Done check 2:** `ruff check` and `ruff format --check` on `src/curation tests/storage tests/profile`: clean; `mypy` (strict, 56 files): no issues; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0; `tests/profile` 855 passed, 2 skipped (attempt 1). **After QA round 1 (final bytes): `tests/profile` 862 passed, 2 skipped; ruff check and format clean on `src/curation tests/storage tests/profile`; mypy strict, 58 files, no issues; export `--check` exit 0.**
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

- **QA round 1 mutation testing (15 mutants on the new lines, `.tmp/T-005a/mutation-log2.txt` and `mutation-log3.txt`; each mutant applied to the real file, one targeted test group run, file restored byte for byte):**

```
R1 sweep ignores a commit that lands during the sweep: killed (test_a_commit_between_the_sweeps_state_read_and_its_listing_is_never_swept[object])
R2 superseded attempt not aged from the state write: killed (test_the_previous_result_is_kept_while_a_reader_may_still_hold_the_old_state)
R3 sweep takes now from the local clock: killed (test_a_machine_whose_clock_runs_far_ahead_does_not_age_a_young_attempt[object])
R4 attempt aged by its oldest file: killed (test_an_attempt_is_aged_as_a_whole_by_its_newest_file)
R5 young state temporary removed: killed (test_a_young_state_temporary_survives_and_an_old_one_goes[posix])
R6 state size cap removed: SURVIVED -> test_an_oversize_state_file_is_refused_before_any_byte_of_it_is_read; rerun: killed
R7 claim taker skips the token check: SURVIVED -> test_a_taker_gives_back_a_stale_claim_that_holds_another_token; rerun: killed
R8 owner releases without its token: killed (test_a_claim_with_another_token_is_given_back_and_never_removed_by_the_old_owner)
R9 heartbeat does not refresh: killed (test_a_fill_slower_than_the_stale_age_with_three_contenders_fills_once)
R10 staging does not reserve growth: SURVIVED -> test_a_staged_write_that_overshoots_because_of_a_concurrent_process_is_rolled_back; rerun: killed
R11 dead partial files never reclaimed: killed (test_dead_partial_and_staged_files_are_reclaimed_and_reported_apart)
R12 probe prefix shared by the processes of a run: killed (test_many_processes_of_one_run_open_at_once_and_all_record_the_same_capabilities)
R13 client loader searches the machine again: killed (test_the_client_ignores_the_machines_aws_environment_and_home)
R14 explicit retry mode removed: SURVIVED, EQUIVALENT today: the isolated session's table default for `retry_mode` is also `standard` in botocore 1.44.0, so the client config is the same with or without the literal; the literal stays so that a later botocore default cannot change the mode (safety-bound)
R15 new directories not synced into their parent: killed (test_every_new_directory_is_synced_into_its_parent)
F11 (loader): the fix reverted: killed by 4 of the 7 new refusal cases (0.0, 1.5 on `template_kwargs_key`, 2.5 on `prompt_id`, 0.5 on `output.schema_id`)
```

- **Test doubles:** every object-backend test uses `moto` 5.2.5 in a loopback server on an OS-chosen port, started and stopped by a fixture with a proof that nothing is left. It is a test double, not evidence for a real store.
- **`not_run`:** a real S3-compatible store, NFS and PVC (command: `docs/storage-backends.md` section "Running against a real store"); Linux and Python 3.11 on this machine (CI covers both; the Linux `flock` and directory-fsync branches are untested locally); GPU (none involved).
- **Changed files:** `src/curation/storage/*` (new), `tests/storage/*` (new), `src/curation/profile/{model,reads}.py`, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json` (regenerated), `contracts/README.md`, `docs/{storage-backends,execution,test-plan,implementation-notes,dependencies-and-environments}.md`, `docs/note/N107` to `N111` and `README.md`, `pyproject.toml`, `requirements-cpu.txt`, `tests/profile/{profile_helpers,test_config_key_effect}.py`. No Git write was made.

### Noticed, not done

- **Round 2:** the longest read of a superseded result is the caller's and is not measured (only the writer's gap is, `commit.max_gap_ms`). A killed process during the probe still leaves its probe prefix (documented, operator action given). With `claim_stale_s` below twice the longest gap between writes of a fill every owner looks stalled and fills repeat (documented as a configuration error). Linux (`flock`, directory `fsync`, hard-link publish on NFS) and a real store remain `not_run`.
- **Round 1:** no heartbeat for a shard writer (only the scratch fill has one): a gap between two files of one attempt longer than `orphan_min_age_s` is a configuration error the layer cannot detect (documented in `docs/storage-backends.md`, Orphan sweep). The Linux branches (`flock`, directory `fsync`, the 259-character check is Windows only) are `not_run` here; the next CI run proves them. A conditional put would remove the duplicated-work case altogether (N110).
- **Dev example profile:** it keeps sentinels for `storage.write.parallel_writes`, `orphan_min_age_s`, `posix.replace_retries.*`, `scratch.claim_stale_s`, `scratch.claim_poll_s`, `scratch.tier`, `scratch.path`, `scratch.max_gb`, `read.*`, `write.shard_target_mb` and the `object.*` deployment values; no document or measurement justifies a value (pilot task or T-002b).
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
| claim takeover age (dead or stalled owner; round 2: must be at least twice the longest gap between two writes of a fill, documented in the example profile and `storage-backends.md`) | `storage.scratch.claim_stale_s` (new) | number > 0 | `design_required` | `test_a_claim_older_than_the_profile_value_is_taken_over`, `test_a_younger_claim_is_not_taken_over...`, `test_a_fill_slower_than_the_stale_age_with_three_contenders_fills_once`, `test_a_blocked_fill_loses_its_claim_and_never_publishes_over_the_new_owner`, `test_a_slow_owner_that_keeps_progressing_is_never_taken_over` / C refusal | configurable |
| claim poll interval (F9, new) | `storage.scratch.claim_poll_s` | number > 0 and <= `claim_stale_s` | `design_required` (READY 5) | C override (3), `test_a_waiter_polls_at_the_profile_interval_until_the_other_writer_finishes` / C refusals (0, `design_required`, above `claim_stale_s`) | configurable (replaces the hidden `claim_stale_s / 16`) |
| read pool | `storage.read.parallel_reads` | int >= 1 | `fit_from_bench` | `test_parallel_reads_and_writes_bound_the_two_pools`, `test_a_scratch_fill_reads_ranges_in_parallel...` / C refusal (0) | configurable |
| prefetch depth | `storage.read.prefetch_shards` | int >= 1 | `fit_from_bench` | `test_prefetch_keeps_prefetch_shards_loads_in_flight...` / C refusal | configurable |
| range size | `storage.read.range_read_mb` | int >= 1 | `fit_from_bench` | `test_range_read_mb_sets_the_size_of_the_ranged_requests...` / C refusal | configurable |
| read cache | `storage.read.cache` | enum `scratch`/`direct` | `scratch` | `test_the_read_cache_setting_chooses_scratch_or_direct_reads` / C refusal | configurable |
| commit mode | `storage.write.commit` | enum `manifest_last` | `manifest_last` | commit tests (state last) / C refusal | protocol-bound |
| shard size | `storage.write.shard_target_mb` | int >= 1; consumed as `Storage.shard_target_bytes` for stages | `fit_from_bench` | `test_shard_target_bytes_follows_the_profile` / C refusal | configurable (stage-packed) |
| key spread | `storage.write.key_prefix_spread` | enum `shard_id`/`none` | `shard_id` | `test_key_prefix_spread_changes_the_layout` / C refusal | configurable |
| write pool | `storage.write.parallel_writes` (new) | int >= 1 | `fit_from_bench` | `test_parallel_reads_and_writes_bound_the_two_pools` / C refusal | configurable |
| orphan age | `storage.write.orphan_min_age_s` (new) | number > 0; must exceed the longest gap in one attempt and the longest read of a superseded result (documented in the example profile and `storage-backends.md`; round 2: the gap is recorded per process as `counters.commit.max_gap_ms`, `test_the_longest_gap_inside_an_attempt_is_recorded_for_the_run`) | `design_required` | `test_the_sweep_age_follows_the_profile_value`, `test_the_sweep_keeps_young_orphans...`, `tests/storage/test_storage_sweep.py` / C refusal | configurable |
| resume | `runtime.resume` | bool | `true` | `test_resume_false_answers_not_done_even_with_a_valid_state`, `test_backend_and_resume_are_selected_by_the_profile` / `test_resume_must_be_a_boolean` | configurable |

**Retained literals.** S3 key limit 1,024 bytes, 255-byte component, 259-character Windows path (`keys.py`): protocol-bound / artifact-bound (platform limits). S3 5 MiB minimum part (`settings.S3_MIN_PART_MB`, `probe.S3_MIN_PART_BYTES`): protocol-bound. Retry statuses 408/429/500/502/503/504 and backoff doubling factor 2: protocol-bound (RFC 9110 semantics) and design (doubling is the documented shape of the key `backoff_s`). State parser cap 16 MiB (`MAX_STATE_BYTES`): protocol-bound parser limit. Listing page size 1,000 and `MaxKeys=2` of the paging probe: protocol-bound / test-only. Heartbeat divisor 3 (`scratch.HEARTBEAT_DIVISOR`; the owner refreshes a claim every `claim_stale_s / 3`): protocol-bound (it only has to stay above 1 for a live claim to stay fresh; the duration is derived from a profile value). The wait poll is now the profile key `claim_poll_s` (no divisor). `LONGEST_NAME_CHARS` (longest file name inside the scratch folder, for the Windows 259-character check) and `IS_WINDOWS`: platform-bound. `COPY_CHUNK_BYTES` (1 MiB, posix copy buffer): protocol-bound, no behavioural effect. Client `retries.mode = "standard"` and `defaults_mode = "legacy"`: safety-bound (they stop a machine value from choosing a mode; the attempt count is a profile value). The `SSLKEYLOGFILE` refusal: safety-bound. Round 2: the extended-length prefixes (`\\?\` and `\\?\UNC\`) in `fspath.py`: platform-bound (Windows path syntax); the `commit.max_gap_ms` unit (milliseconds) and the `registry/clock/` marker age (`orphan_min_age_s`, no new literal): protocol-bound reporting; no new deployment value was added (the stalled-owner fix reuses `claim_stale_s`). Probe object names and the clock marker prefix `registry/clock/`: protocol-bound layout. sha256 and `fsync` before replace: safety-bound. `request/response_checksum "when_required"`, `proxies={}`, no dualstack/FIPS: safety-bound isolation of the client. Attempt id width (32 hex): protocol-bound. `read_s`/`connect_s` and every retry count: configurable (no botocore default is used). Test-only: moto loopback server, port 0, the `us-east-1` test region. No `defect` remains.

**Dev example profile.** It still holds sentinels for: `storage.write.parallel_writes`, `orphan_min_age_s`, `posix.replace_retries.*`, `scratch.claim_stale_s`, `scratch.claim_poll_s`, `scratch.tier`, `scratch.path`, `scratch.max_gb`, `read.parallel_reads`, `prefetch_shards`, `range_read_mb`, `write.shard_target_mb` and the `object.*` deployment values. No document or measurement justifies a value; the pilot task or the storage benchmark (T-002b) sets them, and the base profile refuses a real run until then.

## Handoff

- **Current status:** T-005a, QA round 2 (fix round 2 of 3) is complete and self-checked (see `### Round 2 result`); awaiting re-review of the delta and the PM's commit. Nothing is committed. The profile example, schema export and docs are consistent with the code.
- **What was already done:** profile keys and enums; the storage package; 389 storage tests plus the real-store module (after QA round 1); docs, contract text, notes N107 to N111; `requirements-cpu.txt`; a 10-mutant run and a 15-mutant run for round 1 (every survivor got a test, R14 is equivalent); QA round 1 items 1 to 13 (orphan sweep on the store clock that never removes a named, progressing or just-superseded attempt; scratch quota for staged uploads, claim tokens with a heartbeat, per-process probe prefix and record, whole-table client isolation, directory sync, the F11 loader fix); scratch cleanup.
- **What the next agent must do:** review once (correctness, failure paths, security, Configuration audit, lifecycle, tests, docs); the PM records the pending decisions; the user runs the real-store check (`CURATION_REAL_STORE_PROFILE=<profile.yaml> <.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest tests/storage/test_real_store.py -q`) and reports the store vendor and version; stage tasks call `Storage.resume_check` and `shard_writer` and set `stage_hash`/`input_digest`; T-002b fits the `fit_from_bench` values.
- **What must not be repeated:** do not re-add a lock, lock file or in-process state to the commit protocol; do not use pyarrow `S3FileSystem` for the object store; do not let any client read `~/.aws`, `AWS_*`, a model folder or instance metadata, and do not drop the `SSLKEYLOGFILE` refusal; do not take "now" from the local clock in the sweep or in a claim; do not write one probe prefix or one record key for all processes of a run; do not size scratch files from `DirEntry.stat()`; do not compare a raw `Path.resolve()` result with another (use `curation.fspath`); do not close a staged file before its upload is over; do not let a claim be refreshed without progress or a fill publish with a plain replace; do not open `.secrets/`; do not run the full suite in a worktree beyond `tests/storage` and `tests/profile`; remember `-I` hides `src` unless the script adds it, and keep the Windows path under 259 characters in tests (short `root` fixture).

## Round 1

QA round 1 (Gemini PASS with minor findings; Claude review FAIL at `f6949dc`, five P2). All twelve items accepted. Class sweep first (written before any code change), then one progress line per finished item.

### (a) Decisions that act on an earlier observation another process can invalidate

| # | Where | Observed | Acted on | What can happen in between | Outcome before the fix → rule after |
|---|---|---|---|---|---|
| a1 | `shards.sweep_orphans` | the state file, read once before listing | deletes every unnamed attempt's old files | a writer commits (names its attempt); a writer progresses; a reader holds the old state | data loss, redo → re-read the state before each attempt's removal; skip the named attempt |
| a2 | `shards.sweep_orphans` | per-file `modified` vs the local clock | file deletion | the attempt is still being written; the previous result was superseded a moment ago | in-progress and just-superseded files deleted → age an attempt as a whole (newest file) and require the state file itself to be older than the age (the state write is the supersede time), both on the store's clock |
| a3 | `ShardWriter.commit` | `stat` size of each landed file | writes the state file | a sweep removes or a process rewrites a file between the check and the state write | state names a missing file; resume says `file_missing`, shard redone (waste, never a mixed result) → unchanged by design; window closed by a2 (a progressing attempt is never old); documented |
| a4 | `resume_check` | state, then one `stat` per file | verdict | a new commit or a sweep lands between | `done` for a state that is superseded a moment later, or `not done` → redo (waste) → unchanged; the answer is always one consistent state read |
| a5 | `read_listed`, `open_listed` | state read by the caller, then the files | reading | a commit supersedes; the sweep deletes the old attempt | `ObjectNotFound` under a reader → no deletion before `orphan_min_age_s` after the supersede (a2); documented as the minimum for the longest read |
| a6 | `read_state` | whole object read, then size check | parse | the object is huge | memory use before refusal → bounded ranged read of `MAX_STATE_BYTES + 1` |
| a7 | `scratch.make_room` + `StagedFile.write` | `used_bytes()` scan | writes the bytes | another process or thread writes at the same time | limit overshoot → reserve (grow the file) before writing, re-scan, roll back on overshoot, as `_fill` does |
| a8 | `scratch._claim_is_stale` → `_break_claim` | claim mtime older than the stale age | renames away whatever claim is at the path | the owner is alive; the first taker already made a fresh claim | live owner's claim broken, several fills → owner refreshes the claim; a random token; break only a claim whose token was read and is found again; restore a wrongly taken claim |
| a9 | `lease` `finally` | the claim path | unlinks it | the claim now belongs to a taker | a taker's claim removed → remove only when the token is ours |
| a10 | `scratch._evict_one` / `_try_evict` | mtime order, then the lock | unlink | a lease is taken meanwhile | none: the lock (Linux) or the refused delete (Windows) decides at the moment of removal |
| a11 | `scratch._open_lease` | open, lock, then `fstat` size and `st_nlink` | returns the lease | the entry is evicted or replaced between open and lock | none: checked on the held descriptor |
| a12 | `scratch._fill` | scan after reserving | rollback | two reservations overshoot together | both roll back, one retry round, then `QuotaError` → kept; test added (F7) |
| a13 | `probe._cleanup` | listing of `registry/probes/<run id>` | deletes everything listed | another process of the same run is probing under the same prefix | probes of other processes deleted, opens fail → own random prefix per process, clean only that |
| a14 | `layer.Storage.open` | probe result for the needed capability | tolerates a failed record write only if the capability is unsupported | the record key is shared with other processes | confusing failures → per-process record key |
| a15 | `probe.list_v2`, `probe.multipart_copy` | one client call | records `unsupported` for the run | one transient 503 | permanent false `unsupported` → both calls go through the layer's retry loop |
| a16 | `scratch.make_room` | `used_bytes()` includes dead processes' `.part`/`.stage` | `QuotaError` | a killed process left reserved bytes | scratch fills up for good → reclaim `.part`/`.stage` that are older than the stale age and have no live owner; report them separately |

### (b) Keys, prefixes and file names shared by all processes of one run or node

| Name | Shared by | Collision? | After the fix |
|---|---|---|---|
| `registry/probes/<run id>/...` | all processes of a run | yes (probes write the same keys; one process's cleanup deletes the others') | `registry/probes/<run id>/<process id>/...` (32 random hex digits per `Storage` object), cleaned by that process only |
| `registry/storage/<run id>.json` | all processes of a run | yes (last writer wins, partial view of the run) | `registry/storage/<run id>/<process id>.json`, one file per process |
| `shards/.../<attempt>/...` | none (random per `ShardWriter`) | no | unchanged |
| `registry/state/<stage>/<shard>.json` | writers of one shard | intended (decision 92) | unchanged |
| `registry/state/<stage>/<shard>.json.<hex>.tmp` | none (random) | no | unchanged |
| `registry/clock/<hex>` (new, store time marker) | none (random per call) | no | new, deleted at once |
| posix temporary names in the destination directory | none (random) | no | unchanged |
| scratch `<name>.claim` | all processes of a node | intended (the exclusive create decides) | content is a random token; refreshed by the owner |
| scratch `<name>.data` | all processes of a node | intended (content-addressed, atomic rename) | unchanged |
| scratch `<name>.<hex>.part`, `<hex>.stage`, `<name>.stale-<hex>` | none (random) | no | `.part` and `.stage` reclaimed when dead (item 8) |
| scratch `.clock` (new, one per scratch folder) | all processes of a node | harmless: only its mtime is read, by touching it | new; the folder supplies its own time |

### (c) botocore 1.44.0 session variables (`botocore/configprovider.py`, `BOTOCORE_DEFAUT_SESSION_VARIABLES`, 37 entries) and loader search paths

Every entry gets its environment name and its config-file name removed by one loop over the table (default and converter kept), so a new entry of a later version is covered as well. Where the value comes from after the fix:

| Entry (environment names removed) | Value after the fix |
|---|---|
| `profile` | `None` (no profile) |
| `config_file`, `credentials_file` | the null device (`os.devnull`) |
| `region` | the profile (`region_name` argument) |
| `data_path` | `None`; a Loader limited to botocore's and boto3's own `data` folders is registered (no `~/.aws/models`, no `AWS_DATA_PATH`) |
| `ca_bundle` | `None`; `verify` is explicit (certifi, a profile file or `False`) |
| `retry_mode`, `max_attempts` | explicit client `Config(retries={"total_max_attempts": 1, "mode": "standard"})`; table values neutral |
| `defaults_mode` | explicit `Config(defaults_mode="legacy")` (no environment value) |
| `request_checksum_calculation`, `response_checksum_validation` | explicit `when_required` |
| `use_dualstack_endpoint`, `use_fips_endpoint`, `ignore_configured_endpoint_urls` | explicit `False`, `False`, `True` |
| `metadata_service_timeout`, `metadata_service_num_attempts`, `ec2_metadata_service_endpoint(_mode)`, `ec2_metadata_v1_disabled`, `imds_use_ipv6` | table defaults only; the credential chain is unreachable because credentials are explicit |
| `csm_*`, `parameter_validation`, `api_versions`, `endpoint_discovery_enabled`, `sts_regional_endpoints`, `user_agent_appid`, `request_min_compression_size_bytes`, `disable_request_compression`, `sigv4a_signing_region_set`, `account_id_endpoint_mode`, `disable_host_prefix_injection`, `auth_scheme_preference`, `tcp_keepalive`, `s3_disable_express_session_auth` | table defaults (no environment or file source) |
| proxies (`HTTP(S)_PROXY`, `NO_PROXY`), not a table entry | `proxies={}` (kept, tested) |
| `SSLKEYLOGFILE`, not a table entry (`httpsession.py` 184 to 188 would log TLS session keys to it) | refused with `StorageConfigError` unless the interpreter ignores the environment |
| `REQUESTS_CA_BUNDLE`, `AWS_CA_BUNDLE` (`endpoint.py` 440 to 460) | never read: `verify` is always explicit |

Loader search paths in 1.44.0 (`loaders.py` 237 to 262): `CUSTOMER_DATA_PATH` (`~/.aws/models`) and `BUILTIN_DATA_PATH` by default, plus `AWS_DATA_PATH`/`data_path` through the session. After the fix only the library's own data folders remain.

### (d) Every size and age measurement

| Measurement | Before | After |
|---|---|---|
| scratch bytes in use | `DirEntry.stat().st_size` (Windows: stale for a file open for writing) | `os.stat(path).st_size`; staging files grown by reservation (truncate) before each write and written unbuffered |
| claim age | `clock() - claim.stat().st_mtime` with the local clock | the folder's own time (the mtime of the folder's `.clock` file, touched with `os.utime(path, None)` and read back), claim mtime refreshed by the owner every `claim_stale_s / 3` |
| `.part` / `.stage` age | none | same folder time against `st_mtime`; `.stage` also needs `_try_evict`-style proof that no process holds it |
| LRU order | `DirEntry.stat().st_mtime` | unchanged (only a relative order) |
| lease validity | `os.fstat` on the held descriptor | unchanged |
| attempt age and "now" in the sweep | per-file `modified` against `time.time()` | store clock: the `modified` of a marker written and read back through the backend; attempt age = newest file; state age = `modified` of the state file |
| commit landed check, resume size check | backend `stat` size | unchanged |
| state size cap | after the whole read | `stat` first; an object larger than `MAX_STATE_BYTES` is refused before it is read |
| copy chunk (posix `copy`) | unclassified 1 MiB literal | named `COPY_CHUNK_BYTES`, classified `protocol-bound` (an I/O buffer bound: any size copies the same bytes) |
| size of a temporary file in a posix listing | `DirEntry.stat()` (stale on Windows while the file is open) | `os.stat(path)` for `.tmp` names (the sweep ages an attempt by its newest file) |
- Items 1 and 2 (F1, F6, F12 state cap) done: `sweep_orphans(stage, shard)` takes now from `Storage.store_time()` (a marker written and read back), ages an attempt by its newest file, requires the state file to be older than `orphan_min_age_s` (its write is the supersede time), skips the named attempt and re-reads the state before each attempt's removal; `read_state` refuses an oversize state from `stat` before reading. New `tests/storage/test_storage_sweep.py` (P1 schedule, slow writer, reader holding the old state, local clock ten ages ahead, wrong-size landed file, young temporary): sweep, commit and posix files 71 passed. Next: item 3 (scratch quota).
- Context note (307K): done so far in Round 1 = lists (a)-(d), items 1+2 (sweep, store clock, state cap, tests in test_storage_sweep.py), and the full rewrite of `scratch.py` WRITTEN BUT NOT YET TESTED (claim token + heartbeat, os.stat sizes, reserve-before-write staging, dead .part/.stage reclaim with split quota message, folder clock via os.utime(None), Windows long-path check, uses new `settings.claim_poll_s`). Open: add key `storage.scratch.claim_poll_s` (model.py ~l.223, settings.py, example yaml, schema export, READY_VALUES, storage_helpers, config tests, audit); update scratch tests (POLL_DIVISOR gone) and add F2/F3/F7/F8 tests incl. separate processes; item 5 (per-process probe prefix and record, 30 processes); item 6 (isolated_session over the whole var table, Loader, retry mode standard, decoy tests, N107/docs); items 10-12 (posix mkdir fsync, loader leaf class F11, probes through retry loop, Storage.open closes backend, TLS in record, Interface errors, copy chunk const, pip dry-run files); docs, audit, 5-10 mutants, final runs (tests/storage, tests/profile once each), cleanup, reply <15 lines.
- Items 3, 4, 8, 9 done (code + tests): `scratch.py` rewritten (os.stat sizes; reserve-before-write staging, unbuffered; claim token + owner heartbeat at claim_stale_s/3; break only after reading the token and re-checking staleness, restore otherwise; dead .part/.stage reclaimed, quota message splits entries vs unfinished; folder clock via os.utime(None); Windows long-path check); new key `storage.scratch.claim_poll_s` (design_required, refused above claim_stale_s) in model, settings, example, schema export, READY values, config tests. New `test_storage_scratch_races.py` (13 tests incl. 3 processes staging against one limit and 3 processes with a fill 3x the stale age: exactly one fill): scratch, races and config files 160 passed. Next: item 5 (probe prefix and record per process).
- Item 5 (F4) done: probes under `registry/probes/<run id>/<process id>/` (cleaned by that process only), run record one file per process `registry/storage/<run id>/<process id>.json` (`Storage.process_id`; record carries `process_id` and the TLS mode); `Storage.open` closes the backend when probing or the record write fails; the `list_v2` and `multipart_copy` probes go through the retry loop. Test: 30 real processes open at one moment with one run id, all succeed, same capabilities, 30 records, no probe leftovers (probe and posix files: 40 passed). Next: item 6 (client isolation).
- Item 6 (F5) code+tests done: `isolated_session()` rewrites the WHOLE botocore variable table (no env name, no config-file name; profile None; the two files = os.devnull), registers a Loader limited to botocore/boto3 own data (no ~/.aws/models, no AWS_DATA_PATH), client Config retries {total_max_attempts 1, mode standard} + defaults_mode legacy, SSLKEYLOGFILE refused (botocore httpsession.py 183-188 would log TLS keys; not a table entry); REQUESTS_CA_BUNDLE is ignored because verify is always explicit (endpoint.py 440-455). Tests: decoy model folder + AWS_DATA_PATH + modes + loader paths asserted; generic test over every table entry (36) with a teeth check; key-log refusal; test_storage_object.py 29 passed. STILL OPEN (as of 361K): N107 + docs/storage-backends.md correction (client isolation text, retry mode literal); item 7 mostly done inside test_storage_sweep (size mismatch, young temp) + scratch races (rollback); item 10 posix mkdir fsync (make_dirs_durable in posix.py + test); item 11 F11 loader leaves laxer than schema (find class, fix, tests, export check); F12 rest: Interface table errors, copy chunk const COPY_CHUNK_BYTES, pip dry-run json removal (keep txt summary), Round 1 docs (contracts: record per process, sweep rule; storage-backends: sweep/orphan_min_age_s must exceed, per-process record, scratch), audit rows (claim_poll_s, heartbeat/divisor literals, copy chunk, retry mode), implementation-notes, mutants 5-10 on new lines, final tests/storage + tests/profile once each, ruff/mypy/export check, cleanup, reply <15 lines.
- Done at ~440K: item 10 (make_dirs_durable + COPY_CHUNK_BYTES + os.stat for .tmp in list_pages, 2 tests), item 11 (roles.py _coerce: a plain float on a string-typed role key now stays typed so the schema refuses it; 7 refusal cases; mutant killed by 4 tests; 3 explore seeds x 500 clean), pip JSON removed (summary txt), docs: storage-backends (layout, sweep rules, scratch, Interface errors, client isolation, TLS mode), N107, contracts/README, test-plan, implementation-notes. STILL OPEN: task-file Configuration audit rows + class-sweep list edits (c),(d) + completion report; mutants 5-10 on new lines; final tests/storage + tests/profile once, ruff, mypy, export check; cleanup; reply.
- Round 1 COMPLETE at ~470K: items 1-13 done; mutants R1-R15 (3 survivors fixed with tests, R14 equivalent); final: tests/storage 389 passed 1 skipped, tests/profile 862 passed 2 skipped, ruff/mypy/export clean. Left: scratch cleanup of .tmp/T-005a and the final reply.

## Round 2

QA round 2 (delta retest of `243197d`: one new P2, N1; N2 to N6 and test hygiene accepted by the PM). Class sweep first, written before any code change; one progress line after the lists and after item 1.

### (a) Every place that resolves a path and then compares, prefixes or tests containment on the result

Risk: on Windows `ntpath.realpath` (3.12) keeps or strips the extended-length prefix `\\?\` depending on what the file system looks like at two moments inside one call, so a path whose parent is missing (or appears during the call) can come back as `\\?\D:\...` on one side and `D:\...` on the other; 3.11's implementation differs but has the same family of forms. Fix of the class: ONE module (`curation/fspath.py`) that resolves, removes the extended-length prefix (`\\?\X:\` to `X:\`, `\\?\UNC\` to `\\`) and compares, used by every site below; no site compares a raw `resolve()` result.

| # | Site | What is compared | Can a side carry the prefix or another form? | Outcome before | Fix |
|---|---|---|---|---|---|
| 1 | `storage/keys.py` `local_path` (`_under(path.resolve(), root.resolve())`) | resolved key path (parent often missing) against the resolved root | yes: the key's parent is created by another process during the call (N1) | a legal key refused (`StorageKeyError`) | `fspath.resolve` / `is_under`; a real link out of the root is still refused |
| 2 | `storage/layer.py` `_resolve_dir` (`root not in resolved.parents`) | resolved `data_root` / `scratch.path` (usually missing at first start) against the resolved project root | yes: the same race when 30 processes start and one creates the folder | a legal relative path refused (`StorageConfigError`) | `fspath.resolve` / `is_under` |
| 3 | `storage/layer.py` `_nested` (data root against scratch root) | two resolved folders, each possibly just created | yes, through site 2 | a nested pair missed or a spurious refusal | `fspath.is_under` both ways |
| 4 | `storage/layer.py` posix backend root (`Path(location).resolve(strict=False)`) | becomes the root every key path is joined to and later compared with (site 1) | yes: a prefixed root would then be carried into every path and the 259-character check | prefix kept for the life of the process | `fspath.resolve` |
| 5 | `profile/paths.py` `is_under`, `resolve_location`, the `root.resolve()` callers (path kinds, the secrets checks) | configured location against the project root or `.secrets` | yes (the location may not exist yet and another process may create it) | a legal profile refused at load | `fspath.resolve` / `is_under` (paths.py keeps its names and delegates) |
| 6 | `profile/load.py` `_display` (`resolve().relative_to(root)`), `_read_chain` (`resolve()` for the loop check, `is_under(current.resolve(strict=False), root)` for the parent file) | display name; loop detection; parent-file containment | the parent file may not exist (prefix possible); the loop check resolves existing files only | `_display` falls back to the plain name (cosmetic); the parent check could refuse wrongly | `fspath.resolve` / `is_under` |
| 7 | `profile/rules.py` (writes against input roots, through `P.resolve_location` and `P.is_under`) | resolved output and input locations | yes, through site 5 | wrong containment verdict | fixed through site 5 |
| 8 | `storage/scratch.py`, `settings.py`, `posix.py`, `object_store.py` | no `resolve`, no containment test (checked by grep) | n/a | none | no change |

### (b) Every liveness signal, with each phase of its owner's life

Signals: an open handle (`h`), a shared `flock` on Linux (`L`), a file modification time kept fresh (`m`), a token (`t`). "yes" = present in that phase; "after" = the state after this round.

| Owner / signal | fill or stage write | after `finish()` | during the upload (and retries, backoff) | idle owner, no progress | on error | process killed |
|---|---|---|---|---|---|---|
| `.stage` (`h` + `L`, Windows: the handle blocks delete) | yes | **no (N2): handle closed at `finish()`**; after: kept open until `discard()` | **no**; after: yes | n/a | `discard()` in `finally`: removed | handle and flock end with the process: reclaimed after `claim_stale_s` |
| `.claim` (`m` + `t`) | refreshed by a timer whatever the fill does (**N3**); after: refreshed only when the part file's mtime moved since the last beat, and only while the claim still holds the owner's token | n/a | n/a | **held without bound (N3)**; after: goes stale after `claim_stale_s`, a waiter takes over | released if its token is ours (`finally`) | stale after `claim_stale_s`, taken over |
| `.part` (`m`) | written by the fill (its own mtime moves) | n/a | n/a | goes stale; reclaimed only when room is needed | unlinked in `finally` | reclaimed after `claim_stale_s` |
| lease (`h` + `L`) | n/a | n/a | n/a | held while a reader holds the file | closed by the context manager | kernel drops it |
| shard writer attempt (newest file `m`) | files land one by one | n/a | state write is the last step | a gap longer than `orphan_min_age_s` is a configuration error (documented, N6: recorded as a per-process maximum) | `abort`/`finally` discards the attempt | swept after the age |
| scratch folder clock (`.clock` file) | n/a | n/a | n/a | n/a | n/a | one shared file; nothing to clean |

### (c) Every cleanup of the layer and of the tests that is skipped when the process is killed or a step raises

| Item | Cleanup now | Skipped when | Resolution |
|---|---|---|---|
| probe objects (`registry/probes/<run>/<process>/`) | after the probes, not in a `finally` | a step raises a `BaseException`; the process is killed | cleanup moves into a `finally` (covers raises); a kill leaves a bounded set (posix a few bytes, object up to about 10 MiB for `multipart_copy`): **documented** in `docs/storage-backends.md` with the operator action (N4; the smaller change) |
| clock marker (`registry/clock/<hex>`) | `finally` in `store_time` | killed between write and delete | the sweep removes markers older than `orphan_min_age_s` (new, small) |
| claim file | `finally` in `lease` | killed | stale takeover (N3) |
| `.part` | `finally` in `_fill` | killed | `_reclaim_dead` |
| `.stage` | `discard()` in `finally` | killed | `_reclaim_dead` (now also correct during the upload, N2) |
| `.stale-<hex>` file left by a taker | `finally` in `_break_claim` | killed between rename and unlink | `_reclaim_dead` removes `.stale-*` files older than `claim_stale_s` (new, small) |
| shard attempt files | `abort`/exception discards | killed | sweep |
| run record `registry/storage/<run>/<process>.json` | written at open and close | killed | the start record stays: intended evidence |
| tests: 30 `open_child.py`, 3 `stage_child.py`, 3+3 `scratch_child.py`, a timed-out `communicate` | `communicate(timeout=...)` | a timeout, a failed assertion or an exception before `communicate` | one helper `run_children`/`kill_all` in `storage_helpers` with `finally: kill + wait` for every started child (PIDs recorded by the `Popen` objects, never by name) |
| tests: `store.close()`, moto server | fixtures and `finally` | a failing test | unchanged (checked) |
- Round 2 lists (a)-(c) written before code. Plan: fspath.py shared helper + deterministic and process stress tests (item 1); then N2 (keep staged handle open), N3 (claim refreshed only on part-file progress, token check before publish, link-based exclusive publish), N4 (probe cleanup in finally, document kill leftover), N5 comment, N6 example-profile comment + per-process max commit gap in the record, test children killed in finally, docs, audit, mutants, final tests/storage once (tests/profile once because profile/paths.py and load.py change).
- Item 1 (N1) done: new src/curation/fspath.py (resolve, is_under, is_nested, strip_extended_prefix); every site of list (a) routed through it (keys.local_path, layer._resolve_dir/_nested/posix root, profile/paths.py, profile/load.py). Reproduced first on unfixed code: both deterministic ntpath schedules failed and 6 processes x 250 rounds refused 169 of 1500 legal keys; after the fix 51 path/key tests pass (link refusal tests unchanged). 30-process x20 run still to do on final bytes. Next: N2, N3, N4-N7.
- Round 2 at ~300K: items 1-7 coded and tested in isolation. N1 fspath.py + all list (a) sites; N2 StagedFile.finish keeps handle (tests: reclaim_child.py process, object retry-backoff test); N3 heartbeat refreshes claim only when part mtime moved, token check before publish, exclusive os.link publish, mark_progress in _download, nlink dedupe, .stale- reclaim (tests: blocked fill C3, progressing slow owner, exclusive publish); N4 probe cleanup in finally + kill leftover documented; N5 comment 37; N6 example-profile rule + counters.commit.max_gap_ms + clock-marker sweep; item 7 Children helper (finally kill) in 4 multi-process tests. Docs done (storage-backends, contracts, test-plan, implementation-notes, example yaml), audit rows done. Mutants Q1-Q12: 10 killed; Q4/Q5 (each token check alone) equivalent by redundancy, combined run pending. STILL OPEN: combined Q4+Q5 mutant, final: ruff/mypy/export check, tests/storage once, tests/profile once (profile/paths.py, load.py changed), 30-process open test x20, completion report + handoff text, cleanup of .tmp/T-005a, reply <12 lines.

### Round 2 result

- **Item by item:** 1 (N1) fixed: `src/curation/fspath.py` (resolve, `is_under`, `is_nested`) used at every site of list (a); proven by two deterministic `ntpath` schedules (key parent, data root), six processes x 250 rounds (reproduced first: 169 of 1500 legal keys refused on the unfixed code, 0 after), the old link-refusal tests unchanged, and the 30-process open test **20 of 20 consecutive runs passed** (`.tmp/T-005a/repeat30-log.txt`). 2 (N2) fixed: the staged handle stays open until `discard()`; tests with a reclaimer in a separate process (a finished staged file; a retried upload during the backoff). 3 (N3) fixed without a new key: the claim is refreshed only while the part file is written, the owner re-checks its token before publishing and publishes with an exclusive hard link; tests: blocked fill (the reviewer's C3), slow progressing owner, exclusive publish. 4 (N4) the smaller change: cleanup in a `finally` plus the bounded leftover of a killed process documented with the operator action. 5 (N5) comment corrected (37). 6 (N6) example-profile comment and `counters.commit.max_gap_ms` in the per-process run record (about 12 lines). 7 test hygiene: `Children` (kill in `finally`) in all four multi-process tests plus the new ones.
- **Final checks (final bytes):** `tests/storage` 413 passed, 1 skipped; `tests/profile` 862 passed, 2 skipped (run because `profile/paths.py` and `profile/load.py` changed); ruff check and format clean on `src/curation tests/storage tests/profile`; mypy strict, 60 files, no issues; export `--check` exit 0.
- **Mutation testing (13 mutants on the new lines, `.tmp/T-005a/mutation-log-r2.txt`):** Q1 prefix not removed, Q2 data root without the resolver, Q3 heartbeat ignores progress, Q6 no exclusive publish, Q7 `finish()` closes the handle, Q8 taker leftovers, Q9 hard link counted twice, Q10 last gap not recorded, Q11 probe cleanup, Q12 clock markers: killed. Q4 and Q5 (each of the two token checks before the publish, removed alone) survived because they back each other up; both removed together: killed by `test_a_blocked_fill_loses_its_claim_and_never_publishes_over_the_new_owner`. The exclusive hard link is a third guard.
- **`not_run`:** Linux and Python 3.11 (the extended-length prefix is a Windows form, so those tests are skipped on Linux and the pure `strip_extended_prefix` test runs there; the `flock`, directory-`fsync` and NFS hard-link branches wait for the next CI run), a real S3 store and NFS, an external kill with a signal.

## Review record (PM, 2026-11-11)

High-risk change (storage, resume state, several processes): two reviewers of different families, neither wrote the change. Two counted fix rounds of three.

- **Review of `f6949dc`: FAIL (five P2).** Fix round 1 = `243197d`.
- **Retest 1 of `f6949dc..243197d`: FAIL.** Gemini 3.8 Flash high (reading): PASS. Claude Opus 5.5 high (probes): N1 P2 (on Windows a legal key was refused while another process created its parent; `tests/storage` 1 failed), N2 and N3 P3, N4 to N6 P4. The proven probe stood. Fix round 2 = `72ae795`.
- **Retest 2 of `243197d..72ae795`: PASS by both.** Gemini (reading): N1 to N6 fixed, no new finding. Claude Opus (19 probes, 3 mutants, all killed): N1 fixed (10 of 10 legal keys accepted at the 5 resolver sites on the deterministic schedule, 0 of 2,400 refused under stress, links leaving the root refused 15 of 15, the 30-process open test 12 of 12); N2, N3 fixed; N4 to N6, F4 and F8 fixed; `tests/storage` 413 passed, 1 skipped; `tests/profile` 862 passed, 2 skipped (Windows).
- **Non-blocking notes kept as follow-ups (P4):** P4-a `contracts/README.md` does not name `counters.commit.max_gap_ms`, and a killed process writes no value; P4-b a lead, not verified (needs a note under R-008 before it is acted on): an object store may date a multipart object at its start, so a sweep could see an age larger than `max_gap_ms` by one upload's duration; P4-c documented trade-off (a fill block slower than half of `claim_stale_s` costs one repeated download).
- **Accepted.** `not_run`: Linux and Python 3.11 (`flock` reclaim, directory sync, hard-link publish: proven by the next CI run), a real object store, NFS, an external kill by signal.

## AUTO PROGRESS 2026-11-11T07:06:07+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev):
  - `## store-dev`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\probes\test_probe_r2.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\probes\conftest.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\loop30.sh`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\retest2.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\run.sh`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\cleanup.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\retest1.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\mutrun.sh`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\mutate.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\store-dev\.tmp\T-005a-review\s\probe_table.py`
- last assistant text: Fixing the stress probe: it now records every exception type and its barrier has a timeout.
