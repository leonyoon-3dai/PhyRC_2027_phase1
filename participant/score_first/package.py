"""Build a deterministic local comparison ZIP with only the inference code and assets."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo
import shutil

from participant.initial_experiment.clean_host import ROOT
from participant.score_first.check_zip import digest
from participant.score_first.transfer import ENTRY_MODES as TRANSFER_MODES

ENTRY_MODES = (*TRANSFER_MODES, 'v9-operator')

SOURCE = Path(__file__).parent


def package(output, smol=False, entry="both", *, operator_steps=None, operator_plan="pocket"):
    if entry not in ENTRY_MODES:
        raise ValueError("Invalid hand entry mode")
    if (operator_steps is not None or operator_plan != "pocket") and entry != "v9-operator":
        raise ValueError("Operator steps require v9-operator")
    files = {"policy.py": SOURCE/"transfer.py", "hands.py": SOURCE/"hands.py",
             "pickup.py": SOURCE/"policy.py"}
    if entry in ("v9-hem", "v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop", "v9-middle"):
        files.update({name: SOURCE/name for name in ("hem.py", "wrist.py")})
    if entry in ("v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop", "v9-middle"):
        files["guide.py"] = SOURCE/"guide.py"
        files["facing.py"] = SOURCE/"facing.py"
    if entry in ("v9-diagonal", "v9-scoop", "v9-middle"):
        files["diagonal.py"] = SOURCE/"diagonal.py"
    if entry == "v9-middle":
        files["middle.py"] = SOURCE/"middle.py"
    if entry == "v9-upper":
        files["top_grip.py"] = SOURCE/"top_grip.py"
    if entry == "v9-astra":
        files["v9_port.py"] = SOURCE/"v9_port.py"
    if entry == "v9-operator":
        if smol:
            raise ValueError("Direct operation requires an exclusive action source")
        from participant.score_first import direct, operator_identity
        steps = direct.HORIZON if operator_steps is None else operator_steps
        data, _ = operator_identity.bundle(operator_identity.source_hashes(operator_plan), steps, operator_plan)
        with open(output, "xb") as archive:
            archive.write(data)
        return digest(output)
    if smol:
        base = ROOT/"bundle-A-smol"
        report = SOURCE.parents[1]/"docs/initial-experiment/media/A-smol-training.json"
        if digest(base.with_suffix(".zip")) != json.loads(report.read_bytes())['bundle_sha256']:
            raise ValueError("Invalid A SmolVLA bundle")
        manifest = json.loads((base/"SHA256.json").read_bytes())
        with ZipFile(base.with_suffix(".zip")) as source:
            if json.loads(source.read('SHA256.json')) != manifest:
                raise ValueError('Changed bundle manifest')
        for name, fingerprint in manifest.items():
            if digest(base/name) != fingerprint:
                raise ValueError(f"Changed bundle member {name}")
            key = 'smol_adapter.py' if name == 'policy.py' else name
            if key in files:
                raise ValueError(f'Unexpected module {name}')
            files[key] = base/name
    with ZipFile(output, 'x') as archive:
        if entry != "both":
            archive.writestr(ZipInfo("entry.txt"), entry)
        for name, path in sorted(files.items()):
            info = ZipInfo(name)
            info.file_size = path.stat().st_size
            with archive.open(info, 'w') as dest, path.open('rb') as src:
                shutil.copyfileobj(src, dest, length=4 << 20)
    return digest(output)


if __name__ == '__main__':
    from participant.score_first.direct import HORIZONS
    from participant.score_first.operator_identity import PLANS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--smol', action='store_true')
    parser.add_argument('--entry', choices=ENTRY_MODES, default='both')
    parser.add_argument('--operator-steps', type=int, choices=HORIZONS)
    parser.add_argument('--operator-plan', choices=PLANS, default="pocket")
    args = parser.parse_args()
    print(package(args.output, args.smol, args.entry, operator_steps=args.operator_steps,
                  operator_plan=args.operator_plan), args.output)
