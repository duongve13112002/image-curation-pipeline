# N191 AVA aesthetic dataset: routes, sizes, hash, split

- **Source:** https://huggingface.co/datasets/Iceclear/AVA ; https://huggingface.co/datasets/TPagent/AVA ; https://dev.academictorrents.com/details/71631f83b11d3d79d8f84efe0a7e12f0ac001460 ; https://github.com/imfing/ava_downloader ; https://arxiv.org/html/2312.17090
- **Class:** documented (HF API, search results); split file names not read on a primary page
- **Verified by:** scout 2026-11-18
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC historical anchor

## Facts

- Original paper: Murray, Marchesotti, Perronnin, CVPR 2012. About 255K images from dpchallenge.com; label = per-image vote counts for scores 1 to 10. The scout's 166 raters per image is unverified. [documented via search summaries]
- HF mirrors (third party): `Iceclear/AVA` commit `d90e8d48b457b401b7e67a36e83b000625ed183d` and `TPagent/AVA` commit `7a0ceb2c705ada171b9c7778d6d60e4f4d85558a`. Each has one `AVA_dataset.zip` of 33,244,541,589 B (33.2 GB), SHA-256 `2c36fc64b353e878e08ef2656e25d801595334c5461efe6cd73d2709ce11fb29`; card licence apache-2.0 (a tag, not the photographers' rights). [documented, HF API]
- Other routes: Academic Torrents (92 files, including `AVA.txt` of about 12.49 MB and `style_image_lists/*.jpgl`); `imfing/ava_downloader` (64 7z parts, about 32 GB). [documented via search]
- Official split: about 236K train and 19K test (Q-Align text, citing Hou et al. 2023). Exact counts and list file names not verified. [documented]
- **Subset rule:** the 33.2 GB zip exceeds the 20 GB cap (decision 315) and offers no subset. The torrent allows per-file selection, but only with a torrent client the user must approve. Otherwise AVA is excluded.

## Caveats

The scout's "2.5 GB test subset" is an assumption.
