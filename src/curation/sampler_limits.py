"""The range of `gpu_pass.profiling.sample_s` (T-030), shared by the profile model, the S2 settings and the sampler.

Kept free of imports so the profile model can read it without loading the storage layer."""

MS_PER_S = 1000  # protocol-bound
# protocol-bound: the largest `nvidia-smi -lms` value, a C `int` of milliseconds (assumption: nvidia-smi parses the loop
# interval as an `int`; its help gives no range). A larger `sample_s` is refused at load and by the S2 settings.
SAMPLE_MS_MAX = 2**31 - 1
SAMPLE_S_MAX = SAMPLE_MS_MAX / MS_PER_S
