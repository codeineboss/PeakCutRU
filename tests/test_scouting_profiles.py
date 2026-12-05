"""Profiles separate the kind of moment from the evidence needed to keep it."""
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, '.')
os.environ['PEAKCUT_DATA'] = tempfile.mkdtemp(prefix='pc-scouting-')
from studio import brain, scouting


def check(name, condition):
    assert condition, name
    print('PASS ' + name)


check('unknown saved profile safely falls back', scouting.normalize_profile('old-profile') == 'auto')
try:
    scouting.normalize_profile('old-profile', strict=True)
except ValueError:
    pass
else:
    raise AssertionError('unknown new profile was accepted')
check('talk rules do not demand loudness or a game result', 'Громкость, смех и активный чат не обязательны' in scouting.profile_rules('talk'))
check('mixed evaluates moments instead of guessing a whole-stream genre', 'Разные типы могут чередоваться' in scouting.profile_rules('mixed'))


def candidate(start, score, lane, dimensions=None):
    return {'start': start, 'end': start + 30, 'score': score,
            'selection': {'lane': lane, 'dimensions': dimensions or {}}}


quiet = candidate(0, 92, 'talk', {'event': 0, 'humor': 0, 'insight': 95, 'reaction': 0, 'context': 95})
check('irrelevant zero gameplay and reaction do not penalize a strong thought', scouting.rank_score(quiet, 'talk') == 92)
weak = candidate(50, 99, 'gameplay', {'event': 40, 'humor': 10, 'insight': 5, 'reaction': 30, 'context': 40})
check('high overall score cannot hide weak evidence', scouting.rank_score(weak, 'gaming') == 40)
incoherent = candidate(80, 99, 'gameplay', {'event': 100, 'context': 0})
check('a spectacular but incomprehensible fragment stays below the quality floor', scouting.rank_score(incoherent, 'gaming') == 20)
strong_game = candidate(50, 94, 'gameplay')
second_game = candidate(100, 93, 'gameplay')
near_talk = candidate(150, 92, 'talk')
chosen = scouting.rank_candidates([strong_game, second_game, near_talk], 2)
check('distinct kind wins only a near tie', chosen == [strong_game, near_talk])
far_talk = candidate(150, 60, 'talk')
check('diversity never forces a weak quota', scouting.rank_candidates([strong_game, second_game, far_talk], 2) == [strong_game, second_game])
check('a large containing clip cannot duplicate a shorter one', len(scouting.rank_candidates([candidate(0, 90, 'talk'), {'start': 10, 'end': 20, 'score': 91}], 2)) == 1)
check('invalid clocks are discarded', scouting.rank_candidates([{'start': float('nan'), 'end': 20}, {'start': 1, 'end': 0}], 2) == [])
check('zero quota returns nothing', scouting.rank_candidates([strong_game], 0) == [])

lines = [
    {'s': 0, 'e': 10, 'text': 'Меня спросили, почему я перестал покупать вещи в рассрочку.', 'loud': False},
    {'s': 11, 'e': 25, 'text': 'Я сравнивал ежемесячный платёж, а надо было сравнивать полную стоимость покупки.', 'loud': False},
    {'s': 26, 'e': 38, 'text': 'Теперь сначала считаю итоговую сумму и только потом решаю, нужна ли мне эта покупка.', 'loud': False},
]
item = {'setup_line': 0, 'payoff_line': 1, 'end_line': 2, 'complete': True,
        'payoff_quote': 'надо было сравнивать полную стоимость покупки', 'score': 91,
        'category': 'take', 'lane': 'talk',
        'dimensions': {'event': 0, 'humor': 0, 'insight': 95, 'reaction': 0, 'context': 90}}
prompts = []


def reply(prompt, schema=None, **kwargs):
    prompts.append((prompt, schema))
    return {'has_moment': True, 'moments': [item]}, 'test-model', 2


with patch.object(brain.ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=reply):
    clips, _, _ = brain._ask_selection('intro', lines, 15, 45, 'test', profile='talk')
check('a completed insight is a moment without a game payoff', len(clips) == 1)
check('first conclusion after the evidence is retained', clips[0]['end'] == 38)
tidy = brain._tidy(clips[0], clips[0]['start'], clips[0]['end'])
check('grounded evidence survives public clip cleanup', tidy['selection']['quote'] == item['payoff_quote'])
check('profile and independent dimensions survive cleanup', tidy['selection']['profile'] == 'talk' and tidy['selection']['dimensions']['insight'] == 95)
check('talk choice is told to the model', 'Разговоры и истории' in prompts[0][0])
check('model may identify the first reaction independently of the payoff', 'end_line' in prompts[0][1]['properties'])
check('a grounded quiet insight can stand alone without cheering', scouting.standalone_without_reaction(tidy, 'auto'))
check('explicit gaming keeps corroboration requirement', not scouting.standalone_without_reaction(tidy, 'gaming'))
check('old unstructured candidates do not bypass two judges', not scouting.standalone_without_reaction({'score': 99, 'category': 'take'}, 'talk'))
check('the conclusion cannot extend into unrecorded lines', not brain._validate_ru_selection({'has_moment': True, 'moments': [dict(item, end_line=99)]}, lines, 15, 45))
check('a fabricated quote cannot prove a completed thought', not brain._validate_ru_selection({'has_moment': True, 'moments': [dict(item, payoff_quote='Это не прозвучало в записи вообще')]}, lines, 15, 45))
check('unfinished content remains rejected in talk mode', not brain._validate_ru_selection({'has_moment': True, 'moments': [dict(item, complete=False)]}, lines, 15, 45))
print('ALL PASSED')
