# Agent peer rules (shared by agents on one machine)

The official peer rules (decision 60); the session-start hook `standing_rules.py` injects this file whole (standing rule S07, [ORCHESTRATION](../ORCHESTRATION.md) section 13):

- Peer PMs (decision 404): three PM sessions share this machine (this project's PM, "Project setup và kế hoạch task đầu" and "Diffusion model postprocessing pipeline"); before using a shared resource (GPU, a heavy test run, a full suite, a large download), message both other PMs.
- GPU peers: other agent sessions share this machine's GPU. Check `nvidia-smi` first, post a start message and a free message, never kill another session's job.
- A busy GPU means wait and recheck every 30 minutes; never fall back to CPU for model work.
- Stop only processes you started, by recorded PID.
- Shared RAM and CPU (decision 324, after the desktop app hung and crashed on 2026-11-18): each session runs at most 3 agents at once, Claude, Codex and Antigravity/Gemini jobs counted together, and at most one pytest command per project at a time (`-n 2` at most, mypy one platform after the other); a full suite only after asking the other PMs; one fixed `--basetemp`, deleted after each run (decision 403). Before starting a worker, a test run, a download or a GPU job, check free physical RAM (at least 8 GiB) and free commit memory (Windows `FreeVirtualMemory`, the limit that crashed the desktop app; at least 8 GiB); otherwise start nothing new and recheck later. Running work keeps running; no project has priority beyond first-come on the GPU unless the user says so. Announce heavy jobs (full suites, large downloads, model servers) with a start and a done message, like GPU jobs, and stop every server or worker as soon as its job ends.
- When your session's work is done and it no longer needs GPU, RAM or CPU, tell every peer session "done, no longer using resources" (decision 310).
