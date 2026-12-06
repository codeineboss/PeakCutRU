"""Quoted proof must not manufacture a different word or an invented result."""
import os
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, '.')


def check(name, condition):
    assert condition, name
    print('PASS ' + name)


def main(folder):
    os.environ['PEAKCUT_DATA'] = folder
    from studio import brain, scouting

    lines = [
        {'s': 0, 'e': 10, 'text': 'В этой попытке мы долго искали проход к комнате.', 'loud': False},
        {'s': 11, 'e': 24, 'text': 'Этот раунд нашёл мне только новые проблемы.', 'loud': False},
    ]
    item = {'setup_line': 0, 'payoff_line': 1, 'complete': True,
            'payoff_quote': 'Этот раунд наш', 'score': 95, 'category': 'clutch'}
    pick = lambda value, source=lines: brain._validate_ru_selection(
        {'has_moment': True, 'moments': [value]}, source, 15, 60)
    check('a truncated word cannot turn an unlucky round into a victory', not pick(item))
    check('an actually spoken full word remains valid', bool(pick(dict(item, payoff_quote='нашёл мне только новые проблемы'))))
    check('case and the ё/е spelling do not discard real evidence', bool(pick(dict(item, payoff_quote='НАШЕЛ мне только новые проблемы'))))

    crossed = [
        {'s': 0, 'e': 10, 'text': 'Мы вместе проверили все провода.', 'loud': False},
        {'s': 11, 'e': 20, 'text': 'Причиной сбоя оказался', 'loud': False},
        {'s': 21, 'e': 32, 'text': 'неисправный кабель питания. После замены всё заработало.', 'loud': False},
    ]
    good = dict(item, payoff_line=2, payoff_quote='Причиной сбоя оказался неисправный кабель питания', category='story')
    check('real proof can cross a caption line', bool(pick(good, crossed)))
    check('joining caption lines cannot fuse two unrelated partial words', not pick(dict(good, payoff_quote='оказалсянеисправный кабель'), crossed))
    check('future evidence cannot be supplied by an invented line', not pick(dict(good, payoff_line=3), crossed))
    check('an unrecorded reaction cannot extend a real result', not pick(dict(good, end_line=3), crossed))
    check('truthy strings do not prove completion', not pick(dict(good, complete='true'), crossed))
    check('boolean line IDs do not become caption line numbers', not pick(dict(good, setup_line=False), crossed))

    originals = [{'start': '0', 'end': '20', 'score': 80}, {'start': 30., 'end': 50., 'score': 80}]
    ranked = scouting.rank_candidates(originals, 2)
    check('old numeric clock strings can be ranked alongside numbers', [c['start'] for c in ranked] == [0., 30.])
    check('ranking does not rewrite the saved input candidates', originals[0]['start'] == '0')
    check('non-finite and backwards spans cannot become output clips', scouting.rank_candidates([
        {'start': float('inf'), 'end': 30, 'score': 99},
        {'start': 2, 'end': float('nan'), 'score': 99},
        {'start': 40, 'end': 10, 'score': 99},
    ], 3) == [])
    check('an ungrounded high-scoring story cannot bypass live corroboration', not scouting.standalone_without_reaction({
        'score': 99, 'selection': {'lane': 'talk', 'complete': True, 'quote': '',
                                'dimensions': {'insight': 99, 'context': 99}}}, 'talk'))

    from studio import jobs
    from studio import clip_editor
    source = Path(folder) / 'source.mp4'
    source.write_bytes(b'probe fixture')
    original = {'id': 'proof', 'start': 10., 'end': 40., 'score': 91, 'status': 'done', 'version': 1,
                'selection': {'verified': True, 'quote': 'Подтверждённый исходный момент'},
                'vision': {'status': 'checked', 'evidence': [{'at': 35., 'observation': 'Исходный кадр'}]},
                'reason': 'Причина выбора исходного момента', 'selection_source': 'vision',
                'boundary_quality': 'sampled', 'requires_review': True}
    clip = deepcopy(original)
    job = {'id': 'proof-edit', 'clips': [clip], 'dir': folder, 'source_path': str(source), 'duration': 80}
    with patch.dict(jobs._jobs, {'proof-edit': job}), patch.object(jobs, 'save'), patch.object(jobs._q, 'put'), \
            patch.object(clip_editor, 'duration', return_value=80):
        jobs.request_render(job['id'], clip['id'], {'start': 10., 'end': 40., 'style': jobs.DEFAULTS['style']})
        check('same bounds and style-only edits retain the original proof and rating',
              all(clip[k] == original[k] for k in ('selection', 'vision', 'reason', 'score')))
        before = deepcopy(clip)
        try:
            jobs.request_render(job['id'], clip['id'], {'end': 11.})
        except ValueError:
            pass
        else:
            raise AssertionError('invalid manual cut was accepted')
        check('a rejected manual cut does not discard valid proof', clip == before)
        new_id = jobs.copy_clip(job['id'], clip['id'], {'start': 20., 'end': 30.})
        edited = next(c for c in job['clips'] if c['id'] == new_id)
        check('a changed copy loses obsolete quotes, frames, reason and score',
              not any(k in edited for k in ('selection', 'vision', 'reason')) and edited['score'] == 0)
        check('a manual cut records its source and keeps the visual publishing guard',
              edited['selection_source'] == 'manual' and edited['boundary_quality'] == 'manual' and edited['requires_review'])
        check('editing a copy preserves the original clip evidence',
              all(clip[k] == original[k] for k in ('selection', 'vision', 'reason', 'score')))
        clip.update(src=str(source), src_offset=10., src_end=40.)
        before = deepcopy(clip)
        try:
            jobs.request_render(job['id'], clip['id'], {'start': 0., 'end': 80.})
        except ValueError:
            pass
        else:
            raise AssertionError('an explicit cut outside the retained piece was silently clamped')
        check('a rejected cut outside the saved piece retains the exact original proof and bounds', clip == before)
        jobs.request_render(job['id'], clip['id'], {'start': 20.})
        check('trimming an original clip also clears its obsolete proof and score',
              not any(k in clip for k in ('selection', 'vision', 'reason')) and clip['score'] == 0)
    print('ALL PASSED')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-scout-proof-') as folder:
        main(folder)
