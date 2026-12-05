"""Russian defaults, Cyrillic on finished clips and the local AI/Telegram integration."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, ".")


def main(data):
    os.environ.update(PEAKCUT_DATA=data, DATABASE_URL="", PEAKCUT_ACCOUNTS="0",
                      PEAKCUT_PROFILE="ru", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0",
                      PEAKCUT_AI_PROVIDER="ollama", PEAKCUT_AI_BASE_URL="", PEAKCUT_LIVE_CLIP_ALERTS="1")
    os.environ.pop("PEAKCUT_AI_MODELS", None)
    os.environ.pop("PEAKCUT_LIVE_AI_TIMEOUT", None)
    from studio import ai, alerts, auth, brain, config, creators, ctx, db, fetch_model, jobs, render, server, hashtags

    client = None
    try:
        db.init()
        assert fetch_model.DEFAULT == "ru"
        assert config.LIVE_AI_TIMEOUT == 180 and ai.live_timeout() == 180
        assert config.SCOUT_VISION_LIVE_BUDGET == 120
        assert ai.models() == ["qwen3.5:4b", "gemma3:4b"]
        # Existing environment choices and saved dashboard choices keep their priority.
        with patch.object(config, "AI_MODELS", ["existing-env-model"]):
            assert ai.models() == ["existing-env-model"]
            ai.save("ollama", ["existing-saved-model"])
            assert ai.models() == ["existing-saved-model"]
        assert ai.models() == ["existing-saved-model"]
        (Path(data) / "ai.json").unlink()
        ai._saved["at"] = None
        assert ai.models() == ["qwen3.5:4b", "gemma3:4b"]
        assert ai.base_url() == "http://127.0.0.1:11434/v1"
        assert not brain.needs_translation("ru-RU")
        assert "keep Cyrillic" in brain._rules(15, 60, "Русская речь")
        client = TestClient(server.app, base_url="http://localhost")
        status = client.get("/api/status").json()
        assert status["speech"]["ru"]["default"]
        assert not status["speech"]["en"]["default"]
        assert status["cap_langs"]["ru"] == "Русский"

        words = [{"w": word, "s": i * 0.5, "e": i * 0.5 + 0.35}
                 for i, word in enumerate(("Это", "точно", "клип"))]
        title = "Как это вообще получилось?"
        meta = brain._tidy({"title": title, "hook": title, "highlight_words": ["получилось"]}, 0, 6)
        assert meta["title"] == title
        assert "Как это" in meta["hook"]
        assert meta["highlight_words"] == ["получилось"]
        assert hashtags._tag("#Неожиданный_поворот") == "неожиданныйповорот"
        assert "кириллица" in hashtags.make("кириллица кириллица это просто так", ai_tags=["клип"])
        assert hashtags.channel_tag("Русский канал Live") == "русскийканал"

        with ctx.as_user(auth.local_user().id):
            creator = creators.create({"name": "Русский канал"})
            assert creator["lang"] == "ru"
            assert creators.create({"name": "English channel", "lang": "en"})["lang"] == "en"
            job = jobs.create({"type": "file", "name": "тест"}, {}, enqueue=False,
                              creator=creator["id"], kind="live")
            assert job["options"]["lang"] == "ru"
            source = Path(data) / "source.mp4"
            source.touch()
            job.update(source_path=str(source), duration=6, width=320, height=180, lang="ru")
            clip = dict(meta, id="clip001", status="queued")
            job["clips"] = [clip]
            (Path(job["dir"]) / "clips").mkdir(exist_ok=True)

            def render_stub(_src, _out_dir, _name, clip_options, captions, *_args, **_kwargs):
                assert clip_options["script"] == "ru"
                assert [w["w"] for w in captions] == ["Это", "точно", "клип"]
                ass = render.build_ass(captions, 0, 6, clip_options["hook"], "bounce", ["клип"], 400, 1400,
                                       script=clip_options["script"])
                assert "Noto Sans Bold" in ass and "Как это" in ass and "КЛИП" in ass
                return {}

            with patch.object(brain, "ask_ai", side_effect=RuntimeError("No model in this test")) as ask, \
                    patch.object(render, "render_clip", side_effect=render_stub), \
                    patch.object(alerts, "notify") as notify:
                jobs.render_one(job, clip, words)
                assert clip["status"] == "done", clip.get("error")
                jobs.render_one(job, clip, words)
                notify.assert_called_once_with(f"Клип готов · 00:00:00 от начала записи\n{title}")
                ask.assert_not_called()  # timed Russian captions render even when the text model is busy

        saved = client.put("/api/settings", json={"telegram_token": "test-value", "telegram_chat": "123"}).json()
        assert saved["telegram_token"] is True and saved["telegram_chat"] == "123"
        assert "test-value" not in client.get("/api/settings").text
        import logging
        record = logging.LogRecord("httpx", logging.INFO, "", 0,
                                   'HTTP Request: POST https://api.telegram.org/bottest-value/sendMessage "200 OK"', (), None)
        alerts._BotLogFilter().filter(record)
        assert "test-value" not in record.getMessage()
        assert "/bot<redacted>/sendMessage" in record.getMessage()
        print("Russian profile passed")

    finally:
        try:
            if client is not None:
                client.close()
        finally:
            # Windows cannot remove the temporary SQLite file while pooled handles remain open.
            db.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="peakcut-ru-test-") as data:
        main(data)
