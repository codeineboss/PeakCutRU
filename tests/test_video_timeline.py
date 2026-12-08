"""A full video timeline serves only owned originals and reports partial footage honestly."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, ".")


def check(name, ok):
    assert ok, name
    print("PASS " + name)


def main(folder):
    os.environ.update(PEAKCUT_DATA=str(folder / "data"), DATABASE_URL="", PEAKCUT_ACCOUNTS="0",
                      PEAKCUT_VERIFY_EMAIL="0", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0")
    from fastapi.testclient import TestClient
    from studio import auth, config, ctx, db, jobs, server, video_timeline
    db.init()
    client = TestClient(server.app, base_url=config.PUBLIC_URL, headers={"Origin": config.PUBLIC_URL})
    owner = auth.local_user().id
    with ctx.as_user(owner):
        job = jobs.create({"type": "file", "name": "Видео с несколькими моментами"}, {}, enqueue=False)
        source = Path(job["dir"]) / "source.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=160x90:rate=10", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000",
                        "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", "-pix_fmt",
                        "yuv420p", "-c:a", "aac", str(source)], check=True)
        clip1 = {"id": "one", "start": 1., "end": 7., "status": "done"}
        clip2 = {"id": "two", "start": 5., "end": 10., "status": "done"}
        job.update(status="done", source_path=str(source), duration=9000, clips=[clip1, clip2])
        jobs.save(job)
    base = f"/api/jobs/{job['id']}/timeline"
    try:
        before = deepcopy(job)
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch:
            response = client.get(base)
        data = response.json()
        check("whole timeline metadata does not launch a render or download", response.status_code == 200 and
              all(call.args[0][0] == "ffprobe" for call in launch.call_args_list))
        check("actual full-source duration replaces stale job duration", 11.9 <= data["duration"] <= 12.2 and
              data["source_end"] == data["duration"] and data["source_start"] == 0)
        check("overlapping clips keep separate exact intervals on the original clock", [(c["id"], c["start"], c["end"])
              for c in data["clips"]] == [("one", 1., 7.), ("two", 5., 10.)])
        job["clips"].append({"id": "discarded", "status": "dropped", "start": 100., "end": 500.})
        check("dropped clips stay absent just as in the public video card", [c["id"] for c in client.get(base).json()["clips"]] == ["one", "two"])
        job["clips"].pop()
        check("all clips can extend through a retained whole original", data["full_source"] and data["browser_compatible"] and
              data["available_ranges"] == [{"start": 0., "end": data["duration"]}] and
              all(c["editable"] and c["available_start"] == 0 and c["available_end"] == data["duration"] for c in data["clips"]))
        check("metadata omits private paths and leaves the job unchanged", str(folder) not in response.text and
              "source_path" not in response.text and job == before)
        media = client.get(data["source_url"], headers={"Range": "bytes=0-127"})
        check("original media supports byte Range without copying or transcoding", media.status_code == 206 and
              media.content == source.read_bytes()[:128] and media.headers["content-range"].startswith("bytes 0-127/"))
        check("original media is private and has the right content type", media.headers["content-type"] == "video/mp4" and
              "private" in media.headers["cache-control"] and "no-store" in media.headers["cache-control"])
        check("out-of-file byte ranges do not disclose other data", client.get(data["source_url"], headers={"Range": "bytes=999999999-"}).status_code == 416)
        with patch.object(auth, "_local", SimpleNamespace(id="another-owner", is_admin=False)):
            check("another owner cannot inspect timeline metadata", client.get(base).status_code == 404)
            check("another owner cannot read the original", client.get(data["source_url"], headers={"Range": "bytes=0-15"}).status_code == 404)
        job["status"] = "running"
        processing = client.get(base).json()
        check("processing keeps timeline visible and prevents concurrent edits", processing["full_source"] and
              not processing["editable"] and not any(c["editable"] for c in processing["clips"]))
        job["status"] = "done"
        clip2["status"] = "rendering"
        busy = client.get(base).json()
        check("only the busy clip is locked during an independent rerender", busy["clips"][0]["editable"] and not busy["clips"][1]["editable"])
        clip2["status"] = "done"
        job["kind"] = "live"
        check("live cannot expose a whole-recording archive through this route", client.get(base).status_code == 400 and client.get(base + "/source").status_code == 404)
        job["kind"] = "video"

        # A misleading file pointer, or a symlink, must not turn this route into a file server.
        retained = source.with_name("retained.mp4")
        source.rename(retained)
        external = folder / "outside.mp4"
        external.write_bytes(retained.read_bytes())
        job["source_path"] = str(external)
        check("a stored pointer outside this job cannot be served", client.get(base + "/source").status_code == 404 and not client.get(base).json()["full_source"])
        job["source_path"] = str(source)
        try:
            source.symlink_to(external)
        except OSError as error:
            if os.name != "nt" or getattr(error, "winerror", None) != 1314:
                raise
            print("SKIP source symlink: Windows developer mode or symlink privilege is unavailable")
        else:
            check("a source symlink cannot bypass owned-folder checks", client.get(base + "/source").status_code == 404 and not client.get(base).json()["full_source"])
            source.unlink()
        job.pop("source_path")
        job["duration"] = 60
        clip1.update(src=str(retained), src_offset=20., src_end=25., start=21., end=24.)
        clip2.update(src=str(retained), src_offset=40., src_end=45., start=41., end=44.)
        partial = client.get(base).json()
        check("piece-only inputs still show the full video clock", partial["duration"] == 60 and not partial["full_source"] and
              partial["source_url"] is None and not partial["browser_compatible"])
        check("retained islands are distinct and gaps are not advertised as footage", partial["available_ranges"] ==
              [{"start": 20., "end": 25.}, {"start": 40., "end": 45.}])
        check("each clip can only use its own retained piece", [(c["available_start"], c["available_end"], c["editable"])
              for c in partial["clips"]] == [(20., 25., True), (40., 45., True)])
        check("missing original has a readable restriction and no media route", "отдельные фрагменты" in partial["note"] and
              client.get(base + "/source").status_code == 404)
        clip2["src_end"] = 42
        invalid = client.get(base).json()["clips"][1]
        check("a clip outside retained footage is disabled instead of promising an invalid edit", not invalid["editable"] and bool(invalid["note"]))
        clip1.pop("src")
        clip2.pop("src")
        missing = client.get(base).json()
        check("missing source preserves segment positions and reports unavailable boundaries", len(missing["clips"]) == 2 and
              missing["available_ranges"] == [] and all(c["available_start"] is None and not c["editable"] for c in missing["clips"]))
        check("malformed job identifiers cannot select a filesystem path", client.get("/api/jobs/not-a-job/timeline").status_code == 404)
        component = source.with_name("source.f137.mp4")
        component.write_bytes(retained.read_bytes())
        check("an unfinished downloader component is never advertised as the full original", not client.get(base).json()["full_source"] and
              client.get(base + "/source").status_code == 404)
        job["source_path"] = str(component)
        check("an unfinished component remains rejected even through a stored source pointer", not client.get(base).json()["full_source"] and
              client.get(base + "/source").status_code == 404)
        job["source_path"] = {"path": str(external)}
        check("a malformed saved source pointer cannot break the timeline", client.get(base).status_code == 200 and
              not client.get(base).json()["full_source"])
        job.pop("source_path")

        audio = source.with_name("audio_src.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(retained), "-vn", "-c:a", "copy", str(audio)], check=True)
        job["source_path"] = str(audio)
        check("an audio-only MP4 is never mistaken for a retained video", not client.get(base).json()["full_source"] and
              client.get(base + "/source").status_code == 404)

        incompatible = source.with_name("unsupported-codec.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(retained), "-t", "1", "-an",
                        "-c:v", "mpeg4", "-threads", "1", str(incompatible)], check=True)
        job["source_path"] = str(incompatible)
        other_codec = client.get(base).json()
        check("MP4 container alone never promises browser-compatible video", other_codec["full_source"] and not other_codec["browser_compatible"])

        silent = source.with_name("silent.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(retained), "-an", "-c:v", "copy", str(silent)], check=True)
        job["source_path"] = str(silent)
        silent_info = client.get(base).json()
        check("a silent H264 source remains playable and editable without an audio requirement", silent_info["full_source"] and silent_info["browser_compatible"] and
              client.get(silent_info["source_url"], headers={"Range": "bytes=0-31"}).status_code == 206)
        job.pop("source_path")

        # A non-browser container remains editable through the bounded H264 clip preview.
        mkv = source.with_suffix(".mkv")
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(retained), "-c", "copy", str(mkv)], check=True)
        fallback = client.get(base).json()
        check("non-browser originals are available without claiming native playback", fallback["full_source"] and not fallback["browser_compatible"] and
              client.get(fallback["source_url"], headers={"Range": "bytes=0-31"}).status_code == 206)
        check("metadata helper does not mutate malformed or missing durations", video_timeline.metadata({**job, "duration": float("nan")})["duration"] > 0)
    finally:
        client.close()
        db.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pc-video-timeline-") as temporary:
        main(Path(temporary))
