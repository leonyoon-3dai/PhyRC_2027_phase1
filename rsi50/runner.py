"""One actor, one CP3, indefinite development series, with isolated post-run review."""
import fcntl, shutil, subprocess, sys, signal
from participant.score_first import wrist_slot
from participant.score_first.v9_host import _observation
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
from .actor import Policy
from .layout import AB, SERIES
from . import experience,nemesis,strategy_director,runtime_recovery
from . import scoop, direction, entry05, strategy
from .common import *

HERE=Path(__file__).resolve().parent
IMAGE='sha256:e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051'
def source_job(slot):
    if AB and experience.cross_origin.imported_source(slot,LANE):
        if slot['run']==experience.cross_origin.A036:
            return experience.cross_origin.a036_source(HOME,slot)
        if slot['run']==experience.cross_origin.A029:
            return experience.cross_origin.a029_source(HOME,slot)
        return experience.cross_origin.a028_source(HOME,slot)
    return job_id(slot['id']),slot

def validated(slot):
    return _validated(slot)


def diagnostic_slot(job,plan):
    if (not AB or plan.get('paired_diagnostic') is not True or not plan.get('operator_update')
            or plan.get('mandate') or plan.get('path')!='early'):
        raise ValueError('Expected a fresh diagnostic assignment')
    return _validated(plan['source'],diagnostic=(job,plan['lessons'],plan['test']))


def _validated(slot,diagnostic=None):
    from . import a_revision
    run=slot['run']
    src,original=source_job(slot)
    launch=read(src/'launch.json')
    if AB and launch.get('series')!=SERIES:raise ValueError('Foreign checkpoint')
    if launch.get('lane',LANE)!=slot.get('parent_lane',LANE):raise ValueError('Cross-lane source')
    if (launch['run']!=run or launch['cp3']!=wrist_slot.CP3 or launch['image']!=IMAGE or
            original not in read(src/'checkpoints.json') or not (src/'verified.json').exists()):
        raise ValueError('Parent manifest')
    if a_revision.restricted(src,launch):
        safe=a_revision.approved(src,LANE,SERIES if AB else None,
                                 [wrist_slot.CP3,IMAGE,.5,18207],OUT,check_trace=True)
        if safe.get(f"{slot['id']}@{slot['at']}")!=slot:
            raise ValueError('Restricted restore source')
    if AB and launch.get('source'):
        prior=experience.case(src,launch['lane'])
        if diagnostic:
            from . import diagnostic_origin
            job,lessons,test=diagnostic
            diagnostic_origin.require(job,slot,lessons,test)
        if prior['scope']!=[wrist_slot.CP3,IMAGE,.5,18207] or (not diagnostic and
                (prior['kind']!='candidate' or slot['at']<prior['eligible_after'])):
            raise ValueError('Unconfirmed recovery cannot authorize a restore')
    if scoop.adaptive():
        verdict=read(src/'verified.json')
        if (not verdict['closed_valid'] or verdict['run']!=run or (src/'quarantine.json').exists()
            or verdict['launch']!=sha(src/'launch.json') or verdict['commands']!=sha(src/'commands.jsonl')
            or lines(src/'commands.jsonl')[slot['at']]['frame']!=slot['frame']):
            raise ValueError('Unverified restore source')
    folder=OUT/run/'slots'/str(slot['at'])
    if original is not slot:
        if run in (experience.cross_origin.A029,experience.cross_origin.A036):
            if run==experience.cross_origin.A036 and OUT!=HOME/'parallel/B/output/rsi50':
                raise ValueError('Imported A036 requires the B copy')
            root=OUT/slot['root']/'result/rgbd.hdf5'
            if (root.resolve()!=root or folder.resolve()!=folder
                    or (OUT/run/'result').resolve()!=OUT/run/'result'
                    or sha(root)!=read(HOME/'parallel/runs/000020/verified.json')['trace']):
                raise ValueError('Imported root or path mismatch')
        trace=OUT/run/'result/rgbd.hdf5'
        if trace.is_symlink() or sha(trace)!=read(src/'verified.json')['trace']:
            raise ValueError('Imported observation mismatch')
    receipt=wrist_slot.verify_slot(folder/'slot_wrist.npz',parent=run)
    if (sha(folder/'receipt.json')!=slot['digest'] or receipt['step']!=slot['at']
            or receipt['observation_sha256']!=slot['frame']):
        raise ValueError('Invalid slot')
    if scoop.adaptive() and slot.get('calibration'):
        folder=job_id(slot['calibration'])
        origin=read(folder/'launch.json')
        verified=read(folder/'verified.json')
        if (not verified['closed_valid'] or verified['run']!=origin['run']
            or (origin['source'] or {}).get('root',origin['run'])!=slot['root']
            or verified['launch']!=sha(folder/'launch.json')):
            raise ValueError('Unverified reference frames')
        slot=dict(slot,calibration_trace=str(OUT/origin['run']/'result/rgbd.hdf5'))
    return dict(slot,trace=str(OUT/run/'result/rgbd.hdf5'),
                root_trace=str(OUT/slot['root']/'result/rgbd.hdf5'))

def prepare(job,n,source,lessons,path=None,test=None,mandate=None):
    if (subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()!=wrist_slot.CP3
        or subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT)):
        raise RuntimeError('Unexpected CP3')
    token=uuid.uuid4().hex
    run='dev18207_'+uuid.uuid4().hex[:12]
    out=OUT/run
    entry=ROOT/'participant'/run
    port=ROOT/'output'/('v9port-'+token)
    for p in (entry,entry/'bundle',out,port):
        p.mkdir(parents=True)
        p.chmod(0o770 if p in (out,port) else 0o750)
    OUT.chmod(0o750)
    (entry/'port.txt').write_text(token)
    meta=dict(source={k:source[k] for k in ('run','at','frame','digest')} if source else None)
    write(entry/'setup.json',meta)
    for name,component in {'sim.py':HERE/'sim.py','pilot.py':HERE.parent/'participant/table_pickup_pilot/eval_isaac.py',
                       'bundle/v9_port.py':HERE.parent/'participant/score_first/v9_port.py',
                       'wrist_slot.py':Path(wrist_slot.__file__)}.items():
        shutil.copyfile(component,entry/name)
    for f in entry.rglob('*'):
        if f.is_file():f.chmod(0o640)
    manifest=dict(id=n,run=run,source=source,cp3=wrist_slot.CP3,image=IMAGE,seed=18207,friction=.5,
                  start=time.time(),lessons=lessons,lane=LANE,path=path,plan='08' if entry05.series08() else '07' if entry05.series07() else '06' if entry05.paired() else '05' if entry05.enabled() else '04' if direction.enabled() else '03' if scoop.enabled() else '02',files={str(f.relative_to(entry)):sha(f)
                  for f in entry.rglob('*') if f.is_file()},policy={p.name:sha(p) for p in HERE.glob('*.py')})
    if AB:
        manifest.update(series=SERIES,operator='ultra',mandate=mandate or {},revision=nemesis.VERSION,test=test,model=astra.MODEL,
                        package=sha(HERE.parent/'READY'),route=os.environ['PHYRC_AB_ROUTE'],operator_context='scoped history and actual observations')
    if strategy.enabled():manifest['strategy']='09'
    if entry05.enabled():
        manifest.update(controller=entry05.pick(source,path),reference=entry05.identity())
    if (job/'experience.json').is_file():
        manifest['experience_sha']=sha(job/'experience.json')
    write(job/'launch.json',manifest)
    write(BASE/'now.json',dict(id=n,path=path,stage='check' if source else 'init',step=0,wait=0,state='boot',start=manifest['start'],
          parent=source['id'] if source else None,at=source['at'] if source else None,changed=time.time(),flag=None))
    return manifest,port,out

def seal(job,m,out,pending,actor):
    p=out/'slots'/str(pending['at'])
    try:
        rec=wrist_slot.verify_slot(p/'slot_wrist.npz',parent=m['run'])
        if rec['step']!=pending['at'] or pending['frame']!=rec['observation_sha256']:
            raise ValueError('Save and host frames differ')
        item=dict(pending,id=m['id'],run=m['run'],digest=sha(p/'receipt.json'),
                  root=m['source']['root'] if m['source'] else m['run'])
        if scoop.adaptive() and item['refs']:
            # Imported B020 reference frames travel with the verified reset trace.
            # Preserve its clock on all descendants using those same references.
            origin=m.get('source') or {}
            from_root=(origin and not actor.calibration and item['refs']==origin.get('refs')
                       and not origin.get('calibration_trace') and origin.get('root_trace'))
            if not from_root:
                item['calibration']=actor.calibration or m['id']
        write(job/'checkpoints.json',read(job/'checkpoints.json')+[item])
    except Exception:
        actor.flag='slot'
        traceback.print_exc()
        add(job/'save-errors.jsonl',pending)

def simulate(job,n,src,lessons,path=None,plan=None):
    diagnostic=bool(AB and (plan or {}).get('paired_diagnostic'))
    if AB and HERE.parent in (HOME/'code-v29',HOME/'code-v30',HOME/'code-v31',HOME/'code-v32',HOME/'code-v33',HOME/'code-v34',HOME/'code-v35',HOME/'code-v36',HOME/'code-v37'):
        from . import elbow_launch
        if diagnostic:
            if src!=plan['source'] or lessons!=plan['lessons']:raise ValueError('Mismatched diagnostic')
        else:elbow_launch.require(job,src)
    if AB:
        if not (entry05.series08() and strategy.enabled()):raise RuntimeError('Missing A/B policy')
        route='compact' if LANE=='A' else 'reference'
        if src:
            parent,original=source_job(src)
            if original is not src:
                if src['run']==experience.cross_origin.A036:
                    if (n!=50 or nemesis.VERSION!='rear-v24' or job!=job_id(50)
                            or HERE.parent!=HOME/'code-v28'):
                        raise ValueError('HITL assignment limited to B050 on code-v28')
                elif src['run']==experience.cross_origin.A029:
                    if n!=37 or nemesis.VERSION!='forearm-v22' or job!=job_id(37):
                        raise ValueError('HITL assignment limited to B037')
                elif n!=34:raise ValueError('HITL assignment limited to B034')
            route=read(parent/'launch.json')['route']
        elif path in ('early','late'):route='compact' if path=='late' else 'reference'
        os.environ['PHYRC_AB_ROUTE']=route
        path='early'  # both resets enter through the same S02 pickup driver
    source=diagnostic_slot(job,plan) if diagnostic else validated(src) if src else None
    path=None if source and not scoop.adaptive() else path
    scope=[wrist_slot.CP3,IMAGE,.5,18207]
    test=None
    if AB:test,lessons=nemesis.prepare(job,LANE,source,scope,plan or {},lessons)
    pinned=experience.freeze(HOME,job,scope)
    if not test or test['mode']=='adaptive':
        lessons=experience.screen_legacy(lessons,pinned,LANE)
        if AB:
            from . import hitl_lineage
            lessons=hitl_lineage.carry(job,LANE,source,plan or {},test,lessons,pinned)
            from . import overhead_policy
            lessons=overhead_policy.for_launch(job,LANE,test,lessons,source)
    actor=Policy(job,source,lessons,path)
    actor.experience=pinned
    if AB and not source and (not actor.guidance or actor.guidance.kind!='S02'):
        raise ValueError('A/B reset requires S02')
    if AB:
        actor.mandate=strategy_director.validated_mandate(job,plan or {},test,source)
        if actor.mandate:actor.rules+=strategy_director.INSTRUCTION
    m,port,out=prepare(job,n,source,lessons,path,test,actor.mandate if AB else None)
    write(job/'checkpoints.json',[])
    if actor.strategist:actor.strategist.bind(m,pinned)
    if AB:nemesis.bind(actor,test)
    env={k:os.environ[k] for k in ('HOME','PATH')}
    env.update(PHYRC_IMAGE=IMAGE,STRETCH4_HUMAN_CONTACT_FRICTION='0.5',STRETCH4_GRIPPER_CONTACT_FRICTION='0.5',
               STRETCH4_TABLE_CONTACT_FRICTION='0.5')
    beat=port/'heartbeat'
    beat.touch()
    beat.chmod(0o640)
    ended=threading.Event()
    def pulse():
        while not ended.wait(5):
            beat.touch()
            (BASE/'heartbeat').touch()
    threading.Thread(target=pulse,daemon=True).start()
    cmd=['./run.sh','python','/project/participant/'+m['run']+'/sim.py']
    print(time.ctime(),m['run'],'parent',src and src['id'],flush=True)
    with (job/'sim.log').open('xb') as stream:
        proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,umask=0o027)
        pending=None
        step=0
        prev=None
        try:
            while True:
                path=port/f'{step}.npz'
                start=time.monotonic()
                while not path.exists():
                    if proc.poll() is not None:raise RuntimeError(f'CP3 exited {proc.returncode} before {step}')
                    if STOP.exists():
                        if step==0:raise InterruptedError()
                    if time.monotonic()-start>900:raise RuntimeError('CP3 camera unavailable')
                    time.sleep(.008)
                if pending:seal(job,m,out,pending,actor)
                with np.load(path,allow_pickle=False) as f:o=_observation(dict(f))
                path.unlink()
                if step and not np.array_equal(o['previous_action'],prev):
                    raise ValueError('Observation action mismatch')
                if STOP.exists() or shutil.disk_usage(BASE).free<8*1024**3:
                    action,save=None,step>0
                else:
                    try:action,save=actor.tick(step,o)
                    except InterruptedError:
                        if not STOP.exists():raise
                        action,save=None,step>0
                if STOP.exists():action,save=None,step>0
                pending=dict(at=step,frame=wrist_slot.obs_hash(o),stage=actor.stage,
                             intent=actor.history[-1]['intent'] if actor.history else '',
                             refs=list(actor.refs),support=actor.evidence.held) if save and step else None
                data=dict(step=step,save=bool(pending),action=action)
                add(job/'commands.jsonl',dict(**data,frame=wrist_slot.obs_hash(o),wall=time.time(),stage=actor.stage,
                    status=actor.status,flag=actor.flag))
                if AB and pending:
                    add(job/'control-state.jsonl',dict(at=step,frame=pending['frame'],phase=getattr(actor.guidance,'last',None),
                        route=m['route'],delegated=bool(actor.helper),remaining=len(actor.moves),event=actor.pending,
                        support=actor.evidence.held,experience=pinned['sha'],resume='fresh observation and safe manual probe'))
                temp=port/'action.tmp'
                temp.write_text(compact(data))
                temp.chmod(0o640)
                temp.replace(path.with_suffix('.json'))
                if action is None:
                    note(step=step,wait=actor.wait,end=time.time(),thinking=None,state='review')
                    break
                step+=1
                prev=np.asarray(action,np.float32)
            if proc.wait(timeout=240)!=0:raise RuntimeError('Simulator exit failure')
            if pending:seal(job,m,out,pending,actor)
            write(job/'end.json',dict(marker(),run=m['run']))
            if AB and STOP.exists():
                write(job/'interrupted.json',dict(type='user_stop',at=step,run=m['run']))
                nemesis.finish_costs(job)
        finally:
            ended.set()
            if proc.poll() is None:
                (port/'failed').touch()
                try:proc.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=60)

def needs_review(job,excluded):
    if not job or not (job/'end.json').exists() or (job/'closed.json').exists():return False
    end=read(job/'end.json')
    return not any(r['lane']==LANE and r['id']==int(job.name)==end['id'] and
                   r['start']==end['start'] for r in excluded)

def run():
    lock=(BASE/'control.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    (BASE/'pid').write_text(str(os.getpid()))
    (BASE/'heartbeat').touch()
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,lambda *_:STOP.touch())
    excluded=read(HOME/'web/archived.json',[])
    while not STOP.exists():
        if shutil.disk_usage(BASE).free<16*1024**3:
            note(state='storage')
            pauses(60)
            continue
        jobs=sorted(p for p in RUNS.iterdir() if p.is_dir() and p.name.isdigit())
        last=jobs[-1] if jobs else None
        if needs_review(last,excluded):
            try:
                subprocess.run([sys.executable,'-u','-m','rsi50.review',last.name],check=True)
            except subprocess.CalledProcessError:
                note(state='fault')
                pauses(60)
            continue
        plan=read(BASE/'next.json',{})
        if AB and last and (last/'runtime-fault.json').exists():
            try:
                recovery=runtime_recovery.recover(last,validated)
                if not recovery:
                    note(state='fault',thinking=None,flag='recover')
                    pauses(60)
                    continue
                plan=recovery
                write(BASE/'next.json',plan)
            except nemesis.BAD:
                traceback.print_exc()
                note(state='fault',thinking=None,flag='recover')
                pauses(60)
                continue
        n=int(last.name)+1 if last else 1
        if STOP.exists():break
        job=job_id(n)
        if AB and HERE.parent in (HOME/'code-v29',HOME/'code-v30',HOME/'code-v31',HOME/'code-v32',HOME/'code-v33',HOME/'code-v34',HOME/'code-v35',HOME/'code-v36',HOME/'code-v37'):
            from . import elbow_launch
            plan=elbow_launch.plan_for(job,plan,LANE,validated)
            if plan is None:
                note(state='fault',thinking=None,flag='recover')
                pauses(30)
                continue
            if STOP.exists():break
        job.mkdir()
        try:
            if AB and last and not plan.get('technical_recovery') and not plan.get('post_wrap_recovery'):
                plan=strategy_director.bootstrap(job,last,plan)
            if AB:write(job/'start-plan.json',plan)
            simulate(job,n,plan.get('source'),plan.get('lessons',[]),plan.get('path'),plan)
        except Exception as exc:
            traceback.print_exc()
            note(state='fault',end=time.time(),thinking=None)
            write(job/'error.json',dict(stamp=time.time(),traceback=traceback.format_exc()))
            if AB:
                runtime_recovery.record(job,plan,exc)
                if (job/'launch.json').exists():nemesis.finish_costs(job)
            if STOP.exists():break
            if not AB and plan.get('source'):
                write(BASE/'next.json',dict(source=None,lessons=plan.get('lessons',[]),path=plan.get('path')))
            pauses(90)
    note(state='stopped',thinking=None)
if __name__=='__main__':
    os.umask(0o077)
    try:run()
    except InterruptedError:note(state='stopped',thinking=None)
