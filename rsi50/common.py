from pathlib import Path
import os, json, time, uuid, hashlib, threading, traceback
import numpy as np
import jsonschema
from PIL import Image
from neckline.results import read, write, sha
from . import astra

from .layout import HOME,LANES,directories,instance
LANE=os.environ.get('PHYRC_LANE','A')
BASE=instance(LANE)
ROOT=BASE/LANE
RUNS=BASE/'runs'
OUT=ROOT/'output'/'rsi50'
WEB=BASE/'web'
STOP=BASE/'STOP'
DEST='leonayoon/phyrc-2027-rsi-50'
STAGES='init pickup carry align enter wrists arms grasp sleeves head finish'.split()
ISSUES='new improved steady stall repeat loss recover hidden wait restart unclear verified complete none'.split()
CHANGE='hem grip path balance view entry neck cuff support posture other verify'.split()
TEXT={'type':'string','maxLength':550}
BOOL=dict(type='boolean')
def enum(options):
    return dict(type='string',enum=options)
def fields(**kw):
    return dict(type='object',properties=kw,additionalProperties=False,required=list(kw))
def compact(val):
    return json.dumps(val,ensure_ascii=False,allow_nan=False,separators=(',',':'),default=lambda x:x.tolist())
def add(file,data):
    with file.open('a') as f:
        f.write(compact(data)+'\n')
def lines(file):
    return [json.loads(x) for x in file.read_bytes().splitlines()] if file.exists() else []
def pauses(delay):
    end=time.monotonic()+delay
    while time.monotonic()<end:
        if STOP.exists(): raise InterruptedError()
        time.sleep(min(1,max(0,end-time.monotonic())))
def canvas(rgb):
    # One synchronized frame. Overview at left, aligned tool/head views at right.
    tile=np.vstack([np.hstack(rgb[1:3]),np.hstack(rgb[3:5])])
    return np.hstack([np.asarray(Image.fromarray(rgb[0]).resize((512,512))),tile])
def photo(path,rgb):
    Image.fromarray(canvas(rgb)).save(path)
    return path
def job_id(num):
    return RUNS/f'{num:06d}'
def marker():
    return read(BASE/'now.json',{})
def note(**kw):
    write(BASE/'now.json',dict(marker(),**kw,changed=time.time()))
def ask(folder,effort,prompt,schema,images,kind,*,reuse=None):
    # Hold the current boundary on transport/format failures. No simulated holds or fallback model.
    class Stop:
        def is_set(self):
            return STOP.exists()
    delay=3
    while True:
        if STOP.exists():raise InterruptedError()
        attempt=folder/uuid.uuid4().hex
        note(state=kind)
        try:
            sent=prompt if not reuse else reuse['prompt']
            opts={} if not reuse else dict(prior=reuse['prior'])
            data=astra.ask(attempt,effort,sent,schema,images,timeout=900,stop=Stop(),**opts)
            jsonschema.validate(data,schema)
            write(folder/'accepted.json',dict(attempt=attempt.name,effort=effort,sha=sha(attempt/'response.json')))
            return data
        except InterruptedError:raise
        except Exception:
            traceback.print_exc()
            if reuse:
                # A failed resume never changes the command or resumes the same thread twice.
                # Keep the physical boundary, resend its full observation on a fresh thread.
                reuse=None
                note(state='retry')
                continue
            note(state='retry')
            pauses(delay)
            delay=min(delay*2,180)
