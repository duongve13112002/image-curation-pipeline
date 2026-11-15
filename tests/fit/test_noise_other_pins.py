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
    assert {p.name: report_hash(p) for p in written} == {
        "curve_concepts.health.parquet": "50fa0a4533f27edcb8339a15cc507051e1c8549a2b8014fbd980667953472f53",
        "curve_dedup.near_dup.parquet": "62e1ddc546efbb8ef83cc44921bc5585ebc1fcf0296765b8164d2eee0671cde9",
        "curve_technical.aspect.parquet": "ed935fe2fc2a8637b23aac0a8523bcc032bc99bf20d9d352079dba4161a016f7",
        "curve_technical.file_bytes.parquet": "369cf662e62a63fe8997dcfcd0f2eddf12b2e392ea77566610fc217976a57a8d",
        "curve_technical.min_side.parquet": "e1b8888944b9a2b8a076fec6b7e20c3fa699f39bbf4450a65a9b7e5a17f2226a",
        "dedup_unlabelled_pairs.parquet": "46ec8844093c388ffeb8b1c00c3ab223f510f957f29017175b2a2b5d3e7dbdfe",
        "fit_evidence.md": "e1f907f325f16f4b1fb5868e4b71ec62eeacccb9ca95395e47f5598521269294",
        "fit_result.json": "be39ece9c9035d1bbd4b4813f06d9aa3759e42874fae724eb4eefeb089ae6eb3",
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
    assert {p.name: report_hash(p) for p in written} == {
        "curve_soft.blur.parquet": "f302373180bb8c62ccf1fe4cfb8ebdc8df326bc007f1b6d7a6b9118687fb1b26",
        "curve_soft.compression.parquet": "f302373180bb8c62ccf1fe4cfb8ebdc8df326bc007f1b6d7a6b9118687fb1b26",
        "curve_soft.watermark.parquet": "89c9854ed56838d4d4af1a3d9ad65e27b7f3a9320e49da4fec14eda8b8374386",
        "curve_vlm.absent.parquet": "95c906fa427acae367c68e888131b3d563661dc8b29ddb5d1a3f97dbcad99ad1",
        "curve_vlm.keyword.parquet": "7ea8ad0f98e4505799cf9190dd81ce3f3246c03b7f4a89e308befea39bbb5291",
        "curve_vlm.present.parquet": "b60193640c825bff21f4c9c3b09f72327c6f799f37e76ecd11fe669cbfa57a0b",
        "fit_evidence.md": "ca92f046e3f8df60c3dfaeeaf42ee84efbe822029b7987f3aa7c89d461e23d95",
        "fit_result.json": "4263563a83f6b4d8570742ac832f9574fab1c793ff5fb9557515e9fdfebf072e",
        "reliability_vlm_test.parquet": "3d44089380e2f462a0994b5f4ef4c80ac76a0ddb540c9e9e5b6ba9fedc5f9b84",
        "vlm_calibration_keys.parquet": "9cc2e8e8770bcd992b6cfea7a869a2550702c37e2a68ce30eb9ddb1d99b62392",
    }
