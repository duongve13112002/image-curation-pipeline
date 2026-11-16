# Decisions Index

Provenance of rules in `AGENTS.md`, [PM_POLICY.md](../.agents/policy/PM_POLICY.md) and the task files. One row per user decision; a rule in AGENTS.md that carries "(decision N)" with N below 100 comes from this table, while larger numbers in the archived seed text named decisions of the sibling project (live files no longer cite them). A valid `applied:` marker names repository files (`decisions_applied.py check`); `applied: pending` means decided, not yet applied. PM proposals are not decisions: see [STATUS.md](STATUS.md). Rows 1-22 (2026-11-09 setup) live only in the [archive](archive/DECISIONS_INDEX-2026-11-15.md); rows 23-100 are condensed in the [2026-11-16 archive](archive/DECISIONS_INDEX-2026-11-16.md) (full rows in the 2026-11-15 archive); rows 101-190 below are condensed (ending in "..."), full rows in the 2026-11-15 archive.

| ID | Date | Decision | Source | Applied |
| --- | --- | --- | --- | --- |
| 101 | 2026-11-11 | T-014 simulated crawl (reading of decision 86): ONE folder holding a ... | user answer "1. A" | applied: tasks/STATUS.md |
| 102 | 2026-11-11 | S0: a file that cannot be read, exceeds the decode time limit or ... | user answer "2. A" | applied: tasks/STATUS.md |
| 103 | 2026-11-11 | Thumbnails: the default is to composite a transparent image on a ... | user answer "3. Ok nha ... | applied: tasks/STATUS.md |
| 104 | 2026-11-11 | S0 resume: a committed shard that holds an `unprocessed` row for a ... | user answer "1 A" | applied: tasks/STATUS.md |
| 105 | 2026-11-11 | Decode pool: a worker that is not ready within a start limit is ... | user answer "2 A" | applied: tasks/STATUS.md |
| 106 | 2026-11-11 | Thumbnails: the resize filter and the JPEG chroma subsampling are ... | user answer "3 A" | applied: tasks/STATUS.md |
| 107 | 2026-11-11 | S0: each source gets a pass index listing its current shards, so ... | user answer "4 A" | applied: tasks/STATUS.md |
| 108 | 2026-11-11 | Storage input view: on Linux and in an object store every name the ... | user answer "5 A" | applied: tasks/STATUS.md |
| 109 | 2026-11-11 | Input names that are not valid UTF-8 are not read but are listed and ... | user answer "6 A" | applied: tasks/STATUS.md |
| 110 | 2026-11-11 | Object-store listings skip folder markers (zero-byte keys ending in ... | user answer "7 A" | applied: tasks/STATUS.md |
| 111 | 2026-11-11 | The storage layer's public delete refuses the layer's own folders ... | user answer "8 A (nói rõ cái ... | applied: tasks/STATUS.md |
| 112 | 2026-11-11 | The user does not work with AWS: no fetch of AWS documentation; the ... | user answer "9 tui ko work gì ... | applied: tasks/STATUS.md |
| 113 | 2026-11-11 | S0: an OpenCV refusal for size gives `too_large` like the Pillow ... | user answer "Tui thấy ok nha" ... | applied: tasks/STATUS.md |
| 114 | 2026-11-11 | S0: the pass index carries an open marker from before the first ... | same answer | applied: tasks/STATUS.md |
| 115 | 2026-11-11 | The decode pass keeps no stage-side retry; the storage layer's read ... | same answer | applied: tasks/STATUS.md |
| 116 | 2026-11-11 | `paths.thumb_resample` drives both the thumbnail and the working-size ... | same answer | applied: tasks/STATUS.md |
| 117 | 2026-11-11 | Only the index stage's own leftovers are swept; decode shards stay ... | same answer | applied: tasks/STATUS.md |
| 118 | 2026-11-11 | The public `open_writer` refuses the layer's own folders like the ... | same answer; the ... | applied: tasks/STATUS.md |
| 119 | 2026-11-11 | Speed up within the rules and the plan, spending as little usage as ... | user "tui muốn bạn speed up ... | applied: tasks/STATUS.md |
| 120 | 2026-11-11 | T-008: GPU packages pinned in `requirements-gpu.txt` and installed by ... | user answer "Ok nha" to the ... | applied: tasks/STATUS.md |
| 121 | 2026-11-11 | T-012a: the developer may read at most 8 public provider API ... | same answer | applied: tasks/STATUS.md |
| 122 | 2026-11-11 | Model location order: a model path given in the profile is used as ... | user message "các model ý sẽ ... | applied: tasks/STATUS.md |
| 123 | 2026-11-11 | T-008: the GPU profile uses the CUDA 13.0 build (`torch ... | user answer "Theo bạn suggest ... | applied: tasks/STATUS.md |
| 124 | 2026-11-11 | T-008: TOPIQ-NR comes from `pyiqa 0.1.16` installed with `--no-deps` ... | same answer | applied: tasks/STATUS.md |
| 125 | 2026-11-11 | Decision 122 as read by the PM is confirmed: a model path given in ... | same answer | applied: tasks/STATUS.md |
| 126 | 2026-11-11 | T-012a: each VLM backend has a validated profile flag for retrying a ... | same answer | applied: tasks/STATUS.md |
| 127 | 2026-11-11 | T-012a: the thinking-off wire value is a backend profile value for ... | same answer | applied: tasks/STATUS.md |
| 129 | 2026-11-11 | The project is research: non-commercial licences (TOPIQ-NR: pyiqa ... | user message "dự án nghiên ... | applied: tasks/STATUS.md |
| 130 | 2026-11-11 | The IQA head (TOPIQ-NR) is switched on by default in the example ... | user message "Default là bật ... | applied: tasks/STATUS.md |
| 131 | 2026-11-11 | Pause: the PM supervisor is stopped and no new work is started until ... | user message "bạn tạm thời ... | applied: tasks/STATUS.md |
| 132 | 2026-11-11 | SSCD (`sscd-disc-mixup`) runs in `fp32` by default (half precision ... | user message "1, Ok nha đây ... | applied: models/README.md |
| 133 | 2026-11-11 | T-008 F5: a model download that the hub redirects to another host ... | user message "Tui nghĩ vẫn ... | applied: tasks/STATUS.md |
| 134 | 2026-11-12 | The pause of decision 131 ends: the quota has reset, the PM resumes ... | user message "reset rùi đó ... | applied: tasks/STATUS.md |
| 135 | 2026-11-12 | Implementation command for T-022 (`fit` mode), scoped as proposed ... | user message "1. Ok nha nha ... | applied: tasks/STATUS.md, tasks/active/T-022-fit-mode.md |
| 136 | 2026-11-12 | T-010: tags are constrained by directly labelled concept pairs only ... | user message "2. Ok nha" | applied: tasks/STATUS.md |
| 137 | 2026-11-12 | A mapping-CSV row matches a folder by its full path only, never by ... | user message "3. Ok" | applied: tasks/STATUS.md |
| 138 | 2026-11-12 | Every item marked "PM decisions pending user review" in ... | user message "4. Ok nha" | applied: tasks/STATUS.md |
| 139 | 2026-11-12 | T-022 may spend up to 800 of the 2000 Anthropic "haiku 5.5" requests ... | user message "1. Ok tui cho ... | applied: tasks/STATUS.md, tasks/active/T-022-fit-mode.md |
| 140 | 2026-11-12 | The agent labelling instructions in `docs/stages/G-ground-truth.md` ... | user message "2. Ok nha" | applied: tasks/STATUS.md |
| 141 | 2026-11-12 | Experiment A4 of T-020 (main embedding bake-off: SigLIP 2 So400m ... | user message "Với câu hỏi của ... | applied: tasks/STATUS.md |
| 142 | 2026-11-12 | The text-area signal of the text-heavy filter is optional and ... | user message "Theo tui có ... | applied: tasks/STATUS.md |
| 143 | 2026-11-12 | NudeNet is added as the second NSFW model of S2c (run only for medium ... | user message "Ok cứ thêm nha" | applied: tasks/STATUS.md |
| 144 | 2026-11-12 | The user wants a real demo run, not only tests: the PM runs the ... | user message "tui cần bạn ... | applied: tasks/STATUS.md, tasks/active/T-DEMO-1-s0-s4-demo-run.md |
| 145 | 2026-11-12 | Another agent session on this machine ("Diffusion model caption ... | user message "hiện tại máy có ... | applied: tasks/STATUS.md |
| 146 | 2026-11-12 | The GPU build of faiss must be supported and chosen through the ... | user message "Faiss bạn ... | applied: tasks/STATUS.md |
| 147 | 2026-11-12 | The demo overlay choices are confirmed: S4 `compute: cpu` on the dev ... | user message "Ok nha" ... | applied: tasks/STATUS.md |
| 148 | 2026-11-12 | Watermark in S5 has three levels, `watermark_slight` ... | user message "Với câu hỏi bạn ... | applied: tasks/STATUS.md |
| 149 | 2026-11-12 | Whenever the PM's GPU work ends (no job of ours left on the GPU), the ... | user message "nếu bạn ko dùng ... | applied: tasks/STATUS.md |
| 150 | 2026-11-12 | The default `export.tag_separator` becomes `;` (amends decision 44 ... | user answer "Đổi mặc định ... | applied: tasks/STATUS.md |
| 152 | 2026-11-12 | Supersedes decision 150 (the gold scan found `;` in 8 inputs) and ... | user answer "Cột tags dạng ... | applied: tasks/STATUS.md |
| 153 | 2026-11-12 | Removing unused files under `.tmp/` is a required step, not optional ... | user messages "khi nào cái ... | applied: .agents/policy/USER_STANDING_RULES.md |
| 154 | 2026-11-12 | T-010 may take up to five counted fix rounds (instead of three ... | user answer "Cho hẳn 5 lượt ... | applied: tasks/STATUS.md |
| 179 | 2026-11-13 | Unblock `route` by experiment first (A: more gold-derived ... | user message "Tui nghĩ cái A ... | applied: tasks/STATUS.md |
| 180 | 2026-11-13 | T-022a benchmark pools: the user accepted the gated ... | user message "Tui dc accept ... | applied: tasks/STATUS.md |
| 181 | 2026-11-14 | Use the whole remaining Claude Code and Codex quota on this project ... | user message "tên hf đây nha: ... | applied: tasks/STATUS.md |
| 182 | 2026-11-14 | Keyword-visibility negatives for the router keyword head come from ... | user answer "Agent chấm ... | applied: tasks/STATUS.md |
| 183 | 2026-11-14 | `dedup.possible_dup_band` uses OR: a `possible` edge raises ... | user answer "HOẶC ... | applied: tasks/STATUS.md |
| 184 | 2026-11-14 | T-022d design confirmed: agent judging covers all 114 images / 318 ... | user answer "Đồng ý ... | applied: tasks/STATUS.md |
| 185 | 2026-11-14 | Implementation is shared between Codex and Claude, never one CLI for ... | user messages "Sao bạn ko cho ... | applied: .agents/policy/PM_POLICY.md |
| 186 | 2026-11-14 | Live T-022d run approved: agent judging of the 318 image-keyword ... | user message "Tui accept ... | applied: tasks/STATUS.md |
| 187 | 2026-11-14 | Dev-GPU VLM collection approved, also while the user is away: local ... | user answer "Cho phép ... | applied: tasks/STATUS.md |
| 191 | 2026-11-14 | Supersedes decision 183. `dedup.possible_dup_band` is selective ... | user answer "Tín hiệu kia ... | applied: tasks/STATUS.md |
| 192 | 2026-11-15 | Silver agent labels get the T-022d sealing for new runs ... | user answer "Seal once ... | applied: tasks/STATUS.md |
| 193 | 2026-11-15 | If the Codex judge fails the T-022d smoke, find and fix the root cause ... | user answer "Tui nghĩ bạn ... | applied: tasks/STATUS.md |
| 194 | 2026-11-15 | When both judges pass the T-022d one-sheet smoke, the PM continues ... | user answer "Yes, continue ... | applied: tasks/STATUS.md |
| 195 | 2026-11-15 | `write_report` replaces the fit record atomically ... | user answer "Agree ..." | applied: tasks/STATUS.md |
| 196 | 2026-11-15 | Keyword-judge prompt: no per-provider prompt; a shared v1 prompt is tried ... | user answer "Thử nghiệm ... | applied: tasks/STATUS.md |
| 197 | 2026-11-15 | Keyword visibility meaning: `visible` when the image matches its appearance ... | user answer "visible nếu ... | applied: tasks/STATUS.md |
| 198 | 2026-11-15 | The 14 lost calibration scenarios are rebuilt into `data/t022b-cal` and re-scored ... | user answer "Ok nha" | applied: tasks/STATUS.md |
| 199 | 2026-11-15 | PM pushes main as usual after the pre-push lint ... | user answer "Push bình thường ..." | applied: tasks/STATUS.md |
| 200 | 2026-11-15 | The lost silver run is run again now, sealed by T-SILSEAL from the start ... | user answer "Chạy lại ngay" | applied: tasks/STATUS.md |
| 201 | 2026-11-15 | Push main now, then CI 52 ... | user answer "Push và chạy CI ..." | applied: tasks/STATUS.md |
| 202 | 2026-11-15 | `router.present` keeps 0.99; label-noise check first; else 0.985 ... | user answer "Tui thấy option A ok ..." | applied: tasks/STATUS.md |
| 203 | 2026-11-15 | T-AIMETA approved as merged ... | user answer "Duyệt như hiện tại ..." | applied: tasks/STATUS.md |
| 204 | 2026-11-15 | Implementation command for T-NOISE (code, then run) ... | user answer "BẮT ĐẦU IMPLEMENTATION T-NOISE ..." | applied: tasks/STATUS.md |
| 205 | 2026-11-15 | A construction negative flips only if both judges say `visible` for every keyword ... | user answer "Mọi keyword, cả 2 judge ..." | applied: tasks/STATUS.md |
| 206 | 2026-11-15 | `test_split` decides the 0.99 check; folds reported only ... | user answer "Split hiện tại quyết ..." | applied: tasks/STATUS.md |
| 207 | 2026-11-15 | Work shared evenly Codex/Claude ... | user answer "OK, giao đều ..." | applied: .agents/policy/PM_POLICY.md |
| 208 | 2026-11-15 | User away: do every unblocked task; stop only when none is left ... | user message "... thực sự hết task mới dừng" | applied: tasks/STATUS.md |
| 209 | 2026-11-15 | `router.candidate` < 0.98 on test_split: confirmed if pooled folds reach 0.98 ... | user answer "Nhận nếu fold đạt ..." | applied: tasks/STATUS.md |
| 210 | 2026-11-15 | `present` NEITHER: route runs, auto-accept off ... | user answer "Tắt auto-accept" | applied: tasks/STATUS.md |
| 211 | 2026-11-15 | Implementation command for T-020 to T-024 ... | user answer "BẮT ĐẦU T-020 đến T-024 ..." | applied: tasks/IMPLEMENTATION_PLAN.md |
| 212 | 2026-11-15 | Test early instead of assuming (end-to-end smokes, root causes) ... | user message "... cứ test nha" | applied: tasks/STATUS.md |
| 213 | 2026-11-15 | Crop copies as near-duplicates: a profile option, default off ... | user answer "Có config nha default là ko" | applied: tasks/STATUS.md |
| 214 | 2026-11-15 | S8 auto-rejects only when two independent signals agree ... | user answer "1 tín hiệu → review ..." | applied: tasks/STATUS.md |
| 215 | 2026-11-15 | T-NOISE sheets carry hidden controls: 30 + 30 ... | user answer "Duyệt 30 + 30 ..." | applied: tasks/STATUS.md |
| 216 | 2026-11-15 | S8 blur reject counts `len(filters.blur.signals)` signals ... | user answer "Giữ 2 ..." | applied: docs/implementation-notes.md |
| 217 | 2026-11-15 | Crop pairs merge only after the fit confirms precision on `test_split` ... | user answer "Gộp sau khi fit đạt ..." | applied: tasks/STATUS.md |
| 218 | 2026-11-15 | When the pipeline is complete and fully tested, deliver a final best config: a production server profile with fitted values, evidence and a run guide | user message "... final best config"; answer "Server production (Recommended)" | applied: pending |
| 219 | 2026-11-15 | PM decisions approved: no-judgment import refused; nsfw weight 2 ... | user multi-select answer | applied: tasks/STATUS.md |
| 220 | 2026-11-15 | One dev-GPU re-score of the 14 `data/t022b-cal` scenarios ... | user answer "Cho phép chạy ..." | applied: tasks/STATUS.md |
| 221 | 2026-11-15 | Synthetic positives AND a benchmark scout for the soft fits ... | user answer "Tổng hợp + scout benchmark ..." | applied: tasks/STATUS.md |
| 222 | 2026-11-15 | The PM downloads research datasets itself, NSFW included; reputable hosts only ... | user messages "đừng care về nguồn ...", "tải trang uy tín ..." | applied: tasks/STATUS.md |
| 223 | 2026-11-15 | With `router.present_auto_accept: false`, `router.present_p_min` may stay a `fit_from_*` sentinel and S6 then assigns no pair to `present` (code task); the unconfirmed 0.375 cut is not used | user answer "Để trống, không present (Recommended)" | applied: src/curation/router/settings.py, docs/stages/S6-router.md |
| 224 | 2026-11-15 | Soft-fit prevalence (blur, compression): fit at a sweep of assumed prevalences and report precision per level in the evidence; adopt no threshold until a measured crawl sample exists | user answer "Quét nhiều tỉ lệ (Recommended)" | applied: evidence/softsweep/summary.md |
| 225 | 2026-11-15 | Dev-GPU jobs authorized while the user is away: T-SOFTSWEEP S0-S2 and every dev-GPU job of plan rows 6-8 (crop-band fit, S7 collection with `llama-server`, T-014 pilot on a simulated crawl); one job at a time, VRAM check before and after, GPU peer notices; paid calls only within decisions 88 and 188 | user messages "Ok cho chạy GPU nha"; answer "Mọi job GPU dev trong plan (Recommended)" | applied: tasks/STATUS.md |
| 226 | 2026-11-15 | With a sentinel present or absent cut (decision 223), the S7 queue orders pairs by calibrated `p_own` descending (likeliest-present first); no constant midpoint | user answer "p_own giảm dần (Recommended)" | applied: src/curation/router/bands.py |
| 227 | 2026-11-15 | NSFW fit: the PM keeps scouting reputable NSFW datasets that document illegal-content filtering (decision 222 check stays); download and fit if one qualifies, else the fit stays `not_run`; superseded by 228 | user answer "Tìm tiếp bộ khác" | applied: tasks/STATUS.md |
| 228 | 2026-11-15 | Supersedes 227 and the 222 filtering check: public research sets are test data only, used as is with no licence, privacy or source gate (standing rule S39); the NSFW fit uses the downloaded UnsafeBench in full (both sources); reports still state R-009 (no hash screening) | user message "đừng có care về vấn đề privacy ... dataset trên hugginface" | applied: evidence/nsfwfit/summary.md |
| 229 | 2026-11-15 | CI window gets the GPU peer's gitleaks setup: v8.30.1 downloaded into Git-ignored `.tmp/tools/gitleaks/8.30.1/`, checked against the release checksums, pinned by version and SHA-256 (sentinel `pin_required` until pinned); `gitleaks git` over every remote ref before any visibility change; fail closed; no own pattern lists | user message "bạn làm gitleak giống y chang agent kia nha" | applied: tools/ci/gh_ci.py, tools/ci/ci_config.json |
| 230 | 2026-11-15 | Gitleaks findings that are reviewed false positives in unrewritable history are accepted through a tracked `.gitleaksignore` of exact fingerprints (commit:file:rule:line), one reason comment each, pinned by SHA-256 of the committed blob in the CI config; repository-root `.gitleaksignore`/`.gitleaks.toml`, the config env vars and inline allow comments stay refused; a real secret is revoked and reported, never accepted | user message "Tui thấy ok nha" on the PM proposal | applied: tools/ci/gitleaks/.gitleaksignore |
| 231 | 2026-11-15 | Final best config (decision 218): production machine values (GPU count and type, VRAM, CPU, RAM, data location) stay `deploy_required` placeholders in the deployment overlay, filled by the user at deployment; the production VLM is the user's own deployed OpenAI-compatible HTTP endpoint (the OpenAI Chat Completions style backend of AGENTS.md section 8), its URL also a placeholder | user message "Để placeholder nha với VLM tui sẽ gọi qua 1 cái http riêng đã deploy them compiable với openAI nha" | applied: pending |
| 232 | 2026-11-15 | `Qwen/Qwen3-VL-Embedding-8B` is added as an A4 embedding candidate: pinned image and text model entries (repository, revision, files, sizes, SHA-256) and a server run guide for the A4 comparison; it never runs on the dev machine (its 15.2 GiB of weights exceed the 8 GB dev GPU, N010), so no weight download, smoke or GPU job of it on the dev machine (hashes of the weight shards come from the hub's LFS metadata); the user runs it on the server | user message "Tui nghĩ nên thêm nha nhưng ko dc chạy trên máy dev nha" | applied: configs/curation.server.qwen8b.example.yaml, docs/run-guide.md |
| 233 | 2026-11-15 | The Anthropic API key file is `.secrets/claude.api-key` (the examples' `.secrets/anthropic.key` is not the user's file); profiles that bind `cloud_claude` on the dev machine point `api_key_file` there | user answer "Tui đặt tên là claude.api-key nha" | applied: configs/curation.dev.example.yaml |
| 234 | 2026-11-15 | Model families for the same-family guard (decision 190): `claude` = `claude-haiku-5-5`, `claude-sonnet-5-5`, alias `sonnet`; `codex` = `gpt-6.1-sol`; `qwen` = `Qwen3.5-4B`; labels are judged by agent CLIs, not by paid API calls (the paid API serves only the S7 verifier budget of decision 188) | user answer "Ok nha nhưng ko dùng api mà dùng agent chấm nha" | applied: configs/curation.dev.example.yaml |
| 235 | 2026-11-15 | Supersedes the PM's fail-closed proposal of T-FAM190: which models share a family is an admin setting (`ground_truth.silver.families`); a model id with no entry is its own family and the run continues with a warning that names the id, never a refusal | user answer "nếu cùng thì do admin setting chứ nhỉ" to the fail-closed question | applied: src/curation/profile/families.py |
| 238 | 2026-11-15 | The Gemini budget (5 answered requests, rejected ones not counted per decision 237) only tests that the `cloud_gemini` branch can call the provider end to end; the pipeline's VLM work runs on the local VLM and Haiku, and Gemini answers enter no comparison, calibration or fit | user message "Tui cho bạn call 5 lần gemini ko tính fail để test nhánh đấy có call dc gemini ko á chứ chủ yếu là dùng local vlm và haiku nha" | applied: tasks/STATUS.md |
| 239 | 2026-11-16 | `router.keyword_auto_accept: false` in every example profile: a keyword is kept only on a calibrated VLM yes, never by score alone (decision 210's intent) | user answer "Q1,Q2: Ok nha" | applied: configs/curation.example.yaml |
| 240 | 2026-11-16 | Both router heads are refitted after T-KWLEAK and T-REFITFIX with the merged code (`routerv1-fit-3`); only tool-written values are adopted | user answer "Q1,Q2: Ok nha" | applied: evidence/fit/routerv1-fit-3/fit_evidence.md |
| 241 | 2026-11-16 | The 6 byte-identical gold pairs across folders stay as they are (no relabel, no removal from `dataset/`) | user answer "Q4: ok" | applied: tasks/STATUS.md |
| 242 | 2026-11-16 | S8 retag evidence (`_strong`) gets its own fitted key `router.candidate_strong_p_min`, a precision cut fitted on the candidate population, instead of comparing a candidate's p to `router.present_p_min`; sentinel until fitted | user answer "Q6: A nha" | applied: pending |
| 243 | 2026-11-16 | The VLM calibration on ground truth runs on the Anthropic model of decision 88 (Haiku), within the 5000-request budget; the PM reports the expected paid request count before the run | user answer "Q8: bạn chạy trên haiku nha" | applied: pending |
| 244 | 2026-11-16 | `router.candidate_p_min` may be accepted at its measured test recall (424/433 = 0.9792 against 0.98) through configuration rather than more ground truth | user answer "Q7: Config này chỉnh dc đúng ko tui nghĩ đạt như vậy cũng ok rồi ý tăng groundtruth thì cũng dc hơi tốn time" | applied: pending |
| 245 | 2026-11-16 | Folder-health operating point for the dev profile: `concepts.health.min_coherence` 0.90 (on the composed-scenario curve it flags 34 of 111 mixed folders and no clean folder), a user-chosen operating point recorded as such, not a fitted value; refit when labelled real-crawl data exists | user answer "Q3: Ok nha" to the PM's 0.90 proposal | applied: pending |
| 246 | 2026-11-16 | Decision 244 is applied through a dedicated `router.candidate_recall_target` (0.975 in the dev profile), so `decision.recall_target` (0.98) stays for every other fit | user answer "Q7 Theo bạn suggest nha" | applied: pending |
| 247 | 2026-11-16 | For the `absent` auto-reject, R-001's two signals may share an input (the concept head takes `proto_cos` as a feature) when the joint loss of correct own pairs is bounded and confirmed on dev and test; the docs state this dependence explicitly | user answer "tui chọn A nha" to review finding F2 of T-ABSPOP | applied: docs/implementation-notes.md, docs/stages/S6-router.md |
| 251 | 2026-11-16 | Paid calls inside the user's existing budgets (Haiku 5000 answered requests, decision 243; Gemini 5, decision 88) need no further approval per run; the PM still states the expected count in chat and counts every call in the run record; anything beyond a budget still needs the user | user "cứ sử dụng trong ngân sách tui đưa là dc nha" | applied: pending |
| 250 | 2026-11-16 | Disk-write economy on the shared dev SSD (one 1 TB NVMe holds C and D; the user measured lifetime writes 4.6 TB before the agents and 13.51 TB now): no copy of a data, model or worktree tree when reading in place works; scratch copies (mutants, probes, refits) hold only the files the change needs; no repeated full rewrites of large files; bounded test runs; fewer concurrent agents so the page file does not swap; every agent PM sharing the machine follows the same rule | user "tự rút kinh nghiệm quản lý ổ đĩa storage kèm đọc ghi file ko dc vô tội vạ" | applied: .agents/policy/USER_STANDING_RULES.md |
| 249 | 2026-11-16 | One-off chat-store cleanup outside decision 91's per-worker purge: every Claude Code and Codex session of Enhance-Diffusion and caption-text-to-image, Antigravity conversations older than 2 days, and this project's Claude sessions older than 2 days except the running PM session (about 7.1 GB on drive C); the PM generates an exact-path script and the user runs it, because the guarded tools delete only recorded IDs | user selection of all four options after the PM listed sizes and that deletion is permanent; scope narrowed before the run to exclude live PM sessions and to the Enhance PM's own Codex thread list | applied: tasks/LESSONS_LEARNED.md |
| 248 | 2026-11-16 | A finished agent is stopped and retired at once (no idle warm workers kept beyond the task that needs them), because running agents raise RAM use and the Windows page file on drive C | user "agent xong thì dừng nha ... ổ C tăng là ram tăng xong pagefile nó tăng lên" | applied: .agents/policy/USER_STANDING_RULES.md |
| 237 | 2026-11-15 | Paid requests that the provider rejects (no answer returned, for example the 20 of `row8b-route-2`) do not count against the user's call budgets of decisions 88 and 188; the budget total counts answered requests. The ledger still counts every attempt as the per-run hard cap, so a run's `budget_calls` value is set to the ledger objects already present plus the requests that run may send | user message "việc fail do gọi model tui ko tính" | applied: tasks/STATUS.md |
| 236 | 2026-11-15 | The Google API key file is `.secrets/gemini.api-key` (with decision 233, the dev profiles point both cloud backends' `api_key_file` at the user's files) | user message "tên file gemini có tên là gemini.api-key nha" | applied: configs/curation.dev.example.yaml |
| 188 | 2026-11-14 | VLM collection split and paid budget: the local `llama-server` VLM ... | user message "Tui nghĩ nên ... | applied: tasks/STATUS.md |
| 189 | 2026-11-14 | The dev-machine S7 verifier for `route` is the Anthropic "haiku 5.5" ... | user answer "Haiku làm ... | applied: tasks/STATUS.md |
| 190 | 2026-11-14 | R-007 for the Claude-family verifier: the "haiku 5.5" calibration and ... | user answer "Gold + nhãn ... | applied: tasks/STATUS.md |
| 178 | 2026-11-13 | T-022b dev collection PM decisions confirmed: three new gold-derived ... | user answer "Xác nhận ... | applied: tasks/STATUS.md |
| 177 | 2026-11-13 | The 179 silver order disagreements (9 review sheets of run ... | user answer "Ngay bây giờ" to ... | applied: tasks/STATUS.md |
| 176 | 2026-11-13 | Full speed on every open task while the Claude weekly quota lasts (82 ... | user answer "Chạy hết tốc ... | applied: tasks/STATUS.md |
| 175 | 2026-11-13 | Positives for the blur, compression, watermark and NudeNet soft fits ... | user answer "Tìm benchmark ... | applied: tasks/STATUS.md |
| 174 | 2026-11-13 | The PM decision to run the score mode (S0 to S4) on the dev GPU for ... | user message "tui ok với ... | applied: tasks/STATUS.md |
| 173 | 2026-11-13 | At the Claude 5-hour usage limit the PM never stands still: it arms a ... | user message "tui khuyến ... | applied: .agents/policy/USER_STANDING_RULES.md, .agents/policy/PM_POLICY.md |
| 172 | 2026-11-13 | The PM decisions pending user review in tasks/STATUS.md are ... | user answer "Xác nhận tất cả ... | applied: tasks/STATUS.md |
| 171 | 2026-11-13 | T-013b's second review uses Claude Opus 5.5 instead of a second model ... | user answer "Dùng Opus thay ... | applied: tasks/STATUS.md |
| 170 | 2026-11-13 | T-013c may take up to five counted fix rounds (instead of three ... | user answer "Cho hẳn 2 vòng ... | applied: tasks/STATUS.md |
| 169 | 2026-11-13 | Review items marked `cross_family_check` get a second judge from ... | user answer "Own table, ... | applied: tasks/STATUS.md |
| 168 | 2026-11-13 | After their builds, two dev-GPU jobs may run, one at a time, with the ... | user answer "Allow both ... | applied: tasks/STATUS.md |
| 167 | 2026-11-13 | The PM decisions of the 2026-11-12 Step 0 approvals (T-013, T-013c ... | user answer "Confirm all ... | applied: tasks/STATUS.md |
| 166 | 2026-11-13 | Production `fit.precision_min`: 0.99 for `watermark_obvious` and ... | user answer "0.99 strong, ... | applied: tasks/STATUS.md |
| 165 | 2026-11-12 | After the A4-public report merges, the downloaded Caltech-256 archive ... | user answer "Xoá gốc, giữ ... | applied: tasks/STATUS.md |
| 164 | 2026-11-12 | S7 (VLM image preparation) uses the same pixel limit as decode ... | user answer "Dùng chung key ... | applied: tasks/STATUS.md |
| 163 | 2026-11-12 | A4 is also run on a downloaded public dataset labelled by concept ... | user answer "Có, chạy thêm ... | applied: tasks/STATUS.md |
| 162 | 2026-11-12 | Public datasets may be downloaded for experiments, at most 30 GB in ... | user answer "Tối đa 30 GB ... | applied: tasks/STATUS.md |
| 161 | 2026-11-12 | No assumptions where an experiment can decide: an open point that ... | user message "cấm assumption ... | applied: tasks/STATUS.md |
| 160 | 2026-11-12 | The PM decisions taken while the user was away are confirmed ... | user answer "Giữ hết ... | applied: tasks/STATUS.md |
| 159 | 2026-11-12 | Before A4 closes, the stored run-1 arms are tested thoroughly on CPU ... | user answers "Test thật kỹ ... | applied: tasks/STATUS.md |
| 158 | 2026-11-12 | No new labelled folders are added for A4: the rerun of decision 156 ... | user answer "Đóng A4, giữ ... | applied: tasks/STATUS.md |
| 157 | 2026-11-12 | S3 re-asks of `provider_rejected` pairs keep counting against ... | user answer "Giữ như hiện tại ... | applied: tasks/STATUS.md |
| 156 | 2026-11-12 | Experiment A4 is run again with more data, because the first run ... | user answer "Chạy lại A4 nha ... | applied: tasks/STATUS.md |
| 155 | 2026-11-12 | S3 concept verification asks `provider_rejected` pairs again on every ... | user answer "Hỏi lại khi chạy ... | applied: tasks/STATUS.md |
| 151 | 2026-11-12 | T-008c may run one NudeNet smoke shard on the dev GPU after A4, with ... | user answer "Cho chạy smoke ... | applied: tasks/STATUS.md |
| 128 | 2026-11-11 | One decode pass per source at a time (two overlapping passes can ... | same answer | applied: tasks/STATUS.md |
