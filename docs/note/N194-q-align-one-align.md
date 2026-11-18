# N194 Q-Align / OneAlign aesthetic scorer (reference only)

- **Source:** https://github.com/Q-Future/Q-Align ; https://arxiv.org/html/2312.17090 ; https://huggingface.co/api/models/q-future/one-align
- **Class:** documented
- **Verified by:** scout 2026-11-18
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC leak reference; not a candidate in the user's list

## Facts

- `q-future/one-align`, commit `dcc603b95aa0ebd82afa696d4a1e20d11fc80ddb`, MIT, mPLUG-Owl2 (LLaMA2) custom code, two `pytorch_model-*.bin` shards, repository total 32,819,149,410 B. [documented, HF API]
- Training: IQA sets, AVA (IAA) and LSVQ (VQA); official AVA split (236K train, 19K test). TAD66K and PARA are not mentioned in the paper. The scout's claim that it trained on TAD66K is wrong. [documented]
- AVA-test SRCC/PLCC: Q-Align 0.822/0.817; OneAlign 0.823/0.819; the "Aesthetic Predictor" row 0.721/0.723; NIMA 0.612/0.636. [documented]
- Input resolution is not stated; 64 visual tokens per image after the abstractor. [documented]
