"""Context for an independent load review with both tools closed."""
RULES="""Both grips are commanded CLOSED for this test. Judge separate questions.
1. For each closed pad pair, does the upper yellow edge move together with the adjoining
blue panel? Report each upper_linked and its two views independently, even when unloading,
settlement or the other arm remains uncertain. Distinguish local co-motion from a load
transfer. A successful grasp alone cannot authorize opening. State what remains hidden.
2. Can the arms retain both returns as one grip gives slack? A closed pinch can be unloaded
when a slack fold persists outside the pads during relief and the same two backed returns
stay seated after motion ceases. No opening or detached jaw is required to TEST this.
If no such visible relief, unloaded=false and lower_free=unknown. A lift or supported fold
alone cannot demonstrate this. Report before, moved, tool and event=unload only for an
actual easing test. Require the current test and current settled views for load approval.
If prior_views exist, their photographs come first and are from the same continuous grip.
Use them only to trace layers, never as test endpoints or inherited permission.
"""


def context(v,raw,origin,first):
    """Use a prior same-grip movement and resting frame as visual context only."""
    earlier={}
    for tick,pos,rgb in reversed(v.frames):
        if tick>=first:continue
        row=raw.get(tick)
        if (tick<origin or not row or row['closed']!=[True,True] or any(row['release'])
                or tick!=first-len(earlier)-1):break
        earlier[tick]=(pos,rgb)
    if not earlier:return []
    selected={min(earlier)}
    for tool in (0,1):
        end=next((t for t in earlier if raw[t]['travel'][tool]),None)
        if end is None:continue
        baseline=end
        while baseline in earlier and raw[baseline]['travel'][tool]:baseline-=1
        if baseline in earlier:selected.update((baseline,end))
    return [(t,*earlier[t]) for t in sorted(selected)]
