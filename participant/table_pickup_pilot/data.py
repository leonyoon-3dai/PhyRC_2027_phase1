"""Prepare shared, source-verified table-approach clips without crossing episode boundaries."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import tempfile

import h5py
import numpy as np
from PIL import Image

from participant.first_submission.policy import CAMERAS, STATE_KEYS, _resize
from participant.pi05.preprocessing import STATE_FIELDS

WINDOWS = Path(__file__).with_name("data_windows.json")


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def source_metadata(row, studio, historic):
    source = row["source"]
    if source.startswith("studio-"):
        index = read(studio / "index.json")
        episode, = [e for e in index["episodes"] if e["id"][8:16] == source[7:]]
        raw = studio / episode["path"]
        if episode["split"] != row["split"]:
            raise ValueError("Studio source moved across the existing split")
        record = dict(source_id=episode["id"], source_group=episode["source_group"],
                      repo=index["repo"], revision=episode["revision"], friction=0.5,
                      source_path=episode["path"], source_policy_sha256=episode["policy_sha256"])
        qc = read(raw.parent.parent / "qc.json")
    else:
        source_dir = historic / source
        raw = source_dir / "policy.hdf5"
        p = read(source_dir / "provenance.json")
        qc = read(source_dir / "qc.json")
        origin = qc["episodes"][0]["source"]
        record = dict(source_id=origin.get("source_group") or source,
                      source_group=f"historical-fixed-table-seed-{row['seed']}",
                      repo=p["repo"], revision=p["revision"], friction=0.35,
                      source_path=p["path"], archive_sha256=p["archive_sha256"],
                      source_policy_sha256=p["policy_sha256"])
    if (not qc["quality_passed"] or qc["validated_transitions"] < row["stop"]
            or qc["sha256"]["policy.hdf5"] != record["source_policy_sha256"]
            or sha256(raw) != record["source_policy_sha256"]):
        raise ValueError(f"Incomplete QC or changed policy capture for {source}")
    evaluation = qc["episodes"][0].get("evaluation") or {}
    record["source_transitions"] = qc["validated_transitions"]
    record["source_episode_raw_points"] = evaluation.get("raw_points") if evaluation.get("valid") else None
    record["qc_passed"] = True
    return raw, record


def prepare(job):
    row, studio, historic, output, instruction = job
    raw, info = source_metadata(row, studio, historic)
    return write_clip(row, raw, info, output, instruction)


def write_clip(row, raw, info, output, instruction):
    source = row["source"]
    start, stop = row.get("start", 0), row["stop"]
    n = stop - start
    if not 0 <= start < stop <= info["source_transitions"]:
        raise ValueError(f"Invalid source window on {source}")
    clip_id = row.get("clip_id", source)
    path = output / f"{clip_id}.h5"
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        staged = Path(tmp) / path.name
        with h5py.File(raw) as original, h5py.File(staged, "w") as target:
            demo = original["data/demo_0"]
            obs = demo["obs"]
            actions = demo["actions"][start:stop]
            if actions.shape != (n,18) or not np.isfinite(actions).all() or np.abs(actions).max()>1:
                raise ValueError(f"Invalid action format in {source}")
            state76 = np.concatenate([obs[k][start:stop].reshape(n,-1) for k in STATE_KEYS],axis=1)
            state32 = np.concatenate([*(obs[k][start:stop].reshape(n,-1) for k in STATE_FIELDS),
                                     obs["previous_action"][start:stop].reshape(n,2,9)[:,:,8]],axis=1)
            if state76.shape != (n,76) or state32.shape != (n,32):
                raise ValueError("Unexpected state dimensions")
            for name, values in (("state76",state76),("state32",state32),("actions",actions)):
                target[name] = values.astype(np.float32, copy=False)
            target["step"] = np.arange(start,stop,dtype=np.int32)
            large = target.create_dataset("rgb",(n,5,224,224,3),dtype=np.uint8,
                                          chunks=(1,1,224,224,3),compression="lzf")
            small = target.create_dataset("rgb32",(n,5,3,32,32),dtype=np.uint8,
                                          chunks=(min(n,8),5,3,32,32),compression="lzf")
            for camera_idx, camera in enumerate(CAMERAS):
                native = obs[camera+"_rgb"]
                for offset in range(0,n,32):
                    span = slice(offset,min(n,offset+32))
                    pixels = native[start+span.start:start+span.stop]
                    large[span,camera_idx] = np.stack([
                        np.asarray(Image.fromarray(image).resize((224,224),Image.Resampling.BILINEAR))
                        for image in pixels])
                    small[span,camera_idx] = _resize(pixels)
            for name in ("state76","state32"):
                if not np.isfinite(target[name][:]).all():
                    raise ValueError(f"Non-finite {name} in {source}")
            target.attrs["source_policy_sha256"] = info["source_policy_sha256"]
            target.attrs["camera_order"] = json.dumps(CAMERAS)
        os.replace(staged,path)
    result = dict(row,id=clip_id,path=path.name,sha256=sha256(path),instruction=instruction,
                  source_start=start,source_stop=stop,transitions=n,**info)
    print(f'{row["split"]} {source} {n} rows {result["sha256"][:16]}',flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--studio",type=Path,default=Path("output/bc-data"))
    parser.add_argument("--historic",type=Path,default=Path("output/table-pickup-pilot/data-sources"))
    parser.add_argument("--out",type=Path,default=Path("output/table-pickup-pilot/data"))
    parser.add_argument("--workers",type=int,default=4)
    args=parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True,exist_ok=True)
    if (args.out/"manifest.json").exists():
        raise FileExistsError("Use a new output directory for rebuilt data")
    plan=read(WINDOWS)
    jobs=[(dict(row,split=split),args.studio,args.historic,args.out,plan["instruction"])
          for split in ("train","val") for row in plan[split]]
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        episodes=list(executor.map(prepare,jobs))
    if len({e["source_policy_sha256"] for e in episodes}) != len(episodes):
        raise ValueError("Duplicated source capture")
    groups={s:{e["source_group"] for e in episodes if e["split"]==s} for s in ("train","val")}
    if groups["train"] & groups["val"]:
        raise ValueError("Lineage crosses train and validation")
    manifest=dict(schema="phyrc-table-pickup-v1",instruction=plan["instruction"],
                  cameras=CAMERAS,interval="source_start inclusive, source_stop exclusive; step is source row",
                  windows_sha256=sha256(WINDOWS),episodes=episodes,excluded=plan["excluded"])
    with tempfile.NamedTemporaryFile(mode="w",dir=args.out,delete=False) as stream:
        json.dump(manifest,stream,indent=2,ensure_ascii=False)
        stream.write("\n")
    os.replace(stream.name,args.out/"manifest.json")


if __name__=="__main__":
    main()
