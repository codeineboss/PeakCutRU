"""Measure one local visual-search window in disposable app data.

No source video, live recording, saved model choice or token is changed. Models
must already be installed in the local Ollama instance. A negative decision is
an ordinary successful check, not a processing error.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('video', type=Path)
    p.add_argument('--start', type=float, default=0)
    p.add_argument('--seconds', type=float, default=30)
    p.add_argument('--timeout', type=float, default=180)
    p.add_argument('--profile', choices=['mixed', 'gaming', 'talk', 'humor', 'auto'], default='mixed')
    p.add_argument('--image-model', default='qwen3.5:4b')
    p.add_argument('--judge-model', default='gemma3:4b')
    p.add_argument('--address', default='http://127.0.0.1:11434/v1')
    p.add_argument('--report', type=Path)
    p.add_argument('--expect', choices=['event', 'no-event'])
    a = p.parse_args()
    if (not a.video.is_file() or not all(math.isfinite(x) for x in (a.start, a.seconds, a.timeout))
            or a.start < 0 or not 3 <= a.seconds <= 300 or not 2 <= a.timeout <= 300):
        p.error('Choose an existing video, a non-negative start, 3–300 seconds and a 2–300 second timeout.')
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    with tempfile.TemporaryDirectory(prefix='peakcut-visual-eval-') as data:
        os.environ.update(PEAKCUT_DATA=data, DATABASE_URL='', PEAKCUT_PROFILE='ru', PEAKCUT_ACCOUNTS='0',
                          PEAKCUT_FETCH_MODEL='0', PEAKCUT_UPDATE_CHECK='0', PEAKCUT_AI_PROVIDER='ollama',
                          PEAKCUT_AI_MODELS=a.judge_model, PEAKCUT_VISION_MODEL=a.image_model,
                          PEAKCUT_VISION_JUDGE_MODEL=a.judge_model,
                          PEAKCUT_AI_BASE_URL=a.address, PEAKCUT_AI_KEY='', PEAKCUT_AI_KEY_FILE='',
                          PEAKCUT_VISION_SEQUENCE='1')
        from studio import ai, auth, ctx, db, media, vision
        db.init()
        try:
            if not vision.available():
                p.error('Frame analysis needs an existing model and Ollama on a loopback address.')
            info = media.probe(a.video, allow_silent=True)
            end = min(float(info.get('duration') or 0), a.start + a.seconds)
            if end - a.start < 3:
                p.error('There are fewer than three seconds in the selected source range.')
            with a.video.open('rb') as f:
                checksum = hashlib.file_digest(f, 'sha256').hexdigest()
            with ctx.as_user(auth.local_user().id):
                result = vision.analyse(a.video, a.start, end, profile=a.profile, timeout=a.timeout)
                found = vision.candidate(result, min_len=3, max_len=min(180, a.seconds))
            report = {'source': a.video.name, 'source_sha256': checksum, 'range': [a.start, end],
                      'image_model': ai.vision_model(), 'configured_text_models': ai.models(),
                      'profile': a.profile, 'result': result, 'candidate': found,
                      'disclosure': 'One sampled window; this is not a full-video highlight accuracy benchmark.'}
            if a.report:
                a.report.parent.mkdir(parents=True, exist_ok=True)
                a.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if result.get('status') != 'checked':
                return 2
            if a.expect and (bool(found) != (a.expect == 'event')):
                return 1
            return 0
        finally:
            db.engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
