"""Causal selection keeps recorded context and verifies content before accepting it.

Model responses here are stand-ins. Real-model diagnostic results are reported
separately; these checks cover orchestration, timing and abstention guarantees.
"""
import copy
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, '.')
os.environ.update(PEAKCUT_DATA=tempfile.mkdtemp(prefix='pc-causal-'), DATABASE_URL='', PEAKCUT_FETCH_MODEL='0')
from studio import ai, brain, causal, scouting


def check(name, good):
    assert good, name
    print('PASS ' + name)


lines = [
    {'s': 0, 'e': 8, 'text': 'Сегодня отвечаем на вопросы спокойно и без спешки.', 'loud': False},
    {'s': 10, 'e': 22, 'text': 'Я планировал каждую свободную минуту и к вечеру ничего не успевал.', 'loud': False},
    {'s': 24, 'e': 36, 'text': 'Потом я оставил треть дня свободной для непредвиденных дел.', 'loud': False},
    {'s': 38, 'e': 52, 'text': 'В итоге я успеваю больше и перестал считать отдых провалом.', 'loud': False},
    {'s': 54, 'e': 60, 'text': 'План должен учитывать живого человека, а не идеальную машину.', 'loud': False},
    {'s': 64, 'e': 72, 'text': 'Следующий вопрос сейчас найду в чате.', 'loud': False},
]
selection = {'kind': 'idea', 'setup_quote': 'Я планировал каждую свободную минуту',
             'payoff_quote': 'я успеваю больше и перестал считать отдых провалом',
             'ending_quote': 'План должен учитывать живого человека'}
verdict = {'result_quote': selection['payoff_quote'], 'state': 'finished_idea', 'standalone': True, 'quality_tier': 'good'}
original = copy.deepcopy(lines)
proposal = causal.resolve(selection, lines, 15, 60)
check('three exact quotes resolve to the recording clock', proposal['start'] == 0 and proposal['end'] == 60)
check('context is taken from a nearby recorded line, not invented padding', proposal['excerpt'].startswith(lines[0]['text']))
check('the later unrelated topic is excluded from the verification excerpt', 'Следующий вопрос' not in proposal['excerpt'])
check('resolving evidence never mutates source lines', lines == original)
check('NONE does not fabricate a candidate', causal.resolve(dict(selection, kind='none'), lines) is None)
check('a fabricated cause is rejected', causal.resolve(dict(selection, setup_quote='В записи этого совершенно не было'), lines) is None)
check('a fabricated ending is rejected', causal.resolve(dict(selection, ending_quote='И мы внезапно выиграли миллион рублей'), lines) is None)
check('a conclusion before the payoff cannot prove this event', causal.resolve(dict(selection, ending_quote=selection['setup_quote']), lines) is None)
check('truthy strings do not pass the independent referee', not causal.approved(dict(verdict, standalone='true')))
for state in ('unfinished', 'routine', 'advert', 'unclear', 'made-up'):
    check('a non-finished state stays excluded ' + state, not causal.approved(dict(verdict, state=state)))
check('weak normal clips are excluded', not causal.approved(dict(verdict, quality_tier='weak')))
check('explicit clip-anyway may retain a weak finished excerpt', causal.approved(dict(verdict, quality_tier='weak'), force=True))
check('clip-anyway still does not make an unfinished event complete', not causal.approved(dict(verdict, state='unfinished'), force=True))
check('unknown quality tiers are rejected', not causal.approved(dict(verdict, quality_tier='viral')))
check('a proved setup is never trimmed merely to fit a shorter quota', causal.resolve(selection, lines, 15, 25) is None)
check('an empty or too-short recording is not padded into the future', causal.resolve(selection, lines[:1], 15, 60) is None)
for clock in (float('nan'), float('inf'), True, -1):
    bad = copy.deepcopy(lines); bad[1]['s'] = clock
    check('invalid source clocks cannot create a clip ' + str(clock), causal.resolve(selection, bad) is None)
whole_word = [{'s': 0, 'e': 20, 'text': 'Этот раунд нашёл мне только новые проблемы.'}]
false_win = {'kind': 'event', 'setup_quote': 'Этот раунд нашёл мне', 'payoff_quote': 'Этот раунд наш', 'ending_quote': 'новые проблемы'}
check('a quote cannot turn part of a word into victory', causal.resolve(false_win, whole_word) is None)

check('the referee schema quotes evidence before committing to a state', list(causal.QUOTE_VERIFY_SCHEMA['properties'])[0] == 'result_quote')
check('a later exact result quote agrees with the selected payoff', causal.approved(verdict, proposal=proposal))
check('a setup-only quote cannot confirm the result despite a confident finished state', not causal.approved(dict(verdict, result_quote=selection['setup_quote']), proposal=proposal))
check('a proof outside the selected excerpt is refused', not causal.approved(dict(verdict, result_quote='Сегодня случилась совсем другая история'), proposal=proposal))
check('proof agreement still requires a finished state', not causal.approved(dict(verdict, state='unfinished'), proposal=proposal))
check('an empty proof cannot create a verified result', not causal.approved(dict(verdict, result_quote=''), proposal=proposal))
check('a damaged payoff anchor cannot approve earlier text', not causal.approved(verdict, proposal=dict(proposal, payoff_offset=True)))
check('an unknown payoff offset is not guessed from an intent quote', not causal.approved(verdict, proposal={k:v for k,v in proposal.items() if k != 'payoff_offset'}))
sub = dict(proposal, excerpt='Этот раунд нашёл новые проблемы. Потом результат стал понятен.', payoff_offset=0)
check('a verifier proof cannot match part of a word', not causal.approved(dict(verdict, result_quote='Этот раунд наш'), proposal=sub))
norm = {'kind':'idea', 'setup_quote':'Я всё время советовал друзьям без спроса', 'payoff_quote':'Нужно сначала спросить, нужна ли помощь', 'ending_quote':'Так помощь перестаёт быть навязыванием'}
norm_lines = [{'s':0,'e':12,'text':'Я всё время советовал друзьям без спроса.'}, {'s':13,'e':27,'text':'Нужно сначала спросить, нужна ли помощь.'}, {'s':28,'e':36,'text':'Так помощь перестаёт быть навязыванием.'}]
norm_proposal = causal.resolve(norm,norm_lines,15,60)
check('a normative finished insight is not rejected merely for the word нужно', causal.approved({'result_quote':norm['payoff_quote'],'state':'finished_idea','standalone':True,'quality_tier':'good'}, proposal=norm_proposal))

prompts, budgets = [], []

def answer(prompt, schema, **kwargs):
    prompts.append((prompt, schema)); budgets.append(kwargs.get('timeout'))
    return (selection if len(prompts) == 1 else verdict), 'test-model', 3

with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=answer), \
        patch.object(brain.time, 'monotonic', side_effect=[100, 100, 130]):
    clips, model, tokens = brain._ask_selection('Untrusted title is not a source result', lines, 15, 60, 'test', timeout=90, profile='talk')
check('selector and independent referee use the same total deadline', budgets == [90, 60])
check('verification receives only the recorded selected excerpt', 'Следующий вопрос' not in prompts[1][0] and 'claimed' not in prompts[1][0])
check('a verified thought is accepted without invented dimension scores', len(clips) == 1 and clips[0]['selection']['dimensions'] == {})
check('coarse tier is explicit rather than a calibrated probability', clips[0]['score'] == 80 and clips[0]['selection']['quality_tier'] == 'good')
check('both model calls and token counts are preserved', model == 'test-model' and tokens == 6)
check('independent content verification is saved with all three anchors', all(clips[0]['selection'].get(k) for k in ('quote', 'setup_quote', 'ending_quote', 'semantic_state', 'verified')))
check('verified quiet content does not require a noisy audience even in gaming mode', scouting.standalone_without_reaction(clips[0], 'gaming'))
check('the legacy gaming corroboration requirement remains for old unverified scores', not scouting.standalone_without_reaction({'selection': {'complete': True, 'quote': 'Здесь есть старая цитата', 'lane': 'talk', 'dimensions': {'insight': 95, 'context': 95}}}, 'gaming'))
clean = brain._tidy(clips[0], clips[0]['start'], clips[0]['end'])
check('public clip cleanup preserves the actual verified state', clean['selection']['verified'] and clean['selection']['semantic_state'] == 'finished_idea')
check('the final evidence is the independently checked quote and retains the selector anchor', clean['selection']['quote'] == verdict['result_quote'] and clean['selection']['selector_payoff_quote'] == selection['payoff_quote'])

# A setup can contain harmless conversational filler. Public headings describe
# the concrete selected event; a later generic referee reaction is only proof.
metadata_lines = [
    {'s': 0, 'e': 10, 'text': 'Сейчас отвечу на вопрос и расскажу, что произошло вчера.', 'loud': False},
    {'s': 12, 'e': 25, 'text': 'Я поменял расшатанный штатив перед съёмкой и закрепил камеру.', 'loud': False},
    {'s': 27, 'e': 42, 'text': 'Крепление выдержало удар, и камера больше не падала.', 'loud': False},
    {'s': 44, 'e': 55, 'text': 'Вот теперь можно спокойно продолжать запись.', 'loud': False},
]
metadata_pick = {'kind': 'event', 'setup_quote': metadata_lines[0]['text'],
                 'payoff_quote': metadata_lines[2]['text'], 'ending_quote': metadata_lines[3]['text']}
metadata_verdict = {'result_quote': metadata_lines[3]['text'], 'state': 'finished_event',
                    'standalone': True, 'quality_tier': 'good'}
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai',
        side_effect=[(metadata_pick, 'm', 2), (metadata_verdict, 'm', 2)]):
    metadata_clip = brain._ask_selection('', metadata_lines, 15, 60, 'test')[0][0]
check('the title names the selected central event rather than opening filler', metadata_clip['title'] == metadata_pick['payoff_quote'])
check('a generic later verifier reaction does not replace the event title', metadata_clip['title'] != metadata_verdict['result_quote'])
check('description preserves both the central event and independent result evidence', metadata_pick['payoff_quote'] in metadata_clip['description'] and metadata_verdict['result_quote'] in metadata_clip['description'])
check('all original anchors and the independent proof remain available', metadata_clip['selection']['setup_quote'] == metadata_pick['setup_quote'] and metadata_clip['selection']['selector_payoff_quote'] == metadata_pick['payoff_quote'] and metadata_clip['selection']['quote'] == metadata_verdict['result_quote'])
long_heading_source = 'Крепление выдержало сильный удар и камера осталась целой после неожиданного столкновения со стойкой освещения'
short_heading = brain._source_heading(long_heading_source)
prefix = short_heading.removesuffix('…')
check('long headings end on a whole recorded word within seventy characters', len(short_heading) <= 70 and long_heading_source.startswith(prefix) and (len(prefix) == len(long_heading_source) or long_heading_source[len(prefix)].isspace()))
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=[
        (metadata_pick, 'm', 2), (dict(metadata_verdict, result_quote=metadata_pick['payoff_quote']), 'm', 2)]):
    deduplicated = brain._ask_selection('', metadata_lines, 15, 60, 'test')[0][0]
check('identical primary and referee evidence is not repeated in the description', deduplicated['description'].count(metadata_pick['payoff_quote']) == 1)

for change in ({'state': 'unfinished'}, {'standalone': False}, {'quality_tier': 'weak'}):
    replies = [(selection, 'm', 2), ({**verdict, **change}, 'm', 2)]
    with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=replies):
        rejected = brain._ask_selection('', lines, 15, 60, 'test', profile='auto')[0]
    check('independent rejection cannot become an automatic clip ' + str(change), not rejected)

with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', return_value=(selection, 'm', 2)) as ask, \
        patch.object(brain.time, 'monotonic', side_effect=[100, 100, 191]):
    try:
        brain._ask_selection('', lines, 15, 60, 'test', timeout=90)
    except ai.httpx.TimeoutException:
        check('expired joint budget does not start the second call', ask.call_count == 1)
    else:
        raise AssertionError('verification started after the shared deadline')

with patch.object(brain.config, 'ai_ready', return_value=True), patch.object(ai, 'models', return_value=['test']), \
        patch.object(ai, 'call', side_effect=ai.AIError('HTTP 429 slow down')) as call, patch.object(brain.time, 'sleep') as sleep:
    try:
        brain.ask_ai('test', timeout=30, attempts=1)
    except RuntimeError:
        pass
    check('one-shot local stages do not multiply their deadline through retries', call.call_count == 1 and not sleep.called)


def checks(module):
    lines = [
        {'s': 0, 'e': 12, 'text': 'Я хотел проверить крепление лампы перед съёмкой.'},
        {'s': 13, 'e': 25, 'text': 'После лёгкого толчка крепление выдержало нагрузку и лампа осталась на месте.'},
        {'s': 26, 'e': 35, 'text': 'Теперь можно спокойно продолжать запись без опасений.'},
    ]
    original = copy.deepcopy(lines)
    selected = {'kind': 'event', 'setup_quote': lines[0]['text'],
                'payoff_quote': 'крепление выдержало нагрузку и лампа осталась на месте',
                'ending_quote': lines[1]['text']}
    proposal = module.resolve(selected, lines, 15, 60)
    assert proposal and proposal['start'] == 0 and proposal['end'] == 25
    print('PASS a whole-sentence ending containing the payoff is accepted')
    extended = module.resolve(dict(selected, ending_quote=lines[1]['text'] + ' ' + lines[2]['text']), lines, 15, 60)
    assert extended and extended['end'] == 35
    print('PASS a wider ending retains the following recorded conclusion')
    assert module.resolve(dict(selected, ending_quote=lines[0]['text']), lines, 15, 60) is None
    print('PASS an earlier disjoint quote is still rejected as a backwards ending')
    assert module.resolve(dict(selected, setup_quote=lines[2]['text'], ending_quote=lines[2]['text']), lines, 15, 60) is None
    print('PASS a setup after the payoff still cannot create an episode')
    assert module.resolve(dict(selected, ending_quote='Ничего подобного в записи не произносилось'), lines, 15, 60) is None
    print('PASS a fabricated ending is still rejected')
    assert module.resolve(selected, lines, 15, 20) is None
    print('PASS a wider ending does not permit trimming a proved cause to fit')
    verdict = {'result_quote': selected['payoff_quote'], 'state': 'finished_event', 'standalone': True, 'quality_tier': 'good'}
    assert module.approved(verdict, proposal=proposal)
    assert not module.approved(dict(verdict, result_quote=selected['setup_quote']), proposal=proposal)
    print('PASS verifier evidence still has to concern the payoff rather than setup')
    assert lines == original
    print('PASS quote resolution leaves recorded text and clocks unchanged')


checks(causal)
def checks_indices(causal, brain, ai, check):
    import copy
    from unittest.mock import patch
    lines = [
        {'s': 0, 'e': 8, 'text': 'Сейчас расскажу, почему запись внезапно прервалась.'},
        {'s': 10, 'e': 22, 'text': 'Вчера расшаталось крепление камеры, и я сменил штатив.'},
        {'s': 24, 'e': 38, 'text': 'Новое крепление выдержало удар, и камера осталась целой.'},
        {'s': 40, 'e': 49, 'text': 'Теперь запись продолжается без прежней проблемы.'},
        {'s': 54, 'e': 62, 'text': 'Давайте теперь посмотрим прогноз погоды на завтра.'},
    ]
    for line in lines:
        line['loud'] = False
    pick = {'payoff_line': 2, 'setup_line': 1, 'end_line': 3, 'kind': 'event'}
    verdict = {'result_line': 2, 'state': 'finished_event', 'standalone': True, 'quality_tier': 'good'}
    original = copy.deepcopy(lines)
    proposal = causal.resolve(pick, lines, 15, 60)
    check('hybrid protocol explains the result before choosing recorded anchors', list(causal.SELECT_SCHEMA['properties'])[0] == 'result_summary' and list(causal.VERIFY_SCHEMA['properties'])[0] == 'result_summary')
    check('index anchors derive all three quotes from actual recorded lines', all(proposal[key] == lines[index]['text'] for key, index in [('setup_quote', 1), ('payoff_quote', 2), ('ending_quote', 3)]))
    check('index clocks cover the full ending and one close context line', proposal['start'] == 0 and proposal['end'] == 49)
    check('index resolver never mutates source data', lines == original)
    check('independent index proof is the actual recorded line', causal.verification_quote(verdict, proposal) == lines[2]['text'] and causal.approved(verdict, proposal=proposal))
    check('the next unrelated line is absent from the verifier', 'прогноз погоды' not in causal.verify_prompt(proposal))
    for field in ('setup_line', 'payoff_line', 'end_line'):
        for value in (True, 1.0, '1', -1, 999, None):
            check('strict recorded index rejects ' + field + '=' + repr(value), causal.resolve(dict(pick, **{field: value}), lines) is None)
    check('reversed cause and payoff indices cannot create a candidate', causal.resolve(dict(pick, setup_line=3), lines) is None)
    check('an ending before the payoff cannot create a candidate', causal.resolve(dict(pick, end_line=1), lines) is None)
    check('a selected event is not trimmed to fit the duration quota', causal.resolve(pick, lines, 15, 25) is None)
    check('an unrecorded future cannot supply the minimum duration', causal.resolve({'payoff_line': 0, 'setup_line': 0, 'end_line': 0, 'kind': 'event'}, lines[:1], 15, 60) is None)
    for value in (True, 2.0, '2', -1, 1, 4, 999, None):
        check('referee result must be a real integer after payoff within span ' + repr(value), not causal.approved(dict(verdict, result_line=value), proposal=proposal))
    check('a finished index label cannot override an unfinished state', not causal.approved(dict(verdict, state='unfinished'), proposal=proposal))
    # With no preceding context included, the verifier sees newly numbered
    # excerpt lines, while the proposal retains original source IDs for audit.
    later = [{**line, 's': line['s'] + 100, 'e': line['e'] + 100} for line in lines]
    later[1]['s'] = 120
    shifted = causal.resolve(pick, later, 15, 60)
    check('excerpt numbering starts at zero independently of source numbering', shifted['source_lines'][0]['line'] == 0 and shifted['source_lines'][0]['source_line'] == 1 and shifted['payoff_relative'] == 1)
    check('relative referee line resolves back to its full original proof', causal.verification_quote(dict(verdict, result_line=1), shifted) == lines[2]['text'])
    check('primary prompt exposes source clocks for duration decisions', '(24–38 сек.)' in causal.select_prompt(lines))
    audit, budgets, prompts = {}, [], []
    def response(prompt, schema, **kwargs):
        prompts.append(prompt); budgets.append(kwargs['timeout'])
        return (pick if len(prompts) == 1 else verdict), 'mock-index-model', 2
    with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=response), patch.object(brain.time, 'monotonic', side_effect=[100, 100, 125]):
        clips, model, tokens = brain._ask_selection('', lines, 15, 60, 'test', timeout=90, audit=audit)
    check('index stages share one decreasing total deadline', budgets == [90, 65])
    check('production orchestration accepts local index evidence and metadata', len(clips) == 1 and clips[0]['title'] == lines[2]['text'] and clips[0]['selection']['quote'] == lines[2]['text'])
    check('index audits retain original selector and referee responses', audit['raw'] == pick and audit['verification'] == verdict and audit['protocol'] == 'causal_summary_lines_v4' and tokens == 4)
    with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', return_value=(pick, 'm', 2)) as ask, patch.object(brain.time, 'monotonic', side_effect=[100, 100, 191]):
        try:
            brain._ask_selection('', lines, 15, 60, 'test', timeout=90)
        except ai.httpx.TimeoutException:
            check('index stages never start a referee after budget expiry', ask.call_count == 1)
        else:
            raise AssertionError('index referee started after deadline')

checks_indices(causal, brain, ai, check)

# A factual explanation may aid a compact model, but only recorded indices
# can supply public metadata and proof; generated prose has no authority.
context_lines = [{'s': i * 5, 'e': i * 5 + 4, 'text': f'Настоящая записанная строка номер {i}.'} for i in range(6)]
context_pick = {'result_summary': 'Выдуманный выигрыш миллиона рублей', 'setup_line': 3, 'payoff_line': 4, 'end_line': 5, 'kind': 'event'}
context_proposal = causal.resolve(context_pick, context_lines, 15, 60)
check('context includes two close caption lines and stops before a third', context_proposal['start'] == 5 and context_proposal['end'] == 29)
check('generated result summaries never become source proof or captions', 'миллиона' not in context_proposal['excerpt'] and context_proposal['payoff_quote'] == context_lines[4]['text'])
context_verdict = {'result_summary': 'Выдуманный выигрыш миллиона рублей', 'result_line': 3, 'state': 'unfinished', 'standalone': True, 'quality_tier': 'strong'}
check('a confident summary cannot override an unfinished independent verdict', not causal.approved(context_verdict, proposal=context_proposal))
gapped = copy.deepcopy(context_lines); gapped[3]['s'] = 18
check('context does not cross a long unrecorded gap', causal.resolve(context_pick, gapped, 10, 60)['start'] == 18)


# Boundary repair is bounded separately from semantic verification. An invalid
# first answer cannot loosen the user's length or turn source text into a clock.
repair_lines = [{'s': i * 10, 'e': i * 10 + 8, 'text': f'Реальная строка рассказа номер {i}.', 'loud': False} for i in range(7)]
invalid_span = {'result_summary': 'Законченный рассказ', 'setup_line': 0, 'payoff_line': 4, 'end_line': 6, 'kind': 'event'}
valid_span = dict(invalid_span, setup_line=1)
repair_verdict = {'result_summary': 'Есть итог', 'result_line': 4, 'state': 'finished_event', 'standalone': True, 'quality_tier': 'good'}
repair_audit, repair_budgets = {}, []
def repair_answer(prompt, schema, **kwargs):
    repair_budgets.append(kwargs['timeout'])
    return ([invalid_span, valid_span, repair_verdict][len(repair_budgets) - 1], 'repair-model', 2)
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', side_effect=repair_answer) as asked, patch.object(brain.time, 'monotonic', side_effect=[100, 100, 120, 145]):
    repaired_clips, _, repair_tokens = brain._ask_selection('', repair_lines, 15, 60, 'test', timeout=120, audit=repair_audit)
check('one invalid span receives one bounded repair then independent verification', len(repaired_clips) == 1 and asked.call_count == 3 and repair_tokens == 6)
check('repair and referee consume the same decreasing original deadline', repair_budgets == [120, 100, 75])
check('repair audit preserves rejected output and concrete validation failure', repair_audit['rejected_proposal'] == invalid_span and repair_audit['repair'] == valid_span and '68.00' in repair_audit['validation_error'])
check('repair does not relax user max length', repaired_clips[0]['end'] - repaired_clips[0]['start'] <= 60)
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', return_value=(invalid_span, 'm', 2)) as asked:
    failed_repair = brain._ask_selection('', repair_lines, 15, 60, 'test', timeout=120)[0]
check('a second invalid selector answer is final and cannot loop', not failed_repair and asked.call_count == 2)
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', return_value=({'kind': 'none', 'setup_line': -1, 'payoff_line': -1, 'end_line': -1}, 'm', 2)) as asked:
    no_moment = brain._ask_selection('', repair_lines, 15, 60, 'test', timeout=120)[0]
check('a valid no-moment decision never forces a repair or filler clip', not no_moment and asked.call_count == 1)
with patch.object(ai, 'provider', return_value='ollama'), patch.object(brain, 'ask_ai', return_value=(invalid_span, 'm', 2)) as asked, patch.object(brain.time, 'monotonic', side_effect=[100, 100, 221]):
    try:
        brain._ask_selection('', repair_lines, 15, 60, 'test', timeout=120)
    except ai.httpx.TimeoutException:
        check('an expired deadline prevents even the bounded repair call', asked.call_count == 1)
    else:
        raise AssertionError('repair began after deadline')

print('ALL PASSED')
