"""Synthetic source catalog, sparse public recordings and reviewed boundaries."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from participant.score_first import hands, wrist_prior_fit as prior
from test_wrist_mlp import sensors


def write(path, data):
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def study(tmp_path, monkeypatch):
    obs, limbs, _ = sensors()
    monkeypatch.setattr(hands, "estimate_limbs", lambda _: limbs)
    monkeypatch.setattr(hands, "estimate_hands", lambda _: limbs[:, 0])
    records, sources, reviews = [], [], []
    steps = [610, 620, 630, 640]
    for i in range(17, 26):
        key, run = f"v9-{i}-18207", f"dev18207_{i:012x}"
        n = 1800 if i <= 20 else 2400
        records.append(dict(id=key, run=run, valid=True, sim_s=n/20, seed=18207))
        digest = hashlib.sha256(run.encode()).hexdigest()
        if i in (17, 18):
            root = tmp_path/run/"result"
            root.mkdir(parents=True)
            path = root/"rgbd.hdf5"
            with h5py.File(path, "x") as f:
                f.attrs.update(complete=True, policy_hz=20, n_actions=n, n_obs=n+1)
                for name in prior.mlp.PUBLIC:
                    value = np.asarray(obs[name])
                    f.create_dataset(name, (n+1, *value.shape), dtype=value.dtype,
                                     chunks=(1, *value.shape), compression="lzf")
                for k in [0, *(t for s in steps for t in range(s-4, s+1))]:
                    for name in prior.mlp.PUBLIC:
                        f[name][k] = obs[name]
                    f["simulation_time_s"][k] = k*.05
                    f["controller_target"][k, 0, 4] = -.1*i if k <= steps[0] else .1*i
            digest = prior._sha(path)
            intents = ["align", "lift", "lift"] if i == 17 else ["align", "lift", "recover"]
            labels = [dict(step=k, intent=t) for k, t in zip(steps, intents)]
            reviews.append(dict(id=key, run=run, rgbd_sha256=digest,
                                review="accepted", labels=labels))
        sources.append(dict(id=key, run=run, rgbd_sha256=digest, steps=n, boundaries=steps))
    gallery = write(tmp_path/"gallery.json", dict(runs=records))
    catalog = write(tmp_path/"catalog.json", dict(study=prior.STUDY, runs=sources))
    monkeypatch.setattr(prior, "CATALOG_SHA256", prior._sha(catalog))
    manifest = write(tmp_path/"approved.json", dict(prior.SPLIT, runs=reviews))
    return manifest, tmp_path, catalog, gallery


def test_cli_writes_deterministic_single_layout_prior(study, capsys):
    manifest, root, catalog, gallery = study
    out = root/"trained"
    args = ["--manifest", str(manifest), "--root", str(root), "--catalog", str(catalog),
            "--gallery", str(gallery), "--out", str(out)]
    prior.main(args)
    report = json.loads((out/"report.json").read_bytes())
    assert report == json.loads(capsys.readouterr().out)
    assert report["status"] == "trained" and report["model_sha256"] == prior._sha(out/"model.npz")
    assert report["distinct_layouts"] == 1 and report["validation"] is None
    assert report["trained_decisions"] == 5 and report["reviewed_decisions"] == 6
    assert report["class_mix"]["recover"] == dict(reviewed=1, used=0, recordings=1)
    assert report["class_mix"]["lift"] == dict(reviewed=3, used=3, recordings=2)
    saved = prior.mlp.WristMLP.load(out/"model.npz")
    repeat, _ = prior.fit(*study)
    for a, b in zip(saved.params, repeat.params):
        np.testing.assert_array_equal(a, b)
    assert not saved.params[2][:, 2:].any() and (saved.params[3][2:] < -100).all()
    with pytest.raises(FileExistsError):
        prior.main(args)


def test_per_intent_then_recording_balance():
    counts = np.array([[10, 1, 0, 4], [2, 3, 0, 0], [1, 0, 0, 0]])
    keep, weights = prior._weights(counts)
    assert keep.tolist() == [True, True, False, False]
    np.testing.assert_allclose((counts*weights).sum(0), [.5, .5, 0, 0])
    np.testing.assert_allclose(counts[:, 0]*weights[:, 0], 1/6)
    np.testing.assert_allclose(counts[:2, 1]*weights[:2, 1], .25)


def test_abstain_before_extraction_when_only_one_run(study, monkeypatch):
    manifest = study[0]
    data = json.loads(manifest.read_bytes())
    data["runs"].pop()
    write(manifest, data)
    monkeypatch.setattr(prior.mlp, "_examples", lambda *a: pytest.fail("extracted unsupported data"))
    model, report = prior.fit(*study)
    assert model is None and report["status"] == "abstain" and report["trained_decisions"] == 0
    assert all(row["used"] == 0 for row in report["class_mix"].values())


def test_catalog_gallery_and_trace_are_separately_verified(study):
    manifest, root, catalog, gallery = study
    trusted = catalog.read_bytes()
    catalog.write_bytes(trusted+b" ")
    with pytest.raises(ValueError, match="Untrusted"):
        prior.fit(*study)
    catalog.write_bytes(trusted)
    public = json.loads(gallery.read_bytes())
    public["runs"][0]["seed"] = 42
    write(gallery, public)
    with pytest.raises(ValueError, match="gallery"):
        prior.fit(*study)
    public["runs"][0]["seed"] = 18207
    write(gallery, public)
    path = root/public["runs"][0]["run"]/"result/rgbd.hdf5"
    with path.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="SHA-256"):
        prior.fit(*study)


@pytest.mark.parametrize("update", [dict(train_seed=42), dict(development_seeds=[18207, 26385]),
                                     dict(holdout_seeds=[]), dict(study="fresh")])
def test_study_is_narrowly_scoped(update):
    with pytest.raises(ValueError, match="split"):
        prior._approved(dict(dict(prior.SPLIT, runs=[{}]), **update), {})


@pytest.mark.parametrize("update", [dict(review="unreviewed"), dict(id="v9-19-42"),
                                     dict(run="dev26385_e84900000000"), dict(rgbd_sha256="0"*64),
                                     dict(labels=[dict(step=599, intent="align")]),
                                     dict(labels=[dict(step=611, intent="align")]),
                                     dict(labels=[dict(step=1800, intent="align")]),
                                     dict(labels=[dict(step=610, intent="align")]*2),
                                     dict(labels=[dict(step=610, intent="elbow")])])
def test_reject_nonapproved_decisions(update):
    name = "v9-17-18207"
    source = dict(id=name, run="synthetic", rgbd_sha256="fake")
    trusted = dict(source, steps=1800, boundaries=[599, 610, 1800])
    row = dict(source, review="accepted", labels=[dict(step=610, intent="align")])
    row.update(update)
    with pytest.raises(ValueError):
        prior._approved(dict(prior.SPLIT, runs=[row]), {name: trusted})
