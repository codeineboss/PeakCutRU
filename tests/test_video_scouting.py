"""Video orchestration checks; model answers and media are explicit stand-ins."""
import copy
import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, '.')


def check(name, condition):
    assert condition, name
    print('PASS ' + name)


def rejected(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL='', PEAKCUT_PROFILE='ru',
                      PEAKCUT_AI_PROVIDER='ollama', PEAKCUT_FETCH_MODEL='0', PEAKCUT_UPDATE_CHECK='0')
    from studio import auth, brain, config, creators, ctx, db, jobs, media, preview, transcribe, video_scouting, vision

    def job(mode='auto'):
        return {'options': {'content_profile': 'mixed', 'vision_mode': mode,
                            'max_clips': 2, 'min_len': 15, 'max_len': 60}}

    def clip(start=110, end=140, score=88):
        return {'start': start, 'end': end, 'score': score, 'title': 'Реальная история',
                'hook': 'История', 'reason': 'Основание по расшифровке', 'category': 'story'}

    def visual(start=100, end=160):
        return {'status': 'checked', 'reason': 'Виден законченный игровой эпизод.', 'tokens': 17,
                'event': True, 'complete': True, 'confidence': 90, 'salience': 88,
                'category': 'fail', 'reject': False, 'window_start': start, 'window_end': end,
                'start': start + 10, 'end': end - 5,
                'evidence': [{'frame': 0, 'at': start, 'observation': 'Персонаж приближается к краю.'},
                             {'frame': 5, 'at': end - .1, 'observation': 'Персонаж падает с края.'}]}

    sources, cleaned = [], []
    source_path = Path(folder) / 'stand-in.mp4'
    source_path.write_bytes(b'Not real media: no decoding or inference in this test.')

    @contextmanager
    def source(a, b, timeout=None):
        sources.append((a, b))
        try:
            yield source_path, 100
        finally:
            cleaned.append((a, b))

    original = clip()
    with patch.object(vision, 'available') as available, patch.object(vision, 'analyse') as analyse:
        pool, report = video_scouting.review(job('off'), [original], [], [], 100, 160, source)
        check('off mode never loads a model or requests a preview', not available.called and not analyse.called and not sources)
        check('off mode preserves candidates and reports that no image was checked', pool == [original] and report['vision_status'] == 'off')

    with patch.object(vision, 'available', return_value=False), patch.object(vision, 'analyse') as analyse:
        pool, report = video_scouting.review(job(), [original], [], [], 100, 160, source)
        check('non-local or unavailable vision never requests source images', not sources and not analyse.called)
        check('unavailable vision preserves the transcript choice honestly', pool == [original] and report['vision_status'] == 'unavailable')

    with patch.object(vision, 'available', return_value=True), \
            patch.object(config, 'SCOUT_VISION_VIDEO_BUDGET', 0), \
            patch.object(vision, 'analyse') as analyse:
        pool, report = video_scouting.review(job(), [original], [], [], 100, 160, source)
        check('zero image budget performs no inference or preview fetch', not analyse.called and not sources)
        check('zero budget keeps text candidates and records exhaustion', pool[0]['start'] == original['start'] and report.get('budget_exhausted'))

    with patch.object(vision, 'available', return_value=True), \
            patch.object(vision, 'plan_windows', return_value=[(100, 160)]), \
            patch.object(vision, 'analyse', return_value=visual()) as analyse:
        pool, report = video_scouting.review(job(), [], [], [], 100, 160, source)
        check('a visual-only candidate can be discovered without any speech candidate', len(pool) == 1 and pool[0]['selection_source'] == 'vision')
        check('visual discovery retains approximate-boundary disclosure and proof', pool[0]['boundary_quality'] == 'sampled' and len(pool[0]['vision']['evidence']) == 2)
        check('source offset and empty transcript reach the image analyser unchanged', analyse.call_args.kwargs['source_offset'] == 100 and analyse.call_args.kwargs['words'] == [])
        check('temporary source scope is closed after the image call', sources == cleaned)
        check('discovery report distinguishes image checks from generated candidates', report['vision_checked'] == 1 and report['visual_candidates'] == 1 and report['tokens'] == 17)

    sources.clear(); cleaned.clear()
    veto = {'status': 'checked', 'reason': 'На всех кадрах рекламная заставка.', 'reject': True, 'tokens': 3}
    with patch.object(vision, 'available', return_value=True), patch.object(vision, 'plan_windows', return_value=[]), \
            patch.object(vision, 'analyse', return_value=veto):
        pool, report = video_scouting.review(job(), [original], [], [], 100, 160, source)
        check('a verified all-frame rejection removes the actual returned candidate', pool == [] and report['vision_checked'] == 1)
        check('veto does not mutate input candidates or strand a preview scope', original == clip() and sources == cleaned)

    for status in ('timeout', 'error'):
        sources.clear(); cleaned.clear()
        failure = {'status': status, 'reason': 'Проверка не завершена.', 'tokens': 0, 'reject': True}
        with patch.object(vision, 'available', return_value=True), patch.object(vision, 'plan_windows', return_value=[]), \
                patch.object(vision, 'analyse', return_value=failure):
            pool, report = video_scouting.review(job(), [original], [], [], 100, 160, source)
            check(status + ' cannot reject a transcript candidate even if a stray rejection field remains', len(pool) == 1 and pool[0]['score'] == 88)
            check(status + ' is shown honestly without claiming a checked frame', report['vision_status'] == status and report['vision_checked'] == 0 and 'прервана' in report['note'])
            check(status + ' still closes temporary preview scope', sources == cleaned)

    with patch.object(vision, 'available', return_value=True), patch.object(vision, 'plan_windows', return_value=[]), \
            patch.object(vision, 'analyse', return_value=visual()):
        pool, report = video_scouting.review(job(), [original], [], [], 100, 160, source)
        check('positive visual corroboration reaches the returned candidate', pool[0]['score'] == 91 and pool[0]['vision']['status'] == 'checked')
        check('image review cannot move proven transcript boundaries', (pool[0]['start'], pool[0]['end']) == (110, 140))

    @contextmanager
    def missing_source(a, b, timeout=None):
        raise OSError('fixture preview refused')
        yield

    with patch.object(vision, 'available', return_value=True), patch.object(vision, 'plan_windows', return_value=[]), \
            patch.object(vision, 'analyse') as analyse:
        pool, report = video_scouting.review(job(), [original], [], [], 100, 160, missing_source)
        check('a refused preview preserves the text candidate without inference', len(pool) == 1 and not analyse.called and report['vision_status'] == 'error')

    check('job options accept the five declared profiles and three image modes', all(
        jobs.clean_options({'content_profile': p, 'vision_mode': m}) == {'content_profile': p, 'vision_mode': m}
        for p in ('auto', 'gaming', 'talk', 'humor', 'mixed') for m in ('off', 'auto', 'on')))
    check('unknown new profile and image modes are rejected instead of silently changing intent',
          rejected(lambda: jobs.clean_options({'content_profile': 'anything'})) and rejected(lambda: jobs.clean_options({'vision_mode': 'cloud'})))

    db.init()
    try:
        with ctx.as_user(auth.local_user().id):
            creator = creators.create({'name': 'Тестовый канал', 'content_profile': 'talk', 'vision_mode': 'off'})
            inherited = jobs.create({'type': 'file', 'name': 'Сохранённые настройки'}, {}, enqueue=False, creator=creator['id'])
            check('new videos inherit streamer content and image preferences', inherited['options']['content_profile'] == 'talk' and inherited['options']['vision_mode'] == 'off')
            overridden = jobs.create({'type': 'file', 'name': 'Другой тип'}, {'content_profile': 'gaming', 'vision_mode': 'on'}, enqueue=False, creator=creator['id'])
            check('per-video overrides do not rewrite streamer preferences', overridden['options']['content_profile'] == 'gaming' and overridden['options']['vision_mode'] == 'on' and creators.get(creator['id'])['content_profile'] == 'talk')
            check('streamer options reject unknown profile and remote-image mode', rejected(lambda: creators.update(creator['id'], {'content_profile': 'other'})) and rejected(lambda: creators.update(creator['id'], {'vision_mode': 'cloud'})))

            rendered = []

            def render(job, candidate, words):
                rendered.append(copy.deepcopy(candidate))
                candidate['status'] = 'done'

            with patch.object(transcribe, 'model_ready', return_value=True), \
                    patch.object(transcribe, 'transcribe', return_value=[]), \
                    patch.object(media, 'probe', return_value={'duration': 60., 'width': 1280, 'height': 720}), \
                    patch.object(media, 'save_thumb', return_value=False), patch.object(media, 'extract_audio'), \
                    patch.object(media, 'load_audio', return_value=np.zeros(60 * 16000, dtype=np.int16)), \
                    patch.object(media, 'loudness_per_second', return_value=np.zeros(60)), \
                    patch.object(brain, 'find_clips') as find, patch.object(jobs, 'render_one', side_effect=render), \
                    patch.object(jobs, 'slim', return_value=0), \
                    patch.object(vision, 'available', return_value=True), \
                    patch.object(vision, 'plan_windows', return_value=[(0, 60)]), \
                    patch.object(vision, 'analyse', return_value=visual(0, 60)):
                silent = jobs.create({'type': 'file', 'path': str(source_path), 'name': 'Без комментариев'}, {'content_profile': 'gaming', 'vision_mode': 'auto'}, enqueue=False)
                jobs._run_job(silent)
                check('uploaded video with zero speech still reaches visual discovery and rendering', silent['status'] == 'done' and len(rendered) == 1 and not find.called)
                check('the finished video exposes the real discovery report', silent['selection_report']['visual_candidates'] == 1 and silent['clips'][0]['vision']['status'] == 'checked')

                # A syntactically valid high overall score is not enough when
                # the independent content assessment says the moment is weak.
                weak = dict(clip(5, 30, 99), selection={
                    'profile': 'talk', 'lane': 'talk', 'complete': True,
                    'quote': 'Это дословная, но обычная реплика.',
                    'dimensions': {'event': 0, 'humor': 0, 'insight': 30, 'reaction': 0, 'context': 40}})
                spoken = [{'w': 'слово', 's': float(i), 'e': i + .8} for i in range(60)]
                rendered.clear()
                with patch.object(transcribe, 'transcribe', return_value=spoken), \
                        patch.object(brain, 'find_clips', return_value=([weak], {'model': 'stand-in', 'tokens': 1})) as select:
                    normal = jobs.create({'type': 'file', 'path': str(source_path), 'name': 'Обычная реплика'}, {'content_profile': 'talk', 'vision_mode': 'off', 'min_clips': 0}, enqueue=False)
                    jobs._run_job(normal)
                    check('automatic uploaded-video selection does not force weak structured candidates into its quota', normal['clips'] == [] and rendered == [])
                    check('the selected content profile reaches transcript scouting', select.call_args.kwargs['profile'] == 'talk')
                    forced = jobs.create({'type': 'file', 'path': str(source_path), 'name': 'Явный выбор пользователя'}, {'content_profile': 'talk', 'vision_mode': 'off', 'min_clips': 0}, enqueue=False)
                    forced['options']['force'] = True
                    jobs._run_job(forced)
                    check('explicit clip-anyway preserves the users requested weaker available moment', len(forced['clips']) == 1 and len(rendered) == 1)

                # A slow background whole-video download must not bypass the
                # short preview deadline. Its own render path may use it later.
                release_download = threading.Event()

                def slow_whole_video(*args, **kwargs):
                    release_download.wait(5)
                    return source_path

                def audio_download(url, destination, on_progress=None):
                    audio = Path(destination) / 'stand-in-audio.part'
                    audio.write_bytes(b'audio placeholder')
                    return audio

                def bounded_preview(url, destination, start, end, timeout=30):
                    path = Path(destination) / 'preview.mp4'
                    path.write_bytes(b'preview placeholder')
                    release_download.set()
                    return path

                try:
                    with patch.object(media, 'info', return_value={'kind': 'video', 'duration': 60., 'is_live': False,
                                                                   'title': 'Видео по ссылке', 'uploader': 'Тестовый канал'}), \
                            patch.object(media, 'download', side_effect=slow_whole_video), \
                            patch.object(media, 'download_audio', side_effect=audio_download), \
                            patch.object(media, 'youtube_words', return_value=None), \
                            patch.object(preview, 'download', side_effect=bounded_preview) as fetch_preview:
                        linked = jobs.create({'type': 'url', 'url': 'https://www.youtube.com/watch?v=fixture', 'name': 'Ссылка'}, {'content_profile': 'gaming'}, enqueue=False)
                        jobs._run_job(linked)
                        check('an unfinished whole-video download cannot make image review wait without a preview deadline', fetch_preview.called)
                        check('linked-video previews receive a positive bounded network timeout', all(0 < call.kwargs['timeout'] <= 30 for call in fetch_preview.call_args_list))
                finally:
                    release_download.set()
    finally:
        db.engine.dispose()
    print('ALL PASSED')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-video-scouting-') as folder:
        main(folder)
