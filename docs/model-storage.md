# Model and data storage

## Models

Weights live under `models/` in the project root (Git-ignored). Each model has a registry entry (`models.<id>`) verified at load time: repository, revision, file names, sizes, SHA-256, platform, licence. GGUF models and their projector file (for example the dev profile's 2-bit GGUF and its `mmproj` file) also live under `models/` with the same manifest fields. Never substitute a model, quantisation or path silently (AGENTS.md section 6).

**Where the files of a model come from (decision 122, S2 models; code `src/curation/gpu_pass/modelstore.py`, `fetch.py`).** Per model, in this order:

1. `models.<id>.path` given: that folder is used as is. It must be inside the project root (resolved after links); a missing or wrong file there is refused with the full list of what is wrong, and nothing is downloaded into or over it.
2. No `path`: the default folder `<paths.models_dir>/<id>/`; the registry's `files[].path` are relative to the folder. All files present with the pinned size: used (the SHA-256 is checked by the process that loads the file).
3. Files missing in the default folder: downloaded from the pinned source into that folder when `model_store.download.enabled` is true. A present file with a wrong size is never overwritten (refused; delete it to fetch again).

Downloads come only from the pinned source: Hugging Face (`source: huggingface`, `repository` `owner/name`, `revision` a 40-hex commit hash, files by name under `model_store.download.hub_endpoint`) or one pinned URL (`source: url`, one file, `revision: sha256:<digest>`; the SSCD file). Every file is verified by size and SHA-256 before it gets its final name (the part file is renamed atomically), so a killed download leaves no file that looks complete. Nothing is substituted and no remote code is run. The total of the missing files must not exceed `model_store.download.max_total_gb` (checked before the first byte). With `enabled: false` (an offline server, R-038) a missing model fails at once with the list of files to upload and their size, SHA-256 and source. The Hugging Face token, when the repository needs one, is read by project code only from the key file `model_store.download.token_key_file` under `.secrets/`; it goes to the hub only, never to the CDN a redirect names. Library caches stay under `<paths.cache_dir>/gpu_pass/` (inside the project, never the user home). Several processes (or machines sharing the folder) may start at once: each file has a claim file for who fetches it and a part file that a dead owner leaves behind and another process resumes with a `Range` request; the claim only avoids duplicate work, correctness rests on the verified atomic rename. Protocol facts and what was and was not verified: [N133](note/N133-hub-file-download-protocol.md).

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
