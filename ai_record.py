"""Prospective per-game AI selections and cautious, holdout-gated calibration."""
import math,statistics as st
from collections import defaultdict
GROUPS={'NFL':'Pro Football','CFL':'Pro Football','UFL':'Pro Football','NCAAF':'College Football','NBA':'Pro Basketball','WNBA':'Pro Basketball','NCAAB':'College Basketball','NCAAW':'College Basketball','NHL':'Hockey','MLB':'Baseball','EPL':'Soccer','MLS':'Soccer','SOC-775':'Soccer','PGA':'Golf','LPGA':'Golf'}
def mean(xs):return st.mean(xs) if xs else None
def legacy_soccer_moneyline(r):
 return r.get('sport') in ('EPL','MLS') and not r.get('player_id') and r.get('market')=='Moneyline'

def supported(r):
 if legacy_soccer_moneyline(r):return False  # Price quotes remain under Fixtures.
 if r.get('ucl_reviewed'):return (r.get('expected_roi_pct') or 0)>0
 if 'soccer_prop_rate' in r:return False  # Daily soccer leaders are model leans, tracked in Forecasts.
 if r.get('sample',0)<(5 if r.get('player_id') else 1):return False
 if r.get('soccer_half_lean') and r.get('sample',0)>=5:return True
 if r.get('odds') is not None:return (r.get('expected_roi_pct') or 0)>0
 return bool(r.get('player_id') and r.get('projection') is not None and r.get('line') is not None and r['side']=='Over' and r['projection']>r['line'] and r['probability']>.5)
def choose(rows):
 candidates=[r for r in rows if supported(r) and (not r.get('player_id') or r['side']=='Over' and r['line']==r.get('base_line')) and (r.get('soccer_half_lean') or -200<=(r.get('odds') if r.get('odds') is not None else r.get('fair_odds',-99999))<=200) and not any(str(f).lower() in ('out','suspended','injured reserve','questionable','doubtful') for f in r.get('flags',[]))]
 candidates.sort(key=lambda r:(-bool(r.get('ucl_reviewed')),-(r.get('odds') is not None and (r.get('expected_roi_pct') or 0)>0),-bool(r.get('player_id')),-(r.get('expected_roi_pct') or 0) if r.get('odds') is not None else 0,-r.get('sample',0),-r['probability']))
 seen=set();result=[]
 for r in candidates:
  key=('player',r['player_id']) if r.get('player_id') else ('market',r['market'],('game' if r.get('sport')=='SOC-775' else r.get('team_id','game')))
  if key in seen:continue
  seen.add(key);result.append(r)
  if len(result)==10:break
 return result

def calibration(ledger,before,model_for=lambda sport: 'opportunity-4.2.0'):
 groups=defaultdict(list)
 for r in ledger:
  if legacy_soccer_moneyline(r):continue
  if r.get('outcome') in (0,1) and r.get('graded_at','')<before and r.get('model_version')==model_for(r['sport']):groups[(r['sport'],r['market'])].append(r)
 output={}
 for (sport,market),rs in groups.items():
  rs.sort(key=lambda r:r['start']);days=sorted(set(r['start'][:10] for r in rs));applied=0.;train_n=0;hold_n=0;raw=None;adjusted=None;raw_log=None;adjusted_log=None
  if len(rs)>=30 and len(days)>=10:
   cut=days[max(1,int(len(days)*.7))];train=[r for r in rs if r['start'][:10]<cut];hold=[r for r in rs if r['start'][:10]>=cut];train_n=len(train);hold_n=len(hold)
   p=lambda r:r.get('raw_ai_probability',r['probability'])/max(1e-9,1-r.get('push_probability',0))
   bias=max(-.05,min(.05,st.mean(r['outcome']-p(r) for r in train)*len(train)/(len(train)+100)))
   clamp=lambda p:max(.001,min(.999,p))
   raw=mean([(p(r)-r['outcome'])**2 for r in hold]);adjusted=mean([(clamp(p(r)+bias)-r['outcome'])**2 for r in hold])
   def log_loss(probability,outcome):
    probability=clamp(probability)
    return -math.log(probability if outcome else 1-probability)
   raw_log=mean([log_loss(p(r),r['outcome']) for r in hold])
   adjusted_log=mean([log_loss(p(r)+bias,r['outcome']) for r in hold])
   if adjusted<raw and adjusted_log<raw_log:applied=bias
  priced=[r for r in rs if isinstance(r.get('odds'),(int,float)) and abs(r['odds'])>=100]
  # Offered prices include sportsbook margin. Compare the same graded selections.
  def break_even(odds):return abs(odds)/(abs(odds)+100) if odds<0 else 100/(odds+100)
  benchmark={'picks':len(priced),
    'model_brier':mean([(r['probability']/max(1e-9,1-r.get('push_probability',0))-r['outcome'])**2 for r in priced]),
    'price_brier':mean([(break_even(r['odds'])-r['outcome'])**2 for r in priced])}
  output[sport+'|'+market]={'price_benchmark':benchmark,'conditional_probability_offset':applied,'samples':len(rs),'game_dates':len(days),'training_picks':train_n,'holdout_picks':hold_n,'baseline_brier':raw,'adjusted_brier':adjusted,'baseline_log_loss':raw_log,'adjusted_log_loss':adjusted_log,'status':'Active: later-date Brier and log loss improved' if applied else 'Monitoring: insufficient evidence or no holdout improvement','scope':'Bias correction only, maximum 5 percentage points. Activation holdout is not an untouched accuracy test; no causal diagnosis.'}
 return output

def apply(row,learning):
 rule=learning.get(row['sport']+'|'+row['market']);row['raw_ai_probability']=row['probability'];row['learning_offset']=0.
 # A shared offset would move both sides of a no-push total in the same
 # direction. Keep the existing pre-overlay forecast until paired calibration
 # can be validated. Do not change whole-point thresholds or other markets.
 line=row.get('line')
 if (row['sport'] in ('NCAAB','EPL','NCAAF','NFL') and row['market']=='Total' and not row.get('player_id') and
     row.get('side') in ('Over','Under') and isinstance(line,(int,float)) and
     line%1==.5 and not row.get('push_probability')):
  return
 if not rule or not rule['conditional_probability_offset']:return
 push=row.get('push_probability',0);old=row['probability'];q=old/max(1e-9,1-push);q=max(.001,min(.999,q+rule['conditional_probability_offset']));p=q*(1-push)
 row['learning_offset']=p-old;row['probability']=p;row['learning_evidence']=rule
 row['fair_odds']=round(-100*q/(1-q)) if q>=.5 else round(100*(1-q)/q)
 if row.get('odds') is not None:
  odds=row['odds'];profit=100/abs(odds) if odds<0 else odds/100
  row['expected_roi_pct']=100*(p*profit-(1-p-push));row['edge_pp']=100*(q-(abs(odds)/(abs(odds)+100) if odds<0 else 100/(odds+100)))

def summarize(ledger):
 ledger=[r for r in ledger if not legacy_soccer_moneyline(r)]
 groups=defaultdict(list)
 for r in ledger:
  groups['Overall'].append(r);groups[GROUPS.get(r['sport'],r['sport'])].append(r)
 def summary(label,rs):
  settled=[r for r in rs if r.get('outcome') in (0,1)];priced=[r for r in settled if r.get('odds') is not None];pushes=sum(r.get('outcome')=='push' for r in rs);wins=sum(r['outcome'] for r in settled)
  actual=[r for r in settled if r.get('actual_value') is not None and r.get('projection') is not None]
  residual=[r['actual_value']-r['projection'] for r in actual]
  return {'sport':label,'wins':wins,'losses':len(settled)-wins,'pushes':pushes,'pending':sum(r.get('outcome') is None for r in rs),'hit_rate':wins/len(settled) if settled else None,'games':len(set(r['event_id'] for r in rs)),'priced_settled':len(priced),'profit_units':sum(r.get('profit_units',0) or 0 for r in priced),'roi_pct':100*sum(r.get('profit_units',0) or 0 for r in priced)/len(priced) if priced else None,'brier':mean([(r['probability']/max(1e-9,1-r.get('push_probability',0))-r['outcome'])**2 for r in settled]),'mae':mean([abs(x) for x in residual]),'projection_bias':mean(residual),'mae_note':'Mixed units across markets; use market diagnostics for comparable errors.'}
 records=[summary(label,groups.get(label,[])) for label in ['Overall',*dict.fromkeys(GROUPS.values())]]
 bundles=[];events=defaultdict(list)
 for r in ledger:events[r['event_id']].append(r)
 for eid,rs in events.items():
  outcomes=[r.get('outcome') for r in rs];result=0 if 0 in outcomes else None if None in outcomes else 'push' if all(o=='push' for o in outcomes) else 1
  bundles.append({'event':rs[0]['event'],'sport':GROUPS.get(rs[0]['sport'],rs[0]['sport']),'legs':len(rs),'outcome':result})
 diagnostics=[];markets=defaultdict(list)
 for r in ledger:markets[(r['sport'],r['market'])].append(r)
 for (sport,market),rs in markets.items():
  x=summary(sport+' · '+market,rs);loss=[r for r in rs if r.get('outcome')==0];x['high_confidence_misses']=sum(r['probability']>=.7 for r in loss);x['flagged_misses']=sum(bool(r.get('flags')) for r in loss);x['interpretation']='Review calibration, workload and missing inputs; losses alone do not identify their cause.';diagnostics.append(x)
 trend_groups=defaultdict(list)
 for r in ledger:
  rank=r.get('ai_rank')
  odds=r.get('odds')
  band='Unpriced' if odds is None else ('−151 or shorter' if odds<-150 else '−150 to −101' if odds<-100 else 'Even to +149' if odds<150 else '+150 or longer')
  tier='Ranks 1–5' if isinstance(rank,int) and 1<=rank<=5 else 'Ranks 6–10' if isinstance(rank,int) and 6<=rank<=10 else 'Rank unavailable'
  for scope in ('Overall',GROUPS.get(r['sport'],r['sport'])):
   trend_groups[(scope,tier)].append(r)
   trend_groups[(scope,band)].append(r)
 trends=[]
 for (scope,band),rs in sorted(trend_groups.items()):
  item=summary(scope,rs)
  prices=[r['odds'] for r in rs if r.get('odds') is not None and r.get('outcome') in (0,1,'push')]
  item.update(band=band,average_decimal_odds=mean([1+100/-o if o<0 else 1+o/100 for o in prices]),priced_settled=len(prices),roi_pct=100*item['profit_units']/len(prices) if prices else None)
  trends.append(item)
 return {'trends':trends,'records':records,'market_diagnostics':diagnostics,'bundles':bundles,'scope':'First published AI top picks per game, prospectively frozen. Not all alternate thresholds or user tickets. No retrospective top-pick reconstruction.'}




def track_calibration(ledger):
 """Compare the two probabilities frozen together before each game."""
 groups=defaultdict(list)
 for row in ledger:
  if not row.get('calibration_tracking') or not row.get('learning_offset'):continue
  groups[(row['sport'],row['market'])].append(row)
 results=[]
 for (sport,market),rows in sorted(groups.items()):
  settled=[row for row in rows if row.get('outcome') in (0,1)]
  def score(field):
   probabilities=[max(.001,min(.999,row[field]/max(1e-9,1-row.get('push_probability',0)))) for row in settled]
   outcomes=[row['outcome'] for row in settled]
   return {'brier':mean([(p-y)**2 for p,y in zip(probabilities,outcomes)]),
           'log_loss':mean([-math.log(p if y else 1-p) for p,y in zip(probabilities,outcomes)])}
  results.append({'sport':sport,'market':market,'settled':len(settled),
   'games':len({row['event_id'] for row in settled}),
   'pending':sum(row.get('outcome') is None for row in rows),
   'original':score('raw_ai_probability'),'adjusted':score('probability')})
 return results
