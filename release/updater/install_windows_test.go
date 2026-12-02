package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"testing"
	"time"
)

// The copied test executable exercises the same main/worker entry points as
// the bundled binary, including Windows file locks and the detached handoff.
func TestMain(m *testing.M) {
	component, currentVersion, currentBuild = "python", "1.11.19", "11120"
	if len(os.Args) > 1 {
		switch os.Args[1] {
		case "apply", "identity":
			main()
			return
		case "hold-viewer":
			io.Copy(io.Discard, os.Stdin)
			return
		}
	}
	os.Exit(m.Run())
}

func TestPortableWorkerWaitsForViewer(t *testing.T) {
	t.Setenv("AppData", t.TempDir())
	t.Setenv("LocalAppData", t.TempDir())
	root := filepath.Join(t.TempDir(), "My Portable Viewer")
	viewer := filepath.Join(root, "App", "RF Map Viewer.exe")
	put(t, viewer, "old")
	put(t, filepath.Join(root, "App", inventory), "RF Map Viewer.exe\nRFMapUpdater.exe\n")
	put(t, filepath.Join(root, "Resources", "README.md"), "old readme")
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	binary, err := os.ReadFile(exe)
	if err != nil {
		t.Fatal(err)
	}
	a, err := locate(root)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(a.bundledHelper(), binary, 0700); err != nil {
		t.Fatal(err)
	}
	pack := portableArchive(t, map[string]string{
		"App/RF Map Viewer.exe": "new", "App/RFMapUpdater.exe": string(binary),
		"App/rfmap-files.txt": "RF Map Viewer.exe\nRFMapUpdater.exe\n", "Resources/README.md": "new readme",
	})
	archive, err := os.ReadFile(pack)
	if err != nil {
		t.Fatal(err)
	}
	u := update{Version: "1.11.20", Asset: windowsAsset("1.11.20", "portable.zip")}
	u.Asset.Size = int64(len(archive))
	u.Asset.Digest = fmt.Sprintf("sha256:%x", sha256.Sum256(archive))
	if err := os.WriteFile(filepath.Join(a.cache, u.Asset.Name), archive, 0600); err != nil {
		t.Fatal(err)
	}
	if err := a.save(preferences{Pending: &u}); err != nil {
		t.Fatal(err)
	}
	process := exec.Command(exe, "hold-viewer")
	input, err := process.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := process.Start(); err != nil {
		t.Fatal(err)
	}
	defer input.Close()
	if err := a.run([]string{"install", u.id(), strconv.Itoa(process.Process.Pid), "quit"}); err != nil {
		t.Fatal(err)
	}
	old, err := os.ReadFile(viewer)
	if err != nil || string(old) != "old" {
		t.Fatal("viewer changed before exit")
	}
	input.Close()
	if err := process.Wait(); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(20 * time.Second)
	for time.Now().Before(deadline) {
		state, err := a.read()
		if err == nil && state.InstallError != "" {
			t.Fatal(state.InstallError)
		}
		if err == nil && state.Pending == nil {
			installed, err := os.ReadFile(viewer)
			if err != nil || string(installed) != "new" {
				t.Fatal("worker did not replace the viewer")
			}
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatal("the update worker did not finish after the viewer exited")
}
