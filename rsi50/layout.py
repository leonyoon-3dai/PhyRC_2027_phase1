"""Private instance directories. Only gallery and validated observations are shared."""
from pathlib import Path
import os

AB = os.getenv('PHYRC_ULTRA_AB') == '1'
SERIES = 'ab-20261222'

HOME=Path('/data/phyrc-ultra-ab' if AB else '/data/phyrc-rsi50')
LANES=('A','B') if AB else ('A','B','C')

def directories(home=HOME):
    if AB:return {'A':home,'B':home/'parallel'}
    return {'A':home,'B':home/'parallel','C':home/'validation'}

def instance(lane,home=HOME):
    if lane not in LANES:raise ValueError('Invalid lane')
    return directories(home)[lane]
