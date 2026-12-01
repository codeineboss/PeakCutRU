"""MP4 downloads follow re-renders instead of remaining in the browser cache."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")


def check(name, ok):
    if not ok:
        raise AssertionError(name)
    print("PASS " + name)


def main(data):
    os.environ.update(PEAKCUT_DATA=data, DATABASE_URL="", PEAKCUT_ACCOUNTS="0")
    from fastapi.testclient import TestClient
    from studio import auth, config, ctx, db, jobs, server
    db.init()
    client = TestClient(server.app, base_url=config.PUBLIC_URL)
    try:
        with ctx.as_user(auth.local_user().id):
            job = jobs.create({"type":"file", "name":"Видео"}, {}, enqueue=False)
            clip = {"id":"clip1", "file":"clip1.mp4", "status":"done", "version":1, "title":"Русский клип"}
            job.update(status="done", clips=[clip])
            folder = Path(job["dir"])/"clips"
            folder.mkdir(exist_ok=True)
            video = folder/"clip1.mp4"
            video.write_bytes(b"first render")
            jobs.save(job)
        path = f"/media/{job['id']}/clip1.mp4"
        first = client.get(path+"?download=1&v=1")
        check("MP4 download is private and must not be cached", first.status_code == 200 and first.headers['cache-control'] == 'private, no-store')
        check("download keeps the Cyrillic clip title", 'filename*=utf-8' in first.headers['content-disposition'].lower() and '%D0%A0' in first.headers['content-disposition'])
        video.write_bytes(b"second render without subtitles")
        clip['version'] = 2
        second = client.get(path+"?download=1&v=2")
        check("a re-render downloads the current file", second.content == b"second render without subtitles" and second.content != first.content)
        preview = client.get(path+"?v=2")
        check("versioned video preview retains its short private cache", preview.status_code == 200 and preview.headers['cache-control'] == 'private, max-age=300')
        check("preview is not forced into an attachment", 'content-disposition' not in preview.headers)
        markup = (Path(__file__).resolve().parents[1]/'web/index.html').read_text()
        check("both MP4 download buttons include the rendered version", markup.count('?download=1&v=${encodeURIComponent(c.version || 0)}') == 2 and '?download=1"' not in markup)
        with ctx.as_user('another_user'):
            try:
                server.media_file(job['id'],'clip1.mp4',1)
            except Exception as error:
                check("another owner cannot read a downloaded clip", getattr(error,'status_code',None) == 404)
            else:
                raise AssertionError("Cross-owner clip download")
    finally:
        client.close()
        db.engine.dispose()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='pc-media-download-') as data:
        main(data)
