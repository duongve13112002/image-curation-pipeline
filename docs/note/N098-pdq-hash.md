# N098 PDQ perceptual hash: size, match distance, quality

- **Source:** Meta ThreatExchange PDQ README and hashing.pdf, as quoted by https://pkg.go.dev/github.com/haileyok/gopdq and https://pkg.go.dev/github.com/MatthewSH/pdq ; https://arxiv.org/abs/1912.07745
- **Class:** assumption (search summaries and third-party libraries quoting Meta; Meta's own files not opened)
- **Checked:** 2026-11-10
- **Used in:** docs/stages/S5-soft-flags.md (known-content step, currently without a list), tasks/STATUS.md P18

## What this project relies on

- PDQ is a 256-bit perceptual hash; similarity is the Hamming distance (0 = identical content).
- Meta's README suggests a match at a distance of 31 or less; its hashing paper says 30, 20 or less gave good results and the cut-off is the system designer's choice.
- Each hash has a quality score 0 to 100; hashes with quality 49 or less are recommended to be discarded.
- A perceptual hash only finds copies of images already on a list; it classifies nothing by itself.

## Caveats

Re-read Meta's `pdq` README before using any of these numbers in a profile.
