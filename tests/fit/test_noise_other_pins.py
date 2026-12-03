"""Evidence byte pins for synthetic technical, health and dedup fits."""

from cal_helpers import cal_settings, vlm_world
from report_pin import report_hash
from test_fit_cal_fits import ROLES
from test_fit_run import fit_settings, world
from test_fit_soft_run import fit_settings as soft_fit_settings
from test_fit_soft_run import soft_world, ss

from curation.fit.dedup import fit_dedup
from curation.fit.evidence import write_report
from curation.fit.health import fit_health
from curation.fit.soft import fit_blur, fit_compression, fit_nsfw_level_map, fit_nsfw_nudenet, fit_watermark
from curation.fit.technical import fit_technical
from curation.fit.vlm import fit_vlm


def test_default_other_fit_report_matches_prechange_bytes(project):
    data = world()
    settings = fit_settings()
    results = [
        *fit_technical(data.gold_images, settings, data.info),
        fit_health(data.folder_items, settings, data.info),
        *fit_dedup(data.dup, settings, data.info),
    ]
    written = write_report(
        project / "evidence",
        project / "bulk",
        results,
        run_id="pin-other",
        config_hash="hash",
        settings=settings,
        info=data.info,
        overlay="overlay",
        bulk="bulk",
    )
    # re-pinned by T-FFBUDGET (decision 298): the header names both false-flag budgets and the doubt rate, the health and
    # band `target` say `false_flag_budget`, the band reason names its key; every table and curve is byte-equal
    assert {p.name: report_hash(p) for p in written} == {
        "curve_concepts.health.parquet": "50fa0a4533f27edcb8339a15cc507051e1c8549a2b8014fbd980667953472f53",
        "curve_dedup.near_dup.parquet": "62e1ddc546efbb8ef83cc44921bc5585ebc1fcf0296765b8164d2eee0671cde9",
        "curve_technical.aspect.parquet": "ed935fe2fc2a8637b23aac0a8523bcc032bc99bf20d9d352079dba4161a016f7",
        "curve_technical.file_bytes.parquet": "369cf662e62a63fe8997dcfcd0f2eddf12b2e392ea77566610fc217976a57a8d",
        "curve_technical.min_side.parquet": "e1b8888944b9a2b8a076fec6b7e20c3fa699f39bbf4450a65a9b7e5a17f2226a",
        "dedup_unlabelled_pairs.parquet": "46ec8844093c388ffeb8b1c00c3ab223f510f957f29017175b2a2b5d3e7dbdfe",
        "fit_evidence.md": "8a6bc000967218524a871c1d6daf37ccf9e6a78da830d0699ccf699a764a397a",
        "fit_result.json": "e89b149bc0017c6adfea9df007c4d03ee4a1bb0ff7d50bba6af30655902771db",
    }


def test_soft_and_vlm_fit_report_match_prechange_bytes(project):
    inputs = soft_world()
    settings = ss()
    results = [
        fn(settings, inputs.soft, inputs.info)
        for fn in (fit_blur, fit_compression, fit_watermark, fit_nsfw_level_map, fit_nsfw_nudenet)
    ]
    results += fit_vlm(cal_settings(router=False), vlm_world(), ROLES, inputs.info)
    written = write_report(
        project / "evidence",
        project / "bulk",
        results,
        run_id="pin-soft",
        config_hash="hash",
        settings=soft_fit_settings(),
        info=inputs.info,
        overlay="overlay",
        bulk="bulk",
    )
    # re-pinned by T-VLMFIT2: only the calibration summary text (entries now stated against `ece_max`); every table and curve is
    # byte-identical.
    # re-pinned by T-VLMKINDS: the soft curves are unchanged; the VLM part is now per request kind (new candidate curves and the
    # `vlm_kind_balance` table, a calibration key with its request kind); T-VLMMAPTIE re-pinned the three files below that moved
    # re-pinned by T-FFBUDGET: only the `fit_evidence.md` header line (the budgets it names); every other file is byte-equal
    # re-pinned by T-KWFIX (decision 545): the isotonic block evidence (`isotonic_blocks` numbers, `isotonic_min_block_rows`
    # target) moves fit_result.json and fit_evidence.md, and adds the table `vlm_isotonic_blocks`; every curve is byte-equal.
    # Fix round 1: a gap holds its neighbours' pooled level, which moves the isotonic `cv_brier` (K-fold hold-outs fall in
    # gaps) in fit_result.json and fit_evidence.md (was 2b373b69... and 50986f5a...); every table and curve is byte-equal
    # T-AF-11: the v2 request digest changes key-bearing tables and their report summaries; curves stay byte-identical.
    assert {p.name: report_hash(p) for p in written} == {
        "curve_soft.blur.parquet": "f302373180bb8c62ccf1fe4cfb8ebdc8df326bc007f1b6d7a6b9118687fb1b26",
        "curve_soft.compression.parquet": "f302373180bb8c62ccf1fe4cfb8ebdc8df326bc007f1b6d7a6b9118687fb1b26",
        "curve_soft.watermark.parquet": "89c9854ed56838d4d4af1a3d9ad65e27b7f3a9320e49da4fec14eda8b8374386",
        "curve_vlm.absent.parquet": "eb1ae61dc27c04986e485bf31cadcf51a0a856b399db17e09a3e7f43d7f49324",
        "curve_vlm.candidate_absent.parquet": "934dcc0432b40f1e3d42ef010082a230430e4cea10b7992324ea80f7141824d2",
        "curve_vlm.candidate_present.parquet": "234a3fc4c1ef12fe4914cf5da99766013a7478970058f66c4da874376bdba974",
        "curve_vlm.keyword.parquet": "bae0a9b5d709c5de9fd6fd72ecf9a4c9913cf0603dcc702321ac07741843f5b3",
        "curve_vlm.present.parquet": "ebb6f48cb2f4458d775fe53da84e01ecdcb026862616eb49423ccbfd9bfeb190",
        "fit_evidence.md": "77c9280780eab1f4a340a412267ecd5c9e67baa6be706dc938c47a17f05aacc8",
        "fit_result.json": "98c7a87c3b68646de84d86eac143d621ce287baed93ad9b3723ebfee96a7f98b",
        "reliability_vlm_test.parquet": "bf7feb226af6eb117e1661f7d5ebb5f67de6e4afdf6651e676e1da4b85b9cb8a",
        "vlm_calibration_keys.parquet": "ceda18d3eec0b6fc932afbe2540fc8f1a1c6363fae38266fa74073007d799e1d",
        "vlm_isotonic_blocks.parquet": "834feda0e2a42da9d28c4129b5cd2c8df9d16b57ae31e4b8f69ac49fb3a787ef",
        "vlm_kind_balance.parquet": "4d4ccab28eb84c2e05f024d3bf562fb1bf45b303c6bf5a3f9b57f03411c316c8",
    }
