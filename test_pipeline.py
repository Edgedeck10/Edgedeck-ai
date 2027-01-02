import unittest, datetime as dt
from unittest.mock import patch
import pipeline as p
class PipelineTest(unittest.TestCase):
 def test_soccer_scoreboard_includes_competitions_outside_models(self):
  fixture={'id':'42','uid':'s:600~l:775~e:42','date':'2026-12-08T01:00Z',
      'name':'Away at Home','competitions':[{'competitors':[
          {'homeAway':'home','team':{'displayName':'Home'}},
          {'homeAway':'away','team':{'displayName':'Away'}}],
          'status':{'type':{'state':'in','description':'Second Half'}},
          'odds':[None,{'provider':{'name':'DraftKings'},'drawOdds':{'moneyLine':250},
                   'total':{'over':{'close':{'line':'o2.75','odds':'-120'}}}}]}]}
  without_odds={**fixture,'id':'43','competitions':[{**fixture['competitions'][0],'odds':[None]}]}
  with patch.object(p,'fetch',return_value={'events':[fixture,without_odds]}) as fetch:
   games=p.soccer_scoreboard('2026-12-08',{'775':('uefa.champions','UEFA Champions League')})
  self.assertIn('/soccer/all/scoreboard?dates=20261208',fetch.call_args.args[0])
  self.assertEqual([(g['sport'],g['competition'],g['day'],g['state']) for g in games],
      [('SOC-775','UEFA Champions League','2026-12-07','in')])
  self.assertTrue(games[0]['source_url'].endswith('/42'))
  self.assertEqual(games[0]['prices']['lines'],[
      {'market':'Moneyline','side':'draw','line':None,'odds':250},
      {'market':'Goals total','side':'over','line':2.75,'odds':-120}])

 def test_golf_calendar_includes_ongoing_and_next_year(self):
  def scoreboard(tour,year):
   if tour!='PGA':return []
   if year==2026:return [{'id':'1','name':'Ongoing','date':'2026-12-26','endDate':'2026-12-29'}]
   return [{'id':'2','name':'Next season','date':'2027-01-08'},
           {'id':'3','name':'Later','date':'2027-05-01'}]
  with patch.object(p,'TODAY',dt.date(2026,12,27)),patch.object(p,'golf_scoreboard',side_effect=scoreboard):
   games,failed=p.collect_golf_tournaments({})
  self.assertEqual([row['event'] for row in games],['Ongoing','Next season'])
  self.assertFalse(failed)

 def test_ucl_prices_and_regulation_grading(self):
  game={**self.e,'sport':p.UCL,'id':p.UCL+':t','final':False,'state':'pre'}
  game['odds']=[{'provider':{'name':'DraftKings'},'total':{
      'under':{'close':{'line':'u3','odds':'+110'}},
      'over':{'close':{'line':'o3.25','odds':'-110'}}}}]
  past={}
  for i in range(4):
   past[str(i)]={**game,'id':str(i),'start':(p.NOW-dt.timedelta(days=i+1)).isoformat(),
      'final':True,'status':'Full Time','home':{**game['home'],'score':2},
      'away':{**game['away'],'score':1}}
  rows=p.ucl_rows(past,game,[])
  self.assertEqual([(r['side'],r['line']) for r in rows],[('Under',3)])
  self.assertGreater(rows[0]['push_probability'],0)
  self.assertEqual(p.settle(rows[0],past['0'],{}),'push')
  tied={**past['0'],'home':{**game['home'],'score':1},'away':{**game['away'],'score':1}}
  self.assertEqual(p.settle({'market':'Moneyline','side':'home'},tied,{}),0)
  extra={**past['0'],'status':'After Extra Time','home':{**game['home'],'score':3,'periods':[0,1,2]},
         'away':{**game['away'],'score':1,'periods':[1,0,0]}}
  self.assertEqual(p.actual_value(rows[0],extra,{}),2)
  self.assertEqual(p.settle(rows[0],extra,{}),1)
  self.assertEqual(p.ucl_rows(past,{**game,'state':'in'},[]),[])

 def setUp(self):
  self.e={'id':'NBA:t','espn_id':'t','sport':'NBA','event':'Away at Home','start':(p.NOW+dt.timedelta(hours=3)).isoformat(),'day':p.TODAY.isoformat(),'home':{'id':'h','name':'Home','score':100,'periods':[25,25,25,25]},'away':{'id':'a','name':'Away','score':90,'periods':[20,20,25,25]},'final':True,'source_url':'https://www.espn.com','odds':[]}
 def test_grade_exact_markets(self):
  e=self.e
  self.assertEqual(p.settle({'market':'Spread','side':'home','line':-9.5},e,{}),1)
  self.assertEqual(p.settle({'market':'Spread','side':'away','line':10},e,{}),'push')
  self.assertEqual(p.settle({'market':'Total','side':'Under','line':190.5},e,{}),1)
  self.assertEqual(p.settle({'market':'1st half total','side':'Over','line':89.5},e,{}),1)
  self.assertEqual(p.settle({'market':'Team total','team_id':'a','side':'Under','line':90},e,{}),'push')
 def test_player_combo_and_missing_not_loss(self):
  r={'player_id':'1','market':'PRA','side':'Over','line':29.5}
  self.assertIsNone(p.settle(r,self.e,{}))
  box={self.e['id']:[{'player_id':'1','stats':{'Points':20,'Rebounds':6,'Assists':5}}]}
  self.assertEqual(p.settle(r,self.e,box),1)
 def test_no_unpriced_edge(self):
  r=p.make_row(self.e,'Points','Over',9.5,20,5,[],sample=15)
  self.assertIsNone(r['edge_pp']);self.assertFalse(r['qualified']);self.assertGreater(r['probability'],.9)
 def test_probability_and_price_math(self):
  a=p.make_row(self.e,'Points','Over',10.5,20,5,[]);b=p.make_row(self.e,'Points','Under',10.5,20,5,[])
  self.assertAlmostEqual(a['probability']+b['probability'],1)
  self.assertAlmostEqual(p.implied(-150),.6);self.assertEqual(p.fair(.5),-100)
 def test_calibration(self):
  h={'event_id':'NBA:old','model_version':p.model_for('NBA'),'calibration_key':'NBA:Points:Over','market':'Points','side':'Over','outcome':1,'raw_probability':.6}
  result,n=p.calibrate([h],h['calibration_key'],.6);self.assertGreater(result,.6);self.assertEqual(n,1)
 def test_schedule_score_objects(self):self.assertEqual(p.num({'value':117}),117)
if __name__=='__main__':unittest.main()


class RefreshRegression(unittest.TestCase):
 def test_new_day_schedules_complete_main(self):
  from unittest.mock import patch
  import contextlib,io
  future={'id':'NFL:next','espn_id':'next','sport':'NFL','event':'Away at Home','start':(p.NOW+dt.timedelta(hours=3)).isoformat(),'day':p.TODAY.isoformat(),'home':{'id':'h','name':'Home','periods':[],'stats':{}},'away':{'id':'a','name':'Away','periods':[],'stats':{}},'final':False,'state':'pre','source_url':'https://www.espn.com','odds':[]}
  raw={'id':'past','name':'Away at Home','date':(p.NOW-dt.timedelta(days=7)).isoformat(),'competitions':[{'competitors':[{'homeAway':'home','team':{'id':'h','displayName':'Home'},'score':'28'},{'homeAway':'away','team':{'id':'a','displayName':'Away'},'score':'21'}],'status':{'type':{'completed':True,'state':'post'}}}]}
  saved={}
  with patch.object(p,'read',side_effect=lambda n,d:d),patch.object(p,'write',side_effect=lambda n,v:saved.update({n:v})),patch.object(p,'scoreboard',side_effect=lambda sport,day:[future] if sport=='NFL' and day==p.TODAY.isoformat() else []),patch.object(p,'schedule',return_value={'events':[raw]}),patch.object(p,'summary',return_value={}),contextlib.redirect_stdout(io.StringIO()):p.main()
  self.assertIn('NFL:past',saved['events.json'])
  self.assertIn('status.json',saved)
  self.assertGreater(len(saved['latest.json']['recommendations']),0)
  self.assertEqual(saved['latest.json']['transport_version'],3)
 def test_compact_transport_preserves_predictions_and_archives(self):
  import feed_transport as f
  model={'draw_histograms':[{'0':.25,'2':.75}]};r={'id':'r','event_id':'e','player_id':'p','probability':.75,'context':{'source_games':[1]*100,'venue':'home'}}
  source={'recommendations':[r],'player_logs':{'a':{'model':model},'b':{'model':model}},'ai_selections':{}}
  compact=f.compact(source)
  self.assertEqual(len(compact['distributions']),1)
  self.assertEqual(compact['recommendations'][0]['probability'],.75)
  self.assertNotIn('source_games',compact['recommendations'][0]['context'])
  self.assertEqual(len(r['context']['source_games']),100)
  self.assertEqual(f.history_view([r])[0]['probability'],.75)

class LazyFeedRegression(unittest.TestCase):
 def test_lazy_feed_preserves_probabilities_and_full_distribution(self):
  import feed_transport as f
  import gzip,json,tempfile,pathlib
  model={'draw_histograms':[{'0':.25,'2':.75}]}
  rows=[{'id':str(line),'event_id':'e','log_key':'e:p:Points','player_id':'p','line':line,'probability':.75,'context':{}} for line in (1,1.5)]
  source={'games':[{'id':'e'}],'recommendations':rows,'player_logs':{'e:p:Points':{'games':[],'model':model}},'ai_selections':{'e':[{**rows[0],'frozen_model':model}]}}
  with tempfile.TemporaryDirectory() as directory:
   path=pathlib.Path(directory)/'details'
   compact=f.compact(source,path)
   restored=[{**compact['row_templates'].get(r.get('row_template'),{}),**r} for r in compact['recommendations']]
   self.assertEqual([r['probability'] for r in restored],[r['probability'] for r in rows])
   self.assertEqual([r['line'] for r in restored],[1,1.5])
   payload=json.loads(gzip.decompress((path.parent/compact['detail_files']['e']).read_bytes()))
   mid=payload['player_logs']['e:p:Points']['model']['distribution_id']
   self.assertEqual(payload['distributions'][mid],model['draw_histograms'])
   self.assertIn('frozen_model',source['ai_selections']['e'][0])
   self.assertNotIn('frozen_model',compact['ai_selections']['e'][0])


class KickoffWeatherRegression(unittest.TestCase):
 def test_geocoder_filters_puerto_rico_without_country_name_and_preserves_ambiguity(self):
  from urllib.parse import urlparse, parse_qs
  import football_weather as weather
  san_juan={'name':'San Juan','country_code':'PR','feature_code':'PPLC',
            'population':418140,'latitude':18.46633,'longitude':-66.10572}
  argentina={**san_juan,'country_code':'AR','latitude':-31.53,'longitude':-68.52}
  venue={'name':'Hiram Bithorn Stadium','city':'San Juan'}
  def fetch(url):
   self.assertEqual(parse_qs(urlparse(url).query)['countryCode'],['PR'])
   return {'results':[argentina,san_juan,{**san_juan,'name':'San Juan Zona Urbana','latitude':18.40652}]}
  for country in ('Puerto Rico','PR'):
   self.assertEqual(weather.locate({**venue,'country':country},fetch),
                    (18.46633,-66.10572,'city-level estimate'))
  self.assertIsNone(weather.locate({**venue,'country':'Puerto Rico'},
                                   lambda _: {'results':[argentina]}))
  self.assertIsNone(weather.locate({**venue,'country':'Puerto Rico'},
                                   lambda _: {'results':[san_juan,{**san_juan,'latitude':18.25}]}))
  def fetch_us(url):
   self.assertEqual(parse_qs(urlparse(url).query)['countryCode'],['US'])
   return {'results':[{'name':'Springfield','country_code':'US','admin1':state,
                      'population':10000,'feature_code':'PPL','latitude':lat,'longitude':-89.65}
                      for state, lat in [('Missouri',37.21),('Illinois',39.8)]]}
  self.assertEqual(weather.locate({'city':'Springfield','state':'IL','country':'USA'},fetch_us),
                   (39.8,-89.65,'city-level estimate'))

 def test_known_bayamon_venue_does_not_use_distinct_unaccented_locality(self):
  from urllib.parse import urlparse, parse_qs
  import football_weather as weather
  city={'name':'Bayamón','country_code':'PR','feature_code':'PPLA','population':203499,
        'latitude':18.39856,'longitude':-66.15572}
  other={**city,'name':'Bayamon','population':1699,'latitude':18.17774,'longitude':-66.11322}
  seen=[]
  def fetch(url):
   seen.append(parse_qs(urlparse(url).query)['name'][0])
   return {'results':[city,other]}
  venue={'name':'Juan Ramón Loubriel Stadium','city':'Bayamon','country':'Puerto Rico'}
  self.assertEqual(weather.locate(venue,fetch),(18.39856,-66.15572,'city-level estimate'))
  self.assertEqual(weather.locate({**venue,'name':'Other stadium'},fetch),
                   (18.17774,-66.11322,'city-level estimate'))
  self.assertEqual(seen,['Bayamón','Bayamon'])

 def test_current_yankee_stadium_uses_verified_point_and_kickoff_hour(self):
  import football_weather as weather
  raw={'fullName':'Yankee Stadium','address':{'city':'Bronx','state':'NY','country':'USA'},'indoor':False}
  v=weather.venue_fields(raw)
  self.assertEqual(weather.locate(v,lambda _:self.fail('unexpected geocoder lookup')),
                   (40.82919482,-73.9264977,'venue coordinates'))
  self.assertEqual(weather.roof_status(v),'outdoor')
  self.assertEqual(weather.venue_fields({**raw,'coordinates':{'latitude':40.83,'longitude':-73.93}})['lat'],40.83)
  self.assertIsNone(weather.locate(weather.venue_fields({**raw,'fullName':'Old Yankee Stadium'}),lambda _:{}))
  self.assertIsNone(weather.locate(weather.venue_fields({**raw,'address':{'city':'Bronx','state':'MA'}}),lambda _:{}))
  h={'time':['2026-12-26T17:00','2026-12-26T18:00'],
     'temperature_2m':[33,39],'wind_speed_10m':[12,19],'wind_gusts_10m':[15,26],'precipitation':[0,1]}
  f=weather.kickoff_fields(h,'2026-12-26T17:00Z')
  self.assertEqual((f['forecast_hour_ending'],f['temperature_f'],f['gust_mph']),
                   ('2026-12-26T18:00:00+00:00',33,26))

 def test_forecast_affects_both_leagues_and_keeps_unconfirmed_roofs_neutral(self):
  from datetime import datetime, timezone
  from urllib.parse import urlparse, parse_qs
  import football_weather as weather
  venue={'name':'Test Stadium','lat':42.8,'lon':-78.8,'indoor':False}
  start='2026-11-27T01:20Z'
  games=[{'id':sport,'sport':sport,'start':start,'venue':venue} for sport in ('NFL','NCAAF')]
  games += [
   {'id':'dome','sport':'NFL','start':start,'venue':{**venue,'indoor':True}},
   {'id':'retractable','sport':'NFL','start':start,'venue':{**venue,'name':'AT&T Stadium'}},
   {'id':'late','sport':'NCAAF','start':'2026-11-28T01:20Z','venue':venue},
  ]
  calls=[]
  def fetch(url):
   calls.append(url)
   self.assertIn('wind_gusts_10m',parse_qs(urlparse(url).query)['hourly'][0])
   return {'hourly':{'time':['2026-11-27T01:00','2026-11-27T02:00'],
    'temperature_2m':[38,35],'wind_speed_10m':[15,18],'wind_gusts_10m':[25,35],'precipitation':[0,2.5]}}
  cache={}
  now=datetime(2026,11,27,tzinfo=timezone.utc)
  weather.collect(games,cache,fetch,p.parallel,now)
  self.assertEqual(len(calls),1)
  for game in games[:2]:
   wx=game['weather']
   self.assertEqual((wx['status'],wx['temperature_f'],wx['wind_mph'],wx['gust_mph'],wx['precip_mm']),
                    ('Kickoff forecast used',37,16,35,2.5))
   self.assertLess(wx['pass_efficiency'],1)
   self.assertLess(weather.market_factors('Receiving yards',wx)[0],1)
   self.assertGreater(weather.market_factors('Rushing yards',wx)[0],1)
   game.update(home={'id':'h','name':'Home'},away={'id':'a','name':'Away'})
   _, evidence=p.team_factors({},game,'home')
   self.assertLess(evidence['weather_adjustment'],0)
   rows=[{'start':f'2026-11-{d:02d}T12:00Z','stats':{'Passing yards':230+d,'Pass attempts':32}}
         for d in range(1,11)]
   calm=p.actuarial.fit(rows,{},game['sport'],'Passing yards','p','p')
   wet=p.actuarial.fit(rows,{},game['sport'],'Passing yards','p','p',weather_volume=wx['pass_volume'],weather_rate=wx['pass_efficiency'])
   self.assertLess(wet['projection'],calm['projection'])
   self.assertLess(p.actuarial.price(wet['evidence'],225.5,'Over')['probability'],
                   p.actuarial.price(calm['evidence'],225.5,'Over')['probability'])
  self.assertEqual([g['weather']['roof'] for g in games[2:4]],['indoor','unknown'])
  for game in games[2:]:
   self.assertEqual(weather.market_factors('Passing yards',game['weather']),(1,1))


class NBAAvailabilityRegression(unittest.TestCase):
 def test_official_report_is_fixture_scoped_and_preserves_newer_status(self):
  for eid,tid,pid in [('NBA:401910117','2','3078576'),('NBA:401910122','6','4278078')]:
   fixture={'id':eid,'sport':'NBA','home':{'id':tid},'away':{'id':'99'}}
   previous={'status':'Day-To-Day','updated':'2026-12-15T21:38Z'}
   probable={'status':'Day-To-Day','updated':'2026-12-16T15:00Z'}
   rows={pid:previous,'other':probable}
   p.reconcile_nba_report(fixture,rows)
   self.assertEqual(rows[pid]['status'],'Doubtful')
   self.assertTrue(p.unavailable(rows[pid]['status']))
   self.assertEqual(rows[pid]['source_url'],p.NBA_REPORT_URL)
   self.assertIs(rows['other'],probable)
   self.assertFalse(p.unavailable(rows['other']['status']))
   for mismatch in ({**fixture,'id':'NBA:401910131'},
                    {**fixture,'home':{'id':'98'}}):
    unchanged={pid:previous}
    p.reconcile_nba_report(mismatch,unchanged)
    self.assertIs(unchanged[pid],previous)
   newer={'status':'Available','updated':'2026-12-16T23:45Z'}
   changed={pid:newer}
   p.reconcile_nba_report(fixture,changed)
   self.assertIs(changed[pid],newer)

class CFPAvailabilityRegression(unittest.TestCase):
 def test_confirmed_absences_apply_to_tennessee_fixture_only(self):
  game={'id':'NCAAF:401874296','sport':'NCAAF','home':{'id':'2633'},'away':{'id':'2294'}}
  rows=p.reconcile_football_availability({},game,{},[])
  self.assertEqual({r['player_id'] for r in rows if p.unavailable(r['status'])},
                   {'5158973','5079580','5141598','4870683','5199950','5086640','5084300','5193099','5093886'})
  self.assertEqual(next(r['status'] for r in rows if r['player_id']=='5290182'),'Not listed')
  for other in ({**game,'id':'NCAAF:other'},{**game,'sport':'NFL'}):
   self.assertFalse(any(p.unavailable(r['status']) for r in p.reconcile_football_availability({},other,{},[])))
  other={**game,'home':{'id':'x'}}
  self.assertEqual({r['player_id'] for r in p.reconcile_football_availability({},other,{},[]) if p.unavailable(r['status'])},
                   {'5084300','5193099','5093886'})

 def test_cfp_indiana_byu_final_report(self):
  game={'id':'NCAAF:401874295','sport':'NCAAF','home':{'id':'252'},'away':{'id':'84'}}
  statuses=p.reconcile_football_availability({},game,{},[])
  out={r['player_id'] for r in statuses if p.unavailable(r['status'])}
  self.assertEqual(out,{'4870721','5290926','4878843','4685276','4833364','5130407','5219689','5092203'})
  self.assertNotIn('4695867',out)
  self.assertNotIn('4685401',out)
  self.assertEqual(p.reconcile_football_availability({},dict(game,id='NCAAF:other'),{},[]),[])

 def test_official_cfp_membership_survives_incomplete_roster_but_not_out(self):
  cases=[('NCAAF:401874296','2294','5218931'),('NCAAF:401874296','2294','5142226'),
         ('NCAAF:401874297','251','5218633'),('NCAAF:401874297','251','5141757'),
         ('NCAAF:401874297','68','5080888'),('NCAAF:401874297','68','5120669'),
         ('NCAAF:401874297','68','5252200'),('NCAAF:401874298','2390','5164365')]
  for eid,tid,pid in cases:
   with self.subTest(player=pid):
    game={'id':eid,'sport':'NCAAF','start':'2026-12-20T00:30Z',
          'home':{'id':tid},'away':{'id':'other'},'roster_ids':['other'],
          'football_rosters':{tid:{'complete':True,'players':{},'statuses':{}}}}
    self.assertTrue(p.player_roster_eligible(game,tid,pid))
    self.assertFalse(p.player_roster_eligible(dict(game,id='NCAAF:other'),tid,pid))
    rows=p.reconcile_football_availability({},game,{},[])
    row=next(r for r in rows if r['player_id']==pid)
    self.assertEqual(row['status'],'Not listed')
    self.assertNotIn('confirmed_qb',game)
    self.assertFalse(p.cfp_workload_unconfirmed(game,tid,pid))
    out={**row,'status':'Out'}
    self.assertIn(out,p.reconcile_football_availability({},game,{},[out]))

 @patch.object(p,'TT_CONFIRMED_STARTER',None)
 def test_restored_eligibility_is_not_confirmed_workload(self):
  game={'id':p.TT_CFP_FIXTURE,'sport':'NCAAF','start':'2026-12-20T00:30Z',
        'home':{'id':'2390'},'away':{'id':p.TT_TEAM},'roster_ids':['x'],
        'football_rosters':{p.TT_TEAM:{'complete':True,'players':{},'statuses':{}}}}
  rows=p.reconcile_football_availability({},game,{},[])
  by_id={r['player_id']:r for r in rows}
  self.assertEqual(by_id['4773919']['status'],p.TT_QB_STATUS)
  self.assertEqual(by_id['4773919']['source_url'],p.TT_ELIGIBILITY)
  self.assertFalse(p.unavailable(by_id['4773919']['status']))
  self.assertEqual(by_id['5159175']['status'],'Not listed')
  self.assertEqual(by_id['5086393']['status'],'Not listed')
  self.assertTrue(p.player_roster_eligible(game,p.TT_TEAM,'5086393'))
  self.assertEqual(p.injury_impact({},game,{},rows)['away']['players'],[])
  for pid in ('4773919','5126468'):
   self.assertTrue(p.cfp_workload_unconfirmed(game,p.TT_TEAM,pid))
   self.assertFalse(p.cfp_workload_unconfirmed(dict(game,id='NCAAF:other'),p.TT_TEAM,pid))
  self.assertFalse(p.cfp_workload_unconfirmed(game,p.TT_TEAM,'5086393'))
  self.assertTrue(p.cfp_team_projection({'event_id':game['id']})['availability_uncertain'])
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':game['id'],'player_id':'x'}))
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':'other'}))
  prior={**by_id['5086393'],'status':'Out'}
  self.assertIn(prior,p.reconcile_football_availability({},game,{},[prior]))
  with patch.object(p,'TT_CONFIRMED_STARTER','4773919'):
   active=p.reconcile_football_availability({},game,{},[])
   self.assertEqual(game['confirmed_qb'][p.TT_TEAM]['player_id'],'4773919')
   self.assertEqual(next(r for r in active if r['player_id']=='4773919')['status'],'Active')
   out={**by_id['4773919'],'status':'Out'}
   fresh={k:v for k,v in game.items() if k!='confirmed_qb'}
   self.assertIn(out,p.reconcile_football_availability({},fresh,{},[out]))
   self.assertNotIn('confirmed_qb',fresh)
   self.assertFalse(p.cfp_workload_unconfirmed(game,p.TT_TEAM,'4773919'))
   self.assertTrue(p.cfp_workload_unconfirmed(game,p.TT_TEAM,'5126468'))
   self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':game['id']}))
   out_qb={'player_id':'4773919','status':'Out'}
   self.assertTrue(p.cfp_team_projection({'event_id':game['id']},[out_qb])['availability_uncertain'])

 def test_giants_membership_and_departure_are_distinct(self):
  game={'id':'NFL:401873130','sport':'NFL','start':'2026-12-20T18:00Z',
        'home':{'id':'19'},'away':{'id':'5'},'roster_ids':['other']}
  records=[{'team_id':'19','player_id':pid,'player':name,'status':'Not on current roster'}
           for pid,name in [('4040761','Devin Singletary'),('4691889','Greg Desrosiers Jr.')]]
  result={x['player_id']:x for x in p.reconcile_football_availability({},game,{},records)}
  self.assertFalse(p.unavailable(result['4040761']['status']))
  self.assertTrue(p.unavailable(result['4691889']['status']))
  self.assertTrue(p.player_roster_eligible(game,'19','4040761'))
  self.assertFalse(p.player_roster_eligible(game,'19','4691889'))
  inactive={**records[0],'status':'Inactive'}
  self.assertIn(inactive,p.reconcile_football_availability({},game,{},[inactive]))
  self.assertIsNone(p.backfield_role_note(game,'19','4040761'))

 def test_buccaneers_committee_context_does_not_override_inactive(self):
  game={'id':'NFL:401873134','sport':'NFL','start':'2026-12-20T18:00Z',
        'home':{'id':'27'},'away':{'id':'18'}}
  inactive={'team_id':'27','player_id':'4568024','status':'Inactive'}
  result={x['player_id']:x for x in p.reconcile_football_availability({},game,{},[inactive])}
  self.assertEqual(result['4430871']['detail'],p.TB_COMMITTEE_NOTE)
  self.assertEqual(result['4568024'],inactive)
  self.assertIsNone(p.backfield_role_note(game,'18','4430871'))
  self.assertIsNone(p.backfield_role_note(dict(game,id='NFL:after'),'27','4430871'))

 def test_myrtle_absence_and_provisional_picks(self):
  game={'id':p.MYRTLE_FIXTURE,'sport':'NCAAF','start':'2026-12-21T16:00Z',
        'home':{'id':'2026'},'away':{'id':'2393'},'roster_ids':['5194626']}
  result=p.reconcile_football_availability({},game,{},[])
  self.assertIn(('5194626','Out'),[(r['player_id'],r['status']) for r in result])
  self.assertFalse(p.reconcile_football_availability({},dict(game,id='NCAAF:other'),{},[]))
  for pid in (None,'5300543'):
   self.assertTrue(p.cfp_team_projection({'event_id':game['id'],'player_id':pid})['availability_uncertain'])
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':game['id'],'player_id':'other'}))

 def test_myrtle_membership_is_not_clearance(self):
  e={'id':p.MYRTLE_FIXTURE,'sport':'NCAAF','home':{'id':'2393'},'away':{'id':'2026'}}
  rows={r['player_id']:r for r in p.reconcile_football_availability({},e,{},[])}
  for pid in ('4871065','5084468'):
   self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
   self.assertFalse(p.unavailable(rows[pid]['status']))
   ruled_out={**rows[pid],'status':'Out'}
   self.assertIn(ruled_out,p.reconcile_football_availability({},e,{},[ruled_out]))
  self.assertTrue(p.unavailable(rows['5194626']['status']))
  self.assertTrue(p.cfp_team_projection({'event_id':p.NE_KC_FIXTURE,'player_id':'4240391'})['availability_uncertain'])

 def test_tuesday_bowl_lineups_and_market_holds(self):
  def game(suffix,home,away):
   return {'id':'NCAAF:401874'+suffix,'sport':'NCAAF','home':{'id':home},'away':{'id':away}}
  for g,pid in ((game('409','193','48'),'5388435'),(game('410','2649','290'),'5082330'),(game('411','264','9'),'5031157')):
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   if pid=='5388435':
    self.assertFalse(p.unavailable(rows[pid]['status']))
    self.assertTrue(p.cfp_workload_unconfirmed(g,'193',pid))
   else:
    self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
   self.assertTrue(p.cfp_team_projection({'event_id':g['id']})['availability_uncertain'])
  self.assertTrue(p.football_projection_blocked(rows['4870850']['status']))
  for pid in ('5079653','4871068'):
   self.assertTrue(p.football_roster_verified(g,'264',pid))
   self.assertFalse(p.football_projection_blocked(rows[pid]['status']))
   self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':g['id'],'player_id':pid}))
  other=dict(g,id='NCAAF:another')
  self.assertEqual(p.reconcile_football_availability({},other,{},[]),[])
  self.assertFalse(p.cfp_workload_unconfirmed(other,'193','5388435'))

 def test_music_city_bowl_eligibility_and_reports(self):
  m={'id':p.MUSIC_FIXTURE,'sport':'NCAAF','home':{'id':'96'},'away':{'id':'213'}}
  for e,absent,uncertain in ((m,('4899484',),('4918099','4912067')),):
   rows={r['player_id']:r for r in p.reconcile_football_availability({},e,{},[])}
   for pid in absent:self.assertTrue(p.unavailable(rows[pid]['status']))
   for pid in uncertain:
    self.assertFalse(p.unavailable(rows[pid]['status']))
    self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
   self.assertNotIn('confirmed_qb',e)
   self.assertTrue(p.cfp_team_projection({'event_id':e['id']})['availability_uncertain'])
   self.assertEqual(p.reconcile_football_availability({},dict(e,id='NCAAF:later'),{},[]),[])
  self.assertTrue(p.cfp_workload_unconfirmed(m,'96','5244730'))
  self.assertTrue(p.cfp_team_projection({'event_id':m['id'],'player_id':'4801299'})['availability_uncertain'])
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':m['id'],'player_id':'5136838'}))
  out={'event_id':m['id'],'team_id':'96','player_id':'4918099','player':'Kenny Minchey','status':'Out'}
  self.assertEqual(next(r for r in p.reconcile_football_availability({},m,{},[out]) if r['player_id']=='4918099')['status'],'Out')

 def test_upcoming_bowl_props_td_and_history(self):
  for eid,home,away,blocked,other in (
   (p.MUSIC_FIXTURE,'96','213',[('4918099','Minchey','96'),('5244730','Ponatoski','96'),
    ('4899484','Rappleyea','213'),('4912067','Sowell','213')],('other','Other Runner','213')),
   (p.RELIA_FIXTURE,'158','57',[('5079322','Jadan Baugh','57'),('5303826','Chieca','57'),('5295814','Jones','57')],('other','Nebraska Runner','158')),
   (p.TEXAS_BOWL_FIXTURE,'142','239',[('5141684','Austin Simmons','142'),('5079555','DJ Lagway','239'),
    ('5195300','Matt Zollers','142'),('5145459','Nate Bennett','239'),('4870869','Norfleet','142')],('other','Other Runner','239')),
   (p.SUN_FIXTURE,'26','2567',[('4870843','Melin Ohrstrom','2567'),('5084084','Jennings','2567'),
    ('4899368','Raphael','2567'),('4870954','Pittman','2567'),('5155519','Smith','2567')],('other','Other Runner','26'))):
   game={'id':eid,'sport':'NCAAF','event':'Bowl','start':(p.NOW+dt.timedelta(days=1)).isoformat(),
    'day':(p.NOW+dt.timedelta(days=1)).date().isoformat(),'source_url':'https://example.test/game',
    'home':{'id':home,'name':'Home'},'away':{'id':away,'name':'Away'}}
   events={};boxes={};first={}
   for i in range(6):
    x='prior'+str(i);start=(p.NOW-dt.timedelta(days=i+1)).isoformat()
    events[x]={**game,'id':x,'start':start,'final':True,'home':{**game['home'],'score':24},'away':{**game['away'],'score':21}}
    boxes[x]=[{'sport':'NCAAF','event_id':x,'start':start,'team_id':tid,'player_id':pid,'player':name,'source_url':'https://example.test/player',
      'stats':{'Pass attempts':4,'Passing yards':22,'Completions':2,'Receiving yards':18,
       'Receptions':2,'Carries':3 if pid==other[0] else 20,'Rushing yards':12,'Touchdowns':1 if pid==other[0] else 3}}
       for pid,name,tid in blocked+[other]]
    first[x]={'player_id':blocked[1][0] if i==0 else other[0],'period':1,'clock':'12:00','description':'Prior verified TD'}
   import copy
   prior=copy.deepcopy((boxes,first))
   statuses=p.reconcile_football_availability({},game,{},[])
   props=p.player_rows(events,game,boxes,statuses,[])
   self.assertTrue(props)
   self.assertEqual({r['player_id'] for r in props},{other[0]})
   td=p.anytime_touchdowns(events,game,boxes,statuses,first)
   first_rank=p.rank_touchdowns(p.touchdown_pool(events,game,boxes,statuses,first),'first_td_probability')
   self.assertEqual({r['player_id'] for r in first_rank},{other[0]})
   self.assertEqual({r['player_id'] for r in td},{other[0]})
   self.assertTrue(td[0]['first_td_history'])
   self.assertGreater(td[0]['probability'],0)
   self.assertGreater(td[0]['first_td_probability'],0)
   self.assertEqual((boxes,first),prior)

 def test_independent_first_touchdown_rankings(self):
  pool=[{'player_id':'a','probability':.70,'first_td_probability':.12},
        {'player_id':'b','probability':.65,'first_td_probability':.15},
        {'player_id':'c','probability':.60,'first_td_probability':.22}]
  self.assertEqual([r['player_id'] for r in p.rank_touchdowns(pool,'probability')],['a','b'])
  self.assertEqual([r['player_id'] for r in p.rank_touchdowns(pool,'first_td_probability')],['c','b'])
  self.assertEqual([r['player_id'] for r in pool],['a','b','c'])
 def test_ravens_walker_ir_scoped(self):
  g={'id':'NFL:401873156','sport':'NFL','home':{'id':'4'},'away':{'id':'33'}}
  rows=p.reconcile_football_availability({},g,{},[])
  self.assertTrue(p.football_projection_blocked(next(r['status'] for r in rows if r['player_id']=='4696882')))
  self.assertEqual({r['player_id'] for r in rows if r['status']=='Inactive'},
    {'4694334','4565311','4432661','4689117','5081542'})
  stale=[{'player_id':'4694334','player':'Keyon Martin','position':'CB','team_id':'33','event_id':g['id'],'status':'Active'}]
  self.assertEqual(next(r['status'] for r in p.reconcile_football_availability({},g,{},stale) if r['player_id']=='4694334'),'Inactive')
  self.assertNotIn('4362238',{r['player_id'] for r in rows if p.unavailable(r['status'])})
  self.assertFalse(p.reconcile_football_availability({},dict(g,id='NFL:later'),{},[]))

 def test_dec31_confirmed_absences_and_replacement_holds(self):
  for eid,home,away,absent,uncertain in (
   (p.RELIA_FIXTURE,'158','57',('5079322','5303826'),()),
   (p.TEXAS_BOWL_FIXTURE,'142','239',('5141684','5079555'),()),
   (p.SUN_FIXTURE,'26','2567',('4870843',),('5084084','4899368')),
   (p.VEGAS_FIXTURE,'145','30',('5084286','4870912'),())):
   g={'id':eid,'sport':'NCAAF','home':{'id':home},'away':{'id':away}}
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   for pid in absent:self.assertTrue(p.unavailable(rows[pid]['status']))
   for pid in uncertain:
    self.assertFalse(p.unavailable(rows[pid]['status']))
    self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
   self.assertTrue(p.cfp_team_projection({'event_id':eid})['availability_uncertain'])
   self.assertEqual(p.reconcile_football_availability({},dict(g,id='NCAAF:later'),{},[]),[])
   if eid==p.TEXAS_BOWL_FIXTURE:
    self.assertEqual(g['confirmed_qb']['142']['player_id'],'5195300')
    self.assertEqual(g['confirmed_qb']['239']['player_id'],'5145459')
    for team,pid in (('142','5195300'),('239','5145459')):
     self.assertTrue(p.cfp_workload_unconfirmed(g,team,pid))
   if eid==p.RELIA_FIXTURE:
    self.assertTrue(p.cfp_team_projection({'event_id':eid,'player_id':'5295815'})['availability_uncertain'])
    self.assertNotIn('5079289',rows) # Portal intent alone is not absence.

 def test_cfp_initial_quarterfinal_report_is_fixture_scoped(self):
  for eid,home,away,out_id,uncertain_id,uncertain_status in (
   ('NCAAF:401874320','87','2294','4837392','5159080','Game Time Decision'),
   ('NCAAF:401874342','61','252','5219689','5092203','Out'),
   ('NCAAF:401874321','154','251','5186586','5290775','Out')):
   g={'id':eid,'sport':'NCAAF','home':{'id':home},'away':{'id':away}}
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   self.assertTrue(p.football_projection_blocked(rows[out_id]['status']))
   self.assertEqual(rows[uncertain_id]['status'],uncertain_status)
   self.assertEqual(rows[out_id]['source_url'],p.ROSE_REPORT if eid==p.ROSE_FIXTURE else p.FIESTA_REPORT)
   self.assertEqual(p.reconcile_football_availability({},dict(g,id='NCAAF:later'),{},[]),[])

 def test_fiesta_roster_membership_and_backfield_uncertainty_are_distinct(self):
  g={'id':p.FIESTA_FIXTURE,'sport':'NCAAF','home':{'id':'254'},'away':{'id':'2390'},'roster_ids':['other']}
  stale=[{'event_id':g['id'],'team_id':'2390','player_id':pid,'player':'Receiver','status':p.ROSTER_UNVERIFIED}
         for pid in ('5159175','5164365')]
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},stale)}
  for pid in ('5159175','5164365'):
   self.assertTrue(p.football_roster_verified(g,'2390',pid))
   self.assertEqual(rows[pid]['status'],'Not listed')
   self.assertFalse(p.football_projection_blocked(rows[pid]['status']))
  self.assertTrue(p.football_projection_blocked(rows['5164331']['status']))
  self.assertFalse(p.unavailable(rows['5164331']['status']))
  self.assertNotIn('5160496',rows)
  self.assertEqual(rows['5141593']['status'],'Not listed')
  self.assertEqual(rows['5226976']['status'],'Out')
  self.assertEqual(rows['5141570']['status'],'Game Time Decision')
  self.assertTrue(p.football_projection_blocked(rows['5141570']['status']))
  self.assertFalse(p.unavailable(rows['5141570']['status']))
  self.assertEqual(rows['5156998']['status'],'Out')
  self.assertTrue(p.cfp_team_projection({'event_id':g['id'],'player_id':'5141593'})['availability_uncertain'])
  self.assertTrue(p.cfp_team_projection({'event_id':g['id'],'player_id':'5160496'})['availability_uncertain'])
  # A confirmed newer absence takes precedence over membership or provisional availability.
  out={**stale[0],'status':'Out'}
  self.assertEqual(next(r for r in p.reconcile_football_availability({},g,{},[out]) if r['player_id']=='5159175')['status'],'Out')
  newer={'event_id':g['id'],'team_id':'2390','player_id':'5160496','player':'Mallory','status':'Out'}
  self.assertEqual(next(r for r in p.reconcile_football_availability({},g,{},[newer]) if r['player_id']=='5160496')['status'],'Out')
  other={'id':'NCAAF:later','sport':'NCAAF','home':{'id':'254'},'away':{'id':'2390'}}
  self.assertEqual(p.reconcile_football_availability({},other,{},[]),[])

 def test_allar_first_start_role_hold_does_not_make_prop(self):
  g={'id':p.PIT_TEN_FIXTURE,'sport':'NFL','home':{'id':'10'},'away':{'id':'23'}}
  p.reconcile_football_availability({},g,{},[])
  self.assertEqual(g['confirmed_qb']['23']['player_id'],'4714771')
  for pid in (None,'4714771','4429955'):
   self.assertTrue(p.cfp_team_projection({'event_id':g['id'],'player_id':pid})['availability_uncertain'])
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':g['id'],'player_id':'other'}))

 def test_patriots_monday_gameday_confirmation_keeps_workload_hold(self):
  game={'id':p.NE_KC_FIXTURE,'sport':'NFL','start':'2026-12-22T01:15Z',
        'home':{'id':'12'},'away':{'id':'17'}}
  rows={r['player_id']:r for r in p.reconcile_football_availability({},game,{},[])}
  self.assertEqual(game['confirmed_qb']['17']['player_id'],'4240391')
  self.assertEqual(game['confirmed_qb']['17']['source_url'],p.PATRIOTS_GAMEDAY)
  for pid in ('4240391','4427095','4613202'):
   self.assertEqual(rows[pid]['status'],'Active')
  for pid in ('4431452','3055899','4043041','4432710'):
   self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
  for pid in (None,'4240391','4431465'):
   row=p.cfp_team_projection({'event_id':game['id'],'player_id':pid})
   self.assertTrue(row['availability_uncertain'])
   self.assertIn('mixes starts and relief',row['flags'][0])
  next_game={k:v for k,v in game.items() if k!='confirmed_qb'}
  self.assertEqual(p.reconcile_football_availability({},dict(next_game,id='NFL:next'),{},[]),[])

 def test_indiana_roster_correction_prevents_false_scoring_penalty(self):
  tid,pid='84','4695867'
  game={'id':'NCAAF:401874295','sport':'NCAAF','home':{'id':'252'},'away':{'id':tid},
        'start':'2026-12-19T01:00Z','roster_ids':['other'],
        'football_rosters':{tid:{'complete':True,'players':{'other':'Other'},'statuses':{}}}}
  events={};boxes={}
  for i in range(6):
   eid=f'past-{i}'
   events[eid]={'id':eid,'sport':'NCAAF','start':f'2026-11-{i+1:02}T00:00Z','final':True,
                'away':{'id':tid,'score':30 if i>=3 else 10},'home':{'id':'opponent'}}
   boxes[eid]=[{'player_id':'other','player':'Other','team_id':tid,'stats':{'Pass attempts':15}}]
   if i>=3:
    boxes[eid].append({'player_id':pid,'player':'Grant Wilson','team_id':tid,'stats':{'Pass attempts':10}})
  original={**game,'id':'NCAAF:another'}
  inferred=p.reconcile_football_availability(events,original,boxes,[])
  self.assertEqual(p.injury_impact(events,original,boxes,inferred)['away']['points'],0)
  self.assertEqual(inferred[0]['status'],p.ROSTER_UNVERIFIED)
  self.assertTrue(p.football_projection_blocked(p.ROSTER_UNVERIFIED))
  self.assertFalse(p.unavailable(p.ROSTER_UNVERIFIED))
  self.assertFalse(p.player_roster_eligible(original,tid,pid))
  self.assertFalse(p.player_roster_eligible(game,'252',pid))
  self.assertTrue(p.player_roster_eligible(game,tid,pid))
  rows=p.reconcile_football_availability(events,game,boxes,[])
  impact=p.injury_impact(events,game,boxes,rows)['away']
  self.assertEqual([(r['player_id'],r['status']) for r in rows if r['player_id']==pid],[(pid,'Not listed')])
  self.assertEqual(impact['points'],0)
  self.assertIsNone(impact['confirmed_qb'])
  self.assertTrue(p.cfp_workload_unconfirmed(game,tid,pid))
  out={**next(r for r in rows if r['player_id']==pid),'status':'Out'}
  self.assertEqual([r for r in p.reconcile_football_availability(events,game,boxes,[out]) if r['player_id']==pid],[out])

 def test_fau_gameday_roster_applies_to_its_bowl_only(self):
  tid,pid='2226','4869991'
  game={'id':'NCAAF:401874405','sport':'NCAAF','home':{'id':tid},'away':{'id':'41'},
        'start':'2026-12-18T16:00Z','roster_ids':['other'],
        'football_rosters':{tid:{'complete':True,'players':{'other':'Other'},'statuses':{}}}}
  rows=p.reconcile_football_availability({},game,{},[])
  self.assertEqual({r['player_id'] for r in rows},{pid,'5122155','4920163','5151193'})
  self.assertTrue(all(r['status']=='Not listed' for r in rows))
  self.assertTrue(p.player_roster_eligible(game,tid,pid))
  self.assertFalse(p.cfp_workload_unconfirmed(game,tid,pid))
  self.assertEqual(p.reconcile_football_availability({},dict(game,id='NCAAF:other'),{},[]),[])
  unavailable={**rows[0],'status':'Out'}
  self.assertEqual(p.reconcile_football_availability({},game,{},[unavailable])[0],unavailable)

 def test_roster_confirmation_does_not_clear_an_actual_injury(self):
  game={'id':'NCAAF:401874298','sport':'NCAAF','start':'2026-12-20T00:30Z',
        'home':{'id':'2390'},'away':{'id':'2641'},'roster_ids':['x'],
        'football_rosters':{'2390':{'complete':True,'players':{},'statuses':{}}}}
  past={'id':'past','sport':'NCAAF','start':'2026-12-02T00:00Z','final':True,
        'home':{'id':'2390'},'away':{'id':'x'}}
  boxes={'past':[{'player_id':'-1','player':'Team','team_id':'2390'},
                 {'player_id':'5159175','player':'Malachi Toney','team_id':'2390'},
                 {'player_id':'123','player':'A Person','team_id':'2390'}]}
  rows=p.reconcile_football_availability({'past':past},game,boxes,[
    {'player_id':'5159175','team_id':'2390','status':'Questionable'}])
  outcomes={r['player_id']:r['status'] for r in rows}
  self.assertNotIn('-1',outcomes)
  self.assertEqual(outcomes['5159175'],'Questionable')
  self.assertEqual(outcomes['123'],p.ROSTER_UNVERIFIED)
  self.assertIn('-1',[r['player_id'] for r in boxes['past']])

class CoachScratchTests(unittest.TestCase):
 def test_prior_healthy_scratch_is_not_confirmed_next_week_absence(self):
  h={'id':'34'};a={'id':'21'}
  fixture={'id':p.HOU_PHI_FIXTURE,'sport':'NFL','start':'2026-12-25T01:15Z','home':a,'away':h}
  prior={'id':'NFL:401873132','sport':'NFL','start':'2026-12-20T18:00Z','home':h,
         'away':{'id':'30'},'final':True}
  events={prior['id']:prior}
  r={'player_id':'4429022','team_id':'34','status':'Out','detail':"Coach's Decision",
     'updated':'2026-12-20T16:43Z'}
  scoped=p.scope_coach_scratch(r,fixture,events)
  self.assertEqual(scoped['evidence_event_id'],prior['id'])
  self.assertFalse(p.unavailable(scoped['status']))
  self.assertTrue(p.football_projection_blocked(scoped['status']))
  for change in ({'status':'Injured Reserve'},{'detail':'Ankle'},{'updated':'2026-12-24T22:00Z'}):
   x={**r,**change}
   self.assertEqual(p.scope_coach_scratch(x,fixture,events),x)
  self.assertTrue(p.cfp_team_projection({'event_id':fixture['id'],'player_id':'4685201'})['availability_uncertain'])
  self.assertNotIn('availability_uncertain',p.cfp_team_projection({'event_id':fixture['id'],'player_id':'4429022'}))

class FootballAvailabilityRegression(unittest.TestCase):
 def test_confirmed_sunday_inactives_override_stale_report_for_one_game_only(self):
  cases=[
   ('NFL:401873117','8','4429795','Jahmyr Gibbs','https://www.detroitlions.com/news/inactives-lions-vs-titans-moore-gibbs-wagner'),
   ('NFL:401873111','3','4259545',"D'Andre Swift",'https://www.windycitygridiron.com/chicago-bears-game-information/129563/bears-dolphins-inactives-dandre-swift-is-out-kyler-gordon-is-in'),
  ]
  for eid,tid,pid,name,source in cases:
   with self.subTest(player=name):
    stale={'team_id':tid,'player_id':pid,'player':name,'position':'RB','status':'Questionable'}
    fixture={'id':eid,'home':{'id':tid},'away':{'id':'99'}}
    [inactive]=p.reconcile_football_availability({},fixture,{},[stale])
    self.assertTrue(p.unavailable(inactive['status']))
    self.assertEqual(inactive['event_id'],eid)
    self.assertEqual(inactive['source_url'],source)
    later={**fixture,'id':'NFL:401873126'}
    self.assertEqual(p.reconcile_football_availability({},later,{},[stale]),[stale])

 def test_confirmed_release_marks_prior_starter_and_revises_team_prior(self):
  fixture={'id':'NFL:401873083','sport':'NFL','start':'2026-11-27T20:00Z',
           'home':{'id':'23','name':'Steelers'},'away':{'id':'7','name':'Broncos'}}
  events={};boxes={}
  for day in range(14,18):
   eid=f'NFL:{day}'
   events[eid]={'id':eid,'sport':'NFL','start':f'2026-11-{day}T20:00Z','final':True,'event':'Past game',
                'home':{'id':'23','name':'Steelers','score':30},'away':{'id':'7','name':'Broncos','score':20}}
   boxes[eid]=[{'team_id':'23','player_id':'8439','stats':{'Pass attempts':32}}]
  defense={'team_id':'23','player_id':'def','player':'Defensive player','position':'LB','status':'Inactive'}
  rows=p.reconcile_football_availability(events,fixture,boxes,[defense])
  effects=p.injury_impact(events,fixture,boxes,rows)
  self.assertEqual(effects['home']['confirmed_qb']['player'],'Mason Rudolph')
  self.assertEqual(effects['home']['players'][0]['status'],'Inactive')
  self.assertIsNone(effects['home']['players'][0]['points'])
  self.assertLess(effects['home']['points'],0)
  self.assertGreater(effects['home']['uncertainty'],0)
  baseline=p.team_factors(events,fixture,'home')[0]
  fixture['availability_impact']=effects
  self.assertLess(p.team_factors(events,fixture,'home')[0],baseline)


class PairedTotalLearningRegression(unittest.TestCase):
 def test_half_point_totals_keep_complementary_forecasts_and_prices(self):
  for sport,line,over,prices,offset in (
   ('NCAAB',142.5,.53858,(-110,-110),-.0153275),
   ('EPL',2.5,.45109,(-110,-115),.005647),
   ('NCAAF',59.5,.53818,(-110,-110),.014852384615384616),
   ('NCAAF',43.5,.60454,(-110,-110),.014852384615384616),
   ('NCAAF',44.5,.64769,(-105,-115),.014852384615384616),
   ('NCAAF',43.5,.66303,(-110,-110),.014852384615384616),
   ('NCAAF',60.5,.51762,(-108,-112),.0217911363636364),
   ('NFL',51.5,.41233,(-110,-110),-.01738805)):

   with self.subTest(sport=sport):
    rule={sport+'|Total':{'conditional_probability_offset':offset}}
    rows=[]
    for side,win,odds in zip(('Over','Under'),(over,1-over),prices):
     row={'sport':sport,'market':'Total','side':side,'line':line,'odds':odds,
          'probability':win,'fair_odds':p.fair(win),'expected_roi_pct':round((win*p.dec(odds)-1)*100,2)}
     before=dict(row)
     p.ai_record.apply(row,rule)
     self.assertEqual(row,{**before,'raw_ai_probability':win,'learning_offset':0.})
     rows.append(row)
    self.assertAlmostEqual(sum(row['probability'] for row in rows),1.)
    self.assertNotIn('push_probability',rows[0])
    if sport=='NCAAB':self.assertEqual(rows[0]['expected_roi_pct'],2.82)

 def test_other_markets_and_whole_point_totals_keep_existing_path(self):
  for market,line in (('Total',143),('1st half total',70.5),('Points',20.5)):
   row={'sport':'NCAAB','market':market,'side':'Over','line':line,'probability':.54,'odds':-110}
   p.ai_record.apply(row,{'NCAAB|'+market:{'conditional_probability_offset':-.01}})
   self.assertAlmostEqual(row['probability'],.53)

 def test_college_football_noncomplementary_markets_keep_existing_path(self):
  # Guard only no-push half-point team totals, not pushes, props or spreads.
  for sport,market,line,push,player in (
   ('NCAAF','Total',59,0.03,None),
   ('NCAAF','Total',59.5,0.01,None),
   ('NCAAF','Total',59.5,0,'player'),
   ('NCAAF','Spread',4.5,0,None),
   ('NFL','Total',59,0.03,None),('NFL','Spread',4.5,0,None)):
   with self.subTest(sport=sport,market=market,line=line,push=push,player=player):
    row={'sport':sport,'market':market,'side':'Over','line':line,
         'probability':.54,'push_probability':push,'player_id':player,'odds':-110}
    p.ai_record.apply(row,{sport+'|'+market:{'conditional_probability_offset':.01}})
    self.assertAlmostEqual(row['probability'],.54+.01*(1-push))
    self.assertEqual(row['push_probability'],push)
    self.assertEqual(row['odds'],-110)

 def test_fiesta_overlay_cannot_promote_negative_return_total(self):
  prob=.51762;odds=-108
  row={'sport':'NCAAF','market':'Total','line':60.5,'side':'Over','sample':10,'odds':odds,
       'probability':prob,'fair_odds':p.fair(prob),'expected_roi_pct':round((prob*p.dec(odds)-1)*100,2)}
  self.assertLess(row['expected_roi_pct'],0)
  self.assertGreater((prob+.0217911363636364)*p.dec(odds)-1,0)
  p.ai_record.apply(row,{'NCAAF|Total':{'conditional_probability_offset':.0217911363636364}})
  self.assertEqual(p.ai_record.choose([row]),[])
  self.assertEqual(row['odds'],-108)
  self.assertEqual(row['line'],60.5)

class LegacySoccerMoneylineRegression(unittest.TestCase):
 def test_quoted_three_way_market_remains_visible_without_two_way_model(self):
  fixture={'id':'EPL:401879205','sport':'EPL','event':'Tottenham at Hull','start':'2026-12-14T20:00Z',
           'day':'2026-12-14','source_url':'https://example.com',
           'home':{'id':'1','name':'Hull'},'away':{'id':'2','name':'Tottenham'},
           'odds':[{'provider':{'name':'DraftKings'},'moneyline':{
            k:{'close':{'odds':v}} for k,v in [('home',340),('draw',265),('away',-120)]}}]}
  quotes=p.soccer_prices(fixture['odds'])
  self.assertEqual([(q['side'],q['odds']) for q in quotes['lines']],[('home',340),('draw',265),('away',-120)])
  self.assertNotIn('Moneyline',{r['market'] for r in p.team_rows({},fixture,[])})
  self.assertIn('Spread',{r['market'] for r in p.team_rows({},fixture,[])})
  self.assertNotIn('Moneyline',{r['market'] for r in p.team_rows({},{**fixture,'sport':'MLS'},[])})
  self.assertIn('Moneyline',{r['market'] for r in p.team_rows({},{**fixture,'sport':'NBA'},[])})
 def test_hold_unknown_legacy_settlement_only(self):
  tie={'id':'EPL:401878743','sport':'EPL','final':True,'status':'Full Time','home':{'score':0},'away':{'score':0}}
  saved={'event_id':tie['id'],'sport':'EPL','market':'Moneyline','side':'home','odds':-120,
         'sample':10,'expected_roi_pct':15}
  self.assertIsNone(p.settle(saved,tie,{}))
  self.assertFalse(p.ai_record.supported(saved))
  self.assertEqual(p.settle(saved,{**tie,'sport':p.UCL},{}),0)
  self.assertEqual(p.settle(saved,{**tie,'sport':'NFL'},{}),'push')

class SoccerHalftimeRegression(unittest.TestCase):
 def test_parse_completed_half_and_grade_without_full_time_leakage(self):
  comp={'status':{'type':{'completed':True,'name':'STATUS_FULL_TIME'}},
        'competitors':[{'homeAway':'home','score':'2','linescores':[{'displayValue':'0'},{'displayValue':'2'}]},
                       {'homeAway':'away','score':'2','linescores':[{'displayValue':'1'},{'displayValue':'1'}]}]}
  half=p.verified_soccer_half(comp)
  self.assertEqual(half,{'home':0,'away':1})
  match={'id':'EPL:a','final':True,'soccer_halftime':half}
  lean={'market':p.SOCCER_HALF,'line':1.5,'side':'Under'}
  self.assertEqual(p.settle(lean,match,{}),1)
  self.assertEqual(p.actual_value(lean,match,{}),1)
  self.assertIsNone(p.settle(lean,{'id':'EPL:a','final':True},{}))
  comp['competitors'][0]['score']='3'
  self.assertIsNone(p.verified_soccer_half(comp))

 def test_sides_and_thresholds_use_one_consistent_distribution(self):
  upcoming={'id':'EPL:new','sport':'EPL','event':'Away at Home','start':'2026-12-02T20:00Z','day':'2026-12-02',
            'home':{'id':'h','name':'Home'},'away':{'id':'a','name':'Away'},'source_url':'https://www.espn.com'}
  past={}
  for day in range(1,6):
   g={**upcoming,'id':str(day),'start':f'2026-11-{day:02d}T20:00Z','final':True,'soccer_halftime':{'home':0,'away':1}}
   past[g['id']]=g
  rows=p.soccer_half_rows(past,upcoming)
  self.assertEqual(len(rows),4)
  self.assertAlmostEqual(rows[0]['probability']+rows[1]['probability'],1)
  self.assertGreater(rows[0]['probability'],rows[2]['probability'])
  self.assertIsNone(rows[0]['odds'])
  selected=p.ai_record.choose(rows)
  self.assertEqual(len(selected),1)
  self.assertTrue(selected[0]['soccer_half_lean'])


class SoccerPlayerPropsRegression(unittest.TestCase):
 def test_confirmed_xi_overrides_start_history_and_box_data_grades_both_markets(self):
  start=(p.NOW+dt.timedelta(hours=2)).isoformat()
  future={'id':'MLS:next','sport':'MLS','event':'Away at Home','start':start,'day':p.TODAY.isoformat(),
   'home':{'id':'h','name':'Home'},'away':{'id':'a','name':'Away'},'source_url':'https://www.espn.com'}
  def member(pid,starter,goals,sot):
   return {'starter':starter,'athlete':{'id':pid,'displayName':pid},'stats':[
    {'name':'appearances','value':1},{'name':'totalGoals','value':goals},{'name':'shotsOnTarget','value':sot}]}
  events={};boxes={}
  for days in range(1,7):
   g={**future,'id':f'MLS:{days}','final':True,'start':(p.NOW-dt.timedelta(days=days)).isoformat(),
    'home':{'id':'h','name':'Home','score':2},'away':{'id':'a','name':'Away','score':0}}
   events[g['id']]=g
   boxes[g['id']]=p.parse_box({'rosters':[{'team':{'id':'h'},'roster':[
    member('starter',True,0,2),member('bench',True,1,3),member('sub',False,0,0)]}]},g)
  future['soccer_lineups']={'h':['starter']}
  rows=p.soccer_prop_rows(events,future,boxes,[])
  self.assertEqual({x['player_id'] for x in rows},{'starter'})
  self.assertEqual({x['market'] for x in rows},set(p.SOCCER_PROPS))
  self.assertTrue(all(x['odds'] is None and x['soccer_price_floor']>=-110 for x in rows))
  for row in rows:
   self.assertEqual(p.settle(row,events['MLS:1'],boxes),int(row['market']=='Shots on target'))

class FootballRushingRegression(unittest.TestCase):
 def parse(self, sport, labels, values):
  def group(name, labels, values):
   return {'name':name,'labels':labels,'athletes':[{'athlete':{'id':'1','displayName':'Runner'},'stats':values}]}
  payload={'boxscore':{'players':[{'team':{'id':'h'},'statistics':[
   group('rushing',labels,values),group('passing',['C/ATT','YDS'],['3/7','90']),
   group('receiving',['REC','YDS'],['4','20']),group('fumbles',['REC'],['1'])]}]}}
  return p.parse_box(payload,{'sport':sport,'id':'g','start':'2026-11-01T17:00Z','source_url':''})

 def test_nfl_college_carries_and_receiving_are_distinct(self):
  for sport,carries in [('NFL',17),('NCAAF',15)]:
   with self.subTest(sport=sport):
    rows=self.parse(sport,['CAR','YDS'],[str(carries),'90'])
    stats=rows[0]['stats']
    self.assertEqual(stats['Carries']+stats['Receptions'],carries+4)
    self.assertEqual(stats['Pass attempts'],7)
    self.assertEqual(stats['Receptions'],4)
    self.assertTrue(p.rushing_complete(rows))

 def test_carries_alias_preserves_zero_and_rejects_missing_counts(self):
  self.assertEqual(self.parse('NFL',['CAR','ATT','YDS'],['0','9','0'])[0]['stats']['Carries'],0)
  self.assertEqual(self.parse('NFL',['ATT','YDS'],['9','20'])[0]['stats']['Carries'],9)
  self.assertFalse(p.rushing_complete(self.parse('NFL',['YDS'],['90'])))
  self.assertIn(6,p.FOOTBALL_RECEPTION_SCHEMAS)
  self.assertIn(p.FOOTBALL_BOX_SCHEMA,p.FOOTBALL_RECEPTION_SCHEMAS)

class CurrentQuotedCardRegression(unittest.TestCase):
 def test_current_cards_keep_threshold_and_quote_together_and_preserve_results(self):
  import copy
  def row(eid,sport,market,side,line,odds,qualified=True,roi=4):
   return dict(event_id=eid,sport=sport,market=market,side=side,line=line,odds=odds,
    qualified=qualified,expected_roi_pct=roi,probability=.55,sample=12,flags=[],bookmaker='DraftKings')
  nh='NCAAB:NewHaven';villa='EPL:AstonVilla';kings='NHL:Kings';nba='NBA:Knicks';other='MLB:control'
  old=[row(nh,'NCAAB','Spread','away',38.5,-114),row(nh,'NCAAB','Total','Over',139.5,-111),
       row(villa,'EPL','Spread','home',.5,-190),row(kings,'NHL','Moneyline','home',None,-102),
       row(nba,'NBA','Moneyline','home',None,133),row(other,'MLB','Moneyline','home',None,110)]
  snapshot=copy.deepcopy(old)
  current={nh:[row(nh,'NCAAB','Spread','away',37.5,-107),row(nh,'NCAAB','Total','Over',140.5,-109,False)],
    villa:[row(villa,'EPL','Spread','home',-.5,135,False,20)],
    kings:[row(kings,'NHL','Moneyline','home',None,102)],nba:[row(nba,'NBA','Moneyline','home',None,179)]}
  fixtures=[dict(id=e,sport=rows[0]['sport']) for e,rows in current.items()]+[dict(id=other,sport='MLB')]
  choices={f['id']:p.current_ai_choices(f,current[f['id']]) for f in fixtures if f['id'] in current}
  live=p.active_ai_selections(fixtures,old,choices,set())
  self.assertEqual({(r['market'],r['line'],r['odds']) for r in live[nh]},
    {('Spread',37.5,-107)})
  both=p.current_ai_choices(fixtures[0],[current[nh][0],{**current[nh][1],'qualified':True}])
  self.assertIn(('Total',140.5,-109),{(r['market'],r['line'],r['odds']) for r in both})
  self.assertEqual(live[villa],[])
  self.assertEqual(live[kings][0]['odds'],102)
  self.assertEqual(live[nba][0]['odds'],179)
  self.assertEqual(live[other],[old[-1]])
  self.assertEqual(p.active_ai_selections(fixtures,old,{},set())[nh],[])
  self.assertEqual(old,snapshot)
  hold={**current[nh][0],'availability_uncertain':True}
  self.assertEqual(p.current_ai_choices(fixtures[0],[hold]),[])

class NeutralCourtRegression(unittest.TestCase):
 def test_explicit_neutral_site_keeps_market_sides_without_home_court(self):
  raw={'id':'cup','name':'Away at Home','date':'2026-12-12T01:00Z','competitions':[{
   'neutralSite':True,'competitors':[{'id':'bos','homeAway':'home','team':{'displayName':'Boston'}},
      {'id':'sas','homeAway':'away','team':{'displayName':'San Antonio'}}]}]}
  neutral=p.event(raw,'NBA')
  self.assertEqual((neutral['home']['id'],neutral['away']['id']),('bos','sas'))
  self.assertTrue(neutral['neutral_site'])
  self.assertTrue(p.uses_current_ai(neutral))
  both=lambda e: [p.team_factors({},e,s) for s in ('home','away')]
  h,a=both(neutral)
  self.assertEqual((h[1]['venue_adjustment'],a[1]['venue_adjustment']),(0,0))
  for flag in (False,None,'false'):
   raw['competitions'][0]['neutralSite']=flag
   home=p.event(raw,'NBA')
   self.assertTrue(p.uses_current_ai(home))
   ph,pa=both(home)
   self.assertEqual((ph[1]['venue_adjustment'],pa[1]['venue_adjustment']),(1.5,-1.5))
   self.assertAlmostEqual(h[0]+a[0],ph[0]+pa[0])
   self.assertAlmostEqual((ph[0]-pa[0])-(h[0]-a[0]),3)

class CrossSportTrialRegression(unittest.TestCase):
 def test_pairs_reconcile_no_push_and_preserve_quote_identity(self):
  for sport in ('NBA','NCAAB','NFL','NCAAF','EPL','NHL','MLS'):
   for market,sides,lines in [('Spread',('home','away'),(-4.5,4.5)),('Total',('Over','Under'),(42.5,42.5))]:
    base={'event_id':'test','sport':sport,'market':market,'sd':9,'bookmaker':'DraftKings','odds_updated':'time','qualified':True}
    a={**base,'side':sides[0],'line':lines[0],'raw_probability':.55,'probability':.56,'odds':-120}
    b={**base,'side':sides[1],'line':lines[1],'raw_probability':.45,'probability':.47,'odds':100}
    for row in (a,b):p.ai_record.apply(row,{sport+'|'+market:{'conditional_probability_offset':.02}})
    p.ai_record.reconcile_team_pairs([a,b])
    self.assertAlmostEqual(a['probability']+b['probability'],1)
    self.assertAlmostEqual(a['market_no_vig_probability']+b['market_no_vig_probability'],1)
    self.assertEqual((a['odds'],b['odds']),(-120,100))
    self.assertEqual((a['line'],b['line']),lines)
    self.assertAlmostEqual(a['expected_roi_pct'],round(100*(a['probability']*p.dec(-120)-1),2))
    self.assertEqual(a['fair_odds'],p.fair(a['probability']))
    self.assertFalse(a['qualified'])
 def test_unmatched_or_push_market_is_not_reconciled(self):
  a={'event_id':'test','sport':'NFL','market':'Spread','side':'home','line':-4.5,'raw_probability':.55,'probability':.56,'sd':9,'odds':-110,'bookmaker':'A','odds_updated':'time'}
  b={**a,'side':'away','line':4.5,'raw_probability':.45,'probability':.47}
  for change in ({'line':5.5},{'bookmaker':'B'},{'odds_updated':'other'},{'push_probability':.1},{'player_id':'x'}):
   rows=[dict(a),{**b,**change}];before=[dict(x) for x in rows]
   p.ai_record.reconcile_team_pairs(rows)
   self.assertEqual(rows,before)
 def test_strength_training_excludes_same_day_and_future(self):
  import team_challenger as t
  def g(day):
   return {'id':day,'sport':'NBA','final':True,'start':day+'T12:00Z','home':{'id':'h','score':120},'away':{'id':'a','score':100}}
  events={x:g(x) for x in ('2026-12-28','2026-12-29','2026-12-30')}
  self.assertEqual([r[0] for r in t.results(events,'NBA','2026-12-29')],['2026-12-28'])
  self.assertIsNone(t.score(t.fit(t.results(events,'NBA','2026-12-29'),'NBA'),events['2026-12-29']))
 def test_team_shadow_preserves_first_pregame_snapshot_and_scores(self):
  import team_trial as t
  config={**t.CONFIG,'start':'2026-12-01T00:00:00+00:00','end':'2027-01-01T00:00:00+00:00','review':'2027-01-03T00:00:00+00:00'}
  fixture={'id':'x','sport':'NBA','start':'2026-12-22T20:00Z','home':{'id':'h'},'away':{'id':'a'}}
  ctx={'games':10,'blend':109,'venue_adjustment':1}
  total={'market':'Total','side':'Over','projection':220,'line':221.5,'sd':20,'probability':.47,'odds':-110,'paired_probability':True,'market_no_vig_probability':.5,'context':{'home':ctx,'away':ctx}}
  spread={**total,'market':'Spread','side':'home','line':-2.5,'projection':0}
  cache={};now=t.stamp('2026-12-22T10:00Z')
  with patch.object(t.strength,'fit',return_value={}),patch.object(t.strength,'score',return_value=(115,109)):
   ledger=t.record(cache,{},[fixture],{'x':[total,spread]},{},{},now,config)
   self.assertEqual(len(ledger),1);frozen=ledger['x']['markets']['total']['challenger']
   self.assertEqual(ledger['x']['markets']['total']['champion'],220)
   total['projection']=300
   self.assertEqual(t.record(cache,{},[fixture],{'x':[total,spread]},{},{},now,config)['x']['markets']['total']['challenger'],frozen)
   self.assertEqual(t.evaluate(ledger,{},now,config)['rows'],[])
   finished={**fixture,'final':True,'home':{'score':120},'away':{'score':110}}
   result=t.evaluate(ledger,{'x':finished},t.stamp('2026-12-23T00:00Z'),config)
   self.assertEqual(len(result['rows']),2)
   self.assertTrue(all(x['settled']==1 and x['priced']==1 for x in result['rows']))
   self.assertTrue(all(x['status']=='Collecting prospective results' for x in result['rows']))
 def test_incomplete_football_boxes_cannot_infer_volume(self):
  import volume_challenger as v
  game={'id':'x','sport':'NFL','final':True,'home':{'id':'h'},'away':{'id':'a'}}
  rows=[{'team_id':s,'stats':{'Pass attempts':35,'Carries':25}} for s in ('h','a')]
  self.assertEqual(v.measurements({'x':game},{'x':rows},{'x':6}),{})
  self.assertEqual(v.measurements({'x':game},{'x':rows},{'x':8}),{'x':(60,60)})

class NewYearBowlAvailabilityRegression(unittest.TestCase):
 def fixture(self,e,h,a):
  return {'id':e,'sport':'NCAAF','home':{'id':h},'away':{'id':a}}
 def test_reliaquest_texas_and_liberty_confirmed_absences_fixture_scoped(self):
  for e,h,a,expected in (
    (p.RELIA_FIXTURE,'57','158',{'5083370','5125593','5295811','5271234','4870978'}),
    (p.TEXAS_BOWL_FIXTURE,'142','239',{'5295723'}),
    (p.LIBERTY_FIXTURE,'99','66',{'5079420','5114311'})):
   g=self.fixture(e,h,a)
   known={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   for pid in expected:
    self.assertEqual(known[pid]['status'],'Out')
    self.assertTrue(p.football_projection_blocked(known[pid]['status']))
   self.assertEqual(p.reconcile_football_availability({},dict(g,id='NCAAF:later'),{},[]),[])
 def test_first_responder_qb_and_roster_uncertainty(self):
  g=self.fixture(p.RESPONDER_FIXTURE,'2348','235')
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
  for pid in ('5165807','5150998','5296376','5218381','5121453','5184630'):
   self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
   self.assertFalse(p.unavailable(rows[pid]['status']))
  self.assertEqual(g['confirmed_qb']['235']['player_id'],'5079548')
  self.assertNotIn('2348',g['confirmed_qb'])
  self.assertTrue(p.cfp_workload_unconfirmed(g,'235','5079548'))
  for pid in (None,'5165807','5150998','5079548'):
   self.assertTrue(p.cfp_team_projection({'event_id':g['id'],'player_id':pid})['availability_uncertain'])
  self.assertTrue(p.cfp_team_projection({'event_id':p.LIBERTY_FIXTURE,'player_id':'5078810'})['availability_uncertain'])
  self.assertFalse(p.cfp_team_projection({'event_id':'NCAAF:later','player_id':'5078810'}).get('availability_uncertain',False))

 def test_weekend_holds_and_eagles_ir_are_scoped(self):
  scenarios=[
   (p.SF_PHI_FIXTURE,'NFL','21','25',{'3929630','4360698','4567123','4432777'},set()),
   (p.CITRUS_FIXTURE,'NCAAF','201','275',set(),{'5080703','5141386','4878109'}),
   (p.RESPONDER_FIXTURE,'NCAAF','235','2348',set(),{'5079354','5220352'}),
   (p.ARIZONA_FIXTURE,'NCAAF','195','2449',set(),{'5228762','5228015','5154224'})]
  for eid,sport,h,a,absent,pending in scenarios:
   g={'id':eid,'sport':sport,'home':{'id':h},'away':{'id':a}}
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   for pid in absent:self.assertTrue(p.unavailable(rows[pid]['status']))
   for pid in pending:
    self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
    self.assertFalse(p.unavailable(rows[pid]['status']))
   self.assertTrue(p.cfp_team_projection({'event_id':eid})['availability_uncertain'])
   self.assertFalse(p.reconcile_football_availability({},dict(g,id=sport+':later'),{},[]))
  for eid,tid,pid in ((p.SF_PHI_FIXTURE,'21','4685201'),(p.SF_PHI_FIXTURE,'21','4879250'),(p.ARIZONA_FIXTURE,'195','5244755'),(p.RESPONDER_FIXTURE,'2348','5215381')):
   self.assertTrue(p.cfp_workload_unconfirmed({'id':eid},tid,pid))
   self.assertFalse(p.cfp_workload_unconfirmed({'id':'later'},tid,pid))


 def test_january_one_cotton_and_sunday_qb_roles(self):
  g=self.fixture(p.COTTON_FIXTURE,'87','2294')
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
  for pid in ('5126570','5146845'):
   self.assertEqual(rows[pid]['status'],'Not listed')
  self.assertEqual(rows['5159080']['status'],'Game Time Decision')
  self.assertTrue(p.football_projection_blocked(rows['5159080']['status']))
  self.assertEqual(rows['5093886']['status'],'Out')
  self.assertEqual(rows['5093886']['detail'],p.COTTON_FINAL)
  for eid,tid,pid,other in ((p.NYG_DAL_FIXTURE,'19',p.NYG_DAL_QB,'6'),(p.NE_DEN_FIXTURE,'17','4240391','7')):
   g={'id':eid,'sport':'NFL','home':{'id':tid},'away':{'id':other}}
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   self.assertFalse(p.unavailable(rows[pid]['status']))
   self.assertTrue(p.cfp_workload_unconfirmed(g,tid,pid))
   self.assertTrue(p.cfp_team_projection({'event_id':eid})['availability_uncertain'])
   self.assertFalse(p.cfp_workload_unconfirmed(dict(g,id='NFL:later'),tid,pid))
   if eid==p.NYG_DAL_FIXTURE:self.assertEqual(g['confirmed_qb'][tid]['player_id'],pid)
   else:self.assertFalse(g.get('confirmed_qb'))


 def test_peach_bowl_final_and_georgia_roster_evidence(self):
  g={'id':p.PEACH_FIXTURE,'sport':'NCAAF','home':{'id':'61'},'away':{'id':'252'},'roster_ids':['other']}
  players=('4685578','5172095','5141671','5141756','5077226','5105269','5297763','5141749','5290851')
  stale=[{'event_id':g['id'],'team_id':'61','player_id':pid,'player':'Player','status':p.ROSTER_UNVERIFIED} for pid in players]
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},stale)}
  for pid in players:
   self.assertEqual(rows[pid]['status'],'Not listed')
   self.assertTrue(p.player_roster_eligible(g,'61',pid))
   self.assertEqual(rows[pid]['source_url'],p.GEORGIA_ROSTER)
  for pid in ('5092203','5130407','5139139'):
   self.assertEqual(rows[pid]['status'],'Out')
   self.assertEqual(rows[pid]['detail'],p.PEACH_FINAL)
  # Membership alone must not erase any genuine injury status.
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[dict(stale[0],status='Out')])}
  self.assertEqual(rows['4685578']['status'],'Out')
  self.assertFalse(p.football_roster_verified(dict(g,id='NCAAF:later'),'61','4685578'))


 def test_rose_final_and_jets_qb_workload_scope(self):
  g=self.fixture(p.ROSE_FIXTURE,'154','251')
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
  self.assertEqual(rows['4919036']['status'],'Not listed')
  self.assertEqual(rows['5290775']['status'],'Out')
  self.assertEqual(rows['4919036']['source_url'],p.ROSE_REPORT)
  stale=[dict(rows['4919036'],status='Out')]
  self.assertEqual({r['player_id']:r for r in p.reconcile_football_availability({},g,{},stale)}['4919036']['status'],'Not listed')
  g={'id':p.NYJ_MIN_FIXTURE,'sport':'NFL','home':{'id':'20'},'away':{'id':'16'}}
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
  self.assertEqual(rows['15864']['status'],'Questionable')
  self.assertEqual(rows['4685413']['status'],'Not listed')
  self.assertFalse(g.get('confirmed_qb'))
  for pid in p.NYJ_MIN_QBS:
   self.assertFalse(p.unavailable(rows[pid]['status']))
   self.assertTrue(p.cfp_workload_unconfirmed(g,'20',pid))
   self.assertFalse(p.cfp_workload_unconfirmed(dict(g,id='NFL:later'),'20',pid))
  self.assertTrue(p.cfp_team_projection({'event_id':g['id']})['availability_uncertain'])


 def test_jan2_jaguars_final_inactives_are_fixture_scoped(self):
  g={'id':'NFL:401873160','sport':'NFL','home':{'id':'30'},'away':{'id':'28'}}
  rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
  for pid in ('3919512','4911851','4432773','4836472','4431463','4612298'):
   self.assertEqual(rows[pid]['status'],'Inactive')
   self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
  self.assertEqual(rows['4685415']['status'],'Active')
  self.assertEqual(rows['4240610']['status'],'Active')
  self.assertFalse(p.reconcile_football_availability({},dict(g,id='NFL:later'),{},[]))


 def test_jan2_bowl_roster_evidence_and_backup_scope(self):
  for eid,tid,other,ids in (
   (p.ROSE_FIXTURE,'251','154',('5218633','5141757')),
   (p.ARIZONA_FIXTURE,'2449','195',('5228002',)),
   (p.RESPONDER_FIXTURE,'2348','235',('4431484','5265463'))):
   g=self.fixture(eid,tid,other)
   g['roster_ids']=['other']
   stale=[{'event_id':eid,'team_id':tid,'player_id':pid,'player':'Player','status':p.ROSTER_UNVERIFIED} for pid in ids]
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},stale)}
   for pid in ids:
    self.assertEqual(rows[pid]['status'],'Not listed')
    self.assertTrue(p.player_roster_eligible(g,tid,pid))
    self.assertFalse(p.football_roster_verified(dict(g,id='NCAAF:later'),tid,pid))
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[dict(stale[0],status='Out')])}
   self.assertEqual(rows[ids[0]]['status'],'Out')
  g=self.fixture(p.ARIZONA_FIXTURE,'2449','195')
  self.assertTrue(p.cfp_workload_unconfirmed(g,'2449','5297927'))
  self.assertFalse(p.cfp_workload_unconfirmed(dict(g,id='NCAAF:later'),'2449','5297927'))
  self.assertFalse(p.cfp_workload_unconfirmed(g,'195','5297927'))


 def test_first_responder_and_arizona_receiver_holds_are_fixture_scoped(self):
  for eid,home,away,ids in (
   (p.RESPONDER_FIXTURE,'2348','235',('5382992','4685517','5224217')),
   (p.ARIZONA_FIXTURE,'195','2449',('5228764',))):
   g=self.fixture(eid,home,away)
   rows={r['player_id']:r for r in p.reconcile_football_availability({},g,{},[])}
   for pid in ids:
    self.assertEqual(rows[pid]['status'],p.BOWL_AVAIL_UNCONFIRMED)
    self.assertTrue(p.football_projection_blocked(rows[pid]['status']))
    self.assertFalse(p.unavailable(rows[pid]['status']))
   self.assertFalse(p.reconcile_football_availability({},dict(g,id='NCAAF:later'),{},[]))
