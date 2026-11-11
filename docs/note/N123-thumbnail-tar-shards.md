# N123 Thumbnail shards: plain ustar tar, member offsets, ranged read-back

- **Source:** Python 3.12.10 `tarfile` as installed (experiment `.tmp/T-006/exp3.py`); the project test `tests/stages/test_pass.py` (read-back) and `tests/stages/test_features.py` (determinism). WebDataset naming background: [N045](N045-webdataset.md).
- **Class:** experiment (this Python, Windows); no `tarfile` documentation is quoted. Linux `not_run` locally.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/thumbs.py, src/curation/decode/shard.py (`read_thumbnail`), contracts/README.md (`thumb_shard`, `thumb_offset`)

## Observed and chosen

- A member is `<sha256 hex>.jpg` in a ustar archive with fixed header fields (mtime 0, no owner names), so the same bytes give the same archive.
- `buf.tell()` taken before `addfile` is the byte offset of the member's 512-byte header. Reading header plus data from that offset returned the member in the experiment (10240-byte archive), so a reader needs one ranged read and no scan.
- `features.thumb_shard` is `<shard id>/<tar file name>`; `thumb_offset` is that offset. The shard's committed state file lists the tar with its size and checksum, so a reader checks the file before trusting the offset.
- A tar is cut to a new file once the next member would pass `storage.write.shard_target_mb`; a single larger member still gets a file of its own.
- `optimize` off and `progressive` off are fixed in `JPEG_PARAMS` (`artifact-bound`: they change only how the same quantised coefficients are entropy coded; `test_optimize_and_progressive_change_the_bytes_not_the_pixels`). The resize filter and the chroma subsampling are the profile keys `paths.thumb_resample` and `paths.thumb_jpeg_subsampling`; both are in the stage hash and recorded in the shard's `decode_meta.json` (experiment A8 tunes them).
