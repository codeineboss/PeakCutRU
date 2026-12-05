"""Visual activity discovers locations; it never decides that a clip is good."""
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, '.')


def check(name, value):
    if not value:
        raise AssertionError(name)
    print('PASS ' + name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=folder, DATABASE_URL='', PEAKCUT_PROFILE='ru')
    from studio import activity, config
    root = Path(folder)
    late = root / 'late.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'color=c=black:size=160x90:rate=4:duration=60', '-vf',
                    "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='between(t,45,48)'",
                    '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '4', '-threads', '1', str(late)], check=True)
    report = activity.scan(late, 60, max_anchors=4, min_gap=10)
    check('real FFmpeg detects late visual activity after a long still section',
          report['status'] == 'checked' and any(44 <= at <= 50 for at in report['anchors']))
    check('activity is timestamps and scalar metadata, never a highlight verdict',
          'score' not in report and 'reject' not in report and report['mode'] == 'keyframe_activity')
    check('whole successful scan reports its actual source duration', report['covered_seconds'] == 60)
    check('samples are bounded to roughly one per source second', 1 <= report['sampled_frames'] <= 60)
    absolute = activity.scan(late, 60, source_offset=100, start=110, end=155, min_gap=10)
    check('seeking a snapshot preserves absolute recording timestamps',
          absolute['anchors'] and all(110 <= at <= 155 for at in absolute['anchors'])
          and any(144 <= at <= 150 for at in absolute['anchors']))
    check('partial selected range is reflected in coverage', absolute['covered_seconds'] == 45)
    with patch.object(config, 'MAX_VIDEO_HOURS', 20 / 3600):
        limited = activity.scan(late, 60)
    check('configured source-duration limit bounds decoding',
          limited['status'] == 'partial' and limited['source_seconds'] == 20 and not limited['anchors'])
    still = root / 'still.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'color=c=gray:size=160x90:rate=4:duration=30', '-an', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-g', '4', '-threads', '1', str(still)], check=True)
    silent = activity.scan(still, 30)
    check('still footage is not vetoed or turned into a visual candidate',
          silent['status'] == 'checked' and silent['anchors'] == [] and not silent.get('reject'))
    noise = root / 'noise.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'nullsrc=size=160x90:rate=4:duration=30,geq=lum=random(1)*255:cb=128:cr=128',
                    '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '4', '-threads', '1', str(noise)], check=True)
    moving_noise = activity.scan(noise, 30)
    check('constant random motion is not treated as exceptional everywhere', moving_noise['anchors'] == [])
    pairs = [(float(t), 70.0 if t < 200 else 3.0) for t in range(400)]
    pairs[50] = (50., 90.)
    pairs[350] = (350., 20.)
    found = activity._pick(pairs, min_gap=30)
    check('a quiet local outlier can beat ordinary activity in a busy section', 350 in found and 50 not in found)
    peaks = [(float(t), 0.) for t in range(200)]
    for t, v in [(30, 100), (35, 150), (100, 80), (150, 70)]:
        peaks[t] = (float(t), v)
    chosen = activity._pick(peaks, max_anchors=2, min_gap=30)
    check('only separated strongest peaks consume the candidate budget', chosen == [35., 100.])
    check('a source without enough temporal evidence has no invented anchor', activity._pick([(0., 150.)]) == [])
    check('empty anchor budget stays empty', activity._pick(peaks, max_anchors=0) == [])
    check('missing source is an optional unavailable signal', activity.scan(root/'missing.mp4', 60)['status'] == 'unavailable')
    with patch.object(activity.subprocess, 'Popen') as spawn:
        expired = activity.scan(late, 60, timeout=0)
    check('no subprocess starts when no activity budget remains', expired['status'] == 'timeout' and not spawn.called)

    raw = b''.join(f'frame:{t} pts:{t} pts_time:{t}\nlavfi.signalstats.YAVG={v}\n'.encode()
                   for t, v in [(1, 0), (2, 0), (3, 0), (4, 80), (5, 0), (6, 0)])
    class Stalled:
        def __init__(self):
            self.stdout = io.BytesIO(raw)
            self.killed = False
            self.calls = 0
        def wait(self, timeout=None):
            self.calls += 1
            if not self.killed:
                raise subprocess.TimeoutExpired('owned-test-process', timeout)
            return -9
        def kill(self):
            self.killed = True
    process = Stalled()
    with patch.object(activity.subprocess, 'Popen', return_value=process):
        partial = activity.scan(late, 60)
    check('a time-limited scan kills only its owned FFmpeg and preserves partial evidence',
          process.killed and partial['status'] == 'partial' and partial['covered_seconds'] == 6)
    check('partial coverage does not claim the full recording was scanned',
          partial['covered_seconds'] < partial['source_seconds'] and 'ограничен' in partial['note'])
    with patch.object(activity.subprocess, 'Popen', side_effect=FileNotFoundError):
        unavailable = activity.scan(late, 60)
    check('missing FFmpeg is reported without aborting clip selection', unavailable['status'] == 'unavailable')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-activity-') as folder:
        main(folder)
