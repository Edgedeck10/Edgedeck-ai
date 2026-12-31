const fs=require('fs'),vm=require('vm'),assert=require('assert');let src=fs.readFileSync(__dirname+'/app.js','utf8');let ctx={document:{addEventListener(){}},AbortController,Response,DecompressionStream,setTimeout,clearTimeout,report:{generated_at:'same'},fetch:async()=>({ok:true,json:async()=>({generated_at:'same'})}),$:()=>({disabled:false}),renderKpis:()=>{},Date};vm.createContext(ctx);vm.runInContext(src.slice(src.indexOf('let refreshPromise'),src.indexOf('function renderKpis')),ctx);
(async()=>{let calls=0;ctx.fetch=async()=>{calls++;return {ok:true,json:async()=>({generated_at:'same'})}};await Promise.all([ctx.load(),ctx.load(),ctx.load()]);assert.equal(calls,1);let model={distribution_id:'a'},feed={distributions:{a:[{'0':1}]},player_logs:{p:{model}},ai_selections:{}};ctx.hydrateFeed(feed);assert.equal(model.draw_histograms,feed.distributions.a);ctx.fetch=async(u,{signal})=>({ok:true,json:()=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted'))))});await assert.rejects(ctx.fetchFeed('test',false,5),/aborted/);console.log('Unchanged feed avoids downloads; overlapping loads coalesce; body timeout and distribution hydration verified');})();

let coverageCalls=0;const view={document:{querySelectorAll:()=>[],querySelector:()=>({scrollIntoView(){}})},renderHealth(){},renderEngineHealth(){},renderCoverageStatus(){coverageCalls++}};
vm.createContext(view);vm.runInContext(src.slice(src.indexOf('function go('),src.indexOf("document.querySelectorAll('[data-nav]')")),view);view.go('data');assert.equal(coverageCalls,1);console.log('Coverage remains visible after opening Data & model');

const lines={report:{game_evidence:{}},buydownQuotes:new Map(),enginePrice:()=>null,fair:p=>p>=.5?-Math.round(100*p/(1-p)):Math.round(100*(1-p)/p),decimal:o=>o<0?1-100/o:1+o/100};
vm.createContext(lines);
vm.runInContext(src.slice(src.indexOf('function erf('),src.indexOf('function normalCdf(')),lines);
vm.runInContext(src.match(/^function normalCdf.*$/m)[0],lines);
vm.runInContext(src.slice(src.indexOf('function footballWholeTeamLine('),src.indexOf('function enrich('))+src.slice(src.indexOf('function isUclTeamMarket('),src.indexOf('function wholeFootballCard(')),lines);
vm.runInContext(src.slice(src.indexOf('function gameLineModel('),src.indexOf('function optionLabel(')),lines);
vm.runInContext(src.slice(src.indexOf('function buydownReturn('),src.indexOf('function buydownPanel(')),lines);
const spread={id:'s',sport:'NFL',market:'Spread',side:'away',line:5.5,projection:-4,sd:12,probability:.53,fair_odds:-113,odds:-110};
const options=lines.gameOptions(spread),seven=lines.gameLineModel(spread,7),sevenHalf=options.find(x=>x.line===7.5);
assert(seven.push>0);
assert.equal(sevenHalf.push,0);
assert(sevenHalf.probability>seven.probability);
assert.equal(lines.gameOptions({...spread,market:'Total',side:'Under',line:40.5})[1].line,41.5);
assert.equal(lines.gameOptions({...spread,market:'Total',side:'Over',line:40.5})[1].line,39.5);
const yards=lines.gameOptions({...spread,player_id:'p',market:'Receiving yards',side:'Over',line:109.5,projection:110,sd:24});
assert.deepEqual(Array.from(yards,x=>x.line),[109.5,104.5,99.5]);
lines.buydownQuotes.set(sevenHalf.id,-110);
assert.equal(lines.preferredGameOption(options).id,sevenHalf.id);
lines.buydownQuotes.set(sevenHalf.id,-800);
assert.notEqual(lines.preferredGameOption(options).id,sevenHalf.id);
console.log('Spread pushes, total direction, football yardage and quote ranking verified');

const soccerInputs={sport:{value:''},day:{value:''},search:{value:''}};
const prices={lines:[{market:'Moneyline',side:'draw',odds:250}]};
const fixtures=[
 {id:'SOC-775:1',espn_id:'1',sport:'SOC-775',event:'Cup match',day:'2026-12-08',state:'in',prices},
 {id:'EPL:2',espn_id:'2',sport:'EPL',event:'League match',day:'2026-12-08',competition:'English Premier League',prices},
 {id:'SOC-775:3',espn_id:'3',sport:'SOC-775',event:'Tomorrow cup match',day:'2026-12-09',prices},
 {id:'SOC-775:4',espn_id:'4',sport:'SOC-775',event:'Unpriced match',day:'2026-12-08'}
];
const schedule={report:{day:'2026-12-08',soccer_fixtures:fixtures,games:[fixtures[1]],golf_tournaments:[{id:'9',sport:'PGA',event:'Golf open',day:'2026-12-10',end_day:'2026-12-13'}]},$:id=>soccerInputs[id],active:()=>true};
vm.createContext(schedule);
vm.runInContext(src.slice(src.indexOf('const SPORT_GROUPS'),src.indexOf('function selectSportGroup')),schedule);
vm.runInContext(src.slice(src.indexOf('function browseGames('),src.indexOf('function renderGameIndex(')),schedule);
vm.runInContext("selectedSportGroup='soccer'",schedule);
assert.deepEqual(Array.from(schedule.browseGames(),g=>g.id),['EPL:2','SOC-775:1']);
soccerInputs.sport.value='SOC-775';
assert.equal(schedule.browseGames()[0].fixtureOnly,true);
soccerInputs.day.value='2026-12-09';
assert.deepEqual(Array.from(schedule.browseGames(),g=>g.id),['SOC-775:3']);
console.log('Soccer league/date filters, live fixtures and modeled match deduplication verified');
const quoteView={...fixtures[1],sport:'EPL',state:'pre',home:{name:'Hull'},away:{name:'Tottenham'},start:'2026-12-14T20:00Z',
 source_url:'https://example.com',prices:{book:'DraftKings',observed_at:'2026-12-14T15:00Z',lines:[
  {market:'Moneyline',side:'home',odds:340},{market:'Moneyline',side:'draw',odds:265},{market:'Moneyline',side:'away',odds:-120}]}};
Object.assign(schedule,{esc:String,odd:o=>o>0?'+'+o:String(o),date:String,safeUrl:String});
const quoteHtml=schedule.soccerFixtureCard(quoteView);
assert.match(quoteHtml,/Moneyline quotes only/);
for(const q of ['Hull','Draw','Tottenham','+340','+265','-120'])assert(quoteHtml.includes(q));
assert.doesNotMatch(schedule.soccerFixtureCard({...quoteView,sport:'SOC-775'}),/Moneyline quotes only/);
const testHistory={esc:String};
vm.createContext(testHistory);
vm.runInContext(src.slice(src.indexOf('const soccerDrawAudits='),src.indexOf('function renderHistory(')),testHistory);
const liver={id:'opportunity-4.2.0|EPL:401878743|team|Moneyline|Liverpool|home|None',bookmaker:'DraftKings',odds:-120,outcome:'push'};
assert.match(testHistory.soccerMoneylineCorrection(liver),/Audit: loss/);
assert.equal(testHistory.soccerMoneylineCorrection({...liver,odds:100}),'');
const audited=vm.runInContext('soccerDrawAudits',testHistory);
assert.equal(Object.keys(audited).length,12);
for(const [id,audit] of Object.entries(audited)){
 assert.match(testHistory.soccerMoneylineCorrection({id,bookmaker:'DraftKings',odds:audit[0],outcome:'push'}),/Audit: loss/);
 assert.equal(testHistory.soccerMoneylineCorrection({id,bookmaker:'DraftKings',odds:audit[0],outcome:0}),'');
}



vm.runInContext("selectedSportGroup='golf'",schedule);
soccerInputs.sport.value='PGA';
soccerInputs.day.value='2026-12-12';
assert.equal(schedule.browseGames()[0].golfTournament,true);
soccerInputs.day.value='2026-12-14';
assert.equal(schedule.browseGames().length,0);

const golfPicks=JSON.parse(fs.readFileSync(__dirname+'/golf-picks.json','utf8'));
assert(Number.isFinite(Date.parse(golfPicks.published_at)));
assert(Array.isArray(golfPicks.events));
for(const g of golfPicks.events){
 assert(g.tournament && g.sport && g.analysis && g.start_date<=g.end_date);
 assert(Array.isArray(g.picks));
 for(const p of g.picks){
  assert(p.selection && p.market && p.book && p.odds_url.startsWith('https://'));
  assert(Number.isInteger(p.odds) && Math.abs(p.odds)>=100);
 }
}
const projected={sport:'PGA',tournament:'Quoted Open',start_date:'2026-12-10',end_date:'2026-12-13',
 analysis:'Tournament context',picks:[{rank:1,selection:'Example Golfer',market:'Top 10',book:'Example Book',
 odds:150,odds_url:'https://example.com',analysis:'Three recent top 10s'}]};
Object.assign(schedule,{esc:String,odd:o=>'+'+o,pct:p=>(p*100).toFixed(1)+'%',implied:o=>100/(100+o),date:String,safeUrl:String});
schedule.report.golf_picks={published_at:'2026-12-09T01:45:00Z',events:[projected]};
soccerInputs.day.value='2026-12-12';
assert.match(schedule.golfPicksPanel(),/Example Golfer/);
assert.match(schedule.golfPicksPanel(),/40.0% break-even/);
soccerInputs.day.value='';
schedule.report.day='2026-12-14';
assert.doesNotMatch(schedule.golfPicksPanel(),/Example Golfer/);
vm.runInContext("selectedSportGroup='soccer'",schedule);
soccerInputs.sport.value='';
assert.equal(schedule.golfPicksPanel(),'');
console.log('Golf picks display with sourced prices and expire after the event');

(async()=>{
 const archived=JSON.parse(fs.readFileSync(__dirname+'/ucl-reviewed-picks.json','utf8'))['401915368'];
 const row={id:'ucl',event_id:'SOC-775:401915368',sport:'SOC-775',market:archived.market,side:archived.side,line:archived.line,odds:archived.odds,probability:.51592,push_probability:.2179,fair_odds:-194,projection:2.61,sd:1.62,ucl_reviewed:true};
 const inputs=new Proxy({}, {get:(obj,key)=>obj[key]??={get value(){return this.input??''},set value(v){this.input=String(v)}}});
 const lab={document:{getElementById:id=>inputs[id]},all:()=>[row],ensureDetails:async()=>{},go(){},
  toast:msg=>{throw Error(msg)},normalCdf:()=>{throw Error('must not use normal fallback')},
  evidencePanel:()=>'',Date,labRow:null,labOutput:null};
 vm.createContext(lab);
 vm.runInContext(src.slice(src.indexOf('const $='),src.indexOf('const date='))+
  src.slice(src.indexOf('function label('),src.indexOf('const SPORT_GROUPS'))+
  src.slice(src.indexOf('function isUclTeamMarket('),src.indexOf('function card('))+
  src.slice(src.indexOf('async function openLab('),src.indexOf("$('labCalculate').onclick")),lab);
 await lab.openLab('ucl');
 assert(inputs.labLine.disabled && inputs.labSide.disabled);
 assert.match(inputs.labResult.innerHTML,/51\.6%/);
 assert.match(inputs.labResult.innerHTML,/21\.8%/);
 assert.match(inputs.labResult.innerHTML,/-194/);
 assert.match(inputs.labResult.innerHTML,/edge 18\.3 pp/);
 assert.equal(lab.quoteSource(row),'BetSharp');
 assert.equal(lab.quoteSource({...row,ucl_reviewed:false}),'ESPN');
 assert.equal(lab.quoteSource(lab.labOutput),'your entry');
 assert.equal(lab.labOutput.probability,row.probability);
 assert.equal(lab.labOutput.push_probability,row.push_probability);
 assert.equal(lab.labOutput.fair_odds,row.fair_odds);
 inputs.labOdds.value='-110';lab.calculateLab();
 assert.equal(lab.labOutput.probability,row.probability);
 assert.equal(lab.labOutput.fair_odds,row.fair_odds);
 assert.equal(lab.labOutput.push_probability,row.push_probability);
 assert.match(inputs.labResult.innerHTML,/edge 13\.6 pp/);
 inputs.labOdds.value='';lab.calculateLab();
 assert.equal(lab.labOutput.edge_pp,null);
 assert.equal(lab.labOutput.expected_roi_pct,null);
 inputs.labSide.value='Over';lab.calculateLab();
 assert.equal(lab.labOutput,null);
 assert(inputs.labAdd.disabled);
 inputs.labSide.value='Under';inputs.labLine.value='2.5';lab.calculateLab();
 assert.equal(lab.labOutput,null);
 assert.match(inputs.labResult.textContent,/published side and line/);
 assert.equal(lines.gameOptions(row).length,1);
 assert.equal(lines.gameOptions(row)[0].push,.2179);
 const cincy={...row,id:'cincy',sport:'NFL',market:'Spread',side:'home',line:2.5,odds:-103,
  projection:.83,sd:13,probability:.61807,raw_probability:.601,calibration_games:125,fair_odds:-162};
 const clipNormal=lab.normalCdf;
 lab.all=()=>[cincy];await lab.openLab('cincy');
 assert.equal(lab.labOutput.probability,.61807);
 assert.equal(lab.labOutput.raw_probability,.601);
 assert.equal(lab.labOutput.calibration_games,125);
 assert.equal(lab.labOutput.push_probability,0);
 assert.equal(lab.labOutput.fair_odds,-162);
 assert(Math.abs(lab.labOutput.expected_roi_pct-21.81)<.01);
 assert.equal(inputs.labLine.disabled,false);
 inputs.labOdds.value='-110';lab.calculateLab();
 assert.equal(lab.labOutput.probability,.61807);
 assert.equal(lab.labOutput.fair_odds,-162);
 assert(Math.abs(lab.labOutput.expected_roi_pct-18)<.01);
 lab.normalCdf=()=>.4;lab.enginePrice=()=>null;
 inputs.labLine.value='3.5';lab.calculateLab();
 assert.equal(lab.labOutput.probability,.6);
 assert.equal(lab.labOutput.calibration_games,0);
 inputs.labLine.value='3';lab.calculateLab();
 assert.equal(lab.labOutput,null);
 const byu={...cincy,id:'byu',sport:'NCAAF',line:-1.5,odds:-115,probability:.54134,fair_odds:-118};
 const buffalo={...cincy,id:'buffalo',sport:'NCAAF',market:'Total',side:'Over',line:57.5,odds:-118,probability:.5482,fair_odds:-121};
 for(const pick of [byu,buffalo]){
  lab.all=()=>[pick];await lab.openLab(pick.id);
  assert.equal(lab.labOutput.probability,pick.probability);
  assert.equal(lab.labOutput.fair_odds,pick.fair_odds);
  assert(lab.labOutput.expected_roi_pct>0);
 }
 inputs.labSide.value='Under';lab.calculateLab();
 assert.equal(lab.labOutput.probability,.4);
 lab.normalCdf=clipNormal;
 console.log('Half-point football repricing preserves the forecast; line or side edits recalculate');
 const guard={...row,id:'browns',sport:'NFL',market:'Spread',side:'home',line:-3,odds:-119,probability:.57112,fair_odds:-133,expected_roi_pct:5.11};
 assert.equal(lines.gameOptions(guard).length,1);
 assert.equal(lines.buydownReturn(lines.gameOptions(guard)[0],-119),null);
 assert.equal(lines.withholdWholeFootballPrice(guard).fair_odds,null);
 assert.equal(guard.fair_odds,-133);
 assert.equal(lines.gameOptions({...guard,sport:'NCAAF',market:'Total',side:'Under',line:42}).length,1);
 assert(lines.gameOptions({...spread,line:5.5}).every(o=>!Number.isInteger(o.line)));
 lab.all=()=>[guard];await lab.openLab('browns');
 assert.match(inputs.labResult.innerHTML,/Price comparison paused/);
 assert(inputs.labAdd.disabled);
 const legacy={id:'hull',sport:'EPL',market:'Moneyline',model_version:'opportunity-4.2.0',odds:340,probability:.54};
 lab.all=()=>[legacy];await lab.openLab('hull');
 assert.equal(lab.labOutput,null);
 lab.labRow=legacy;lab.calculateLab();
 assert.match(inputs.labResult.textContent,/moneyline comparison is paused/);
 assert.equal(lab.labOutput,null);
 console.log('Whole-point spreads/totals no longer publish competing returns; half-point options are retained');
 console.log('Champions League Line Lab retains published win, push and fair odds; price-only edge is push-adjusted');
})().catch(err=>{console.error(err);process.exitCode=1});

// Matchday tiles cannot substitute fair prices or frozen ledger prices.
const matchday={report:{recommendations:[],ai_selections:{},game_coverage:{'NFL:1':{ai_picks:2}}},legacySoccerMoneyline:r=>r.sport==='EPL'&&r.market==='Moneyline',esc:s=>String(s??'').replaceAll('<','&lt;'),fmt:String,odd:n=>n>0?'+'+n:String(n),date:String,safeUrl:s=>s.startsWith('https://')?s:'#',document:{addEventListener(){}},active:()=>true,footballWholeTeamLine:r=>r.sport==='NFL'&&Number.isInteger(r.line)&&['Total','Spread'].includes(r.market)};
vm.createContext(matchday);
vm.runInContext(src.slice(src.indexOf('let matchdayMarketIndexRef'),src.indexOf('function gamePickSection(')),matchday);
const fixture={id:'NFL:1',sport:'NFL',start:'2027-01-03T18:00Z',home:{name:'Colts',abbr:'IND',record:'8-8'},away:{name:'Titans',abbr:'TEN'}};
const base={id:'old',selection:'Colts',event_id:'NFL:1',sport:'NFL',market:'Spread',side:'home',line:-3.5,odds:-105,bookmaker:'DraftKings',observed_at:'2026-12-30T18:00Z'};
matchday.report.recommendations=[base,{...base,id:'fresh',line:-4.5,odds:-110,observed_at:'2026-12-30T19:00Z'}, {...base,side:'away',line:4.5,odds:105},{...base,market:'Moneyline',side:'away',line:null,odds:null,fair_odds:160},{...base,market:'Total',side:'Over',line:43.5,odds:-112},{...base,player_id:'ignore',market:'Total',side:'Under',line:30.5,odds:-199}];
matchday.report.ai_selections={'NFL:1':[{...base,line:-2.5,odds:-125}]};
const header=matchday.matchdayHeader(fixture);
for(const fragment of ['Colts','Titans','2 AI picks','-4.5','-110','+4.5','+105','O 43.5','-112','DraftKings','No observed quote','Tap for analysis'])assert(header.includes(fragment),fragment);
for(const fragment of ['-2.5','-125','+160','-199'])assert(!header.includes(fragment),fragment);
assert.match(matchday.matchdayActions(fixture),/data-matchday-analyze="fresh"/);
assert(!matchday.matchdayActions(fixture).includes('-2.5'));
matchday.report.recommendations=[];
assert.match(matchday.matchdayHeader(fixture),/No observed team prices/);
assert.match(matchday.matchdayHeader({...fixture,prices:{lines:[]}}),/AI picks · up to 10/);
console.log('Interactive matchday summary keeps exact current observed quotes separate from forecasts');

const tdView={report:{td_candidates:{g:[{player:'Anytime A',probability:.7,first_td_probability:.1,team:'Home'}]},first_td_candidates:{g:[{player:'First C',probability:.6,first_td_probability:.25,team:'Away',first_td_history:[{date:'2026-12-12',matchup:'Prior game',period:1,clock:'12:00',description:'Score',url:'https://example.test'}],first_td_games:6}]}},esc:String,pct:x=>String(x),fmt:String,date:String,safeUrl:String};
vm.createContext(tdView);vm.runInContext(src.slice(src.indexOf('function tdOdds('),src.indexOf('function renderTouchdowns(')),tdView);
const tdMarkup=tdView.touchdownCandidates({id:'g',sport:'NFL'});
assert(tdMarkup.includes('Anytime A · 0.7 anytime'));assert(tdMarkup.includes('First C · 0.25 first TD'));assert(tdMarkup.includes('2026-12-12'));assert(tdMarkup.includes('Prior game'));
console.log('First touchdown ranked independently with verified history');
