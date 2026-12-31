// Pure quantity and total calculations shared by the new quote form and tests.
(function(root){
'use strict';
function buildItems(floors,scope,brand,form){
 const result=new Map();
 function add(name,spec,unit,qty,category,model='',note=''){
  if(qty===0)return;
  const key=JSON.stringify([name,spec,unit,category,model,note]);
  if(result.has(key) && qty!=null){result.get(key).quantity+=qty;return;}
  result.set(key,{name,spec,unit,quantity:qty,category,model,brand:category==='제품'?brand:'',note,unit_price:null});
 }
 let area=0,indoor=0,outdoor=0,pipe=0,pipeUnknown=false;
 for(const f of floors){
  area+=Number(f.area)||0;
  for(const g of f.groups){
   if(!g.count)continue;
   indoor+=g.count;
   if(g.pipe==null)pipeUnknown=true;else pipe+=g.count*g.pipe;
   add('멀티형 냉난방 실내기', [g.capacity?g.capacity+'평':'용량 미정',form].filter(Boolean).join(' · '),'대',g.count,'제품',g.model,'냉난방 겸용');
  }
  if(f.outdoorCount){
   outdoor+=f.outdoorCount;
   add('멀티형 냉난방 실외기',f.hp?f.hp+'마력':'용량 미정','대',f.outdoorCount,'제품',f.model,'냉난방 겸용');
  }
 }
 const rule=(k,n,s,u,q,c='시공')=>{if(scope[k]==='included')add(n,s,u,q,c);};
 rule('installIndoor','실내기 설치공임','실내기 고정 및 설치','대',indoor);
 rule('installOutdoor','실외기 설치공임','실외기 설치','대',outdoor);
 rule('pipe','냉매배관공사','동관·보온 포함','m',pipeUnknown?null:Math.round(pipe*100)/100);
 rule('drain','PVC 드레인공사','층별 배수 연결','식',floors.length);
 rule('power','실내전원 및 통신공사','층별 전원·통신 연결','식',floors.length);
 rule('mainPower','메인전원공사','전용 전원 인입','식',floors.length);
 rule('stand','실외기 받침대','규격 실측 필요','대',outdoor,'자재');
 rule('branch','시스템 분지관','수량·규격 확인','개',null,'자재');
 rule('vacuum','진공 및 냉매충전공사','시운전 포함','식',outdoor);
 rule('remote','리모컨','규격 확인','개',indoor,'자재');
 rule('ceiling','천장 철거·복구','공사 범위 실측 필요','식',null);
 rule('lift','운반 및 양중비','현장 조건 확인','식',null);
 rule('remove','기존 장비 철거·폐기','수량 확인','식',null);
 return {items:[...result.values()],area,indoor,outdoor,pipe:pipeUnknown?null:Math.round(pipe*100)/100};
}
function calculateTotals(items,vat){
 let subtotal=0,missing=0;
 for(const i of items){
  if(i.reuse)continue;
  if(Number.isFinite(i.fixed_amount)&&i.fixed_amount>=0){subtotal+=i.fixed_amount;if(i.review)missing++;continue;}
  if(i.review){missing++;continue;}
  if(i.quantity==null||i.unit_price==null||!Number.isFinite(i.quantity)||!Number.isFinite(i.unit_price)||i.quantity<=0||i.unit_price<0){missing++;continue;}
  subtotal+=Math.round(i.quantity*i.unit_price);
 }
 let tax=vat?Math.round(subtotal*.1):0;return {subtotal,tax,total:subtotal+tax,missing};
}
function comparison(ours,m){
 if(!Number.isFinite(ours)||!m||!Number.isFinite(m.reference)||m.reference<=0)return null;
 if(m.other_brand)return {label:'타사('+m.other_brand+')'+(m.fixed?' 고정 참고가':' 참고'),className:'neutral'};
 // A built-in price is shown with its source but never turned into a difference.
 if(m.fixed)return {label:'고정 참고가',className:'neutral'};
 if(m.status==='reference'&&m.kind!=='procurement'&&m.count===1)return {label:'참고 가격 (출처 1곳)',className:'neutral'};
 if(m.status==='reference'&&m.kind!=='procurement'&&['keyword','components'].includes(m.match_level))return {label:'참고 가격',className:'neutral'};
 if(m.status==='benchmark'&&!m.same_unit)return {label:'단위 다름',className:'neutral'};
 let v=m.reference,delta=ours-v,pct=delta/v*100;
 return {delta,pct,label:delta===0?'같음':'우리 '+Math.abs(Math.round(pct*10)/10)+'% '+(delta>0?'높음':'낮음'),className:delta>0?'high':delta<0?'good':'neutral'};
}
const api={buildItems,calculateTotals,comparison}; if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.QuoteBuilder=api;
})(typeof window!=='undefined'?window:globalThis);
