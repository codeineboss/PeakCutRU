PeakCut RU — Windows GUI installer / launcher

The user downloads PeakCutRU-Setup.exe and double-clicks it. First run verifies
and extracts the embedded twenty-six-file distribution, invokes the existing installer
noninteractively with -File, creates a desktop shortcut, starts the local app,
and opens its browser UI after /healthz and Russian /api/status are ready.
Later launches reuse the validated installation and an already running RU app.
Closing the launcher after readiness leaves the app running in the background.
During preparation, cancelling terminates only the job created by this launcher.

The small EXE embeds installer scripts, manifest.json, peakcut-ru.patch and twenty-two source/upgrade patches.
Dependencies and models are downloaded during setup. The old full ZIP remains
available separately. Telegram credentials and user databases are never bundled.

Build from the repository root with Python 3.12 and a real Go 1.23+ toolchain:
    python tools/build_windows_launcher.py --go PATH_TO_GO
No external Go packages or resource compiler are needed. The builder writes a
minimal AMD64 COFF resource containing app.manifest, tests the core, compiles
Windows/amd64 GUI PE, and verifies its actual resource-directory manifest,
embedded payload and pinned SHA-256. Generated payload.zip and .syso are ignored.
Output: downloads/PeakCutRU-Setup.exe, .exe.sha256 and .exe.build.json.
The JSON records hashes of the exact source files and embedded distribution.

Tests: ownership marker validation, invalid/foreign roots, ZIP traversal and
duplicates, refusal to overwrite existing files, corrupt manifests/payloads,
real embedded package extraction, non-evaluating port settings. PowerShell
scripts are parsed separately; prepare.ps1 was invoked in real PowerShell on
Linux with Cyrillic and spaces in both script and result paths.

Limit: the builder is Linux. The actual GUI, Windows 10/11, winget, UAC, COM
shortcuts and native process/job lifetimes have not been exercised on Windows.
The EXE is unsigned. Current application test results are recorded in the
release verification report; this file describes packaging and its limits.

The Go runtime BSD license is embedded as NOTICE.txt and written to the user-owned
LOCALAPPDATA/PeakCutRU/licenses/Go-LICENSE.txt folder during launch.

Version 0.1.2: unknown listeners on the preferred Ollama port are skipped,
not adopted or killed. An owned marker preserves its chosen port and strict
PID/start-time/executable/model-dir identity. Executable links are resolved.
The app port is excluded; a free port is selected from 11435..11499. Only saved
Ollama addresses belonging to the previous managed endpoint are migrated;
models, key and unrelated provider/address choices are preserved.

previous-ru.patch is the exact frozen distribution; upgrade-ru.patch changes
only three Windows scripts. Both are verified against manifest hashes before
checkout changes. An upgrade requires reverse applicability of the old patch
and git apply --check --index of the delta, then atomic --index application.
ready.json contains the successful payload SHA; a different payload triggers
setup instead of silently retaining old launch scripts.

Additional tests: tests/test_windows_ollama.ps1 simulates process/network/mutex
boundaries and tests occupied ports, persisted ownership, PID reuse, aliases
and saved AI settings. tests/test_windows_upgrade.ps1 exercises fresh install,
legacy upgrade, repeat, unrelated edits and refusal of changed launch scripts
using real local Git and the actual full/delta patches.

Version 0.1.3: normal setup no longer runs development test_russian_profile.py.
It verifies the actual Russian model files and retains real model benchmarking.
The development test explicitly closes TestClient and disposes the SQLAlchemy
engine before TemporaryDirectory cleanup; this prevents Windows SQLite locks.
The successful test had three open DB file descriptors on Linux before the fix
and zero afterwards. Full/delta migrations are shipped for both the original
build and 0.1.2; both paths, repeated upgrades and edits are tested with real Git.

Version 0.2.0: Russian personal workspace, Advanced section and in-app help.
A completed 0.1.3 ready payload can receive a UI-only update while recording.
The installer validates ownership and reverse applicability of that precise
release before applying the checked atomic Git migration; loaded backend and
dependencies are unchanged. Build asserts the 0.1.3 delta touches only
web/index.html and tools/install_ru.ps1. Older/incomplete installations retain
full dependency setup. An already completed new UI migration can be retried.

Version 0.2.1: backend download cache fix and low-contrast camera detection.
Updating this release requires a closed app: a known running RU app is reported
in the GUI before extraction/setup; the installer also acquires the same named
application mutex before applying any checkout patch. It releases that guard
only before invoking the normal setup/launch child, whose own guard takes over.
No app is killed. The previous UI-only shortcut is removed for this backend update.
A frozen 0.2.0 migration is included in addition to 0.1.1/0.1.2/0.1.3.

Version 0.2.2: Russian saved/new notifications, stable embedded-player lifecycle,
explicit preview controls and whole-video ranking for long local Ollama videos.
A frozen 0.2.1 migration is included. The closed-app backend update requirement
remains; data and model dependencies are reused and no existing app is killed.

Version 0.3.0: the verified payload also carries a frozen 0.2.2 source patch
and its matching migration. All earlier supported migrations remain included.
An update requires the application to be closed; it preserves data, .env,
installed models and unrelated personal edits. Edited application files that
conflict with the upgrade are retained and the update is refused before it
partially changes files. Native Windows execution still needs a Windows check.

Version 0.3.1: Russian speech repair release. The verified eighteen-file payload
also includes the exact frozen 0.3.0 patch and its matching checked migration.
Updating requires the app to be closed and preserves saved settings, data,
models and unrelated personal edits. Edited files that conflict with the
ASR update cause refusal before any partial changes. Native Windows execution
still needs a Windows check.

Version 0.4.0: the verified twenty-file payload includes the exact frozen
0.3.1 patch and its matching checked migration. The release adds more VOD clips
and manual timeline editing. Updating requires a closed app and preserves
saved settings, existing clips and original source videos. Conflicting local
application edits cause refusal before any partial change. Native Windows
execution still needs a Windows check.

Version 0.5.0: the verified twenty-two-file payload includes the exact frozen
0.4.0 patch and its matching checked migration. Updating requires a closed app
and preserves settings, installed models, clips and original source videos.
Conflicting local application or installer edits cause refusal before any
partial change. Native Windows execution still needs a Windows check.

Version 0.6.0: the verified twenty-four-file payload includes the exact frozen
0.5.0 patch and its matching checked migration. Updating requires a closed app
and preserves settings, installed models, recordings, clips and source videos.
The release adds a full-video timeline and clean exports without generated text.
Conflicting personal application edits cause refusal before any partial change.
Native Windows execution still needs a Windows check.

Version 0.7.0: the verified twenty-six-file payload includes the exact frozen
0.6.0 patch and its matching checked migration. The release clarifies styles
with distinct layout previews and usable source framing controls. Updating
requires a closed app and preserves settings, installed models, recordings,
clips and source videos. Conflicting personal application edits cause refusal
before any partial change. Native Windows execution still needs a Windows check.

Version 0.7.1 adds owner-scoped YouTube cookie import, keeps public downloads anonymous,
and preserves the exact 0.7.0 snapshot. The 28-file package verifies twelve upgrade pairs.
Native Windows execution is not verified on the Linux build machine.
