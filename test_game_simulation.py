import datetime as dt
import unittest

import game_simulation as sim


class GameSimulationTest(unittest.TestCase):
    def test_score_pairs_frozen_and_graded_on_same_market_sample(self):
        now = dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc)
        start = (now + dt.timedelta(hours=1)).isoformat()
        fixture = {'id': 'upcoming', 'sport': 'NFL', 'start': start}
        past = {}
        for i in range(sim.MIN_REFERENCE):
            game = {'id': str(i), 'sport': 'NFL', 'final': True,
                    'start': (now - dt.timedelta(days=i+1)).isoformat(),
                    'home': {'score': 24.0}, 'away': {'score': 21.0}}
            past[game['id']] = game
        contexts = {side: {'games': 10, 'sd': 10} for side in ('home', 'away')}
        rows = {'upcoming': [
            {'market': 'Total', 'side': 'Over', 'line': 44.5, 'projection': 45,
             'probability': .6, 'context': contexts, 'market_no_vig_probability': .5},
            {'market': 'Spread', 'side': 'home', 'line': -3, 'projection': 3,
             'probability': .5},
        ]}
        cache = {}
        trial = sim.run(cache, past, [fixture], rows, now)
        self.assertEqual(trial['frozen_games'], 1)
        markets = trial['games']['upcoming']['markets']
        self.assertEqual(markets['Total']['win'], 1)
        self.assertEqual(markets['Spread']['push'], 1)

        rows['upcoming'][0].update(probability=.8)
        sim.run(cache, past, [fixture], rows, now + dt.timedelta(minutes=5))
        past['upcoming'] = {**fixture, 'final': True, 'home': {'score': 24.0}, 'away': {'score': 21.0}}
        trial = sim.run(cache, past, [fixture], rows, now + dt.timedelta(hours=5))
        graded = {r['market']: r for r in trial['results']}
        self.assertEqual(trial['games'], {})
        self.assertEqual(graded['Spread']['pushes'], 1)
        self.assertEqual(graded['Total']['quoted'], 1)
        self.assertAlmostEqual(graded['Total']['current']['brier'], .16)
        self.assertAlmostEqual(graded['Total']['market_no_vig']['brier'], .25)

    def test_moneyline_benchmark_exact_same_quote_and_no_live_mutation(self):
        now = sim.stamp('2027-01-02T04:01:00+00:00')
        fixture = {'id':'NFL:example','sport':'NFL','start':'2027-01-02T20:00Z'}
        seen = now.isoformat()
        base = {'event_id':fixture['id'],'sport':'NFL','market':'Moneyline','line':None,
                'price_kind':'Observed snapshot','bookmaker':'DraftKings',
                'observed_at':seen,'odds_updated':seen,'qualified':False}
        home = {**base,'side':'home','odds':-316,'probability':.68411,'fair_odds':-217}
        away = {**base,'side':'away','odds':256,'probability':.31589,'fair_odds':217}
        rows=[home,away];before=[dict(r) for r in rows]
        quote=sim.moneyline_market(fixture,rows,now)
        self.assertEqual(quote['home_no_vig'],.73004)
        self.assertEqual(quote['away_no_vig'],.26996)
        self.assertEqual(rows,before)
        for change in ({'bookmaker':'Other'},{'odds_updated':'other'},{'observed_at':'other'},
                       {'odds':None},{'price_kind':'Estimated'},{'line':.5},
                       {'event_id':'different'},{'availability_uncertain':True},{'sport':'EPL'}):
            self.assertIsNone(sim.moneyline_market(fixture,[home,{**away,**change}],now))
        self.assertIsNone(sim.moneyline_market(fixture,[home,away,{**away,'side':'draw'}],now))
        self.assertIsNone(sim.moneyline_market(fixture,rows,now+dt.timedelta(minutes=16)))
        self.assertIsNone(sim.moneyline_market({**fixture,'sport':'EPL'},rows,now))

    def test_moneyline_benchmark_does_not_backfill_and_ties_excluded(self):
        now=sim.stamp('2027-01-02T04:01:00+00:00')
        fixture={'id':'NFL:example','sport':'NFL','start':'2027-01-02T20:00Z'}
        past={}
        for i in range(sim.MIN_REFERENCE):
            eid=str(i)
            past[eid]={'id':eid,'sport':'NFL','final':True,
                       'start':(now-dt.timedelta(days=i+1)).isoformat(),
                       'home':{'score':24},'away':{'score':21}}
        contexts={side:{'games':10,'sd':10} for side in ('home','away')}
        base={'event_id':fixture['id'],'sport':'NFL','market':'Moneyline','line':None,
              'price_kind':'Observed snapshot','bookmaker':'DraftKings',
              'observed_at':now.isoformat(),'odds_updated':now.isoformat()}
        rows=[{'market':'Total','side':'Over','line':44.5,'projection':45,
               'probability':.6,'context':contexts},
              {'market':'Spread','side':'home','line':-3,'projection':3,'probability':.5},
              {**base,'side':'home','odds':-316,'probability':.68},
              {**base,'side':'away','odds':256,'probability':.32}]
        cache={}
        sim.run(cache,past,[fixture],{fixture['id']:rows[:3]},now)
        ledger=cache['game_simulation_trials'][sim.VERSION]
        self.assertIsNone(ledger[fixture['id']]['markets']['Moneyline']['market_no_vig'])
        trial=sim.run(cache,past,[fixture],{fixture['id']:rows},now+dt.timedelta(minutes=1))
        self.assertEqual(trial['games'][fixture['id']]['markets']['Moneyline']['market_no_vig'],.73004)
        self.assertIsNone(ledger[fixture['id']]['markets']['Moneyline']['market_no_vig'])
        cache={}
        trial=sim.run(cache,past,[fixture],{fixture['id']:rows},now)
        ledger=cache['game_simulation_trials'][sim.VERSION]
        self.assertEqual(ledger[fixture['id']]['markets']['Moneyline']['market_quote']['home_odds'],-316)
        past[fixture['id']]={**fixture,'final':True,'home':{'score':21},'away':{'score':21}}
        graded={r['market']:r for r in sim.evaluate(ledger,past,now+dt.timedelta(days=1))}
        self.assertEqual(graded['Moneyline']['pushes'],1)
        self.assertEqual(graded['Moneyline']['quoted'],0)
        past[fixture['id']]['home']['score']=24
        graded={r['market']:r for r in sim.evaluate(ledger,past,now+dt.timedelta(days=1))}
        self.assertEqual(graded['Moneyline']['quoted'],1)
        self.assertAlmostEqual(graded['Moneyline']['market_no_vig']['brier'],(1-.73004)**2)
