/* Local document ingestion. OCR text and extracted rows are always reviewed before use. */
(function(root){
'use strict';
const trim=x=>String(x??'').trim(), flat=x=>trim(x).replace(/\s+/g,'');
const numeric=x=>{let s=trim(x).replace(/,/g,'').replace(/[₩원]/g,'').trim();return /^\d+(?:\.\d+)?$/.test(s)&&Number.isFinite(Number(s))?Number(s):null;};
// Same list as backend/brands.py; update both together.
const BRANDS={'삼성':/삼성|SAMSUNG|무풍|\bAM\d{3}[A-Z0-9]{5,}/i,'LG':/(?<![A-Z])LG(?![A-Z])|엘지|휘센/i,'캐리어':/캐리어|CARRIER|오텍/i,'위니아':/위니아|WINIA/i,'센추리':/센추리|CENTURY/i,'귀뚜라미':/귀뚜라미/,'다이킨':/다이킨|DAIKIN/i,'미쓰비시':/미쓰비시|MITSUBISHI/i,'파나소닉':/파나소닉|PANASONIC/i,'하이어':/하이어|HAIER/i,'경동':/경동|나비엔/,'힘펠':/힘펠/,'하츠':/하츠/,'린나이':/린나이/};
const brand=text=>Object.keys(BRANDS).find(b=>BRANDS[b].test(String(text??'')))||'';
const UNIT=/실내기|실외기|에어컨|천[장정]형|(?:냉난방|냉방)\s*\(/, NOT_UNIT=/공사|공임|받침|가이드|펌프|시설|배관|호스|리모컨|리모콘|분지관|분기관/;
const isUnit=name=>UNIT.test(String(name??''))&&!NOT_UNIT.test(String(name??''));
// A flexible hose is shared material: no maker is attached to it.
const isShared=name=>/(유연|플렉시블|플렉서블|후렉시블|호렉시블|자바라)호스/.test(String(name??'').replace(/\s+/g,''));
const takesMaker=name=>!isShared(name)&&(isUnit(name)||/분지관|분기관|리모컨|리모콘/.test(String(name??'')));
// An equipment row whose maker is written nowhere: the user has to choose it.
const needsMaker=r=>r.category==='제품'&&isUnit(r.name)&&!r.brand&&!brand([r.name,r.spec,r.model,r.note].join(' '));
const modelCode=/\b[A-Z]{1,5}[0-9][A-Z0-9-]{5,}\b/i;
function attachModel(rows,line){
 const previous=rows.at(-1),code=trim(line).replace(/[()|]/g,' ').trim();
 if(!previous||code.match(modelCode)?.[0]!==code)return;
 previous.model=code.toUpperCase();
 Object.assign(previous,classify(previous.name,previous.spec,previous.note,previous.unit,previous.model));
}
function classify(name,spec='',note='',unit='',model='',section=''){
 const result=(category,category_reason)=>({category,category_reason,section});
 if(/공사|공임|철거|재설치|이전시설|충전|시공|덕트시설|임대|대여|타공|해체|설치비|양중|운반|시설$/.test(flat(name+spec+note)))return result('시공','work');
 if(/받침|호스|가이드|리모컨|리모콘|분지관|분기관|배관|커버|트레이|자재|디퓨|그릴|펌프|전선/.test(name))return result('자재','material');
 if(isUnit(name)||/실외기|실내기|냉난방|냉방전용|전열교환기|중앙제어기|천[장정]형|스탠드|벽걸이|에어컨/.test(name)){
  if(model||modelCode.test(name+' '+spec)||/\d+(?:\.\d+)?\s*(?:평형?|kW|마력|HP|CMH|RT)/i.test(name+' '+spec))return result('제품','rated');
  if(/^(1식|일식|식)$/.test(flat(unit))||/이전|철거/.test(section))return result('','conflict');
  return result('제품','equipment');
 }
 return result('자재','default');
}
function category(...args){return classify(...args).category}
function item(name,spec,qty,unit,price,amount,model='',note=''){
 const issues=[];
 if(qty==null||qty<=0)issues.push('수량 확인');
 if(!unit)issues.push('단위 확인');
 if(price==null)issues.push('단가 확인');
 if(price!=null&&qty>0&&amount!=null&&Math.abs(qty*price-amount)>Math.max(1,qty/2))issues.push('수량×단가와 금액 불일치');
 return {name:trim(name),spec:trim(spec),quantity:qty,unit:trim(unit),unit_price:price,amount,model,note:trim(note),...classify(trim(name),trim(spec),trim(note),trim(unit),model),issues};
}
const summaryRow=/^(?:합계|총합계|소계|총액|견적금액|부가세|공급가액|할인|결제금액|총공사비|제외공사)/;
function rowText(line){
 let s=trim(line).replace(/\s*\|\s*/g,' ').replace(/\s*([,])\s*/g,'$1');
 if(!s||summaryRow.test(flat(s)))return null;
 // Require an explicit unit and two money columns; do not assume a bare amount is a unit price.
 let m=s.match(/^(.+?)\s+(\d+(?:\.\d+)?)\s*(대|개|식|세트|SET|m|M|미터|롤|통|본|EA|PCS|㎡|평)\s+([₩\d,]+원?)\s+([₩\d,]+원?)(?:\s+(.*))?$/i);
 if(!m){let a=s.match(/^(.+?)\s+(대|개|식|세트|SET|m|M|미터|롤|통|본|EA|PCS|㎡|평)\s+(\d+(?:\.\d+)?)\s+([₩\d,]+원?)\s+([₩\d,]+원?)(?:\s+(.*))?$/i);if(a)m=[a[0],a[1],a[3],a[2],a[4],a[5],a[6]];}
 if(!m)return null;
 let name=m[1].replace(/^\d+[.)]?\s+/,'').trim();
 return item(name,'',numeric(m[2]),m[3],numeric(m[4]),numeric(m[5]),"",m[6]);
}
const labels={note:/^비고$/,name:/^(품명|품목|품목명|내역|공사명|작업내용)$/,spec:/^(규격|모델|규격\/모델)$/,qty:/^수량$/,unit:/^단위$/,price:/^(단가|견적단가|판매단가)$/,amount:/^(금액|공급가액|합계금액|공급금액)$/};
function parseWords(words){
 let w=(words||[]).filter(x=>trim(x.text)&&x.bbox&&Number.isFinite(x.bbox.x0)).map(x=>({...x,cx:(x.bbox.x0+x.bbox.x1)/2,cy:(x.bbox.y0+x.bbox.y1)/2,h:x.bbox.y1-x.bbox.y0})); 
 if(!w.length)return [];
 let heights=w.map(x=>x.h).sort((a,b)=>a-b), tol=Math.max(5,heights[Math.floor(heights.length/2)]*.7);
 w.sort((a,b)=>a.cy-b.cy);let lines=[];
 for(const x of w){let line=lines.at(-1);if(!line||Math.abs(line.cy-x.cy)>tol){line={cy:x.cy,words:[]};lines.push(line);}line.words.push(x);}
 for(const l of lines)l.words.sort((a,b)=>a.cx-b.cx);
 let result=[],header=null;
 for(const line of lines){let ws=line.words;
  let keys={};for(let i=0;i<ws.length;i++)for(let n=1;n<=Math.min(3,ws.length-i);n++){
   let chunk=ws.slice(i,i+n);
   if(n>1&&chunk.some((x,j)=>j&&x.bbox.x0-chunk[j-1].bbox.x1>tol*2))continue;
   let t=flat(chunk.map(x=>x.text).join(''));for(const [k,re] of Object.entries(labels))if(re.test(t)&&keys[k]==null)keys[k]=(chunk[0].bbox.x0+chunk.at(-1).bbox.x1)/2;
  }
  if(keys.name!=null&&keys.qty!=null&&keys.price!=null){header=Object.entries(keys).sort((a,b)=>a[1]-b[1]);continue;}
  if(!header)continue;
  let row={};for(const word of ws){let closest=header.reduce((a,b)=>Math.abs(a[1]-word.cx)<=Math.abs(b[1]-word.cx)?a:b);row[closest[0]]=(row[closest[0]]||'')+' '+word.text;}
  let name=trim(row.name),qty=numeric(row.qty),price=numeric(row.price),amount=numeric(row.amount),unit=trim(row.unit);
  if(qty==null&&price==null&&amount==null){attachModel(result,ws.map(w=>w.text).join(' '));continue}
  if(!name||summaryRow.test(flat(name)))continue;
  if(!unit){let m=trim(row.qty).match(/^(\d+(?:\.\d+)?)\s*(대|개|식|m|M|EA|세트)$/);if(m){qty=numeric(m[1]);unit=m[2]}}
  result.push(item(name,row.spec,qty,unit,price,amount,"",row.note));
 }
 return result;
}
function parseText(text){
 let result=[],header=null;
 for(const line of String(text||'').split(/\r?\n/)){
  if(line.includes('|')){
   let cells=line.split('|').map(trim),cols={};cells.forEach((c,i)=>{for(const [k,re] of Object.entries(labels))if(re.test(flat(c)))cols[k]=i;});
   if(cols.name!=null&&cols.qty!=null&&cols.price!=null){header={cols,n:cells.length};continue;}
   if(header&&cells.length===header.n){let c=header.cols,name=cells[c.name],q=numeric(cells[c.qty]),price=numeric(cells[c.price]),amount=numeric(cells[c.amount]);if(name&&!summaryRow.test(flat(name))&&(q!=null||price!=null||amount!=null)){result.push(item(name,cells[c.spec],q,cells[c.unit],price,amount,"",cells[c.note]));continue;}}
  }
  let r=rowText(line);if(r)result.push(r);else attachModel(result,line);
 }
 return {text,items:result.slice(0,400).map((r,i)=>({...r,id:i+1})),summary:{vat:'unknown',final_total:null},warnings:['문서에서 추출한 품목을 원본과 대조하세요.']};
}
function parseOCR(data){
 let text=trim(data.text), rows=parseWords(data.words);
 if(!rows.length)rows=parseText(text).items;
 return {text,items:rows.slice(0,400).map((r,i)=>({...r,id:i+1})),summary:{vat:'unknown',final_total:null},warnings:['사진의 글자·단가·수량은 원본과 대조해 주세요.']};
}
function unique(values){return [...new Set(values.filter(x=>x!=null&&x!==''))]}
function extractSite(input){
 let source=String(input??'').normalize('NFKC'),text=source.replace(/[\u200b-\u200f\u00ad\u2060\ufeff]/g,''), compact=text.replace(/\s+/g,' ');
 let meta={},issues=[],floorMap=new Map(),ambiguous=new Set(),scope={};
 const set=(k,values,label)=>{let a=unique(values);if(a.length===1)meta[k]=a[0];else issues.push(label+(a.length?' — 문서에 여러 값이 있습니다.':' — 문서에서 확인되지 않았습니다.'));};
 const captures=(re,group=1)=>[...compact.matchAll(re)].map(m=>m[group]);
 const factual=text.split(/\r?\n/).filter(l=>!/(?:예를 들어|예시|예:|예를들어|예를 들면)/.test(l)).join('\n');
 // Field-labelled address only; never interpret supplier/recipient addresses as a job site.
 set('site',[...text.matchAll(/^\s*(?:현장명|설치\s*장소|현장\s*위치)\s*[:：|]?\s*([^\n|]{2,65})$/gm)].map(x=>x[1].trim()).filter(x=>!/[?？]|주소,|어디|필요|층수|사진/.test(x)),'현장명');
 const explicit=(label,options)=>{let a=[];for(const o of options){if(new RegExp(label+'\\s*[:：|]?\\s*'+o).test(compact))a.push(o);}return a;};
 let uses=explicit('(?:건물\\s*용도|건물|현장)', ['주택','상가','사무실','공장']);if(!uses.length&&/주택\s*(?:신규|리모델링)/.test(compact))uses=['주택'];set('use',uses,'건물 용도');
 let works=explicit('(?:공사\\s*유형|공사)', ['신규 설치','리모델링 신규 설치','기존 장비 교체','배관 재사용']);if(/기존\s*주택\s*\(?리모델링\s*공사\s*중|리모델링\s*신규\s*설치/.test(compact))works=['리모델링 신규 설치'];set('work',works,'공사 유형');
 let brands=explicit('제조사',['삼성','LG','캐리어']);if(!brands.length){for(const b of ['삼성','LG','캐리어'])if(new RegExp(b+'\\s*(?:시스템\\s*냉난방|실내기|실외기)').test(compact))brands.push(b);}set('brand',brands,'제조사');
 let forms=[];if(/1\s*(?:방향|웨이)\s*천장형|천장형\s*1\s*(?:방향|웨이)/.test(compact))forms.push('천장형 1웨이');if(/4\s*(?:방향|웨이)\s*천장형|천장형\s*4\s*(?:방향|웨이)/.test(compact))forms.push('천장형 4웨이');if(/2\s*(?:방향|웨이)\s*천장형|천장형\s*2\s*(?:방향|웨이)/.test(compact))forms.push('천장형 2웨이');set('form',forms,'실내기 형태');
 let loc=[];if(/(?:각\s*층|층별)\s*실외기실/.test(compact))loc.push('층별 실외기실');loc.push(...explicit('실외기\\s*(?:위치|설치\\s*위치)',['옥상','건물 외벽','지상']));set('location',loc,'실외기 위치');
 for(const m of factual.matchAll(/(\d{1,2})\s*층\s*[:：|]?\s*(\d+(?:\.\d+)?)\s*평/g)){
  let floor=Number(m[1]),area=Number(m[2]);if(!(floor>0&&area>0))continue;
  if(!floorMap.has(floor))floorMap.set(floor,new Set());floorMap.get(floor).add(area);
 }
 // Use grouped per-floor values only with an explicit uniform installation description.
 const ranges=unique(captures(/(\d{1,2})\s*[~～–-]\s*(\d{1,2})\s*층/g,0));
 if(ranges.length){let a=ranges[0].match(/\d+/g).map(Number);if(ranges.every(x=>x.match(/\d+/g).map(Number).join(',')===a.join(',')))for(const n of floorMap.keys())if(n<a[0]||n>a[1])floorMap.delete(n);}
 let uniform=/각\s*층|층별/.test(compact), hp=unique(captures(/(\d+(?:\.\d+)?)\s*마력\s*(?:냉난방\s*)?실외기\s*1\s*대/g).map(Number));
 if(!hp.length)hp=unique(captures(/(?:각\s*층|층별)\s*(\d+(?:\.\d+)?)\s*마력\s*실외기\s*1\s*대/g).map(Number));
 let groupMap=new Map();
 // A capacity followed immediately by its room / equipment and count is stronger than a general area mention.
 if(uniform)for(const m of compact.matchAll(/(\d+(?:\.\d+)?)\s*평(?:형)?\s*(?:거실|방|실내기|거실\s*실내기|방\s*실내기)\s*(\d+)\s*대/g)){
  let cap=Number(m[1]),count=Number(m[2]);if(cap>0&&count>=1&&count<=100){if(!groupMap.has(cap))groupMap.set(cap,new Set());groupMap.get(cap).add(count);}
 }
 // Prefer the explicit statement of per-floor configuration over totals found elsewhere.
 const perFloor=[...compact.matchAll(/(?:각\s*층|층별)\s*\d+(?:\.\d+)?\s*마력\s*실외기\s*1\s*대.{0,10}?(\d+(?:\.\d+)?)\s*평(?:형)?\s*(\d+)\s*대\s*(\d+(?:\.\d+)?)\s*평(?:형)?\s*(\d+)\s*대\s*(?:씩|냉난방)/g)];
 if(perFloor.length){let configs=unique(perFloor.map(m=>JSON.stringify([[Number(m[1]),Number(m[2])],[Number(m[3]),Number(m[4])]].sort((a,b)=>a[0]-b[0]))));if(configs.length===1){groupMap=new Map(JSON.parse(configs[0]).map(([c,n])=>[c,new Set([n])]));}}
 let groups=[];
 for(const [cap,counts] of groupMap){if(counts.size===1)groups.push({capacity:cap,count:[...counts][0],pipe:null,model:''});else issues.push(cap+'평형 수량 — 문서에 여러 값이 있습니다.');}
 if(groups.length===0)issues.push('실내기 용량·대수 — 층별 구성이 확인되지 않았습니다.');
 if(hp.length!==1)issues.push('실외기 용량 — 명확한 층별 값을 입력해 주세요.');
 if(!uniform)issues.push('실외기·실내기 층별 배분을 확인해 주세요.');
 // A labelled room-by-room pipe table: only apply if both room/capacity descriptions are explicit.
 let pipeRows=[...compact.matchAll(/(\d{1,2})\s*층\s+(\d+(?:\.\d+)?)\s*m\s+(\d+(?:\.\d+)?)\s*m\s+(\d+(?:\.\d+)?)\s*m\s+(\d+(?:\.\d+)?)\s*m/g)];
 const roomCaps=(room)=>unique([...compact.matchAll(new RegExp('(\\d+(?:\\.\\d+)?)\\s*평(?:형)?\\s*(?:'+room+'(?:\\s*실내기)?|실내기.{0,14}'+room+')','g'))].map(m=>Number(m[1])).filter(c=>groups.some(g=>g.capacity===c)));
 let living=roomCaps('거실'),bed=roomCaps('방'),pipeByFloor=new Map();
 if(/거실\s*방\s*1\s*방\s*2|거실\s*배관.*방\s*배관/.test(compact)&&living.length===1&&bed.length===1&&living[0]!==bed[0]){
  for(const m of pipeRows){let [n,a,b,c,t]=m.slice(1).map(Number);if(b===c&&Math.abs(a+b+c-t)<.001)pipeByFloor.set(n,{[living[0]]:a,[bed[0]]:b});}
 }
 const floors=[...floorMap].sort((a,b)=>a[0]-b[0]).map(([n,areas])=>{if(areas.size!==1)issues.push(n+'층 면적 — 여러 값이 발견되어 입력이 필요합니다.');let gs=groups.map(g=>({...g,pipe:pipeByFloor.get(n)?.[g.capacity]??null}));return {name:n+'층',area:areas.size===1?[...areas][0]:null,hp:uniform&&hp.length===1?hp[0]:null,outdoorCount:uniform&&/(?:층별|각\s*층)\s*(?:실외기\s*)?1\s*대|실외기\s*1\s*대씩/.test(compact)?1:null,model:'',groups:gs.length?gs:[{capacity:null,count:null,pipe:null,model:''}]};});
 if(!floors.length)issues.push('설치 층수 및 층별 면적 — 파일에서 확인되지 않았습니다.');
 if(floors.some(f=>f.outdoorCount==null))issues.push('층별 실외기 수량을 입력하세요.');
 if(!floors.length||floors.some(f=>f.groups.some(g=>g.pipe==null)))issues.push('실내기 1대당 배관 길이 — 확인되지 않은 항목을 입력하세요.');
 if(/베란다\s*배수구\s*(?:연결|로|배출)|배수\s*(?:방식|위치)\s*[:：]?\s*(?:층별|각\s*층)?\s*베란다\s*배수구/.test(compact)){meta.drainPlace='각 층 베란다 배수구';scope.drain='included';}else issues.push('배수 위치 확인');
 if(/기존\s*천장\s*철거.{0,45}석고보드|천장\s*철거.{0,40}석고보드\s*(?:시공|공사)/.test(compact))meta.ceilingType='기존 천장 철거 후 석고보드 시공';else issues.push('천장 형태 확인');
 if(/실외기실.{0,15}전용\s*전원.{0,12}준비|실외기\s*전용\s*전원.{0,30}준비/.test(compact)){meta.powerState='실외기실 전용 전원 준비';scope.mainPower='excluded';}
 if(/(?:천장\s*철거.{0,30}석고보드|천장\s*철거·복구).{0,30}(?:인테리어\s*(?:업체|공사)|제외|별도)/.test(compact))scope.ceiling='excluded';
 if(/실외기\s*받침대.{0,15}(?:필요|제작|4대분)/.test(compact))scope.stand='included';
 if(/실내기.{0,12}전원선.{0,12}통신선.{0,25}(?:포함|작업\s*범위)|전원·통신선.{0,10}전체\s*시공/.test(compact))scope.power='included';
 if(/진공.{0,12}시운전/.test(compact))scope.vacuum='included';
 if(/냉매\s*배관.{0,15}보온/.test(compact))scope.pipe='included';
 if(/실내기\s*설치\s*(?:및\s*고정|공임)/.test(compact))scope.installIndoor='included';
 if(/실외기\s*설치\s*(?:[0-9]+대|공임)/.test(compact))scope.installOutdoor='included';
 const notes=[];
 let height=compact.match(/층고\s*[:：]?\s*(\d+(?:\.\d+)?)\s*m/);if(height)notes.push('기존 층고 '+height[1]+'m');
 let windowSize=compact.match(/(?:창문|환기창)\s*(?:크기)?\s*(?:약\s*)?(?:가로\s*)?(\d+)\s*(?:cm)?\s*[×xX*]\s*(?:세로\s*)?(\d+)\s*cm/);if(windowSize)notes.push('환기창 '+windowSize[1]+'×'+windowSize[2]+'cm');
 let sill=compact.match(/(?:창문|환기창)\s*하단\s*높이\s*(?:약\s*|바닥에서\s*)?(\d+)\s*cm/);if(sill)notes.push('창 하단 높이 '+sill[1]+'cm');
 if(notes.length)meta.note=notes.join(' · ');
 return {meta,floors,scope,issues};
}
function loadOCR(){if(root.Tesseract)return Promise.resolve(root.Tesseract);return new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js';script.onload=()=>root.Tesseract?resolve(root.Tesseract):reject(Error('OCR 초기화 실패'));script.onerror=()=>{script.remove();reject(Error('OCR 엔진 다운로드 실패'));};document.head.append(script);});}
async function recognizeImage(file,progress=()=>{}){
 let worker;const url=URL.createObjectURL(file);
 try{
  const image=new Image();image.src=url;await image.decode();if(image.naturalWidth*image.naturalHeight>50000000)throw Error('사진이 너무 큽니다. 잘라서 다시 올려 주세요.');
  const ratio=Math.min(1,3800/Math.max(image.naturalWidth,image.naturalHeight));let canvas=document.createElement('canvas');canvas.width=Math.round(image.naturalWidth*ratio);canvas.height=Math.round(image.naturalHeight*ratio);let ctx=canvas.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(image,0,0,canvas.width,canvas.height);
  let tess=await loadOCR();worker=await tess.createWorker(['kor','eng'],1,{logger:m=>progress(m.status==='recognizing text'?'사진 글자 인식 중 '+Math.round(m.progress*100)+'%':'OCR 엔진 준비 중…')});
  const {data}=await worker.recognize(canvas);return parseOCR(data);
 }finally{URL.revokeObjectURL(url);if(worker)await worker.terminate();}
}
const IMAGE_EXT=/\.(?:jpg|jpeg|png|webp|bmp|gif|avif|jfif)$/i;
const CONVERT_IMAGE=/\.(?:tif|tiff|heic|heif)$/i;
const ACCEPT='.xlsx,.xls,.xlsm,.csv,.tsv,.pdf,.docx,.ppt,.pptx,.txt,.rtf,.odt,.ods,.odp,.hwp,.hwpx,.jpg,.jpeg,.png,.webp,.bmp,.gif,.avif,.jfif,.tif,.tiff,.heic,.heif';
async function scanPDF(file,progress){
 const PDF=await import('https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs');
 PDF.GlobalWorkerOptions.workerSrc='https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs';
 const doc=await PDF.getDocument({data:await file.arrayBuffer(),isEvalSupported:false}).promise;let pages=[],all=[];
 try{
  for(let i=1;i<=Math.min(doc.numPages,10);i++){
   progress('PDF '+i+'/'+Math.min(doc.numPages,10)+'쪽 글자 인식 중…');
   const page=await doc.getPage(i),viewport=page.getViewport({scale:1.8}),canvas=document.createElement('canvas');canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
   await page.render({canvasContext:canvas.getContext('2d'),viewport}).promise;
   const blob=await new Promise((resolve,reject)=>canvas.toBlob(x=>x?resolve(x):reject(Error('PDF 이미지 변환 실패')),'image/png'));
   let d=await recognizeImage(blob,m=>progress(i+'쪽 · '+m));pages.push(d.text);all.push(...d.items);page.cleanup();
  }
  return {text:pages.join('\n'),items:all.map((r,i)=>({...r,id:i+1})),summary:{},warnings:['스캔 PDF 자동 인식 결과입니다. 원본과 대조하세요.',...(doc.numPages>10?['처음 10쪽만 OCR 처리했습니다. 남은 페이지는 분리해서 가져오세요.']:[])]};
 }finally{await doc.destroy();}
}
async function readFile(file,base,progress=()=>{}){
 if(file.size>20*1024*1024)throw Error('파일당 20MB 이하로 선택해 주세요.');
 if(IMAGE_EXT.test(file.name))return recognizeImage(file,progress);
 if(CONVERT_IMAGE.test(file.name)){progress('사진을 PNG로 변환하는 중…');const form=new FormData();form.append('file',file);const res=await fetch(base+'/api/quotes/image-preview',{method:'POST',body:form});if(!res.ok)throw Error('사진 변환 실패. JPG 또는 PNG로 저장해 주세요.');const result=await recognizeImage(await res.blob(),progress);result.warnings.push('여러 프레임이 있는 사진은 첫 프레임만 분석했습니다.');return result;}
 const fd=new FormData();fd.append('file',file);const r=await fetch(base+'/api/quotes/analyze',{method:'POST',body:fd});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'문서 읽기 실패');
 if(/\.pdf$/i.test(file.name)&&String(d.text||'').replace(/\s/g,'').length<25)return scanPDF(file,progress);
 if(!d.items?.length){const parsed=parseText(d.text);d.items=parsed.items;d.warnings=[...(d.warnings||[]),...parsed.warnings];}
 return d;
}
const api={brand,takesMaker,isShared,needsMaker,parseOCR,parseText,extractSite,recognizeImage,readFile,classify,category,numeric,item,rowText,IMAGE_EXT,ACCEPT};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.QuoteImport=api;
})(typeof window!=='undefined'?window:globalThis);

