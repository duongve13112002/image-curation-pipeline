# Agent peer rules (shared by agents on one machine)

The official peer rules (decision 60); the session-start hook `standing_rules.py` injects this file whole (standing rule S07, [ORCHESTRATION](../ORCHESTRATION.md) section 13):

- GPU peers: other agent sessions share this machine's GPU. Check `nvidia-smi` first, post a start message and a free message, never kill another session's job.
- A busy GPU means wait and recheck every 30 minutes; never fall back to CPU for model work.
- Stop only processes you started, by recorded PID.
- Shared RAM and CPU (decision 324, after the desktop app hung and crashed on 2026-11-18): each session runs at most 3 busy agents and at most 1 heavy test run at a time (pytest `-n 2` at most, mypy one platform after the other). Before starting a worker, a test run, a download or a GPU job, check free commit memory (Windows `FreeVirtualMemory`, the limit that crashed the desktop app) and free physical RAM; if either is below 6 GB, start nothing new and recheck later. Announce heavy jobs (full suites, large downloads, model servers) with a start and a done message, like GPU jobs, and stop every server or worker as soon as its job ends.
- When your session's work is done and it no longer needs GPU, RAM or CPU, tell every peer session "done, no longer using resources" (decision 310).
