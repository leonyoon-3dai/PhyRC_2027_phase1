"""No normal branch or implicit permission from a routing-only negative example."""
import pytest
from . import post_wrap as pw,diagnostic_origin as local,runner,common as c


def test_single_assignment():
    j=c.job_id(58)
    n,t,digest=pw._PAIR_SOURCES['B']
    s=dict(id=n,at=t,digest=digest,run=pw._B57[1],stage='wrists')
    test=dict(mode='adaptive',target='forearms',slot='57@131',parent_run=s['run'])
    h=dict(operator_update='fresh test',upper_mission='overhead-v28',exchange_goal='R1',
           left_priority=True,post_wrap_only=True,retain_wrap=True,rear_entry=True,paired_lift=True,paired_diagnostic=True)
    assert pw.paired_assignment(j,'B',s,h,test)
    assert not pw.paired_assignment(c.job_id(59),'B',s,h,test)
    assert not pw.paired_assignment(j,'B',dict(s,at=152),h,test)
    assert not pw.paired_assignment(j,'B',s,dict(h,direct_release=True),test)
    assert not local.matches(j,s,[dict(h,paired_diagnostic=False)],test)
    assert not local.matches(c.job_id(59),s,[h],test)
    assert not local.matches(j,s,[dict(h,working_support=True)],test)
    for plan in ({},{'paired_diagnostic':True,'path':'early'},
                 dict(paired_diagnostic=True,path='early',operator_update=True,mandate={'prior':True})):
        with pytest.raises(ValueError):runner.diagnostic_slot(j,plan)
