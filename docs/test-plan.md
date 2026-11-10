# CPU and GPU test plan

Plan only; no tests exist yet. Categories are reported separately and a double is never reported as live evidence (AGENTS.md section 7).

| Category | What | Where |
| --- | --- | --- |
| Unit and contract | S0 decode policies on synthetic files (truncated, bomb-sized header, CMYK, animated, wrong extension); S1 features on tiny fixtures; profile loader refusals (`fit_from_gt`, missing field, unknown key); policy S8 outcome table; clustering with synthetic edges including a chaining case | CPU, default suite |
| Property tests | Hypothesis on the S8 outcome invariant (an image is never `reject` on one signal), union-find with a size cap, and path containment | CPU |
| Configuration | Every profile value has a non-default override test and a refusal test | CPU |
| VLM request mapping | Per engine: profile fragment to request body; refusal of an unsupported non-neutral field; missing field refused; fake-server probe (labelled double) | CPU |
| Storage | Capability probe, scratch eviction, manifest-last commit (a crash before the manifest leaves no visible result), views refused when a backend cannot do them; probes for Range GET, multipart copy, listing pagination and read-after-write; one-writer-per-file check on scratch; local POSIX in the default suite, a labelled fake object store as a double, and a live object-store or PVC run reported separately | CPU; live on the target backend |
| Replay | S6 to S8 on stored score tables with a frozen profile; decisions must be reproducible from `config_hash` | CPU |
| Dev-GPU smoke | The S7 client against a local `llama-server` with the 2-bit GGUF: capability probe, one valid answer letter, refusal when logprobs are missing; S2 with SigLIP 2 on a small sample. Plumbing only, never quality or timing | the dev machine ([dev-machine](dev-machine.md)) |
| GPU smoke | One real embedding pass on a few hundred images, one request to the configured VLM backend returning one valid answer (letter token or structured answer), a multi-GPU dispatch test; fail or skip transparently when no GPU | a GPU machine from the profile, only when the user authorizes; VRAM checked before and after |
| Measurement | Decode ms per image and core count; images per second per model; VLM requests per second; middle-band share on a pilot | server, reported as measurements |
| Quality | Ground-truth metrics, audit samples, bake-offs (see [G-ground-truth.md](../docs/stages/G-ground-truth.md)) | server plus agent review |

Fixtures: tiny synthetic images generated in tests; no real dataset images and no model weights in Git.
