"""Live selection uses evidence without blocking the recording or manual queue.

The model responses are explicit stand-ins. These checks cover orchestration,
clock ownership, stop races and graceful failure, not editorial model accuracy.
"""
import copy
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, '.')
_data = tempfile.TemporaryDirectory(prefix='pc-live-scout-data-')
os.environ.update(PEAKCUT_DATA=_data.name, DATABASE_URL='', PEAKCUT_FETCH_MODEL='0')
from studio import brain, creators, jobs, live, scouting, vision  # noqa: E402


def visual(start=20, end=45, **changes):
    result = {'status': 'checked', 'event': True, 'complete': True, 'confidence': 90,
              'salience': 90, 'start': start, 'end': end, 'window_start': start,
              'window_end': end, 'reason': 'Проверочное видимое событие.',
              'evidence': [{'frame': 0, 'observation': 'Начало проверочного события'},
                           {'frame': 5, 'observation': 'Завершение проверочного события'}]}
    return {**result, **changes}


def candidate(start=20, end=45, score=90, **changes):
    return {'start': start, 'end': end, 'score': score, 'reason': 'Проверочный момент.',
            'title': 'Проверка', 'category': 'clutch', **changes}


class LiveScouting(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='pc-live-scout-')
        self.addCleanup(self.folder.cleanup)
        self.job = {'id': 'testrecord01', 'dir': self.folder.name, 'creator': '', 'title': 'Русский эфир',
                    'uploader': 'Проверка', 'clips': [], 'options': dict(jobs.DEFAULTS),
                    'source': {'url': '', 'name': 'Test'}, 'ai': {}}
        self.session = live.Session(self.job, {**creators.DEFAULTS, 'content_profile': 'mixed',
                                             'vision_mode': 'auto', 'min_score': 80,
                                             'live_per_hour': 4, 'min_gap_min': 0, 'ai_every_min': 3})
        self.session.samples = 120 * 16000
        self.session.t_done = 120
        self.session.words = [{'w': word, 's': i * .5, 'e': i * .5 + .4}
                              for i, word in enumerate(('Проверочная законченная реплика без шума ' * 8).split())]

    def fake_remux(self, cmd, **kwargs):
        self.assertIsNone(self.session._vision_copy_from)
        self.assertLessEqual(kwargs['timeout'], 10)
        Path(cmd[-1]).write_bytes(b'private-remuxed-fixture')
        return SimpleNamespace(returncode=0)

    def test_quiet_visual_moment_is_considered_without_transcript(self):
        s = self.session
        s.words = []
        result = visual()
        c = candidate(vision=copy.deepcopy(result))
        with patch.object(brain, 'judge_transcript') as words, \
                patch.object(s, '_visual_check', return_value=([c], result)), \
                patch.object(brain, 'judge_signals') as signals, patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        words.assert_not_called()
        signals.assert_not_called()
        add.assert_called_once()
        self.assertEqual(add.call_args.args[0]['vision']['status'], 'checked')

    def test_uncertain_picture_does_not_create_a_clip(self):
        s = self.session
        s.words = []
        with patch.object(s, '_visual_check', return_value=([candidate()], visual(complete=False))), \
                patch.object(s, '_add_clip') as add:
            s._ai_check()
        add.assert_not_called()

    def test_stop_discards_answer_that_arrives_during_picture_analysis(self):
        s = self.session
        s.words = []
        def answer(*args, **kwargs):
            s.user_stopped = True
            return [candidate()], visual()
        with patch.object(s, '_visual_check', side_effect=answer), patch.object(s, '_add_clip') as add:
            s._ai_check()
        add.assert_not_called()

    def test_grounded_quiet_story_needs_no_audience_spike(self):
        s = self.session
        s.settings['content_profile'] = 'talk'
        c = candidate(category='story', selection={'profile': 'talk', 'lane': 'talk', 'source': 'transcript',
                      'complete': True, 'quote': 'В итоге мы нашли выход и благополучно вернулись домой.',
                      'dimensions': {'insight': 90, 'context': 90}})
        self.assertTrue(scouting.standalone_without_reaction(c, 'talk'))
        with patch.object(brain, 'judge_transcript', return_value=([c], 4)) as words, \
                patch.object(s, '_visual_check') as picture, patch.object(brain, 'judge_signals') as signals, \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        self.assertEqual(words.call_args.kwargs['profile'], 'talk')
        picture.assert_not_called()
        signals.assert_not_called()
        add.assert_called_once()

    def test_legacy_unstructured_candidate_still_needs_corroboration(self):
        s = self.session
        s.settings['vision_mode'] = 'off'
        with patch.object(brain, 'judge_transcript', return_value=([candidate(score=85)], 4)), \
                patch.object(brain, 'judge_signals', return_value=([], 2)), \
                patch.object(s, '_add_clip') as add:
            s._ai_check()
        add.assert_not_called()

    def test_unavailable_picture_does_not_discard_corroborated_speech(self):
        s = self.session
        with patch.object(brain, 'judge_transcript', return_value=([candidate()], 4)), \
                patch.object(s, '_visual_check', return_value=([], {'status': 'unavailable', 'reason': 'Нет модели'})), \
                patch.object(brain, 'judge_signals', return_value=([{'start': 20, 'end': 45, 'score': 80}], 2)), \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()
        self.assertEqual(self.job['selection_report']['vision_status'], 'unavailable')

    def test_image_of_one_candidate_does_not_approve_another(self):
        s = self.session
        first, second = candidate(20, 45), candidate(80, 105)
        with patch.object(brain, 'judge_transcript', return_value=([first, second], 4)), \
                patch.object(s, '_visual_check', return_value=([], visual())), \
                patch.object(brain, 'judge_signals', return_value=([], 2)) as signals, \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        signals.assert_called_once()
        self.assertEqual([c.args[0]['start'] for c in add.call_args_list], [20])

    def test_ad_picture_elsewhere_does_not_veto_a_candidate(self):
        s = self.session
        result = visual(event=False, complete=False, reject=True, window_start=70, window_end=110)
        with patch.object(brain, 'judge_transcript', return_value=([candidate()], 4)), \
                patch.object(s, '_visual_check', return_value=([], result)), \
                patch.object(brain, 'judge_signals', return_value=([{'start': 20, 'end': 45, 'score': 80}], 2)), \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()
        self.assertEqual(add.call_args.args[0]['vision']['status'], 'not_checked')

    def test_overlapping_event_is_not_repeated_even_with_zero_gap(self):
        s = self.session
        self.job['clips'] = [candidate(19, 46, made_at=time.time(), status='done')]
        with patch.object(brain, 'judge_transcript', return_value=([candidate()], 4)), \
                patch.object(s, '_visual_check', return_value=([], visual())), \
                patch.object(s, '_add_clip') as add:
            s._ai_check()
        add.assert_not_called()

    def test_batch_respects_remaining_hour_capacity(self):
        s = self.session
        self.job['clips'] = [candidate(i * 4, i * 4 + 2, made_at=time.time(), status='done') for i in range(3)]
        first, second = candidate(), candidate(80, 105)
        with patch.object(brain, 'judge_transcript', return_value=([first, second], 4)), \
                patch.object(s, '_visual_check', return_value=([], {'status': 'off'})), \
                patch.object(brain, 'judge_signals', return_value=([{'start': 0, 'end': 120, 'score': 90}], 2)), \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()

    def test_low_context_score_cannot_pass_on_overall_score_alone(self):
        s = self.session
        c = candidate(score=98, selection={'profile': 'mixed', 'lane': 'talk', 'source': 'transcript',
                      'complete': True, 'quote': 'Проверочная законченная реплика для оценки.',
                      'dimensions': {'insight': 75, 'context': 10}})
        with patch.object(brain, 'judge_transcript', return_value=([c], 4)), \
                patch.object(s, '_visual_check', return_value=([], {'status': 'off'})), \
                patch.object(s, '_add_clip') as add:
            s._ai_check()
        add.assert_not_called()

    def test_discovery_window_alternates_with_candidate_review(self):
        s = self.session
        s._vision_checks = 1
        with patch.object(brain, 'judge_transcript', return_value=([candidate()], 4)), \
                patch.object(s, '_visual_check', return_value=([], visual())) as image, \
                patch.object(s, '_add_clip', return_value=True):
            s._ai_check()
        self.assertIsNone(image.call_args.args[-1])

    def test_independent_visual_candidate_competes_with_speech(self):
        s = self.session
        s.settings['ai_every_min'] = 1
        c = candidate(80, 105, 95, vision=visual(80, 105, salience=95))
        with patch.object(brain, 'judge_transcript', return_value=([candidate(score=80)], 4)), \
                patch.object(s, '_visual_check', return_value=([c], c['vision'])), \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()
        self.assertEqual(add.call_args.args[0]['start'], 80)

    def test_new_sequence_does_not_displace_a_spoken_pick(self):
        s = self.session
        s.settings['ai_every_min'] = 1
        spoken = candidate(score=80)
        observed = visual(80, 105, analysis_mode='sequence', sampled_at=list(range(8)))
        extra = candidate(80, 105, 85, vision=observed, requires_review=True)
        with patch.object(brain, 'judge_transcript', return_value=([spoken], 4)), \
                patch.object(s, '_visual_check', return_value=([extra], observed)), \
                patch.object(brain, 'judge_signals', return_value=([{'start': 0, 'end': 120, 'score': 90}], 2)), \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()
        self.assertEqual(add.call_args.args[0]['start'], 20)
        self.assertEqual(add.call_args.args[0]['score'], 80)
        self.assertEqual(s.job['selection_report']['sampled_frames'], 8)

    def test_new_sequence_can_add_a_quiet_visual_pick(self):
        s = self.session
        s.words = []
        observed = visual(analysis_mode='sequence', sampled_at=list(range(8)))
        extra = candidate(score=85, vision=observed, requires_review=True)
        with patch.object(s, '_visual_check', return_value=([extra], observed)), \
                patch.object(brain, 'judge_transcript') as words, \
                patch.object(brain, 'judge_signals') as signals, \
                patch.object(s, '_add_clip', return_value=True) as add:
            s._ai_check()
        add.assert_called_once()
        self.assertTrue(add.call_args.args[0]['requires_review'])
        words.assert_not_called()
        signals.assert_not_called()

    def test_snapshot_clock_and_pin_release(self):
        s = self.session
        s.clock_fix = 7
        s.seg_clock = 2000
        a, b = s.buf / 'one.ts', s.buf / 'two.ts'
        a.write_bytes(b'one')
        b.write_bytes(b'two')
        s.segments = [(a, 0, 6), (b, 6, 12)]
        target = Path(self.folder.name) / 'preview.ts'
        with patch.object(subprocess, 'run', side_effect=self.fake_remux):
            self.assertEqual(s._vision_snapshot(target, 7, 19), (7, 19))
        self.assertEqual(target.read_bytes(), b'private-remuxed-fixture')
        self.assertIsNone(s._vision_copy_from)
        s._vision_copy_from = 2
        self.assertEqual(s._keep_from(), 2)
        s._vision_copy_from = None

    def test_snapshot_directory_failure_releases_only_vision_pin(self):
        s = self.session
        s.seg_clock = 2000
        source = s.buf / 'one.ts'
        source.write_bytes(b'original recorded segment')
        s.segments = [(source, 0, 6)]
        s.job['clips'] = [{'start': 60, 'status': 'queued'}]
        queued_keep = s._keep_from()
        target = Path(self.folder.name) / 'preview.ts'
        with patch.object(live.tempfile, 'TemporaryDirectory', side_effect=OSError('disk full')):
            self.assertIsNone(s._vision_snapshot(target, 0, 6))
        self.assertIsNone(s._vision_copy_from)
        self.assertEqual(s._keep_from(), queued_keep)
        self.assertEqual(s.job['clips'], [{'start': 60, 'status': 'queued'}])
        self.assertEqual(source.read_bytes(), b'original recorded segment')
        self.assertFalse(target.exists())

    def test_snapshot_copy_failure_cleans_only_owned_directory(self):
        s = self.session
        s.seg_clock = 2000
        source = s.buf / 'one.ts'
        source.write_bytes(b'original recorded segment')
        s.segments = [(source, 0, 6)]
        s.job['clips'] = [{'start': 60, 'status': 'queued'}]
        queued_keep = s._keep_from()
        target = Path(self.folder.name) / 'preview.ts'
        user_file = Path(self.folder.name) / 'keep-my-file.txt'
        user_file.write_bytes(b'personal file')
        created = []
        original_directory = live.tempfile.TemporaryDirectory
        original_open = open

        def directory(*args, **kwargs):
            owned = original_directory(*args, **kwargs)
            created.append(Path(owned.name))
            return owned

        def fail_source(file, mode='r', *args, **kwargs):
            if Path(file) == source and mode == 'rb':
                raise OSError('recorded segment cannot be read')
            return original_open(file, mode, *args, **kwargs)

        with patch.object(live.tempfile, 'TemporaryDirectory', side_effect=directory), \
                patch('builtins.open', side_effect=fail_source), \
                patch.object(subprocess, 'run') as remux:
            self.assertIsNone(s._vision_snapshot(target, 0, 6))
        remux.assert_not_called()
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists())
        self.assertIsNone(s._vision_copy_from)
        self.assertEqual(s._keep_from(), queued_keep)
        self.assertEqual(source.read_bytes(), b'original recorded segment')
        self.assertEqual(user_file.read_bytes(), b'personal file')
        self.assertFalse(target.exists())

    def test_snapshot_gap_is_not_presented_as_continuous_video(self):
        s = self.session
        a, b = s.buf / 'one.ts', s.buf / 'two.ts'
        a.write_bytes(b'one')
        b.write_bytes(b'two')
        s.segments = [(a, 0, 6), (b, 10, 16)]
        target = Path(self.folder.name) / 'preview.ts'
        self.assertIsNone(s._vision_snapshot(target, 0, 16))
        self.assertIsNone(s._vision_copy_from)

    def test_off_mode_never_asks_provider_or_touches_buffer(self):
        s = self.session
        st = {**s.settings, 'vision_mode': 'off'}
        with patch.object(vision, 'available') as available, patch.object(s, '_vision_snapshot') as snapshot:
            clips, result = s._visual_check(0, 60, st, [])
        self.assertEqual((clips, result['status']), ([], 'off'))
        available.assert_not_called()
        snapshot.assert_not_called()

    def test_sequence_discovery_is_dense_but_spoken_review_keeps_context(self):
        s = self.session
        ranges = []
        def snapshot(path, start, end):
            ranges.append((start, end))
            Path(path).write_bytes(b'private fixture')
            return start, end
        with patch.object(live.ai, 'vision_sequence', return_value=True), \
                patch.object(vision, 'available', return_value=True), \
                patch.object(s, '_vision_snapshot', side_effect=snapshot), \
                patch.object(vision, 'analyse', return_value={'status': 'checked', 'event': False}), \
                patch.object(vision, 'candidate', return_value=None):
            s._visual_check(0, 120, s.settings, [])
            s._visual_check(0, 120, s.settings, [], candidate(40, 70))
        self.assertEqual(ranges[0], (96, 120))
        self.assertEqual(ranges[1], (34, 76))

    def test_unsupported_provider_is_not_polled_again_each_check(self):
        s = self.session
        with patch.object(vision, 'available', return_value=False) as available:
            s._visual_check(0, 60, s.settings, [])
            s._visual_check(0, 60, s.settings, [])
        available.assert_called_once()

    def test_model_runs_on_private_copy_without_recorder_lock_or_pin(self):
        s = self.session
        path = s.buf / 'one.ts'
        path.write_bytes(b'previewfixture')
        s.segments = [(path, 0, 60)]
        lock_free = threading.Event()
        def analyse(private_path, *args, **kwargs):
            self.assertNotEqual(private_path, path)
            self.assertTrue(Path(private_path).is_file())
            self.assertIsNone(s._vision_copy_from)
            def acquire():
                with s.lock:
                    lock_free.set()
            thread = threading.Thread(target=acquire)
            thread.start()
            self.assertTrue(lock_free.wait(1))
            thread.join(1)
            return visual()
        with patch.object(vision, 'available', return_value=True), \
                patch.object(subprocess, 'run', side_effect=self.fake_remux), \
                patch.object(vision, 'analyse', side_effect=analyse) as asked, patch.object(vision, 'candidate', return_value=None):
            s._visual_check(0, 60, s.settings, [])
        asked.assert_called_once()
        self.assertFalse(list(Path(self.folder.name).glob('vision-*')))

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not installed')
    def test_real_reconnected_ts_parts_keep_seekable_recording_clock(self):
        s = self.session
        s.clock_fix = 7
        for name, color in [('one', 'red'), ('two', 'blue')]:
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                            f'color={color}:s=160x90:r=10', '-t', '6', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-g', '10', '-f', 'mpegts', str(s.buf / (name + '.ts'))],
                           check=True, capture_output=True, timeout=15)
        s.segments = [(s.buf / 'one.ts', 0, 6), (s.buf / 'two.ts', 6, 12)]
        target = Path(self.folder.name) / 'private.ts'
        self.assertEqual(s._vision_snapshot(target, 7, 19), (7, 19))
        # Each input part starts its PTS at zero, as after a reconnect. Local second7
        # (recording second14) must still show the second, blue piece.
        frame = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '7', '-i', str(target),
                                '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                               check=True, capture_output=True, timeout=10).stdout
        self.assertEqual(len(frame), 160 * 90 * 3)
        self.assertGreater(frame[2], 200)
        self.assertLess(frame[0], 20)


if __name__ == '__main__':
    try:
        unittest.main()
    finally:
        _data.cleanup()
