"""A bounded dispute check retains strict evidence and requires manual review."""
import copy
import os
import sys
import tempfile
import types
from unittest.mock import patch
import numpy as np

sys.path.insert(0, '.')
os.environ.update(PEAKCUT_DATA=tempfile.mkdtemp(prefix='pc-adjudication-'), DATABASE_URL='', PEAKCUT_FETCH_MODEL='0')
from studio import ai, brain, causal, posting


def check(name, condition):
    assert condition, name
    print('PASS ' + name)


lines = [
    {'s': 0, 'e': 12, 'text': 'У меня появилась задача, которую надо было решить.', 'loud': False},
    {'s': 13, 'e': 25, 'text': 'Оказалось, проблему уже решил помощник.', 'loud': False},
    {'s': 26, 'e': 38, 'text': 'Я засмеялся, и мы спокойно закончили работу.', 'loud': False},
]
pick = {'result_summary': 'Помощник решил проблему.', 'setup_line': 0, 'payoff_line': 2,
        'end_line': 2, 'kind': 'event'}
conflict = {'result_summary': 'Помощник решил проблему.', 'result_line': 1,
            'state': 'finished_event', 'standalone': True, 'quality_tier': 'good'}
answer = {'result_summary': 'Помощник действительно решил проблему.',
          'kind': 'valid_outcome', 'result_line': 1}
proposal = causal.resolve(pick, lines, 15, 60)
check('the original strict gate still rejects proof before the primary payoff',
      causal.verification_quote(conflict, proposal) is None and not causal.approved(conflict, proposal=proposal))
check('a grounded finished disagreement is eligible for one focused check',
      causal.adjudication_candidate(conflict, proposal) == 1)
check('a confirming answer resolves only to the exact recorded disputed line',
      causal.adjudication_quote(answer, conflict, proposal) == lines[1]['text'])
for bad in [dict(answer, kind=kind, result_line=-1) for kind in ('advertisement', 'unfinished', 'unclear')] + [
        dict(answer, result_line=value) for value in (0, 2, -1, 999, True, '1')] + [dict(answer, result_summary='')]:
    check('a different or invalid proof cannot bypass the strict gate ' + repr(bad),
          causal.adjudication_quote(bad, conflict, proposal) is None)
for change in ({'standalone': False}, {'standalone': 'true'}, {'state': 'advert'}, {'state': 'unfinished'},
               {'quality_tier': 'weak'}, {'result_line': 0}, {'result_line': 2}, {'result_line': 999},
               {'result_line': True}, {'result_line': '1'}):
    check('unqualified or non-disputed evidence adds no adjudication ' + repr(change),
          causal.adjudication_candidate(dict(conflict, **change), proposal) is None)
for field in ('setup_line', 'payoff_line', 'end_line', 'payoff_relative', 'end_relative'):
    check('boolean IDs remain invalid ' + field,
          causal.adjudication_candidate(conflict, dict(proposal, **{field: True})) is None)
for field in ('payoff_line', 'end_line'):
    check('source IDs must agree with excerpt IDs ' + field,
          causal.adjudication_candidate(conflict, dict(proposal, **{field: 999})) is None)
broken = copy.deepcopy(proposal)
broken['source_lines'][1]['source_line'] = 999
check('a malformed source mapping cannot provide proof', causal.adjudication_candidate(conflict, broken) is None)
prompt = causal.adjudication_prompt(proposal, 1)
check('the dispute request sees both anonymous anchors and the recorded excerpt',
      'Метка A — строка [1]' in prompt and 'метка B — строка [2]' in prompt and all(l['text'] in prompt for l in lines))
check('adjudication explains first and rejects commercial claims as outcomes',
      list(causal.ADJUDICATE_SCHEMA['properties'])[0] == 'result_summary'
      and all(term in prompt for term in ('Цена', 'скидка', 'промокод', 'рекомендация купить', 'рекламная польза')))


def select(verifier, adjudicator=None, clock=(100, 100, 112, 126), audit=None):
    replies = [(pick, 'selector', 11), (verifier, 'verifier', 13)]
    if adjudicator is not None:
        replies.append((adjudicator, 'adjudicator', 17))
    times = iter(clock)
    with patch.object(ai, 'provider', return_value='ollama'), \
         patch.object(brain, 'ask_ai', side_effect=replies) as asked, \
         patch.object(brain, 'time', types.SimpleNamespace(monotonic=lambda: next(times))):
        result = brain._ask_selection('', lines, 15, 60, 'test', timeout=90, audit=audit)
    return result, asked.call_args_list


audit = {}
(clips, model, tokens), calls = select(conflict, answer, audit=audit)
check('all three stages use the original declining deadline',
      [call.kwargs['timeout'] for call in calls] == [90, 78, 64])
check('there is at most one one-shot dispute request', len(calls) == 3 and calls[2].kwargs['attempts'] == 1)
check('all stage tokens and actual model attribution survive', model == 'adjudicator' and tokens == 41
      and audit['selector_model'] == 'selector' and audit['verifier_model'] == 'verifier'
      and audit['adjudication_model'] == 'adjudicator' and audit['adjudication'] == answer)
check('accepted disputes require review and retain both exact anchors', clips[0].get('requires_review') is True
      and clips[0]['selection']['quote'] == lines[1]['text']
      and clips[0]['selection']['selector_payoff_quote'] == lines[2]['text'])
clean = brain._tidy(clips[0], 0, 38)
check('cleanup preserves the manual review requirement', clean.get('requires_review') is True)
with patch.object(posting, 'enqueue') as enqueue:
    posting.on_clip_ready({}, clean)
    check('a disputed suggestion never enters automatic publication', not enqueue.called)
times = iter([100, 100, 112, 126])
with patch.object(ai, 'provider', return_value='ollama'), \
     patch.object(brain, 'ask_ai', side_effect=[(pick, 's', 11), (conflict, 'v', 13), (answer, 'a', 17)]), \
     patch.object(brain, 'make_lines', return_value=lines), \
     patch.object(brain, 'time', types.SimpleNamespace(monotonic=lambda: next(times))):
    pipeline_clips, meta = brain.find_clips([], np.full(41, -40.0), 40, max_clips=1, log=lambda _: None)
check('video selection preserves the review flag and all stage usage',
      len(pipeline_clips) == 1 and pipeline_clips[0].get('requires_review') is True
      and meta['tokens'] == 41 and meta['model'] == 'a')
(strict, _, _), calls = select(dict(conflict, result_line=2))
check('strict agreement keeps the original two requests and review behavior',
      len(strict) == 1 and len(calls) == 2 and not strict[0].get('requires_review'))
for verifier in (dict(conflict, state='advert'), dict(conflict, quality_tier='weak'), dict(conflict, result_line=0)):
    (rejected, _, _), calls = select(verifier)
    check('a rejected non-dispute does not trigger a third request ' + repr(verifier), not rejected and len(calls) == 2)
(rejected, model, tokens), calls = select(conflict, dict(answer, kind='advertisement', result_line=-1))
check('adjudicated advertisements stay empty with their usage retained',
      rejected == [] and len(calls) == 3 and tokens == 41 and model == 'adjudicator')
times = iter([0, 0, 10, 91])
with patch.object(ai, 'provider', return_value='ollama'), \
     patch.object(brain, 'ask_ai', side_effect=[(pick, 's', 2), (conflict, 'v', 3)]) as asked, \
     patch.object(brain, 'time', types.SimpleNamespace(monotonic=lambda: next(times))):
    try:
        brain._ask_selection('', lines, 15, 60, 'test', timeout=90)
    except ai.httpx.TimeoutException:
        check('an expired shared budget never starts the adjudication request', asked.call_count == 2)
    else:
        raise AssertionError('an expired budget started another request')
print('ALL PASSED')
