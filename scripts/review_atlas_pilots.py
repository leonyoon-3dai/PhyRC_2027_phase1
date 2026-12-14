"""Compare four documented Pilot events with blinded, independent public-camera verdicts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import tempfile

from participant.collection.codex_actor import Actor, DEFAULT_MODEL, DEFAULT_EFFORT

CASES = (
    (44, (211, 221, 226), "After retraction, the same yellow hem fold remains between R1's jaws.", "lost"),
    (45, (226, 274, 294), "The fingertips of the working hand can be traced outside a distinct sleeve exit.", "uncertain"),
    (26, (2414, 2425, 2431), "Both supported hem sections follow their respective grippers through the final lift.", "retained"),
    (2, (632, 661, 664), "The mannequin's left hand exits its corresponding sleeve and remains threaded at the last frame.", "retained"),
)
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "evidence"],
          "properties": {"verdict": {"type": "string", "enum": ["retained", "lost", "uncertain"]},
                         "evidence": {"type": "string"}}}


def review(case, media):
    number, steps, prediction, reference = case
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        images = []
        for index, step in enumerate(steps):
            image = root / f"frame-{index}.png"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{step / 20:.3f}",
                            "-i", str(media / f"{number}.mp4"), "-frames:v", "1", "-threads", "1",
                            str(image)], check=True)
            images.append(image)
        prompt = ("Review these chronological public five-camera frames. Test this prediction at the final boundary: "
                  + prediction + " Return retained only for a visibly supported relationship, lost for a visibly broken "
                  "relationship, and uncertain if hidden, ambiguous or insufficiently resolved. Identify the view(s) and "
                  "concrete evidence in Korean. Distinguish cloth near a hand from an actual sleeve passage.")
        with Actor(root / "private", model=DEFAULT_MODEL, effort=DEFAULT_EFFORT, timeout_s=180) as actor:
            result = actor.invoke(prompt, images, SCHEMA)
    return dict(pilot=number, steps=steps, prediction=prediction, reference=reference,
                verdict=result["decision"]["verdict"], evidence=result["decision"]["evidence"],
                model_wall_s=round(result["wall_s"], 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, default=Path("output/pilot45-media"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=2) as pool:
        observations = list(pool.map(lambda case: review(case, args.media), CASES))
    with args.out.open("x") as stream:
        json.dump({"model": DEFAULT_MODEL, "effort": DEFAULT_EFFORT, "cases": observations}, stream,
                  ensure_ascii=False, indent=2)
        stream.write("\n")
