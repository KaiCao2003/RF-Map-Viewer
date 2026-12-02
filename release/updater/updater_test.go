package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

func windowsAsset(version, suffix string) asset {
	return asset{Name: "RF_Map_Viewer-python-" + version + "-full-windows-x64-" + suffix}
}

func TestSelectPackage(t *testing.T) {
	assets := []release{
		{Tag: "python-v1.9.9", Assets: []asset{windowsAsset("1.9.9", "setup.exe")}},
		{Tag: "python-v1.10.2", Assets: []asset{windowsAsset("1.10.2", "setup.exe"), windowsAsset("1.10.2", "build10104-setup.exe"), windowsAsset("1.10.2", "build10103-portable.zip")}},
		{Tag: "python-v1.11.10", Assets: []asset{{Name: "RF_Map_Viewer-python-1.11.10-full-macos-arm64.zip"}}},
		{Tag: "swift-v2.0.0", Assets: []asset{{Name: "RF_Map_Viewer-2.0.0-swift-macos-arm64.zip"}}},
		{Tag: "python-v2.0.0", Prerelease: true, Assets: []asset{windowsAsset("2.0.0", "setup.exe")}},
		{Tag: "python-v3.0.0", Draft: true, Assets: []asset{windowsAsset("3.0.0", "setup.exe")}},
		{Tag: "python-v4.0.0-rc1", Assets: []asset{windowsAsset("4.0.0-rc1", "setup.exe")}},
	}
	for _, tc := range []struct{ component, flavor, want string }{
		{"python", "setup.exe", "1.10.2+10104"}, {"python", "portable.zip", "1.10.2+10103"},
		{"python", "macos", "1.11.10"}, {"swift", "macos", "2.0.0"},
	} {
		got := selectLatest(update{Version: "1.0.0"}, assets, tc.component, tc.flavor)
		if got.id() != tc.want {
			t.Errorf("%s %s: got %s", tc.component, tc.flavor, got.id())
		}
	}
	current := update{Version: "1.10.2", Build: 10105}
	if got := selectLatest(current, assets, "python", "setup.exe"); got != current {
		t.Fatal("attempted a downgrade")
	}
}

func TestDiscoverPublishedPackagesWhenReleaseListIsStale(t *testing.T) {
	const component = "python"
	const currentVersion = "1.11.9"
	const newVersion = "1.11.20"
	windows := windowsAsset(newVersion, "build11122-portable.zip")
	releases := map[string]release{
		"2.0.0":    {Tag: "python-v2.0.0", Draft: true, Assets: []asset{windowsAsset("2.0.0", "build20000-portable.zip")}},
		"1.20.0":   {Tag: "python-v1.20.0", Prerelease: true, Assets: []asset{windowsAsset("1.20.0", "build12000-portable.zip")}},
		"1.12.0":   {Tag: "python-v1.12.0", Assets: []asset{{Name: "RF_Map_Viewer-python-1.12.0-full-macos-arm64.zip"}}},
		newVersion: {Tag: "python-v" + newVersion, Assets: []asset{windows}},
	}
	var requests []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/git/matching-refs/tags/python-v":
			fmt.Fprint(w, `[{"ref":"refs/tags/python-v1.11.20"},{"ref":"refs/tags/python-v1.11.9"},{"ref":"refs/tags/python-v1.12.0"},
				{"ref":"refs/tags/python-v1.20.0"},{"ref":"refs/tags/python-v3.0.0"},{"ref":"refs/tags/python-v2.0.0"},
				{"ref":"refs/tags/swift-v9.0.0"},{"ref":"refs/tags/python-v8.0.0-rc1"}]`)
		case r.URL.Path == "/releases":
			json.NewEncoder(w).Encode([]release{{Tag: "python-v" + currentVersion}})
		case strings.HasPrefix(r.URL.Path, "/releases/tags/python-v"):
			version := strings.TrimPrefix(r.URL.Path, "/releases/tags/python-v")
			requests = append(requests, version)
			if release, ok := releases[version]; ok {
				json.NewEncoder(w).Encode(release)
			} else {
				http.NotFound(w, r)
			}
		default:
			t.Errorf("unexpected request %s", r.URL.Path)
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	for _, test := range []struct {
		flavor        string
		current, want update
		lookup        []string
	}{
		{"portable.zip", update{Version: currentVersion}, update{newVersion, 11122, windows}, []string{"3.0.0", "2.0.0", "1.20.0", "1.12.0", newVersion}},
		{"portable.zip", update{Version: newVersion, Build: 11121}, update{newVersion, 11122, windows}, []string{"3.0.0", "2.0.0", "1.20.0", "1.12.0", newVersion}},
		{"macos", update{Version: currentVersion}, update{Version: "1.12.0", Asset: releases["1.12.0"].Assets[0]}, []string{"3.0.0", "2.0.0", "1.20.0", "1.12.0"}},
		{"macos", update{Version: "1.12.0"}, update{Version: "1.12.0"}, []string{"3.0.0", "2.0.0", "1.20.0"}},
	} {
		requests = nil
		result, err := latestRelease(server.URL+"/releases", component, test.flavor, test.current)
		if err != nil || result != test.want || !slices.Equal(requests, test.lookup) {
			t.Errorf("%s from %s: got %#v, %v, checked %v", test.flavor, test.current.id(), result, err, requests)
		}
	}
}

type redirectTransport struct {
	base      *url.URL
	transport http.RoundTripper
}

func TestPublishedInstallerMatchesStagedDigest(t *testing.T) {
	selected := windowsAsset("1.11.20", "setup.exe")
	selected.Digest, selected.Size = fmt.Sprintf("sha256:%x", sha256.Sum256([]byte("setup"))), 5
	pending := update{Version: "1.11.20", Asset: selected}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/tags/python-v1.11.20" {
			http.NotFound(w, r)
			return
		}
		json.NewEncoder(w).Encode(release{Tag: "python-v1.11.20", Assets: []asset{selected}})
	}))
	defer server.Close()
	if _, err := publishedInstaller(server.URL, pending); err != nil {
		t.Fatal(err)
	}
	pending.Asset.Digest = fmt.Sprintf("sha256:%x", sha256.Sum256([]byte("other")))
	if _, err := publishedInstaller(server.URL, pending); err == nil {
		t.Fatal("accepted a different installer digest")
	}
}

func (r redirectTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	req.URL.Scheme, req.URL.Host = r.base.Scheme, r.base.Host
	return r.transport.RoundTrip(req)
}

func TestCheckDownloadSkipAndRetry(t *testing.T) {
	oldComponent := component
	component = "python"
	t.Cleanup(func() { component = oldComponent })
	payload := "the verified desktop package"
	version := "1.11.20"
	flavor := "build11121-portable.zip"
	bad := false
	requests := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/git/matching-refs/tags/python-v") {
			requests++
			fmt.Fprintf(w, `[{"ref":"refs/tags/python-v%s"}]`, version)
			return
		}
		if strings.HasSuffix(r.URL.Path, "/releases/tags/python-v"+version) {
			requests++
			a := windowsAsset(version, flavor)
			a.Size = int64(len(payload))
			a.Digest = fmt.Sprintf("sha256:%x", sha256.Sum256([]byte(payload)))
			json.NewEncoder(w).Encode(release{Tag: "python-v" + version, Assets: []asset{a}})
			return
		}
		if bad {
			fmt.Fprint(w, "incomplete")
			return
		}
		fmt.Fprint(w, payload)
	}))
	defer server.Close()
	base, _ := url.Parse(server.URL)
	original := http.DefaultTransport
	http.DefaultTransport = redirectTransport{base, original}
	t.Cleanup(func() { http.DefaultTransport = original })
	a := installation{root: t.TempDir(), cache: t.TempDir(), prefs: t.TempDir(), flavor: "portable.zip", current: update{Version: "1.11.19"}}
	now := time.Now()
	var p preferences
	check := func(manual bool, instant time.Time) {
		t.Helper()
		var err error
		p, err = a.read()
		if err == nil {
			err = a.check(&p, manual, instant)
		}
		if err != nil {
			t.Fatal(err)
		}
	}
	check(false, now)
	if requests != 2 || p.Pending == nil || p.Pending.Version != version {
		t.Fatalf("first check: %#v, %d requests", p, requests)
	}
	check(false, now.Add(time.Hour))
	if requests != 2 {
		t.Fatal("automatic check ignored the daily limit")
	}
	if err := a.run([]string{"skip", p.Pending.id()}); err != nil {
		t.Fatal(err)
	}
	check(false, now.Add(25*time.Hour))
	if p.Pending != nil {
		t.Fatal("skipped release was automatically prepared")
	}
	check(true, now.Add(26*time.Hour))
	if p.Pending == nil {
		t.Fatal("manual check did not find skipped release")
	}
	if err := a.run([]string{"skip", p.Pending.id()}); err != nil {
		t.Fatal(err)
	}
	flavor = "build11122-portable.zip"
	check(false, now.Add(51*time.Hour))
	if p.Pending == nil || p.Pending.id() != version+"+11122" {
		t.Fatal("skipping one Windows build also skipped its replacement")
	}
	if err := a.run([]string{"skip", p.Pending.id()}); err != nil {
		t.Fatal(err)
	}

	version = "1.11.21"
	bad = true
	p, _ = a.read()
	if err := a.check(&p, true, now); err == nil {
		t.Fatal("accepted corrupt download")
	}
	entries, _ := os.ReadDir(a.cache)
	if len(entries) != 0 {
		t.Fatalf("left partial downloads: %v", entries)
	}
	bad = false
	check(false, now.Add(27*time.Hour))
	if p.Pending == nil || p.Pending.Version != version {
		t.Fatal("the next release was suppressed")
	}
	path := filepath.Join(a.cache, p.Pending.Asset.Name)
	if err := os.WriteFile(path, []byte("changed in the cache"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := verifiedFile(path, p.Pending.Asset); err == nil {
		t.Fatal("accepted tampered cached update")
	}
}

func put(t *testing.T, path, contents string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(contents), 0600); err != nil {
		t.Fatal(err)
	}
}

func portableArchive(t *testing.T, files map[string]string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "update.zip")
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(f)
	for name, content := range files {
		w, err := z.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write([]byte(content)); err != nil {
			t.Fatal(err)
		}
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	if err := f.Close(); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestPortableReplacementAndRollback(t *testing.T) {
	files := map[string]string{"App/RF Map Viewer.exe": "new", "App/RFMapUpdater.exe": "helper", "App/rfmap-files.txt": "RF Map Viewer.exe\nRFMapUpdater.exe\n", "Resources/README.md": "new readme"}
	pack := portableArchive(t, files)
	for _, fail := range []bool{false, true} {
		root := t.TempDir()
		put(t, filepath.Join(root, "App/RF Map Viewer.exe"), "old")
		put(t, filepath.Join(root, "App/obsolete.dll"), "old library")
		put(t, filepath.Join(root, "App", inventory), "RF Map Viewer.exe\r\nobsolete.dll\r\n")
		put(t, filepath.Join(root, "App/notes/personal.rfmap"), "recording")
		put(t, filepath.Join(root, "other files/result.tc"), "result")
		readme := filepath.Join(root, "Resources/README.md")
		if fail {
			if err := os.MkdirAll(readme, 0700); err != nil {
				t.Fatal(err)
			}
		} else {
			put(t, readme, "old readme")
		}
		err := installPortable(root, pack)
		if (err != nil) != fail {
			t.Fatalf("failure=%v: %v", fail, err)
		}
		want := "new"
		if fail {
			want = "old"
		}
		for name, expected := range map[string]string{"App/RF Map Viewer.exe": want, "App/notes/personal.rfmap": "recording", "other files/result.tc": "result"} {
			b, err := os.ReadFile(filepath.Join(root, name))
			if err != nil || string(b) != expected {
				t.Fatalf("%s: %s %v", name, b, err)
			}
		}
		if _, err := os.Stat(filepath.Join(root, "App/obsolete.dll")); (err == nil) != fail {
			t.Fatal("incorrect obsolete library after replacement")
		}
	}
	files["App/../../outside"] = "invalid"
	if err := unpackPortable(portableArchive(t, files), t.TempDir()); err == nil {
		t.Fatal("accepted escaping ZIP entry")
	}
}
