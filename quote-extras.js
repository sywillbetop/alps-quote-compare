// Past-quote ranges and the listings a user picked, shared by both pages.
(function(root){
'use strict';
const KEY='alps-candidate-choices-v1';
const won=n=>Number(n).toLocaleString('ko-KR')+'원';
function pastRange(quotes){
 const prices=(quotes||[]).map(q=>q.unit_price).filter(p=>Number.isFinite(p)&&p>0);
 return prices.length?{min:Math.min(...prices),max:Math.max(...prices),count:prices.length}:null;
}
function pastText(range,ours,unit){
 let text='내가 작성한 견적 '+(range.min===range.max?won(range.min):won(range.min)+' ~ '+won(range.max))+' ('+range.count+'건)';
 // A lump sum differs in scope from job to job, so it gets no verdict.
 if(String(unit).trim()!=='식'&&Number.isFinite(ours))text+=' · 우리 단가는 '+(ours>range.max?'범위보다 높음':ours<range.min?'범위보다 낮음':'범위 안');
 return text;
}
const clean=v=>String(v??'').replace(/\s+/g,'').toLowerCase();
const choiceKey=r=>[r.category,r.brand,r.name,r.spec,r.unit].map(clean).join('|');
const box=storage=>storage||root.localStorage;
function readAll(storage){try{return JSON.parse(box(storage).getItem(KEY))||{}}catch{return {}}}
function writeAll(all,storage){try{box(storage).setItem(KEY,JSON.stringify(all));return true}catch{return false}}
const safe=url=>/^https?:\/\//i.test(String(url??''));
function saveChoice(row,card,storage){
 if(!safe(card.url)||!(card.price>0))return false;
 const all=readAll(storage);all[choiceKey(row)]={title:String(card.title),price:card.price,url:card.url,brand:card.brand||'',model:card.model||'',chosen_at:new Date().toISOString().slice(0,10)};
 return writeAll(all,storage);
}
function loadChoice(row,storage){const c=readAll(storage)[choiceKey(row)];return c&&safe(c.url)&&c.price>0?c:null}
function clearChoice(row,storage){const all=readAll(storage);delete all[choiceKey(row)];writeAll(all,storage)}
function choiceResult(c){return {status:'manual',chosen:true,reference:c.price,min:c.price,max:c.price,count:1,checked_at:c.chosen_at,
 evidence:[{price:c.price,url:c.url,title:c.title}],leads:[],reason:'직접 고른 후보입니다'+(c.model?' ('+c.model+')':'')+'. '+c.chosen_at+'에 확인한 가격이라 현재 판매 조건은 다시 확인하세요.'}}
function cards(list,onPick){
 const wrap=document.createElement('div');wrap.className='candidates';wrap.style.cssText='display:flex;flex-wrap:wrap;gap:10px;margin:8px 0';
 for(const c of list){
  const card=document.createElement('div');card.style.cssText='border:1px solid #c5d5df;border-radius:8px;padding:10px;width:220px;background:#fff';
  const add=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;card.append(n);return n};
  add('div',[c.brand||'제조사 미확인',c.model||'모델명 미확인'].join(' · ')).style.fontWeight='700';
  add('div',won(c.price));if(c.size_match===false)add('div','용량 다름 또는 미확인').style.cssText='color:#a4451f;font-weight:700';add('div',c.title).style.cssText='font-size:13px;color:#566';
  if(safe(c.url)){const a=add('a','출처 보기');a.href=c.url;a.target='_blank';a.rel='noopener noreferrer';a.style.marginRight='10px'}
  const pick=add('button','이 상품으로 비교');pick.type='button';pick.className='secondary';pick.onclick=()=>onPick(c);
  wrap.append(card);
 }
 return wrap;
}
const api={pastRange,pastText,saveChoice,loadChoice,clearChoice,choiceResult,cards};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.QuoteExtras=api;
})(typeof window!=='undefined'?window:globalThis);
