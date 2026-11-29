const test=require('node:test');
const assert=require('node:assert/strict');
const chart=require('../site/whatif-v6/assets/scenario-stress-chart.js');
function fixture(){return {
  id:'anchor-test',horizon:5,at:'2026-11-27T06:30:00Z',
  priceSnapshot:{'005930':{price:82000,at:'2026-11-27T06:30:00Z'}},
  stressResult:{model:'ridge',horizon_trading_days:5,model_context:{as_of_trading_date:'2026-11-09'},
    portfolio_hypothetical_pnl_krw:20000,portfolio_shock_incremental_pnl_krw:10000,
    assets:[{asset_id:'005930',holding_krw:1000000,baseline_model_return_pct:1,scenario_return_pct:2,
      baseline_pnl_krw:10000,hypothetical_pnl_krw:20000,shock_incremental_pnl_krw:10000,
      model_interval_90_return_pct:{lower:-3,upper:5}}]}};}
const daily=[{at:'2026-11-26',observedAt:'2026-11-26T06:30:00Z',price:79000,open:78000,high:80000,low:77000,interval:'1d'},
 {at:'2026-11-27',observedAt:'2026-11-27T06:29:00Z',price:81000,open:80000,high:83000,low:79500,interval:'1d'}];
for(const period of ['day','week','month','year','minute-1','tick'])for(const representation of ['line','candle','ohlc']){
 test(`PLAY quote meets historical endpoint: ${period}/${representation}`,()=>{
  const run=fixture(),before=JSON.stringify(run.stressResult);
  const raw=period==='tick'||period.startsWith('minute')?daily.map((r,i)=>({...r,at:`2026-11-27T06:${28+i}:00Z`,observedAt:`2026-11-27T06:${28+i}:00Z`,interval:'minute'})):daily;
  const html=chart.render({run,state:{period,representation,compareAssets:['005930']},priceSeries:{'005930':raw}});
  const start=Number(html.match(/data-forecast-start="([^"]+)"/)[1]);
  assert.equal(Number(html.match(/data-history-end="([^"]+)"/)[1]),start);
  if(representation==='line'){
   const points=html.match(/<polyline points="([^"]+)" class="fig-stress-actual-line"/);
   if(points)assert.ok(Math.abs(Number(points[1].split(' ').at(-1).split(',')[0])-start)<.1);
  }
  assert.equal((html.match(/class="fig-stress-forecast-point /g)||[]).length,15);
  assert.equal(JSON.stringify(run.stressResult),before,'model outputs stay unchanged');
  assert.match(html,/82,000/);
 });
}
test('later real quotes do not move the saved PLAY anchor',()=>{
 const run=fixture();
 const html=chart.render({run,state:{period:'day',representation:'line',compareAssets:['005930']},
   priceSeries:{'005930':[...daily,{at:'2026-11-30',observedAt:'2026-11-30T00:01:00Z',price:85000,interval:'1d'}]},
   quoteHistory:{range:{days:[],latest:{'005930':{at:'2026-11-30T00:01:00Z',price:85000}}}}});
 assert.match(html,/fig-post-play-actual/);
 assert.equal(run.priceSnapshot['005930'].price,82000);
});
test('viewing an earlier date range never inserts the PLAY quote into that range',()=>{
 const html=chart.render({run:fixture(),state:{period:'day',representation:'line',compareAssets:['005930']},
   priceSeries:{'005930':[daily[0]]},quoteHistory:{showProjection:false}});
 assert.match(html,/data-period-count="1"/);
 assert.match(html,/data-forecast-days="0"/);
 assert.doesNotMatch(html,/fig-stress-forecast-point|테스트 시작/);
});
