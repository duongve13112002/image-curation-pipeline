"""The range of `gpu_pass.profiling.sample_s` (T-030), shared by the profile model, the S2 settings and the sampler.

Kept free of imports so the profile model can read it without loading the storage layer."""

MS_PER_S = 1000  # protocol-bound: `-lms` takes milliseconds
# safety-bound: this code's overflow guard for the seconds-to-milliseconds conversion of the `-lms` argument, the
# largest signed 32-bit integer. It is not a documented nvidia-smi range (none was found; nvidia-smi's own limit is
# unverified). A larger `sample_s` is refused at load and by the S2 settings, and `argv()` refuses it before any spawn.
SAMPLE_MS_MAX = 2**31 - 1
SAMPLE_S_MAX = SAMPLE_MS_MAX / MS_PER_S
