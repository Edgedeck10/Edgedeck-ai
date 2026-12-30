"""Freeze pregame team score challengers beside the deployed model.

No live picks or historical grades are changed by this prospective experiment.
"""
import datetime as dt
import math,random
from collections import defaultdict
from statistics import mean
import team_challenger as strength
import volume_challenger as volume

CONFIG={
 'id':'team-strength-volume-20261230-v1','start':'2026-12-31T00:00:00+00:00',
 'end':'2027-02-15T00:00:00+00:00','review':'2027-02-18T00:00:00+00:00',
 'blend':.65,'min_games':100,'min_dates':12,'max_unsettled_fraction':.10,
 'method':{'NFL':'strength','NCAAF':'volume','NBA':'strength','NCAAB':'strength','NHL':'volume','EPL':'volume','MLS':'volume'},
}
EXPLORATORY={
 'NFL':{'n':139,'total':[11.121,11.087],'margin':[9.746,9.826]},
 'NCAAF':{'n':55,'total':[10.720,10.206],'margin':[13.419,13.482]},
 'NBA':{'n':413,'total':[14.578,14.650],'margin':[11.367,11.371]},
 'NCAAB':{'n':781,'total':[14.010,13.928],'margin':[12.266,11.757]},
 'NHL':{'n':454,'total':[1.913,1.910],'margin':[2.152,2.163]},
 'EPL':{'n':71,'total':[1.220,1.209],'margin':[1.482,1.446]},
 'MLS':{'n':18,'total':[1.421,1.400],'margin':[1.214,1.201]},
}

def stamp(s):return dt.datetime.fromisoformat(s.replace('Z','+00:00'))
def cdf(x,mu,sd):return .5*(1+math.erf((x-mu)/(sd*math.sqrt(2))))
def clip(x):return max(.001,min(.999,x))
def logit(p):p=clip(p);return math.log(p/(1-p))

def record(cache,events,fixtures,by_event,boxes,schemas,now,config=CONFIG):
    ledger=cache.setdefault('team_model_trials',{}).setdefault(config['id'],{})
    begin,end=stamp(config['start']),stamp(config['end'])
    if not begin<=now<end:return ledger
    fits={};day=now.date().isoformat();vols=volume.measurements(events,boxes,schemas)
    for fixture in fixtures:
        eid,sport=fixture['id'],fixture['sport']
        if eid in ledger or sport not in config['method'] or not now<stamp(fixture['start'])<end:continue
        # Exclude all games on the current UTC day even if already complete.
        method=config['method'][sport]
        if sport not in fits:
            gs=strength.results(events,sport,day)
            fits[sport]=strength.fit(gs,sport) if method=='strength' else volume.fit(gs,vols)
        model=strength.score(fits[sport],fixture) if method=='strength' else volume.score(fits[sport],fixture)
        if model is None:continue
        rows=[r for r in by_event[eid] if not r.get('player_id') and not r.get('availability_uncertain')]
        total=next((r for r in rows if r['market']=='Total' and r['side']=='Over'),None)
        spread=next((r for r in rows if r['market']=='Spread' and r['side']=='home'),None)
        if not total or not spread:continue
        hf,af=total.get('context',{}).get('home'),total.get('context',{}).get('away')
        if not hf or not af or min(hf['games'],af['games'])<5:continue
        if method=='volume':model=(model[0]+hf['venue_adjustment'],model[1]+af['venue_adjustment'])
        delta=[config['blend']*(v-c['blend']-c['venue_adjustment'])*fixture.get('weather',{}).get('scoring',1) for v,c in zip(model,(hf,af))]
        # Current rest, venue, injury and weather adjustments remain intact.
        item={'sport':sport,'start':fixture['start'],'frozen_at':now.isoformat(),'method':method,'markets':{}}
        for k,r,shift in [('total',total,sum(delta)),('margin',spread,delta[0]-delta[1])]:
            original=r['projection'];candidate=original+shift
            m={'champion':original,'challenger':candidate,'line':r['line']}
            # Probability test only for the same observed no-push threshold.
            if r.get('paired_probability') and r.get('odds') is not None and r.get('sd',0)>0:
                threshold=r['line'] if k=='total' else -r['line']
                p=clip(r['probability'])
                raw=1-cdf(threshold,original,r['sd']);adjust=1-cdf(threshold,candidate,r['sd'])
                q=1/(1+math.exp(-max(-30,min(30,logit(p)+logit(adjust)-logit(raw)))))
                m.update(champion_p=p,challenger_p=clip(q),threshold=threshold,market_p=r.get('market_no_vig_probability'))
            item['markets'][k]=m
        ledger[eid]=item
    return ledger

def evaluate(ledger,events,now,config=CONFIG):
    review=stamp(config['review']);asof=min(now,review);group=defaultdict(list)
    for eid,r in ledger.items():
        kickoff=stamp(r['start'])
        if kickoff>=asof:continue
        # Scores must be frozen as of review, not reconstructed after it.
        if not r.get('result') and now<=review:
            g=events.get(eid,{})
            if g.get('final') and all(isinstance(g.get(s,{}).get('score'),(int,float)) for s in ('home','away')):
                r['result']={'home':g['home']['score'],'away':g['away']['score'],'observed_at':now.isoformat()}
        result=r.get('result')
        if result and stamp(result['observed_at'])>asof:result=None
        for market,m in r['markets'].items():
            actual=(result['home']+result['away'] if market=='total' else result['home']-result['away']) if result else None
            group[r['sport'],market].append((kickoff.date().isoformat(),m,actual))
    output=[]
    for (sport,market),items in sorted(group.items()):
        settled=[(date,m,y) for date,m,y in items if y is not None]
        n=len(settled);dates=len({date for date,_,_ in settled})
        priced=[(date,m,y) for date,m,y in settled if 'champion_p' in m and y!=m['threshold']]
        def metrics(rows,field):
            if not rows:return {'mae':None,'rmse':None}
            err=[m[field]-y for _,m,y in rows]
            return {'mae':mean(map(abs,err)),'rmse':math.sqrt(mean(x*x for x in err))}
        def prob_scores(rows,field):
            if not rows:return {'brier':None,'log_loss':None}
            pairs=[(clip(m[field]),int(y>m['threshold'])) for _,m,y in rows]
            return {'brier':mean((p-y)**2 for p,y in pairs),'log_loss':mean(-math.log(p if y else 1-p) for p,y in pairs)}
        base,challenger=metrics(settled,'champion'),metrics(settled,'challenger')
        base.update(prob_scores(priced,'champion_p'));challenger.update(prob_scores(priced,'challenger_p'))
        market_rows=[r for r in priced if r[1].get('market_p') is not None]
        status='Collecting prospective results';interval=None
        if now>=review:
            status='Insufficient evidence; retain current model'
            if (len(priced)>=config['min_games'] and dates>=config['min_dates'] and n/len(items)>=1-config['max_unsettled_fraction']):
                cells=defaultdict(list)
                for day,m,y in priced:
                    hit=int(y>m['threshold']);p,q=m['champion_p'],m['challenger_p']
                    cells[day].append(((q-hit)**2-(p-hit)**2, -math.log(q if hit else 1-q)+math.log(p if hit else 1-p), abs(m['challenger']-y)-abs(m['champion']-y)))
                if len(cells)>=config['min_dates']:
                    vals=[(len(rs),*[sum(x[k] for x in rs) for k in range(3)]) for rs in cells.values()]
                    rng=random.Random(12167);draws=[[],[],[]]
                    for _ in range(4000):
                        sample=rng.choices(vals,k=len(vals));count=sum(x[0] for x in sample)
                        for k in range(3):draws[k].append(sum(x[k+1] for x in sample)/count)
                    # Conservative simultaneous endpoints for 14 sport/market trials.
                    interval={name:[sorted(draws[k])[7],sorted(draws[k])[-8]] for k,name in enumerate(('brier','log_loss','mae'))}
                    status='Candidate passes gate; review before promotion' if all(v[1]<0 for v in interval.values()) and challenger['mae']<base['mae'] and challenger['rmse']<base['rmse'] else 'No demonstrated improvement; retain current model'
        output.append({'sport':sport,'market':market,'method':config['method'][sport],'settled':n,'dates':dates,'pending':len(items)-n,'priced':len(priced),'champion':base,'challenger':challenger,'market_no_vig':prob_scores(market_rows,'market_p'),'market_comparable':len(market_rows),'status':status,'interval':interval})
    return {'config':config,'historical_exploratory':EXPLORATORY,'rows':output,'frozen_games':len(ledger),
            'scope':'First paired pregame forecast per fixture; prospectively graded only. Historical comparison uses score-only baseline and archived box scores, not exact published forecasts. Volume proxies are attempts (football/basketball) or shots (hockey/soccer), not measured drives or possessions. No change to live picks from trial.'}
