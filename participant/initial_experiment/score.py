"""Blind visual review and seed-paired summaries for the five 60-second stages."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import tempfile
import uuid

STAGES = {
    1: "테이블 위 셔츠를 찾아 그 테이블로 이동했는지 확인한다. 시야에 들어온 장면과 접근을 각각 설명한다.",
    2: "두 집게가 천의 서로 다른 양쪽을 실제로 붙들고 유지하는지 본다. 집게를 닫는 동작만으로는 파지를 확인할 수 없다.",
    3: "한쪽 집게가 지지한 채 옷을 뒤집고, 셔츠의 V넥이 아래로 향한 장면을 확인한다. 지지한 쪽과 최종 방향을 기록한다.",
    5: "좌우 손목이 각각 다른 소매 안으로 들어갔는지 본다. 옷이 손 위에 얹힌 장면과 소매를 통과한 장면을 구분한다.",
    6: "양쪽 소매가 각각 해당 팔꿈치까지 올라갔는지 본다. 좌우에서 보이는 소매 끝과 관절의 위치를 기록한다.",
}
STATUS = ("pass", "fail", "unreached", "unknown", "invalid", "pending")
VISUAL = ("pass", "partial", "fail", "occluded")
KEY = ("protocol", "stage", "model", "seed", "condition")
MODEL = ("pi05", "smolvla", "astra")
VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "verdict": {"type": "string", "enum": list(VISUAL)},
        "timestamps_s": {"type": "array", "items": {"type": "number"}},
        "observation": {"type": "string"},
    },
    "required": ["verdict", "timestamps_s", "observation"],
}


def review_digest(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def write(path, data):
    # A retry may reuse complete judgments; publish each result as one complete file.
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                     delete=False) as f:
        temporary = Path(f.name)
        try:
            json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.flush()
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def valid_time(x):
    return type(x) in (float, int) and math.isfinite(x) and 0 <= x <= 60


def trial_key(row):
    return tuple(row[k] for k in KEY)


def read_ledger(path):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    keys = set()
    for row in rows:
        key = trial_key(row)
        state = row["status"]
        if (key in keys or row["protocol"] not in ("isolated", "chain")
                or row["stage"] not in STAGES or type(row["stage"]) is not int
                or row["model"] not in MODEL or row["condition"] not in ("A", "B")
                or type(row["seed"]) is not int or not isinstance(row["start_id"], str)
                or not row["start_id"].strip() or state not in STATUS):
            raise ValueError(f"invalid or duplicate trial {key}")
        if state == "unreached" and row["protocol"] != "chain":
            raise ValueError(f"unreached is meaningful only for a chain: {key}")
        secs = row.get("elapsed_s")
        started = state in ("pass", "fail", "unknown")
        if ((started and not valid_time(secs)) or (secs is not None and not valid_time(secs))
                or (state in ("pending", "unreached") and secs is not None)):
            raise ValueError(f"invalid stage duration {key}")
        frames = row.get("frames", [])
        times = [frame["t"] for frame in frames]
        if (len(frames) > 16 or any(not valid_time(t) for t in times)
                or times != sorted(set(times)) or (times and (secs is None or times[-1] > secs))
                or (not started and frames)):
            raise ValueError(f"expected up to 16 unique chronological multi-view frames: {key}")
        keys.add(key)
    return rows


def blind(rows, ledger, dest):
    """Publish anonymized copies and keep the trial mapping outside packets/."""
    from PIL import Image
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    packets = dest / "packets"
    packets.mkdir()
    index = []
    try:
        for row in rows:
            if not row.get("frames"):
                continue
            uid = uuid.uuid4().hex
            case = packets / uid
            case.mkdir()
            frames = []
            for i, spec in enumerate(row["frames"]):
                target = case / f"frame-{i:02d}.png"
                with Image.open(ledger.parent / spec["path"]) as original:
                    rgb = original.convert("RGB")
                    Image.frombytes("RGB", rgb.size, rgb.tobytes()).save(target)
                frames.append({"file": target.name, "t": spec["t"],
                               "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
            write(case / "case.json", {"stage": row["stage"], "frames": frames})
            index.append({"id": uid, **{k: row[k] for k in KEY}, "start_id": row["start_id"]})
        write(dest / "private-key.json", index)
    except BaseException:
        shutil.rmtree(dest)
        raise


def check_review(decision, times):
    if (set(decision) != set(VERDICT_SCHEMA["required"])
            or decision["verdict"] not in VISUAL or not decision["timestamps_s"]
            or any(not valid_time(t) or t not in times for t in decision["timestamps_s"])
            or not isinstance(decision["observation"], str) or not decision["observation"].strip()):
        raise ValueError("visual review must cite at least one supplied timestamp and a visible cue")
    return decision


def judge(dest):
    from participant.collection.codex_actor import Actor, DEFAULT_MODEL, DEFAULT_EFFORT, SUPPORTED_CLI
    for case in sorted((dest / "packets").iterdir()):
        out = case / "review.json"
        spec = json.loads((case / "case.json").read_text())
        times = [f["t"] for f in spec["frames"]]
        imgs = [case / f["file"] for f in spec["frames"]]
        for frame, img in zip(spec["frames"], imgs):
            if hashlib.sha256(img.read_bytes()).hexdigest() != frame["sha256"]:
                raise ValueError("review image changed")
        if out.exists():
            review = json.loads(out.read_text())
            if review["case_sha256"] != review_digest(spec):
                raise ValueError("existing review belongs to different evidence")
            check_review(review["decision"], times)
            continue
        prompt = (STAGES[spec["stage"]] + " 시간순 다중 카메라 관측만 독립 판독한다. "
                  "pass는 모든 요건이 보임, partial은 일부만 달성, fail은 요건 불충족이 보임, "
                  "occluded는 가림이나 누락으로 판정 곤란. 보이지 않는 천 안쪽을 추정하지 않는다. "
                  "관찰 근거와 카메라·좌우를 한국어로 적고, 관련된 실제 시각을 한 개 이상 인용한다. "
                  f"이미지 순서대로 단계 시작 후 시뮬레이션 초는 {times}.")
        with tempfile.TemporaryDirectory() as private:
            with Actor(Path(private), model=DEFAULT_MODEL, effort=DEFAULT_EFFORT) as reviewer:
                response = reviewer.invoke(prompt, imgs, VERDICT_SCHEMA)
        if ((response.get("model"), response.get("effort"), response.get("cli_version"))
                != (DEFAULT_MODEL, DEFAULT_EFFORT, SUPPORTED_CLI)
                or response.get("cli_usage_model") != DEFAULT_MODEL
                or response.get("response_model") not in (None, DEFAULT_MODEL)):
            raise ValueError("Unexpected review model or CLI")
        check_review(response["decision"], times)
        record = {k: response[k] for k in ("decision", "model", "effort", "prompt_sha256",
                                               "usage", "wall_s", "cli_version", "cli_usage_model", "response_model")}
        write(out, {**record, "case_sha256": review_digest(spec)})


def load_reviews(dest, rows):
    if dest is None:
        return {}
    by_key = {trial_key(row): row for row in rows}
    reviews = {}
    for member in json.loads((dest / "private-key.json").read_text()):
        k = trial_key(member)
        if k not in by_key or by_key[k]["start_id"] != member["start_id"] or k in reviews:
            raise ValueError(f"packet/ledger mismatch {k}")
        case = dest / "packets" / member["id"]
        path = case / "review.json"
        if path.is_file():
            spec = json.loads((case / "case.json").read_text())
            review = json.loads(path.read_text())
            if review["case_sha256"] != review_digest(spec):
                raise ValueError("review evidence mismatch")
            times = [frame["t"] for frame in spec["frames"]]
            reviews[k] = check_review(review["decision"], times)
    return reviews


def wilson(successes, n):
    if n == 0:
        return None
    p, z = successes / n, 1.95996398454
    scale = 1 + z * z / n
    center = (p + z * z / (2 * n)) / scale
    width = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / scale
    return [max(0, center - width), min(1, center + width)]


def summarize(rows, reviews):
    groups = defaultdict(list)
    pairs = defaultdict(dict)
    for row in rows:
        group = (row["protocol"], row["stage"], row["model"])
        groups[(*group, row["condition"])].append(row)
        pairs[(*group, row["seed"])][row["condition"]] = row
    rates = []
    for (protocol, stage, model, condition), trials in sorted(groups.items()):
        c = Counter(r["status"] for r in trials)
        n = c["pass"] + c["fail"] + c["unreached"]
        durations = [r["elapsed_s"] for r in trials if r["status"] == "pass"]
        visual = Counter()
        disagreements = []
        for row in trials:
            decision = reviews.get(trial_key(row))
            if row["status"] in ("pass", "fail", "unknown"):
                verdict = decision["verdict"] if decision else "missing"
                visual[verdict] += 1
                if (verdict == "occluded" or row["status"] == "unknown" or
                        (decision and (verdict == "pass") != (row["status"] == "pass"))):
                    disagreements.append(row["seed"])
        rates.append(dict(protocol=protocol, stage=stage, model=model, condition=condition,
                          scheduled=len(trials), status_counts={s: c[s] for s in STATUS},
                          scorable=n, success_rate=c["pass"] / n if n else None,
                          wilson_95=wilson(c["pass"], n),
                          median_time_among_successes_s=statistics.median(durations) if durations else None,
                          visual_counts=dict(visual), human_review_seeds=disagreements))
    details = []
    differences = defaultdict(list)
    for (protocol, stage, model, seed), pair in sorted(pairs.items()):
        a, b = pair.get("A"), pair.get("B")
        difference = None
        reason = None
        if not a or not b:
            reason = "missing_condition"
        elif a["start_id"] != b["start_id"]:
            reason = "different_start"
        elif any(r["status"] not in ("pass", "fail", "unreached") for r in (a, b)):
            reason = "unscorable"
        else:
            difference = int(b["status"] == "pass") - int(a["status"] == "pass")
        details.append(dict(protocol=protocol, stage=stage, model=model, seed=seed,
                            A=a and a["status"], B=b and b["status"], B_minus_A=difference, reason=reason))
        differences[(protocol, stage, model)].append(difference)
    effects = []
    for (protocol, stage, model), delta in sorted(differences.items()):
        known = [v for v in delta if v is not None]
        effects.append(dict(protocol=protocol, stage=stage, model=model, pairs=len(known),
                            unpaired=len(delta) - len(known), wins=known.count(1), ties=known.count(0),
                            losses=known.count(-1), paired_difference_pp=100 * sum(known) / len(known) if known else None))
    return {"per_condition": rates, "paired_by_seed": details, "paired_effects": effects}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    commands = args.add_subparsers(dest="command", required=True)
    blind_args = commands.add_parser("blind")
    blind_args.add_argument("ledger", type=Path)
    blind_args.add_argument("review_dir", type=Path)
    judge_args = commands.add_parser("judge")
    judge_args.add_argument("review_dir", type=Path)
    report_args = commands.add_parser("summarize")
    report_args.add_argument("ledger", type=Path)
    report_args.add_argument("--review-dir", type=Path)
    flags = args.parse_args()
    if flags.command == "judge":
        judge(flags.review_dir)
    else:
        rows = read_ledger(flags.ledger)
        if flags.command == "blind":
            blind(rows, flags.ledger, flags.review_dir)
        else:
            print(json.dumps(summarize(rows, load_reviews(flags.review_dir, rows)), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
