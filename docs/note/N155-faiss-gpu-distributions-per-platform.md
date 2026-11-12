# N155 Which faiss GPU builds exist per platform, and what installs into the project `.venv`

- **Source:** PyPI JSON API and simple index (`https://pypi.org/pypi/<name>/json`, `https://pypi.org/simple/faiss-gpu/`), read raw on 2026-11-12; upstream `INSTALL.md` (`https://raw.githubusercontent.com/facebookresearch/faiss/main/INSTALL.md`, describing 1.16.0); wheel file lists read with HTTP range requests on the zip central directory (nothing downloaded in full, nothing installed); `pip install --dry-run` in the project `.venv`
- **Class:** documented (package index, upstream docs), source-verified (wheel file lists), experiment (dry-runs), assumption (the last two rows)
- **Verified by:** the T-011b implementer, in this session; the publisher identity of PyPI `faiss-gpu` is inferred from its metadata (project URLs and author name Meta, uploaded within an hour of `faiss-cpu` 1.16.0), not proven
- **Checked:** 2026-11-12
- **Used in:** `requirements-base.txt`, `requirements-cpu.txt`, `requirements-gpu.txt`, `docs/dependencies-and-environments.md` (run guide), `configs/curation*.example.yaml`

## Rows

| # | Statement | Class |
| --- | --- | --- |
| 1 | `faiss-gpu` 1.16.0 (uploaded 2026-11-10): exactly one file, `cp310-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64`, 137 045 835 bytes, classifier `Environment :: GPU :: NVIDIA CUDA :: 12`, `Operating System :: POSIX :: Linux`, `Requires-Python >=3.10`; requires `numpy>=1.25`, `packaging`, `nvidia-cuda-runtime-cu12<13,>=12.6`, `nvidia-cublas-cu12<13,>=12.6`, `nvidia-curand-cu12<11,>=10.3.7`; MIT; no earlier release has a Windows or macOS wheel (the 1.7.x releases are cp36-cp310 Linux only) | documented |
| 2 | Third party `faiss-gpu-cu12` and `faiss-gpu-cu11` (project Di-Is/faiss-gpu-wheels, MIT, latest 1.14.1.post1, 2026-03-07): cp310 to cp313 `manylinux_2_17_x86_64` wheels only, `numpy<3,>=2`. Not chosen: older than 1.16.0 (the `faiss-cpu` pin) and a different publisher | documented |
| 3 | `faiss-gpu-cu13`: HTTP 404 on both the JSON API and the simple index (no such project). `faiss` (plain): latest 1.5.3, a stale source distribution | documented |
| 4 | **No faiss GPU distribution has a `win_amd64` wheel.** `pip install --dry-run --no-deps --only-binary=:all: --platform win_amd64 --python-version 3.12 faiss-gpu==1.16.0` and the same for `faiss-gpu-cu12`: "No matching distribution found". The same command with `--platform manylinux_2_28_x86_64` for `faiss-gpu==1.16.0`: "Would install faiss-gpu-1.16.0". For comparison `faiss-cpu` 1.16.0 has `cp312-cp312-win_amd64` (and `win_arm64`) | experiment |
| 5 | Upstream `INSTALL.md` (1.16.0): the GPU build is a conda package, "available on Linux (x86-64 only) for CUDA 11.4 and 12.1"; `faiss-gpu-cuvs` (conda, CUDA 13.2) is Linux x86-64 only; the CPU package is available on Windows x86-64. No Windows GPU build is published by upstream | documented |
| 6 | `faiss-cpu` and `faiss-gpu` cannot share an environment: the `faiss-cpu` 1.16.0 Linux wheel and the `faiss-gpu` 1.16.0 wheel both contain `faiss/__init__.py`, `faiss/loader.py`, `faiss/swigfaiss.py`, `faiss/_swigfaiss.abi3.so` and `faiss/libfaiss.so` (file lists read from the zip central directories); each is a different distribution, so pip lets the last install overwrite the other's files. The two profiles therefore never list both for one platform | source-verified |
| 7 | Resolver check (Linux, Python 3.12, not an install): `pip install --dry-run --only-binary=:all:` with `--platform` set to the manylinux tags 2_28 down to 1 and `linux_x86_64`, `--target` and `--report` under `.tmp/`, for `torch==2.14.0+cu130`, `torchvision==0.29.0+cu130` (index `download.pytorch.org/whl/cu130`), `numpy==2.4.6`, `packaging==26.3`, `faiss-gpu==1.16.0`: **resolves with no version conflict**; numpy stays 2.4.6; faiss-gpu brings `nvidia-cuda-runtime-cu12` 12.9.79, `nvidia-cublas-cu12` 12.9.3.13 (which brings `nvidia-cuda-nvrtc-cu12` 12.9.86) and `nvidia-curand-cu12` 10.3.10.19. **Limit:** pip evaluates environment markers on the host (here Windows), so torch's Linux-only requirements (`cuda-toolkit[...]==13.0.3`, `nvidia-cudnn-cu13`, `nvidia-nccl-cu13` and others, visible in the torch metadata of the report) were listed, not resolved. The Linux closure is therefore not proven; only the absence of a version clash between the named packages is | experiment |
| 8 | **OPEN RISK, `not_run`:** `faiss-gpu` is a CUDA 12 build; torch 2.14.0+cu130 on Linux pulls CUDA 13.0 runtime wheels (`cuda-toolkit==13.0.3`, decision 123). Both sets would sit in one `.venv` under different package names. That the two runtimes load in one process, that the driver on the server accepts both, and that the wheel carries kernels for the server's GPU architecture (the index page does not say which compute capabilities it was built for; the dev GPU, Blackwell 12.0, needs CUDA 12.8 or newer for its own kernels) are all unverified: a Linux GPU run is the only check (run guide in `docs/dependencies-and-environments.md`) | assumption |
| 9 | The Windows dev machine therefore keeps `faiss-cpu` and `dedup.candidate_search.compute: cpu`; the faiss GPU smoke there is `not_run`. Building faiss from source, WSL or conda would be an install outside the project `.venv` (AGENTS.md section 4) and was not attempted | experiment (rows 4 and 5) |

## Commands (re-runnable, read-only)

```text
python -m pip install --dry-run --no-deps --no-cache-dir --only-binary=:all: --platform win_amd64 --python-version 3.12 --target <dir under .tmp/> faiss-gpu==1.16.0
python -m pip install --dry-run --no-deps --no-cache-dir --only-binary=:all: --platform manylinux_2_28_x86_64 --python-version 3.12 --target <dir under .tmp/> faiss-gpu==1.16.0
```

The first must fail with "No matching distribution found" and the second must print "Would install faiss-gpu-1.16.0". They check that the wheel still exists without a GPU, so they can run on any CI runner (proposed in the T-011b report; the PM edits the workflow).

## Not verified

- Anything that needs a GPU: row 8, the real behaviour of the index move (N156), the VRAM estimate against a measured index.
- The publisher of `faiss-gpu` on PyPI beyond its metadata.
