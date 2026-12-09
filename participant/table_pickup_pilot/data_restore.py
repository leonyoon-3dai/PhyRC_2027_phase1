"""Restore only the archived fresh episodes used by the table-pickup pilot."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile

from huggingface_hub import HfApi

from participant.collection.validate_capture import sha256, validate_capture

ATLAS = "leonayoon/phyrc-dressing-atlas"
ATLAS_REVISION = "d9264e8cc2f5890b8a9cd196eca303a4535a0b3d"
REPO_ROOT = Path(__file__).resolve().parents[2]


def sources():
    for name in ("atlas-demo0014-a01", "atlas-demo0026-a01", "atlas-demo0012-a01"):
        yield name, ATLAS, ATLAS_REVISION, f"runs/{name}/capture.tar.gz"
    receipt = json.loads((REPO_ROOT / "docs/active/20261123-private-backup.json").read_bytes())
    run, = [r for r in receipt["runs"] if r["run_id"] == "20261123T032900Z-astra62-autonomous"]
    yield "pilot-02", receipt["repo_id"], receipt["revision"], run["archive"]["path"]


def restore(root, api, entry):
    name, repo, revision, remote = entry
    opts = dict(repo_type="dataset", revision=revision)
    info, = api.get_paths_info(repo, [remote], **opts)
    expected = dict(source_id=name, repo=repo, revision=revision, path=remote,
                    archive_sha256=info.lfs.sha256)
    target = root / name
    if target.exists():
        prior = json.loads((target / "provenance.json").read_bytes())
        qc = validate_capture(target)
        if (any(prior.get(k) != v for k,v in expected.items()) or not qc["quality_passed"]
                or qc["sha256"]["policy.hdf5"] != prior["policy_sha256"]):
            raise ValueError(f"Existing capture differs from pinned data: {name}")
        return
    archive = Path(api.hf_hub_download(repo, remote, **opts))
    if archive.stat().st_size != info.size or sha256(archive) != info.lfs.sha256:
        raise ValueError(f"Archive hash or size mismatch: {name}")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / name
        staged.mkdir(mode=0o700)
        required = {"capture.json", "policy.hdf5", "audit.hdf5"}
        seen = set()
        with tarfile.open(archive, "r|gz") as bundle:
            for member in bundle:
                leaf = Path(member.name).name
                if leaf not in required:
                    continue
                if leaf in seen or not member.isfile():
                    raise ValueError(f"Unexpected member in {name}: {leaf}")
                with bundle.extractfile(member) as src, (staged/leaf).open("xb") as dst:
                    shutil.copyfileobj(src,dst,length=4 * 1024 * 1024)
                seen.add(leaf)
        if seen != required:
            raise ValueError(f"Missing archive members in {name}")
        qc = validate_capture(staged)
        if not qc["quality_passed"]:
            raise ValueError(f"Full capture QC failed for {name}")
        provenance = dict(expected,policy_sha256=qc["sha256"]["policy.hdf5"],
                          qc_transitions=qc["validated_transitions"])
        for filename, report in (("provenance.json",provenance),("qc.json",qc)):
            (staged/filename).write_text(json.dumps(report,indent=2)+"\n")
        staged.rename(target)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=Path("output/table-pickup-pilot/data-sources"))
    args=p.parse_args()
    os.umask(0o077)
    args.out.mkdir(mode=0o700,parents=True,exist_ok=True)
    api=HfApi(token=True)
    for entry in sources():
        restore(args.out,api,entry)
        print("Verified "+entry[0],flush=True)


if __name__=="__main__":
    main()
