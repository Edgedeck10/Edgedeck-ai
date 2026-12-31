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
