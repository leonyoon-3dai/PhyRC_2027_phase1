"""Record an operator's exact observation against an immutable Atlas camera frame."""
import argparse
from bisect import bisect_left
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


RUN = re.compile(r'atlas-demo\d{4,}-a\d{2,}')
SHA = re.compile(r'[0-9a-f]{64}')
PHASES = {'original':'original','fresh':'original','prefix':'prefix','suffix':'suffix'}
SIDES = ('unspecified','left_wrist','right_wrist','both')
SCHEMA = 'phyrc-atlas-visual-feedback-v1'
BASE = Path('atlas/visual-feedback')


class FrameMismatch(ValueError):
    """The camera bytes have a different digest than the frame the operator saw."""


def _frame_name(run_id,step,phase):
    if not isinstance(run_id,str) or not RUN.fullmatch(run_id) or type(step) is not int or step < 0:
        raise ValueError('Invalid Atlas run ID or local camera step')
    if phase not in PHASES:
        raise ValueError('Select original, prefix, or suffix camera frames')
    if PHASES[phase] == 'original':
        folder = Path('operator-traces')/run_id/'segment-frames'
    else:
        folder = Path('atlas-continuations')/run_id/('prefix-frames' if phase == 'prefix' else 'frames')
    return folder/f'{step:06d}.jpg'


def frame_path(out,run_id,step,phase):
    path = Path(out).absolute()/_frame_name(run_id,step,phase)
    if path.resolve() != path:
        raise ValueError('Camera source must be a canonical regular file')
    if not path.is_file():
        raise FileNotFoundError(f'No recorded {phase} camera frame for {run_id} step {step}')
    return path


def _identity(row):
    identity = {k:row[k] for k in ('schema','run_id','step','phase','side','observation','frame_sha256','supersedes')}
    payload = json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    return hashlib.sha256(payload).hexdigest()


def validate_record(folder):
    folder = Path(folder).absolute()
    path = folder/'record.json'
    if path.resolve() != path or not SHA.fullmatch(folder.name):
        raise ValueError('Invalid visual feedback record path')
    row = json.loads(path.read_bytes())
    if (row.get('schema') != SCHEMA or row.get('id') != folder.name or _identity(row) != folder.name
            or row.get('source_run_id') != row['run_id'] or row['phase'] not in ('prefix','suffix','original')
            or row['side'] not in SIDES or not isinstance(row['observation'],str) or not row['observation'].strip()):
        raise ValueError('Visual feedback record identity differs')
    images = row['images']
    if 'reference' not in images or not set(images) <= {'before','reference','after'}:
        raise ValueError('Invalid visual feedback frame inventory')
    for role, image in images.items():
        step = image['step']
        frame = folder/f'{role}.jpg'
        if (image['source'] != _frame_name(row['run_id'],step,row['phase']).as_posix()
                or image['file'] != frame.name or frame.resolve() != frame or not frame.is_file()
                or hashlib.sha256(frame.read_bytes()).hexdigest() != image['sha256']
                or (role=='before' and step>=row['step']) or (role=='after' and step<=row['step'])):
            raise ValueError('Visual feedback camera evidence differs')
    if (images['reference']['step'] != row['step'] or images['reference']['sha256'] != row['frame_sha256']):
        raise ValueError('Visual feedback reference differs')
    return row


def record(out,run_id,step,phase,observation,side='unspecified',expected_frame_sha256=None,*,supersedes=None):
    """Save once. A retry keeps the original timestamp and its original neighboring images."""
    out = Path(out).absolute()
    reference = frame_path(out,run_id,step,phase)
    phase = PHASES[phase]
    if not isinstance(observation,str) or not observation.strip() or side not in SIDES:
        raise ValueError('An operator observation and valid anatomical side are required')
    if expected_frame_sha256 is not None and (not isinstance(expected_frame_sha256,str)
                                              or not SHA.fullmatch(expected_frame_sha256)):
        raise ValueError('Expected image SHA-256 must be 64 lowercase hexadecimal characters')
    data = reference.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected_frame_sha256 is not None and expected_frame_sha256 != digest:
        raise FrameMismatch('The selected camera frame has a different SHA-256')
    parent = out/BASE
    if parent.resolve() != parent:
        raise ValueError('Invalid feedback directory')
    if supersedes is not None:
        if not isinstance(supersedes,str) or not SHA.fullmatch(supersedes):
            raise ValueError('Invalid superseded visual feedback ID')
        validate_record(parent/supersedes)
    row = dict(schema=SCHEMA,run_id=run_id,source_run_id=run_id,phase=phase,step=step,side=side,
               observation=observation,frame_sha256=digest,supersedes=supersedes)
    row['id'] = _identity(row)
    target = parent/row['id']
    if not target.exists():
        parent.mkdir(parents=True,mode=0o750,exist_ok=True)
        steps = sorted(int(path.stem) for path in reference.parent.glob('*.jpg') if re.fullmatch(r'\d{6,}',path.stem))
        offset = bisect_left(steps,step)
        selected = {'reference':step}
        if offset:
            selected['before'] = steps[offset-1]
        if offset+1 < len(steps):
            selected['after'] = steps[offset+1]
        stage = Path(tempfile.mkdtemp(prefix='.record-',dir=parent))
        try:
            row['created_at'] = datetime.now(timezone.utc).isoformat()
            row['images'] = {}
            if phase != 'original':
                report = reference.parent.parent/'report.json'
                if report.is_file():
                    if report.resolve() != report:
                        raise ValueError('Invalid camera source lineage')
                    source = json.loads(report.read_bytes())
                    row['parent_source'] = {key:source[key] for key in (
                        'source_run','source_kind','source_step','source_slot_sha256','parent_source_sha256'
                    ) if key in source}
            for role, boundary in selected.items():
                source = frame_path(out,run_id,boundary,phase)
                image = data if role == 'reference' else source.read_bytes()
                name = f'{role}.jpg'
                row['images'][role] = dict(file=name,source=source.relative_to(out).as_posix(),step=boundary,
                                           sha256=hashlib.sha256(image).hexdigest())
                (stage/name).write_bytes(image)
                (stage/name).chmod(0o440)
            record_file = stage/'record.json'
            record_file.write_text(json.dumps(row,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
            record_file.chmod(0o440)
            stage.chmod(0o550)
            try:
                stage.rename(target)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST,errno.ENOTEMPTY):
                    raise
        finally:
            if stage.is_dir():
                stage.chmod(0o700)
                shutil.rmtree(stage)
    registered = validate_record(target)
    from participant.ops import atlas_visual_skills
    atlas_visual_skills.refresh(out)
    return {k:registered[k] for k in ('id','run_id','step','phase','frame_sha256')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=Path(__file__).resolve().parents[2]/'output')
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--step',type=int,required=True)
    parser.add_argument('--phase',choices=PHASES,required=True)
    parser.add_argument('--side',choices=SIDES,default='unspecified')
    text = parser.add_mutually_exclusive_group(required=True)
    text.add_argument('--observation')
    text.add_argument('--observation-file',type=Path)
    parser.add_argument('--expected-frame-sha256')
    parser.add_argument('--supersedes')
    args = parser.parse_args()
    observation = (args.observation_file.read_bytes().decode('utf-8') if args.observation_file else args.observation)
    result = record(args.out,args.run_id,args.step,args.phase,observation,args.side,args.expected_frame_sha256,
                    supersedes=args.supersedes)
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    main()
