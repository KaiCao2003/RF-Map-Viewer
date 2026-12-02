package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestSignedMacBundleSwap(t *testing.T) {
	oldComponent, oldBuild := component, currentBuild
	component, currentBuild = "swift", "111001"
	t.Cleanup(func() { component, currentBuild = oldComponent, oldBuild })
	binary, err := os.ReadFile("/usr/bin/true")
	if err != nil {
		t.Fatal(err)
	}
	bundle := func(version, build, id string) string {
		t.Helper()
		app := filepath.Join(t.TempDir(), "RF Map Viewer.app")
		put(t, filepath.Join(app, "Contents", "Info.plist"), fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>CFBundleExecutable</key><string>Viewer</string>
<key>CFBundleIdentifier</key><string>%s</string><key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>%s</string><key>CFBundleVersion</key><string>%s</string>
<key>LSMinimumSystemVersion</key><string>15.0</string></dict></plist>`, id, version, build))
		exe := filepath.Join(app, "Contents", "MacOS", "Viewer")
		if err := os.MkdirAll(filepath.Dir(exe), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(exe, binary, 0700); err != nil {
			t.Fatal(err)
		}
		if out, err := exec.Command("/usr/bin/codesign", "--force", "--sign", "-", app).CombinedOutput(); err != nil {
			t.Fatalf("codesign: %s %v", out, err)
		}
		return app
	}
	const id = "org.local.rfmapping.viewer.swift"
	a := installation{root: bundle("1.11.1", "111001", id)}
	for _, nextID := range []string{"org.local.rfmapping.viewer", id} {
		next := bundle("1.11.2", "111002", nextID)
		archive := filepath.Join(t.TempDir(), "update.zip")
		if out, err := exec.Command("/usr/bin/ditto", "-c", "-k", "--keepParent", next, archive).CombinedOutput(); err != nil {
			t.Fatalf("ditto: %s %v", out, err)
		}
		err := installPackage(a, archive, update{Version: "1.11.2"})
		want := "1.11.2"
		if nextID != id {
			want = "1.11.1"
			if err == nil {
				t.Fatal("accepted the Python bundle")
			}
		} else if err != nil {
			t.Fatal(err)
		}
		if got, err := plistValue(a.root, "CFBundleShortVersionString"); err != nil || got != want {
			t.Fatalf("installed %s, want %s: %v", got, want, err)
		}
	}
}
