"""Host-side public control for a training reset. No simulator imports or slot data."""
from contextlib import ExitStack
from pathlib import Path
import hashlib
import time

import numpy as np

from . import operator_host, policy, transfer, v9_service
from .v9_host import _observation
from .advance_time import AdvanceTime

CAPTURE=3000
TEST=400
ADVANCE=1800
RESPONSE_VARIANTS = ("cuff-align", "cuff-release", "cuff-diagonal", "cuff-balance")
CUFF_VARIANTS = ("cuff", *RESPONSE_VARIANTS)
PAIRED = ("pair-left", "pair-right", "grip-left", "grip-right")
FREE = ("free-left", "free-right", "band-left", "band-right", "lift-left", "lift-right")
FOCUS = ("exit-left", "exit-right", *PAIRED, *FREE)
FOCUS_STEPS = 1200
VARIANTS = ("alternate", "unload", *CUFF_VARIANTS, *FOCUS)


def horizon(variant):
    """Maximum continuation. The initial proof is on a separate clock."""
    if variant in FOCUS:
        return 2400
    return 3000 if variant == "cuff-balance" else ADVANCE


def review_time(clock, state, relative_step):
    review = clock.observe(relative_step, state)
    if review is not None:
        state = dict(state, time_review=review)
    return state


def source_step(step, cuts, current, reference):
    """Stop open-loop preconditioning on divergent jaw motion or loss of a grip."""
    if step >= len(cuts):
        return None
    if step:
        err = np.linalg.norm(transfer.grasp_positions(current, policy)
                             -transfer.grasp_positions(reference, policy),axis=1)
        if (not np.all(np.isfinite(err)) or max(err)>.030
                or not np.array_equal(current['gripper_close_command'],reference['gripper_close_command'])):
            return None
    return cuts[step:step+20]


def configure_advance(progress, variant):
    # Applied to an accepted restore in both live service and trace validation.
    # The tracker itself starts only after renewed bilateral wrist evidence.
    if variant in CUFF_VARIANTS or variant in FOCUS:
        from .cuff_search import CuffDressing, ResponseDressing, guard_entry
        progress.entry_guard = guard_entry
        reference = progress.reference
        if variant in FREE:
            from .exit_focus import FreePreparation
            progress.dressing_factory = lambda: FreePreparation(progress, variant)
        elif variant in PAIRED:
            from .sleeve_pair import PairDressing
            progress.dressing_factory = lambda: PairDressing(progress, variant)
        elif variant in FOCUS:
            from .exit_focus import FocusDressing
            progress.dressing_factory = lambda: FocusDressing(progress, variant)
        elif variant == "cuff":
            progress.dressing_factory = lambda: CuffDressing(reference)
        elif variant == "cuff-balance":
            from .balance_dressing import BalanceDressing
            progress.dressing_factory = lambda: BalanceDressing(progress)
        else:
            progress.dressing_factory = lambda: ResponseDressing(reference, variant)


def briefing(stage,lead,variant):
    text = ("This is a separate training exercise starting from the current public views. "
            "Use bare-hand and limb estimates calibrated before contact in this same scene. "
            "Never infer retention from elapsed time or a previous exercise. "
            "Do not repeat the table approach if the shirt is already lifted. ")
    if variant in FREE:
        if stage == "recheck":
            return text + (
                "Prepare for both grippers to release later. Here keep both CLOSED and bring "
                "the garment over both forearms, without stretching across the fists. Complete "
                "fresh opposite-jaw tests in sequence and ten retained intervals if needed. "
                "After fresh proof, immediately dispatch elbow with both retained if observed. "
                "Aim the trailing yellow edge within 120 mm of its elbow in two views. "
                "No regrasp yet. Do not repeat stalled inward motion. Change perspective or "
                "feed slack toward a trapped hand. Stop pulling the leading side. "
                f"Keep lead {lead}. Target is wearer's {variant[5:]} wrist.")
        from .free_sleeve import briefing as free_brief
        return text + f"Preserve lead {lead} as historical order only. " + free_brief(variant)
    if variant in FOCUS:
        if stage == "recheck":
            return text + (
                "PREPARATION ONLY. Keep both grips closed. Restore forearm seating. If no dressing "
                "packet yet, recheck both wrists sequentially and hold for ten intervals. Only with "
                "elbow_allowed and current secure support on both sides make an elbow dispatch with "
                "both hands reported retained. Use short coordinated advances on the lagging hem, "
                "checking actual cloth response. Maintain the leading side. Preserve any good draw. "
                "Do not attempt sleeve exit yet. Time cap 20 s. See support_20hz.resume. "
                f"Existing test lead is {lead}.")
        if variant in PAIRED:
            from .sleeve_pair import briefing as focus_brief
        else:
            from .exit_focus import briefing as focus_brief
        return text + f"Preserve the existing test lead {lead}. " + focus_brief(variant)
    if variant in CUFF_VARIANTS:
        text += ("Keep both jaws closed throughout recheck and entry. Report both hands retained "
                 "for the first elbow command only after fresh bilateral proof. ")
    if stage in ('capture','recheck'):
        return text+(
            "Build a stable two-wrist starting pose. Inspect the actual lips, forearms and hands. "
            "If supported, perform two NEW sequential opposite jaw tests for this attempt. "
            "Use small measured inward motion, brake and keep the current support while testing. "
            "After both tests seek 10 consecutive support intervals. Do not pull to elbows yet. "
            "If the hands are outside, use the actual geometry to recover a pocket and insert them. "
            "If a held hand is hidden pivot the housing without moving the jaw. "
            "The supervisor changes stages automatically on fresh confirmation. "
            + ("This recheck has at most 20 s. " if stage=='recheck' else "")
            +f"Prefer {lead} first if visible evidence supports that order.")
    strategy = ("Alternate small advances. Ease the opposite corner whenever the upper hem stalls."
                if variant=='alternate' else
                "Keep the slower upper hem moving first. Shorten the leading draw and unload the opposite edge.")
    if variant == "cuff":
        from .cuff_search import BRIEF
        strategy = BRIEF
    elif variant == "cuff-balance":
        from .balance_dressing import BRIEF
        strategy = ("The 90 s continuation can extend twice, by 30 s each, only for sustained "
                    "cloth progress or new confirmed milestones. Do not wait for an extension. "
                    "Seek each fist through its own sleeve, keep the first out while helping the "
                    "other. When both wrists emerge, advance over elbows to shoulders. " + BRIEF)
    elif variant in RESPONSE_VARIANTS:
        from .cuff_search import response_brief
        strategy = response_brief(variant)
    return text+(
        f"Both fresh tests and the 0.5 second wrist check have just qualified. Keep lead={lead} "
        "until a real loss. Begin the first elbow draw when support_20hz permits. "
        "The next 90 seconds are for elbows and continuing through separate sleeves, shoulder and neck "
        "as soon as visible evidence permits. Never infer a cuff exit from a hidden fist. "+strategy)


class Segment:
    """Separate verified actor histories for reseating, verification and the 90 s continuation."""
    def __init__(self,stack,folder,stage,first,reference,lead,variant,at):
        self.at=at
        self.phase=stage
        self.count=0
        self.usage={}
        self.horizon=CAPTURE if stage=='capture' else (horizon(variant) if stage=='advance' else ADVANCE)
        actor=operator_host.OperatorDecisions(folder/stage,self.horizon)
        actor.initial=first
        actor.bare_reference=reference
        actor.brief+='\n\n## Current exercise (takes precedence over the initial approach)\n'+briefing(stage,lead,variant)
        if variant in FOCUS:
            actor.brief += ("\nThe exercise clock is support_20hz.resume.remaining_s. "
                            "It takes precedence over the generic transport horizon.")
        self.actor=stack.enter_context(actor)

    def call(self,step,obs,state):
        self.actor.retention=state
        start=time.monotonic()
        record=self.actor.decide(obs,step-self.at)
        v9_service.check_decision_identity(record)
        command,self.usage=v9_service.validate_dispatch(record,self.count,step-self.at,self.usage,self.horizon)
        self.count+=1
        record.update(absolute_step=step,phase=self.phase,actor_seconds=time.monotonic()-start,
                      observation_sha256=v9_service.obs_hash(obs),support_20hz=state)
        choice=record['decision']
        print(f"Branch {self.phase} {step} {choice['stage']} {len(command)} | {choice['observation']}",flush=True)
        return command,record


def serve(port,private,stop,run,inputs,meta):
    from .wrist_recheck import restored_progress, supported_start
    capture=meta['mode']=='capture'
    samples=v9_service.Samples()
    until=meta['limit']
    replay=capture
    step=0
    lead=meta['lead']
    actor=None
    clock=AdvanceTime() if not capture and meta['variant']=='cuff-balance' else None
    if meta['variant'] in FOCUS:
        from .elbow_resume import ElbowResume
        resume = ElbowResume(meta, inputs)
    else:
        resume = None
    events=run/'events'
    events.mkdir(mode=0o700)
    with ExitStack() as stack:
        while not stop.wait(.04):
            frame=port/f'{step:04d}.npz'
            if not frame.is_file():
                continue
            obs=_observation(v9_service.read_public(frame))
            digest=v9_service.obs_hash(obs)
            if step==0:
                if capture:
                    anchor=obs
                else:
                    anchor=inputs['initial']
                    samples.support,diag=restored_progress(anchor,inputs['refs'],inputs['before'],obs)
                    v9_service.atomic(run/'restore-check.json',diag)
                    if not diag['accepted']:
                        v9_service.atomic(port/f'{step:04d}.json',dict(step=step,decision=dict(step=step,stop='rejected')))
                        return
                    configure_advance(samples.support, meta['variant'])
            state,sha=samples.receive(port,obs,step)
            proof=supported_start(state)
            advancing=actor is not None and actor.phase=='advance'
            if clock is not None and (advancing or proof):
                start=actor.at if advancing else step
                state=review_time(clock, state, step-start)
                if 'time_review' in state:
                    print('Advance time review',state['time_review'],flush=True)
                until=start+clock.until
            chunk=None
            if resume is not None:
                state,chunk,reason=resume.visit(samples.support,state,obs,step)
                proof=resume.start is not None
                until=resume.until
                if chunk is not None:
                    record=dict(phase='prefix',absolute_step=step,observation_sha256=digest,
                                ticks=len(chunk),commanded_sha256=hashlib.sha256(chunk.tobytes()).hexdigest())
                elif actor is None or (actor.phase=='recheck' and proof):
                    print("Sleeve start check",step,state["resume"],flush=True)
            elif capture and proof:
                reason='save'
            elif step==until:
                reason=('miss' if capture else
                        'complete' if advancing and step-actor.at==(clock.until if clock else ADVANCE) else 'rejected')
            elif not capture and step>=TEST and (actor is None or actor.phase!='advance') and not proof:
                reason='rejected'
            else:
                reason=None
            if reason:
                record=dict(absolute_step=step,stop=reason,observation_sha256=digest,support_20hz=state,
                            lead=samples.support.lead,sample_sha256=sha)
                v9_service.atomic(events/f'{step:04d}.json',record)
                v9_service.atomic(port/f'{step:04d}.json',dict(step=step,decision=dict(step=step,stop=reason)))
                return
            if replay:
                obs_ref=inputs['reference'](step)
                chunk=source_step(step,inputs['prefix'],obs,obs_ref)
                if chunk is None:
                    replay=False
                    print('Public replay ended. Fresh actor starts at',step,flush=True)
                else:
                    record=dict(phase='prefix',absolute_step=step,observation_sha256=digest,
                                ticks=len(chunk),commanded_sha256=hashlib.sha256(chunk.tobytes()).hexdigest())
            if chunk is None:
                if actor is None or (actor.phase=='recheck' and proof):
                    stage='capture' if capture else ('advance' if proof else 'recheck')
                    actor=Segment(stack,private,stage,obs,anchor,samples.support.lead or lead,meta['variant'],step)
                    if stage=='advance' and resume is None:
                        until=step+ADVANCE
                chunk,record=actor.call(step,obs,state)
                if resume is not None and resume.free is not None:
                    resume.free.command(record["decision"], obs, step)
                else:
                    samples.support.command(record['decision'],state)
            boundary=until if resume is not None else min(until,TEST if actor and actor.phase=='recheck' else until)
            rows=chunk[:boundary-step]
            if not len(rows):
                raise ValueError("Branch exhausted")
            record.update(sample_sha256=sha,executed=len(rows))
            v9_service.atomic(events/f'{step:04d}.json',record)
            frame.unlink()
            v9_service.atomic(port/f'{step:04d}.json',dict(step=step,decision=dict(step=step,rows=rows.tolist())))
            step+=len(rows)
    raise RuntimeError("Simulator stopped before the branch boundary")
