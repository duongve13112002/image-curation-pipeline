# Model and data storage

## Models

Weights live under `models/` in the project root (Git-ignored). Each model has a registry entry (`models.<id>`) verified at load time: repository, revision, file names, sizes, SHA-256, platform, licence. GGUF models and their projector file (for example the dev profile's 2-bit GGUF and its `mmproj` file) also live under `models/` with the same manifest fields. Never substitute a model, quantisation or path silently (AGENTS.md section 6).

**Where the files of a model come from (decision 122, S2 models; code `src/curation/gpu_pass/modelstore.py`, `fetch.py`).** Per model, in this order:

1. `models.<id>.path` given: that folder is used as is. It must be inside the project root (resolved after links); a missing or wrong file there is refused with the full list of what is wrong, and nothing is downloaded into or over it.
2. No `path`: the default folder `<paths.models_dir>/<id>/`; the registry's `files[].path` are relative to the folder. All files present with the pinned size: used (the SHA-256 is checked by the process that loads the file).
3. Files missing in the default folder: downloaded from the pinned source into that folder when `model_store.download.enabled` is true. A present file with a wrong size is never overwritten (refused; delete it to fetch again).

A registry entry lists the files an adapter loads. The PP-OCRv6 text detectors (T-008b, `models/ppocrv6-{tiny,small,medium}-det/`, repositories `PaddlePaddle/PP-OCRv6_*_det_onnx`, Apache-2.0) list only `inference.onnx`: the numbers of the shipped `inference.yml` (post-processing thresholds, mean, std, BGR order) are copied into the entry's `postprocess` and `input` blocks and hashed through the entry, the file itself is not read at run time.

Downloads come only from the pinned source: Hugging Face (`source: huggingface`, `repository` `owner/name`, `revision` a 40-hex commit hash, files by name under `model_store.download.hub_endpoint`) or one pinned URL (`source: url`, one file, `revision: sha256:<digest>`; the SSCD file). Every file is verified by size and SHA-256 **read back from the disk** (the part file, through one open handle) before it gets its final name, the part is renamed atomically, and the installed file is verified again; a mismatch removes the installed file only while it is still the file that was installed. So a killed download leaves no file that looks complete, and a part that was appended to or replaced while the download ran is never installed. The adapter and the worker check size and SHA-256 again at load; a process verifies an unchanged file (same size, modification time, inode and device) once. Nothing is substituted. The Mistral candidate runs only its reviewed, pinned local remote code with hub offline (N231). The total of the missing files must not exceed `model_store.download.max_total_gb` (checked before the first byte). With `enabled: false` (an offline server, R-038) a missing model fails at once with the list of files to upload and their size, SHA-256 and source. The Hugging Face token, when the repository needs one, is read by project code only from the key file `model_store.download.token_key_file` under `.secrets/`; it goes to the first request's origin only, never to the CDN a redirect names, and **only over https or to a loopback host**: a `token_key_file` with a plain-http, non-loopback `hub_endpoint` is refused at validation. **A redirect to another host is followed** (the pinned file URL of a Hugging Face model really does redirect to a CDN) with the token dropped, and the bytes are accepted only by size and SHA-256; there is no host allow-list (decision 133). Library caches stay under `<paths.cache_dir>/gpu_pass/` (inside the project, never the user home). Several processes (or machines sharing the folder) may start at once: each file has a claim file (`<file>.claim`, created with `O_EXCL`, holding the owner's token) for who fetches it and a part file (`<file>.part-<token>`). The owner refreshes both from a **heartbeat thread** every `claim.stale_s / 4` for the whole download (connect, reads, backoff, hashing), so a slow live transfer is never mistaken for a dead one. A waiter takes over a claim that nobody has refreshed for `claim.stale_s` by renaming it to a unique name and judging the renamed file (a fresh or foreign claim is put back), and resumes with a `Range` request only the part that the taken-over claim names; other old parts are removed after an install. The claim only avoids duplicate work; correctness rests on the disk-verified install above. Profile relation (validated): `claim.wait_timeout_s > claim.stale_s + claim.poll_s`, otherwise a dead owner's claim could not be taken over before a waiter gave up. There is deliberately no relation to `timeouts.*` or `retries.*`: the heartbeat is a thread, so the gap between beats does not depend on any network wait. Protocol facts and what was and was not verified: [N133](note/N133-hub-file-download-protocol.md).

## Data volume (decision 56)

Working data lives under `data_root`, by default `data/` inside the repository (Git-ignored); the profile may point it to an absolute path, a mounted PVC path or an object-store URI, validated for containment like any configured path; input roots are read only; backends, scratch, commit and views: [storage-backends](storage-backends.md).

```text
<input roots>                originals, read only, any layout (R-011)
data_root/
  thumbs/shard-00000.tar     thumbnails, WebDataset
  embeddings/{model}@{rev}/shard-*.arrow    fp16 vectors plus index table (Arrow)
  index/                     approximate kNN indexes (rebuildable)
  tables/                    Parquet, partitioned by shard (see contracts/README.md)
  registry/                  models, configs, runs, stage state (resume)
  exports/                   manifest.parquet per source, report
```

Embedding sizes per million images in fp16: 1152-d about 2.3 GB; 2048-d about 4.1 GB; 4096-d about 8.2 GB; SSCD 512-d about 1 GB [computed]. Thumbnails about 60 to 120 GB per million at 640 px [P, experiment A15].

Why Parquet and Arrow (R-030) with DuckDB: columnar, append-only, partitioned, queryable without a server. Lance ([N047](note/N047-lance.md)) is a Phase 3 option only if interactive vector search is needed.
