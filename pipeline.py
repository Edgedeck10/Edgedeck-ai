"""EdgeDeck v2: public scores, market snapshots, pregame team and player models.
Standard library only. No paid endpoints, keys, or automated betting.
"""
import gzip
import json, math, pathlib, datetime as dt, urllib.request, statistics as st, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from zoneinfo import ZoneInfo
import actuarial
import matchup
import ai_record
import nextgen
import feed_transport
import football_weather
import team_trial
import game_simulation
ROOT=pathlib.Path(__file__).parent; DATA=ROOT/'data'/'classic'; DATA.mkdir(parents=True,exist_ok=True)
NOW=dt.datetime.now(dt.timezone.utc); TODAY=NOW.astimezone(ZoneInfo('America/Indiana/Indianapolis')).date()
SPORTS={'NBA':'basketball/nba','NFL':'football/nfl','NHL':'hockey/nhl','MLB':'baseball/mlb','NCAAF':'football/college-football','NCAAB':'basketball/mens-college-basketball','WNBA':'basketball/wnba','EPL':'soccer/eng.1','MLS':'soccer/usa.1'}
SOCCER_SPORTS={'EPL','MLS'}
UCL='SOC-775'
SPORTS[UCL]='soccer/uefa.champions'
SOCCER_MODEL_SPORTS=SOCCER_SPORTS|{UCL}
GOLF_TOURS={'PGA':'pga','LPGA':'lpga','DPWT':'eur','LIV':'liv','KORN':'ntw','CHAMPIONS':'champions-tour'}
SOCCER_HALF='1st half goals'
DEFAULTS={'NBA':(112,15),'NCAAB':(74,12),'WNBA':(81,12),'NFL':(23,10),'NCAAF':(28,15),'MLB':(4.5,3),'NHL':(3,1.8),'EPL':(1.4,1.3),'MLS':(1.5,1.4)}
FOOTBALL_BOX_SCHEMA=8
FOOTBALL_RECEPTION_SCHEMAS={6,FOOTBALL_BOX_SCHEMA}
BASE_MODEL='opportunity-4.2.0'
MODEL='opportunity-4.4.0'
def model_for(sport):return 'ucl-poisson-v1' if sport==UCL else MODEL if sport in football_weather.SPORTS else BASE_MODEL
ERRORS=[]; CAL_CACHE={}; PLAYER_LOGS={}
COMPRESSED={'latest.json','history.json','cache.json','ai_picks.json','history-view.json','pick-record.json'}
def read(n,d):
 packed=DATA/(n+'.gz')
 if packed.exists():
  # Corrupt archives must fail the run rather than silently erase history.
  return json.loads(gzip.decompress(packed.read_bytes()))
 try:return json.loads((DATA/n).read_text())
 except FileNotFoundError:return d

def write(n,v):
 payload=json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
 target=DATA/(n+'.gz' if n in COMPRESSED else n)
 temporary=target.with_name(target.name+'.tmp')
 temporary.write_bytes(gzip.compress(payload,compresslevel=6,mtime=0) if n in COMPRESSED else payload)
 temporary.replace(target)
 if n in COMPRESSED:(DATA/n).unlink(missing_ok=True)
def fetch(u):
 req=urllib.request.Request(u,headers={'User-Agent':'EdgeDeck personal sports research','Accept':'application/json'})
 with urllib.request.urlopen(req,timeout=18) as r:return json.load(r)
def parallel(jobs,workers=6):
 out=[]
 with ThreadPoolExecutor(workers) as pool:
  fs={pool.submit(fn,*args):key for key,fn,args in jobs}
  for f in as_completed(fs):
   key=fs[f]
   try:out.append((key,f.result()))
   except Exception as ex:ERRORS.append(f'{key}: {type(ex).__name__}')
 return out
def num(v):
 if isinstance(v,dict):v=v.get('value',v.get('displayValue'))
 try:return float(str(v).replace(',','').replace('%',''))
 except (TypeError,ValueError):return None
def iso(v):
 try:return dt.datetime.fromisoformat(v.replace('Z','+00:00'))
 except (AttributeError,ValueError):return NOW-dt.timedelta(days=1)
def clip(v,a=.01,b=.99):return max(a,min(b,v))
def cdf(x,mu,sd):return .5*(1+math.erf((x-mu)/(max(sd,.25)*math.sqrt(2))))
def implied(odds):return abs(odds)/(abs(odds)+100) if odds<0 else 100/(odds+100)
def dec(odds):return 1+100/abs(odds) if odds<0 else 1+odds/100
def fair(p):return round(-100*p/(1-p)) if p>=.5 else round(100*(1-p)/p)
def mean(a,default=0):return st.mean(a) if a else default

def event(e,sport,source_url=None):
 comps=e.get('competitions') or []
 if not comps:return None
 c=comps[0];sides={t.get('homeAway'):t for t in c.get('competitors',[])}
 if not {'home','away'}<=sides.keys():return None
 status=(c.get('status') or e.get('status') or {}).get('type',{})
 def team(t):
  x=t.get('team',{});return {'id':str(x.get('id',t.get('id',''))),'name':x.get('displayName',''),'abbr':x.get('abbreviation',''),'logo':x.get('logo'),'score':num(t.get('score')),'periods':[num(z.get('value')) for z in t.get('linescores',[])],'stats':{z['name']:num(z.get('displayValue')) for z in t.get('statistics',[]) if z.get('name')},'record':next((z.get('summary') for z in t.get('records',[]) if z.get('type')=='total'),None)}
 return {'id':sport+':'+str(e['id']),'espn_id':str(e['id']),'sport':sport,'event':e.get('name',''),'start':e.get('date'),'day':iso(e.get('date')).astimezone(ZoneInfo('America/Indiana/Indianapolis')).date().isoformat(),'home':team(sides['home']),'away':team(sides['away']),'final':bool(status.get('completed')),'state':status.get('state','pre'),'status':status.get('description',''),'odds':c.get('odds',[]),'neutral_site':c.get('neutralSite') is True,'venue':football_weather.venue_fields(c.get('venue')) if sport in football_weather.SPORTS else None,'source_url':next((x['href'] for x in e.get('links',[]) if 'summary' in x.get('rel',[])),source_url or f'https://www.espn.com/{SPORTS[sport].split("/")[1]}/game/_/gameId/{e["id"]}')}
def scoreboard(sport,day):
 division="&groups=90" if sport=="NCAAF" else ""
 d=fetch(f'https://site.api.espn.com/apis/site/v2/sports/{SPORTS[sport]}/scoreboard?dates={day.replace("-","")}&limit=200{division}')
 return [x for e in d.get('events',[]) if (x:=event(e,sport))]

def soccer_prices(odds):
 for offer in odds or []:
  if not isinstance(offer,dict):continue
  provider=offer.get('provider') or {}
  book=provider.get('displayName') or provider.get('name')
  if not book:continue
  lines=[]
  for market,key,sides in (
      ('Moneyline','moneyline',('home','draw','away')),
      ('Goal handicap','pointSpread',('home','away')),
      ('Goals total','total',('over','under'))):
   for side in sides:
    market_data=offer.get(key) or {}
    selection=market_data.get(side) or {}
    current=selection.get('close') or {}
    price=num(current.get('odds'))
    if price is None and key=='moneyline':
     legacy=offer.get(side+'Odds' if side=='draw' else side+'TeamOdds') or {}
     price=num(legacy.get('moneyLine'))
    line=num(str(current.get('line','')).lstrip('ouOU')) if key!='moneyline' else None
    if price is None or not math.isfinite(price) or not price.is_integer() or abs(price)<100:continue
    if key!='moneyline' and (line is None or not math.isfinite(line) or (key=='total' and line<=0)):continue
    lines.append({'market':market,'side':side,'line':line,'odds':int(price)})
  if lines:return {'book':book,'observed_at':NOW.isoformat(),'lines':lines}
 return None

def soccer_scoreboard(day,catalog):
 date=day.replace('-','')
 payload=fetch(f'https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard?dates={date}&limit=1000')
 fixtures=[]
 for raw in payload['events']:
  if not raw.get('date') or not raw.get('id'):continue
  match=re.search(r'(?:^|~)l:(\d+)(?:~|$)',raw.get('uid',''))
  league_id=match.group(1) if match else ''
  slug,name=catalog.get(league_id,('',f'ESPN competition {league_id}' if league_id else 'Soccer competition'))
  sport={'eng.1':'EPL','usa.1':'MLS'}.get(slug,'SOC-'+(league_id or 'OTHER'))
  fixture=event(raw,sport,f'https://www.espn.com/soccer/match/_/gameId/{raw["id"]}')
  if not fixture:continue
  prices=soccer_prices(fixture['odds'])
  if not prices:continue
  fixture={k:fixture[k] for k in ('id','espn_id','sport','event','start','day','home','away','state','status','source_url')}
  fixture['competition']=name
  fixture['prices']=prices
  for side in ('home','away'):
   fixture[side]={k:fixture[side][k] for k in ('name','score')}
  fixtures.append(fixture)
 return fixtures

def collect_soccer_fixtures(cache):
 catalog=json.loads((ROOT/'soccer_competitions.json').read_text())
 days=[(TODAY+dt.timedelta(days=offset)).isoformat() for offset in range(-1,9)]
 saved={day:rows for day,rows in cache.get('soccer_scoreboards',{}).items() if day in days}
 updates=dict(parallel([(day,soccer_scoreboard,(day,catalog)) for day in days]))
 saved.update(updates)
 cache['soccer_scoreboards']=saved
 unique={g['espn_id']:g for day in days for g in saved.get(day,[]) if g.get('prices') and days[1]<=g['day']<=days[-2]}
 return sorted(unique.values(),key=lambda g:(g['start'],g['id'])),[day for day in days if day not in updates]

def golf_scoreboard(tour,year):
 return fetch(f'https://site.api.espn.com/apis/site/v2/sports/golf/{GOLF_TOURS[tour]}/scoreboard?dates={year}&limit=100')['events']

def collect_golf_tournaments(cache):
 through=TODAY+dt.timedelta(days=60)
 jobs={f'{tour}:{year}':(tour,year) for tour in GOLF_TOURS for year in range(TODAY.year,through.year+1)}
 saved={key:rows for key,rows in cache.get('golf_scoreboards',{}).items() if key in jobs}
 updates=dict(parallel([(key,golf_scoreboard,args) for key,args in jobs.items()]))
 daily=[]
 for key,args in jobs.items():
  tour,_=args
  for raw in updates.get(key,saved.get(key,[])):
   start=(raw.get('date') or '')[:10]
   end=(raw.get('endDate') or start)[:10]
   if not start or end<TODAY.isoformat() or start>through.isoformat():continue
   eid=str(raw['id'])
   status=(raw.get('status') or {}).get('type',{}).get('description','')
   source=next((link['href'] for link in raw.get('links',[]) if 'summary' in link.get('rel',[])),
       f'https://www.espn.com/golf/leaderboard?tournamentId={eid}')
   daily.append({'id':eid,'sport':tour,'event':raw['name'],'day':start,'end_day':end,'status':status,'source_url':source})
 # Save projected fields only, since a full golf scoreboard contains the field and round scores.
 compact={key:[{'id':raw['id'],'date':raw.get('date'),'endDate':raw.get('endDate'),
                 'name':raw['name'],'status':raw.get('status'),'links':raw.get('links',[])}
                for raw in rows] for key,rows in updates.items()}
 saved.update(compact)
 cache['golf_scoreboards']=saved
 unique={(row['sport'],row['id']):row for row in daily}
 return sorted(unique.values(),key=lambda row:(row['day'],row['event'],row['sport'])),sorted({jobs[key][0] for key in jobs.keys()-updates.keys()})
def schedule(sport,team):return fetch(f'https://site.api.espn.com/apis/site/v2/sports/{SPORTS[sport]}/teams/{team}/schedule')
def summary(e):return fetch(f'https://site.api.espn.com/apis/site/v2/sports/{SPORTS[e["sport"]]}/summary?event={e["espn_id"]}')
def verified_soccer_half(competition):
 """Read completed soccer first/second half splits; retain zero as a real score."""
 status=(competition.get('status') or {}).get('type',{})
 if not status.get('completed') or status.get('name') not in ('STATUS_FULL_TIME','STATUS_FINAL'):
  return None
 scores={}
 for team in competition.get('competitors',[]):
  halves=team.get('linescores') or []
  if len(halves)!=2:continue
  goals=[num(x.get('value',x.get('displayValue'))) for x in halves]
  final=num(team.get('score'))
  if all(g is not None and math.isfinite(g) and g>=0 and g.is_integer() for g in goals) and sum(goals)==final:
   scores[team.get('homeAway')]=int(goals[0])
 return scores if {'home','away'}<=scores.keys() else None

def collect_soccer_halves(events,future,history,cache,limit=64):
 saved=cache.setdefault('soccer_halftime',{})
 for e in events.values():
  if e['sport'] in SOCCER_SPORTS and e.get('final') and e['id'] in saved:
   e['soccer_halftime']=saved[e['id']]
 needed={}
 # Grade previously published forecasts first, then acquire recent form for upcoming teams.
 for row in reversed(history):
  if row.get('market')!=SOCCER_HALF or row.get('outcome') is not None:continue
  game=events.get(row['event_id'])
  if game and game.get('final') and game['id'] not in saved:needed[game['id']]=game
 team_games={}
 for fixture in future:
  if fixture['sport'] in SOCCER_SPORTS:
   for side in ('home','away'):
    tid=fixture[side]['id'];key=(fixture['sport'],tid)
    if key not in team_games:team_games[key]=list(reversed(team_past(events,fixture,tid)[-10:]))
 for depth in range(10):
  for games in team_games.values():
   if depth<len(games):
    game=games[depth]
    if game['id'] not in saved:needed.setdefault(game['id'],game)
 for key,data in parallel([(e['id'],summary,(e,)) for e in list(needed.values())[:limit]]):
  competition=next((c for c in (data.get('header') or {}).get('competitions',[])
                    if str(c.get('id'))==events[key]['espn_id']),None)
  half=verified_soccer_half(competition or {})
  if half is not None:
   saved[key]=half
   events[key]['soccer_halftime']=half

def soccer_half_rows(events,fixture):
 def sample(team_id):
  games=[]
  for g in reversed(team_past(events,fixture,team_id)):
   score=g.get('soccer_halftime')
   if not score:continue
   side='home' if g['home']['id']==team_id else 'away'
   other='away' if side=='home' else 'home'
   games.append({'date':g['start'],'opponent':g[other]['name'],'for':score[side],
                 'against':score[other],'value':score[side]+score[other]})
   if len(games)==10:break
  return games
 home=sample(fixture['home']['id']);away=sample(fixture['away']['id'])
 count=min(len(home),len(away))
 if count<5:return []
 prior=.65 if fixture['sport']=='EPL' else .70
 def rate(games,metric):
  return (sum(g[metric] for g in games)+5*prior)/(len(games)+5)
 home_rate=(rate(home,'for')+rate(away,'against'))/2
 away_rate=(rate(away,'for')+rate(home,'against'))/2
 total=home_rate+away_rate
 evidence={'kind':'soccer_half','home_rate':round(home_rate,3),'away_rate':round(away_rate,3),
           'home_games':home,'away_games':away,'prior_per_team':prior}
 rows=[]
 for line in (.5,1.5):
  under=math.exp(-total)*(1 if line==.5 else 1+total)
  for side,p in [('Over',1-under),('Under',under)]:
   row=make_row(fixture,SOCCER_HALF,side,line,total,math.sqrt(total),[],selection=fixture['event'],
     sample=count,price_kind='Unpriced projection',soccer_first_half_rate=total,
     projection_evidence=evidence,
     reasoning='Verified halftime goals scored and conceded from each team’s recent matches. Rates are shrunk toward a league starting assumption and combined in a Poisson model.',
     flags=['Limited halftime history'] if count<8 else [])
   row.update(probability=round(p,5),raw_probability=round(p,5),fair_odds=fair(p))
   rows.append(row)
 best=max(rows,key=lambda r:r['probability'])
 if best['probability']>=.55:best['soccer_half_lean']=True
 return rows


SOCCER_PROPS=('Anytime goalscorer','Shots on target')

def soccer_box(data, event):
 rows=[]
 for club in data.get('rosters') or []:
  tid=str((club.get('team') or {}).get('id',''))
  if tid not in {event[s]['id'] for s in ('home','away')}:continue
  for member in club.get('roster') or []:
   athlete=member.get('athlete') or {}
   if not athlete.get('id'):continue
   values={v.get('name'):num(v.get('value',v.get('displayValue'))) for v in member.get('stats') or []}
   if (values.get('appearances') or 0)<1:continue
   stats={label:values[key] for key,label in [('totalGoals','Anytime goalscorer'),('shotsOnTarget','Shots on target'),('totalShots','Shots'),('saves','Saves')]
          if values.get(key) is not None and math.isfinite(values[key]) and values[key]>=0}
   if not stats:continue
   rows.append({'player_id':str(athlete['id']),'player':athlete.get('displayName') or athlete.get('fullName',''),
    'team_id':tid,'event_id':event['id'],'start':event['start'],'sport':event['sport'],'stats':stats,
    'starter':member.get('starter') is True,'position':(member.get('position') or {}).get('abbreviation'),
    'source_url':event['source_url']})
 return rows

def soccer_lineups(data, event):
 result={}
 for club in data.get('rosters') or []:
  tid=str((club.get('team') or {}).get('id',''))
  if tid not in {event[s]['id'] for s in ('home','away')}:continue
  starters={str(p['athlete']['id']) for p in club.get('roster') or []
            if p.get('starter') is True and (p.get('athlete') or {}).get('id')}
  if len(starters)==11:result[tid]=sorted(starters)
 return result

def soccer_prop_rows(events, event, boxes, injuries):
 rows=[]
 for side,other in [('home','away'),('away','home')]:
  team,opponent=event[side],event[other]
  recent=[g for g in team_past(events,event,team['id']) if boxes.get(g['id'])][-12:]
  opp_past=[g for g in team_past(events,event,opponent['id']) if boxes.get(g['id'])][-10:]
  xi=event.get('soccer_lineups',{}).get(team['id'])
  statuses={r['player_id']:str(r['status']).strip().lower() for r in injuries if r['team_id']==team['id']}
  players=defaultdict(list)
  for game in recent:
   for r in boxes[game['id']]:
    if r['team_id']==team['id'] and r.get('starter'):players[r['player_id']].append(r)
  recent_ids={g['id'] for g in recent[-4:]}
  for pid,starts in players.items():
   if len(starts)<5 or (NOW-iso(starts[-1]['start'])).days>30:continue
   status=statuses.get(pid,'not listed')
   if unavailable(status) or (xi is not None and pid not in xi):continue
   if xi is None and (status not in ('not listed','active','available','probable')
                      or sum(r['event_id'] in recent_ids for r in starts)<3):continue
   player=starts[-1]
   for market,line,prior,team_prior in ((SOCCER_PROPS[0],.5,.24,1.45),(SOCCER_PROPS[1],1.5,1.05,4.5)):
    games=[r for r in starts[-10:] if market in r['stats']]
    if len(games)<5:continue
    values=[r['stats'][market] for r in games]
    # Start-based exposure respects substitutions without inventing minutes or xG.
    form=(sum(values)+5*prior)/(len(values)+5)
    conceded=[]
    for g in opp_past:
     if market==SOCCER_PROPS[0]:
      value=g['away' if g['home']['id']==opponent['id'] else 'home'].get('score')
     else:
      opposing=[r for r in boxes[g['id']] if r['team_id']!=opponent['id'] and r.get('starter') is not None]
      metrics=[r['stats'][market] for r in opposing if market in r['stats']]
      value=sum(metrics) if len(metrics)>=10 else None
     if value is not None:conceded.append(value)
    factor=clip((sum(conceded)+8*team_prior)/((len(conceded)+8)*team_prior),.8,1.2)
    rate=form*factor
    p=1-math.exp(-rate)*(1 if line==.5 else 1+rate)
    log_key=event['id']+':'+pid+':'+market
    PLAYER_LOGS[log_key]={'games':[{'event_id':r['event_id'],'date':r['start'],'value':r['stats'][market],
       'opponent':events[r['event_id']]['away' if events[r['event_id']]['home']['id']==team['id'] else 'home']['name'],
       'venue':'home' if events[r['event_id']]['home']['id']==team['id'] else 'away'} for r in games]}
    flags=[] if xi is not None else ['Confirm starting XI']
    if len(games)<8:flags.append('Small sample')
    # Require a small probability margin and respect the user's -110 maximum juice.
    price_floor=fair(max(.01,min(p-.04,110/210)))
    row=make_row(event,market,'Over',line,rate,math.sqrt(rate),[],selection=player['player'],
      player=player['player'],player_id=pid,team_id=team['id'],sample=len(games),log_key=log_key,
      base_line=line,price_kind='Unpriced projection',flags=flags,recent_values=values,
      hit_rate=sum(v>line for v in values)/len(values),soccer_prop_rate=rate,soccer_price_floor=price_floor,
      soccer_lineup='Listed in starting XI' if xi is not None else 'Likely starter; confirm XI',
      reasoning=f'{sum(v>line for v in values)} of {len(values)} recent starts cleared this line. Shrunk rate {form:.2f} per start; opponent adjustment ×{factor:.2f} from {len(conceded)} usable matches. Prices are model estimates.')
    row.update(probability=round(p,5),raw_probability=round(p,5),fair_odds=fair(p))
    rows.append(row)
 return rows

def parse_box(d,e):
 if e['sport'] in SOCCER_SPORTS and d.get('rosters'):return soccer_box(d,e)
 rows=[]
 for block in d.get('boxscore',{}).get('players',[]):
  tid=str(block.get('team',{}).get('id',''))
  for group in block.get('statistics',[]):
   labels=group.get('labels') or group.get('names') or [];category=group.get('name','')
   for a in group.get('athletes',[]):
    if a.get('didNotPlay'):continue
    raw=dict(zip(labels,a.get('stats',[])));stats={}
    mapping={'PTS':'Points','REB':'Rebounds','AST':'Assists','STL':'Steals','BLK':'Blocks','TO':'Turnovers','SOG':'Shots on goal','SV':'Saves','G':'Goals','A':'Assists','H':'Hits','R':'Runs','RBI':'RBIs','HR':'Home runs','BB':'Walks','SO':'Strikeouts','K':'Strikeouts','REC':'Receptions'}
    for k,v in raw.items():
     # REC in a football fumbles table means recoveries, not catches.
     if k=='REC' and e['sport'] in ('NFL','NCAAF') and category!='receiving':continue
     if k in mapping and num(v) is not None:stats[mapping[k]]=num(v)
    for k in ('3PT','3PM','3P'):
     if k in raw and num(str(raw[k]).split('-')[0]) is not None:stats['Threes']=num(str(raw[k]).split('-')[0])
    if 'TOI' in raw and 'MIN' not in raw:raw['MIN']=raw['TOI']
    if 'MIN' in raw:
     v=str(raw['MIN']);parts=v.split(':');stats['Minutes']=(num(parts[0]) or 0)+(num(parts[1]) or 0)/60 if len(parts)>1 else num(v)
    for source,target in [('3PT','Three attempts'),('FG','Field goal attempts'),('FT','Free throw attempts')]:
     if source in raw and '-' in str(raw[source]):stats[target]=num(str(raw[source]).split('-')[-1])
    for source,target in [('TGTS','Targets'),('TGT','Targets'),('SA','Shots faced'),('SH','Shots'),('S','Shots'),('ST','Shots on target'),('AB','At bats')]:
     if source in raw:stats[target]=num(raw[source])
    if category=='rushing':
     carries=next((n for k in ('CAR','ATT') if (n:=num(raw.get(k))) is not None and n>=0 and n.is_integer()),None)
     if carries is not None:stats['Carries']=int(carries)
    if 'C/ATT' in raw:stats['Pass attempts']=num(str(raw['C/ATT']).split('/')[-1])
    if 'YDS' in raw:
     key={'passing':'Passing yards','rushing':'Rushing yards','receiving':'Receiving yards'}.get(category)
     if key and num(raw['YDS']) is not None:stats[key]=num(raw['YDS'])
    if 'TD' in raw and category in ('rushing','receiving'):stats['Touchdowns']=num(raw['TD']) or 0
    if 'C/ATT' in raw:stats['Completions']=num(str(raw['C/ATT']).split('/')[0]) or 0
    if e['sport']=='NHL' and 'S' in raw and num(raw['S']) is not None:stats['Shots on goal']=num(raw['S'])
    if not stats:continue
    athlete=a.get('athlete',{});pid=str(athlete.get('id',''))
    position=(athlete.get('position') or {}).get('abbreviation')
    rows.append({'position':position,'player_id':pid,'player':athlete.get('displayName',''),'team_id':tid,'event_id':e['id'],'start':e['start'],'sport':e['sport'],'stats':stats,'source_url':next((z['href'] for z in athlete.get('links',[]) if z.get('href','').startswith('https://')),e['source_url'])})
 # Football players can appear in multiple categories. Merge, summing TD only.
 merged={}
 for r in rows:
  key=r['player_id']
  if key not in merged:merged[key]=r
  else:
   if not merged[key].get('position'):merged[key]['position']=r.get('position')
   for k,v in r['stats'].items():
    if r['sport']=='NHL' and k=='Shots on goal' and k in merged[key]['stats']:continue
    merged[key]['stats'][k]=merged[key]['stats'].get(k,0)+v if k=='Touchdowns' else v
 return list(merged.values())
def unavailable(status):
 status=re.sub(r'[^a-z]+',' ',str(status).lower()).strip()
 return status in {'out','doubtful','inactive','eligibility unresolved','released','not on current roster','ir','pup','suspended','suspension','reserve injured'} or any(
  term in status for term in ('injured reserve','physically unable','reserve pup','injury reserve','out for season'))

def injury_rows(d,e):
 out=[]
 teams={e[s]['id'] for s in ('home','away')}
 for block in d.get('injuries',[]) or []:
  tid=str((block.get('team') or {}).get('id') or block.get('id',''))
  if tid not in teams:continue
  for x in block.get('injuries',[]):
   a=x.get('athlete') or {}
   player_id=a.get('id')
   if player_id is None:
    for link in a.get('links',[]):
     if 'playercard' not in link.get('rel',[]):continue
     match=re.search(r'/_/id/(\d+)(?:/|$)',link.get('href',''))
     if match:player_id=match.group(1);break
   if player_id is None:continue
   out.append({'player_id':str(player_id),'player':a.get('displayName',''),'team_id':tid,
    'position':(a.get('position') or {}).get('abbreviation',''),'status':x.get('status') or 'Unknown',
    'detail':(x.get('details') or {}).get('type',''),'updated':x.get('date'),'event_id':e['id']})
 return out

def injury_date(value):
 if not value:return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
 parsed=iso(value)
 return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)

# League report evidence applies to these fixtures only, not the next game.
NBA_REPORT_UPDATE='2026-12-16T15:45Z'
NBA_REPORT_URL='https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-16_10_45AM.pdf'
NBA_REPORT_ROWS={
 'NBA:401910117':('2','3078576','Derrick White','G','Doubtful','Rest'),
 'NBA:401910122':('6','4278078','P.J. Washington','F','Doubtful','Left fourth finger sprain'),
}

def reconcile_nba_report(fixture, by_player):
 if fixture.get('sport')!='NBA' or fixture.get('id') not in NBA_REPORT_ROWS:return
 tid,pid,name,position,status,detail=NBA_REPORT_ROWS[fixture['id']]
 if tid not in {str(fixture[side]['id']) for side in ('home','away')}:return
 prior=by_player.get(pid,{})
 if injury_date(prior.get('updated'))>injury_date(NBA_REPORT_UPDATE):return
 by_player[pid]={'player_id':pid,'player':name,'team_id':tid,'position':position,
  'status':status,'detail':detail,'updated':NBA_REPORT_UPDATE,'event_id':fixture['id'],
  'source_url':NBA_REPORT_URL}

PRIOR_SCRATCH_UNCONFIRMED='Prior scratch; current status unconfirmed'

def scope_coach_scratch(row,fixture,events):
 # Unscoped coach decisions reported at or before a completed game do not
 # establish an absence in the next one. Keep the player gated, not scored out.
 detail=re.sub(r'[^a-z]+',' ',str(row.get('detail','')).lower()).strip()
 status=str(row.get('status','')).lower()
 if fixture['sport']!='NFL' or status not in ('out','inactive') or detail not in ('coach s decision','coaches decision','coach decision','healthy scratch'):
  return row
 prior=team_past(events,fixture,row['team_id'])
 if not prior:return row
 g=prior[-1]
 if injury_date(row.get('updated'))>iso(g['start'])+dt.timedelta(hours=4):return row
 return {**row,'status':PRIOR_SCRATCH_UNCONFIRMED,'evidence_event_id':g['id'],
         'detail':'Prior game had a coach’s decision scratch; no confirmed absence for this matchup'}

def collect_availability(future,events):
 # A league-wide injury feed covers reserves omitted from individual game previews.
 def league_injuries(sport):
  return fetch(f'https://site.api.espn.com/apis/site/v2/sports/{SPORTS[sport]}/injuries?limit=1000')
 league=dict(parallel([(s,league_injuries,(s,)) for s in {g['sport'] for g in future} if s in ('NFL','NBA','WNBA','NHL','MLB')]))
 previews=dict(parallel([(e['id'],summary,(e,)) for e in future]))
 all_rows=[]
 for e in future:
  d=previews.get(e['id'],{})
  if not e.get('odds'):e['odds']=d.get('pickcenter',[])
  # A summary can confirm neutral site if the schedule did not supply it.
  if any(c.get('neutralSite') is True for c in (d.get('header') or {}).get('competitions',[]) if str(c.get('id'))==e['espn_id']):
   e['neutral_site']=True
  if e['sport'] in SOCCER_SPORTS:e['soccer_lineups']=soccer_lineups(d,e)
  if e['sport'] in football_weather.SPORTS:
   venue=football_weather.venue_fields((d.get('gameInfo') or {}).get('venue'))
   # Only merge fields from this game's venue, including neutral-site games.
   e['venue']={**(e.get('venue') or {}),**{k:v for k,v in venue.items() if v is not None}}
  by_player={}
  for row in injury_rows(league.get(e['sport'],{}),e)+injury_rows(d,e):
   old=by_player.get(row['player_id'])
   if old is None or injury_date(row['updated'])>injury_date(old['updated']) or (
      injury_date(row['updated'])==injury_date(old['updated']) and unavailable(row['status'])):
    by_player[row['player_id']]=row
  # Official team reports supplement a missing or delayed injury feed for this fixture.
  if e['sport']=='NFL' and e['day']=='2026-11-25' and {str(e['home']['id']),str(e['away']['id'])}=={'9','14'}:
   by_player['4426515']={'player_id':'4426515','player':'Puka Nacua','team_id':next(e[s]['id'] for s in ('home','away') if str(e[s]['id'])=='14'),'position':'WR','status':'Injured Reserve','detail':'Knee and toe injuries','updated':'2026-11-19','event_id':e['id'],'source_url':'https://www.therams.com/news/mcvay-rams-placed-puka-nacua-on-ir-because-they-needed-the-roster-spot-week-10-2026-cardinals'}
   parsons=by_player.get('4361423') or {'player_id':'4361423','player':'Micah Parsons','team_id':next(e[s]['id'] for s in ('home','away') if str(e[s]['id'])=='9'),'event_id':e['id']}
   if injury_date(parsons.get('updated'))<iso('2026-11-24T19:25Z'):
    parsons.update(status='Questionable',updated='2026-11-24T19:25Z')
   parsons.update(position='EDGE',detail='Activated from PUP; game status and snap count may differ',source_url='https://www.packers.com/news/packers-activate-micah-parsons-off-pup-nov-24-2026')
   by_player['4361423']=parsons
  reconcile_nba_report(e,by_player)
  all_rows.extend(scope_coach_scratch(row,e,events) for row in by_player.values())
 return all_rows

def team_past(events,e,tid):return sorted([g for g in events.values() if g['sport']==e['sport'] and g.get('final') and iso(g.get('start'))<iso(e['start']) and tid in (g['home']['id'],g['away']['id'])],key=lambda g:g['start'])[-20:]
def football_roster(data):
 groups=data.get('athletes') or []
 players={};statuses={}
 for group in groups:
  tag=group.get('position','')
  for athlete in group.get('items',[]) if 'items' in group else [group]:
   if athlete.get('id') is None:continue
   pid=str(athlete['id'])
   players[pid]=athlete.get('displayName') or athlete.get('fullName','')
   status=(athlete.get('status') or {}).get('name','')
   if unavailable(status):statuses[pid]=(players[pid],(athlete.get('position') or {}).get('abbreviation',''),status)
 tags={group.get('position') for group in groups}
 active_count=sum(len(g.get('items',[])) for g in groups if g.get('position') in ('offense','defense'))
 # A truncated or one-sided roster cannot establish that a player is gone.
 return {'players':players,'statuses':statuses,'complete':{'offense','defense'}<=tags and active_count>=40}

# Fixture-specific checks against the official December 16 CFP availability
# report, separate eligibility statement, and Miami roster.
CFP_REPORT='https://collegefootballplayoff.com/sports/2026/12/8/reports'
TT_CFP_FIXTURE='NCAAF:401874298'
TT_TEAM='2641'
TT_QBS={'4773919','5126468'}
TT_CONFIRMED_STARTER='4773919'  # Listed first on the official depth chart and not on the final CFP injury report.
TT_ELIGIBILITY='https://texastech.com/news/2026/12/17/football-kirby-hocutt-statement-on-thomas-castellanos'
TT_DEPTH_CHART='https://texastech.com/documents/download/2026/12/16/2026_Texas_Tech_Game_Notes_-_GM14_-_Miami.pdf#page=31'
TT_QB_STATUS='Workload unconfirmed'
TT_QB_FLAG='Texas Tech quarterback workload is unresolved. Team estimates are research only.'
CFP_FINAL_REPORT='Official CFP game-day report, December 18 at 6:30 p.m. ET'
IOWA_TENN_FINAL='Official CFP game-day report, December 19 at 10:30 a.m. ET'
ROSTER_UNVERIFIED='Roster status unverified'
BOWL_AVAIL_UNCONFIRMED='Bowl availability unconfirmed'
HOU_PHI_FIXTURE='NFL:401873140'
PHI_QBS={'4360698','4685201'}
PHI_QB_NOTE='Philadelphia’s starting QB and workload are unconfirmed. Team and affected QB estimates are research only.'
SF_PHI_FIXTURE='NFL:401873170'
SF_PHI_QBS={'4685201','4879250','4360698'}
PHI_IR_SOURCE='https://www.philadelphiaeagles.com/news/eagles-place-saquon-barkley-joe-milton-and-byron-young-on-injured-reserve-aj-dillon-keyshawn-james-newby-zion-wilson'
SF_PHI_QB_SOURCE='https://www.philadelphiaeagles.com/news/nick-sirianni-eagles-could-play-both-tanner-mckee-cole-payton-at-49ers'
SF_PHI_QB_NOTE='Sirianni identifies Tanner McKee as the current starter but may use Cole Payton packages; workload split unconfirmed. Team and QB estimates are research only.'
CITRUS_FIXTURE='NCAAF:401874432'
CITRUS_REPORT='https://www.si.com/college/oklahoma/football/which-oklahoma-freshmen-have-thrived-in-bowl-game-practices-01mb52rncej3'
CITRUS_NOTE='Oklahoma receiver and running-back availability is uncertain; team estimates are research only until workload is established.'
ARIZONA_FIXTURE='NCAAF:401923399'
ARIZONA_OHIO_REPORT='https://web11.rotowire.com/cfootball/headlines/levi-davis-news-will-start-in-arizona-bowl-243787'
ARIZONA_NDSU_REPORT='https://www.koogasports.com/college-football/north-dakota-state-bowl-opt-outs'
ARIZONA_NOTE='Reports identify Levi Davis for his first career start after Nick Poulos injury. QB workload is not established; team estimates are research only.'
RESPONDER_VODICKA_REPORT='https://www.on3.com/sites/bleed-tech-blue/news/freshmen-step-into-spotlight-on-offense-as-louisiana-tech-releases-first-responder-bowl-depth-chart/'

NYG_DAL_FIXTURE='NFL:401873165'
NYG_DAL_QB='2969939'
NYG_DAL_SOURCE='https://www.giants.com/news/jj-mccarthy-thumb-injury-update-status-jameis-winston-dallas-cowboys-week-17'
NYG_DAL_NOTE='Giants confirm Jameis Winston starts; the available history mixes starts and relief appearances. QB and team estimates are research only.'
NYJ_MIN_FIXTURE='NFL:401873163'
NYJ_MIN_QBS={'15864','4685413'}
NYJ_MIN_SOURCE='https://www.newyorkjets.com/news/geno-smith-questionable-jets-vs-vikings-01-01-2027'
NYJ_MIN_NOTE='Geno Smith was limited all week and is officially questionable; Cade Klubnik is the first-time starter fallback. Starting role and workload not established. Team and QB estimates are research only.'
ROSE_FIXTURE='NCAAF:401874321'
ROSE_UPDATE='Official CFP game-day report, January 2 at 2:30 p.m. ET'
ROSE_REPORT=CFP_REPORT
NE_DEN_FIXTURE='NFL:401873157'
NE_DEN_SOURCE='https://www.patriots.com/news/week-17-injury-report-patriots-vs-broncos'
NE_DEN_NOTE='DeVito has limited practice with a chest injury; his history mixes starts and relief. Starting QB availability and workload are not established. Team and affected QB estimates are research only.'
COTTON_FIXTURE='NCAAF:401874320'
COTTON_FINAL='Official CFP game-day report, January 1 at 10:30 a.m. ET'
PEACH_FIXTURE='NCAAF:401874342'
PEACH_FINAL='Official CFP game-day report, January 1 at 2:30 p.m. ET'
GEORGIA_ROSTER='https://georgiadogs.com/sports/football/roster/2026'
NE_KC_FIXTURE='NFL:401873139'
NE_KC_QBS={'4240391','4431465'}
NE_KC_QB_NOTE='Tommy DeVito is the confirmed starter, but the available sample mixes starts and relief. Team and affected QB estimates remain research only.'
PATRIOTS_GAMEDAY='https://www.patriots.com/news/inactives-analysis-patriots-qb-tommy-devito-officially-active-for-monday-night-football-vs-the-chiefs'
NE_KC_INACTIVES='https://www.patriots.com/news/week-15-inactives-patriots-at-chiefs'
PATRIOTS_INJURY='https://www.patriots.com/news/week-15-injury-report-patriots-at-chiefs'
MYRTLE_FIXTURE='NCAAF:401874407'
PINSTRIPE_FIXTURE='NCAAF:401874417'
TUESDAY_BOWL_HOLDS={
 'NCAAF:401874409':('Miami’s recent QB change leaves the starter workload unconfirmed. Team estimates are research only.',set()),
 'NCAAF:401874410':('John Alan Richter is out; Toledo’s replacement QB workload is unconfirmed. Team estimates are research only.',{'5082330'}),
 'NCAAF:401874411':('Arizona State is without Reed Harris and Omarion Miller. Team and affected QB estimates are research only until the replacement workload is established.',{'5031157','4870850','5209295'}),
}
MIAMI_OH_BOWL='https://miamiredhawks.com/news/2026/12/16/football-bowl-preview-miami-vs-delaware'
UW_BOWL='https://gohuskies.com/documents/download/2026/12/8/2026_UW_FB_Indy_Bowl_Guide.pdf#page=7'
BOWL_PENDING={
 (MYRTLE_FIXTURE,'2026','4871065'),(MYRTLE_FIXTURE,'2393','5084468'),
 (PINSTRIPE_FIXTURE,'77','5222752'),(PINSTRIPE_FIXTURE,'77','4685545'),(PINSTRIPE_FIXTURE,'77','4912163'),
 (PINSTRIPE_FIXTURE,'258','4685594'),
}

def football_projection_blocked(status):
 return unavailable(status) or status in {ROSTER_UNVERIFIED,BOWL_AVAIL_UNCONFIRMED,PRIOR_SCRATCH_UNCONFIRMED,'Game Time Decision'}

MYRTLE_QB_SOURCE='https://goblueraiders.com/news/2026/12/12/football-gagliano-to-enter-transfer-portal-will-not-play-in-myrtle-beach-bowl'
MYRTLE_QB_NOTE='Roman Gagliano is out; Middle Tennessee’s replacement QB workload is unconfirmed. Team estimates are research only.'
MYRTLE_PICKETT_NOTE='Sam Pickett III’s bowl workload is unconfirmed. Player estimate is research only.'
MUSIC_FIXTURE='NCAAF:401874428'
MUSIC_KENTUCKY='https://abc7chicago.com/post/sources-kentuckys-kenny-minchey-expected-enter-portal-miss-music-city-bowl/20205830/'
MUSIC_PSU='https://www.si.com/college/pennstate/football/penn-state-potentially-without-top-receiver-chase-sowell-for-music-city-bowl'
MUSIC_NOTE='Minchey is reported likely to miss the game despite medical clearance; Ponatoski has two career snaps and is expected to start. Penn State is without Rappleyea and Sowell is questionable to doubtful. Replacement and team effects are unvalidated; research only.'
RELIA_NEB_REPORT='https://www.si.com/college/nebraska/football/huskers-coordinators-rob-aurich-glenn-thomas-talk-florida-reliaquest-bowl-01maz3nnvz5m'
RELIA_FLA_REPORT='https://floridagators.com/news/2026/12/30/football-gators-notebook-sumrall-says-nebraska-compares-favorably-to-sec-grahams-moment-singletons-recovery-more-tidbits-florida-vs-nebraska-reliaquest-bowl'
TEXAS_KNIGHTEN_REPORT='https://www.si.com/college/baylor/football/spread-says-baylor-football-missouri-bowl-game-its-wrong-2026'
RESPONDER_FIXTURE='NCAAF:401874433'
RESPONDER_MEM_REPORT='https://gotigersgo.com/news/2026/12/28/football-memphis-travels-to-dallas-for-servpro-first-responder-bowl-against-louisiana-tech'
RESPONDER_LT_REPORT='https://www.koogasports.com/college-football/louisiana-tech-bowl-opt-outs'
RESPONDER_NOTE='Memphis confirms first collegiate start for Air Noland (nine season attempts); Louisiana Tech depth-chart reporting identifies first-time starter Brady Vodicka; receiver availability and replacement workloads remain uncertain. Team and affected QB forecasts are research only.'
LIBERTY_FIXTURE='NCAAF:401874395'
LIBERTY_REPORT='https://www.audacy.com/wwl/local-sports/lsu/lsu-releases-two-deep-depth-chart-for-liberty-bowl-who-s-playing-and-who-s-sitting-out'
LIBERTY_NOTE='LSU is without leading receiver Jackson Harris and TE Trey\'Dez Green; receiving workload redistribution is unvalidated. Team and affected QB estimates are research only.'
RELIA_FIXTURE='NCAAF:401874429'
RELIA_SOURCE='https://floridagators.com/news/2026/12/28/football-future-starts-at-home-for-clark-with-baugh-watching-reliaquest-bowl-jon-sumrall-duke-clark-jadan-baugh'
RELIA_OUT='https://www.wcjb.com/2026/12/28/baugh-stockton-among-gators-not-play-reliaquest-bowl/'
RELIA_NOTE='Baugh is out and Duke Clark will have an opportunity at RB. Replacement workload is unvalidated; team and affected backfield estimates are research only.'
TEXAS_BOWL_FIXTURE='NCAAF:401874431'
MIZZOU_START='https://mutigers.com/news/2026/12/22/mizzou-football-drinkwitz-promotes-garrett-riley-to-offensive-coordinator'
MIZZOU_SIT='https://mutigers.com/sports/football/roster/player/matt-zollers'
BAYLOR_START='https://www.kwtx.com/2026/12/30/this-isnt-handout-klanderman-team-praise-qb-nate-bennett-earning-texas-bowl-start/'
BAYLOR_SIT='https://baylorbears.com/news/2026/12/22/football-adjust-and-adapt'
TEXAS_BOWL_NOTE='Simmons and Lagway will not play. Zollers and Bennett are the announced starters; replacement exposure and both new play-callers are not validated. Team and affected QB estimates are research only.'
TEXAS_BOWL_QBS={'5195300','5145459'}
SUN_FIXTURE='NCAAF:401874396'
SUN_REPORT='https://sports.yahoo.com/college-football/articles/smu-faces-sun-bowl-roster-130004035.html'
SUN_RAPHAEL='https://sports.yahoo.com/college-football/articles/smu-looks-8th-win-2026-191035216.html'
SUN_NOTE='Melin Ohrstrom, Pittman and Smith are reported out; Jennings and Raphael are not confirmed available for the Sun Bowl. Replacement workload is unvalidated; team estimates are research only.'
VEGAS_FIXTURE='NCAAF:401874430'
VEGAS_REPORT='https://athlonsports.com/college-football/ole-miss-how-pete-golding-win-now-bowl-plan-shapes-vs-usc-las-vegas-bowl'
VEGAS_NOTE='Frazier and Ray are ruled out; replacement rushing and receiving workloads are unvalidated. Team estimates are research only.'
FIESTA_FIXTURE='NCAAF:401874299'
FIESTA_PRINGLE='https://athlonsports.com/college-football/miami-hurricanes-mark-fletcher-girard-pringle-transfer-portal-farewell-message'
FIESTA_REPORT='https://collegefootballplayoff.com/sports/2026/12/8/reports'
FIESTA_BACKFIELD_NOTE='Mallory was Probable on Dec. 28 and is not listed on the Dec. 30 final CFP report; returning workload and backfield split are unconfirmed. Research only until validated.'
PIT_TEN_FIXTURE='NFL:401873166'
PIT_TEN_SOURCE='https://www.steelers.com/news/batko-s-quick-6-steelers-vs-panthers'
PIT_TEN_NOTE='Pittsburgh is preparing Drew Allar for his first start; relief sample and replacement offensive workload are unvalidated. Team and affected QB estimates are research only.'
CFP_INITIAL_QUARTERFINALS={
 ('NCAAF:401874320', '2294'):[
  ('5084300', 'KJ Parker', 'WR', 'Out'),
  ('5193099', 'Tyler Brown', 'DB', 'Out'),
  ('5093886', 'Kamari Moulton', 'RB', 'Out'),
  ('5126570', 'Bodey McCaslin', 'OL', 'Questionable'),
  ('5146845', 'Joseph Anderson', 'DE', 'Questionable'),
 ],
 ('NCAAF:401874320', '87'):[
  ('4837392', 'Ty Washington', 'TE', 'Out'),
  ('5141441', 'Madden Faraimo', 'LB', 'Out'),
  ('5121819', 'Luke Talich', 'S', 'Out'),
  ('5164639', 'Cam Herron', 'OL', 'Out'),
  ('5141707', 'Owen Strebig', 'OL', 'Out'),
  ('5159080', 'Brayden Robinson', 'WR', 'Questionable'),
 ],
 ('NCAAF:401874342', '252'):[
  ('5296269', 'Reggie Frischknecht', 'WR', 'Out'),
  ('5219689', 'Sione Moa', 'RB', 'Out'),
  ('5238342', 'Vincent Tautua', 'DE', 'Out'),
  ('5159072', 'Bott Mulitalo', 'OL', 'Out'),
  ('4869973', 'Trevin Ostler', 'OL', 'Out'),
  ('5092203', 'Bodie Schoonover', 'DE', 'Doubtful'),
  ('5130407', 'Roger Saleapaga II', 'TE', 'Questionable'),
 ],
 ('NCAAF:401874342', '61'):[
  ('5210161', 'AJ Kruah', 'ILB', 'Out'),
  ('5104150', 'Kyron Jones', 'DB', 'Out'),
  ('5245168', 'Nick Abrams II', 'ILB', 'Out'),
  ('5139139', 'Amaris Williams', 'OLB', 'Questionable'),
 ],
 ('NCAAF:401874321', '251'):[
  ('4871053', 'Hollywood Smothers', 'RB', 'Out'),
  ('5079331', 'Kobe Black', 'DB', 'Out'),
  ('4918430', 'Trevor Goosby', 'OL', 'Out'),
  ('4919036', 'Andre Cojoe', 'OL', 'Out'),
  ('5195299', 'Nick Townsend', 'TE', 'Out'),
  ('4868356', 'Hero Kanu', 'DL', 'Out'),
 ],
 ('NCAAF:401874321', '154'):[
  ('5186586', 'Ty Clark III', 'RB', 'Out'),
  ('4954451', 'Rushaun Tongue', 'DB', 'Out'),
  ('5139525', 'Devin Cook', 'DB', 'Out'),
  ('5290775', 'Isaac Nelson', 'LB', 'Doubtful'),
 ],
}
CFP_KNOWN_STATUSES={
 (RELIA_FIXTURE,'57'):[
  ('5079322','Jadan Baugh','RB','Out','Confirmed not playing in the ReliaQuest Bowl',RELIA_OUT),
  ('5303826','Evan Chieca','TE','Out','Confirmed not playing in the ReliaQuest Bowl',RELIA_FLA_REPORT),
  ('5125593','Bailey Stockton','WR','Out','Florida confirms injured and unavailable',RELIA_FLA_REPORT),
  ('5295811','Vernell Brown III','WR','Out','Florida confirms injured and unavailable',RELIA_FLA_REPORT),
  ('5271234','Justin Williams','WR','Out','Florida confirms injured and unavailable',RELIA_FLA_REPORT),
  ('4870978','Jaden Robinson','LB','Out','Florida confirms injured and unavailable',RELIA_FLA_REPORT),
 ],
 (RELIA_FIXTURE,'158'):[
  ('5083370','Jacory Barney Jr.','WR','Out','Nebraska offensive coordinator media coverage confirms not with team in Tampa',RELIA_NEB_REPORT),
 ],
 (LIBERTY_FIXTURE,'99'):[
  ('5079420',"Trey'Dez Green",'TE','Out','Reported absent from Liberty Bowl two-deep; preparing for draft',LIBERTY_REPORT),
  ('5114311','Jackson Harris','WR','Out','Reported unavailable for Liberty Bowl after declaring for draft',LIBERTY_REPORT),
 ],
 (TEXAS_BOWL_FIXTURE,'142'):[
  ('5141684','Austin Simmons','QB','Out','Declared for draft; Zollers will start the bowl',MIZZOU_SIT),
 ],
 (TEXAS_BOWL_FIXTURE,'239'):[
  ('5079555','DJ Lagway','QB','Out','Baylor confirms new QB after Lagway departure',BAYLOR_SIT),
  ('5295723','Caden Knighten','RB','Out','Baylor beat coverage reports absence',TEXAS_KNIGHTEN_REPORT),
 ],
 (SUN_FIXTURE,'2567'):[
  ('4870843','Theo Melin Ohrstrom','TE','Out','Coach Lashlee confirmed opt-out',SUN_REPORT),
  ('4870954','Randy Pittman Jr.','TE','Out','Multiple pregame reports identify absence','https://www.latimes.com/sports/newsletter/2026-12-31/usc-ucla-bowl-games'),
  ('5155519','Yannick Smith','WR','Out','Multiple pregame reports identify absence','https://www.si.com/college/smu/football/smu-bowl-game-preview-as-smu-faces-no-15-ucla-in-el-paso-sun-bowl'),
 ],
 (VEGAS_FIXTURE,'145'):[
  ('5084286','Makhi Frazier','RB','Out','Coach Golding ruled out',VEGAS_REPORT),
  ('4870912','Traylon Ray','WR','Out','Coach Golding ruled out',VEGAS_REPORT),
 ],
 (MUSIC_FIXTURE,'213'):[
  ('4899484','Andrew Rappleyea','TE','Out','Reported unavailable for the Music City Bowl',MUSIC_PSU),
 ],
 (FIESTA_FIXTURE,'2390'):[
  ('5156998','CharMar Brown','RB','Out','Official CFP game-day report Dec. 30 at 6 p.m. ET',FIESTA_REPORT),
  ('5226976','Romanas Frederique Jr.','DB','Out','Official CFP game-day report Dec. 30 at 6 p.m. ET',FIESTA_REPORT),
 ],
 ('NCAAF:401874410','2649'):[
  ('5082330','John Alan Richter','QB','Out','Toledo told The Blade Richter will not play in the Cure Bowl','https://www.toledoblade.com/sports/ut/2026/12/16/quarterback-richter-miss-bowl-game-enter-transfer-portal/stories/20261216094'),
 ],
 ('NCAAF:401874411','9'):[
  ('5031157','Reed Harris','WR','Out','Not playing in the Independence Bowl','https://arizonasports.com/ncaa/arizona-state/asu-football/raiden-vines-bright-reed-harris-bowl'),
  ('4870850','Omarion Miller','WR','Out','Coach Kenny Dillingham said he will not play in the bowl','https://arizonasports.com/ncaa/arizona-state/asu-football/omarion-miller-leaving'),
 ],
 (MYRTLE_FIXTURE,'2393'):[
  ('5194626','Roman Gagliano','QB','Out','Middle Tennessee officially ruled him out of the bowl',MYRTLE_QB_SOURCE),
 ],

 ('NCAAF:401874296','2294'):[
  ('5084300','KJ Parker','WR','Out',IOWA_TENN_FINAL,CFP_REPORT),
  ('5193099','Tyler Brown','DB','Out',IOWA_TENN_FINAL,CFP_REPORT),
  ('5093886','Kamari Moulton','RB','Out',IOWA_TENN_FINAL,CFP_REPORT),
 ],
 ('NCAAF:401874295','84'):[
  ('4870721','A.J. Harris','DB','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('5290926','Parker Elmore','TE','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('4878843','Drew Clausen','LS','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('4685276','Joe Brunner','OL','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('4833364','Bray Lynch','OL','Out',CFP_FINAL_REPORT,CFP_REPORT),
 ],
 ('NCAAF:401874295','252'):[
  ('5130407','Roger Saleapaga II','TE','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('5219689','Sione Moa','RB','Out',CFP_FINAL_REPORT,CFP_REPORT),
  ('5092203','Bodie Schoonover','DE','Out',CFP_FINAL_REPORT,CFP_REPORT),
 ],
 ('NCAAF:401874296','2633'):[
  ('4870683','Ethan Davis','TE','Out',IOWA_TENN_FINAL,CFP_REPORT),
  ('5199950','Nic Moore','OL','Out',IOWA_TENN_FINAL,CFP_REPORT),
  ('5086640','Wendell Moe Jr.','OL','Out',IOWA_TENN_FINAL,CFP_REPORT),
  ('5158973','Faizon Brandon','QB','Out','Season-ending injury; CFP report',CFP_REPORT),
  ('5079580','Mike Matthews','WR','Out','Official CFP availability report',CFP_REPORT),
  ('5141598','Daune Morris','RB','Out','Official CFP availability report',CFP_REPORT),
 ],
}

# Verified membership is not a starting assignment or an availability report.
FAU_BOWL_ROSTER='https://fausports.com/gameday/football-vs-connecticut/football/3071/roster-14'
FAU_BOWL_MEMBERSHIP='Florida Atlantic’s official bowl roster confirms membership'
IOWA_CFP_DEPTH='https://storage.googleapis.com/hawkeyesports-prod/2026/12/12/xf7P8PSHKVozqe0L4F54BgCogPDoVLqehc9MNtsb.pdf#page=60'
BOISE_CFP_ROSTER='https://broncosports.com/sports/football/roster/2026'
TEAM_ROSTER_MEMBERSHIP='Official team roster confirms membership, not availability'
GIANTS_SINGLETARY='https://www.giants.com/team/players-roster/devin-singletary/logs/'
GIANTS_DESROSIERS='https://www.giants.com/news/week-14-tracker-latest-news-notes-roster-moves-seattle-seahawks'
TB_COMMITTEE_SOURCE='https://www.buccaneers.com/news/collective-running-back-approach-week-15-facing-a-slippery-qb-in-spencer-rattler-more-bucs-blitz'
TB_COMMITTEE_NOTE='Tampa Bay plans to use Sean Tucker and Josh Williams with Bucky Irving out. Carry split is unconfirmed and not modeled.'
MIA_GB_FIXTURE='NFL:401873133'
MIA_QBS={'4242512','4433971'}
MIA_QB_NOTE='Malik Willis was activated, but Miami has not confirmed the starter. QB and team estimates are research only.'
MIA_ACTIVATION='https://www.miamidolphins.com/news/dolphins-make-roster-moves-x3664'
NFL_KNOWN_STARTERS={
 (NYG_DAL_FIXTURE,'19'):(NYG_DAL_QB,'Jameis Winston',NYG_DAL_SOURCE),
 (PIT_TEN_FIXTURE,'23'):('4714771','Drew Allar',PIT_TEN_SOURCE),
 (NE_KC_FIXTURE,'17'):('4240391','Tommy DeVito',PATRIOTS_GAMEDAY),
 ('NFL:401873131','11'):('4429084','Anthony Richardson Sr.','https://www.colts.com/news/colts-at-titans-preview-can-anthony-richardson-sr-keep-rolling-in-week-15'),
 ('NFL:401873132','30'):('4889929','Quinn Ewers','https://www.jaguars.com/news/friday-news-lawrence-out-sunday'),
 ('NFL:401873134','18'):('4426339','Spencer Rattler','https://www.neworleanssaints.com/news/ball-security-tops-list-for-new-orleans-saints-offense-against-opportunistic-tampa-bay-defense'),
}
TB_COMMITTEE_PLAYERS={'4430871':'Sean Tucker','4568024':'Josh Williams'}

def backfield_role_note(fixture,team_id,player_id):
 if fixture.get('id')=='NFL:401873134' and str(team_id)=='27' and player_id in TB_COMMITTEE_PLAYERS:
  return TB_COMMITTEE_NOTE
 return None

FOOTBALL_ROSTER_EVIDENCE={
 (ROSE_FIXTURE,'251'):[
  ('5218633','Ryan Wingo','WR','Official Rose Bowl game notes confirm roster membership; not listed on final CFP availability report','https://texaslonghorns.com/documents/download/2026/12/23/CFP_Quarterfinal_-_Rose_Bowl_vs._Wake_Forest.pdf'),
  ('5141757','Emaree Winston','TE','Official Rose Bowl game notes confirm roster membership; not listed on final CFP availability report','https://texaslonghorns.com/documents/download/2026/12/23/CFP_Quarterfinal_-_Rose_Bowl_vs._Wake_Forest.pdf'),
 ],
 (ARIZONA_FIXTURE,'2449'):[
  ('5228002','Jackson Williams','WR','Official Arizona Bowl game notes confirm roster membership; reported practicing Dec. 31','https://gobison.com/documents/download/2026/12/28/NDSU_FB_Notes_20261228.pdf'),
 ],
 (RESPONDER_FIXTURE,'2348'):[
  ('4431484','Jay Wilkerson','WR','Official bowl flipcard lists him first at WR; membership does not establish workload','https://media.bowlseason.com/schedule/flipcards/2027-first-responder-bowl.pdf'),
  ('5265463','Luke Watkins','WR','Official bowl flipcard lists him first at WR; membership does not establish workload','https://media.bowlseason.com/schedule/flipcards/2027-first-responder-bowl.pdf'),
 ],
 (PEACH_FIXTURE,'61'):[
  (pid,name,pos,TEAM_ROSTER_MEMBERSHIP,GEORGIA_ROSTER)
  for pid,name,pos in (
   ('4685578','Gunner Stockton','QB'),('5172095','Bo Walker','RB'),
   ('5141671','Talyn Taylor','WR'),('5141756','Elyiss Williams','TE'),
   ('5077226','Peyton Woodring','PK'),('5105269','Sacovie White-Helton','WR'),
   ('5297763','Tyler J. Williams','WR'),('5141749','CJ Wiley','WR'),
   ('5290851','Harran Zureikat','PK'))],

 (FIESTA_FIXTURE,'2390'):[
  ('5159175','Malachi Toney','WR','Official Miami roster confirms membership, not game availability','https://miamihurricanes.com/sports/football/roster/season/2026-27/player/malachi-toney'),
  ('5164365','Daylyn Upshaw','WR','Official Miami roster confirms membership, not game availability','https://miamihurricanes.com/sports/football/roster/season/2026-27/player/daylyn-upshaw'),
 ],

 ('NCAAF:401874411','264'):[
  ('5079653','Demond Williams Jr.','QB','Listed first on Washington’s official bowl depth chart',UW_BOWL),
  ('4871068','Rashid Williams','WR','Listed first on Washington’s official bowl depth chart',UW_BOWL),
 ],
 (MYRTLE_FIXTURE,'2026'):[
  ('4871065','Treyaun Webb','RB',TEAM_ROSTER_MEMBERSHIP,'https://appstatesports.com/sports/football/roster/treyaun-webb/10953'),
 ],
 (MYRTLE_FIXTURE,'2393'):[
  ('5084468','Hogan Wasson','WR',TEAM_ROSTER_MEMBERSHIP,'https://goblueraiders.com/sports/football/roster/hogan-wasson/14789'),
 ],
 (PINSTRIPE_FIXTURE,'77'):[
  ('5154734','Griffin Wilde','WR',TEAM_ROSTER_MEMBERSHIP,'https://nusports.com/news/2026/12/18/northwestern-announces-group-of-returners-for-2027-football-season'),
  ('5222752','Drew Wagner','WR',TEAM_ROSTER_MEMBERSHIP,'https://nusports.com/sports/football/roster/player/drew-wagner'),
  ('4685545','Gavin Sawchuk','RB',TEAM_ROSTER_MEMBERSHIP,'https://nusports.com/sports/football/roster'),
  ('4912163','Braden Turner','DB',TEAM_ROSTER_MEMBERSHIP,'https://nusports.com/sports/football/roster'),
 ],
 (PINSTRIPE_FIXTURE,'258'):[
  ('4685594','Dakota Twitty','TE',TEAM_ROSTER_MEMBERSHIP,'https://virginiasports.com/sports/football/roster/player/dakota-twitty'),
 ],

 ('NFL:401873130','19'):[
  ('4040761','Devin Singletary','RB',TEAM_ROSTER_MEMBERSHIP,GIANTS_SINGLETARY),
 ],

 ('NCAAF:401874296','2633'):[
  ('5290182','Luca Wolf','TE',TEAM_ROSTER_MEMBERSHIP,
   'https://utsports.com/sports/football/roster/luca-wolf/23097'),
 ],
 ('NCAAF:401874296','2294'):[
  ('5218931','DJ Vonnahme','TE','Official Iowa bowl depth chart confirms roster membership',IOWA_CFP_DEPTH),
  ('5142226','Xavier Williams','RB','Official Iowa bowl depth chart confirms roster membership',IOWA_CFP_DEPTH),
 ],
 ('NCAAF:401874297','251'):[
  ('5218633','Ryan Wingo','WR',TEAM_ROSTER_MEMBERSHIP,
   'https://texaslonghorns.com/sports/football/roster/wingo-ryan/16938'),
  ('5141757','Emaree Winston','TE',TEAM_ROSTER_MEMBERSHIP,
   'https://texaslonghorns.com/sports/football/roster/emaree-winston/17024'),
 ],
 ('NCAAF:401874297','68'):[
  ('5080888','Matt Wagner','TE',TEAM_ROSTER_MEMBERSHIP,BOISE_CFP_ROSTER),
  ('5120669','Akeem Wright','WR',TEAM_ROSTER_MEMBERSHIP,BOISE_CFP_ROSTER),
  ('5252200','Qumonte Williams Jr.','WR',TEAM_ROSTER_MEMBERSHIP,BOISE_CFP_ROSTER),
 ],
 ('NCAAF:401874405','2226'):[
  ('4869991','Caden Veltkamp','QB',FAU_BOWL_MEMBERSHIP,FAU_BOWL_ROSTER),
  ('5122155','Brady Tillman III','RB',FAU_BOWL_MEMBERSHIP,FAU_BOWL_ROSTER),
  ('4920163','Kelby Valsin','WR',FAU_BOWL_MEMBERSHIP,FAU_BOWL_ROSTER),
  ('5151193','Marcus Vinson','TE',FAU_BOWL_MEMBERSHIP,FAU_BOWL_ROSTER),
 ],
 ('NCAAF:401874295','84'):[
  ('4695867','Grant Wilson','QB','Official Indiana game notes confirm roster membership',
   'https://static.iuhoosiers.com/custompages/PDF/fb/2026/26-12-18-Notes_at_BYU.pdf#page=26'),
 ],
 (TT_CFP_FIXTURE,TT_TEAM):[
  ('4773919','Thomas Castellanos','QB','Texas Tech confirms eligibility restored by court order; eligibility does not establish workload',TT_ELIGIBILITY),
  ('5086393',"J'Koby Williams",'RB','Texas Tech’s official playoff depth chart confirms roster membership',TT_DEPTH_CHART),
 ],
 ('NCAAF:401874298','2390'):[
  ('5164365','Daylyn Upshaw','WR',TEAM_ROSTER_MEMBERSHIP,
   'https://miamihurricanes.com/sports/football/roster/season/2026-27/player/daylyn-upshaw'),
  ('5159175','Malachi Toney','WR','Official Miami roster confirms membership',
   'https://miamihurricanes.com/sports/football/roster'),
 ],
}

def football_roster_evidence(fixture,team_id):
 if fixture.get('sport') not in football_weather.SPORTS:return ()
 return FOOTBALL_ROSTER_EVIDENCE.get((fixture.get('id'),str(team_id)),())

def football_roster_verified(fixture,team_id,player_id):
 return any(pid==player_id for pid,*_ in football_roster_evidence(fixture,team_id))

def cfp_workload_unconfirmed(fixture,team_id,player_id):
 # Do not turn backup QB roster evidence into a prop based on past starts.
 identity=(fixture.get('id'),str(team_id),player_id)
 if identity[:2]==(NYJ_MIN_FIXTURE,'20') and player_id in NYJ_MIN_QBS:return True
 if identity in {(NYG_DAL_FIXTURE,'19',NYG_DAL_QB),(NE_DEN_FIXTURE,'17','4240391'),(NE_DEN_FIXTURE,'17','4431465')}:return True
 return identity in {('NCAAF:401874295','84','4695867'),('NCAAF:401874409','193','5388435'),(MUSIC_FIXTURE,'96','5244730'),(RESPONDER_FIXTURE,'235','5079548'),(RELIA_FIXTURE,'57','5295814'),(ARIZONA_FIXTURE,'195','5244755'),(ARIZONA_FIXTURE,'2449','5297927'),(RESPONDER_FIXTURE,'2348','5215381')} or (
    identity[:2]==(SF_PHI_FIXTURE,'21') and player_id in SF_PHI_QBS) or (
    identity[0]==TEXAS_BOWL_FIXTURE and (identity[1],player_id) in {('142','5195300'),('239','5145459')}) or (
    identity[:2]==(TT_CFP_FIXTURE,TT_TEAM) and player_id in TT_QBS and player_id!=TT_CONFIRMED_STARTER)

def player_roster_eligible(fixture,team_id,player_id):
 if football_roster_verified(fixture,team_id,player_id):return True
 if fixture.get('roster_ids') and player_id not in fixture['roster_ids']:return False
 current=fixture.get('football_rosters',{}).get(team_id,{})
 return not current.get('complete') or player_id in current['players']

def cfp_team_projection(row,statuses=()):
 if (row.get('event_id')==TT_CFP_FIXTURE and not row.get('player_id') and (
     TT_CONFIRMED_STARTER is None or any(
     r.get('player_id')==TT_CONFIRMED_STARTER and unavailable(r.get('status')) for r in statuses))):
  row['flags']=list(row.get('flags') or [])+[TT_QB_FLAG]
  row['availability_uncertain']=True
 if row.get('event_id')==MIA_GB_FIXTURE and (not row.get('player_id') or row.get('player_id') in MIA_QBS):
  row['flags']=list(row.get('flags') or [])+[MIA_QB_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==HOU_PHI_FIXTURE and (not row.get('player_id') or row.get('player_id') in PHI_QBS):
  row['flags']=list(row.get('flags') or [])+[PHI_QB_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==SF_PHI_FIXTURE and (not row.get('player_id') or row.get('player_id') in SF_PHI_QBS):
  row['flags']=list(row.get('flags') or [])+[SF_PHI_QB_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==CITRUS_FIXTURE and not row.get('player_id'):
  row['flags']=list(row.get('flags') or [])+[CITRUS_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==ARIZONA_FIXTURE and (not row.get('player_id') or row.get('player_id') in ('5228762','5244755')):
  row['flags']=list(row.get('flags') or [])+[ARIZONA_NOTE]
  row['availability_uncertain']=True
 for eid,qbs,note in ((NYG_DAL_FIXTURE,{NYG_DAL_QB},NYG_DAL_NOTE),(NE_DEN_FIXTURE,NE_KC_QBS,NE_DEN_NOTE),(NYJ_MIN_FIXTURE,NYJ_MIN_QBS,NYJ_MIN_NOTE)):
  if row.get('event_id')==eid and (not row.get('player_id') or row.get('player_id') in qbs):
   row['flags']=list(row.get('flags') or [])+[note]
   row['availability_uncertain']=True
 if row.get('event_id')==NE_KC_FIXTURE and (not row.get('player_id') or row.get('player_id') in NE_KC_QBS):
  row['flags']=list(row.get('flags') or [])+[NE_KC_QB_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==MUSIC_FIXTURE and (not row.get('player_id') or row.get('player_id') in ('4918099','5244730','4801299','4912067')):
  row['flags']=list(row.get('flags') or [])+[MUSIC_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==RESPONDER_FIXTURE and (not row.get('player_id') or row.get('player_id') in ('5165807','5079548','5150998','5296376','5184630','5215381')):
  row['flags']=list(row.get('flags') or [])+[RESPONDER_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==LIBERTY_FIXTURE and (not row.get('player_id') or row.get('player_id')=='5078810'):
  row['flags']=list(row.get('flags') or [])+[LIBERTY_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==RELIA_FIXTURE and (not row.get('player_id') or row.get('player_id')=='5295815'):
  row['flags']=list(row.get('flags') or [])+[RELIA_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==TEXAS_BOWL_FIXTURE and (not row.get('player_id') or row.get('player_id') in TEXAS_BOWL_QBS):
  row['flags']=list(row.get('flags') or [])+[TEXAS_BOWL_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id') in (SUN_FIXTURE,VEGAS_FIXTURE) and not row.get('player_id'):
  row['flags']=list(row.get('flags') or [])+[SUN_NOTE if row['event_id']==SUN_FIXTURE else VEGAS_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==FIESTA_FIXTURE and row.get('player_id')=='5160496':
  row['flags']=list(row.get('flags') or [])+[FIESTA_BACKFIELD_NOTE]
  row['availability_uncertain']=True
 if row.get('event_id')==FIESTA_FIXTURE and row.get('player_id')=='5141593':
  row['flags']=list(row.get('flags') or [])+['Joshua Moore is not listed on the Dec. 30 final CFP report; post-injury usage is unconfirmed. Research only.']
  row['availability_uncertain']=True
 if row.get('event_id')==PIT_TEN_FIXTURE and (not row.get('player_id') or row.get('player_id') in ('4714771','4429955')):
  row['flags']=list(row.get('flags') or [])+[PIT_TEN_NOTE]
  row['availability_uncertain']=True
 hold=TUESDAY_BOWL_HOLDS.get(row.get('event_id'))
 if hold and (not row.get('player_id') or row.get('player_id') in hold[1]):
  row['flags']=list(row.get('flags') or [])+[hold[0]]
  row['availability_uncertain']=True
 if row.get('event_id')==MYRTLE_FIXTURE:
  note=MYRTLE_QB_NOTE if not row.get('player_id') else MYRTLE_PICKETT_NOTE if row.get('player_id')=='5300543' else None
  if note:
   row['flags']=list(row.get('flags') or [])+[note]
   row['availability_uncertain']=True
 return row

def reconcile_football_availability(events, fixture, boxes, statuses):
 by_player={(r['team_id'],r['player_id']):r for r in statuses}
 for side in ('home','away'):
  tid=fixture[side]['id'];roster=fixture.get('football_rosters',{}).get(tid,{})
  def record(pid,name,position,status,detail,source=None):
   by_player[tid,pid]={'player_id':pid,'player':name,'position':position,'team_id':tid,
     'status':status,'detail':detail,'event_id':fixture['id'],'source_url':source}
  for pid,(name,position,status) in roster.get('statuses',{}).items():
   existing=by_player.get((tid,pid),{}).get('status')
   if not unavailable(existing) or (existing=='Not on current roster' and status!=existing):
    record(pid,name,position,status,'Current ESPN team roster designation')
  for pid,name,position,detail,source in football_roster_evidence(fixture,tid):
   if fixture.get('roster_ids') and pid not in fixture['roster_ids']:
    fixture['roster_ids']=[*fixture['roster_ids'],pid]
   prior=by_player.get((tid,pid),{})
   if (fixture['id'],tid,pid) in BOWL_PENDING and not unavailable(prior.get('status')) and prior.get('status') not in ('Questionable','Doubtful'):
    record(pid,name,position,BOWL_AVAIL_UNCONFIRMED,detail,source)
   elif not prior or prior.get('status') in ('Not on current roster',ROSTER_UNVERIFIED):
    status=TT_QB_STATUS if pid=='4773919' and cfp_workload_unconfirmed(fixture,tid,pid) else 'Not listed'
    record(pid,name,position,status,detail,source)
  if roster.get('complete'):
   for game in team_past(events,fixture,tid)[-4:]:
    for row in boxes.get(game['id'],[]):
     pid=row['player_id']
     if not pid or row['team_id']!=tid or pid in roster['players']:continue
     if str(pid).startswith('-') and row.get('player','').strip().lower()=='team':continue
     if football_roster_verified(fixture,tid,pid):continue
     if by_player.get((tid,pid),{}).get('status') in (None,'','Active','Not listed',ROSTER_UNVERIFIED):
      record(pid,row['player'],row.get('position') or '', ROSTER_UNVERIFIED,
        'Recent contributor missing from the league roster feed; game status is not established')
  if fixture['id']=='NCAAF:401874409' and tid=='193':
   prior=by_player.get((tid,'5388435'),{})
   if not unavailable(prior.get('status')):
    record('5388435','Caleb Heavner','QB',prior.get('status') or 'Not listed',
           'Miami lists Bellisari as the starter for its last two games. No starter workload is assumed for Heavner.',MIAMI_OH_BOWL)
  if fixture.get('sport')=='NCAAF':
   for entry in CFP_KNOWN_STATUSES.get((fixture['id'],str(tid)),[]):record(*entry)
   for pid,name,pos,status in CFP_INITIAL_QUARTERFINALS.get((fixture['id'],str(tid)),[]):
    prior=by_player.get((tid,pid),{})
    if fixture['id']==ROSE_FIXTURE:
     updated_status='Not listed' if pid=='4919036' else 'Out'
     record(pid,name,pos,updated_status,ROSE_UPDATE,ROSE_REPORT)
     continue
    if fixture['id']==PEACH_FIXTURE:
     record(pid,name,pos,'Out',PEACH_FINAL,CFP_REPORT)
     continue
    if fixture['id']==COTTON_FIXTURE:
     final_status={'5126570':'Not listed','5146845':'Not listed','5159080':'Game Time Decision'}.get(pid,status)
     if final_status!='Not listed' or not unavailable(prior.get('status')):
      record(pid,name,pos,final_status,COTTON_FINAL,CFP_REPORT)
     continue
    if status=='Out' or not unavailable(prior.get('status')) or prior.get('status')=='Not on current roster':
     record(pid,name,pos,status,'Official CFP initial quarterfinal report, Dec. 29 at 8:10 p.m. ET',FIESTA_REPORT)
  if fixture['id']==MUSIC_FIXTURE and tid=='96':
   prior=by_player.get((tid,'4918099'),{})
   if not unavailable(prior.get('status')):
    record('4918099','Kenny Minchey','QB',BOWL_AVAIL_UNCONFIRMED,'ESPN reports he is expected to miss the game; final status not yet confirmed',MUSIC_KENTUCKY)
   prior=by_player.get((tid,'5244730'),{})
   if not unavailable(prior.get('status')):
    record('5244730','Matt Ponatoski','QB',prior.get('status') or 'Not listed','Reported expected starter; two prior career snaps, not confirmed',MUSIC_KENTUCKY)
  if fixture['id']==MUSIC_FIXTURE and tid=='213':
   prior=by_player.get((tid,'4912067'),{})
   if not unavailable(prior.get('status')):
    record('4912067','Chase Sowell','WR',BOWL_AVAIL_UNCONFIRMED,'Coach Campbell called him questionable to doubtful; not confirmed out',MUSIC_PSU)
  if fixture['id']==SF_PHI_FIXTURE and tid=='21':
   for pid,name,pos in (('3929630','Saquon Barkley','RB'),('4360698','Joe Milton III','QB'),('4567123','Byron Young','DT')):
    record(pid,name,pos,'Injured Reserve','Official Dec. 23 season-ending injured reserve transaction',PHI_IR_SOURCE)
   record('4432777','Jeremiah Trotter Jr.','LB','Out','Coach confirms season-ending injury',SF_PHI_QB_SOURCE)
   for pid,name in (('4685201','Tanner McKee'),('4879250','Cole Payton')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,'QB',prior.get('status') or 'Not listed',SF_PHI_QB_NOTE,SF_PHI_QB_SOURCE)
  if fixture['id']==CITRUS_FIXTURE and tid=='201':
   for pid,name,pos,detail,source in (
    ('5080703','Isaiah Sategna III','WR','Reported no bowl practices; participation not confirmed',CITRUS_REPORT),
    ('5141386','Tory Blaylock','RB','Reported portal departure and not expected to participate','https://theozarkedge.com/cfb/opt-outs/'),
    ('4878109','Hayden Hansen','TE','Reported injured and doubtful; participation not established','https://www.koogaprops.com/college-football/bowl-opt-outs')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,detail,source)
  if fixture['id']==ARIZONA_FIXTURE and tid=='195':
   prior=by_player.get((tid,'5228764'),{})
   if not unavailable(prior.get('status')):
    record('5228764','Riley Neer','WR',BOWL_AVAIL_UNCONFIRMED,'Reported departure; bowl game notes list him, but participation is not established','https://woub.org/2027/01/01/preview-ohio-football-heads-west-to-face-north-dakota-state-in-the-snoop-dogg-arizona-bowl/')
   prior=by_player.get((tid,'5228762'),{})
   if not unavailable(prior.get('status')):
    record('5228762','Nick Poulos','QB',BOWL_AVAIL_UNCONFIRMED,'Injured in finale; Davis reported starting; participation unconfirmed',ARIZONA_OHIO_REPORT)
   prior=by_player.get((tid,'5244755'),{})
   if not unavailable(prior.get('status')):
    record('5244755','Levi Davis','QB',prior.get('status') or 'Not listed',ARIZONA_NOTE,ARIZONA_OHIO_REPORT)
  if fixture['id']==ARIZONA_FIXTURE and tid=='2449':
   prior=by_player.get((tid,'5297927'),{})
   if not unavailable(prior.get('status')):
    record('5297927','Preston Brown','QB',prior.get('status') or 'Not listed','Hayes is expected to start; backup QB exposure is unconfirmed, so no starter workload is assumed','https://www.koogasports.com/college-football/north-dakota-state-bowl-opt-outs')
   for pid,name,pos,detail in (('5228015','Reis Kessel','TE','Reported not expected to play; pending confirmation'),('5154224','DJ Scott','RB','Missed conference title game; availability unconfirmed')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,detail,ARIZONA_NDSU_REPORT)
  if fixture['id']==RESPONDER_FIXTURE and tid=='235':
   prior=by_player.get((tid,'5165807'),{})
   if not unavailable(prior.get('status')):
    record('5165807','Marcus Stokes','QB',BOWL_AVAIL_UNCONFIRMED,'Memphis officially names Noland starter; Stokes participation not established',RESPONDER_MEM_REPORT)
   prior=by_player.get((tid,'5079548'),{})
   if not unavailable(prior.get('status')):
    fixture.setdefault('confirmed_qb',{})[tid]={'player_id':'5079548','player':'Air Noland','source_url':RESPONDER_MEM_REPORT,'detail':RESPONDER_NOTE}
    record('5079548','Air Noland','QB',prior.get('status') or 'Not listed',RESPONDER_NOTE,RESPONDER_MEM_REPORT)
   for pid,name,pos in (('5079354','Stonka Burnside','WR'),('5220352','Hunter Tipton','TE')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,'Conflicting bowl participation reports; hold until game-day confirmation','https://www.theozarkedge.com/cfb/preview/memphis-vs-louisiana-tech-preview-2027/')
  if fixture['id']==RESPONDER_FIXTURE and tid=='2348':
   for pid,name,pos,detail in (
    ('5382992','Rayshun Hurt','RB','Reported absent from bowl depth chart; participation unconfirmed'),
    ('4685517','Talyn Shettron','WR','Reported among expected departures; no game-day participation confirmation'),
    ('5224217','Marcus Calwise Jr.','WR','Reported among expected departures and absent from bowl depth chart; participation unconfirmed')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,detail,'https://www.koogaprops.com/college-football/louisiana-tech-bowl-opt-outs')
   prior=by_player.get((tid,'5215381'),{})
   if not unavailable(prior.get('status')):
    record('5215381','Brady Vodicka','QB',prior.get('status') or 'Not listed',RESPONDER_NOTE,RESPONDER_VODICKA_REPORT)

   for pid,name,pos in (('5150998','Blake Baker','QB'),('5296376','Trey Kukuk','QB'),('5218381','Jalen Mickens','WR'),('5121453','Eli Finley','TE'),('5184630','Jackson Bradley','QB')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,'Reported departures/uncertain bowl participation; replacement workload unconfirmed',RESPONDER_LT_REPORT)
  if fixture['id']==RELIA_FIXTURE and tid=='57':
   prior=by_player.get((tid,'5295814'),{})
   if not unavailable(prior.get('status')):
    record('5295814','Tramell Jones Jr.','QB',prior.get('status') or 'Not listed','Florida identifies Jones as the backup QB; no starter workload assumed','https://floridagators.com/news/2026/12/29/football-familiar-turf-unfamiliar-territory-for-gators-qb-griffin-buster-faulkner-aaron-philo-jon-sumrall-reliaquestbowl')
   prior=by_player.get((tid,'5295815'),{})
   if not unavailable(prior.get('status')):
    record('5295815','Duke Clark','RB',prior.get('status') or 'Not listed',RELIA_NOTE,RELIA_SOURCE)
  if fixture['id']==TEXAS_BOWL_FIXTURE and tid=='142':
   prior=by_player.get((tid,'4870869'),{})
   if not unavailable(prior.get('status')):
    record('4870869','Brett Norfleet','TE',BOWL_AVAIL_UNCONFIRMED,'Coach does not expect him to play; hold pending game-day confirmation','https://abc17news.com/sports/2026/12/30/mizzou-football-rolls-with-the-punches-ahead-of-2026-finale-in-texas-bowl/')
  if fixture['id']==TEXAS_BOWL_FIXTURE and tid in ('142','239'):
   pid,name,source=('5195300','Matt Zollers',MIZZOU_START) if tid=='142' else ('5145459','Nate Bennett',BAYLOR_START)
   prior=by_player.get((tid,pid),{})
   if not unavailable(prior.get('status')):
    fixture.setdefault('confirmed_qb',{})[tid]={'player_id':pid,'player':name,'source_url':source,'detail':TEXAS_BOWL_NOTE}
    record(pid,name,'QB',prior.get('status') or 'Not listed',TEXAS_BOWL_NOTE,source)
  if fixture['id']==SUN_FIXTURE and tid=='2567':
   for pid,name,pos,source in (('5084084','Kevin Jennings','QB',SUN_REPORT),('4899368','Kendrick Raphael','RB',SUN_RAPHAEL)):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,BOWL_AVAIL_UNCONFIRMED,'Participation not confirmed; keep projections on hold pending game-day availability',source)
  if fixture['id']==FIESTA_FIXTURE and tid=='2390':
   # Agency says Pringle will not remain through the postseason, but his final game status is not established.
   prior=by_player.get((tid,'5164331'),{})
   if not unavailable(prior.get('status')):
    record('5164331','Girard Pringle Jr.','RB',BOWL_AVAIL_UNCONFIRMED,'Agency reports departure during postseason; final availability not confirmed',FIESTA_PRINGLE)
   for pid,name,pos,status,note in (
     ('5141593','Joshua Moore','WR','Not listed','Not listed on the official CFP game-day report; post-injury workload unconfirmed'),):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')) and not prior.get('updated'):
     record(pid,name,pos,status,note,FIESTA_REPORT)
  if fixture['id']==FIESTA_FIXTURE and tid=='254':
   prior=by_player.get((tid,'5141570'),{})
   if not unavailable(prior.get('status')):
    record('5141570','Sione Motuapuaka','TE','Game Time Decision','Official CFP game-day report Dec. 30 at 6 p.m. ET',FIESTA_REPORT)
  if fixture['id']==TT_CFP_FIXTURE and tid==TT_TEAM and TT_CONFIRMED_STARTER:
   qb=TT_CONFIRMED_STARTER
   prior=by_player.get((tid,qb),{})
   if not unavailable(prior.get('status')):
    detail='Expected starter per Texas Tech depth chart; eligibility restored and not listed on final CFP report'
    fixture.setdefault('confirmed_qb',{})[tid]={'player_id':qb,'player':'Thomas Castellanos',
      'source_url':TT_DEPTH_CHART,'detail':detail,
      'eligibility_source_url':TT_ELIGIBILITY,'availability_source_url':CFP_REPORT}
    record(qb,'Thomas Castellanos','QB','Active',detail,TT_DEPTH_CHART)
  if fixture['id']=='NFL:401873160' and tid=='30':
   gameday='https://www.jaguars.com/news/in-and-out-2026-week-17-bates-milum-and-thomas-inactive-for-commanders-vs-jaguars'
   for pid,name,pos in (
    ('3919512','Jessie Bates III','S'),('4911851','LeQuint Allen Jr.','RB'),
    ('4432773','Brian Thomas Jr.','WR'),('4836472','Bryan Thomas Jr.','DE'),
    ('4431463','Wyatt Milum','OL'),('4612298','Albert Regis','DT')):
    record(pid,name,pos,'Inactive','Official Jan. 2 game-day inactive',gameday)
   for pid,name,pos in (('4685415','Travis Hunter','WR'),('4240610','Ventrell Miller','LB')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,pos,'Active','Not on the official final inactive list; workload is not established by active status',gameday)
  if fixture['id']=='NFL:401873156' and tid=='33':
   record('4696882','Devontez Walker','WR','Injured Reserve','Placed on IR December 19; team transaction log shows no activation','https://www.baltimoreravens.com/team/transactions/')
  if fixture['id']=='NFL:401873156':
   inactive={
    '33':(('4694334','Keyon Martin','CB'),('4565311','Aeneas Peebles','DT'),('4432661','Rayshaun Benny','DT')),
    '4':(('4689117','Brian Parker II','OT'),('5081542','Landon Robinson','DT')),
   }
   for pid,name,pos in inactive.get(tid,()):
    record(pid,name,pos,'Inactive','Official Dec. 31 game-day inactive','https://www.bengals.com/news/bengals-ravens-inactives-week-17-2026')
  if fixture['id']=='NFL:401873130' and tid=='19':
   record('4691889','Greg Desrosiers Jr.','RB','Released','Giants confirmed he was waived December 12',GIANTS_DESROSIERS)
  if fixture['id']=='NFL:401873134' and tid=='27':
   for pid,name in TB_COMMITTEE_PLAYERS.items():
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,'RB',prior.get('status') or 'Not listed',TB_COMMITTEE_NOTE,TB_COMMITTEE_SOURCE)
  if fixture['id']==NE_KC_FIXTURE and tid=='17':
   record('4432710','TreVeyon Henderson','RB','Out','Not activated from injured reserve for this game',PATRIOTS_GAMEDAY)
   for pid,name,pos,detail in (
     ('4240391','Tommy DeVito','QB','Officially active; New England identifies him as its starting QB'),
     ('4427095','DeMario Douglas','WR','Officially active after being listed questionable'),
     ('4613202','Kyle Williams','WR','Confirmed active; previous healthy scratch was for Week 14')):
    record(pid,name,pos,'Active',detail,PATRIOTS_GAMEDAY)
  if fixture['id']==NE_KC_FIXTURE:
   inactive={
    '17':(('4431452','Drake Maye','QB'),('4688779','Channing Canada','CB'),('4431526','Dametrious Crownover','OT')),
    '12':(('3055899','Harrison Butker','PK'),('4591008','Omarr Norman-Lott','DT'),('4602984','Diego Pounds','OT'),
          ('4043041','Jaylon Moore','OT'),('4431561','Bryson Eason','DT')),
   }
   for pid,name,pos in inactive.get(tid,()):
    record(pid,name,pos,'Inactive','Official game-day inactive',NE_KC_INACTIVES)
  if fixture['id']==MIA_GB_FIXTURE and tid=='15':
   prior=by_player.get((tid,'4242512'),{})
   if not unavailable(prior.get('status')):
    record('4242512','Malik Willis','QB','Active',MIA_QB_NOTE,MIA_ACTIVATION)
  if fixture['id']==NYG_DAL_FIXTURE and tid=='19':
   prior=by_player.get((tid,NYG_DAL_QB),{})
   if not unavailable(prior.get('status')):
    record(NYG_DAL_QB,'Jameis Winston','QB',prior.get('status') or 'Not listed',NYG_DAL_NOTE,NYG_DAL_SOURCE)
  if fixture['id']==NYJ_MIN_FIXTURE and tid=='20':
   for pid,name,status in (('15864','Geno Smith','Questionable'),('4685413','Cade Klubnik','Not listed')):
    prior=by_player.get((tid,pid),{})
    if not unavailable(prior.get('status')):
     record(pid,name,'QB',status if pid=='15864' else prior.get('status') or status,NYJ_MIN_NOTE,NYJ_MIN_SOURCE)
  if fixture['id']==NE_DEN_FIXTURE and tid=='17':
   prior=by_player.get((tid,'4240391'),{})
   if not unavailable(prior.get('status')):
    record('4240391','Tommy DeVito','QB',prior.get('status') or 'Not listed',NE_DEN_NOTE,NE_DEN_SOURCE)
  starter=NFL_KNOWN_STARTERS.get((fixture['id'],tid))
  if starter:
   pid,name,source=starter
   if not unavailable(by_player.get((tid,pid),{}).get('status')):
    fixture.setdefault('confirmed_qb',{})[tid]={'player_id':pid,'player':name,'source_url':source}
  # Gameday inactives are fixture-specific, not a designation for the next game.
  if fixture['id']=='NFL:401873117' and tid=='8':
   record('4429795','Jahmyr Gibbs','RB','Inactive','Ankle; official gameday inactive',
          'https://www.detroitlions.com/news/inactives-lions-vs-titans-moore-gibbs-wagner')
  if fixture['id']=='NFL:401873111' and tid=='3':
   record('4259545',"D'Andre Swift",'RB','Inactive','Knee; official gameday inactive',
          'https://www.windycitygridiron.com/chicago-bears-game-information/129563/bears-dolphins-inactives-dandre-swift-is-out-kyler-gordon-is-in')
  if fixture['id']=='NFL:401873083' and tid=='23':
   record('8439','Aaron Rodgers','QB','Released','Steelers released Rodgers November 25',
          'https://www.steelers.com/news/steelers-release-rodgers')
   fixture.setdefault('confirmed_qb',{})[tid]={'player_id':'3116407','player':'Mason Rudolph',
     'source_url':'https://www.steelers.com/news/statement-from-steelers-spokesman-x8902'}
   record('3116407','Mason Rudolph','QB','Active','Confirmed starting quarterback for this game',
          fixture['confirmed_qb'][tid]['source_url'])
 return list(by_player.values())

def injury_impact(events, fixture, boxes, statuses):
 """Evaluate reported absences and show when box scores cannot price an impact."""
 if fixture['sport'] not in football_weather.SPORTS:return {}
 result={}
 league_points=DEFAULTS[fixture['sport']][0]
 for side in ('home','away'):
  team=fixture[side];games=[]
  for game in team_past(events,fixture,team['id'])[-12:]:
   actual=game['home'] if game['home']['id']==team['id'] else game['away']
   offense=[r for r in boxes.get(game['id'],[]) if r['team_id']==team['id']]
   if actual.get('score') is not None and any(r['stats'].get('Pass attempts',0) for r in offense):
    games.append((actual['score'],{r['player_id']:r['stats'] for r in offense}))
  confirmed=fixture.get('confirmed_qb',{}).get(team['id'])
  effects=[]
  for row in statuses:
   if row['team_id']!=team['id'] or not unavailable(row['status']):continue
   pid=row['player_id']
   present=[(score,players[pid]) for score,players in games if pid in players and
            any(players[pid].get(key,0) for key in ('Targets','Carries','Pass attempts','Receiving yards'))]
   absent=[score for score,players in games if pid not in players]
   workload=mean([max(s.get('Targets') or 0,s.get('Receptions') or 0)+(s.get('Carries') or 0)+(s.get('Pass attempts') or 0) for _,s in present])
   is_primary=any((players.get(pid,{}).get('Pass attempts') or 0)>=12 for _,players in games[-3:])
   effect={'player':row['player'],'status':row['status'],'position':row.get('position'),
      'workload':workload,'with_games':len(present),'without_games':len(absent),
      'with_points':mean([score for score,_ in present],None),'without_points':mean(absent,None),
      'points':None,'uncertainty':0,'method':'Insufficient offensive usage or participation data'}
   if len(present)>=3 and len(absent)>=3 and workload>=3:
    shrink=min(len(present),len(absent))/(min(len(present),len(absent))+8)
    effect['points']=clip((effect['without_points']-effect['with_points'])*len(present)/len(games)*shrink/2,-3,0)
    effect['method']='Shrunk descriptive scoring split'
   elif is_primary and games:
    # A QB change weakens reliance on scoring history with the prior passer.
    # Shrink toward the league scoring prior and widen uncertainty without inventing a replacement rating.
    historical=mean([score for score,_ in games])
    effect.update(points=clip(.15*(league_points-historical),-2,2),uncertainty=.12,
      method='Prior starting QB unavailable; team scoring regressed toward league baseline')
   effects.append(effect)
  scoring=[x for x in effects if x['points'] is not None]
  qb=next((x for x in sorted(scoring,key=lambda x:-x['workload']) if x['position']=='QB' or x['uncertainty']),None)
  others=[x for x in scoring if x is not qb]
  # Downweight overlapping splits, retaining smaller effects across distinct unavailable players.
  deltas=sorted((x['points'] for x in others))
  points=(qb['points'] if qb else 0)+(deltas[0]+.35*sum(deltas[1:]) if deltas else 0)
  lead=qb or min(scoring,key=lambda x:x['points'],default={})
  result[side]={**lead,'points':clip(points,-4,3),'players':effects,'quantified':len(scoring),
     'uncertainty':max((r['uncertainty'] for r in effects),default=0),'confirmed_qb':confirmed}
 return result

def team_factors(events,e,side):
 t=e[side];o=e['away' if side=='home' else 'home'];past=team_past(events,e,t['id']);opp=team_past(events,e,o['id']);base,sd=DEFAULTS[e['sport']]
 def scores(gs,tid):
  own=[];allowed=[]
  for g in gs:
   h=g['home']['id']==tid;a,b=(g['home'],g['away']) if h else (g['away'],g['home'])
   if a.get('score') is not None and b.get('score') is not None:own.append(a['score']);allowed.append(b['score'])
  return own,allowed
 own,allowed=scores(past,t['id']);oppown,oppallow=scores(opp,o['id']);mu=(mean(own,base)+mean(oppallow,base))/2
 blend=mu
 rest=max(0,(iso(e['start'])-iso(past[-1]['start'])).total_seconds()/86400-1) if past else None
 if e['sport'] in ('NBA','WNBA','NCAAB') and rest is not None and rest<.5:mu*=.98
 rest_adjusted=mu
 venue_adjustment=0. if e.get('neutral_site') is True else {'NBA':1.5,'NFL':1.,'NCAAF':1.5}.get(e['sport'],.25)*(1 if side=='home' else -1)
 availability=e.get('availability_impact',{}).get(side,{})
 mu+=venue_adjustment+availability.get('points',0)
 weather_points=mu*(e.get('weather',{}).get('scoring',1)-1);mu+=weather_points
 return mu,{'team_name':t['name'],'team_id':t['id'],'opponent_name':o['name'],'scoring_average':mean(own,base),'opponent_allowed_average':mean(oppallow,base),'scoring_games':len(own),'opponent_defense_games':len(oppallow),'fallback_scoring':not own,'fallback_defense':not oppallow,'fallback_value':base,'blend':blend,'rest_adjustment':rest_adjusted-blend,'venue_adjustment':venue_adjustment,'neutral_site':e.get('neutral_site') is True,'availability_impact':availability,'weather_adjustment':weather_points,'projected_score':mu,'source_games':[{'event_id':g['id'],'date':g['start'],'event':g['event'],'home_score':g['home'].get('score'),'away_score':g['away'].get('score'),'home_id':g['home']['id'],'away_id':g['away']['id'],'home_name':g['home']['name'],'away_name':g['away']['name'],'home_periods':g['home'].get('periods',[]),'away_periods':g['away'].get('periods',[]),'source_url':g.get('source_url')} for g in {x['id']:x for x in past+opp}.values()],'games':len(own),'points_for':round(mean(own,base),1),'points_allowed':round(mean(allowed,base),1),'opponent_allowed':round(mean(oppallow,base),1),'rest_days':round(rest,1) if rest is not None else None,'back_to_back':rest is not None and rest<.5,'last5':own[-5:],'sd':max(sd,st.pstdev(own) if len(own)>2 else sd)*(1+availability.get('uncertainty',0))}

def first_touchdown(summary, records):
 """Return the game's first TD, preserving unresolved scorers as unknown."""
 def clock(play):
  value=play.get('clock',{}).get('displayValue','')
  try:
   minutes,seconds=value.split(':')
   return int(minutes)*60+float(seconds)
  except ValueError:
   return None
 scores=summary.get('scoringPlays') or []
 touchdowns=[play for play in scores if (
  str(play.get('scoringType',{}).get('abbreviation','')).upper()=='TD'
  or 'touchdown' in str(play.get('type',{}).get('text','')).lower()
  or play.get('points')==6
 ) and not re.search(r'two.point|2.point',play.get('type',{}).get('text',''),re.I)]
 if not touchdowns:
  return {'no_td':True} if scores else None
 if any(not play.get('period',{}).get('number') or clock(play) is None for play in touchdowns):
  return None
 first=min(touchdowns,key=lambda play:(play['period']['number'],-clock(play)))
 description=first.get('text') or first.get('shortText') or ''
 team_id=str((first.get('team') or {}).get('id',''))
 def normalize(value):
  return re.sub(r'[^a-z0-9 ]','',value.lower().replace('.', ' '))
 normalized=normalize(description)
 matches=set()
 for row in records:
  if team_id and row['team_id']!=team_id:continue
  name=normalize(row['player']).split()
  if not name or not row['player_id']:continue
  names={' '.join(name),' '.join([name[0][0],*name[1:]])}
  if any(normalized.startswith(candidate+' ') for candidate in names):
   matches.add(row['player_id'])
 return {'player_id':next(iter(matches)) if len(matches)==1 else None,
  'period':first['period']['number'],'clock':first['clock']['displayValue'],'description':description}

def rushing_complete(records):
 rushers=[r['stats'] for r in records if 'Rushing yards' in r['stats'] or 'Carries' in r['stats']]
 return bool(rushers) and all(s.get('Carries') is not None for s in rushers)

def touchdown_pool(events, fixture, boxes, injuries, first_scores=None):
 """Rank NFL scorers using offensive TD opportunity from completed box scores."""
 ranked=[]
 first_scores=first_scores or {}
 league_prior=2.5 if fixture['sport']=='NFL' else 3.1
 team_rates=[]
 statuses={r['player_id']:r['status'] for r in injuries if r['event_id']==fixture['id']}
 for side,other in (('home','away'),('away','home')):
  team,opponent=fixture[side],fixture[other]
  def recent_offenses(team_id, allowed=False):
   samples=[]
   for game in reversed(team_past(events,fixture,team_id)):
    if iso(game['start'])>=NOW or not boxes.get(game['id']):continue
    other_id=game['away']['id'] if game['home']['id']==team_id else game['home']['id']
    offense=other_id if allowed else team_id
    records=[r for r in boxes[game['id']] if r['team_id']==offense]
    if any((r['stats'].get('Pass attempts') or 0)>0 for r in records):samples.append(records)
    if len(samples)==6:break
   return samples
  own=recent_offenses(team['id'])
  # Do not substitute an older sample or rank only one offense when recent carries are missing.
  if any(not rushing_complete(records) for records in own):return []
  allowed=recent_offenses(opponent['id'],True)
  def td_count(records):
   return sum(r['stats'].get('Touchdowns',0) for r in records)
  own_rate=mean([td_count(rs) for rs in own],league_prior)
  allowed_rate=mean([td_count(rs) for rs in allowed],league_prior)
  scoring=(len(own)*own_rate+len(allowed)*allowed_rate+4*league_prior)/(len(own)+len(allowed)+4)
  scoring=max(.1,scoring+fixture.get('availability_impact',{}).get(side,{}).get('points',0)/7)
  scoring*=fixture.get('weather',{}).get('scoring',1)
  team_rates.append(scoring)
  if len(own)<3:continue
  history_games=[(g,first_scores[g['id']]) for g in reversed(team_past(events,fixture,team['id'])[-12:])
   if first_scores.get(g['id']) and (first_scores[g['id']].get('player_id') or first_scores[g['id']].get('no_td'))]
  usage=defaultdict(lambda:{'tds':0,'touches':0,'games':0})
  for i,records in enumerate(own):
   for row in records:
    pid=row['player_id']
    if not pid:continue
    stats=row['stats']
    x=usage[pid];x.setdefault('name',row['player']);x.setdefault('last_seen',i)
    x['tds']+=td_count([row])
    x['touches']+=(stats.get('Carries') or 0)+(stats.get('Receptions') or 0)
    x['games']+=1
  total_td=sum(x['tds'] for x in usage.values())
  total_touches=sum(x['touches'] for x in usage.values())
  if not total_touches:continue
  for pid,x in usage.items():
   status=statuses.get(pid,'Not listed')
   if football_projection_blocked(status) or cfp_workload_unconfirmed(fixture,team['id'],pid) or (fixture['id']==MYRTLE_FIXTURE and pid=='5300543') or x['last_seen']>1 or x['games']<2 or not x['touches']:continue
   share=(x['tds']+8*x['touches']/total_touches)/(total_td+8)
   if status.strip().lower() in {'questionable','game time decision'}:share*=.85
   rate=scoring*share
   probability=-math.expm1(-rate)
   history=[{**score,'date':g['start'],'matchup':g['event'],'url':g.get('source_url')}
    for g,score in history_games if score.get('player_id')==pid]
   ranked.append({'player':x['name'],'team':team['name'],'player_id':pid,'probability':probability,
    'fair_odds':fair(clip(probability)),'tds':x['tds'],'touches':x['touches'],'games':len(own),
    'opponent_td_allowed':round(allowed_rate,2) if allowed else None,'defense_games':len(allowed),
    'team_td_projection':round(scoring,2),'injury_status':status,
    'rate':rate,'first_td_history':history,'first_td_games':len(history_games)})
 total_rate=sum(team_rates)+.25  # Reserve chances for defense and special teams.
 for row in ranked:
  base=row.pop('rate')/total_rate*(-math.expm1(-total_rate))
  historical_blend=(20*base+len(row['first_td_history']))/(20+row['first_td_games'])
  row['first_td_probability']=min(row['probability'],historical_blend)
  row['first_td_fair_odds']=fair(clip(row['first_td_probability'],.0001,.9999))
 return ranked

def rank_touchdowns(pool, probability_key):
 return sorted(pool,key=lambda r:(-r[probability_key],r['player_id']))[:2]

def anytime_touchdowns(events, fixture, boxes, injuries, first_scores=None):
 return rank_touchdowns(touchdown_pool(events,fixture,boxes,injuries,first_scores),'probability')

def calibrate(history,key,p):
 # One immutable first forecast per event/entity/market/direction, fit past events only.
 cache_key=(id(history),len(history),key)
 if cache_key in CAL_CACHE:
  adj,n=CAL_CACHE[cache_key];return clip(p+adj),n
 groups={}
 for h in history:
  if h.get('model_version')!=model_for(key.split(':',1)[0]) or h.get('calibration_key')!=key or h.get('outcome') not in (0,1):continue
  groups.setdefault((h['event_id'],h.get('player_id'),h.get('market'),h.get('side')),h)
 rows=list(groups.values())[-500:];n=len(rows)
 adj=clip(mean([r['outcome']-r['raw_probability'] for r in rows]),-.08,.08)*n/(n+100) if n else 0
 CAL_CACHE[cache_key]=(adj,n)
 return clip(p+adj),n

def make_row(e,market,side,line,mu,sd,history,**extra):
 if market=='Moneyline':raw=1-cdf(0,mu,sd) if side=='home' else cdf(0,mu,sd)
 elif market=='Spread':raw=1-cdf(-line,mu,sd)
 else:
  # Half-point lines and count thresholds. Continuity correction for whole-number >= lines encoded as n-.5.
  raw=1-cdf(line,mu,sd) if side=='Over' else cdf(line,mu,sd)
 raw=clip(raw,.025,.975);key=e['sport']+':'+market+':'+side
 p,n=calibrate(history,key,raw);odds=extra.get('odds');priced=odds is not None and abs(odds)>=100
 identifier='|'.join(str(x) for x in (model_for(e['sport']),e['id'],extra.get('player_id','team'),market,extra.get('selection',''),side,line))
 row={'id':identifier,'event_id':e['id'],'sport':e['sport'],'event':e['event'],'start':e['start'],'day':e['day'],'market':market,'side':side,'line':line,'projection':round(mu,2),'sd':round(sd,2),'raw_probability':round(raw,5),'probability':round(p,5),'fair_odds':fair(p),'calibration_key':key,'calibration_games':n,'model_version':model_for(e['sport']),'source_url':e['source_url'],'odds':None,'bookmaker':None,'price_kind':'Suggested line','observed_at':NOW.isoformat(),'sample':0,'flags':[],**extra}
 row['break_even']=round(implied(odds),5) if priced else None;row['edge_pp']=round((p-implied(odds))*100,2) if priced else None;row['expected_roi_pct']=round((p*dec(odds)-1)*100,2) if priced else None
 row['qualified']=bool(priced and n>=100 and row['sample']>=10 and row['edge_pp']>=3 and not row['flags'])
 row['gradeable']=True
 return row

def ucl_regulation(e):
 if not e.get('final'):return None
 scores=[e[s].get('score') for s in ('home','away')]
 if e.get('status') in ('Full Time','Final') and all(v is not None for v in scores):
  return tuple(scores)
 if e.get('status') not in ('After Extra Time','After Penalties','Penalty Shootout','Final After Extra Time'):return None
 periods=[e[s].get('periods',[])[:2] for s in ('home','away')]
 if all(len(values)==2 and all(v is not None for v in values) for values in periods):
  return tuple(sum(values) for values in periods)
 return None

def ucl_rows(events,e,history,reviewed=None):
 if e.get('state')!='pre' or iso(e['start'])<=NOW:return []
 refs=[[],[]]
 for idx,side in enumerate(('home','away')):
  tid=e[side]['id']
  for g in team_past(events,e,tid)[-8:]:
   score=ucl_regulation(g)
   if score is not None:refs[idx].append(score if g['home']['id']==tid else score[::-1])
 sample=min(map(len,refs))
 def rate(own,opp,prior):
  return (sum(s[0] for s in own)+sum(s[1] for s in opp)+8*prior)/(len(own)+len(opp)+8)
 home,away=rate(*refs,1.55),rate(*refs[::-1],1.25)
 offer=soccer_prices(e.get('odds'))
 def weights(mu):
  return [math.exp(-mu)*mu**n/math.factorial(n) for n in range(20)]
 grid=[(a,b,x*y) for a,x in enumerate(weights(home)) for b,y in enumerate(weights(away))]
 def row(market,side,line,price,book,means,win,push,reason,source,manual=False):
  mu=sum(means) if market=='Total' else means[0]-means[1] if side=='home' else means[1]-means[0]
  resolved=clip(win/(1-push),.001,.999)
  row=make_row(e,market,side,line,mu,math.sqrt(sum(means)),history,
   selection=e['event'] if market=='Total' else e[side]['name'],sample=sample,
   odds=price,bookmaker=book,price_kind='Observed snapshot',odds_updated=NOW.isoformat(),
   source_url=source,reasoning=reason,flags=['Unvalidated UCL model'],ucl_reviewed=manual)
  if manual:row['odds_updated']=reviewed['checked_at']
  row.update(raw_probability=round(win,5),probability=round(win,5),push_probability=round(push,5),
   fair_odds=fair(resolved),calibration_games=0,qualified=False,
   edge_pp=round((resolved-implied(price))*100,2),expected_roi_pct=round((win*dec(price)+push-1)*100,2))
  return row
 rows=[]
 if reviewed:
  rows.append(row(reviewed['market'],reviewed['side'],reviewed['line'],reviewed['odds'],'DraftKings',
   reviewed['means'],reviewed['win'],reviewed['push'],reviewed['analysis'],reviewed['source_url'],True))
 if sample<4 or not offer:return rows
 reasoning=f'Independent Poisson goal model: {home:.2f} home and {away:.2f} away expected goals from recent Champions League scoring and conceding ({len(refs[0])}/{len(refs[1])} matches, shrunk toward home/away priors). Regulation only. No lineup or cross-league strength adjustment.'
 markets={'Moneyline':'Moneyline','Goals total':'Total','Goal handicap':'Spread'}
 for quote in offer['lines']:
  market,line,side,price=markets[quote['market']],quote['line'],quote['side'],quote['odds']
  if side=='draw' or (line is not None and (line*2)%1):continue
  if reviewed and market==reviewed['market'] and line==reviewed['line'] and side.lower()==reviewed['side'].lower():continue
  def margin(a,b):
   if market=='Total':return (a+b-line)*(1 if side=='over' else -1)
   return (a-b)*(1 if side=='home' else -1)+(line or 0)
  win=sum(p for a,b,p in grid if margin(a,b)>0)
  push=sum(p for a,b,p in grid if margin(a,b)==0) if market!='Moneyline' else 0
  rows.append(row(market,side.title() if market=='Total' else side,line,price,offer['book'],
   (home,away),win,push,reasoning,e['source_url']))
 return rows

def extract_prices(e):
 books=e.get('odds') or []
 if not books:return {}
 o=sorted(books,key=lambda x:x.get('provider',{}).get('name')!='DraftKings')[0];book=o.get('provider',{}).get('name','ESPN-listed book');result={}
 def add(m,side,line,price):
  v=num(price)
  if v is not None and abs(v)>=100:result[(m,side)]={'line':line,'odds':int(v),'bookmaker':book,'price_kind':'Observed snapshot','odds_updated':NOW.isoformat()}
 for side in ('home','away'):
  a=o.get('moneyline',{}).get(side,{}).get('close',{});legacy=o.get(side+'TeamOdds',{})
  add('Moneyline',side,None,a.get('odds',legacy.get('moneyLine')))
  a=o.get('pointSpread',{}).get(side,{}).get('close',{})
  l=num(a.get('line'))
  if l is None:
   l=num(o.get('spread'))
   if side=='away' and l is not None:l=-l
  add('Spread',side,l,a.get('odds',legacy.get('spreadOdds')))
 for side in ('over','under'):
  a=o.get('total',{}).get(side,{}).get('close',{});line=num(str(a.get('line','')).lstrip('ou')) or num(o.get('overUnder'));add('Total',side,line,a.get('odds',o.get(side+'Odds')))
 return result

def team_rows(events,e,history):
 h,hf=team_factors(events,e,'home');a,af=team_factors(events,e,'away');m=h-a;sd=math.sqrt(hf['sd']**2+af['sd']**2);sample=min(hf['games'],af['games']);prices=extract_prices(e);rows=[]
 for side in ('home','away'):
  t=e[side];mu=m if side=='home' else -m;ctx=hf if side=='home' else af
  common={'team_id':t['id'],'selection':t['name'],'sample':sample,'context':ctx,'reasoning':f"Scoring form + opponent points allowed; {sample} paired team games available. Rest adjustment for basketball. No position-specific defensive model.",'flags':['Small sample'] if sample<10 else []}
  if e['sport'] not in SOCCER_SPORTS:
   q=prices.get(('Moneyline',side),{});rows.append(make_row(e,'Moneyline',side,None,m,sd,history,**common,**{k:v for k,v in q.items() if k!='line'}))
  q=prices.get(('Spread',side));line=q['line'] if q and q['line'] is not None else round(-mu*2)/2+.5
  rows.append(make_row(e,'Spread',side,line,mu,sd,history,**common,**({k:v for k,v in q.items() if k!='line'} if q else {})))
  rows.append(make_row(e,'Team total','Over',max(.5,math.floor((h if side=='home' else a))-.5),h if side=='home' else a,ctx['sd'],history,**common))
 for side in ('Over','Under'):
  q=prices.get(('Total',side.lower()));line=q['line'] if q and q['line'] is not None else math.floor(h+a)+.5
  rows.append(make_row(e,'Total',side,line,h+a,sd,history,selection=e['event'],sample=sample,context={'home':hf,'away':af},flags=['Small sample'] if sample<10 else [],**({k:v for k,v in q.items() if k!='line'} if q else {})))
 # Period markets from real period scores; never divide full-game forecasts by 2/4 and call them measured.
 for period,count in [('1st half total',2),('1st quarter total',1)]:
  if e['sport'] not in ('NBA','NFL','NCAAF','WNBA'):continue
  values=[]
  for g in {x['id']:x for x in team_past(events,e,e['home']['id'])+team_past(events,e,e['away']['id'])}.values():
   if len(g['home'].get('periods',[]))>=count and len(g['away'].get('periods',[]))>=count:
    v=g['home']['periods'][:count]+g['away']['periods'][:count]
    if all(x is not None for x in v):values.append(sum(v))
  if len(values)>=5:
   mu=mean(values)*e.get('weather',{}).get('scoring',1);sig=max(st.pstdev(values),3)
   for side in ('Over','Under'):rows.append(make_row(e,period,side,math.floor(mu)+.5,mu,sig,history,selection=e['event'],sample=len(values),projection_evidence={'kind':'period','samples':values,'mean':mu,'sd':sig,'weather_adjustment':mu-mean(values)},flags=['Unvalidated period model']))
 for r in rows:
  if 'projection_evidence' not in r:r['projection_evidence']={'kind':'team','home':hf,'away':af,'total':h+a,'home_margin':h-a,'formula':'Each team = (scoring average + opposing points allowed average) / 2 + rest adjustment + venue adjustment + eligible injury adjustment, then kickoff weather scoring adjustment where available','limitations':['Fixed venue and rest coefficients are legacy assumptions, not fitted effects.','All reported absences are reviewed. Where recent offensive scoring splits are usable, overlapping estimates are downweighted. Starting quarterback changes with thin evidence can move the forecast toward baseline and widen uncertainty. Defensive and offensive-line absence effects require participation data.','The model is not prospectively validated.']}
 return rows

BASKET={'Points':(5,1),'Rebounds':(2,1),'Assists':(2,1),'PRA':(5,1),'Points + rebounds':(5,1),'Points + assists':(5,1),'Rebounds + assists':(2,1),'Threes':(1,1),'Steals':(1,1),'Blocks':(1,1)}
OTHER={'Passing yards':25,'Rushing yards':10,'Receiving yards':10,'Receptions':1,'Completions':2,'Touchdowns':1,'Shots on goal':1,'Saves':2,'Goals':1,'Hits':1,'Runs':1,'RBIs':1,'Home runs':1,'Strikeouts':1,'Shots':1,'Shots on target':1}
def expanded(stats):
 s=dict(stats)
 for k,parts in {'PRA':['Points','Rebounds','Assists'],'Points + rebounds':['Points','Rebounds'],'Points + assists':['Points','Assists'],'Rebounds + assists':['Rebounds','Assists']}.items():
  if all(p in s for p in parts):s[k]=sum(s[p] for p in parts)
 return s

def player_rows(events,e,box,injuries,history):
 records=defaultdict(list)
 for b in box.values():
  for r in b:
   if r['sport']==e['sport'] and iso(r['start'])<NOW and iso(r['start'])<iso(e['start']):records[r['player_id']].append(r)
 rows=[];tidset={e['home']['id'],e['away']['id']};inj={r['player_id']:r for r in injuries if r['event_id']==e['id']}
 for pid,games in records.items():
  games.sort(key=lambda x:x['start']);latest=games[-1]
  if latest['team_id'] not in tidset or (NOW-iso(latest['start'])).days>45:continue
  # Most recent team is the best public-boxscore evidence, current roster gate supplied when available.
  if not player_roster_eligible(e,latest['team_id'],pid):continue
  if cfp_workload_unconfirmed(e,latest['team_id'],pid):continue
  status=inj.get(pid,{}).get('status','Not listed')
  if football_projection_blocked(status):continue
  recent=games[-25:];sid='home' if latest['team_id']==e['home']['id'] else 'away';mu_team,ctx=team_factors(events,e,sid)
  mins=[x['stats']['Minutes'] for x in recent if (x['stats'].get('Minutes') or 0)>0];expected_minutes=.65*mean(mins[-5:])+.35*mean(mins) if mins else None
  if e['sport'] in ('NBA','WNBA','NCAAB') and (expected_minutes is None or expected_minutes<14):continue
  marketset=BASKET if e['sport'] in ('NBA','WNBA','NCAAB') else OTHER
  for market in marketset:
   if e['sport'] in SOCCER_SPORTS and market=='Shots on target':continue
   pairs=[(x,expanded(x['stats']).get(market)) for x in recent];pairs=[(x,v) for x,v in pairs if v is not None]
   if len(pairs)<5:continue
   log_key=e['id']+':'+pid+':'+market
   log_games=[]
   for x in games[-25:]:
    value=expanded(x['stats']).get(market)
    if value is None:continue
    past=events.get(x['event_id'],{});home=past.get('home',{});away=past.get('away',{})
    venue='home' if home.get('id')==x['team_id'] else 'away'
    opponent=away if venue=='home' else home
    log_games.append({'event_id':x['event_id'],'date':x['start'],'value':value,'opponent':opponent.get('abbr') or opponent.get('name','Unknown'),'opponent_id':opponent.get('id'),'venue':venue})
   PLAYER_LOGS[log_key]={'games':log_games,'next_opponent_id':e['away' if sid=='home' else 'home']['id']}
   vals=[v for _,v in pairs];baseline=mean(vals);last5=mean(vals[-5:]);projection=.65*last5+.35*baseline
   rate=None
   if expected_minutes and all((x['stats'].get('Minutes') or 0)>0 for x,_ in pairs):
    rate=sum(v for x,v in pairs)/sum(x['stats']['Minutes'] for x,_ in pairs);projection=.6*(rate*expected_minutes)+.4*projection
   # Team points allowed is a limited proxy, do not use it for rebounds or assists.
   defense=1
   if market=='Points':
    defense=clip(ctx['opponent_allowed']/DEFAULTS[e['sport']][0],.92,1.08);projection*=defense
   if ctx['back_to_back']:projection*=.98
   sig=max(st.pstdev(vals)*math.sqrt(1+1/len(vals)),math.sqrt(max(projection,1))*.7,1)
   # Inflate uncertainty when role/minutes changed or an injury report is unresolved.
   flag=[]
   if len(vals)<10:flag.append('Small sample')
   if status.lower() not in ('not listed','active','available','probable'):flag.append(status)
   if expected_minutes and abs(mean(mins[-3:])-mean(mins))>4:flag.append('Minutes volatility');sig*=1.15
   if flag and status.lower() not in ('not listed','active','available','probable'):sig*=1.2
   match=matchup.evaluate(games,records,events,e,e['sport'],market,latest['team_id'])
   weather=e.get('weather',{})
   position=next((g['position'] for g in reversed(games) if g['team_id']==latest['team_id'] and g.get('position')),None) if weather else None
   if e['sport'] in football_weather.SPORTS and market in matchup.FOOTBALL_ROLES:
    match=matchup.football_matchup(games,records,events,e,market,latest['team_id'],position,match)
   weather_volume,weather_rate=football_weather.market_factors(market,weather,position or '')
   engine=actuarial.fit(games,records,e['sport'],market,pid,log_key,adjustment=match['multiplier'],weather_volume=weather_volume,weather_rate=weather_rate)
   if engine:
    engine['evidence']['matchup_framework']=match
    if weather:engine['evidence']['kickoff_weather']={'status':weather['status'],'volume':weather_volume,'rate':weather_rate}
   elif weather:
    projection*=weather_volume*weather_rate
   if engine:
    projection=engine['projection'];sig=engine['sd'];rate=engine['evidence']['shrunk_rate'] if engine['evidence']['opportunity_unit']=='Minutes' else None;expected_minutes=engine['evidence']['expected_opportunity'] if engine['evidence']['opportunity_unit']=='Minutes' else None;PLAYER_LOGS[log_key]['model']=engine['evidence']
    defense=1 # Legacy ad-hoc defensive bonuses are not applied to this unvalidated engine.
   step=BASKET[market][1] if market in BASKET else OTHER[market]
   center=max(1,round(projection/step)*step)
   base_line=max(.5,center-.5)
   lines={max(.5,base_line-i*step) for i in range(4)}
   for line in sorted(lines):
    for side in (('Over','Under') if line==base_line else ('Over',)):
     hits=[int(v>line) if side=='Over' else int(v<line) for v in vals];streak=0
     for hit in reversed(hits):
      if not hit:break
      streak+=1
     r=make_row(e,market,side,line,projection,sig,history,player_id=pid,player=latest['player'],selection=latest['player'],team_id=latest['team_id'],sample=len(vals),base_line=base_line,line_step=step,base_line_source='Model projection; sportsbook line unavailable',log_key=log_key,flags=list(flag),source_url=latest['source_url'],injury_status=status,baseline=round(baseline,2),last5=round(last5,2),trend_pct=round((last5/baseline-1)*100,1) if baseline else 0,hit_rate=round(mean(hits),4),last5_hits=sum(hits[-5:]),last10_hits=sum(hits[-10:]),streak=streak,recent_values=vals[-10:],projected_minutes=round(expected_minutes,1) if expected_minutes else None,per_minute=round(rate,3) if rate is not None else None,context={**ctx,'venue':sid,'defense_multiplier':round(defense,3),'teammate_absences':[z['player'] for z in injuries if z['event_id']==e['id'] and z['team_id']==latest['team_id'] and unavailable(z['status'])]},reasoning='Recent 5 + available season-window form, minutes × per-minute production where available, basketball rest adjustment. Points use opponent team points allowed. Teammate absences flagged; usage redistribution and position-specific defense are not yet modeled.')
     if engine:
      estimates=actuarial.price(engine['evidence'],line,side,r.get('odds'));r.update(estimates);r['raw_probability']=r['probability'];r['calibration_games']=0
      r['engine_version']=actuarial.VERSION;r['model_status']='Research / unvalidated';r['qualified']=False
      r['reasoning']=f"{engine['evidence']['expected_opportunity']} expected {engine['evidence']['opportunity_unit']} × {engine['evidence']['shrunk_rate']} production per opportunity. Scenario-mixture mean {projection:.2f}. Opponent rate adjustment: {match['status']} (multiplier {match['multiplier']:.3f}). Current lineup changes remain unmodeled."
      if weather:
       r['reasoning']+=f" Kickoff weather: {weather['status']}. Workload ×{weather_volume:.3f}; production rate ×{weather_rate:.3f}."
      if 'football_defense' in match:
       rate_label=f" {match['opportunity_unit']}"
       if match['opponent_rate'] is not None and match['league_rate'] is not None:
        group=f" for listed {match['position']}s" if match['position'] else " across available positions"
        r['reasoning']+=f" Defense allowed {match['opponent_rate']:.2f} per{rate_label}{group} over {match['opponent_games']} games, versus a {match['league_rate']:.2f} league baseline. Slot alignment and defensive play calls are unavailable."
      r['selection_status']='Unpriced research' if r.get('odds') is None else 'Positive estimated value' if r['expected_roi_pct']>0 else 'Pass at this price'
     role_note=backfield_role_note(e,latest['team_id'],pid)
     if role_note:
      r['flags']=[*r['flags'],'Current carry split not modeled']
      r['qualified']=False
      r['reasoning']+=' '+role_note
     rows.append(r)
 return rows

def actual_value(r,e,box):
 market=r.get('market');side=r.get('side')
 if e.get('sport')==UCL:
  scores=ucl_regulation(e)
  if scores is None:return None
  home,away=scores
  return home+away if market=='Total' else away-home if market=='Spread' and side=='away' else home-away
 if r.get('player_id'):
  found=next((x for x in box.get(e['id'],[]) if x['player_id']==r['player_id']),None)
  return expanded(found['stats']).get(market) if found else None
 if market==SOCCER_HALF:return sum(e['soccer_halftime'].values()) if e.get('soccer_halftime') else None
 if market=='Total':return e['home']['score']+e['away']['score']
 if market=='Team total':return e['home' if r.get('team_id')==e['home']['id'] else 'away']['score']
 if market=='Spread':return e[side]['score']-e['away' if side=='home' else 'home']['score']
 if market=='Moneyline':return e['home']['score']-e['away']['score']
 return None

def settle(r,e,box):
 if not e.get('final'):return None
 # The old soccer model did not identify the quoted market. Leave original grades
 # untouched and hold any unsettled rows until the exact market and score are verified.
 if e.get('sport') in SOCCER_SPORTS and r.get('market','Moneyline')=='Moneyline' and not r.get('player_id'):return None
 market=r.get('market','Moneyline');line=r.get('line');side=r.get('side');actual=None
 if e.get('sport')==UCL:
  scores=ucl_regulation(e)
  if scores is None:return None
  home,away=scores
  if market=='Moneyline':return int(home>away if side=='home' else away>home)
  if line is None:return None
  margin=(home+away-line)*(1 if side=='Over' else -1) if market=='Total' else (home-away)*(1 if side=='home' else -1)+line
  return 'push' if margin==0 else int(margin>0)
 if r.get('player_id'):
  found=next((x for x in box.get(e['id'],[]) if x['player_id']==r['player_id']),None)
  # Missing player may be DNP or incomplete data: don't infer a loss or void.
  if not found:return None
  actual=expanded(found['stats']).get(market)
 elif market=='Moneyline':
  if e['home']['score']==e['away']['score']:return 'push'
  if side not in ('home','away'):side='home' if r.get('selection')==e['home']['name'] else 'away'
  return int(e[side]['score']>e['away' if side=='home' else 'home']['score'])
 elif market=='Spread':actual=e[side]['score']-e['away' if side=='home' else 'home']['score']+line;line=0;side='Over'
 elif market==SOCCER_HALF:actual=actual_value(r,e,box)
 elif market=='Total':actual=e['home']['score']+e['away']['score']
 elif market=='Team total':actual=next((e[s]['score'] for s in ('home','away') if e[s]['id']==r.get('team_id')),None)
 elif market in ('1st half total','1st quarter total'):
  n=2 if market=='1st half total' else 1
  ps=e['home'].get('periods',[])[:n]+e['away'].get('periods',[])[:n]
  if len(ps)==2*n and all(v is not None for v in ps):actual=sum(ps)
 if actual is None or line is None:return None
 if actual==line:return 'push'
 return int(actual>line) if side=='Over' else int(actual<line)

CURRENT_QUOTED_AI={'NBA','NCAAB','NHL','EPL'}

def uses_current_ai(fixture):
 # Active picks use current forecasts; the first-published ledger remains immutable.
 return fixture['sport'] in football_weather.SPORTS or fixture['sport'] in CURRENT_QUOTED_AI

def current_ai_choices(fixture, rows):
 eligible=[r for r in rows if not r.get('availability_uncertain')]
 if fixture['sport'] in CURRENT_QUOTED_AI:
  # A price refresh can invalidate the original choice even when model probability is unchanged.
  # Do not promote a fresh priced research row which failed the current qualification gate.
  eligible=[r for r in eligible if r.get('odds') is None or r.get('qualified')]
 return ai_record.choose(eligible)

def active_ai_selections(future,ledger,current_ai,inactive):
 selections={fixture['id']:ai_record.choose([r for r in ledger if r['event_id']==fixture['id'] and (fixture['id'],r.get('player_id')) not in inactive]) for fixture in future if not uses_current_ai(fixture)}
 # Never fall back to a frozen active-sport pick, even when no current pick qualifies.
 selections.update({e['id']:current_ai.get(e['id'],[]) for e in future if uses_current_ai(e)})
 return selections

def main():
 events=read('events.json',{});history=read('history.json',[]);ai_ledger=read('ai_picks.json',[]);cache=read('cache.json',{'box':{},'schedules':{},'rosters':{}});box=cache['box'];cache.setdefault('box_schema',{});first_scores=cache.setdefault('first_touchdowns',{})
 # Normalize legacy records; keep existing immutable forecast probabilities.
 for e in events.values():
  e.setdefault('espn_id',e['id'].split(':')[-1]);e.setdefault('state','post' if e.get('final') else 'pre');e.setdefault('source_url','https://www.espn.com');e.setdefault('odds',[])
  for side in ('home','away'):e[side].setdefault('periods',[]);e[side].setdefault('stats',{});e[side].setdefault('abbr',e[side]['name'])
 jobs=[]
 for sport in SPORTS:
  offsets=range(-1,8) if sport in ('NFL','NCAAF') else (-1,0,1,2)
  for off in offsets:jobs.append((f'{sport}:{off}',scoreboard,(sport,(TODAY+dt.timedelta(days=off)).isoformat())))
 for key,gs in parallel(jobs):
  for e in gs:events[e['id']]=e
 soccer_fixtures,soccer_failed_days=collect_soccer_fixtures(cache)
 golf_tournaments,golf_failed_tours=collect_golf_tournaments(cache)
 # Revisit pending forecasts older than yesterday once per run by date/sport.
 pending={(r['sport'],iso(r.get('start')).date().isoformat()) for r in history if r.get('outcome') is None and iso(r.get('start'))<NOW-dt.timedelta(days=1) and r['sport'] in SPORTS}
 for _,gs in parallel([(f'pending:{s}:{d}',scoreboard,(s,d)) for s,d in pending]):
  for e in gs:events[e['id']]=e
 future=sorted([e for e in events.values() if not e.get('final') and e.get('state')=='pre' and NOW<iso(e['start']) and (e['day']<=(TODAY+dt.timedelta(days=7)).isoformat() if e['sport'] in ('NFL','NCAAF') else iso(e['start'])<NOW+dt.timedelta(days=2))],key=lambda e:e['start'])
 priced_soccer_ids={g['espn_id'] for g in soccer_fixtures}
 future=[e for e in future if e['sport'] not in SOCCER_MODEL_SPORTS or e['espn_id'] in priced_soccer_ids]
 # Cache past team schedules daily; bootstrap real season-window samples.
 teams={(e['sport'],e[s]['id']) for e in future for s in ('home','away') }
 jobs=[]
 for sport,tid in teams:
  key=sport+':'+tid
  if cache['schedules'].get(key)!=TODAY.isoformat():jobs.append((key,schedule,(sport,tid)))
 for key,d in parallel(jobs):
  sport=key.split(':')[0]
  for raw in d.get('events',[]):
   e=event(raw,sport)
   window=120 if sport==UCL else 60
   if e and e['final'] and NOW-dt.timedelta(days=window)<iso(e['start'])<NOW:events[e['id']]=e
  cache['schedules'][key]=TODAY.isoformat()
 write('cache.json',cache);write('events.json',events)
 # Current rosters prevent stale traded-player membership. Daily cache; report missing roster explicitly.
 def roster(sport,tid):return fetch(f'https://site.api.espn.com/apis/site/v2/sports/{SPORTS[sport]}/teams/{tid}/roster')
 jobs=[]
 for sport,tid in teams:
  key=sport+':'+tid
  if sport in football_weather.SPORTS:
   saved=cache['rosters'].get(key,{})
   if NOW-iso(saved.get('fetched_at'))>=dt.timedelta(hours=1):jobs.append((key,roster,(sport,tid)))
  elif sport in ('NBA','WNBA','NCAAB') and cache['rosters'].get(key,{}).get('day')!=TODAY.isoformat():jobs.append((key,roster,(sport,tid)))
 for key,d in parallel(jobs):
  if key.split(':')[0] in football_weather.SPORTS:
   data=football_roster(d)
   if data['complete'] or (data['players'] and not cache['rosters'].get(key,{}).get('complete')):
    cache['rosters'][key]={**data,'fetched_at':NOW.isoformat()}
   continue
  athletes=d.get('athletes',[]);ids=[str(a['id']) for a in athletes if 'id' in a]
  if ids:cache['rosters'][key]={'day':TODAY.isoformat(),'ids':ids}
 for e in future:
  ids=sum([cache['rosters'].get(e['sport']+':'+e[s]['id'],{}).get('ids',[]) for s in ('home','away')],[])
  if ids:e['roster_ids']=ids
  if e['sport'] in football_weather.SPORTS:
   e['football_rosters']={}
   for side in ('home','away'):
    tid=e[side]['id'];saved=cache['rosters'].get(e['sport']+':'+tid,{})
    if saved.get('fetched_at') and NOW-iso(saved['fetched_at'])<dt.timedelta(hours=2):
     e['football_rosters'][tid]=saved
 # Old football reception grades used a parser that conflated catches and recoveries.
 # Preserve the original grade for audit and verify it again against a refreshed box.
 for r in history+ai_ledger:
  if r.get('market')!='Receptions' or r.get('sport') not in ('NFL','NCAAF') or not r.get('player_id'):continue
  if cache['box_schema'].get(r['event_id']) in FOOTBALL_RECEPTION_SCHEMAS or r.get('outcome') is None:continue
  r.setdefault('pre_reception_audit_grade',{k:r.get(k) for k in ('outcome','actual_value','graded_at','profit_units')})
  r.update(outcome=None,actual_value=None,graded_at=None,profit_units=None)
 # Backfill a bounded set of final boxscores; completed boxes retained, recent missing boxes retried.
 needed={};urgent_football=set()
 for e in future:
  if e['sport']==UCL or e['sport'] not in SPORTS:continue
  for side in ('home','away'):
   past=team_past(events,e,e[side]['id'])[-12:]
   imminent=e['sport'] in football_weather.SPORTS and iso(e['start'])-NOW<dt.timedelta(hours=48)
   for g in past:
    football=g['sport'] in football_weather.SPORTS
    schema=FOOTBALL_BOX_SCHEMA if football else 7 if g['sport'] in SOCCER_SPORTS else 4
    if not box.get(g['id']) or cache['box_schema'].get(g['id'])!=schema or (football and g['id'] not in first_scores):
     needed[g['id']]=g
     if imminent and g in past[-6:]:urgent_football.add(g['id'])
 for r in history+ai_ledger:
  if r.get('outcome') is None and r.get('player_id') and r['event_id'] in events and events[r['event_id']].get('final'):needed[r['event_id']]=events[r['event_id']]
 # Prioritize NBA player model on initial backfill, then other leagues. 180 max per run.
 queues=defaultdict(list)
 ordered=sorted(needed.values(),key=lambda e:-iso(e['start']).timestamp())
 target=[e for e in ordered if e['id'] in urgent_football][:120]
 prioritized={e['id'] for e in target}
 for fixture in ordered:
  if fixture['id'] not in prioritized:queues[fixture['sport']].append(fixture)
 while queues and len(target)<180:
  for sport in list(queues):
   if len(target)<180:target.append(queues[sport].pop(0))
   if not queues[sport]:del queues[sport]
 for key,d in parallel([(e['id'],summary,(e,)) for e in target]):
  rows=parse_box(d,events[key])
  if rows:
   boxed=events[key]
   if boxed['sport'] in football_weather.SPORTS:
    complete=all(rushing_complete([r for r in rows if r['team_id']==boxed[side]['id']]) for side in ('home','away'))
    if complete or cache['box_schema'].get(key) not in FOOTBALL_RECEPTION_SCHEMAS:
     box[key]=rows
     cache['box_schema'][key]=FOOTBALL_BOX_SCHEMA if complete else 6
   else:
    box[key]=rows;cache['box_schema'][key]=7 if boxed['sport'] in SOCCER_SPORTS else 4
   if events[key]['sport'] in ('NFL','NCAAF') and isinstance(d.get('scoringPlays'),list):
    first_scores[key]=first_touchdown(d,rows)
 write('cache.json',cache);write('events.json',events)
 collect_soccer_halves(events,future,history,cache)
 injuries=collect_availability(future,events)
 football_weather.collect(future,cache,fetch,parallel,NOW)
 write('cache.json',cache);write('events.json',events)
 for r in history+ai_ledger:
  if r.get('outcome') is not None:continue
  e=events.get(r['event_id'])
  if not e:continue
  if r.get('market')=='Receptions' and e['sport'] in ('NFL','NCAAF') and cache['box_schema'].get(e['id']) not in FOOTBALL_RECEPTION_SCHEMAS:continue
  result=settle(r,e,box)
  if result is not None:
   r['outcome']=result;r['actual_value']=actual_value(r,e,box);r['graded_at']=NOW.isoformat();r['profit_units']=0 if result=='push' else round(dec(r['odds'])-1 if result else -1,4) if r.get('odds') else None
 rows=[]
 reviewed_ucl=json.loads((ROOT/'ucl-reviewed-picks.json').read_text())
 # Old hockey parser could confuse shootout SOG with regulation shots; do not model those boxes.
 prediction_box={k:v for k,v in box.items() if not v or v[0]['sport']!='NHL' or cache['box_schema'].get(k)==4}
 for key,records in prediction_box.items():
  if records and records[0]['sport'] in ('NFL','NCAAF') and cache['box_schema'].get(key) not in FOOTBALL_RECEPTION_SCHEMAS:
   prediction_box[key]=[{**r,'stats':{k:v for k,v in r['stats'].items() if k!='Receptions'}} for r in records]
 statuses=defaultdict(list)
 for row in injuries:statuses[row['event_id']].append(row)
 injuries=[row for row in injuries if row['event_id'] not in {e['id'] for e in future if e['sport'] in football_weather.SPORTS}]
 for e in future:
  if e['sport'] in football_weather.SPORTS:
   statuses[e['id']]=reconcile_football_availability(events,e,prediction_box,statuses[e['id']])
   injuries.extend(statuses[e['id']])
  if e['sport']==UCL:
   rows+=ucl_rows(events,e,history,reviewed_ucl.get(e['espn_id']))
   continue
  e['availability_impact']=injury_impact(events,e,prediction_box,statuses[e['id']])
  rows.extend(cfp_team_projection(r,statuses[e['id']]) for r in team_rows(events,e,history))
  if e['sport'] in SOCCER_SPORTS:
   rows+=soccer_half_rows(events,e)
   rows+=soccer_prop_rows(events,e,prediction_box,statuses[e['id']])
  rows.extend(cfp_team_projection(r,statuses[e['id']]) for r in player_rows(events,e,prediction_box,statuses[e['id']],history))
  e.pop('football_rosters',None)
 learning=ai_record.calibration(ai_ledger,NOW.isoformat(),model_for)
 for row in rows:
  if row['market']!=SOCCER_HALF and 'soccer_prop_rate' not in row and not row.get('ucl_reviewed'):ai_record.apply(row,learning)
  if row.get('availability_uncertain'):row['qualified']=False
 ai_record.reconcile_team_pairs(rows)
 by_event=defaultdict(list)
 for row in rows:by_event[row['event_id']].append(row)
 current_ai={}
 for fixture in future:
  chosen=ai_record.choose([r for r in by_event[fixture['id']] if not r.get('availability_uncertain')])
  if uses_current_ai(fixture):current_ai[fixture['id']]=current_ai_choices(fixture,by_event[fixture['id']])
  prior=[r for r in ai_ledger if r['event_id']==fixture['id']]
  if len(prior)>=10:continue
  prior_keys={('player',r['player_id']) if r.get('player_id') else ('market',r['market'],r.get('team_id','game')) for r in prior}
  chosen=[r for r in chosen if (('player',r['player_id']) if r.get('player_id') else ('market',r['market'],r.get('team_id','game'))) not in prior_keys][:10-len(prior)]
  for rank,r in enumerate(chosen,len(prior)+1):
   snapshot={k:v for k,v in r.items() if k not in ('context','recent_values')}
   if r.get('log_key') in PLAYER_LOGS:snapshot['frozen_model']=PLAYER_LOGS[r['log_key']].get('model')
   snapshot.update({'ai_rank':rank,'ai_selected_at':NOW.isoformat(),'outcome':None,'selection_policy':'game-up-to-ten-v2','calibration_tracking':True})
   ai_ledger.append(snapshot)
 inactive={(r['event_id'],r['player_id']) for r in injuries if unavailable(r['status'])}
 ai_selections=active_ai_selections(future,ai_ledger,current_ai,inactive)
 ai_summary=ai_record.summarize(ai_ledger)
 write('ai_picks.json',ai_ledger)
 # Record one pregame forecast for each exact suggested line; never mutate it when refreshing.
 seen={r['id'] for r in history}
 for r in rows:
  if r['id'] not in seen and iso(r['start'])>NOW:
   h={k:v for k,v in r.items() if k not in ('context','reasoning','recent_values')};h['predicted_at']=NOW.isoformat();h['outcome']=None;history.append(h);seen.add(r['id'])
 settled=[r for r in history if r.get('outcome') in (0,1) and not ai_record.legacy_soccer_moneyline(r)];priced=[r for r in settled if r.get('profit_units') is not None]
 # Each event/player/market/side gets one equal-weight contribution to avoid counting many alternate lines as independent evidence.
 groups=defaultdict(list)
 for r in settled:groups[(r['event_id'],r.get('player_id'),r.get('market','Moneyline'),r.get('side'))].append(r)
 brier=mean([mean([(r['probability']-r['outcome'])**2 for r in rs]) for rs in groups.values()],None)
 bins=[]
 for lo in (0,.5,.6,.7,.8,.9):
  hi=.5 if lo==0 else lo+.1;rs=[r for r in settled if lo<=r['probability']<hi];bins.append({'from':lo,'to':round(hi,2),'n':len(rs),'predicted':mean([r['probability'] for r in rs],None),'actual':mean([r['outcome'] for r in rs],None)})
 report={'ai_selections':ai_selections,'ai_record':ai_summary,'ai_learning':learning,'ai_recent_results':[{k:r.get(k) for k in ('event','sport','selection','market','side','line','probability','projection','actual_value','outcome','ai_selected_at','graded_at','flags')} for r in ai_ledger if r.get('outcome') is not None][-200:],'engine_monitoring':([r for r in actuarial.monitoring(history,BASE_MODEL) if r['sport'] not in football_weather.SPORTS]+actuarial.monitoring(history,MODEL)),'engine_status':{'version':actuarial.VERSION,'full_hierarchical_bayes':False,'full_game_simulation':False,'portfolio_optimizer':'Disabled: forecasts and joint returns not validated','coverage':'Player props with sufficient box-score data; game markets retain legacy scoring model; golf has no automatic model','method_reference':'https://mc-stan.org/docs/stan-users-guide/sampling-from-the-posterior-predictive-distribution.html'},'player_logs':PLAYER_LOGS,'version':MODEL,'generated_at':NOW.isoformat(),'day':TODAY.isoformat(),'refresh_minutes':15,'recommendations':rows,'games':future,'injuries':injuries,'metrics':{'tracked_predictions':len(history),'settled_predictions':len(settled),'won':sum(r['outcome'] for r in settled),'brier_score':round(brier,4) if brier is not None else None,'independent_groups':len(groups),'priced_settled':len(priced),'realized_roi_pct':round(100*sum(r['profit_units'] for r in priced)/len(priced),2) if priced else None},'calibration_bins':bins,'coverage':list(SPORTS),'source':'ESPN public scoreboards / boxscores / injury reports; DraftKings game odds where supplied by ESPN','errors':ERRORS,'backfill_remaining':max(0,len(needed)-len(target)),'limitations':['Player-prop prices are not provided by the free game feed. Suggested lines are model thresholds, not sportsbook offers.','Player props use deterministic opportunity/workload scenario models; game markets retain the legacy normal model. Probabilities are not validated.','Injury status and teammate absences are flags; confirmed rotations, player usage redistribution and position-specific defense are not modeled.','No automatic golf prediction or odds feed; exact markets can be imported locally.','Missing player participation remains pending for review, never automatically graded as a loss.']}
 report['calibration_tracking']=ai_record.track_calibration(ai_ledger)
 report['shadow_calibration']=ai_record.shadow_trial(ai_ledger,NOW.isoformat())
 trial_ledger=team_trial.record(cache,events,future,by_event,prediction_box,cache['box_schema'],NOW)
 report['team_model_trial']=team_trial.evaluate(trial_ledger,events,NOW)
 report['game_simulation_trial']=game_simulation.run(cache,events,future,by_event,NOW)
 report['soccer_fixtures']=soccer_fixtures
 report['soccer_failed_days']=soccer_failed_days
 report['golf_tournaments']=golf_tournaments
 report['golf_failed_tours']=golf_failed_tours
 report['golf_picks']=json.loads((ROOT/'golf-picks.json').read_text(encoding='utf-8'))
 report['next_gen_audit']=nextgen.audit(TODAY,box,cache)
 write('cache.json',cache)
 td_pools={e['id']:touchdown_pool(events,e,prediction_box,injuries,first_scores) for e in future if e['sport'] in ('NFL','NCAAF')}
 report['td_candidates']={eid:rank_touchdowns(pool,'probability') for eid,pool in td_pools.items()}
 report['first_td_candidates']={eid:rank_touchdowns(pool,'first_td_probability') for eid,pool in td_pools.items()}
 football_rushing_audit={
  'imminent_boxes_pending':sum(cache['box_schema'].get(key)!=FOOTBALL_BOX_SCHEMA for key in urgent_football),
  'verified_boxes':sum(cache['box_schema'].get(key)==FOOTBALL_BOX_SCHEMA for key,event in events.items() if event['sport'] in football_weather.SPORTS),
  'games_with_td_candidates':sum(bool(candidates) for candidates in report['td_candidates'].values()),
 }
 report['football_rushing_audit']=football_rushing_audit
 report['game_coverage']={fixture['id']:{'sport':fixture['sport'],'predictions':sum(r['event_id']==fixture['id'] for r in rows),'ai_picks':len(ai_selections.get(fixture['id'],[])),'status':'AI picks available' if ai_selections.get(fixture['id']) else 'Projections available; no supported picks' if any(r['event_id']==fixture['id'] for r in rows) else 'Awaiting usable history / source data'} for fixture in future}
 report['daily_coverage']=[{'sport':sport,'games_today':sum(e['sport']==sport and e['day']==TODAY.isoformat() for e in future),'predictions_today':sum(r['sport']==sport and r['day']==TODAY.isoformat() for r in rows),'ai_picks_today':sum(r['sport']==sport and r['day']==TODAY.isoformat() for rs in ai_selections.values() for r in rs)} for sport in SPORTS]
 report['unsupported_coverage']=[]
 # No destructive retention of forecast history. Cache excludes bulky raw feed payloads.
 write('events.json',events);write('history.json',history);write('cache.json',cache)
 write('history-view.json',feed_transport.history_view(history))
 write('pick-record.json',feed_transport.history_view(ai_ledger))
 write('latest.json',feed_transport.compact(report,DATA/'details'))
 write('status.json',{'generated_at':NOW.isoformat(),'day':TODAY.isoformat(),'version':MODEL,'refresh_minutes':15,'transport_version':3,'games':len(future),'recommendations':len(rows),'source_errors':len(ERRORS),'football_rushing_audit':football_rushing_audit,'soccer_player_prop_lines':sum('soccer_prop_rate' in r for r in rows),'soccer_first_half_lines':sum(r['market']==SOCCER_HALF for r in rows),'football_weather':{status:sum(e.get('weather',{}).get('status')==status for e in future) for status in sorted({e['weather']['status'] for e in future if 'weather' in e})}})
 print(f'{len(future)} upcoming games | {len(rows)} lines | {sum(bool(r.get("player_id")) for r in rows)} player lines | {len(settled)} settled | {len(ERRORS)} feed errors')
if __name__=='__main__':main()





