//go:build windows

package main

import (
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

//go:embed payload.zip
var payload []byte

//go:embed prepare.ps1
var prepareScript []byte

//go:embed shortcut.ps1
var shortcutScript []byte

//go:embed NOTICE.txt
var runtimeNotice []byte
var user32 = syscall.NewLazyDLL("user32.dll")
var kernel32 = syscall.NewLazyDLL("kernel32.dll")
var shell32 = syscall.NewLazyDLL("shell32.dll")
var (
	createWindow = user32.NewProc("CreateWindowExW")
	setText      = user32.NewProc("SetWindowTextW")
	send         = user32.NewProc("SendMessageW")
	post         = user32.NewProc("PostMessageW")
	enable       = user32.NewProc("EnableWindow")
	messageBox   = user32.NewProc("MessageBoxW")
	closeHandle  = kernel32.NewProc("CloseHandle")
)
var window, statusControl, logControl, primaryButton, logButton uintptr
var ui struct {
	sync.Mutex
	status, logPath, url      string
	working, ready, cancelled bool
	job                       uintptr
}

const updateMessage = 0x8001

func wide(s string) *uint16 {
	p, _ := syscall.UTF16PtrFromString(strings.ReplaceAll(s, "\x00", ""))
	return p
}
func textWindow(h uintptr, s string) { setText.Call(h, uintptr(unsafe.Pointer(wide(s)))) }
func box(text string, flags uintptr) uintptr {
	r, _, _ := messageBox.Call(window, uintptr(unsafe.Pointer(wide(text))), uintptr(unsafe.Pointer(wide("PeakCut RU"))), flags)
	return r
}
func update(status string) {
	ui.Lock()
	ui.status = status
	ui.Unlock()
	post.Call(window, updateMessage, 0, 0)
}
func systemExe(name string) string {
	root := os.Getenv("SystemRoot")
	if root == "" {
		root = `C:\Windows`
	}
	return filepath.Join(root, "System32", name)
}
func powershell() string { return systemExe(`WindowsPowerShell\v1.0\powershell.exe`) }
func openBrowser(url string) {
	shell32.NewProc("ShellExecuteW").Call(window, uintptr(unsafe.Pointer(wide("open"))), uintptr(unsafe.Pointer(wide(url))), 0, 0, 1)
}

func refresh() {
	ui.Lock()
	status, log, url, working, ready := ui.status, ui.logPath, ui.url, ui.working, ui.ready
	ui.Unlock()
	textWindow(statusControl, status)
	if ready {
		textWindow(primaryButton, "Открыть PeakCut RU")
	} else {
		textWindow(primaryButton, "Повторить установку")
	}
	flag := uintptr(1)
	if working {
		flag = 0
	}
	enable.Call(primaryButton, flag)
	flag = 0
	if log != "" {
		flag = 1
	}
	enable.Call(logButton, flag)
	if log != "" {
		f, err := os.Open(log)
		if err == nil {
			info, _ := f.Stat()
			if info != nil && info.Size() > 28000 {
				f.Seek(-28000, io.SeekEnd)
			}
			data, _ := io.ReadAll(io.LimitReader(f, 30000))
			f.Close()
			textWindow(logControl, strings.ToValidUTF8(string(data), "�"))
			send.Call(logControl, 0xB1, ^uintptr(0), ^uintptr(0))
			send.Call(logControl, 0xB7, 0, 0)
		}
	}
	_ = url
}

type wndClass struct {
	Size, Style                        uint32
	Procedure                          uintptr
	ClassExtra, WindowExtra            int32
	Instance, Icon, Cursor, Background uintptr
	Menu, Name                         *uint16
	SmallIcon                          uintptr
}
type winMessage struct {
	Window         uintptr
	Message        uint32
	WParam, LParam uintptr
	Time           uint32
	X, Y           int32
	Private        uint32
}

func windowProc(h uintptr, msg uint32, w, l uintptr) uintptr {
	switch msg {
	case updateMessage:
		refresh()
		return 0
	case 0x111:
		switch w & 0xffff {
		case 1:
			ui.Lock()
			ready, url, working := ui.ready, ui.url, ui.working
			ui.Unlock()
			if ready {
				openBrowser(url)
			} else if !working {
				go flow(true)
			}
		case 2:
			ui.Lock()
			log := ui.logPath
			ui.Unlock()
			if log != "" {
				c := exec.Command(systemExe("notepad.exe"), log)
				if c.Start() == nil {
					c.Process.Release()
				}
			}
		case 3:
			post.Call(h, 0x10, 0, 0)
		}
		return 0
	case 0x10:
		ui.Lock()
		working, job := ui.working, ui.job
		ui.Unlock()
		if working {
			if job == 0 {
				box("Подготовка ещё начинается или завершается. Подождите несколько секунд; окно можно свернуть.", 0x40)
				return 0
			}
			if box("Остановить подготовку? Уже созданные файлы сохранятся. Для повторной попытки откройте этот EXE ещё раз.", 0x24) != 6 {
				return 0
			}
			ui.Lock()
			ui.cancelled = true
			job = ui.job
			ui.Unlock()
			stopOwnedJob()
		}
		user32.NewProc("DestroyWindow").Call(h)
		return 0
	case 2:
		user32.NewProc("PostQuitMessage").Call(0)
		return 0
	}
	r, _, _ := user32.NewProc("DefWindowProcW").Call(h, uintptr(msg), w, l)
	return r
}

func main() {
	runtime.LockOSThread()
	mutex, _, last := kernel32.NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(wide(`Local\PeakCutRU.DesktopLauncher`))))
	if mutex != 0 {
		defer closeHandle.Call(mutex)
	}
	if last == syscall.Errno(183) {
		box("Окно PeakCut RU уже открыто. Проверьте панель задач.", 0x40)
		return
	}
	instance, _, _ := kernel32.NewProc("GetModuleHandleW").Call(0)
	cursor, _, _ := user32.NewProc("LoadCursorW").Call(0, 32512)
	icon, _, _ := user32.NewProc("LoadIconW").Call(0, 32512)
	class := wide("PeakCutRULauncher")
	wc := wndClass{Procedure: syscall.NewCallback(windowProc), Instance: instance, Cursor: cursor, Icon: icon, SmallIcon: icon, Background: 6, Name: class}
	wc.Size = uint32(unsafe.Sizeof(wc))
	if r, _, _ := user32.NewProc("RegisterClassExW").Call(uintptr(unsafe.Pointer(&wc))); r == 0 {
		box("Не удалось создать окно установщика.", 0x10)
		return
	}
	window, _, _ = createWindow.Call(0, uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(wide("PeakCut RU — установка и запуск"))), 0x10CA0000, 0x80000000, 0x80000000, 670, 425, 0, 0, instance, 0)
	if window == 0 {
		box("Не удалось открыть окно установщика.", 0x10)
		return
	}
	control := func(kind, title string, style uintptr, x, y, w, h, id int) uintptr {
		v, _, _ := createWindow.Call(0, uintptr(unsafe.Pointer(wide(kind))), uintptr(unsafe.Pointer(wide(title))), 0x50000000|style, uintptr(x), uintptr(y), uintptr(w), uintptr(h), window, uintptr(id), instance, 0)
		return v
	}
	statusControl = control("STATIC", "Подготовка PeakCut RU…", 0, 18, 15, 625, 70, 10)
	logControl = control("EDIT", "", 0x200000|0x800|0x4|0x40|0x100000, 18, 94, 625, 225, 11)
	send.Call(logControl, 0xC5, 60000, 0)
	primaryButton = control("BUTTON", "Подготовка…", 0, 18, 335, 240, 32, 1)
	logButton = control("BUTTON", "Открыть журнал", 0, 270, 335, 170, 32, 2)
	control("BUTTON", "Закрыть", 0, 452, 335, 190, 32, 3)
	font, _, _ := syscall.NewLazyDLL("gdi32.dll").NewProc("CreateFontW").Call(18, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, uintptr(unsafe.Pointer(wide("Segoe UI"))))
	for _, h := range []uintptr{statusControl, logControl, primaryButton, logButton} {
		send.Call(h, 0x30, font, 1)
	}
	enable.Call(primaryButton, 0)
	enable.Call(logButton, 0)
	go func() {
		for {
			time.Sleep(700 * time.Millisecond)
			post.Call(window, updateMessage, 0, 0)
		}
	}()
	go flow(false)
	var message winMessage
	for {
		r, _, _ := user32.NewProc("GetMessageW").Call(uintptr(unsafe.Pointer(&message)), 0, 0, 0)
		if int32(r) <= 0 {
			break
		}
		user32.NewProc("TranslateMessage").Call(uintptr(unsafe.Pointer(&message)))
		user32.NewProc("DispatchMessageW").Call(uintptr(unsafe.Pointer(&message)))
	}
	// Jobs deliberately have no KILL_ON_JOB_CLOSE: a running app survives closing this launcher.
	ui.Lock()
	job := ui.job
	ui.Unlock()
	if job != 0 {
		closeHandle.Call(job)
	}
}

func startCommand(logPath string, args ...string) (*exec.Cmd, <-chan error, error) {
	ui.Lock()
	cancelled := ui.cancelled
	ui.Unlock()
	if cancelled {
		return nil, nil, errors.New("подготовка отменена")
	}
	log, err := os.OpenFile(logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
	if err != nil {
		return nil, nil, err
	}
	cmd := exec.Command(powershell(), append([]string{"-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"}, args...)...)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x00000010}
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "GIT_TERMINAL_PROMPT=0")
	cmd.Stdout = log
	cmd.Stderr = log
	if err = cmd.Start(); err != nil {
		log.Close()
		return nil, nil, err
	}
	log.Close()
	job, _, _ := kernel32.NewProc("CreateJobObjectW").Call(0, 0)
	if job != 0 {
		process, _, _ := kernel32.NewProc("OpenProcess").Call(0x0101, 0, uintptr(cmd.Process.Pid))
		ok := uintptr(0)
		if process != 0 {
			ok, _, _ = kernel32.NewProc("AssignProcessToJobObject").Call(job, process)
			closeHandle.Call(process)
		}
		if ok == 0 {
			closeHandle.Call(job)
			job = 0
		}
	}
	if job == 0 {
		cmd.Process.Kill()
		cmd.Wait()
		return nil, nil, errors.New("Windows не разрешила безопасно управлять процессом установщика")
	}
	ui.Lock()
	ui.job = job
	cancelled = ui.cancelled
	ui.Unlock()
	if cancelled {
		stopOwnedJob()
		cmd.Wait()
		closeHandle.Call(job)
		ui.Lock()
		ui.job = 0
		ui.Unlock()
		return nil, nil, errors.New("подготовка отменена")
	}
	done := make(chan error, 1)
	go func() {
		err := cmd.Wait()
		if err != nil {
			kernel32.NewProc("TerminateJobObject").Call(job, 1)
		}
		ui.Lock()
		if ui.job == job {
			ui.job = 0
		}
		ui.Unlock()
		if job != 0 {
			closeHandle.Call(job)
		}
		done <- err
	}()
	return cmd, done, nil
}

func stopOwnedJob() {
	ui.Lock()
	if ui.job != 0 {
		kernel32.NewProc("TerminateJobObject").Call(ui.job, 1)
	}
	ui.Unlock()
}

func waitCommand(log string, args ...string) error {
	_, done, err := startCommand(log, args...)
	if err != nil {
		return err
	}
	return <-done
}
func writeLog(path, text string) {
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	if err == nil {
		fmt.Fprintln(f, text)
		f.Close()
	}
}
func matchingMarker(m installation) bool {
	actual, err := readInstallation(m.Root + ".install.json")
	return err == nil && pathKey(actual.Tools) == pathKey(m.Tools)
}
func appReady(port int) bool {
	client := &http.Client{Timeout: 2 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	prefix := fmt.Sprintf("http://127.0.0.1:%d", port)
	r, err := client.Get(prefix + "/healthz")
	if err != nil {
		return false
	}
	var health struct {
		OK bool `json:"ok"`
	}
	err = json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(&health)
	r.Body.Close()
	if err != nil || r.StatusCode != 200 || !health.OK {
		return false
	}
	r, err = client.Get(prefix + "/api/status")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	var status struct {
		Speech map[string]struct {
			Default bool `json:"default"`
		} `json:"speech"`
	}
	return r.StatusCode == 200 && json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(&status) == nil && status.Speech["ru"].Default
}

func flow(repair bool) {
	ui.Lock()
	if ui.working {
		ui.Unlock()
		return
	}
	ui.working = true
	ui.ready = false
	ui.cancelled = false
	ui.Unlock()
	var logPath string
	fail := func(err error) {
		stopOwnedJob()
		if logPath != "" {
			writeLog(logPath, "Ошибка: "+err.Error())
		}
		ui.Lock()
		ui.working = false
		ui.ready = false
		ui.status = "Не удалось завершить подготовку: " + err.Error() + ". Подробности — в журнале."
		ui.Unlock()
		post.Call(window, updateMessage, 0, 0)
	}
	base := os.Getenv("LOCALAPPDATA")
	if base == "" {
		fail(errors.New("не найдена папка LOCALAPPDATA"))
		return
	}
	base = filepath.Join(base, "PeakCutRU")
	logs := filepath.Join(base, "logs")
	if err := os.MkdirAll(logs, 0700); err != nil {
		fail(err)
		return
	}
	licenses := filepath.Join(base, "licenses")
	if err := os.MkdirAll(licenses, 0700); err != nil {
		fail(err)
		return
	}
	if err := os.WriteFile(filepath.Join(licenses, "Go-LICENSE.txt"), runtimeNotice, 0600); err != nil {
		fail(err)
		return
	}
	logPath = filepath.Join(logs, "launcher-"+time.Now().Format("20060102-150405.000000")+".log")
	writeLog(logPath, "PeakCut RU: установка и запуск. Команды вручную вводить не нужно.")
	ui.Lock()
	ui.logPath = logPath
	ui.Unlock()
	m, readyErr := readInstallation(filepath.Join(base, "ready.json"))
	if readyErr == nil && matchingMarker(m) && (m.Payload != payloadSHA || repair) {
		port, err := portFromSettings(m.Root, os.Getenv("PEAKCUT_PORT"))
		if err != nil {
			fail(err)
			return
		}
		if appReady(port) {
			fail(errors.New("перед обновлением остановите запись и закройте PeakCut через Настройки → Приложение → Закрыть PeakCut, затем повторите установку"))
			return
		}
	}
	if readyErr != nil || !matchingMarker(m) || m.Payload != payloadSHA || repair {
		if readyErr == nil && matchingMarker(m) {
			update("Обновляю PeakCut RU и проверяю зависимости. Существующие модели, записи и настройки сохраняются.")
		} else {
			update("Первый запуск: проверка компьютера и установка зависимостей. Модели загрузятся автоматически; это может занять несколько минут.")
		}
		dir, err := os.MkdirTemp(base, "package-")
		if err != nil {
			fail(err)
			return
		}
		if err = extractPayload(payload, dir, payloadSHA); err != nil {
			fail(err)
			return
		}
		result := filepath.Join(dir, "result.json")
		runner := filepath.Join(dir, "prepare.ps1")
		if err = os.WriteFile(runner, prepareScript, 0600); err != nil {
			fail(err)
			return
		}
		args := []string{"-Installer", filepath.Join(dir, "Install-PeakCutRU.ps1"), "-ResultFile", result}
		if err = waitCommand(logPath, append([]string{runner}, args...)...); err != nil {
			fail(err)
			return
		}
		m, err = readInstallation(result)
		if err != nil {
			fail(err)
			return
		}
		if !matchingMarker(m) {
			fail(errors.New("установка завершилась без ожидаемого маркера"))
			return
		}
		if err = installShortcut(m, dir, logPath); err != nil {
			fail(err)
			return
		}
		m.Payload = payloadSHA
		data, _ := json.MarshalIndent(m, "", "  ")
		if err = os.WriteFile(filepath.Join(base, "ready.json"), data, 0600); err != nil {
			fail(err)
			return
		}
	}
	port, err := portFromSettings(m.Root, os.Getenv("PEAKCUT_PORT"))
	if err != nil {
		fail(err)
		return
	}
	url := fmt.Sprintf("http://localhost:%d/app", port)
	var childDone <-chan error
	if !appReady(port) {
		update("Запускаю PeakCut RU и локальную модель. Окно браузера откроется автоматически.")
		_, done, err := startCommand(logPath, filepath.Join(m.Root, "tools", "start_ru.ps1"), "-SkipBrowser")
		if err != nil {
			fail(err)
			return
		}
		childDone = done
		deadline := time.Now().Add(150 * time.Second)
		ready := false
		for time.Now().Before(deadline) {
			if appReady(port) {
				ready = true
				break
			}
			select {
			case err := <-done:
				childDone = nil
				if appReady(port) {
					ready = true
				} else {
					if err == nil {
						err = errors.New("приложение завершилось до запуска сервера")
					}
					fail(err)
					return
				}
			default:
			}
			if ready {
				break
			}
			time.Sleep(time.Second)
		}
		if !ready {
			fail(errors.New("сервер не ответил за 150 секунд; проверьте журнал"))
			return
		}
	}
	ui.Lock()
	ui.working = false
	ui.ready = true
	ui.url = url
	ui.status = "PeakCut RU работает. Ярлык создан на рабочем столе. Это окно можно закрыть: приложение продолжит работать в фоне."
	ui.Unlock()
	writeLog(logPath, "Приложение готово: "+url)
	post.Call(window, updateMessage, 0, 0)
	openBrowser(url)
	if childDone != nil {
		go func() {
			err := <-childDone
			if err != nil {
				fail(err)
				return
			}
			ui.Lock()
			ui.ready = false
			ui.status = "Приложение остановлено. Нажмите «Повторить установку» для проверки и запуска."
			ui.Unlock()
			post.Call(window, updateMessage, 0, 0)
		}()
	}
}

func installShortcut(m installation, dir, log string) error {
	source, err := os.Executable()
	if err != nil {
		return err
	}
	data, err := os.ReadFile(source)
	if err != nil {
		return err
	}
	digest := sha256.Sum256(data)
	target := filepath.Join(m.Tools, fmt.Sprintf("PeakCutRU-%x.exe", digest[:6]))
	if existing, e := os.ReadFile(target); e != nil || sha256.Sum256(existing) != digest {
		f, e := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
		if e != nil {
			return e
		}
		_, err = f.Write(data)
		f.Close()
		if err != nil {
			return err
		}
	}

	p := filepath.Join(dir, "shortcut.ps1")
	if err = os.WriteFile(p, shortcutScript, 0600); err != nil {
		return err
	}
	return waitCommand(log, p, "-Executable", target, "-Root", m.Root)
}
