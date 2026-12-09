package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

const repository = "https://github.com/haziqahmedqasmi/PeakCut.git"
const baseCommit = "9bfd8818ed2399b580c5a0d499a5288d94afe7b9"

var payloadSHA string // Supplied by the reproducible build script.
var required = []string{"Install-PeakCutRU.ps1", "ru_common.ps1", "manifest.json", "peakcut-ru.patch", "previous-ru.patch", "upgrade-ru.patch", "previous-v012-ru.patch", "upgrade-v012-ru.patch", "previous-v013-ru.patch", "upgrade-v013-ru.patch", "previous-v020-ru.patch", "upgrade-v020-ru.patch", "previous-v021-ru.patch", "upgrade-v021-ru.patch", "previous-v022-ru.patch", "upgrade-v022-ru.patch", "previous-v030-ru.patch", "upgrade-v030-ru.patch", "previous-v031-ru.patch", "upgrade-v031-ru.patch", "previous-v040-ru.patch", "upgrade-v040-ru.patch", "previous-v050-ru.patch", "upgrade-v050-ru.patch", "previous-v060-ru.patch", "upgrade-v060-ru.patch", "previous-v070-ru.patch", "upgrade-v070-ru.patch"}

type installation struct {
	Payload    string `json:"payload_sha256,omitempty"`
	Schema     int    `json:"schema"`
	Root       string `json:"root"`
	Tools      string `json:"tools"`
	Repository string `json:"repository"`
	Base       string `json:"base_commit"`
}

func pathKey(p string) string {
	return strings.ToUpper(strings.TrimRight(strings.ReplaceAll(p, "/", `\`), `\`))
}
func validInstallation(m installation) bool {
	root := pathKey(m.Root)
	if m.Schema != 1 || (root != `D:\PEAKCUTRU` && root != `C:\PEAKCUTRU`) || m.Repository != repository || m.Base != baseCommit {
		return false
	}
	prefix := root + "-TOOLS-"
	tools := pathKey(m.Tools)
	if !strings.HasPrefix(tools, prefix) {
		return false
	}
	suffix := strings.TrimPrefix(tools, prefix)
	if len(suffix) != 8 {
		return false
	}
	_, err := hex.DecodeString(suffix)
	return err == nil
}

func readInstallation(path string) (installation, error) {
	var m installation
	data, err := os.ReadFile(path)
	if err != nil {
		return m, err
	}
	// PowerShell JSON may include a UTF-8 BOM.
	data = bytes.TrimPrefix(data, []byte{239, 187, 191})
	if err = json.Unmarshal(data, &m); err != nil {
		return m, err
	}
	if !validInstallation(m) {
		return m, errors.New("маркер установки не соответствует PeakCut RU")
	}
	return m, nil
}

func extractPayload(data []byte, dest, want string) error {
	sum := sha256.Sum256(data)
	if hex.EncodeToString(sum[:]) != want {
		return errors.New("контрольная сумма встроенного пакета не совпала")
	}
	archive, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	allowed := map[string]bool{}
	for _, n := range required {
		allowed[n] = true
	}
	seen := map[string]bool{}
	for _, f := range archive.File {
		if !allowed[f.Name] || seen[f.Name] || !f.Mode().IsRegular() || f.UncompressedSize64 > 8<<20 {
			return fmt.Errorf("недопустимый файл пакета: %s", f.Name)
		}
		seen[f.Name] = true
		in, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(filepath.Join(dest, f.Name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			in.Close()
			return err
		}
		n, copyErr := io.Copy(out, io.LimitReader(in, (8<<20)+1))
		closeErr := out.Close()
		in.Close()
		if copyErr != nil {
			return copyErr
		}
		if closeErr != nil {
			return closeErr
		}
		if n > 8<<20 {
			return errors.New("слишком большой файл пакета")
		}
	}
	for _, n := range required {
		if !seen[n] {
			return fmt.Errorf("в пакете отсутствует %s", n)
		}
	}
	var manifest struct {
		Repository   string `json:"repository"`
		Base         string `json:"base_commit"`
		Hash         string `json:"patch_sha256"`
		Previous     string `json:"previous_patch_sha256"`
		Upgrade      string `json:"upgrade_patch_sha256"`
		PreviousV012 string `json:"previous_v012_sha256"`
		UpgradeV012  string `json:"upgrade_v012_sha256"`
		PreviousV013 string `json:"previous_v013_sha256"`
		UpgradeV013  string `json:"upgrade_v013_sha256"`
		PreviousV020 string `json:"previous_v020_sha256"`
		UpgradeV020  string `json:"upgrade_v020_sha256"`
		PreviousV021 string `json:"previous_v021_sha256"`
		UpgradeV021  string `json:"upgrade_v021_sha256"`
		PreviousV022 string `json:"previous_v022_sha256"`
		UpgradeV022  string `json:"upgrade_v022_sha256"`
		PreviousV030 string `json:"previous_v030_sha256"`
		UpgradeV030  string `json:"upgrade_v030_sha256"`
		PreviousV031 string `json:"previous_v031_sha256"`
		UpgradeV031  string `json:"upgrade_v031_sha256"`
		PreviousV040 string `json:"previous_v040_sha256"`
		UpgradeV040  string `json:"upgrade_v040_sha256"`
		PreviousV050 string `json:"previous_v050_sha256"`
		UpgradeV050  string `json:"upgrade_v050_sha256"`
		PreviousV060 string `json:"previous_v060_sha256"`
		UpgradeV060  string `json:"upgrade_v060_sha256"`
		PreviousV070 string `json:"previous_v070_sha256"`
		UpgradeV070  string `json:"upgrade_v070_sha256"`
	}
	raw, err := os.ReadFile(filepath.Join(dest, "manifest.json"))
	if err != nil {
		return err
	}
	if err = json.Unmarshal(raw, &manifest); err != nil {
		return err
	}
	patch, err := os.ReadFile(filepath.Join(dest, "peakcut-ru.patch"))
	if err != nil {
		return err
	}
	sum = sha256.Sum256(patch)
	if manifest.Repository != repository || manifest.Base != baseCommit || manifest.Hash != hex.EncodeToString(sum[:]) {
		return errors.New("манифест патча не соответствует пакету")
	}
	for name, want := range map[string]string{"previous-ru.patch": manifest.Previous, "upgrade-ru.patch": manifest.Upgrade, "previous-v012-ru.patch": manifest.PreviousV012, "upgrade-v012-ru.patch": manifest.UpgradeV012, "previous-v013-ru.patch": manifest.PreviousV013, "upgrade-v013-ru.patch": manifest.UpgradeV013, "previous-v020-ru.patch": manifest.PreviousV020, "upgrade-v020-ru.patch": manifest.UpgradeV020, "previous-v021-ru.patch": manifest.PreviousV021, "upgrade-v021-ru.patch": manifest.UpgradeV021, "previous-v022-ru.patch": manifest.PreviousV022, "upgrade-v022-ru.patch": manifest.UpgradeV022, "previous-v030-ru.patch": manifest.PreviousV030, "upgrade-v030-ru.patch": manifest.UpgradeV030, "previous-v031-ru.patch": manifest.PreviousV031, "upgrade-v031-ru.patch": manifest.UpgradeV031, "previous-v040-ru.patch": manifest.PreviousV040, "upgrade-v040-ru.patch": manifest.UpgradeV040, "previous-v050-ru.patch": manifest.PreviousV050, "upgrade-v050-ru.patch": manifest.UpgradeV050, "previous-v060-ru.patch": manifest.PreviousV060, "upgrade-v060-ru.patch": manifest.UpgradeV060, "previous-v070-ru.patch": manifest.PreviousV070, "upgrade-v070-ru.patch": manifest.UpgradeV070} {
		data, e := os.ReadFile(filepath.Join(dest, name))
		if e != nil {
			return e
		}
		hash := sha256.Sum256(data)
		if want != hex.EncodeToString(hash[:]) {
			return fmt.Errorf("контрольная сумма %s не совпала", name)
		}
	}
	return nil
}

func portFromSettings(root, override string) (int, error) {
	value := override
	if value == "" {
		raw, err := os.ReadFile(filepath.Join(root, ".env"))
		if err != nil && !os.IsNotExist(err) {
			return 0, err
		}
		for _, line := range strings.Split(string(bytes.TrimPrefix(raw, []byte{239, 187, 191})), "\n") {
			parts := strings.SplitN(strings.TrimSpace(line), "=", 2)
			if len(parts) == 2 && strings.TrimSpace(parts[0]) == "PEAKCUT_PORT" {
				value = strings.Trim(strings.TrimSpace(parts[1]), "\"'")
			}
		}
	}
	if value == "" {
		return 8765, nil
	}
	n, err := strconv.Atoi(value)
	if err != nil || n < 1024 || n > 65535 || n == 11435 {
		return 0, errors.New("неверный PEAKCUT_PORT в настройках")
	}
	return n, nil
}
