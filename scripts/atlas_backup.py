#!/usr/bin/env python3
"""Pin the private Atlas campaign, reviewed media and validated captures to one Hub revision."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi, hf_hub_download

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from participant.ops.atlas_groups import PILOT2_RUN
from participant.ops.atlas_evidence_hash import reuse_evidence_hashes, sha256 as digest
BASE = '21e3f8c256144cba65fbcd9dda56c94e23600a0e'
REPO = 'leonayoon/phyrc-dressing-atlas'
RUN = r'atlas-demo[0-9]{4,}-a[0-9]{2,}'
WORK = ROOT / 'output/atlas-backup'
API = HfApi()
SOURCE = re.compile(r'(?:README(?:\.ko)?\.md|AGENTS\.md|participant/(?:collection|ops|observatory)/[\w./-]+|scripts/[\w-]+\.py|docs/(?:active|gallery)/[\w./-]+|docs/assets/(?:mobile-observatory-menu|atlas-1130-review)\.svg|tools/[\w.-]+|tests/test_(?:dressing_atlas|autonomous|atlas_[\w]+|replay_checkpoints|preserve_collection)\.py|config/[\w.-]+|\.gitignore|run\.sh)')
TEXT = {'.md', '.py', '.json', '.sh', '.js', '.mjs', '.html', '.css', '.txt', '.service', '.timer', '.svg'}
FILES = re.compile(rf'(?:output/atlas/(?:campaign|drain|skills|checkpoint-request|next-session|analyst|analyst/block-[0-9]{{4,}})\.json|output/atlas-performance/samples\.sqlite3|output/atlas/runs/{RUN}/task\.txt|output/segment-review/journal\.sqlite3|output/segment-review/media/{RUN}/[\w-]+\.mp4|output/collections/{RUN}/run_metadata\.json|output/operator-traces/{RUN}/(?:attempt\.json|decisions\.jsonl|prompt\.txt)|runs/{RUN}/(?:frames-[0-9]+\.zip|capture\.tar\.gz))')
PRACTICE_RUN = rf'(?:{RUN}|{re.escape(PILOT2_RUN)})'
PRACTICE_GATE = r'(?:[a-z_]+-[0-9]{6}|earned-[a-z_]+-[a-f0-9]{16})'
PRACTICE = re.compile(rf'output/atlas-practice/{PRACTICE_RUN}/{PRACTICE_GATE}/(?:stabilized/)?(?:report\.json|(?:source|restored|replayed|precondition|moved|settled)\.jpg|(?:retry-\d{{3}}/)?replay/checkpoints/milestone-[a-z_]+-\d{{6}}/(?:receipt\.json|slot_milestone-[a-z_]+-\d{{6}}\.npz))')
NEXT_PRACTICE = re.compile(rf'output/atlas-practice/{PRACTICE_RUN}/{PRACTICE_GATE}/(?:stabilized/)?next-[a-z_]+/(?:(?:report|actions|(?:stabilized-)?restore-result)\.json|practice\.gif|frames/\d{{6}}\.jpg|rollout/(?:(?:policy|audit)\.hdf5|(?:capture|run_metadata|validation)\.json|checkpoints/practice-[a-z_]+-\d{{6}}/(?:receipt\.json|slot_practice-[a-z_]+-\d{{6}}\.npz)))')
CONTINUATION = re.compile(rf'output/atlas-continuations/{RUN}/(?:(?:report|state|actions|restore-result)\.json|practice\.gif|frames/\d{{6,}}\.jpg|rollout/(?:(?:policy|audit)\.hdf5|(?:capture|run_metadata|validation)\.json|checkpoints/practice-[a-z_]+-\d{{6}}/(?:receipt\.json|slot_practice-[a-z_]+-\d{{6}}\.npz)))')
WINDOW_SAMPLES = re.compile(r'output/atlas-ops/window-\d{8}/samples\.jsonl')
POSTHOC_DRAW_DIR = 'output/atlas-ops/independent-review/atlas-demo0043-a01/draw-000010-000014-000016'
POSTHOC_DRAW = re.compile(re.escape(POSTHOC_DRAW_DIR) + r'/(?:(?:inputs|review)\.json|frame-(?:000010|000014|000016)\.jpg)')
SPAN_CASES = {'atlas-demo0045-a01': (0,21,25,27), 'atlas-demo0046-a01': (0,19,23,25)}
SPAN_AUDITS = {}
for run_id, steps in SPAN_CASES.items():
    directory = 'output/atlas-ops/independent-review/' + run_id + '/span-' + '-'.join(f'{n:06d}' for n in steps)
    SPAN_AUDITS[directory] = ('inputs.json','review.json','white-stripe-check.json',*(f'frame-{n:06d}.jpg' for n in steps))
SPAN_MEMBERS = {f'{directory}/{name}' for directory,names in SPAN_AUDITS.items() for name in names}
CANDIDATE_INDEX = re.compile(rf'output/(?:operator-traces|atlas-continuations)/{RUN}/wrist-candidates\.json')
CANDIDATE_SLOT = re.compile(rf'output/(?:collections/{RUN}|atlas-continuations/{RUN}/rollout)/checkpoints/'
                            r'candidate-wrist-(\d{6})/(?:receipt\.json|slot_candidate-wrist-\1\.npz)')
BRANCH_ROOT = re.compile(r'output/atlas-branches/(?:campaign-before-g3|sources/26-(?:prefix-239|slot-203))\.json')
RECORDED_TERMINALS = tuple('output/atlas-branches/selected/'+name+'.json'
                           for name in ('37-terminal-000009','45-terminal-000043','46-terminal-000042'))
CONTINUITY_SOURCE = re.compile(r'output/atlas-branches/continuity/atlas-demo(?:004[78]-a[0-9]{2,}|'
                               r'0049-a01-for-0051-a01|0050-a01(?:-for-0052-a02)?|0051-a01-for-0053-a01|0052-a02-for-0054-a01|'
                               r'0053-a01-for-0055-a01|0054-a01-for-0056-a01|0055-a01-for-0057-a01|'
                               r'0056-a01-for-0058-a01|0057-a01-for-0059-a0[1345]|0058-a01-for-0060-a0[1345]|'
                               r'0059-a05-for-0061-a01|0060-a05-for-0062-a01|0061-a01-for-0063-a01|0062-a01-for-0064-a01|'
                               r'0063-a01-for-0065-a0[12]|0064-a01-for-0066-a0[12]|'
                               r'0065-a02-for-0067-a0[12]|0066-a02-for-0068-a0[12]|'
                               r'0067-a02-for-0069-a01|0068-a02-for-0070-a01|'
                               r'0073-a01-for-0075-a01|0074-a01-for-0076-a01|'
                               r'0075-a01-for-0077-a01|0076-a01-for-0078-a0[12]|'
                               r'0079-a01-for-0081-a01|0080-a01-for-0082-a01|'
                               r'0087-a01-for-0089-a01|0088-a02-for-0090-a01|'
                               r'0089-a01-for-0091-a01|0090-a01-for-0092-a01|'
                               r'0091-a01-for-0093-a01|0092-a01-for-0094-a01|'
                               r'0091-a01-for-0095-a01|0092-a01-for-0096-a01|'
                               r'0095-a01-for-0095-a02|0096-a01-for-0096-a02|'
                               r'0091-a01-for-0097-a01|'
                               r'0097-a01-for-0097-a02|0098-a01-for-0098-a02|'
                               r'0097-a01-for-0101-a01|0098-a01-for-0102-a01|'
                               r'0101-a01-for-0101-a02|0102-a01-for-0102-a02|'
                               r'0101-a02-for-0103-a01|0102-a02-for-0104-a01|'
                               r'0107-a01-for-0109-a0[12]|0108-a01-for-011[02]-a01|0109-a02-for-0111-a01|0111-a01-for-0113-a01|'
                               r'0113-a01-for-0115-a01|0114-a01-for-0116-a01|0117-a01-for-0119-a01|0118-a01-for-0120-a01|'
                               r'0119-a01-for-0123-a01|'
                               r'0123-a01-for-0125-a01|0124-a01-for-0126-a01|'
                               r'0139-a01-for-0141-a01|0140-a01-for-0142-a01|'
                               r'0141-a01-for-0143-a01|0142-a01-for-0144-a01|'
                               r'0143-a01-for-0145-a01|0144-a01-for-0146-a01|'
                               r'0145-a01-for-0147-a01|'
                               r'0146-a01-for-0148-a01|0147-a01-for-0149-a01|'
                               r'0148-a01-for-0150-a0[12]|0149-a01-for-0151-a0[12]|'
                               r'0156-a01-for-0158-a01|'
                               r'0157-a01-for-0159-a01|0160-a01-for-0162-a01|'
                               r'0162-a01-for-0164-a01|'
                               r'0163-a01-for-0165-a01|0166-a01-for-0168-a01|'
                               r'0168-a01-for-0170-a01|'
                               r'0165-a01-for-0167-a01|'
                               r'0167-a01-for-0169-a01|0170-a01-for-0172-a01|'
                               r'0181-a01-for-0183-a01|0184-a01-for-0186-a01|'
                               r'0183-a01-for-0185-a01|0186-a01-for-0188-a01|'
                               r'0185-a01-for-0187-a01|0188-a01-for-0190-a01|'
                               r'0187-a01-for-0189-a01|0190-a01-for-0192-a01|'
                               r'0192-a01-for-0194-a01|'
                               r'0195-a01-for-0197-a01|'
                               r'0197-a01-for-0199-a01|'
                               r'0199-a01-for-0201-a01|'
                               r'0201-a01-for-0203-a01|0202-a01-for-0204-a01|'
                               r'0203-a01-for-0205-a01|0204-a01-for-0206-a01|'
                               r'0203-a01-for-0207-a01|0206-a01-for-0208-a01|'
                               r'0207-a01-for-0209-a01|0208-a01-for-0210-a01|'
                               r'0207-a01-for-0211-a01|0208-a01-for-0212-a01|'
                               r'0211-a01-for-0213-a01|0212-a01-for-0214-a01|'
                               r'0211-a01-for-0215-a01|0212-a01-for-0216-a01|'
                               r'0211-a01-for-0217-a01|0212-a01-for-0218-a01|'
                               r'0235-a02-for-0237-a01|0238-a02-for-0240-a01|'
                               r'0237-a01-for-0239-a01|0240-a01-for-0242-a01|0261-a01-for-026[35]-a01|0265-a01-for-0267-a01|0268-a01-for-0270-a01|0267-a01-for-0269-a01|0270-a01-for-0272-a01|0269-a01-for-0271-a01|0272-a01-for-0274-a01|0274-a01-for-0276-a01|0271-a01-for-0273-a01|0276-a01-for-0278-a01|0276-a01-for-0280-a0[12]|0273-a01-for-0275-a0[12]|0275-a02-for-027[79]-a01|0279-a01-for-0281-a01|0281-a01-for-0283-a01|0280-a02-for-0282-a01|0282-a01-for-0284-a0[123]|0284-a03-for-0286-a0[12]|0283-a01-for-0285-a01|0285-a01-for-0287-a01|0287-a01-for-0289-a0[12]|0286-a02-for-0288-a01|0288-a01-for-0290-a01|0290-a01-for-0292-a01|0292-a01-for-029[46]-a01|0296-a01-for-0298-a01|0296-a01-for-030[02]-a01|0302-a01-for-0304-a01|0289-a02-for-0291-a01|0291-a01-for-0293-a01|0293-a01-for-0295-a01|'
                               r'0295-a01-for-0297-a01|0297-a01-for-0299-a01|0299-a01-for-0301-a01|'
                               r'0304-a01-for-0306-a01|0306-a01-for-0308-a01|0308-a01-for-0310-a01|0310-a01-for-0312-a01|'
                               r'\d{4,}-a01-auto-for-\d{4,}-a01)\.json')
PERIODIC_SOURCE = re.compile(rf'output/atlas-branches/review-slots/{RUN}-step-\d{{6,}}-for-\d{{4,}}-a\d{{2,}}\.json')
FINAL_REQUESTS = ('output/atlas-continuations/atlas-demo0047-a03/operator-close.json',
                  'output/atlas-continuations/atlas-demo0048-a02/operator-close.json')
TERMINAL_SELECTIONS = ('output/atlas-continuations/atlas-demo0050-a01/operator-select-terminal.json',
                       'output/atlas-continuations/atlas-demo0050-a01/operator-select-terminal-0052-a02.json',
                       'output/atlas-continuations/atlas-demo0049-a01/operator-select-terminal-0051-a01.json',
                       'output/atlas-continuations/atlas-demo0051-a01/operator-select-terminal-0053-a01.json',
                       'output/atlas-continuations/atlas-demo0052-a02/operator-select-terminal-0054-a01.json',
                       'output/atlas-continuations/atlas-demo0053-a01/operator-select-terminal-0055-a01.json',
                       'output/atlas-continuations/atlas-demo0054-a01/operator-select-terminal-0056-a01.json',
                       'output/atlas-continuations/atlas-demo0055-a01/operator-select-terminal-0057-a01.json',
                       'output/atlas-continuations/atlas-demo0056-a01/operator-select-terminal-0058-a01.json',
                       'output/atlas-continuations/atlas-demo0057-a01/operator-select-terminal-0059-a01.json',
                       'output/atlas-continuations/atlas-demo0058-a01/operator-select-terminal-0060-a01.json',
                       'output/atlas-continuations/atlas-demo0057-a01/operator-select-terminal-0059-a03.json',
                       'output/atlas-continuations/atlas-demo0058-a01/operator-select-terminal-0060-a03.json',
                       'output/atlas-continuations/atlas-demo0057-a01/operator-select-terminal-0059-a04.json',
                       'output/atlas-continuations/atlas-demo0058-a01/operator-select-terminal-0060-a04.json',
                       'output/atlas-continuations/atlas-demo0057-a01/operator-select-terminal-0059-a05.json',
                       'output/atlas-continuations/atlas-demo0058-a01/operator-select-terminal-0060-a05.json',
                       'output/atlas-continuations/atlas-demo0059-a05/operator-select-terminal-0061-a01.json',
                       'output/atlas-continuations/atlas-demo0060-a05/operator-select-terminal-0062-a01.json',
                       'output/atlas-continuations/atlas-demo0061-a01/operator-select-terminal-0063-a01.json',
                       'output/atlas-continuations/atlas-demo0062-a01/operator-select-terminal-0064-a01.json',
                       'output/atlas-continuations/atlas-demo0063-a01/operator-select-terminal-0065-a01.json',
                       'output/atlas-continuations/atlas-demo0064-a01/operator-select-terminal-0066-a01.json',
                       'output/atlas-continuations/atlas-demo0063-a01/operator-select-terminal-0065-a02.json',
                       'output/atlas-continuations/atlas-demo0064-a01/operator-select-terminal-0066-a02.json',
                       'output/atlas-continuations/atlas-demo0065-a02/operator-select-terminal-0067-a01.json',
                       'output/atlas-continuations/atlas-demo0066-a02/operator-select-terminal-0068-a01.json',
                       'output/atlas-continuations/atlas-demo0065-a02/operator-select-terminal-0067-a02.json',
                       'output/atlas-continuations/atlas-demo0066-a02/operator-select-terminal-0068-a02.json',
                       'output/atlas-continuations/atlas-demo0067-a02/operator-select-terminal-0069-a01.json',
                       'output/atlas-continuations/atlas-demo0068-a02/operator-select-terminal-0070-a01.json',
                       'output/atlas-continuations/atlas-demo0073-a01/operator-select-terminal-0075-a01.json',
                       'output/atlas-continuations/atlas-demo0074-a01/operator-select-terminal-0076-a01.json',
                       'output/atlas-continuations/atlas-demo0075-a01/operator-select-terminal-0077-a01.json',
                       'output/atlas-continuations/atlas-demo0076-a01/operator-select-terminal-0078-a01.json',
                       'output/atlas-continuations/atlas-demo0076-a01/operator-select-terminal-0078-a02.json',
                       'output/atlas-continuations/atlas-demo0079-a01/operator-select-terminal-0081-a01.json',
                       'output/atlas-continuations/atlas-demo0080-a01/operator-select-terminal-0082-a01.json',
                       'output/atlas-continuations/atlas-demo0087-a01/operator-select-terminal-0089-a01.json',
                       'output/atlas-continuations/atlas-demo0088-a02/operator-select-terminal-0090-a01.json',
                       'output/atlas-continuations/atlas-demo0089-a01/operator-select-terminal-0091-a01.json',
                       'output/atlas-continuations/atlas-demo0090-a01/operator-select-terminal-0092-a01.json',
                       'output/atlas-continuations/atlas-demo0091-a01/operator-select-terminal-0093-a01.json',
                       'output/atlas-continuations/atlas-demo0092-a01/operator-select-terminal-0094-a01.json',
                       'output/atlas-continuations/atlas-demo0091-a01/operator-select-terminal-0095-a01.json',
                       'output/atlas-continuations/atlas-demo0092-a01/operator-select-terminal-0096-a01.json',
                       'output/atlas-continuations/atlas-demo0095-a01/operator-select-terminal-0095-a02.json',
                       'output/atlas-continuations/atlas-demo0096-a01/operator-select-terminal-0096-a02.json',
                       'output/atlas-continuations/atlas-demo0091-a01/operator-select-terminal-0097-a01.json',
                       'output/atlas-continuations/atlas-demo0097-a01/operator-select-terminal-0097-a02.json',
                       'output/atlas-continuations/atlas-demo0098-a01/operator-select-terminal-0098-a02.json',
                       'output/atlas-continuations/atlas-demo0097-a01/operator-select-terminal-0101-a01.json',
                       'output/atlas-continuations/atlas-demo0098-a01/operator-select-terminal-0102-a01.json',
                       'output/atlas-continuations/atlas-demo0101-a01/operator-select-terminal-0101-a02.json',
                       'output/atlas-continuations/atlas-demo0102-a01/operator-select-terminal-0102-a02.json',
                       'output/atlas-continuations/atlas-demo0101-a02/operator-select-terminal-0103-a01.json',
                       'output/atlas-continuations/atlas-demo0102-a02/operator-select-terminal-0104-a01.json',
                       'output/atlas-continuations/atlas-demo0107-a01/operator-select-terminal-0109-a01.json',
                       'output/atlas-continuations/atlas-demo0107-a01/operator-select-terminal-0109-a02.json',
                       'output/atlas-continuations/atlas-demo0108-a01/operator-select-terminal-0110-a01.json',
                       'output/atlas-continuations/atlas-demo0109-a02/operator-select-terminal-0111-a01.json',
                       'output/atlas-continuations/atlas-demo0108-a01/operator-select-terminal-0112-a01.json',
                       'output/atlas-continuations/atlas-demo0111-a01/operator-select-terminal-0113-a01.json',
                       'output/atlas-continuations/atlas-demo0113-a01/operator-select-terminal-0115-a01.json',
                       'output/atlas-continuations/atlas-demo0114-a01/operator-select-terminal-0116-a01.json',
                       'output/atlas-continuations/atlas-demo0117-a01/operator-select-terminal-0119-a01.json',
                       'output/atlas-continuations/atlas-demo0118-a01/operator-select-terminal-0120-a01.json',
                       'output/atlas-continuations/atlas-demo0119-a01/operator-select-terminal-0123-a01.json',
                       'output/atlas-continuations/atlas-demo0123-a01/operator-select-terminal-0125-a01.json',
                       'output/atlas-continuations/atlas-demo0124-a01/operator-select-terminal-0126-a01.json',
                       'output/atlas-continuations/atlas-demo0139-a01/operator-select-terminal-0141-a01.json',
                       'output/atlas-continuations/atlas-demo0140-a01/operator-select-terminal-0142-a01.json',
                       'output/atlas-continuations/atlas-demo0141-a01/operator-select-terminal-0143-a01.json',
                       'output/atlas-continuations/atlas-demo0142-a01/operator-select-terminal-0144-a01.json',
                       'output/atlas-continuations/atlas-demo0143-a01/operator-select-terminal-0145-a01.json',
                       'output/atlas-continuations/atlas-demo0144-a01/operator-select-terminal-0146-a01.json',
                       'output/atlas-continuations/atlas-demo0145-a01/operator-select-terminal-0147-a01.json',
                       'output/atlas-continuations/atlas-demo0146-a01/operator-select-terminal-0148-a01.json',
                       'output/atlas-continuations/atlas-demo0147-a01/operator-select-terminal-0149-a01.json',
                       'output/atlas-continuations/atlas-demo0148-a01/operator-select-terminal-0150-a01.json',
                       'output/atlas-continuations/atlas-demo0149-a01/operator-select-terminal-0151-a01.json',
                       'output/atlas-continuations/atlas-demo0148-a01/operator-select-terminal-0150-a02.json',
                       'output/atlas-continuations/atlas-demo0149-a01/operator-select-terminal-0151-a02.json',
                       'output/atlas-continuations/atlas-demo0156-a01/operator-select-terminal-0158-a01.json',
                       'output/atlas-continuations/atlas-demo0157-a01/operator-select-terminal-0159-a01.json',
                       'output/atlas-continuations/atlas-demo0160-a01/operator-select-terminal-0162-a01.json',
                       'output/atlas-continuations/atlas-demo0162-a01/operator-select-terminal-0164-a01.json',
                       'output/atlas-continuations/atlas-demo0163-a01/operator-select-terminal-0165-a01.json',
                       'output/atlas-continuations/atlas-demo0166-a01/operator-select-terminal-0168-a01.json',
                       'output/atlas-continuations/atlas-demo0168-a01/operator-select-terminal-0170-a01.json',
                       'output/atlas-continuations/atlas-demo0165-a01/operator-select-terminal-0167-a01.json',
                       'output/atlas-continuations/atlas-demo0170-a01/operator-select-terminal-0172-a01.json',
                       'output/atlas-continuations/atlas-demo0167-a01/operator-select-terminal-0169-a01.json',
                       'output/atlas-continuations/atlas-demo0181-a01/operator-select-terminal-0183-a01.json',
                       'output/atlas-continuations/atlas-demo0184-a01/operator-select-terminal-0186-a01.json',
                       'output/atlas-continuations/atlas-demo0183-a01/operator-select-terminal-0185-a01.json',
                       'output/atlas-continuations/atlas-demo0186-a01/operator-select-terminal-0188-a01.json',
                       'output/atlas-continuations/atlas-demo0185-a01/operator-select-terminal-0187-a01.json',
                       'output/atlas-continuations/atlas-demo0188-a01/operator-select-terminal-0190-a01.json',
                       'output/atlas-continuations/atlas-demo0187-a01/operator-select-terminal-0189-a01.json',
                       'output/atlas-continuations/atlas-demo0190-a01/operator-select-terminal-0192-a01.json',
                       'output/atlas-continuations/atlas-demo0192-a01/operator-select-terminal-0194-a01.json',
                       'output/atlas-continuations/atlas-demo0195-a01/operator-select-terminal-0197-a01.json',
                       'output/atlas-continuations/atlas-demo0197-a01/operator-select-terminal-0199-a01.json',
                       'output/atlas-continuations/atlas-demo0199-a01/operator-select-terminal-0201-a01.json',
                       'output/atlas-continuations/atlas-demo0201-a01/operator-select-terminal-0203-a01.json',
                       'output/atlas-continuations/atlas-demo0202-a01/operator-select-terminal-0204-a01.json',
                       'output/atlas-continuations/atlas-demo0203-a01/operator-select-terminal-0205-a01.json',
                       'output/atlas-continuations/atlas-demo0204-a01/operator-select-terminal-0206-a01.json',
                       'output/atlas-continuations/atlas-demo0203-a01/operator-select-terminal-0207-a01.json',
                       'output/atlas-continuations/atlas-demo0206-a01/operator-select-terminal-0208-a01.json',
                       'output/atlas-continuations/atlas-demo0207-a01/operator-select-terminal-0209-a01.json',
                       'output/atlas-continuations/atlas-demo0208-a01/operator-select-terminal-0210-a01.json',
                       'output/atlas-continuations/atlas-demo0207-a01/operator-select-terminal-0211-a01.json',
                       'output/atlas-continuations/atlas-demo0208-a01/operator-select-terminal-0212-a01.json',
                       'output/atlas-continuations/atlas-demo0211-a01/operator-select-terminal-0213-a01.json',
                       'output/atlas-continuations/atlas-demo0212-a01/operator-select-terminal-0214-a01.json',
                       'output/atlas-continuations/atlas-demo0211-a01/operator-select-terminal-0215-a01.json',
                       'output/atlas-continuations/atlas-demo0212-a01/operator-select-terminal-0216-a01.json',
                       'output/atlas-continuations/atlas-demo0211-a01/operator-select-terminal-0217-a01.json',
                       'output/atlas-continuations/atlas-demo0212-a01/operator-select-terminal-0218-a01.json')
ORBIT_SOURCE_97 = 'output/atlas-branches/continuity/atlas-demo0091-a01-for-0097-a01.json'
ORBIT_REUSED_START = 'output/atlas-branches/continuity/atlas-demo0091-a01-for-0095-a01.json'
OPERATOR_REVIEW_96 = 'output/atlas-continuations/atlas-demo0096-a01/operator-review-000040.json'
VERIFIED_APPROACH_DIR = 'output/atlas-branches/continuity/evidence-0095-a01'
VERIFIED_APPROACH_PAYLOAD = ('000000.jpg','000002.jpg','000004.jpg','after_settle.npz')
VERIFIED_APPROACH_MANIFEST = f'{VERIFIED_APPROACH_DIR}/manifest.json'
VERIFIED_APPROACH_FILES = (VERIFIED_APPROACH_MANIFEST,*(f'{VERIFIED_APPROACH_DIR}/{name}' for name in VERIFIED_APPROACH_PAYLOAD))
VERIFIED_APPROACH_REPORT = 'output/atlas-continuations/atlas-demo0095-a01/report.json'
ZERO_TERMINAL_ROLLOUTS = tuple(f'output/atlas-continuations/{run}/rollout'
                               for run in ('atlas-demo0053-a01','atlas-demo0054-a01','atlas-demo0160-a01','atlas-demo0163-a01',
                                           'atlas-demo0164-a01','atlas-demo0166-a01','atlas-demo0197-a01','atlas-demo0205-a01',
                                           'atlas-demo0235-a02','atlas-demo0238-a02'))
ZERO_TERMINAL_EVIDENCE = {'source_observation':'slot_reset/after_settle.npz','source_protocol':'operator.jsonl',
                          'source_capture':'capture.json','source_metadata':'run_metadata.json'}
ZERO_TERMINAL_EXTRAS = tuple(f'{rollout}/{ZERO_TERMINAL_EVIDENCE[k]}' for rollout in ZERO_TERMINAL_ROLLOUTS
                            for k in ('source_observation','source_protocol'))
TERMINAL = re.compile(rf'output/atlas-continuations/{RUN}/(?:terminal-slot\.json|'
                      r'rollout/checkpoints/terminal-(\d{6})/(?:receipt\.json|slot_terminal-\1\.npz))')
REVIEW_SLOT = re.compile(rf'output/atlas-continuations/{RUN}/rollout/checkpoints/'
                         r'review-(\d{6})/(?:receipt\.json|slot_review-\1\.npz)')
VISUAL_FEEDBACK = re.compile(r'output/atlas/visual-feedback/[0-9a-f]{64}/(?:record\.json|(?:before|reference|after)\.jpg)')
VISUAL_SKILL = re.compile(r'output/atlas/visual-skills/[0-9a-f]{64}\.json')
BRANCH_EVIDENCE = re.compile(rf'output/atlas-continuations/{RUN}/(?:prefix-progress\.json|prefix-actions\.npy|'
                             r'prefix-frames/\d{6,}\.jpg|end-(?:source|validation)\.json|'
                             r'end-validation/(?:restored|settled|hold-0[1-9])\.jpg|'
                             r'milestone-reviews/\d{6}/end-validation(?:\.json|/(?:restored|settled|hold-0[1-9])\.jpg)|'
                             r'rollout/checkpoints/branch-end-(\d{6})/(?:receipt\.json|slot_branch-end-\1\.npz))')
ORIGINAL_SLOT_DIR = 'output/collections/atlas-demo0026-a01/checkpoints/milestone-carried_to_hands-000203'
ORIGINAL_SLOT = ORIGINAL_SLOT_DIR + '/slot_milestone-carried_to_hands-000203.npz'
ORIGINAL_RECEIPT = ORIGINAL_SLOT_DIR + '/receipt.json'
RECONSTRUCTED_DIR = 'output/atlas-branches/reconstructed/35-terminal-000009'
FRONT_ORBIT_REPLAY_DIR = 'output/atlas-branches/reconstructed/171-step-000004'
FRONT_ORBIT_REPLAY_SOURCE = f'{FRONT_ORBIT_REPLAY_DIR}/source.json'
FRONT_ORBIT_REPLAY_RETRY = f'{FRONT_ORBIT_REPLAY_DIR}/source-for-0173-a02.json'
FRONT_ORBIT_REPLAY_SOURCES = (FRONT_ORBIT_REPLAY_SOURCE,FRONT_ORBIT_REPLAY_RETRY)
FRONT_ORBIT_STARTUP_LOG = 'output/atlas/runs/atlas-demo0173-a01/client.log'
FRONT_ORBIT_STARTUP_STATE = 'output/atlas-continuations/atlas-demo0173-a01/state.json'
CLOSE_APPROACH_STARTUP_LOGS = tuple(f'output/atlas/runs/{run}/client.log'
                                   for run in ('atlas-demo0209-a01','atlas-demo0210-a01'))
FRONT_ORBIT_REPLAY_FILES = {
    'recipe.json':'recipe_sha256','replayed.jpg':'frame_sha256','replay/run_metadata.json':'metadata_sha256',
    'replay/capture.json':'capture_sha256','replay/validation.json':'validation_sha256',
    'replay/policy.hdf5':'policy_sha256','replay/audit.hdf5':'audit_sha256',
}
FRONT_ORBIT_REPLAY_KEY = 'reconstructed-171-step-000004'
FRONT_ORBIT_REPLAY_SLOT = f'{FRONT_ORBIT_REPLAY_DIR}/replay/checkpoints/{FRONT_ORBIT_REPLAY_KEY}/slot_{FRONT_ORBIT_REPLAY_KEY}.npz'
FRONT_ORBIT_REPLAY_RECEIPT = (Path(FRONT_ORBIT_REPLAY_SLOT).parent/'receipt.json').as_posix()
FRONT_ORBIT_REPLAY_MEMBERS = frozenset((*FRONT_ORBIT_REPLAY_SOURCES,FRONT_ORBIT_REPLAY_SLOT,FRONT_ORBIT_REPLAY_RECEIPT,
                                       FRONT_ORBIT_STARTUP_LOG,FRONT_ORBIT_STARTUP_STATE,
                                       *(f'{FRONT_ORBIT_REPLAY_DIR}/{name}' for name in FRONT_ORBIT_REPLAY_FILES)))
GRASP_REPLAY_DIR = 'output/atlas-branches/reconstructed/234-step-000300'
GRASP_REPLAY_SOURCE = f'{GRASP_REPLAY_DIR}/source.json'
GRASP_REPLAY_ENTRY = f'{GRASP_REPLAY_DIR}/source-for-0238-a01.json'
GRASP_REPLAY_ENTRY_RETRY = f'{GRASP_REPLAY_DIR}/source-for-0238-a02.json'
GRASP_REPLAY_SOURCES = (GRASP_REPLAY_SOURCE,GRASP_REPLAY_ENTRY,GRASP_REPLAY_ENTRY_RETRY)
GRASP_REPLAY_KEY = 'reconstructed-234-step-000300'
GRASP_REPLAY_SLOT = f'{GRASP_REPLAY_DIR}/replay/checkpoints/{GRASP_REPLAY_KEY}/slot_{GRASP_REPLAY_KEY}.npz'
REPLAY_FRAMES = ('replayed.jpg','restored.jpg','settled.jpg')
REPLAY_PHASES = ('replay','cold')
REPLAY_CAPTURES = {
    'validation.json':'validation_sha256','policy.hdf5':'policy_sha256','audit.hdf5':'audit_sha256'
}
RELEASE_REPLAY_DIR = 'output/atlas-branches/reconstructed/243-step-000060'
RELEASE_REPLAY_SOURCE = f'{RELEASE_REPLAY_DIR}/source.json'
RELEASE_REPLAY_KEY = 'reconstructed-243-step-000060'
RELEASE_REPLAY_SLOT = f'{RELEASE_REPLAY_DIR}/replay/checkpoints/{RELEASE_REPLAY_KEY}/slot_{RELEASE_REPLAY_KEY}.npz'
RELEASE_COLD_KEY = 'verified-243-step-000060'
RELEASE_COLD_SLOT = f'{RELEASE_REPLAY_DIR}/cold/checkpoints/{RELEASE_COLD_KEY}/slot_{RELEASE_COLD_KEY}.npz'
RELEASE_ANCHOR_SLOT = 'output/atlas-continuations/atlas-demo0243-a01/rollout/checkpoints/review-000040/slot_review-000040.npz'
LOWER_REPLAY_DIR = 'output/atlas-branches/reconstructed/256-step-000020'
LOWER_REPLAY_SOURCE = f'{LOWER_REPLAY_DIR}/source.json'
LOWER_REPLAY_KEY = 'reconstructed-256-step-000020'
LOWER_REPLAY_SLOT = f'{LOWER_REPLAY_DIR}/replay/checkpoints/{LOWER_REPLAY_KEY}/slot_{LOWER_REPLAY_KEY}.npz'
LOWER_COLD_KEY = 'verified-256-step-000020'
LOWER_COLD_SLOT = f'{LOWER_REPLAY_DIR}/cold/checkpoints/{LOWER_COLD_KEY}/slot_{LOWER_COLD_KEY}.npz'
LOWER_ANCHOR_SLOT = 'output/atlas-continuations/atlas-demo0250-a01/rollout/checkpoints/review-000120/slot_review-000120.npz'
NATIVE_REPLAY_SLOTS = {
    GRASP_REPLAY_SOURCE:GRASP_REPLAY_SLOT, RELEASE_REPLAY_SOURCE:RELEASE_REPLAY_SLOT,
    LOWER_REPLAY_SOURCE:LOWER_REPLAY_SLOT,
}
REPLAY_RESTORE_CHECKPOINTS = {
    RELEASE_REPLAY_SOURCE:(RELEASE_COLD_SLOT,RELEASE_ANCHOR_SLOT),
    LOWER_REPLAY_SOURCE:(LOWER_COLD_SLOT,LOWER_ANCHOR_SLOT),
}
REPLAY_SOURCES = (*FRONT_ORBIT_REPLAY_SOURCES,*GRASP_REPLAY_SOURCES,*REPLAY_RESTORE_CHECKPOINTS)
REPLAY_MEMBERS = frozenset((
    *GRASP_REPLAY_SOURCES,*REPLAY_RESTORE_CHECKPOINTS,
    *(member for slot in (*NATIVE_REPLAY_SLOTS.values(),RELEASE_COLD_SLOT,LOWER_COLD_SLOT)
      for member in (slot,(Path(slot).parent/'receipt.json').as_posix())),
    *(f'{directory}/{member}' for directory in (GRASP_REPLAY_DIR,RELEASE_REPLAY_DIR,LOWER_REPLAY_DIR)
      for member in ('recipe.json',*REPLAY_FRAMES)),
    *(f'{directory}/{phase}/{name}' for directory in (GRASP_REPLAY_DIR,RELEASE_REPLAY_DIR,LOWER_REPLAY_DIR)
      for phase in REPLAY_PHASES for name in ('run_metadata.json','capture.json',*REPLAY_CAPTURES)),
))
RECONSTRUCTED = re.compile(re.escape(RECONSTRUCTED_DIR) + r'/(?:source\.json|attempt-0[12]/(?:'
                           r'(?:recipe|report|prefix-progress)\.json|prefix-actions\.npy|'
                           r'(?:replayed|restored|settled)\.jpg|prefix-frames/\d{6}\.jpg|'
                           r'cold/(?:(?:policy|audit)\.hdf5|(?:run_metadata|capture|validation)\.json)|'
                           r'replay/checkpoints/reconstructed-35-end-000009/(?:receipt\.json|'
                           r'slot_reconstructed-35-end-000009\.npz)))')


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def safe(name):
    if name in ('', '.', '..') or Path(name).is_absolute() or '..' in Path(name).parts:
        raise ValueError(f'Invalid snapshot member {name}')
    if name.startswith('source/'):
        relative = name.removeprefix('source/')
        if relative == 'docs/active/atlas-official-route-1130.jpg':
            return True
        return SOURCE.fullmatch(relative) and (Path(relative).suffix in TEXT or relative == '.gitignore')
    return (FILES.fullmatch(name) or PRACTICE.fullmatch(name) or NEXT_PRACTICE.fullmatch(name)
            or CONTINUATION.fullmatch(name) or WINDOW_SAMPLES.fullmatch(name)
            or CANDIDATE_INDEX.fullmatch(name) or CANDIDATE_SLOT.fullmatch(name)
            or BRANCH_ROOT.fullmatch(name) or BRANCH_EVIDENCE.fullmatch(name) or TERMINAL.fullmatch(name)
            or REVIEW_SLOT.fullmatch(name)
            or RECONSTRUCTED.fullmatch(name) or name in FRONT_ORBIT_REPLAY_MEMBERS or name in REPLAY_MEMBERS
            or name in CLOSE_APPROACH_STARTUP_LOGS
            or VISUAL_FEEDBACK.fullmatch(name) or VISUAL_SKILL.fullmatch(name)
            or POSTHOC_DRAW.fullmatch(name) or name in SPAN_MEMBERS or name in RECORDED_TERMINALS
            or CONTINUITY_SOURCE.fullmatch(name) or PERIODIC_SOURCE.fullmatch(name)
            or name in FINAL_REQUESTS or name in TERMINAL_SELECTIONS
            or name in ZERO_TERMINAL_EXTRAS or name in VERIFIED_APPROACH_FILES or name == OPERATOR_REVIEW_96
            or name in (ORIGINAL_SLOT, ORIGINAL_RECEIPT))


def terminal_members(root, run_id, record):
    """Return independently hashed local restart evidence, including genuine step-zero exits."""
    if (not re.fullmatch(RUN,run_id) or record.get('schema') != 'phyrc-atlas-terminal-slot-v1'
            or record.get('run_id') != run_id or type(record.get('saved')) is not bool):
        raise ValueError(f'Invalid terminal slot record: {run_id}')
    if not record['saved']:
        return {}
    step = record.get('step')
    if type(step) is not int or not 0 <= step <= 999999 or record.get('physically_verified_end') is not False:
        raise ValueError(f'Invalid terminal slot boundary: {run_id}')
    folder = Path('output/atlas-continuations')/run_id
    key = f'terminal-{step:06d}'
    directory = folder/'rollout/checkpoints'/key
    slot = directory/f'slot_{key}.npz'
    receipt = directory/'receipt.json'
    frame = folder/'frames'/f'{step:06d}.jpg'
    if record.get('slot_path') != slot.relative_to('output').as_posix():
        raise ValueError(f'Terminal slot path differs: {run_id}')
    members = {slot.as_posix():record.get('sha256'), receipt.as_posix():record.get('receipt_sha256'),
               frame.as_posix():record.get('frame_sha256')}
    for name, expected in members.items():
        path = root/name
        if path.resolve() != path or not path.is_file() or digest(path) != expected:
            raise ValueError(f'Terminal slot evidence differs: {name}')
    held = json.loads((root/receipt).read_bytes())
    if (held.get('schema') != 'phyrc-held-checkpoint-v1' or held.get('key') != key
            or held.get('run_id') != run_id or not record.get('source_group')
            or held.get('source_group') != record['source_group'] or held.get('observation_step') != step
            or held.get('episode_tick') != step * 12
            or held.get('slot_path') != '/' + slot.as_posix() or held.get('slot_sha256') != members[slot.as_posix()]
            or held.get('slot_bytes') != (root/slot).stat().st_size or not math.isfinite(record['simulation_time_s'])
            or held.get('world_time_s') != held.get('simulation_time_s')
            or held.get('simulation_time_s') != record['simulation_time_s']):
        raise ValueError(f'Terminal checkpoint receipt differs: {run_id}')
    return members


def periodic_review_members(root, report_path, report):
    slots=report.get('review_slots',[])
    reconstructed=report.get('reconstructed_lower_slot')
    if not slots and not reconstructed and report.get('save_review_slots') is not True:
        return {}
    from participant.ops.atlas_branch import review_slot_members

    run_id=report['run_id']
    cadence=report.get('review_every_transitions')
    limit=report.get('max_transitions')
    offset=report.get('display_step_offset',0)
    origin=report.get('lower_review_origin',0)
    if (not re.fullmatch(RUN,run_id) or report_path!=f'output/atlas-continuations/{run_id}/report.json'
            or type(cadence) is not int or cadence<=0 or (limit is not None and type(limit) is not int)
            or type(offset) is not int or offset<0
            or type(origin) is not int or origin not in (0,4)
            or origin and (offset or run_id!='atlas-demo0112-a01' or cadence!=40)
            or report.get('r0_autonomous_review') is True and cadence!=40
            or offset and report.get('r0_autonomous_review') is not True
            or report.get('save_review_slots') is not True):
        raise ValueError('Invalid periodic checkpoint schedule')
    end=report['acknowledged_steps'] if limit is None else min(report['acknowledged_steps'],limit-1)
    expected=list(range(origin+cadence-offset%cadence,end+1,cadence))
    capped=(limit is not None and report.get('status')=='budget_exhausted' and report.get('closure_reason')=='operator_transition_limit'
            and report.get('acknowledged_steps')==limit)
    observed=[slot['step'] for slot in slots]
    extras=set()
    if report.get('source_r1_release_retract_face') is True:
        from participant.ops import atlas_r1_release_retract_face as motion

        resume_open=report.get('source_r1_release_retract_face_resume_open') is True
        release=motion.STEPS+motion.RELEASE_SETTLE
        if not resume_open and end>=release:
            extras.add(release)
        recovery=report.get('r1_release_retract_face_clearance_recovery_step')
        if recovery is not None:
            if not resume_open or type(recovery) is not int or not 0<recovery<=end or recovery%4:
                raise ValueError(f'Invalid R1 clearance recovery checkpoint: {run_id}')
            extras.add(recovery)
        if report.get('closure_reason')=='r1_release_retract_face_alignment_reached':
            extras.add(end)
    if report.get('source_r1_release_r0_back') is True:
        from participant.ops import atlas_shared_forward_held as motion

        release=motion.STEPS+motion.RELEASE_SETTLE
        if end>=release:
            extras.add(release)
        verified=report.get('r1_release_r0_back_release_verified_step')
        if verified is not None and (type(verified) is not int or verified!=release or release not in observed):
            raise ValueError(f'R1 release checkpoint is missing or changed: {run_id}')
    if (report.get('source_r1_frontal_face') is True
            and report.get('status')=='completed'
            and report.get('closure_reason')=='r1_frontal_face_alignment_reached'):
        extras.add(end)
    if report.get('source_r1_frontal_face') is True and report.get('closure_reason')=='r1_frontal_face_alignment_reached':
        extras.add(end)
    scheduled=[step for step in observed if step not in extras or step in expected]
    if observed!=sorted(set(observed)) or scheduled!=(expected if capped else expected[:len(scheduled)]):
        raise ValueError(f'Periodic checkpoint order differs: {run_id}')
    if (reconstructed and (origin!=4 or reconstructed.get('step')!=4 or end<4)
            or origin and end>origin and not reconstructed):
        raise ValueError(f'Reconstructed descent checkpoint differs: {run_id}')
    members={}
    for slot in ([reconstructed] if reconstructed else []) + slots:
        evidence=review_slot_members(root/'output',run_id,report['source_group'],slot)
        members.update({path.relative_to(root).as_posix():digest for path,digest in evidence.items()})
    return members


def verify_periodic_review_slots(root, files):
    for name in files:
        if not name.endswith('/report.json') or not CONTINUATION.fullmatch(name):
            continue
        report=json.loads((root/name).read_bytes())
        members=periodic_review_members(root,name,report)
        if any(files.get(path,{}).get('sha256')!=digest for path,digest in members.items()):
            raise ValueError(f'Periodic checkpoint evidence is missing from the snapshot: {name}')


def verify_approach_evidence(root, files):
    report_path = root/VERIFIED_APPROACH_REPORT
    proof = (json.loads(report_path.read_bytes()).get('verified_approach_evidence')
             if VERIFIED_APPROACH_REPORT in files else None)
    if not proof and not any(name in files for name in VERIFIED_APPROACH_FILES):
        return
    if any(name not in files for name in VERIFIED_APPROACH_FILES):
        raise ValueError('Verified approach evidence is missing from the snapshot')
    manifest = json.loads((root/VERIFIED_APPROACH_MANIFEST).read_bytes())
    payload = manifest.get('files')
    if (manifest.get('schema') != 'phyrc.atlas.verified-approach.v1' or manifest.get('run_id') != 'atlas-demo0095-a01'
            or manifest.get('source_run') != 'atlas-demo0091-a01' or not isinstance(payload,dict)
            or set(payload) != set(VERIFIED_APPROACH_PAYLOAD)
            or any(files[f'{VERIFIED_APPROACH_DIR}/{name}']['sha256'] != sha for name,sha in payload.items())
            or proof and (proof.get('evidence_manifest_sha256') != files[VERIFIED_APPROACH_MANIFEST]['sha256']
                          or proof.get('source_slot_sha256') != manifest.get('source_slot_sha256'))):
        raise ValueError('Verified approach evidence differs from the snapshot or the recorded action')


def verify_operator_review_96(root, files):
    if OPERATOR_REVIEW_96 not in files:
        return
    review=json.loads((root/OPERATOR_REVIEW_96).read_bytes())
    frames=review.get('frames')
    directory=Path(OPERATOR_REVIEW_96).parent/'frames'
    if (review.get('run_id')!='atlas-demo0096-a01' or review.get('displayed_step')!=40
            or not isinstance(frames,dict) or set(frames)!={'000036.jpg','000040.jpg'}
            or any(files.get((directory/name).as_posix(),{}).get('sha256')!=sha for name,sha in frames.items())):
        raise ValueError('The step-40 operator review differs from its exact camera evidence')


def private_info(revision=None):
    info = API.dataset_info(REPO, revision=revision, expand=['private', 'sha'])
    if info.private is not True:
        raise ValueError('Private dataset required for Atlas snapshots')
    return info


def verify_visual_feedback(root,files):
    from participant.ops.atlas_visual_feedback import validate_record
    for name, entry in files.items():
        if name.endswith('/record.json') and VISUAL_FEEDBACK.fullmatch(name):
            path = root/name
            if digest(path) != entry['sha256']:
                raise ValueError('Archived visual feedback record digest differs')
            record = validate_record(path.parent)
            for image in record['images'].values():
                photo = (path.parent/image['file']).relative_to(root).as_posix()
                if files.get(photo,{}).get('sha256') != image['sha256']:
                    raise ValueError('Visual feedback photo missing from snapshot')
            if record.get('supersedes'):
                prior = path.parent.parent/record['supersedes']/'record.json'
                if prior.relative_to(root).as_posix() not in files:
                    raise ValueError('Superseded visual feedback missing from snapshot')
        elif VISUAL_SKILL.fullmatch(name):
            if digest(root/name) != entry['sha256']:
                raise ValueError('Archived visual skill card digest differs')
            from participant.ops.atlas_visual_skills import validated_card
            card = validated_card(root/'output',root/name)
            if files.get('output/'+card['frame'],{}).get('sha256') != card['frame_sha256']:
                raise ValueError('Visual skill example frame missing from snapshot')
            if card['kind'] == 'human_observation':
                source = f"output/atlas/visual-feedback/{card['evidence_id']}/record.json"
                if source not in files:
                    raise ValueError('Visual skill operator observation missing from snapshot')
            else:
                source = f"output/atlas-continuations/{card['run_id']}/actions.json"
                if files.get(source,{}).get('sha256') != card['evidence_id']:
                    raise ValueError('Visual skill action evidence differs')


def verify_posthoc_draw(root):
    folder = root/POSTHOC_DRAW_DIR
    if not (folder/'review.json').is_file():
        return
    inputs = json.loads((folder/'inputs.json').read_bytes())
    review = json.loads((folder/'review.json').read_bytes())
    original = root/'output/atlas-continuations/atlas-demo0043-a01'
    if (inputs.get('schema') != 'phyrc-independent-forearm-audit-v1' or inputs.get('run_id') != original.name
            or [inputs.get(k) for k in ('step_before','step_immediate','step_settled')] != [10,14,16]
            or inputs.get('simulation_started') is not False or inputs.get('official_evaluation') is not False
            or inputs.get('source_report_sha256') != digest(original/'report.json')
            or inputs.get('actions_sha256') != digest(original/'actions.json') or review.get('status') != 'reviewed'
            or any(review.get(k) != v for k,v in inputs.items()) or len(inputs.get('frames',[])) != 3):
        raise ValueError('Independent review provenance differs from original Atlas 43 receipts')
    for step, image in zip((10,14,16),inputs['frames'],strict=True):
        path = original/'frames'/f'{step:06d}.jpg'
        name = f'frame-{step:06d}.jpg'
        if (image != dict(step=step,file=name,sha256=digest(path),original_file=path.relative_to(root/'output').as_posix())
                or digest(folder/name) != image['sha256']):
            raise ValueError('Independent review camera differs from original Atlas 43 evidence')


def span_evidence(root, files=None):
    """Return completed image-only audits linked to the physical action and the four native frames."""
    members = []
    for directory, names in SPAN_AUDITS.items():
        folder = root/directory
        if files is not None:
            present = [f'{directory}/{name}' in files for name in names]
            if not any(present):
                continue
            if not all(present):
                raise ValueError('Incomplete snapshot of full-span audit')
        elif not (folder/'review.json').is_file() or not (folder/'white-stripe-check.json').is_file():
            continue
        run_id = folder.parent.name
        steps = SPAN_CASES[run_id]
        original = root/'output/atlas-continuations'/run_id
        inputs_path = folder/'inputs.json'
        inputs = json.loads(inputs_path.read_bytes())
        review = json.loads((folder/'review.json').read_bytes())
        stripe = json.loads((folder/'white-stripe-check.json').read_bytes())
        actions = json.loads((original/'actions.json').read_bytes())
        selected = [a for a in actions if [a.get(k) for k in ('start_step','action_end_step','settled_step')] == list(steps[1:])]
        if (len(selected) != 1 or selected[0].get('decision',{}).get('purpose') != 'draw_elbowward'
                or inputs.get('schema') != 'phyrc-independent-full-span-wrist-audit-v1'
                or inputs.get('run_id') != run_id or inputs.get('registered_step') != steps[0]
                or inputs.get('command_boundaries') != list(steps[1:]) or inputs.get('side') != selected[0]['decision'].get('side')
                or any(inputs.get(k) is not False for k in ('simulation_started','official_evaluation','user_observations_supplied'))
                or any(review.get(k) != v for k,v in inputs.items()) or review.get('status') != 'reviewed'
                or not isinstance(review.get('verdict'),dict) or stripe.get('steps') != list(steps)
                or stripe.get('run') != int(run_id.split('-')[1][4:]) or stripe.get('camera') != 'robot_1_head'
                or set(stripe.get('sides',{})) != {'image_left','image_right'}
                or any([row.get('step') for row in side] != list(steps) for side in stripe['sides'].values())
                or stripe.get('input_sha256') != digest(inputs_path)
                or len(inputs.get('frames',[])) != len(steps)):
            raise ValueError(f'Full-span audit provenance differs: {run_id}')
        command = (json.dumps(selected[0]['applied_action'],sort_keys=True,separators=(',',':'))+'\n').encode()
        if hashlib.sha256(command).hexdigest() != inputs.get('immutable_action_sha256'):
            raise ValueError(f'Full-span audited command differs: {run_id}')
        for step,image in zip(steps,inputs['frames'],strict=True):
            path = original/'frames'/f'{step:06d}.jpg'
            name = f'frame-{step:06d}.jpg'
            if (image != dict(step=step,file=name,sha256=digest(path),original_file=path.relative_to(root/'output').as_posix())
                    or digest(folder/name) != image['sha256']
                    or (files is not None and files.get(path.relative_to(root).as_posix(),{}).get('sha256') != image['sha256'])):
                raise ValueError(f'Full-span camera differs: {run_id} {step}')
        for name in names:
            path = folder/name
            if files is not None and digest(path) != files[f'{directory}/{name}']['sha256']:
                raise ValueError(f'Full-span snapshot digest differs: {name}')
            members.append(path)
    return members


def verify_stripe_members(root, files):
    for name in files:
        if not ((name.endswith('/end-source.json') and BRANCH_EVIDENCE.fullmatch(name))
                or CONTINUITY_SOURCE.fullmatch(name) or PERIODIC_SOURCE.fullmatch(name)
                or name in FRONT_ORBIT_REPLAY_SOURCES or name in REPLAY_RESTORE_CHECKPOINTS):
            continue
        source = json.loads((root/name).read_bytes())
        landmarks = source.get('covered_white_stripes',{})
        if landmarks:
            from participant.ops.atlas_branch_source import stripe_frames
            for side,frame in stripe_frames(root/'output',landmarks).items():
                if files.get(frame.relative_to(root).as_posix(),{}).get('sha256') != landmarks[side]['sha256']:
                    raise ValueError('White stripe reference is missing from the pinned snapshot')


def replay_checkpoint_evidence(checkpoint, slot):
    if checkpoint.get('slot_path')!='/' + slot:
        raise ValueError('Reconstructed source differs from its native checkpoint')
    return {slot:checkpoint['slot_sha256'], (Path(slot).parent/'receipt.json').as_posix():checkpoint['slot_receipt_sha256']}


def native_replay_evidence(source, directory, slot):
    if source.get('reconstructed_source') is not True:
        raise ValueError('Reconstructed source lacks its native replay checkpoint')
    proof = source['source_reconstruction']
    members = {
        **replay_checkpoint_evidence(source,slot),
        f'{directory}/recipe.json':proof['recipe_sha256'],
        **{f'{directory}/{name}':proof['frames_sha256'][name] for name in REPLAY_FRAMES},
    }
    for phase in REPLAY_PHASES:
        path = f'{directory}/{phase}'
        members[f'{path}/run_metadata.json'] = proof['metadata_sha256'][phase]
        members[f'{path}/capture.json'] = proof['capture_sha256'][phase]
        members.update({f'{path}/{name}':proof[f'{phase}_qc'][field] for name,field in REPLAY_CAPTURES.items()})
    return members


def verify_recorded_sources(root, files, ledger_path):
    """Every assigned continuity source must restore its precise terminal and any earlier proved gain."""
    from participant.ops import atlas_branch_campaign as campaign
    from participant.ops.atlas_branch_source import read_source
    from participant.ops.atlas_branch_campaign import (R0_CLOCKWISE_REAR_RELEASE_SOURCES, R0_REAR_ORBIT_RESTART_SOURCES,
                                                       R1_CLOSE_APPROACH_SOURCES, SHARED_FORWARD_HELD_SOURCES)
    from participant.ops.atlas_recorded_terminal import operator_close_request
    for name in FINAL_REQUESTS:
        if name not in files:
            continue
        path = root/name
        if path.resolve() != path or digest(path) != files[name]['sha256']:
            raise ValueError('Final-action request differs from the pinned snapshot')
        request = operator_close_request(path.parent)
        if request['status'] == 'acknowledged':
            frame = path.parent/'frames'/f"{request['target_step']:06d}.jpg"
            if (files.get(frame.relative_to(root).as_posix(),{}).get('sha256') != request['frame_sha256']
                    or frame.resolve() != frame or digest(frame) != request['frame_sha256']):
                raise ValueError('Final-action acknowledged frame is missing or changed')
    if ledger_path.is_file():
        ledger = json.loads(ledger_path.read_bytes())
        for row in (*ledger.get('lanes',[]), *ledger.get('completed',[])):
            name = 'output/' + (row.get('branch_source') or '')
            if name.startswith(('output/atlas-branches/continuity/','output/atlas-branches/review-slots/')) or name in REPLAY_SOURCES:
                pin = files.get(name,{}).get('sha256')
                if (not (CONTINUITY_SOURCE.fullmatch(name) or PERIODIC_SOURCE.fullmatch(name) or name in REPLAY_SOURCES)
                        or not pin or pin != row.get('source_identity_sha256')):
                    raise ValueError('Campaign continuity source is missing or differs from its pinned identity')
    for name,entry in files.items():
        if name not in RECORDED_TERMINALS and not (
                CONTINUITY_SOURCE.fullmatch(name) or PERIODIC_SOURCE.fullmatch(name) or name in REPLAY_SOURCES):
            continue
        recorded = root/name
        if recorded.resolve() != recorded or digest(recorded) != entry['sha256']:
            raise ValueError(f'Recorded terminal descriptor differs: {recorded.name}')
        selected = read_source(recorded)
        slot = Path(selected['slot_path'].removeprefix('/'))
        folder = f"output/atlas-continuations/{selected['source_run']}"
        evidence = {
            slot.as_posix():selected['slot_sha256'],
            (slot.parent/'receipt.json').as_posix():selected['slot_receipt_sha256'],
            'output/'+selected['source_frame']:selected['source_frame_sha256'],
            'output/'+selected['parent_source']:selected['parent_source_sha256'],
            f'{folder}/report.json':selected['source_report_sha256'],
        }
        terminal_handoff = (selected.get('source_r1_counterclockwise_operator') is True
                            or selected.get('source_r0_back_r1_forward') is True
                            or selected.get('source_r1_release_r0_back') is True
                            or selected.get('source_r0_backward_lower') is True
                            or selected.get('source_r0_lower_only') is True
                            or selected.get('source_r0_orbit_lower') is True
                            or selected.get('source_r0_orbit_back_lower') is True
                            or selected.get('source_r0_local_backward') is True)
        if terminal_handoff or not (selected.get('periodic_source') or selected.get('reconstructed_source')):
            terminal = 'output/'+selected['terminal_record']
            if terminal_handoff and terminal != f'{folder}/terminal-slot.json':
                raise ValueError('Continuation source terminal belongs to a different donor')
            evidence[terminal] = selected['terminal_record_sha256']
        if name in FRONT_ORBIT_REPLAY_SOURCES:
            if slot.as_posix()!=FRONT_ORBIT_REPLAY_SLOT or selected.get('reconstructed_source') is not True:
                raise ValueError('Atlas 171 reconstruction is missing its canonical replay checkpoint')
            proof = selected['source_reconstruction']
            evidence.update({f'{FRONT_ORBIT_REPLAY_DIR}/{member}':proof[field]
                             for member,field in FRONT_ORBIT_REPLAY_FILES.items()})
        if name==FRONT_ORBIT_REPLAY_RETRY:
            startup = selected['source_startup_retry']
            evidence.update({FRONT_ORBIT_REPLAY_SOURCE:startup['original_descriptor_sha256'],
                             FRONT_ORBIT_STARTUP_STATE:startup['state_sha256'],
                             FRONT_ORBIT_STARTUP_LOG:startup['client_log_sha256']})
        if name in GRASP_REPLAY_SOURCES:
            evidence.update(native_replay_evidence(selected,GRASP_REPLAY_DIR,GRASP_REPLAY_SLOT))
        if name in REPLAY_RESTORE_CHECKPOINTS:
            directory = Path(name).parent.as_posix()
            cold_slot, anchor_slot = REPLAY_RESTORE_CHECKPOINTS[name]
            proof = selected['source_reconstruction']
            recipe = json.loads((root/directory/'recipe.json').read_bytes())
            evidence.update(native_replay_evidence(selected,directory,NATIVE_REPLAY_SLOTS[name]))
            evidence.update(replay_checkpoint_evidence(proof['cold_checkpoint'],cold_slot))
            anchor = dict(slot_path=recipe['source_slot'],slot_sha256=recipe['source_slot_sha256'],
                          slot_receipt_sha256=recipe['source_slot_receipt_sha256'])
            evidence.update(replay_checkpoint_evidence(anchor,anchor_slot))
        if selected.get('source_r1_front_grasp_base_entry') is True:
            reused = 'output/' + selected['source_reused_start']
            if not (reused==GRASP_REPLAY_SOURCE or PERIODIC_SOURCE.fullmatch(reused)):
                raise ValueError('The front-grasp entry requires an archived starting checkpoint')
            evidence[reused] = selected['source_reused_start_sha256']
        close_retry=R1_CLOSE_APPROACH_SOURCES.get(selected.get('target_run')) or {}
        if close_retry.get('close_approach_startup_predecessor'):
            startup=selected['source_startup_retry']
            previous=close_retry['previous']
            members=dict(original_descriptor='output/'+R1_CLOSE_APPROACH_SOURCES[previous]['path'],
                         state=f'output/atlas-continuations/{previous}/state.json',
                         client_log=f'output/atlas/runs/{previous}/client.log')
            if (startup.get('run_id')!=previous or name!='output/'+close_retry['path']
                    or members['client_log'] not in CLOSE_APPROACH_STARTUP_LOGS
                    or any('output/'+startup[key]!=path for key,path in members.items())):
                raise ValueError('R1 approach startup evidence belongs to a different source')
            evidence.update({path:startup[key+'_sha256'] for key,path in members.items()})
        if selected.get('zero_motion'):
            rollout=f'{folder}/rollout'
            if rollout not in ZERO_TERMINAL_ROLLOUTS:
                raise ValueError('Zero-terminal evidence belongs to a different run')
            for key, suffix in ZERO_TERMINAL_EVIDENCE.items():
                expected=f'{rollout}/{suffix}'
                if 'output/'+selected[key]!=expected:
                    raise ValueError('Zero-terminal evidence belongs to a different run')
                evidence[expected]=selected[f'{key}_sha256']
        else:
            evidence.update({f'{folder}/rollout/validation.json':selected['source_validation_sha256'],
                             f'{folder}/rollout/policy.hdf5':selected['source_policy_sha256'],
                             f'{folder}/rollout/audit.hdf5':selected['source_audit_sha256']})
        if 'source_actions_sha256' in selected:
            evidence[f'{folder}/actions.json'] = selected['source_actions_sha256']
        if selected.get('source_reconstruct_r0_lower') is True:
            reconstructed=selected['source_reconstruction']
            original='output/atlas-continuations/atlas-demo0110-a01'
            frame=f'{original}/frames/000004.jpg'
            if reconstructed.get('run_id')!='atlas-demo0110-a01' or reconstructed.get('step')!=4 or 'output/'+reconstructed.get('source_frame','')!=frame:
                raise ValueError('Reconstructed descent source differs from the recorded right boundary')
            evidence.update({f'{original}/report.json':reconstructed['report_sha256'],
                             f'{original}/actions.json':reconstructed['actions_sha256'],
                             f'{original}/rollout/policy.hdf5':reconstructed['policy_sha256'],
                             frame:reconstructed['frame_sha256']})
        if selected.get('operator_request'):
            request = 'output/' + selected['operator_request']
            if request != f'{folder}/operator-close.json' or request not in FINAL_REQUESTS:
                raise ValueError('Final-action request belongs to a different run')
            evidence[request] = selected['operator_request_sha256']
        if selected.get('operator_selection'):
            selection = 'output/' + selected['operator_selection']
            if selection not in TERMINAL_SELECTIONS or Path(selection).parent.as_posix() != folder:
                raise ValueError('Terminal selection belongs to a different run')
            evidence[selection] = selected['operator_selection_sha256']
        if selected.get('source_operator_visual_selection'):
            selection = f"output/atlas/visual-feedback/{selected['source_operator_visual_selection']}/record.json"
            if not VISUAL_FEEDBACK.fullmatch(selection):
                raise ValueError('Archived visual selection lacks its canonical record')
            evidence[selection] = selected['source_operator_visual_selection_sha256']
        if selected.get('source_operator_stop_note'):
            stop_note = f"output/atlas/visual-feedback/{selected['source_operator_stop_note']}/record.json"
            if not VISUAL_FEEDBACK.fullmatch(stop_note):
                raise ValueError('Archived operator stop lacks its canonical record')
            evidence[stop_note] = selected['source_operator_stop_note_sha256']
        if selected.get('source_prior_orbit_stop'):
            orbit=selected['source_prior_orbit_stop']
            target=selected.get('target_run')
            profile=R0_CLOCKWISE_REAR_RELEASE_SOURCES.get(target) or SHARED_FORWARD_HELD_SOURCES.get(target) or {}
            members={'output/'+path:pin for path,pin in orbit['evidence'].items()}
            if ((orbit.get('run_id'),orbit.get('step'),orbit.get('operator_note_id'))
                    !=(profile.get('previous'),profile.get('previous_terminal_step'),profile.get('previous_feedback_note_id'))
                    or any(not safe(path) for path in members)):
                raise ValueError('The archived R0 orbit stop belongs to a different lane or terminal')
            evidence.update(members)
        orbit_restart = selected.get('source_r0_rear_orbit_start_reuse') is True
        forward_restart = selected.get('source_r0_slow_forward_start_reuse') is True
        lower_repeat = selected.get('source_r0_lower_only_start_reuse') is True
        orbit_repeat = selected.get('source_r0_orbit_back_lower_start_reuse') is True
        if orbit_restart or forward_restart or lower_repeat or orbit_repeat:
            if lower_repeat:
                profiles, restart_key = campaign.R0_LOWER_ONLY_SOURCES, 'source_prior_lower_repeat_stop'
            elif orbit_repeat:
                profiles, restart_key = campaign.R0_ORBIT_BACK_LOWER_SOURCES, 'source_prior_orbit_repeat_stop'
            else:
                profiles = R0_REAR_ORBIT_RESTART_SOURCES if orbit_restart else campaign.R0_SLOW_FORWARD_RESTART_SOURCES
                restart_key = 'source_prior_orbit_restart_stop'
            profile = profiles[selected['target_run']]
            restart = selected[restart_key]
            previous, step, note = (profile[key] for key in
                                     ('previous','previous_terminal_step','previous_feedback_note_id'))
            previous_dir = f'output/atlas-continuations/{previous}'
            terminal_key = f'terminal-{step:06d}'
            terminal_dir = f'{previous_dir}/rollout/checkpoints/{terminal_key}'
            expected = {
                f'{previous_dir}/report.json', f'{previous_dir}/actions.json', f'{previous_dir}/terminal-slot.json',
                f'{previous_dir}/rollout/validation.json', f'{previous_dir}/rollout/policy.hdf5',
                f'{previous_dir}/rollout/audit.hdf5', f'{previous_dir}/frames/{step:06d}.jpg',
                f'{terminal_dir}/receipt.json', f'{terminal_dir}/slot_{terminal_key}.npz',
            }
            members = {'output/'+path:pin for path,pin in restart['evidence'].items()}
            reused = 'output/'+selected['source_reused_start']
            reused_pattern = CONTINUITY_SOURCE if orbit_repeat else PERIODIC_SOURCE
            if (name != 'output/'+profile['path']
                    or (restart.get('run_id'),restart.get('step'),restart.get('operator_note_id')) != (previous,step,note)
                    or selected.get('source_operator_stop_note') != note or set(members) != expected
                    or reused != 'output/'+profile['reused_path'] or not reused_pattern.fullmatch(reused)
                    or (lower_repeat or orbit_repeat) and (selected.get('source_reused_start_sha256') != profile['reused_sha256']
                                                          or selected.get('source_operator_visual_selection') != profile['operator_note_id'])):
                raise ValueError('Restart differs from its approved original position or prior stop')
            evidence.update(members)
            evidence[reused] = selected['source_reused_start_sha256']
        if name == ORBIT_SOURCE_97:
            if 'output/'+selected.get('source_reused_start','') != ORBIT_REUSED_START:
                raise ValueError('Rear orbit source differs from the earlier approved starting pose')
            evidence[ORBIT_REUSED_START] = selected['source_reused_start_sha256']
        if selected.get('source_straight_rear_track_line') is True:
            axis_reference=selected['source_straight_rear_axis_reference']
            evidence['output/'+axis_reference['path']]=axis_reference['sha256']
        if selected.get('verified_gain_source'):
            gain = 'output/' + selected['verified_gain_source']
            if gain != f'{folder}/end-source.json':
                raise ValueError('Verified gain source belongs to a different run')
            evidence[gain] = selected['verified_gain_source_sha256']
        if any(files.get(key,{}).get('sha256') != sha for key,sha in evidence.items()):
            raise ValueError(f'Recorded terminal source evidence is missing from snapshot: {recorded.name}')


def download(name, revision):
    return Path(hf_hub_download(REPO, name, repo_type='dataset', revision=revision))


def source_names():
    modified = git('diff', '--name-only', '-z', BASE)
    added = git('ls-files', '--others', '--exclude-standard', '-z')
    for name in sorted(set((modified + added).decode().split('\0')) - {''}):
        if safe('source/' + name):
            path = ROOT / name
            if not path.is_file():
                raise ValueError(f'Cannot store a deleted source file: {name}')
            yield name


def snapshot(previous, tmp, *, include_unvalidated_native=False):
    files = dict(previous.get('files', {}))
    ops = []
    def add(name, path, expected=None, **metadata):
        if not safe(name):
            raise ValueError(f'Unexpected Atlas artifact {name}')
        if path.is_symlink() or path.resolve() != path.absolute() or not path.is_file():
            raise ValueError(f'Expected a regular file: {path}')
        sha = expected or digest(path)
        row = {'sha256': sha, 'bytes': path.stat().st_size, 'mode': path.stat().st_mode & 0o777, **metadata}
        if files.get(name) != row:
            ops.append(CommitOperationAdd(path_in_repo=name, path_or_fileobj=str(path)))
            files[name] = row

    def copy_small(name, src):
        if src.resolve() != src.absolute() or not src.is_file():
            raise ValueError(f'Unexpected linked source {src}')
        target = tmp / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        if target.suffix == '.jsonl':
            data = target.read_bytes()
            if data and not data.endswith(b'\n'):
                target.write_bytes(data[:data.rfind(b'\n') + 1])
        elif target.suffix == '.json':
            json.loads(target.read_bytes())
        add(name, target)

    for relative in source_names():
        copy_small('source/' + relative, ROOT / relative)
    for card in sorted(ROOT.glob('output/atlas/visual-skills/*.json')):
        name = card.relative_to(ROOT).as_posix()
        if VISUAL_SKILL.fullmatch(name):
            from participant.ops.atlas_visual_skills import validated_card
            validated_card(ROOT/'output',card)
            copy_small(name,card)
    from participant.ops.atlas_visual_feedback import validate_record
    for manifest in sorted(ROOT.glob('output/atlas/visual-feedback/*/record.json')):
        name = manifest.relative_to(ROOT).as_posix()
        if VISUAL_FEEDBACK.fullmatch(name):
            record = validate_record(manifest.parent)
            copy_small(name,manifest)
            for photo in record['images'].values():
                frame = manifest.parent/photo['file']
                add(frame.relative_to(ROOT).as_posix(),frame,photo['sha256'])
    reconstruction = ROOT/RECONSTRUCTED_DIR
    for attempt in sorted(reconstruction.glob('attempt-0[12]')):
        if not (attempt/'report.json').is_file():
            continue
        validation = attempt/'cold/validation.json'
        qc = validation.is_file() and json.loads(validation.read_bytes()).get('quality_passed') is True
        for artifact in sorted(attempt.rglob('*')):
            name = artifact.relative_to(ROOT).as_posix()
            if not RECONSTRUCTED.fullmatch(name) or not artifact.is_file():
                continue
            if artifact.suffix == '.hdf5':
                if qc:
                    add(name,artifact)
            elif artifact.suffix == '.npz':
                receipt = artifact.parent/'receipt.json'
                if receipt.is_file():
                    held = json.loads(receipt.read_bytes())
                    if held.get('slot_path') != '/' + name or digest(artifact) != held.get('slot_sha256'):
                        raise ValueError('Reconstructed Atlas 35 physical slot differs')
                    add(name,artifact,held['slot_sha256'])
            else:
                copy_small(name,artifact)
    winner = reconstruction/'source.json'
    if winner.is_file():
        name = winner.relative_to(ROOT).as_posix()
        copy_small(name,winner)
        source = json.loads((tmp/name).read_bytes())
        slot = str(source.get('slot_path','')).removeprefix('/')
        if (source.get('kind') != 'reconstructed_terminal' or source.get('source_run') != 'atlas-demo0035-a01'
                or source.get('source_step') != 9 or source.get('slot_observation_step') != 0
                or not RECONSTRUCTED.fullmatch(slot) or not slot.endswith('.npz')
                or slot not in files or str(Path(slot).parent/'receipt.json') not in files
                or files.get(slot,{}).get('sha256') != source.get('slot_sha256')
                or files.get(str(Path(slot).parent/'receipt.json'),{}).get('sha256') != source.get('slot_receipt_sha256')):
            raise ValueError('Reconstructed Atlas 35 donor lacks its verified physical slot')
    front_orbit_source = ROOT/FRONT_ORBIT_REPLAY_SOURCE
    if front_orbit_source.is_file():
        source = json.loads(front_orbit_source.read_bytes())
        proof = source['source_reconstruction']
        copy_small(FRONT_ORBIT_REPLAY_SOURCE,front_orbit_source)
        add(FRONT_ORBIT_REPLAY_SLOT,ROOT/FRONT_ORBIT_REPLAY_SLOT,source['slot_sha256'])
        add(FRONT_ORBIT_REPLAY_RECEIPT,ROOT/FRONT_ORBIT_REPLAY_RECEIPT,source['slot_receipt_sha256'])
        for member,field in FRONT_ORBIT_REPLAY_FILES.items():
            name = f'{FRONT_ORBIT_REPLAY_DIR}/{member}'
            add(name,ROOT/name,proof[field])
    if (ROOT/FRONT_ORBIT_REPLAY_RETRY).is_file():
        copy_small(FRONT_ORBIT_REPLAY_RETRY,ROOT/FRONT_ORBIT_REPLAY_RETRY)
        copy_small(FRONT_ORBIT_STARTUP_LOG,ROOT/FRONT_ORBIT_STARTUP_LOG)
    for name,slot in NATIVE_REPLAY_SLOTS.items():
        if not (ROOT/name).is_file():
            continue
        copy_small(name,ROOT/name)
        source = json.loads((tmp/name).read_bytes())
        evidence = native_replay_evidence(source,Path(name).parent.as_posix(),slot)
        if name in REPLAY_RESTORE_CHECKPOINTS:
            cold_slot, _ = REPLAY_RESTORE_CHECKPOINTS[name]
            evidence.update(replay_checkpoint_evidence(source['source_reconstruction']['cold_checkpoint'],cold_slot))
        for member,expected in evidence.items():
            add(member,ROOT/member,expected)
    for name in (GRASP_REPLAY_ENTRY,GRASP_REPLAY_ENTRY_RETRY):
        if (ROOT/name).is_file():
            copy_small(name,ROOT/name)
    for name in CLOSE_APPROACH_STARTUP_LOGS:
        if (ROOT/name).is_file():
            copy_small(name,ROOT/name)
    branches = ROOT/'output/atlas-branches'
    for artifact in (branches/'campaign-before-g3.json', branches/'sources/26-prefix-239.json',
                     branches/'sources/26-slot-203.json'):
        if not artifact.is_file():
            continue
        name = artifact.relative_to(ROOT).as_posix()
        copy_small(name, artifact)
        if artifact.name == '26-slot-203.json':
            donor = json.loads((tmp/name).read_bytes())
            if donor.get('slot_path') != '/' + ORIGINAL_SLOT or donor.get('source_step') != 203:
                raise ValueError('Original Atlas 26 source path or step differs')
            for source, field in ((ORIGINAL_SLOT, 'slot_sha256'), (ORIGINAL_RECEIPT, 'slot_receipt_sha256')):
                copy_small(source, ROOT/source)
                if files[source]['sha256'] != donor.get(field):
                    raise ValueError('Original Atlas 26 source digest differs')
    for kind in ('operator-traces', 'atlas-continuations'):
        for index in ROOT.glob(f'output/{kind}/atlas-demo*-a*/wrist-candidates.json'):
            name = index.relative_to(ROOT).as_posix()
            if not CANDIDATE_INDEX.fullmatch(name):
                continue
            copy_small(name, index)
            inventory = json.loads((tmp/name).read_bytes())
            rid = index.parent.name
            if inventory.get('schema') != 'phyrc-atlas-wrist-candidates-v1' or inventory.get('run_id') != rid:
                raise ValueError(f'Candidate index identity differs: {rid}')
            capture = f'output/collections/{rid}' if kind == 'operator-traces' else f'output/{kind}/{rid}/rollout'
            for key, candidate in inventory['candidates'].items():
                if candidate.get('status') != 'saved':
                    continue
                if not re.fullmatch(r'\d{6}', key) or candidate.get('step') != int(key):
                    raise ValueError(f'Candidate step differs: {rid}')
                folder = f'{capture}/checkpoints/candidate-wrist-{key}'
                slot = f'{folder}/slot_candidate-wrist-{key}.npz'
                if candidate.get('slot_path') != '/' + slot:
                    raise ValueError(f'Candidate slot path differs: {rid} step {key}')
                for artifact, field in ((slot, 'slot_sha256'), (f'{folder}/receipt.json', 'slot_receipt_sha256')):
                    copy_small(artifact, ROOT/artifact)
                    if files[artifact]['sha256'] != candidate.get(field):
                        raise ValueError(f'Candidate checkpoint hash differs: {rid} step {key}')
    ledger = ROOT / 'output/atlas/campaign.json'
    if ledger.is_file():
        copy_small('output/atlas/campaign.json', ledger)
    elif 'output/atlas/campaign.json' in files:
        raise ValueError('Restore this campaign before backing up on an empty host')
    request = ROOT / 'output/atlas/checkpoint-request.json'
    if request.is_file():
        copy_small(request.relative_to(ROOT).as_posix(), request)
    skills = ROOT / 'output/atlas/skills.json'
    if skills.is_file():
        copy_small(skills.relative_to(ROOT).as_posix(), skills)
    for decision in [ROOT / 'output/atlas/analyst.json', *ROOT.glob('output/atlas/analyst/block-*.json')]:
        name = decision.relative_to(ROOT).as_posix()
        if decision.is_file() and FILES.fullmatch(name):
            copy_small(name, decision)
    for samples in ROOT.glob('output/atlas-ops/window-*/samples.jsonl'):
        name = samples.relative_to(ROOT).as_posix()
        if WINDOW_SAMPLES.fullmatch(name):
            copy_small(name, samples)
    for artifact in span_evidence(ROOT):
        copy_small(artifact.relative_to(ROOT).as_posix(),artifact)
    review_dir = ROOT/POSTHOC_DRAW_DIR
    if (review_dir/'review.json').is_file():
        verify_posthoc_draw(ROOT)
        for name in ('inputs.json','review.json'):
            copy_small(f'{POSTHOC_DRAW_DIR}/{name}',review_dir/name)
        for step in (10,14,16):
            image = f'frame-{step:06d}.jpg'
            name = f'{POSTHOC_DRAW_DIR}/{image}'
            copy_small(name,review_dir/image)
    # A completed report is the commit point for its independent recovery trial.
    practice_root = ROOT / 'output/atlas-practice'
    reports = [*practice_root.glob('atlas-demo*-a*/**/report.json'),
               *(practice_root / PILOT2_RUN).glob('**/report.json')]
    for report in reports:
        relative = report.relative_to(ROOT).as_posix()
        allowed = NEXT_PRACTICE if NEXT_PRACTICE.fullmatch(relative) else PRACTICE
        if not allowed.fullmatch(relative):
            continue
        if not json.loads(report.read_bytes()).get('finished_utc'):
            continue
        validation = report.parent / 'rollout/validation.json'
        accepted_capture = validation.is_file() and json.loads(validation.read_bytes()).get('quality_passed') is True
        for artifact in report.parent.rglob('*'):
            name = artifact.relative_to(ROOT).as_posix()
            if ('stabilized' not in artifact.relative_to(report.parent).parts
                    and allowed.fullmatch(name) and artifact.is_file()):
                if allowed is NEXT_PRACTICE and artifact.parent == validation.parent:
                    if accepted_capture:
                        add(name, artifact)
                else:
                    copy_small(name, artifact)
    marker = 'output/atlas/drain.json'
    handoff = 'output/atlas/next-session.json'
    if (ROOT / handoff).is_file():
        copy_small(handoff, ROOT / handoff)
    # Continuations own a separate rollout and start at their own step zero.
    # Archive only the canonical evidence. Actor and reviewer work dirs stay local.
    for folder in ROOT.glob('output/atlas-continuations/atlas-demo*-a*'):
        if not re.fullmatch(RUN, folder.name):
            continue
        for pattern in ('prefix-progress.json', 'prefix-actions.npy', 'prefix-frames/*.jpg',
                        'end-validation.json', 'end-validation/*.jpg', 'milestone-reviews/*/end-validation.json',
                        'milestone-reviews/*/end-validation/*.jpg','end-source.json'):
            for artifact in folder.glob(pattern):
                name = artifact.relative_to(ROOT).as_posix()
                if BRANCH_EVIDENCE.fullmatch(name) and (artifact.name != 'prefix-actions.npy' or
                                                       (folder/'prefix-progress.json').is_file()):
                    copy_small(name, artifact)
        for receipt in folder.glob('rollout/checkpoints/branch-end-*/receipt.json'):
            name = receipt.relative_to(ROOT).as_posix()
            if not BRANCH_EVIDENCE.fullmatch(name):
                continue
            copy_small(name,receipt)
            end = json.loads((tmp/name).read_bytes())
            slot = receipt.parent/f'slot_{receipt.parent.name}.npz'
            slot_name = slot.relative_to(ROOT).as_posix()
            copy_small(slot_name,slot)
            if end.get('slot_path') != '/' + slot_name or end.get('slot_sha256') != files[slot_name]['sha256']:
                raise ValueError('Branch end checkpoint digest or path differs')
        for name in ('report.json', 'state.json'):
            if (folder/name).is_file():
                copy_small((folder/name).relative_to(ROOT).as_posix(), folder/name)
        terminal = folder/'terminal-slot.json'
        if terminal.is_file():
            name = terminal.relative_to(ROOT).as_posix()
            copy_small(name,terminal)
            record = json.loads((tmp/name).read_bytes())
            for member, expected in terminal_members(ROOT,folder.name,record).items():
                add(member,ROOT/member,expected)
        report_path = tmp/folder.relative_to(ROOT)/'report.json'
        if not report_path.is_file():
            continue
        report = json.loads(report_path.read_bytes())
        for member, expected in periodic_review_members(ROOT,report_path.relative_to(tmp).as_posix(),report).items():
            add(member,ROOT/member,expected)
        claim = report.get('terminal_slot') or {}
        if claim.get('saved') is True:
            frozen = tmp/terminal.relative_to(ROOT)
            if not frozen.is_file():
                raise ValueError(f'Terminal slot record is missing: {folder.name}')
            record = json.loads(frozen.read_bytes())
            if any(record.get(k) != claim.get(k) for k in ('saved','step','sha256')):
                raise ValueError(f'Terminal slot claim differs: {folder.name}')
        if (folder/'actions.json').is_file():
            copy_small((folder/'actions.json').relative_to(ROOT).as_posix(),folder/'actions.json')
        for frame in sorted((folder/'frames').glob('*.jpg')):
            name = frame.relative_to(ROOT).as_posix()
            if CONTINUATION.fullmatch(name) and int(frame.stem) <= report.get('acknowledged_steps',0):
                add(name,frame)
        validation = folder/'rollout/validation.json'
        finished = report.get('finished_utc')
        if not finished and not include_unvalidated_native:
            continue
        qc = json.loads(validation.read_bytes()) if validation.is_file() else {}
        if include_unvalidated_native and qc.get('quality_passed') is not True:
            for basename in ('policy.hdf5', 'audit.hdf5'):
                raw = folder / 'rollout' / basename
                if raw.is_file():
                    add(raw.relative_to(ROOT).as_posix(), raw, quality_passed=False)
        if not finished:
            continue
        patterns = ('restore-result.json', 'practice.gif',
                    'rollout/*.json', 'rollout/*.hdf5', 'rollout/checkpoints/practice-*/*')
        for pattern in patterns:
            for artifact in folder.glob(pattern):
                name = artifact.relative_to(ROOT).as_posix()
                if not CONTINUATION.fullmatch(name):
                    continue
                if artifact.suffix in ('.hdf5', '.npz') and not qc.get('quality_passed'):
                    continue
                add(name, artifact)
    for name in RECORDED_TERMINALS:
        if (ROOT/name).is_file():
            copy_small(name,ROOT/name)
    for name in (*FINAL_REQUESTS,*TERMINAL_SELECTIONS,*ZERO_TERMINAL_EXTRAS,OPERATOR_REVIEW_96):
        if (ROOT/name).is_file():
            copy_small(name,ROOT/name)
    for recorded in sorted((branches/'continuity').glob('*.json')):
        name = recorded.relative_to(ROOT).as_posix()
        if CONTINUITY_SOURCE.fullmatch(name):
            copy_small(name,recorded)
    for recorded in sorted((branches/'review-slots').glob('*.json')):
        name=recorded.relative_to(ROOT).as_posix()
        if PERIODIC_SOURCE.fullmatch(name):
            copy_small(name,recorded)
    if (ROOT/VERIFIED_APPROACH_MANIFEST).is_file():
        for name in VERIFIED_APPROACH_FILES:
            copy_small(name,ROOT/name)
    verify_approach_evidence(tmp,files)
    verify_operator_review_96(tmp,files)
    if (ROOT / marker).is_file():
        copy_small(marker, ROOT / marker)
    elif marker in files:
        ops.append(CommitOperationDelete(path_in_repo=marker))
        del files[marker]
    for task in ROOT.glob('output/atlas/runs/atlas-demo*-a*/task.txt'):
        copy_small(task.relative_to(ROOT).as_posix(), task)

    def sqlite_snapshot(name):
        db = ROOT / name
        if not db.is_file() or db.resolve() != db.absolute():
            raise ValueError(f'Expected a regular SQLite database: {name}')
        target = tmp / db.name
        with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as src, sqlite3.connect(target) as dest:
            src.backup(dest)
            if dest.execute('PRAGMA quick_check').fetchone() != ('ok',):
                raise ValueError(f'SQLite consistency check failed: {name}')
        add(name, target)
        return target

    performance = 'output/atlas-performance/samples.sqlite3'
    if (ROOT / performance).exists():
        sqlite_snapshot(performance)
    review = 'output/segment-review/journal.sqlite3'
    if (ROOT / review).exists():
        journal = sqlite_snapshot(review)
        with sqlite3.connect(journal) as dest:
            rows = list(dest.execute('SELECT run,segment,digest FROM segments'))
        if any(not re.fullmatch(RUN, run) for run, _, _ in rows):
            raise ValueError('Use an isolated Atlas review journal')
        for run, seg, sha in rows:
            name = f'output/segment-review/media/{run}/{seg}.mp4'
            if name not in files:
                if not safe(name) or digest(ROOT / name) != sha:
                    raise ValueError(f'Reviewed clip hash differs: {run}/{seg}')
                add(name, ROOT / name, sha)
    for trace in sorted(ROOT.glob('output/operator-traces/atlas-demo*-a*')):
        run = trace.name
        if not re.fullmatch(RUN, run):
            continue
        if (ROOT/'output/atlas-continuations'/run).is_dir():
            continue
        metadata = ROOT / 'output/collections' / run / 'run_metadata.json'
        if metadata.exists():
            copy_small(metadata.relative_to(ROOT).as_posix(), metadata)
        for basename in ['attempt.json', 'prompt.txt', 'decisions.jsonl']:
            src = trace / basename
            if src.exists():
                copy_small(src.relative_to(ROOT).as_posix(), src)
        groups = {}
        for frame in sorted((trace / 'segment-frames').glob('*.jpg')):
            if not re.fullmatch(r'\d{6,}\.jpg', frame.name):
                raise ValueError(f'Unexpected frame: {frame.name}')
            groups.setdefault(int(frame.stem) // 256, []).append(frame)
        for number, frames in groups.items():
            name = f'runs/{run}/frames-{number:05d}.zip'
            if files.get(name, {}).get('count') == len(frames):
                continue
            target = tmp / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, 'x') as archive:
                for frame in frames:
                    archive.write(frame, frame.name)
            add(name, target)
            files[name]['count'] = len(frames)
    verify_visual_feedback(ROOT,files)
    verify_recorded_sources(ROOT,files,tmp/'output/atlas/campaign.json')
    verify_stripe_members(ROOT,files)
    span_evidence(ROOT,files)
    return files, ops


def verified_captures(files, operations, tmp):
    from preserve_collection import preserve
    for path in sorted(ROOT.glob('output/collections/atlas-demo*-a*/validation.json')):
        run = path.parent.name
        name = f'runs/{run}/capture.tar.gz'
        if not safe(name) or name in files or json.loads(path.read_bytes()).get('quality_passed') is not True:
            continue
        receipt = preserve(ROOT, run, f'{run}-archive', validation=path, pack=True,
                           staging_parent=tmp / 'captures')
        archive = ROOT / receipt['archive_relative_path']
        if digest(archive) != receipt['archive_sha256']:
            raise ValueError(f'Archive checksum differs for {run}')
        operations.append(CommitOperationAdd(path_in_repo=name, path_or_fileobj=str(archive)))
        files[name] = {'sha256': receipt['archive_sha256'], 'bytes': archive.stat().st_size,
                       'mode': 0o600, 'transitions': receipt['validated_transitions']}


def sync(branch=None, *, include_unvalidated_native=False):
    info = private_info(branch)
    exists = API.file_exists(REPO, 'snapshot.json', repo_type='dataset', revision=info.sha)
    manifest_path = download('snapshot.json', info.sha) if exists else None
    prev = json.loads(manifest_path.read_bytes()) if exists else {}
    tip = WORK / 'revision'
    intent = WORK / 'pending-sha256'
    if exists and (not tip.exists() or tip.read_text().strip() != info.sha):
        if intent.exists() and intent.read_text().strip() == digest(manifest_path):
            tip.write_text(info.sha + '\n')
            intent.unlink()
        else:
            raise ValueError('Remote snapshot advanced. Restore its revision before writing from this host.')
    with tempfile.TemporaryDirectory(dir=WORK) as directory, reuse_evidence_hashes():
        tmp = Path(directory)
        files, ops = snapshot(prev, tmp, include_unvalidated_native=include_unvalidated_native)
        # Publish the ledger and reviewed media even when a closed capture fails archival checks.
        capture_error = None
        try:
            verified_captures(files, ops, tmp)
        except Exception as exc:
            capture_error = exc
        if ops or not exists:
            manifest = {'schema': 'phyrc-atlas-snapshot-v1', 'base_commit': BASE, 'files': files}
            manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode()
            ops.append(CommitOperationAdd(path_in_repo='snapshot.json', path_or_fileobj=manifest_bytes))
            pending_intent = intent.with_suffix('.tmp')
            pending_intent.write_text(hashlib.sha256(manifest_bytes).hexdigest() + '\n')
            pending_intent.replace(intent)
            commit = API.create_commit(REPO, repo_type='dataset', revision=branch, parent_commit=info.sha, operations=ops,
                                       commit_message='Checkpoint Atlas campaign, verified evidence and source')
            if download('snapshot.json', commit.oid).read_bytes() != ops[-1].path_or_fileobj:
                raise ValueError('Remote snapshot readback differs')
            pending = tip.with_suffix('.tmp')
            pending.write_text(commit.oid + '\n')
            pending.replace(tip)
            intent.unlink(missing_ok=True)
            print(f'Private revision {commit.oid}, {len(files)} artifacts', flush=True)
        if capture_error:
            raise capture_error


FINAL_BRANCH = re.compile(r'atlas-final-[0-9]{8}')
FINAL_PROGRESS = 'atlas-finalization/progress.json'
FINAL_SCHEMA = 'phyrc-atlas-finalization-v1'


def final_branch(value):
    if not FINAL_BRANCH.fullmatch(value):
        raise argparse.ArgumentTypeError('Use a dedicated atlas-final-YYYYMMDD branch')
    return value


def final_capture_coverage(files):
    count = 0
    for path in ROOT.glob('output/atlas-continuations/atlas-demo*-a*/rollout/validation.json'):
        validation = json.loads(path.read_bytes())
        if validation.get('quality_passed') is not True:
            continue
        for name in ('validation.json', 'capture.json', 'policy.hdf5', 'audit.hdf5'):
            key = (path.parent / name).relative_to(ROOT).as_posix()
            entry = files.get(key)
            expected = validation.get('sha256', {}).get(name)
            if entry is None or expected is not None and entry['sha256'] != expected:
                raise ValueError(f'QC-passed capture is absent from the final snapshot or differs: {key}')
        count += 1
    return count


def final_batches(operations):
    batch, size = [], 0
    for operation in operations:
        size_to_add = operation.upload_info.size if isinstance(operation, CommitOperationAdd) else 0
        if batch and (len(batch) >= 128 or size + size_to_add > 768 * 1024 * 1024):
            yield batch
            batch, size = [], 0
        batch.append(operation)
        size += size_to_add
    if batch:
        yield batch


def final_upload_bytes(operations):
    return sum(op.upload_info.size for op in operations if isinstance(op, CommitOperationAdd))


def verify_final_batch(revision, operations, files):
    names = [operation.path_in_repo for operation in operations]
    entries = {entry.path: entry for entry in API.get_paths_info(
        REPO, names, repo_type='dataset', revision=revision)}
    for operation in operations:
        name = operation.path_in_repo
        remote = entries.get(name)
        if isinstance(operation, CommitOperationDelete):
            if remote is not None:
                raise ValueError(f'Final artifact deletion did not read back: {name}')
            continue
        expected = files[name]
        if remote is None or remote.size != expected['bytes']:
            raise ValueError(f'Final artifact size differs on readback: {name}')
        if remote.lfs:
            if remote.lfs.sha256 != expected['sha256']:
                raise ValueError(f'Final artifact SHA-256 differs on readback: {name}')
        else:
            data = Path(operation.path_or_fileobj).read_bytes()
            head = f'blob {len(data)}\0'.encode()
            if (hashlib.sha256(data).hexdigest() != expected['sha256']
                    or hashlib.sha1(head + data).hexdigest() != remote.blob_id):
                raise ValueError(f'Final Git artifact differs on readback: {name}')


def finalize(branch, expected_main, *, plan=False):
    branch = final_branch(branch)
    if not re.fullmatch(r'[0-9a-f]{40}', expected_main or '') or private_info('main').sha != expected_main:
        raise ValueError('Finalization requires the exact current private main revision')
    previous = json.loads(download('snapshot.json', expected_main).read_bytes())
    if previous.get('schema') != 'phyrc-atlas-snapshot-v1' or previous.get('base_commit') != BASE:
        raise ValueError('The private main history is not a supported Atlas snapshot')
    with tempfile.TemporaryDirectory(dir=WORK) as directory, reuse_evidence_hashes():
        tmp = Path(directory)
        files, operations = snapshot(previous, tmp, include_unvalidated_native=True)
        verified_captures(files, operations, tmp)
        count = final_capture_coverage(files)
        expected = {name: row['sha256'] for name, row in files.items()}
        for operation in operations:
            if (isinstance(operation, CommitOperationAdd)
                    and operation.upload_info.sha256.hex() != expected[operation.path_in_repo]):
                raise ValueError(f'Final upload differs from inventoried bytes: {operation.path_in_repo}')
        manifest = {'schema': 'phyrc-atlas-snapshot-v1', 'base_commit': BASE, 'files': files}
        encoded = json.dumps(manifest, sort_keys=True, indent=2).encode()
        sha = hashlib.sha256(encoded).hexdigest()
        unvalidated = [entry for entry in files.values() if entry.get('quality_passed') is False]
        summary = dict(branch=branch, history_revision=expected_main, snapshot_sha256=sha, files=len(files),
                       bytes=sum(entry['bytes'] for entry in files.values()), local_qc_native_captures=count,
                       unvalidated_native_files=len(unvalidated),
                       unvalidated_native_bytes=sum(entry['bytes'] for entry in unvalidated),
                       changed_paths=len(operations), upload_bytes=final_upload_bytes(operations))
        print(json.dumps(summary, sort_keys=True), flush=True)
        if plan:
            return summary
        API.create_branch(REPO, repo_type='dataset', branch=branch, revision=expected_main, exist_ok=True)
        head = private_info(branch).sha
        if head == expected_main:
            progress = {'schema': FINAL_SCHEMA, 'history_revision': expected_main, 'completed_paths': {}}
        else:
            progress = json.loads(download(FINAL_PROGRESS, head).read_bytes())
            if progress.get('schema') != FINAL_SCHEMA or progress.get('history_revision') != expected_main:
                raise ValueError('The existing final branch belongs to a different history')
            if sealed := progress.get('snapshot_sha256'):
                if hashlib.sha256(download('snapshot.json', head).read_bytes()).hexdigest() != sealed:
                    raise ValueError('The final branch manifest differs from its recorded seal')
                if (progress['summary'].get('snapshot_sha256') != sealed
                        or progress['summary'].get('history_revision') != expected_main):
                    raise ValueError('The final branch summary differs from its recorded seal')
                result = dict(progress['summary'], revision=head)
                print(json.dumps(result, sort_keys=True), flush=True)
                return result
        completed = progress['completed_paths']
        changed_names = {op.path_in_repo for op in operations}
        if any(name not in changed_names and sha != expected.get(name) for name, sha in completed.items()):
            raise ValueError('The finalized local data reverted a previously staged artifact')
        pending = [op for op in operations if op.path_in_repo not in completed
                   or completed[op.path_in_repo] != expected.get(op.path_in_repo)]
        pending_names = {op.path_in_repo for op in pending}
        resume = [op for op in operations if op.path_in_repo not in pending_names]
        verified_paths, verified_bytes = len(resume), final_upload_bytes(resume)
        for batch in final_batches(resume):
            verify_final_batch(head, batch, files)
        for batch in final_batches(pending):
            completed.update((op.path_in_repo, expected.get(op.path_in_repo)) for op in batch)
            marker = CommitOperationAdd(path_in_repo=FINAL_PROGRESS, path_or_fileobj=json.dumps(progress, sort_keys=True).encode())
            commit = API.create_commit(REPO, revision=branch, repo_type='dataset', parent_commit=head,
                                       operations=[*batch, marker], commit_message='Stage verified Atlas final artifacts')
            verify_final_batch(commit.oid, batch, files)
            head = commit.oid
            verified_paths += len(batch)
            verified_bytes += final_upload_bytes(batch)
            print(json.dumps({'staged_paths': verified_paths, 'staged_verified_bytes': verified_bytes,
                              'planned_paths': len(operations), 'upload_bytes': summary['upload_bytes'],
                              'revision': head}), flush=True)
        if private_info('main').sha != expected_main:
            raise ValueError('Private main advanced before final snapshot publication')
        progress['snapshot_sha256'] = sha
        progress['summary'] = summary
        marker = CommitOperationAdd(path_in_repo=FINAL_PROGRESS, path_or_fileobj=json.dumps(progress, sort_keys=True).encode())
        index = CommitOperationAdd(path_in_repo='snapshot.json', path_or_fileobj=encoded)
        commit = API.create_commit(REPO, revision=branch, repo_type='dataset', parent_commit=head,
                                   operations=[index, marker], commit_message='Seal complete Atlas final snapshot')
        if download('snapshot.json', commit.oid).read_bytes() != encoded:
            raise ValueError('Final snapshot readback differs from the published manifest')
        result = dict(summary, revision=commit.oid)
        print(json.dumps(result, sort_keys=True), flush=True)
        return result


def restore(revision, *, keep_checkout_source=False):
    revision = private_info(revision).sha
    manifest = json.loads(download('snapshot.json', revision).read_bytes())
    if manifest.get('schema') != 'phyrc-atlas-snapshot-v1' or manifest.get('base_commit') != BASE:
        raise ValueError('Unexpected Atlas snapshot')
    if not keep_checkout_source and git('rev-parse', 'HEAD').decode().strip() != BASE:
        raise ValueError(f'Use a separate clean checkout of {BASE}')
    def place(src, dest, sha, mode):
        if dest.resolve() != dest.absolute():
            raise ValueError(f'Unexpected linked destination {dest}')
        if dest.exists():
            if digest(dest) == sha:
                return
            rel = dest.relative_to(ROOT).as_posix()
            if rel.startswith('output/') or subprocess.run(['git', 'diff', '--quiet', BASE, '--', rel], cwd=ROOT).returncode or not git('ls-files', '--', rel):
                raise FileExistsError(f'Destination differs: {rel}')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            with src.open('rb') as reader:
                shutil.copyfileobj(reader, tmp)
        target = Path(tmp.name)
        target.chmod(mode & 0o777)
        target.replace(dest)

    for name, row in sorted(manifest['files'].items()):
        if not safe(name):
            raise ValueError(f'Invalid snapshot member {name}')
        if keep_checkout_source and name.startswith('source/'):
            continue
        if name.startswith('output/') and not name.endswith(('/capture.tar.gz', '.zip')):
            destination = ROOT / name
            if (destination.resolve() == destination.absolute() and destination.is_file()
                    and destination.stat().st_size == row['bytes'] and digest(destination) == row['sha256']):
                continue
        src = download(name, revision)
        if src.stat().st_size != row['bytes'] or digest(src) != row['sha256']:
            raise ValueError(f'Checksum mismatch {name}')
        if name.endswith('/capture.tar.gz'):
            with tempfile.TemporaryDirectory(dir=WORK) as temp:
                stage = Path(temp) / 'capture'
                subprocess.run([sys.executable, str(ROOT / 'participant/ops/artifacts.py'), 'restore',
                                str(stage), '--archive', str(src)], check=True)
                for path in (stage / 'output').rglob('*'):
                    if path.is_file():
                        place(path, ROOT / path.relative_to(stage), digest(path), 0o640)
        elif name.endswith('.zip'):
            run = name.split('/')[1]
            continuation = f'output/atlas-continuations/{run}'
            if f'{continuation}/report.json' in manifest['files'] or f'{continuation}/state.json' in manifest['files']:
                dest_dir = ROOT/continuation/'frames'
            else:
                dest_dir = ROOT / 'output/operator-traces' / run / 'segment-frames'
            with zipfile.ZipFile(src) as archive:
                for member in archive.namelist():
                    if not re.fullmatch(r'\d{6,}\.jpg', member):
                        raise ValueError('Unexpected frame member')
                    data = archive.read(member)
                    with tempfile.NamedTemporaryFile(dir=WORK) as tmp:
                        tmp.write(data)
                        tmp.flush()
                        place(Path(tmp.name), dest_dir / member, hashlib.sha256(data).hexdigest(), 0o640)
        else:
            place(src, ROOT / name.removeprefix('source/'), row['sha256'], row['mode'])
    verify_visual_feedback(ROOT,manifest['files'])
    verify_recorded_sources(ROOT,manifest['files'],ROOT/'output/atlas/campaign.json')
    verify_periodic_review_slots(ROOT,manifest['files'])
    verify_approach_evidence(ROOT,manifest['files'])
    verify_operator_review_96(ROOT,manifest['files'])
    verify_posthoc_draw(ROOT)
    span_evidence(ROOT,manifest['files'])
    verify_stripe_members(ROOT,manifest['files'])
    (WORK / 'revision').write_text(revision + '\n')
    print(f'Restored {revision}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('sync', 'watch', 'restore', 'finalize'))
    parser.add_argument('--revision', default='main')
    parser.add_argument('--branch', type=final_branch)
    parser.add_argument('--expected-main')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--include-unvalidated-native', action='store_true',
                        help='Retain raw native captures with their original QC status during a one-time sync')
    args = parser.parse_args()
    if args.command == 'finalize' and (not args.branch or not args.expected_main):
        parser.error('finalize requires --branch and --expected-main')
    if args.command != 'finalize' and (args.expected_main or args.plan):
        parser.error('--expected-main and --plan are only valid with finalize')
    if args.command == 'restore' and args.branch:
        parser.error('restore accepts a branch or immutable pin through --revision')
    if args.include_unvalidated_native and args.command != 'sync':
        parser.error('--include-unvalidated-native applies to sync')
    WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_name = f'{args.branch}.lock' if args.command == 'finalize' else 'lock'
    with (WORK / lock_name).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == 'restore':
            restore(args.revision)
        elif args.command == 'sync':
            sync(args.branch, include_unvalidated_native=args.include_unvalidated_native)
        elif args.command == 'finalize':
            finalize(args.branch, args.expected_main, plan=args.plan)
        else:
            while True:
                try:
                    sync(args.branch)
                except Exception as exc:
                    print(f'Backup pending: {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
                time.sleep(120)
