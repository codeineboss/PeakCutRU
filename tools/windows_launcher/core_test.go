package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func makePayload(t *testing.T, extra string, duplicate bool, validManifest bool) ([]byte, string) {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	patch := []byte("patch fixture\n")
	sum := sha256.Sum256(patch)
	hash := hex.EncodeToString(sum[:])
	if !validManifest {
		hash = "wrong"
	}
	manifest, _ := json.Marshal(map[string]string{"repository": repository, "base_commit": baseCommit, "patch_sha256": hash, "previous_patch_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_patch_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v012_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v012_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v013_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v013_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v020_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v020_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v021_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v021_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v022_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v022_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v030_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v030_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v031_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v031_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v040_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v040_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v050_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v050_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v060_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v060_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "previous_v070_sha256": fmt.Sprintf("%x", sha256.Sum256(nil)), "upgrade_v070_sha256": fmt.Sprintf("%x", sha256.Sum256(nil))})
	files := map[string][]byte{"Install-PeakCutRU.ps1": []byte("param()\r\n"), "ru_common.ps1": []byte("# helper\n"), "manifest.json": manifest, "peakcut-ru.patch": patch}
	for _, name := range required {
		f, err := w.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		f.Write(files[name])
	}
	if extra != "" {
		f, _ := w.Create(extra)
		f.Write([]byte("outside"))
	}
	if duplicate {
		f, _ := w.Create(required[0])
		f.Write([]byte("duplicate"))
	}
	w.Close()
	data := b.Bytes()
	sum = sha256.Sum256(data)
	return data, hex.EncodeToString(sum[:])
}
func TestPayloadIntegrityAndFileBoundaries(t *testing.T) {
	for _, tc := range []struct {
		name, extra               string
		duplicate, manifest, good bool
	}{{"valid", "", false, true, true}, {"traversal", "../outside.ps1", false, true, false}, {"absolute", "/outside.ps1", false, true, false}, {"duplicate", "", true, true, false}, {"wrong_patch_hash", "", false, false, false}} {
		t.Run(tc.name, func(t *testing.T) {
			data, sum := makePayload(t, tc.extra, tc.duplicate, tc.manifest)
			dir := t.TempDir()
			err := extractPayload(data, dir, sum)
			if (err == nil) != tc.good {
				t.Fatalf("result %v", err)
			}
		})
	}
	data, _ := makePayload(t, "", false, true)
	if extractPayload(data, t.TempDir(), "tampered") == nil {
		t.Fatal("tampered payload accepted")
	}
	data, sum := makePayload(t, "", false, true)
	dir := t.TempDir()
	target := filepath.Join(dir, required[0])
	os.WriteFile(target, []byte("existing user file"), 0600)
	if extractPayload(data, dir, sum) == nil {
		t.Fatal("existing file overwritten")
	}
	got, _ := os.ReadFile(target)
	if string(got) != "existing user file" {
		t.Fatal("existing file was changed")
	}
}
func TestOnlyOwnedInstallationsAreUsed(t *testing.T) {
	good := installation{Schema: 1, Root: `D:\PeakCutRU`, Tools: `D:\PeakCutRU-Tools-12ab34ef`, Repository: repository, Base: baseCommit}
	if !validInstallation(good) {
		t.Fatal("valid marker refused")
	}
	for _, change := range []func(*installation){func(m *installation) { m.Root = `D:\OtherProject` }, func(m *installation) { m.Tools = `C:\OtherTools-12ab34ef` }, func(m *installation) { m.Tools = `D:\PeakCutRU-Tools-..\Other` }, func(m *installation) { m.Repository = "foreign" }, func(m *installation) { m.Base = "foreign" }, func(m *installation) { m.Schema = 0 }} {
		m := good
		change(&m)
		if validInstallation(m) {
			t.Fatalf("foreign marker accepted: %+v", m)
		}
	}
	dir := t.TempDir()
	p := filepath.Join(dir, "маркер.json")
	raw, _ := json.Marshal(good)
	os.WriteFile(p, append([]byte{239, 187, 191}, raw...), 0600)
	if _, err := readInstallation(p); err != nil {
		t.Fatal(err)
	}
}
func TestSettingsAreReadWithoutEvaluation(t *testing.T) {
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, ".env"), []byte("PEAKCUT_PORT='9876'\nPEAKCUT_DATA=$(untrusted)\n"), 0600)
	p, err := portFromSettings(dir, "")
	if err != nil || p != 9876 {
		t.Fatal(p, err)
	}
	p, err = portFromSettings(dir, "8765")
	if err != nil || p != 8765 {
		t.Fatal(p, err)
	}
	for _, value := range []string{"$(untrusted)", "11435", "65536", "80"} {
		if _, err := portFromSettings(dir, value); err == nil {
			t.Fatal("invalid setting accepted", value)
		}
	}
}

func TestRealDistributionPayload(t *testing.T) {
	data, err := os.ReadFile("payload.zip")
	if os.IsNotExist(err) {
		t.Skip("generated by build_windows_launcher.py")
	}
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(data)
	dir := t.TempDir()
	if err = extractPayload(data, dir, hex.EncodeToString(sum[:])); err != nil {
		t.Fatal(err)
	}
	installer, err := os.ReadFile(filepath.Join(dir, "Install-PeakCutRU.ps1"))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(installer, []byte("$ResultPath")) || !bytes.Contains(installer, []byte("-NonInteractive")) {
		t.Fatal("wrong installer was embedded")
	}
}

func TestLatestMigrationPayloadCannotBeChanged(t *testing.T) {
	for _, name := range []string{"previous-v022-ru.patch", "upgrade-v022-ru.patch", "previous-v030-ru.patch", "upgrade-v030-ru.patch", "previous-v031-ru.patch", "upgrade-v031-ru.patch", "previous-v040-ru.patch", "upgrade-v040-ru.patch", "previous-v050-ru.patch", "upgrade-v050-ru.patch", "previous-v060-ru.patch", "upgrade-v060-ru.patch", "previous-v070-ru.patch", "upgrade-v070-ru.patch"} {
		t.Run(name, func(t *testing.T) {
			data, _ := makePayload(t, "", false, true)
			source, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
			if err != nil {
				t.Fatal(err)
			}
			var changed bytes.Buffer
			writer := zip.NewWriter(&changed)
			for _, file := range source.File {
				in, err := file.Open()
				if err != nil {
					t.Fatal(err)
				}
				body := new(bytes.Buffer)
				_, err = body.ReadFrom(in)
				in.Close()
				if err != nil {
					t.Fatal(err)
				}
				out, err := writer.Create(file.Name)
				if err != nil {
					t.Fatal(err)
				}
				if file.Name == name {
					out.Write([]byte("changed upgrade"))
				} else {
					out.Write(body.Bytes())
				}
			}
			if err = writer.Close(); err != nil {
				t.Fatal(err)
			}
			modified := changed.Bytes()
			sum := sha256.Sum256(modified)
			if extractPayload(modified, t.TempDir(), hex.EncodeToString(sum[:])) == nil {
				t.Fatal("migration checksum was not enforced")
			}
		})
	}
}
