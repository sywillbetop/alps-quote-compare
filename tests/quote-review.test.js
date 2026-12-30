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
const run=new Function('document','QuoteImport','fixture','assert',script+`
rows=structuredClone(fixture);rows.forEach(r=>prepareReview(r,true));renderReview();
assert.equal(rows.filter(pending).length,3);
const card=i=>$('checks').children.find(x=>x.dataset.rowIndex===String(i));
const click=(i,label)=>card(i).children.find(x=>x.tag==='button'&&x.textContent.includes(label)).onclick();
assert(card(0).children.some(x=>x.textContent.includes('재사용')));
click(0,'시장가격 비교에서 제외');assert.equal(rows[0].excluded,true);assert.equal(reviewedAmount(rows[0]),null);
click(1,'원본 1,200,000원 사용');assert.equal(rows[1].quantity,1);assert.equal(rows[1].unit_price,1200000);
click(2,'직접 금액 입력');const form=card(2).children.find(x=>x.className==='exception-form');assert.equal(form.hidden,false);
form.children[2].children[1].value='800000';form.children.at(-1).onclick();
assert.equal(rows[2].unit_price,400000);assert.equal(reviewedAmount(rows[2]),800000);assert.equal(rows[2].originalAmount,700000);
assert.equal(reviewedAmount(rows[3]),500000);assert.equal(rows.filter(pending).length,0);
click(1,'선택 변경');click(1,'시장가격 비교에서 제외');assert.equal(reviewedAmount(rows[1]),1200000);assert.equal(comparable(rows[1]),false);
assert.equal(rows.reduce((a,r)=>a+(reviewedAmount(r)??0),0),2500000);
assert.equal(rows.filter(comparable).reduce((a,r)=>a+reviewedAmount(r),0),1300000);
assert.equal(excludedResult(rows[0]).status,'excluded');
console.log('Quote exception choices passed');
`);
run(document,QuoteImport,fixture,assert);
new Function('document','QuoteImport','assert',script+`
rows=[{id:1,name:'천정형(4웨이)',category:'제품',note:'',quantity:1,unit:'대',unit_price:1,amount:1}];renderReview();
assert.equal($('makerBox').hidden,false);
$('maker').value='';$('confirmReview').onclick();assert($('reviewError').textContent.includes('제조사'));
rows=[{id:1,name:'천정형(4웨이)',category:'제품',note:'삼성',quantity:1,unit:'대',unit_price:1,amount:1}];renderReview();assert.equal($('makerBox').hidden,true);
`)(document,QuoteImport,assert);
