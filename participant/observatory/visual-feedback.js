'use strict';
const AtlasVisualFeedback = (() => {
  const phases = {original:'원본 전이',prefix:'재생 전이',suffix:'신규 전이'};
  const dialog = document.createElement('dialog');
  dialog.id = 'visual-note';
  dialog.setAttribute('aria-labelledby','visual-note-title');
  dialog.innerHTML = '<div class="note-head"><h2 id="visual-note-title">영상 관측 남기기</h2><button type="button" aria-label="닫기">닫기</button></div><p class="note-ref"></p><img alt="선택한 전이의 원본 카메라 다섯 화면"><form><label>관측한 손<select name="side"><option value="unspecified">지정하지 않음</option><option value="left_wrist">왼손</option><option value="right_wrist">오른손</option><option value="both">양손</option></select></label><label>이 화면에서 보이는 점<textarea name="observation" rows="3" maxlength="2000" required placeholder="어느 화면에서 손끝과 옷의 경계가 어떻게 보이나요?"></textarea></label><p role="status" class="note-status"></p><button type="submit" disabled>이 프레임에 관측 저장</button></form>';
  document.body.append(dialog);
  const photo = dialog.querySelector('img'), form = dialog.querySelector('form');
  const status = dialog.querySelector('.note-status'), submit = form.querySelector('button');
  const dismiss = dialog.querySelector('.note-head button');
  let session = null;

  function path(ref) {
    return '/live/frames/'+ref.run_id+'/'+ref.phase+'/'+ref.step+'.jpg';
  }

  function enable() {
    submit.disabled = !session?.hash || session.busy || session.saved || !form.elements.observation.value.trim();
  }

  function close() {
    if (session?.url) URL.revokeObjectURL(session.url);
    session = null;
    photo.removeAttribute('src');
    photo.hidden = true;
  }
  dialog.addEventListener('close',close);
  dialog.addEventListener('cancel',event=>{ if(session?.busy)event.preventDefault(); });
  dismiss.onclick = ()=>dialog.close();
  form.elements.observation.oninput = enable;

  async function open(ref) {
    if (dialog.open || !/^atlas-demo[0-9]{4,}-a[0-9]{2,}$/.test(ref.run_id) ||
        !Object.hasOwn(phases,ref.phase) || !Number.isSafeInteger(ref.step) || ref.step < 0) return;
    const draft = {ref:Object.freeze({run_id:ref.run_id,phase:ref.phase,step:ref.step}),hash:null,busy:false,saved:false};
    session = draft;
    form.reset();form.elements.side.disabled=false;form.elements.observation.disabled=false;submit.hidden=false;dismiss.disabled=false;
    dialog.querySelector('.note-ref').textContent=ref.run_id+' · '+phases[ref.phase]+' '+ref.step;
    photo.hidden=true;status.textContent='선택한 프레임을 확인하고 있습니다.';enable();dialog.showModal();
    try {
      const response = await fetch(path(draft.ref),{credentials:'same-origin',signal:AbortSignal.timeout(15000)});
      if(!response.ok || !(response.headers.get('content-type')||'').startsWith('image/jpeg'))throw Error();
      const data=await response.blob();
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await data.arrayBuffer())),n=>n.toString(16).padStart(2,'0')).join('');
      if(session!==draft)return;
      draft.url=URL.createObjectURL(data);photo.src=draft.url;await photo.decode();
      if(session!==draft)return;
      photo.hidden=false;draft.hash=hash;status.textContent='이 프레임에 관측 내용을 남깁니다.';enable();
    }catch{if(session===draft)status.textContent='선택한 원본 프레임을 불러올 수 없습니다. 잠시 후 다시 열어 주세요.'}
  }

  form.onsubmit = async event=>{
    event.preventDefault();
    const draft=session;
    if(!draft?.hash || draft.busy || draft.saved || !form.elements.observation.value.trim())return;
    draft.busy=true;enable();dismiss.disabled=true;
    const body={...draft.ref,side:form.elements.side.value,observation:form.elements.observation.value,expected_frame_sha256:draft.hash};
    form.elements.side.disabled=true;form.elements.observation.disabled=true;status.textContent='관측을 저장하고 있습니다.';
    try {
      const response=await fetch('/api/visual-feedback',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
      if(!response.ok)throw Error(String(response.status));
      const result=await response.json();
      if(typeof result.id!=='string' || result.frame_sha256!==draft.hash || result.run_id!==draft.ref.run_id || result.step!==draft.ref.step || result.phase!==draft.ref.phase)throw Error();
      draft.saved=true;submit.hidden=true;status.textContent='관측을 저장했습니다 · '+result.id;
    }catch(error){
      status.textContent=error.message==='409'?'원본 프레임과 일치하지 않습니다. 화면을 닫고 다시 선택하세요.':'저장 확인을 받지 못했습니다. 같은 프레임에서 다시 시도하세요.';
      form.elements.side.disabled=false;form.elements.observation.disabled=false;
    }finally{draft.busy=false;dismiss.disabled=false;enable()}
  };
  return {open,path};
})();
