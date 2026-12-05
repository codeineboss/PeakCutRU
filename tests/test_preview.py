"""Preview downloads have deadlines and stop only their own downloader tree."""
import io
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, '.')


def check(name, condition):
    assert condition, name
    print('PASS ' + name)


def main(folder):
    os.environ['PEAKCUT_DATA'] = str(folder / 'data')
    from studio import preview
    url = 'https://www.youtube.com/watch?v=fixture'

    def process(code=0):
        proc = MagicMock()
        proc.pid = 424242
        proc.returncode = code
        proc.stderr = io.BytesIO(b'fixture-private-error')
        proc.stdout = None
        proc.poll.return_value = code
        proc.communicate.return_value = (None, b'fixture-private-error')
        return proc

    valid = folder / 'valid'
    valid.mkdir()
    (valid / 'preview.mp4').write_bytes(b'media')
    (valid / 'preview.json').write_bytes(b'not media' * 100)
    (valid / 'preview.mp4.part').write_bytes(b'partial' * 100)
    proc = process()
    with patch.object(preview.subprocess, 'Popen', return_value=proc) as launch:
        result = preview.download(url, valid, 10., 40., timeout=7)
    command = launch.call_args.args[0]
    check('the completed preview is selected instead of metadata or partial files', result == valid / 'preview.mp4')
    check('the downloader uses the current Python environment and ignores external configuration', command[:3] == [sys.executable, '-m', 'yt_dlp'] and '--ignore-config' in command)
    check('input URL is passed as one argument after the option terminator', command[-2:] == ['--', url])
    check('the downloader fetches only the bounded low-resolution section', command[command.index('--download-sections') + 1] == '*10.000-40.000' and '480' in command[command.index('-f') + 1])
    check('download retries cannot silently extend the preview deadline', command[command.index('--retries') + 1] == '0' and command[command.index('--fragment-retries') + 1] == '0')
    check('a successful download still waits with an explicit deadline', proc.communicate.call_args.kwargs.get('timeout') == 7)
    check('download output is not copied to application logs', launch.call_args.kwargs['stdout'] == subprocess.DEVNULL and launch.call_args.kwargs['stderr'] == subprocess.PIPE)

    with patch.object(preview.subprocess, 'Popen') as launch:
        invalid = [('http://127.0.0.1/private', 0, 30), (url, 30, 20), (url, 0, 181),
                   (url, -1, 20), (url, math.nan, 30), (url, 0, math.inf)]
        for bad_url, start, end in invalid:
            try:
                preview.download(bad_url, folder / 'invalid', start, end)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid URL or timing reached the downloader')
        check('private URLs, negative, non-finite, reversed and oversized ranges never launch a process', not launch.called)

    proc = process(code=1)
    with patch.object(preview.subprocess, 'Popen', return_value=proc):
        try:
            preview.download(url, valid, 0, 30)
        except RuntimeError as error:
            check('a failed downloader gives a friendly message without raw private stderr', 'fixture-private-error' not in str(error) and 'расшифровке' in str(error))
        else:
            raise AssertionError('failed downloader was treated as usable media')

    empty = folder / 'empty'
    with patch.object(preview.subprocess, 'Popen', return_value=process()):
        try:
            preview.download(url, empty, 0, 30)
        except RuntimeError:
            check('success without a completed file is not reported as a preview', True)
        else:
            raise AssertionError('missing output was accepted')

    # Windows taskkill failures must not lead to an unlimited wait. The stand-in
    # never actually launches or stops any Windows process.
    proc = process(code=None)
    proc.communicate.side_effect = subprocess.TimeoutExpired('owned-preview-fixture', .1)
    with patch.object(preview, 'os', SimpleNamespace(name='nt')), \
            patch.object(preview.subprocess, 'Popen', return_value=proc), \
            patch.object(preview.subprocess, 'run', return_value=SimpleNamespace(returncode=1)) as stop:
        try:
            preview.download(url, valid, 0, 30, timeout=.1)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError('preview timeout was swallowed')
        stop_command = stop.call_args.args[0]
        check('Windows cleanup targets only this downloader PID and its child tree', stop_command[:3] == ['taskkill', '/PID', str(proc.pid)] and '/T' in stop_command and '/IM' not in stop_command)
        check('failed Windows tree cleanup still kills its own parent process', proc.kill.called)
        check('all Windows cleanup waits remain bounded after a timeout', all(call.kwargs.get('timeout') is not None for call in proc.communicate.call_args_list))
        check('a stuck inherited error pipe is closed during cancellation', proc.stderr.closed)

    proc = process(code=None)
    proc.communicate.side_effect = [subprocess.TimeoutExpired('owned-preview-fixture', .1), (None, b'')]
    kill_group = MagicMock()
    with patch.object(preview, 'os', SimpleNamespace(name='posix', killpg=kill_group)), \
            patch.object(preview.subprocess, 'Popen', return_value=proc):
        try:
            preview.download(url, valid, 0, 30, timeout=.1)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError('preview timeout was swallowed')
        check('POSIX cancellation signals only the owned process group', kill_group.call_args.args == (proc.pid, signal.SIGKILL))

    if os.name != 'nt':
        # Actual owned process tree, no network: a Python stand-in creates one
        # sleeping child inheriting its stderr, the same pipe pattern as FFmpeg.
        real_popen = subprocess.Popen
        child_file = folder / 'child.pid'
        script = ('import pathlib,subprocess,sys,time; '
                  'child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"]); '
                  'pathlib.Path(sys.argv[1]).write_text(str(child.pid)); time.sleep(30)')
        control = real_popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        owned = []

        def launch_owned(command, **kwargs):
            proc = real_popen([sys.executable, '-c', script, str(child_file)], **kwargs)
            owned.append(proc)
            return proc

        began = time.monotonic()
        try:
            with patch.object(preview.subprocess, 'Popen', side_effect=launch_owned):
                try:
                    preview.download(url, folder / 'tree', 0, 30, timeout=1)
                except subprocess.TimeoutExpired:
                    pass
                else:
                    raise AssertionError('real owned tree did not time out')
            check('a real timed-out downloader tree returns promptly', time.monotonic() - began < 6)
            check('a separate unrelated process remains running', control.poll() is None)
            check('the real downloader parent is reaped', owned and owned[0].poll() is not None)
            if child_file.exists():
                child_pid = int(child_file.read_text())
                stat = Path('/proc') / str(child_pid) / 'stat'
                alive = stat.exists() and stat.read_text().split()[2] not in ('Z', 'X')
                check('the downloader child holding stderr was stopped too', not alive)
            else:
                raise AssertionError('owned process fixture did not start its child')
        finally:
            control.terminate()
            control.wait(timeout=3)
            for proc in owned:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)
    print('ALL PASSED')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-preview-test-') as temporary:
        main(Path(temporary))
