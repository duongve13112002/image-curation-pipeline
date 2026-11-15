"""Evidence byte pins for synthetic technical, health and dedup fits."""

import hashlib

from cal_helpers import cal_settings, vlm_world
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
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in written} == {
        "curve_concepts.health.parquet": "c89c875e15c6529c45e7a398bfbcc2bbb7100007021f6327db4fae2f9dc1cf4f",
        "curve_dedup.near_dup.parquet": "58230205b07ec867763eaacd4630c3b9fd45b388bf93361ee6146aef10488e2c",
        "curve_technical.aspect.parquet": "27e37e59a6197cc6f9586dc41902534ce69eb4446bd8d7ceba6183245e5d3671",
        "curve_technical.file_bytes.parquet": "6d762b32db870c17a715e728af543ab3bc5e400ac2e4567432d176fcc24293e0",
        "curve_technical.min_side.parquet": "9cc1064913cf3b7f35b9d315d8580e3a58a4f1e1a1c37bb7d3f44882336247d6",
        "dedup_unlabelled_pairs.parquet": "ead713fb1f8cdadc857b1c3308ac1689a1b168e7dd8d550c0e914114eae10f14",
        "fit_evidence.md": "4b8c92abb504511940c05a3a9daeebfcede59a6e9abf2301cd4993cafbb4336c",
        "fit_result.json": "b3969ecf0b8032bb4c16b7f73ef92f5af7119cc394dcc66637a394bd17b80d15",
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
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in written} == {
        "curve_soft.blur.parquet": "3e1babeca7239f6d33e73a32bfd32401c454fdc950cc1c1ec739534823f89e5c",
        "curve_soft.compression.parquet": "3e1babeca7239f6d33e73a32bfd32401c454fdc950cc1c1ec739534823f89e5c",
        "curve_soft.watermark.parquet": "a8fa8205ed03d81ff3cfcd95e3bc88f180808e507aa136ccfcae5570486d0e2b",
        "curve_vlm.absent.parquet": "c2abbb28ee0084083de8b6b59ffeb938fb0e10f55222649456c8c9660c57e373",
        "curve_vlm.keyword.parquet": "acfce358267b8d2b2a548546be29bb19d1f9e471e0c12db2cf8ec9351ed35720",
        "curve_vlm.present.parquet": "86cd38e9e24eed78710087ecd7e5521f688665aabb438487fbe30f35784d0278",
        "fit_evidence.md": "293d5833ebfad588b6d85f79eb03c4ead1b33d99739bbdd29485a317c60b31de",
        "fit_result.json": "bdc968a3f3538cd68addbec86f024b54304adaf4a9b14ae05519dd41bd70e0d1",
        "reliability_vlm_test.parquet": "8e2286332884fb362b2db368e5e1d5a6de73e720fc2251e9218ac8019801ae04",
        "vlm_calibration_keys.parquet": "27729fe363086414adb25df20e375ab35ba893a14cf30f967ed452e85386efa2",
    }
