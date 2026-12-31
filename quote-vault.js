// Shared private quote archive. No secret is embedded in the static website.
(function(root){
'use strict';
const BASE='https://alps-quote-compare.onrender.com/api/vault', KEY='alps-vault-session-v1';
const e=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
const fmt=n=>n==null?'미확정':Number(n).toLocaleString('ko-KR')+'원';
const date=s=>{try{return new Date(s).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',dateStyle:'medium',timeStyle:'short'})}catch{return ''}};
const str=(v,n)=>String(v??'').slice(0,n);
const number=v=>Number.isFinite(v)?v:null;
function getToken(){try{return sessionStorage.getItem(KEY)||''}catch{return ''}}
let token=getToken();
function setToken(v){token=v;try{if(v)sessionStorage.setItem(KEY,v);else sessionStorage.removeItem(KEY)}catch{}}
async function request(path,body){
 const res=await fetch(BASE+path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json',...(token?{'Authorization':'Bearer '+token}:{})},...(body===undefined?{}:{body:JSON.stringify(body)})});
 let d;try{d=await res.json()}catch{throw Error('서버 응답을 확인할 수 없습니다.')}
 if(!res.ok){if(res.status===401&&path!='/login')setToken('');const err=Error(typeof d.detail==='string'?d.detail:'저장할 견적의 수량·금액·필수 정보를 확인해 주세요.');err.status=res.status;throw err}
 return d;
}
function cleanItem(i,manual){
 const source=i.source?Object.fromEntries(Object.entries({name:300,spec:300,quantity:60,unit:30,unit_price:80,amount:80,note:500,details:500}).map(([k,n])=>[k,str(i.source[k],n)])):null;
 if(source)source.estimated=!!i.source.estimated;
 const out={name:str(i.name,100),spec:str(i.spec,150),model:str(i.model,60),brand:str(i.brand,60),category:['제품','자재','시공'].includes(i.category)?i.category:'',unit:str(i.unit,15),note:str(i.note,300),sheet:str(i.sheet,100),source_file:str(i.source_file,200),source};
 for(const k of ['quantity','unit_price','amount','fixed_amount','original_amount','originalAmount','originalQty','originalPrice','enteredAmount','row'])out[k]=number(i[k]);
 for(const k of ['reuse','excluded','review','needsDecision','autoUnit'])out[k]=!!i[k];
 out.decision=['original','entered','calculated','excluded'].includes(i.decision)?i.decision:null;
 if(manual?.status==='manual'&&Number.isFinite(manual.reference)&&manual.evidence?.[0]?.url){out.manual_price=Math.round(manual.reference);out.manual_url=str(manual.evidence[0].url,1000)}
 return out;
}
function manualResult(i){return i.manual_price&&i.manual_url?{status:'manual',reference:i.manual_price,min:i.manual_price,max:i.manual_price,count:1,evidence:[{price:i.manual_price,url:i.manual_url,title:'직접 확인한 가격'}],reason:'저장된 직접 확인 가격입니다. 현재 판매 조건은 다시 확인하세요.'}:null}
let dialog,body,title,inflight=false;
function modal(heading){
 if(!dialog){dialog=e('dialog',null,'quote-vault-dialog');dialog.style.cssText='width:min(720px,94vw);max-height:85vh;padding:24px;border:1px solid #baccda;border-radius:12px;overflow:auto';title=e('h2','');body=e('div');const row=e('div',null,'row between');const close=e('button','닫기','secondary');close.type='button';close.onclick=()=>dialog.close();row.append(title,close);dialog.append(row,body);document.body.append(dialog)}
 title.textContent=heading;body.replaceChildren();if(!dialog.open)dialog.showModal();return body;
}
function msg(text){const p=e('p',text,'muted');p.setAttribute('role','status');return p}
function login(next){
 const b=modal('견적 보관함 비밀번호');const p=e('p','처음 한 번만 입력하면 이 탭에서 계속 사용할 수 있어요.','muted');
 const hint=e('p','힌트: 수연이 생일');hint.style.cssText='font-size:22px;font-weight:700;margin:18px 0 6px';
 const label=e('label','숫자 4자리 비밀번호');label.style.cssText='display:block;margin-bottom:8px';label.htmlFor='vault-pin';
 const wrap=e('div');wrap.style.cssText='position:relative;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;max-width:320px;margin:0 0 20px;border-radius:8px';
 const slots=Array.from({length:4},()=>{const slot=e('span','_');slot.setAttribute('aria-hidden','true');slot.style.cssText='height:64px;display:grid;place-items:center;border:2px solid #99b3c5;border-radius:8px;background:#fff;color:#20465d;font-size:36px;font-weight:700;box-sizing:border-box';wrap.append(slot);return slot});
 const input=e('input');input.id='vault-pin';input.type='password';input.inputMode='numeric';input.autocomplete='current-password';input.maxLength=4;input.pattern='[0-9]{4}';input.setAttribute('aria-label','숫자 4자리 비밀번호');input.style.cssText='position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:text;margin:0';wrap.append(input);
 const sync=()=>{input.value=input.value.replace(/[^0-9]/g,'').slice(0,4);slots.forEach((slot,i)=>{slot.textContent=i<input.value.length?'●':'_';slot.style.borderColor=document.activeElement===input&&i===Math.min(input.value.length,3)?'#20465d':'#99b3c5'});};
 input.addEventListener('input',sync);input.addEventListener('focus',()=>{wrap.style.outline='2px solid #20465d';wrap.style.outlineOffset='4px';sync()});input.addEventListener('blur',()=>{wrap.style.outline='none';sync()});
 const status=msg('');const btn=e('button','보관함 열기','primary');btn.type='button';btn.onclick=async()=>{if(inflight)return;sync();if(!/^[0-9]{4}$/.test(input.value)){status.textContent='숫자 4자리를 입력해 주세요.';input.focus();return}inflight=true;btn.disabled=true;status.textContent='확인 중…';try{const d=await request('/login',{password:input.value});setToken(d.token);input.value='';sync();next()}catch(err){status.textContent=err.message;if(err.status===401){input.value='';sync();input.focus()}}finally{inflight=false;btn.disabled=false}};input.onkeydown=ev=>{if(ev.key==='Enter'){ev.preventDefault();btn.click()}};b.append(p,hint,label,wrap,btn,status);input.focus();sync()
}
function guarded(action){if(!token)return login(()=>guarded(action));return action()}
function onError(err,retry){if(err.status===401)return login(()=>guarded(retry));body.replaceChildren(msg(err.message));const btn=e('button','다시 시도','secondary');btn.onclick=()=>guarded(retry);body.append(btn)}
function save(snapshot){guarded(async()=>{let data;try{data=snapshot();if(data.items.some(i=>!i.category))throw Error("모든 품목의 분류를 선택한 뒤 저장해 주세요.")}catch(err){modal('저장할 견적 확인').append(msg(err.message));return}const b=modal('견적 보관함에 저장');const l=e('label','견적 이름');const input=e('input');input.type='text';input.maxLength=160;input.value=data.title||'견적';input.style.width='100%';l.append(input);const btn=e('button','새 견적으로 저장','primary'),status=msg('');b.append(l,e('p',data.items.length+'개 품목을 저장합니다. 변경 전 견적도 따로 남습니다.','muted'),btn,status);btn.onclick=async()=>{if(inflight)return;inflight=true;btn.disabled=true;status.textContent='저장 중…';try{const r=await request('/quotes',{...data,title:input.value.trim()||'견적'});status.textContent='저장 완료: '+r.title;btn.textContent='저장 완료';}catch(err){btn.disabled=false;if(err.status===401)login(()=>save(snapshot));else status.textContent=err.message}finally{inflight=false}}})}
function openList(kind,restore){const action=async()=>{const b=modal('저장한 견적 불러오기');b.append(msg('목록을 불러오는 중…'));let offset=0;async function page(){try{const d=await request('/quotes?kind='+encodeURIComponent(kind)+'&limit=30&offset='+offset);b.replaceChildren();if(!d.quotes.length)b.append(msg('저장한 견적서가 없습니다.'));for(const row of d.quotes){const item=e('div');item.style.cssText='padding:14px 0;border-bottom:1px solid #d5e0e7';const label=e('strong',row.title);label.style.fontSize='21px';const info=msg(date(row.created_at)+' · '+row.item_count+'개 품목 · '+fmt(row.total));const btn=e('button','불러오기','secondary');btn.onclick=async()=>{if(inflight)return;inflight=true;btn.disabled=true;try{const q=await request('/quotes/'+encodeURIComponent(row.id));if(restore(q)!==false)dialog.close()}catch(err){onError(err,action)}finally{inflight=false;btn.disabled=false}};item.append(label,info,btn);b.append(item)}const nav=e('div',null,'row');if(offset){const prev=e('button','이전','secondary');prev.onclick=()=>{offset-=30;page()};nav.append(prev)}if(d.has_more){const next=e('button','다음','secondary');next.onclick=()=>{offset+=30;page()};nav.append(next)}const logout=e('button','보관함 잠그기','quiet');logout.onclick=()=>{setToken('');dialog.close()};nav.append(logout);b.append(nav)}catch(err){onError(err,action)}}await page()};guarded(action)}
function history(item){const action=async()=>{const b=modal('과거 견적 단가');b.append(msg('과거 단가를 찾는 중…'));try{const d=await request('/history',cleanItem(item));b.replaceChildren(e('p',item.name+' · '+[item.spec,item.model,item.unit].filter(Boolean).join(' / ')),msg(d.reason));if(!d.quotes.length)b.append(msg('일치하는 저장 견적이 없습니다. 견적을 저장하면 여기에 표시됩니다.'));for(const q of d.quotes){const row=e('div');row.style.cssText='border-bottom:1px solid #d5e0e7;padding:12px 0';row.append(e('strong',fmt(q.unit_price)),msg(q.title+' · '+date(q.created_at)));if(q.manual_price){row.append(e('p','당시 직접 확인 가격 '+fmt(q.manual_price)));try{const url=new URL(q.manual_url);if(['http:','https:'].includes(url.protocol)){const a=e('a','당시 가격 출처');a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';row.append(a)}}catch{}}b.append(row)}}catch(err){onError(err,action)}};guarded(action)}
const unlocked=()=>!!token;
function unlock(next){guarded(()=>{if(dialog?.open)dialog.close();next()})}
// An older server ignores the filter and would mix in received quotes, so its answer is refused.
const pastQuotes=async item=>{const d=await request('/history?kind=estimate',cleanItem(item));if(d.quotes.length&&d.kind!=='estimate')throw Error('서버 업데이트가 필요합니다.');return d.quotes};
root.QuoteVault={cleanItem,manualResult,save,openList,history,unlocked,unlock,pastQuotes};
})(window);
