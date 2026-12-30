"""Opponent-adjusted offense/defense scoring trial. Standard library; no paid data.

Only completed games on earlier UTC dates are used. Scores are final (including
overtime where that is how the existing market settles). No inferred possessions,
drives, or player availability from final scores.
"""
from collections import defaultdict
from statistics import mean
import datetime as dt
import math

PRIORS={'NFL':23,'NCAAF':28,'NBA':112,'NCAAB':74,'NHL':3,'EPL':1.4,'MLS':1.4}
# Fixed for all sports; shrink offense/defense toward league mean using 6
# equivalent games, then blend with the legacy opponent-points average.
RIDGE=6
ITERATIONS=20
MIN_GAMES=5
WINDOW=60
BLEND=.65

def results(events,sport,day):
    start=dt.date.fromisoformat(day)-dt.timedelta(days=WINDOW)
    usable=[]
    for g in events.values():
        gd=g.get('start','')[:10]
        if g.get('sport')!=sport or not g.get('final') or not start.isoformat()<=gd<day:continue
        a,b=g.get('home',{}),g.get('away',{})
        if not all(isinstance(t.get('score'),(int,float)) and math.isfinite(t['score']) and t['score']>=0 and t.get('id') for t in (a,b)):continue
        usable.append((gd,g['id'],a['id'],b['id'],a['score'],b['score'],g.get('neutral_site') is True))
    return sorted(usable)

def fit(games,sport):
    """Fit ridge-regularized additive offense and opponent defense effects."""
    if not games:return None
    # Each game contributes two scores; shrink mean to 20 prior team scores.
    base=(sum(h+a for _,_,_,_,h,a,_ in games)+20*PRIORS[sport])/(2*len(games)+20)
    venue={'NFL':1.,'NCAAF':1.5,'NBA':1.5}.get(sport,.25)
    by_team=defaultdict(list)
    for _,_,h,a,hs,as_,neutral in games:
        v=0 if neutral else venue
        by_team[h].append((a,hs-base-v,as_-base+v))
        by_team[a].append((h,as_-base+v,hs-base-v))
    offense=dict.fromkeys(by_team,0.)
    defense=offense.copy()
    for _ in range(ITERATIONS):
        offense={t:sum(w-defense[o] for o,w,_ in rs)/(len(rs)+RIDGE) for t,rs in by_team.items()}
        defense={t:sum(a-offense[o] for o,_,a in rs)/(len(rs)+RIDGE) for t,rs in by_team.items()}
    return base,venue,by_team,offense,defense

def score(fit_,fixture):
    if not fit_:return None
    base,venue,records,off,def_=fit_
    h,a=(fixture[s]['id'] for s in ('home','away'))
    if min(len(records.get(h,[])),len(records.get(a,[])))<MIN_GAMES:return None
    v=0 if fixture.get('neutral_site') is True else venue
    return (max(.1,base+off[h]+def_[a]+v),max(.1,base+off[a]+def_[h]-v))

def baseline(games,fixture,sport):
    h,a=(fixture[s]['id'] for s in ('home','away'))
    v=0 if fixture.get('neutral_site') is True else {'NFL':1.,'NCAAF':1.5,'NBA':1.5}.get(sport,.25)
    def past(t):
        return [(hs,as_) if ht==t else (as_,hs) for _,_,ht,at,hs,as_,_ in games if t in (ht,at)][-20:]
    ph,pa=past(h),past(a)
    if min(len(ph),len(pa))<MIN_GAMES:return None
    return ((mean(x[0] for x in ph)+mean(x[1] for x in pa))/2+v,(mean(x[0] for x in pa)+mean(x[1] for x in ph))/2-v)
