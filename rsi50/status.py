"""Read local evidence without calling either actor or editing a live run."""
import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
import time

from .layout import HOME as ROOT,directories

def report():
    now=time.time()
    for name,base in directories(ROOT).items():
        if not (base/'now.json').exists():
            print(name,'준비 전')
            continue
        r=json.loads((base/'now.json').read_bytes())
        folder=base/'runs'/f"{r['id']:06d}"
        try:
            os.kill(int((base/'pid').read_text()),0)
            alive=True
        except (FileNotFoundError,ProcessLookupError):
            alive=False
        slots=json.loads((folder/'checkpoints.json').read_bytes()) if (folder/'checkpoints.json').is_file() else []
        wait=r['wait']+(now-r['thinking'] if r.get('thinking') else 0.)
        print(name, r['id'],r['state'],r['stage'],r['step']/20,'초',f"경과 {r.get('end',now)-r['start']:.0f}초",
              f'판단 대기 {wait:.0f}초',f'저장점 {len(slots)}개',f"마지막 관측 갱신 {now-r['changed']:.0f}초 전",
              '감독 실행 중' if alive else '감독 중지')
    if (ROOT/'web/public.json').is_file():
        status=json.loads((ROOT/'web/public.json').read_bytes())
        print('갤러리',datetime.fromtimestamp(status['updated'],timezone(timedelta(hours=9))).isoformat(),
              '공개 영상',sum(bool(r.get('media')) for r in status['rows']),'건')

if __name__=='__main__':report()
