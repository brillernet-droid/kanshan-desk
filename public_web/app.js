import {VoiceSession} from './voice.js';
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state=null,selected=null,cursor=0,source=null,busy=false,player=null,speechEpoch=0,controller=null,speechPhase='idle',playContext=null,animationFrame=null;
const labels={idle:'在这里，陪你把事情做好。',opening:'正在连接麦克风',listening:'我在听，你慢慢说。',thinking:'让我想一想。',working:'正在把事情做好。',speaking:'',done:'做好了，来看看。'};
function notice(text){$('#notice').textContent=text||''}
function character(s){$('#character').dataset.state=s;$('#character-status').textContent=labels[s]||''}
function task(){return state?.tasks.find(t=>t.id===selected)}
function underlying(){const t=task();return t?.status==='understanding'?'thinking':t?.status==='working'?'working':t?.status==='done'?'done':'idle'}
const voice=new VoiceSession(async bytes=>{let binary='';for(let i=0;i<bytes.length;i+=0x4000)binary+=String.fromCharCode(...bytes.subarray(i,i+0x4000));await submit({audio:btoa(binary)})},s=>{if(s!=='idle'||speechPhase==='idle')character(s==='idle'?underlying():s);$('#talk').textContent=voice?.active?'结束对话':'和看山说话';$('#talk').setAttribute('aria-pressed',String(voice?.active||false))},notice);
async function api(path,data){const res=await fetch('/api'+path,{method:data===undefined?'GET':'POST',headers:data===undefined?{}:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});if(!res.ok){let error;try{error=await res.json()}catch{}throw Error(error?.error?.message||'连接暂时中断，请稍后再试。')}return res.json()}
function stopped(){return !state||state.preferences.quiet||!state.preferences.auto_voice||document.hidden}
function stopSpeech(){cancelAnimationFrame(animationFrame);speechEpoch++;controller?.abort();controller=null;if(player){player.pause();player.removeAttribute('src');player.load();player=null}speechPhase='idle';$('#stop-speech').hidden=true;character(underlying())}
function unlockPlayback(){try{playContext??=new AudioContext();playContext.resume().catch(()=>{})}catch{}}
function animateAudio(audio,epoch){
 try{if(!playContext||playContext.state!=='running')return;const src=playContext.createMediaElementSource(audio),meter=playContext.createAnalyser();meter.fftSize=256;src.connect(meter);meter.connect(playContext.destination);const samples=new Uint8Array(meter.fftSize);const frame=()=>{if(epoch!==speechEpoch||audio.paused||audio.ended||document.hidden)return;meter.getByteTimeDomainData(samples);const level=Math.min(1,Math.sqrt(samples.reduce((n,v)=>n+((v-128)/128)**2,0)/samples.length)*5)*audio.volume;$('#character').style.setProperty('--speech-height',(4+level*20)+'px');$('#character').style.setProperty('--speech-offset',(-level*4)+'px');animationFrame=requestAnimationFrame(frame)};frame()}catch{/* Playback remains usable without the optional visual analyser. */}
}
async function speak(event,preview=false){
 stopSpeech();if(document.hidden||state.preferences.quiet||(!preview&&!state.preferences.auto_voice)){if(voice.active)voice.listen();return}
 voice.pause();const epoch=speechEpoch;controller=new AbortController();$('#stop-speech').hidden=false;speechPhase='loading';let part=0,parts=1;
 try{
  do{
   const response=await fetch('/api/speech',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({event_id:event?.id,part,preview}),signal:controller.signal});
   if(!response.ok){let e=await response.json();throw Error(e.error?.message||'这次没有播报，文字已经保留。')}
   parts=Number(response.headers.get('X-Audio-Parts'))||1;const blob=await response.blob();if(epoch!==speechEpoch||document.hidden)return;
   const url=URL.createObjectURL(blob);const audio=new Audio(url);player=audio;audio.playbackRate=state.preferences.speed;audio.volume=state.preferences.volume;
   try{await new Promise((resolve,reject)=>{audio.onplaying=()=>{if(epoch!==speechEpoch)return;speechPhase='playing';character(audio.volume>0?'speaking':underlying());animateAudio(audio,epoch)};audio.onwaiting=()=>{if(epoch===speechEpoch){speechPhase='loading';character(underlying())}};audio.onended=resolve;audio.onpause=resolve;audio.onerror=()=>reject(Error('声音未能播放，可以继续看文字。'));audio.play().catch(reject)})}finally{cancelAnimationFrame(animationFrame);URL.revokeObjectURL(url)}
   if(epoch!==speechEpoch)return;part++;
  }while(part<parts)
 }catch(e){if(epoch===speechEpoch&&e.name!=='AbortError')notice(e.name==='NotAllowedError'?'浏览器还未允许播放，点击“和看山说话”后再试。':e.message)}
 finally{if(epoch===speechEpoch){player=null;controller=null;speechPhase='idle';$('#stop-speech').hidden=true;if(voice.active)voice.listen();else character(underlying())}}
}
function render(){
 const t=task();$('#conversation').innerHTML=(t?.history||[]).slice(-6).map(m=>`<div class="message ${m.role==='user'?'user':'assistant'}">${esc(m.text)}</div>`).join('');$('#conversation').scrollTop=$('#conversation').scrollHeight;
 $('#consent-box').hidden=state.consent;$('#consent').checked=state.consent;
 $('#task-list').innerHTML=state.tasks.length?state.tasks.map(t=>`<article class="task"><h2>${esc(t.title)}</h2><span class="status">${({understanding:'正在理解',working:'正在制作',waiting:'等你补充',done:'已做好',idle:'已回应',error:'需要处理',interrupted:'需要继续'})[t.status]||''}</span>${t.error?`<p>${esc(t.error)}</p>`:''}<p>${esc(t.result.summary||t.spec.goal||'')}</p><div class="actions"><button data-task="${t.id}">继续聊这件事</button>${Object.keys(t.result).length?`<a href="/api/tasks/${t.id}/download">下载成果</a>`:''}</div>${Object.keys(t.result).length?`<details><summary>看看内容</summary><pre>${esc(t.result.sections?t.result.sections.map(s=>s.heading+'\n'+s.paragraphs.join('\n')).join('\n\n'):JSON.stringify(t.result.table,null,2))}</pre></details>`:''}</article>`).join(''):'<p>把第一件事交给看山，做好后会放在这里。</p>';
 $('#talk').disabled=!state.voice_ready||!state.ready;$('#send').disabled=busy;$('#preview').disabled=!state.voice_ready;
 if(!voice.active&&speechPhase==='idle')character(underlying());
}
function fillSettings(){const p=state.preferences;for(const k of ['auto_voice','quiet'])$('#'+k).checked=p[k];$('#voice').value=p.voice;$('#speed').value=p.speed;$('#volume').value=p.volume*100}
async function refresh(initial=false){const next=await api('/state?after='+cursor);state=next;if(initial){cursor=next.cursor;selected=next.tasks[0]?.id||null;fillSettings()}render();return next}
function connect(){source?.close();source=new EventSource('/api/events?after='+cursor);source.addEventListener('update',e=>{const next=JSON.parse(e.data),fresh=next.events.filter(x=>x.id>cursor);state=next;cursor=Math.max(cursor,...fresh.map(x=>x.id));render();for(const item of fresh){if(item.task!==selected)continue;const current=task();if(item.version!==current?.version)continue;if(['ask','answer','done','error'].includes(item.kind)&&!document.hidden){if(item.kind==='error')notice(item.text);if(!stopped())speak(item);else if(voice.active)voice.listen()}}});source.addEventListener('expired',()=>{source.close();voice.stop();stopSpeech();notice('体验会话已结束，请刷新页面。')});source.onerror=()=>{$('#input-state').textContent='正在重新连接…'};source.onopen=()=>{$('#input-state').textContent=''}}
async function consent(){if(state.consent)return true;if(!$('#consent').checked){notice('请先勾选数据使用许可，再交给看山。');return false}await api('/settings',{consent:true});state.consent=true;return true}
async function submit(data){if(busy)return;try{if(!await consent())return;busy=true;notice('');voice.pause();stopSpeech();$('#send').disabled=true;character('thinking');const result=await api('/turns',{...data,task_id:selected,request_id:crypto.randomUUID().replaceAll('-','')});selected=result.task_id;if(data.text)$('#input').value='';await refresh()}catch(e){notice(e.message);if(voice.active)voice.listen();else character(underlying())}finally{busy=false;$('#send').disabled=false}}
$('#send').onclick=()=>{unlockPlayback();const text=$('#input').value.trim();if(text)submit({text})};
$('#talk').onclick=async()=>{unlockPlayback();try{if(voice.active){voice.stop();stopSpeech();await api('/voice/session',{action:'end'});return}if(!await consent())return;notice('');stopSpeech();await api('/voice/session',{action:'start'});await voice.start()}catch(e){voice.stop();notice(e.message)}};
$('#stop-speech').onclick=()=>{stopSpeech();if(voice.active)voice.listen();api('/speech/stop',{}).catch(()=>{})};
$('#new-task').onclick=()=>{voice.stop();stopSpeech();selected=null;notice('');render();$('#input').focus()};
$('#task-list').onclick=e=>{const button=e.target.closest('[data-task]');if(button){voice.stop();stopSpeech();selected=button.dataset.task;location.hash='desk';render()}};
$('#sound-settings').onsubmit=async e=>{e.preventDefault();try{const p={auto_voice:$('#auto_voice').checked,quiet:$('#quiet').checked,voice:$('#voice').value||state.preferences.voice,speed:Number($('#speed').value),volume:Number($('#volume').value)/100};await api('/settings',p);state.preferences=p;if(p.quiet||!p.auto_voice)stopSpeech();if(p.quiet)voice.stop();$('#settings-status').textContent='已保存。'}catch(e){$('#settings-status').textContent=e.message}};
$('#preview').onclick=async()=>{unlockPlayback();try{if(!state.consent){location.hash='desk';notice('请先在同桌页面允许语音处理。');return}await api('/settings',{voice:$('#voice').value});state.preferences.voice=$('#voice').value;await speak(null,true)}catch(e){$('#settings-status').textContent=e.message}};
$('#clear').onclick=async()=>{if(!confirm('清空你的任务与对话记录？'))return;voice.stop();stopSpeech();try{await api('/clear',{});selected=null;await refresh();$('#settings-status').textContent='已清空。'}catch(e){$('#settings-status').textContent=e.message}};
function route(){const target=['desk','tasks','settings'].includes(location.hash.slice(1))?location.hash.slice(1):'desk';for(const page of document.querySelectorAll('.page'))page.hidden=page.id!==target;for(const a of document.querySelectorAll('nav a')){if(a.hash==='#'+target)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')}if(target==='settings'&&state)fillSettings()}
window.addEventListener('hashchange',route);document.addEventListener('visibilitychange',()=>{if(document.hidden){voice.stop();stopSpeech();source?.close()}else refresh(true).then(connect).catch(e=>notice(e.message))});window.addEventListener('pagehide',()=>{voice.stop();stopSpeech();source?.close()});window.addEventListener('offline',()=>{voice.stop();stopSpeech();notice('网络断开了，输入文字会保留。')});
try{const voices=await api('/voices');$('#voice').innerHTML=voices.voices.map(v=>`<option value="${v.id}">${esc(v.name)}</option>`).join('');await refresh(true);route();connect();if(!state.ready)notice('服务尚未连接，暂时不能开始任务。')}catch(e){notice(e.message)}
