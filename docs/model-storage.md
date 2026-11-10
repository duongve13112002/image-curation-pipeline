# Model and data storage

## Models

Weights live under `models/` in the project root (Git-ignored), uploaded in advance because runs need no internet (R-038). Each model has a manifest entry verified at load time: repository, revision, filenames, sizes, SHA-256, platform, licence. GGUF models and their projector file (for example the dev profile's 2-bit GGUF and its `mmproj` file) also live under `models/` with the same manifest fields. Never substitute a model, quantisation or path silently (AGENTS.md section 6).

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
