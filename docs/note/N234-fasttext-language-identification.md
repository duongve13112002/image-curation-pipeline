# N234: fastText language identification model

The [fastText language identification page](https://fasttext.cc/docs/en/language-identification.html) states that its models recognize 176 languages and are distributed under the Creative Commons Attribution-Share-Alike License 3.0. It lists `lid.176.bin` at 126 MB and `lid.176.ftz` at 917 kB, trained using Wikipedia, Tatoeba and SETimes. The PM fetched the page on 2026-12-06 and recorded its quotations in `.tmp/lid176-source.md` (documented; the page was not independently re-fetched in this task).

The selected [binary](https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.bin) was measured locally at 131266198 bytes, SHA-256 `7e69ec5451bc261cc7844e49e4792a85d7f09c06789ec800fc4a44aec362764e` (experiment). No accuracy comparison between the binary and compressed variants was measured here.

The installed `fasttext-wheel` 0.9.2 `fasttext/FastText.py` describes single-line prediction, `k` and threshold filtering; it appends a newline, calls `f.predict`, unpacks `(probability, label)` pairs and then converts probabilities with `np.array(..., copy=False)` (source-verified). The package's own licence metadata is distinct from the model licence.

On the A5 pinned key, the installed low-level predictor returned three values above 1 among 47 distinct keywords; the maximum was 1.000068187713623 (CPU experiment, 2026-12-06). The evaluation preserves the raw values and labels this limitation; the cause has not been verified.

The source cites Joulin et al., [Bag of Tricks for Efficient Text Classification](https://arxiv.org/abs/1607.01759), and [FastText.zip](https://arxiv.org/abs/1612.03651).
