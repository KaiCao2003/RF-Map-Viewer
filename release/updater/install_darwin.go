package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"golang.org/x/sys/unix"
)

func plistValue(app, key string) (string, error) {
	out, err := exec.Command("/usr/libexec/PlistBuddy", "-c", "Print :"+key, filepath.Join(app, "Contents", "Info.plist")).Output()
	return strings.TrimSpace(string(out)), err
}

func installPackage(a installation, archive string, u update) error {
	// Stage beside the installed app so publication is a single filesystem swap.
	stage, err := os.MkdirTemp(filepath.Dir(a.root), ".rfmap-update-")
	if err != nil {
		return fmt.Errorf("the application folder must be writable: %w", err)
	}
	defer os.RemoveAll(stage)
	if out, err := exec.Command("/usr/bin/ditto", "-x", "-k", archive, stage).CombinedOutput(); err != nil {
		return fmt.Errorf("could not unpack the update: %w %s", err, out)
	}
	next := filepath.Join(stage, "RF Map Viewer.app")
	bundleID := "org.local.rfmapping.viewer"
	if component == "swift" {
		bundleID += ".swift"
	}
	for _, app := range []string{a.root, next} {
		id, err := plistValue(app, "CFBundleIdentifier")
		if err != nil || id != bundleID {
			return fmt.Errorf("unexpected app identifier in %s", app)
		}
	}
	if v, err := plistValue(next, "CFBundleShortVersionString"); err != nil || v != u.Version {
		return fmt.Errorf("the downloaded app does not declare version %s", u.Version)
	}
	minimum, err := plistValue(next, "LSMinimumSystemVersion")
	if err != nil {
		return err
	}
	system, err := exec.Command("/usr/bin/sw_vers", "-productVersion").Output()
	if err != nil {
		return err
	}
	normalize := func(v string) update {
		fields := strings.Split(v, ".")
		for len(fields) < 3 {
			fields = append(fields, "0")
		}
		return update{Version: strings.Join(fields, ".")}
	}
	if normalize(minimum).newer(normalize(strings.TrimSpace(string(system)))) {
		return fmt.Errorf("this update requires macOS %s or later", minimum)
	}
	verify := []string{"--verify", "--deep", "--strict"}
	signature, err := exec.Command("/usr/bin/codesign", "-dv", "--verbose=4", a.root).CombinedOutput()
	if err != nil {
		return err
	}
	for _, line := range strings.Split(string(signature), "\n") {
		team, found := strings.CutPrefix(line, "TeamIdentifier=")
		if found && team != "not set" && team != "" {
			verify = append(verify, "-R", `anchor apple generic and certificate leaf[subject.OU] = "`+team+`"`)
		}
	}
	if out, err := exec.Command("/usr/bin/codesign", append(verify, next)...).CombinedOutput(); err != nil {
		return fmt.Errorf("the downloaded app's signature failed verification: %w %s", err, out)
	}
	if build, err := plistValue(a.root, "CFBundleVersion"); err != nil || build != currentBuild {
		return fmt.Errorf("the installed app changed while the update was being prepared")
	}
	return unix.RenamexNp(a.root, next, unix.RENAME_SWAP)
}

func launchApp(root string) error { return exec.Command("/usr/bin/open", root).Start() }
