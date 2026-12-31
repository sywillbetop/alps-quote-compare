const assert=require('node:assert/strict'),Q=require('../quote-import');
let d=Q.parseText('품목 | 규격 | 수량 | 단위 | 단가 | 금액\n실내기 | 10평 | 2 | 대 | 180,000 | 360,000');
assert.equal(d.items.length,1);assert.equal(d.items[0].unit_price,180000);
let row=Q.rowText('드레인 배관 5 m 12,000 60,000');assert.equal(row.quantity,5);assert.equal(row.unit_price,12000);
assert.equal(Q.rowText('총합계 3 900,000'),null);
let x=Q.extractSite('건물 용도: 주택\n제조사: 삼성\n1층 22평\n2층 18평\n층별 실외기 1대\n각 층 5마력실외기1대에 8평2대 12평1대씩 냉난방');
assert.deepEqual(x.floors.map(f=>f.area),[22,18]);assert.equal(x.floors[0].hp,5);
assert.equal(x.floors[0].groups.length,2);assert(x.issues.some(i=>i.includes('배관')));
assert.equal(Q.brand('휘센 실내기'),'LG');assert.equal(Q.brand('무풍 4way'),'삼성');assert.equal(Q.brand('DAIKIN'),'다이킨');assert.equal(Q.brand('ALGORITHM'),'');
console.log('Document/estimate import tests passed');
assert.equal(Q.needsMaker({category:'제품',name:'천정형(4웨이)',spec:'',note:''}),true);
assert.equal(Q.needsMaker({category:'제품',name:'천정형(4웨이)',spec:'',note:'삼성'}),false);
assert.equal(Q.needsMaker({category:'시공',name:'실외기시설공임',spec:'',note:''}),false);
assert.equal(Q.takesMaker('시스템분지관'),true);assert.equal(Q.takesMaker('실외기받침대'),false);
const B=require('../quote-builder');assert.equal(B.comparison(100,{reference:80,status:'benchmark',same_unit:true,other_brand:'LG'}).label,'타사(LG) 참고');
assert.equal(Q.takesMaker('유선리모컨'),true);
for(const hose of ['실내기유연호스','플렉시블 호스','후렉시블호스']){assert.equal(Q.takesMaker(hose),false,hose);assert.equal(Q.isShared(hose),true,hose)}
assert.equal(Q.isShared('후렉시블배관공사'),false);

for(const {name,spec,note,unit,model,section,category} of require('./fixtures/classify_cases.json')){
 const result=Q.classify(name,spec,note,unit,model,section);
 assert.equal(result.category,category,name+' '+spec);
 assert.ok(result.category_reason);
 assert.equal(result.section,section||'');
}
assert.equal(Q.parseText('품명|규격|수량|단위|단가|금액|비고\n실내기||1|식|100|100|해체').items[0].category,'시공');

const continued=Q.parseText('실외기 1식 100 100\n(ZZ123ABC)').items[0];
assert.equal(continued.model,'ZZ123ABC');
assert.equal(continued.category,'제품');
