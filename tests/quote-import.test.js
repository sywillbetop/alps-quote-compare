const assert=require('node:assert/strict'),Q=require('../quote-import');
let d=Q.parseText('품목 | 규격 | 수량 | 단위 | 단가 | 금액\n실내기 | 10평 | 2 | 대 | 180,000 | 360,000');
assert.equal(d.items.length,1);assert.equal(d.items[0].unit_price,180000);
let row=Q.rowText('드레인 배관 5 m 12,000 60,000');assert.equal(row.quantity,5);assert.equal(row.unit_price,12000);
assert.equal(Q.rowText('총합계 3 900,000'),null);
let x=Q.extractSite('건물 용도: 주택\n제조사: 삼성\n1층 22평\n2층 18평\n층별 실외기 1대\n각 층 5마력실외기1대에 8평2대 12평1대씩 냉난방');
assert.deepEqual(x.floors.map(f=>f.area),[22,18]);assert.equal(x.floors[0].hp,5);
assert.equal(x.floors[0].groups.length,2);assert(x.issues.some(i=>i.includes('배관')));
console.log('Document/estimate import tests passed');
