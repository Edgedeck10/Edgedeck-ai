"""Prospective NFL/NBA score simulation using paired historical final scores."""
import datetime as dt
import math
import random
from collections import defaultdict
from statistics import mean

SPORTS = {'NFL', 'NBA'}
SIDES = {'Moneyline': 'home', 'Spread': 'home', 'Total': 'Over'}
DRAWS = 8192
MIN_REFERENCE = 100
VERSION = 'paired-score-v1'
MONEYLINE_BENCHMARK_START = '2027-01-02T03:56:00+00:00'


def stamp(value):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00'))


def scores(game):
    pair = tuple(game.get(side, {}).get('score') for side in ('home', 'away'))
    return pair if all(isinstance(score, (int, float)) and score >= 0 and float(score).is_integer() for score in pair) else None


def margin(market, line, home, away):
    if market == 'Total':
        return home + away - line
    return home - away + (line or 0)


def moneyline_market(fixture, rows, now):
    """Observed two-way NFL/NBA price benchmark, conditional on no push.

    Annotation only: never change the model, prices, or frozen ledger entries.
    Require one home/away pair from this pregame snapshot, not a stale quote.
    """
    if fixture['sport'] not in SPORTS or now < stamp(MONEYLINE_BENCHMARK_START):
        return None
    quotes = [r for r in rows if r.get('market') == 'Moneyline' and not r.get('player_id')]
    if len(quotes) != 2 or {r.get('side') for r in quotes} != {'home', 'away'}:
        return None
    home = next(r for r in quotes if r['side']=='home')
    away = next(r for r in quotes if r['side']=='away')
    book, observed = home.get('bookmaker'), home.get('observed_at')
    if not book or not observed or any(
        r.get('sport') != fixture['sport'] or r.get('event_id') != fixture['id'] or
        r.get('line') is not None or r.get('availability_uncertain') or
        r.get('price_kind') != 'Observed snapshot' or r.get('bookmaker') != book or
        r.get('observed_at') != observed or r.get('odds_updated') != observed
        for r in quotes):
        return None
    try:
        seen = stamp(observed)
        if not now-dt.timedelta(minutes=15) <= seen <= now < stamp(fixture['start']):
            return None
    except (TypeError, ValueError, AttributeError):
        return None
    odds = [r.get('odds') for r in (home, away)]
    if not all(isinstance(o, (int,float)) and math.isfinite(o) and abs(o)>=100 for o in odds):
        return None
    implied = [-o/(-o+100) if o<0 else 100/(o+100) for o in odds]
    return {'home_no_vig': round(implied[0]/sum(implied),5),
            'away_no_vig': round(implied[1]/sum(implied),5),
            'bookmaker': book, 'observed_at': observed, 'home_odds': odds[0],
            'away_odds': odds[1], 'scope': 'No-vig, conditional on no tie/push'}


def run(cache, events, fixtures, by_event, now):
    ledger = cache.setdefault('game_simulation_trials', {}).setdefault(VERSION, {})
    references = defaultdict(list)
    for game in events.values():
        if game.get('sport') in SPORTS and game.get('final') and stamp(game['start']) < now:
            pair = scores(game)
            if pair is not None:
                references[game['sport']].append((game['start'], game['id'], pair))
    current = {}
    for fixture in fixtures:
        sport, eid = fixture['sport'], fixture['id']
        kickoff = stamp(fixture['start'])
        if sport not in SPORTS or kickoff <= now:
            continue
        rows = [r for r in by_event.get(eid, []) if not r.get('player_id')
                and not r.get('availability_uncertain') and SIDES.get(r['market']) == r['side']]
        total = next((r for r in rows if r['market'] == 'Total'), None)
        if not total:
            continue
        contexts = [total.get('context', {}).get(side, {}) for side in ('home', 'away')]
        if any(c.get('games', 0) < 8 or c.get('sd', 0) <= 0 for c in contexts):
            continue
        past = [pair for _, _, pair in sorted(references[sport])[-500:]]
        if len(past) < MIN_REFERENCE:
            continue
        spread = next((r for r in rows if r['market'] == 'Spread'), None)
        if not spread:
            continue
        # Reweight historical score pairs toward the matchup's projected scores.
        # Keeping each pair intact preserves discrete margins and shared scoring conditions.
        targets = ((total['projection'] + spread['projection']) / 2,
                   (total['projection'] - spread['projection']) / 2)
        widths = [max(c['sd'], 5) for c in contexts]
        weights = [math.exp(-.5 * sum(((x - y) / width) ** 2
                   for x, y, width in zip(pair, targets, widths))) for pair in past]
        if sum(weights) ** 2 < 30 * sum(w * w for w in weights) or not any(weights):
            continue
        sample = random.Random(f'{VERSION}:{eid}').choices(past, weights=weights, k=DRAWS)
        item = {'sport': sport, 'start': fixture['start'], 'as_of': now.isoformat(),
                'reference_games': len(past), 'home': round(mean(h for h, _ in sample), 1),
                'away': round(mean(a for _, a in sample), 1), 'markets': {}}
        moneyline_quote = moneyline_market(fixture, by_event.get(eid, []), now)
        for row in rows:
            market, line = row['market'], row['line']
            if market != 'Moneyline' and not isinstance(line, (int, float)):
                continue
            margins = [margin(market, line, *pair) for pair in sample]
            wins = sum(x > 0 for x in margins)
            pushes = margins.count(0)
            item['markets'][market] = {
                'line': line, 'win': wins / DRAWS, 'push': pushes / DRAWS,
                'simulation': (wins + .5) / (DRAWS - pushes + 1),
                'current': row['probability'], 'market_no_vig': row.get('market_no_vig_probability'),
            }
            if market == 'Moneyline' and moneyline_quote:
                item['markets'][market]['market_no_vig'] = moneyline_quote['home_no_vig']
                item['markets'][market]['market_quote'] = moneyline_quote
        current[eid] = item
        if kickoff - now <= dt.timedelta(hours=24):
            ledger.setdefault(eid, item)
    return {'version': VERSION, 'draws': DRAWS, 'games': current,
            'frozen_games': len(ledger), 'moneyline_benchmark_start': MONEYLINE_BENCHMARK_START,
            'results': evaluate(ledger, events, now)}


def evaluate(ledger, events, now):
    groups = defaultdict(list)
    for eid, forecast in ledger.items():
        game = events.get(eid, {})
        pair = scores(game) if game.get('final') and stamp(forecast['start']) < now else None
        for market, prediction in forecast['markets'].items():
            result = margin(market, prediction['line'], *pair) if pair is not None else None
            groups[forecast['sport'], market].append((prediction, result))
    output = []
    for (sport, market), rows in sorted(groups.items()):
        resolved = [(p, int(y > 0)) for p, y in rows if y is not None and y != 0]
        quoted = [(p, y) for p, y in resolved if p['market_no_vig'] is not None]
        output.append({
            'sport': sport, 'market': market, 'settled': len(resolved),
            'pushes': sum(y == 0 for _, y in rows), 'pending': sum(y is None for _, y in rows),
            'current': metrics(resolved, 'current'), 'simulation': metrics(resolved, 'simulation'),
            'quoted': len(quoted), 'quoted_current': metrics(quoted, 'current'),
            'quoted_simulation': metrics(quoted, 'simulation'), 'market_no_vig': metrics(quoted, 'market_no_vig'),
        })
    return output


def metrics(rows, field):
    if not rows:
        return {'brier': None, 'log_loss': None}
    pairs = [(max(.001, min(.999, p[field])), y) for p, y in rows]
    return {'brier': mean((p - y) ** 2 for p, y in pairs),
            'log_loss': mean(-math.log(p if y else 1 - p) for p, y in pairs)}
