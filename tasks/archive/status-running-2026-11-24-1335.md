# STATUS "Running and deadlines" block of 24/11 13:35 and "Deadlines" of 24/11 08:30 (superseded 24/11 21:15)

The two lines were replaced in `tasks/STATUS.md`. This summary keeps their facts; the verbatim text is in Git history (`git show 5d3a672d:tasks/STATUS.md`, lines 280-281).

- T-VLMGATE fix round 2 (`vlmgate2`). Since merged `7f8b3342`.
- T-HANG second review (`hangcdx`). Since merged `41635074`.
- T-032 was blocked on the 1.7 s map timeout. Its correctness is now done (`91ebcffe`); not merged (decision 473).
- T-002b A6:
  - Build attempt 2: exit 0, 14.8 s, 0.36 GB, scenario `sc-ecfe7ff9aab100fb`, 936 images in 45 folders.
  - GPU smoke `score` failed exit 3 after 142.3 s at S2 (`worker exit not confirmed at the teardown cutoff`, teardown 0.3 s). VRAM peak 2,976 MiB, back to 0 MiB.
  - Earlier CPU build: refused after 410 of 1,417 files, because the whole-map 1.7 s bound applied to the full map.
  - Now unblocked by decisions 468 and 472 (map stopgap 60 s, teardown 10 s, smoke only).
- T-NDREFIT merged `682e54c`. The `dedup.near_dup` fit stayed unconfirmed: test precision 91/93 = 0.9785 < 0.99 (`runs/ndrefit/evidence/ndrefit-cal-dedup/fit_evidence.md`).
- Old deadlines: T-023 and T-NDREFIT 25-26/11; T-010 tree smoke 26/11 22:00; T-032 27/11; A6 run 27/11 12:00; batch suite and CI 28/11 12:00; run guide 28/11 18:00.
