const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.style={};this.value='';this.textContent='';this.hidden=false}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 setAttribute(){}
 addEventListener(){}
 scrollIntoView(){}
 focus(){}
 click(){}
 querySelector(selector){const m=selector.match(/data-row-index="(\d+)"/);return m?this.children.find(c=>c.dataset.rowIndex===m[1]):null}
 get valueAsNumber(){return this.value===''?NaN:Number(this.value)}
}
const elements={},document={createElement:tag=>new Element(tag),getElementById:id=>elements[id]??=new Element('div')};
const QuoteImport={...require('../quote-import'),category:()=>'시공'};
const script=[...fs.readFileSync(path.join(__dirname,'../index.html'),'utf8').matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
const fixture=[
 {id:1,name:'냉매배관공사',quantity:20,unit:'M',unit_price:null,amount:null,source:{quantity:'20',unit:'M',unit_price:'',amount:'재사용'},row:25,sheet:'Sheet1'},
 {id:2,name:'철거공사',quantity:null,unit:'',unit_price:null,amount:1200000,source:{quantity:'',unit:'',unit_price:'',amount:'1200000'},row:32,sheet:'Sheet1'},
 {id:3,name:'시설공임',quantity:2,unit:'식',unit_price:300000,amount:700000,source:{quantity:'2',unit:'식',unit_price:'300000',amount:'700000'},row:33,sheet:'Sheet1'},
 {id:4,name:'타공',quantity:9,unit:'구',unit_price:55556,amount:500000,source:{quantity:'9',unit:'구',unit_price:'',amount:'500000'},row:34,sheet:'Sheet1'}
];
const run=new Function('document','QuoteImport','fixture','assert','QuoteExtras','Blob','URL','setTimeout',script+`
rows=structuredClone(fixture).map(r=>({...r,category:"시공"}));rows.forEach(r=>prepareReview(r,true));renderReview();
assert.equal(rows.filter(pending).length,2);
const market={status:'reference',count:2,reference:200000};
assert.equal(reviewedAmount(rows[2]),700000);
assert.equal(comparable(rows[2]),true);
assert.equal(getDiff(rows[2],market),null);
assert.doesNotMatch(badge(rows[2],market).textContent,/%|높음|낮음/);
assert.equal($('reviewRows').children[2].children[5].children.at(-1).hidden,false);
rows[2].past={min:100000,median:150000,max:200000,count:3};
const pastLabel=extraRow(rows[2],market).children[0].children[0];
assert.match(pastLabel,/150,000/);
assert.doesNotMatch(pastLabel,/%|높음|낮음/);
results.set(rows[2].id,market);
$('export').onclick();
const csv=URL.csv.split('\\n')[3];
assert.match(csv,/"200,000원","","참고 가격 · 수량×단가≠금액"/);
assert.doesNotMatch(csv,/%|높음|낮음/);
const unknown={...rows[2],category:''};
assert.equal(comparable(unknown),false);
assert.equal(badge(unknown).textContent,'분류 확인 필요');
assert.equal(blankReview().category,'');
const card=i=>$('checks').children.find(x=>x.dataset.rowIndex===String(i));
const click=(i,label)=>card(i).children.find(x=>x.tag==='button'&&x.textContent.includes(label)).onclick();
assert(card(0).children.some(x=>x.textContent.includes('재사용')));
click(0,'시장가격 비교에서 제외');assert.equal(rows[0].excluded,true);assert.equal(reviewedAmount(rows[0]),null);
click(1,'원본 1,200,000원 사용');assert.equal(rows[1].quantity,1);assert.equal(rows[1].unit_price,1200000);
click(2,'직접 금액 입력');const form=card(2).children.find(x=>x.className==='exception-form');assert.equal(form.hidden,false);
form.children[2].children[1].value='800000';form.children.at(-1).onclick();
assert.equal(getDiff(rows[2],market),100);assert.equal(rows[2].unit_price,400000);assert.equal(reviewedAmount(rows[2]),800000);assert.equal(rows[2].originalAmount,700000);
assert.equal(reviewedAmount(rows[3]),500000);assert.equal(rows.filter(pending).length,0);
click(1,'선택 변경');click(1,'시장가격 비교에서 제외');assert.equal(reviewedAmount(rows[1]),1200000);assert.equal(comparable(rows[1]),false);
assert.equal(rows.reduce((a,r)=>a+(reviewedAmount(r)??0),0),2500000);
assert.equal(rows.filter(comparable).reduce((a,r)=>a+reviewedAmount(r),0),1300000);
assert.equal(excludedResult(rows[0]).status,'excluded');
console.log('Quote exception choices passed');
`);
run(document,QuoteImport,fixture,assert,{pastBox:require('../quote-extras').pastText},
 class Blob{constructor(parts){this.csv=parts.join('')}},
 {createObjectURL(blob){this.csv=blob.csv}},()=>{});
new Function('document','QuoteImport','assert',script+`
rows=[{id:1,name:'천정형(4웨이)',category:'제품',note:'',quantity:1,unit:'대',unit_price:1,amount:1}];renderReview();
assert.equal($('makerBox').hidden,false);
$('maker').value='';$('confirmReview').onclick();assert($('reviewError').textContent.includes('제조사'));
rows=[{id:1,name:'천정형(4웨이)',category:'제품',note:'삼성',quantity:1,unit:'대',unit_price:1,amount:1}];renderReview();assert.equal($('makerBox').hidden,true);
`)(document,QuoteImport,assert);

const estimate=[...fs.readFileSync(path.join(__dirname,'../estimate.html'),'utf8').matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
new Function(estimate);
const functions=['importItem','amount','amountMismatch'].map(name=>{
 const start=estimate.indexOf('function '+name+'(');
 return estimate.slice(start,estimate.indexOf('\nfunction ',start));
});
new Function('QuoteImport','assert',functions.join('\n')+`
const item=importItem({name:'실내기',category:'',unit:'식',quantity:2,unit_price:100,amount:250},{meta:{}},'');
assert.equal(item.category,'');
assert.equal(item.review,false);
assert.equal(amountMismatch(item),true);
assert.equal(amount(item),250);
item.fixed_amount=null;
assert.equal(amountMismatch(item),false);
assert.equal(amount(item),200);
`)(QuoteImport,assert);

const vaultWindow={};
new Function('window',fs.readFileSync(path.join(__dirname,'../quote-vault.js'),'utf8'))(vaultWindow);
for(const category of ['',undefined,'기타']){
 assert.equal(vaultWindow.QuoteVault.cleanItem({category}).category,'');
}
new Function('document','QuoteImport','assert',script+`
rows=[{...blankReview(),name:'실내기',category:'',excluded:true}];
renderReview();
$('vaultSave').onclick();
assert.match($('reviewError').textContent,/분류/);
const cells=$('reviewRows').children[0].children;
const select=cells[6].children[1];
assert.equal(select.value,'');
select.value='시공';select.onchange();
const name=cells[0].children.find(x=>x.tag==='input');
name.value='실내기';name.oninput();
assert.equal(rows[0].category,'시공');
`)(document,QuoteImport,assert);
