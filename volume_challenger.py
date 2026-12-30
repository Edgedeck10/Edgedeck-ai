"""Score model using measured opportunity proxies, not inferred exact possessions."""
from collections import defaultdict
from statistics import mean
import math

def measurements(events,boxes,schemas):
    out={}
    for eid,rows in boxes.items():
        g=events.get(eid,{})
        sport=g.get('sport')
        if not g.get('final') or sport not in ('NFL','NCAAF','NBA','NCAAB','NHL','EPL','MLS'):continue
        if sport in ('NFL','NCAAF') and schemas.get(eid)!=8:continue
        if sport in ('NBA','NCAAB','NHL') and schemas.get(eid)!=4:continue
        vals=[]
        for side in ('home','away'):
            rs=[r['stats'] for r in rows if r['team_id']==g[side]['id']]
            if not rs:break
            if sport in ('NFL','NCAAF'):
                v=sum((r.get('Pass attempts') or 0)+(r.get('Carries') or 0) for r in rs)
                if not 30<=v<=120 or not any((r.get('Pass attempts') or 0)>0 for r in rs):break
            elif sport in ('NBA','NCAAB'):
                if not all(all(isinstance(r.get(k),(int,float)) for k in ('Field goal attempts','Free throw attempts','Turnovers')) for r in rs):break
                v=sum(r['Field goal attempts']+.44*r['Free throw attempts']+r['Turnovers'] for r in rs)
                if not 35<=v<=180:break
            else:
                field='Shots on goal' if sport=='NHL' else 'Shots'
                v=sum(r.get(field) or 0 for r in rs)
                if not 3<=v<=80:break
            vals.append(v)
        if len(vals)==2:out[eid]=tuple(vals)
    return out

def fit(games,vols):
    records=defaultdict(list);all_rows=[]
    for _,eid,h,a,hs,as_,neutral in games:
        if eid not in vols:continue
        hv,av=vols[eid]
        records[h].append((hv,av,hs,as_));records[a].append((av,hv,as_,hs))
        all_rows.extend(((hv,hs),(av,as_)))
    if len(all_rows)<60:return None
    volume=mean(v for v,_ in all_rows);rate=sum(s for _,s in all_rows)/sum(v for v,_ in all_rows)
    return records,volume,rate

def score(fitted,fixture):
    if fitted is None:return None
    rs,prior_vol,prior_rate=fitted
    h,a=(rs[t['id']][-12:] for t in (fixture['home'],fixture['away']))
    if min(len(h),len(a))<5:return None
    def single(own,opp):
        volume=(sum(x[0] for x in own)+sum(x[1] for x in opp)+6*prior_vol)/(len(own)+len(opp)+6)
        rate=(sum(x[2] for x in own)+sum(x[3] for x in opp)+8*prior_vol*prior_rate)/(sum(x[0] for x in own)+sum(x[1] for x in opp)+8*prior_vol)
        return volume*rate
    return single(h,a),single(a,h)
