"""Small helpers for what is safe to show a user."""
import re

_PATH = re.compile(r"(?:[A-Za-z]:)?[\\/][^\s'\"]*[\\/][^\s'\"]+")
# yt-dlp's own wording, meant for its developers rather than for PeakCut's users
_NO_FORMATS = re.compile(r"no video formats found", re.I)
_REPORT = re.compile(r"[;.]?\s*please report this issue on.*", re.I | re.S)
_PREFIX = re.compile(r"^\s*ERROR:\s*(?:\[[^\]]*\]\s*(?:[\w-]+:\s*)?)?")
NO_FORMATS = ("The site didn't hand over this video's picture and sound. If it's a live stream that has only just "
              "started or ended, try again in a few minutes.")
_AGE = re.compile(r"confirm your age|age[ -]restricted|inappropriate for some users|requires age verification", re.I)
_LOGIN = re.compile(r"login required|sign in to view|sign in if|log in to (?:view|watch)|only available to registered users|cookies are no longer valid", re.I)


def youtube_needs_login(error):
    return bool(_AGE.search(str(error)) or _LOGIN.search(str(error)))


def youtube_session_error(error):
    from . import config
    if _AGE.search(str(error)):
        return ("YouTube требует подтверждения возраста. Проверьте, что видео доступно вашему аккаунту, затем "
                "подключите свежий cookies.txt: Настройки → Загрузка видео. Подключение cookies не отменяет ограничения аккаунта."
                if config.RUSSIAN_PROFILE else
                "YouTube requires an age-verified account. Make sure this account can watch the video, then import fresh cookies in Settings → Video downloads.")
    return ("YouTube не принял сохранённую сессию или не разрешил загрузку. Проверьте доступ к видео в своём аккаунте "
            "и обновите cookies.txt: Настройки → Загрузка видео."
            if config.RUSSIAN_PROFILE else
            "YouTube did not accept the saved session or allow the download. Check account access and replace the cookies in Settings → Video downloads.")


def friendly(e, limit=600) -> str:
    """An error message for the user: trimmed, with any server file paths and yt-dlp's developer notes removed. A
    missing ffmpeg, which Windows reports only as "the system cannot find the file specified", is said in plain words
    with what to do."""
    from . import tools
    told = tools.explain(e)
    if told:
        return told
    s = str(e)
    if youtube_needs_login(s) and re.search(r'youtube|confirm your age|inappropriate for some users', s, re.I):
        return youtube_session_error(s)[:limit]
    if _NO_FORMATS.search(s):
        return NO_FORMATS[-limit:]
    s = _PREFIX.sub("", _REPORT.sub("", s)).strip() or s
    return _PATH.sub("[file]", s[-limit:])
