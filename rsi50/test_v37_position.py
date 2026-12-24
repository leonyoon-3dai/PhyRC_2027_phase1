import numpy as np
import pytest
from . import upper_hem as h, rear_geometry as rg,center_shift as cs

@pytest.mark.parametrize('lane,x,eligible',[('A',-24,True),('A',6,False),('B',6,True),('B',20,False)])
def test_verified_leftward_shift(lane,x,eligible):
    p=dict(lane=lane,job=45 if lane=='A' else 59,step=0,wrist_mode='adaptive',closed=[[1],[0]],
        lessons=[dict(left_regrip=True,center_shift=True,seated_close=True,direct_center=True,working_support=lane=='B')])
    assert cs.seated(p) and h.left_regrip(p) and h.seat_mode(p)=='open'
    rows=[]
    pts=np.array([[x,-210.,-80.]])
    h._closer(rows,pts,pts+1,np.array([True]),np.array([[-140,-170,-35],[30,-240,105]]),h.left_limit(p),1,2,False)
    assert bool(rows)==eligible
    if eligible:
        assert all(rows[0][k][0]<h.left_limit(p) for k in ('right_W_mm','peer_W_mm'))
    p['closed']=[[1],[1]]
    assert h.seat_mode(p)=='closed' and not h.center_shift(p)
    rows=[]
    h._closer(rows,pts,pts+1,np.array([True]),np.array([[-95,-210,-30],[30,-240,105]]),h.left_limit(p),1,2,False)
    assert not rows
