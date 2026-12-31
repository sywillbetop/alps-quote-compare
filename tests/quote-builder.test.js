const assert=require('node:assert/strict');
const {buildItems,calculateTotals,comparison}=require('../quote-builder.js');
const floors=Array.from({length:2},()=>({area:24,hp:5,outdoorCount:1,groups:[{capacity:12,count:2,pipe:7},{capacity:8,count:1,pipe:5}]}));
const q=buildItems(floors,{pipe:'included',stand:'included',ceiling:'excluded'},'테스트','천장형');
assert.equal(q.area,48);assert.equal(q.indoor,6);assert.equal(q.outdoor,2);assert.equal(q.pipe,38);
assert.equal(q.items.find(i=>i.name==='실외기 받침대').quantity,2);
assert(!q.items.some(i=>i.name.includes('철거')));
assert.equal(calculateTotals([{quantity:2,unit_price:100},{quantity:1,unit_price:null}],true).missing,1);
assert.equal(calculateTotals([{quantity:2,unit_price:100}],true).total,220);
assert.equal(comparison(120,{reference:100,status:'reference'}).pct,20);
const singleSource={reference:100,status:'reference',count:1};
assert.deepEqual(comparison(120,singleSource),{label:'참고 가격 (출처 1곳)',className:'neutral'});
assert.equal(comparison(120,{...singleSource,count:2}).pct,20);
assert.equal(comparison(120,{...singleSource,kind:'procurement'}).pct,20);
assert.equal(comparison(120,{...singleSource,status:'manual'}).pct,20);
assert.equal(comparison(80,{reference:100,status:'benchmark',same_unit:true}).delta,-20);
assert.equal(comparison(120,{reference:100,status:'benchmark',same_unit:false}).label,'단위 다름');
console.log('Quote builder tests passed');

for(const match_level of ['keyword','components']){
 const result={...singleSource,match_level,count:2};
 assert.deepEqual(comparison(120,result),{label:'참고 가격',className:'neutral'});
 assert.equal(comparison(120,{...result,count:1}).label,'참고 가격 (출처 1곳)');
 assert.equal(comparison(120,{...result,status:'manual'}).pct,20);
 assert.equal(comparison(120,{...result,kind:'procurement'}).pct,20);
 assert.equal(comparison(120,{...result,status:'benchmark',same_unit:true}).pct,20);
 assert.equal(comparison(120,{...result,fixed:true}).label,'고정 참고가');
}
for(const match_level of ['exact','suffix'])
 assert.equal(comparison(120,{...singleSource,match_level,count:2}).pct,20);
