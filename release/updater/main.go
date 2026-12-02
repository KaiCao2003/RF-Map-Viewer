// RFMapUpdater is bundled beside each desktop executable. Only the packaging
// scripts need Go; the installed viewers launch this self-contained helper.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

// Set by the release build from that target's package metadata.
var component, currentVersion, currentBuild string

type preferences struct {
	Checked      int64
	Skipped      string
	Pending      *update
	InstallError string
}

type installation struct {
	root, flavor, cache, prefs string
	current                    update
}

func locate(root string) (installation, error) {
	var app installation
	root, err := filepath.EvalSymlinks(root)
	if err != nil {
		return app, err
	}
	if !filepath.IsAbs(root) {
		return app, errors.New("expected an absolute application path")
	}
	if _, ok := versionParts(currentVersion); !ok {
		return app, errors.New("missing package version")
	}
	build, err := strconv.Atoi(currentBuild)
	if err != nil {
		return app, err
	}
	flavor := "macos"
	if runtime.GOOS == "windows" {
		flavor = "portable.zip"
		if _, err := os.Stat(filepath.Join(root, "rfmap-setup.ini")); err == nil {
			flavor = "setup.exe"
		}
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return app, err
	}
	config, err := os.UserConfigDir()
	if err != nil {
		return app, err
	}
	id := sha256.Sum256([]byte(filepath.Clean(root)))
	key := filepath.Join("RF Map Viewer", "Updates", fmt.Sprintf("%s-%x", component, id[:8]))
	app = installation{root, flavor, filepath.Join(cache, key), filepath.Join(config, key), update{Version: currentVersion, Build: build}}
	for _, dir := range []string{app.cache, app.prefs} {
		if err := os.MkdirAll(dir, 0700); err != nil {
			return app, err
		}
	}
	return app, nil
}

func (a installation) read() (preferences, error) {
	var p preferences
	bytes, err := os.ReadFile(filepath.Join(a.prefs, "updates.json"))
	if errors.Is(err, os.ErrNotExist) {
		return p, nil
	}
	if err == nil {
		err = json.Unmarshal(bytes, &p)
	}
	return p, err
}

func (a installation) save(p preferences) error {
	return writeAtomic(filepath.Join(a.prefs, "updates.json"), func(w io.Writer) error {
		return json.NewEncoder(w).Encode(p)
	})
}

func (a installation) valid(u *update) bool {
	if u == nil || !u.newer(a.current) {
		return false
	}
	build, ok := assetBuild(component, a.flavor, u.Version, u.Asset.Name)
	return ok && build == u.Build
}

func (a installation) discard(p *preferences) {
	if p.Pending != nil && filepath.IsLocal(p.Pending.Asset.Name) && filepath.Base(p.Pending.Asset.Name) == p.Pending.Asset.Name {
		os.Remove(filepath.Join(a.cache, p.Pending.Asset.Name))
	}
	p.Pending = nil
}

func (a installation) check(p *preferences, manual bool, now time.Time) error {
	if !a.valid(p.Pending) && p.Pending != nil {
		a.discard(p)
	}
	if manual || now.Sub(time.Unix(p.Checked, 0)) >= 24*time.Hour || now.Unix() < p.Checked {
		p.Checked = now.Unix()
		if err := a.save(*p); err != nil {
			return err
		}
		u, err := latestRelease(releasesAPI, component, a.flavor, a.current)
		if err != nil {
			return err
		}
		if !u.newer(a.current) || (!manual && u.id() == p.Skipped) {
			a.discard(p)
		} else {
			if err := download(a.cache, downloads+component+"-v"+u.Version+"/"+u.Asset.Name, u.Asset); err != nil {
				return err
			}
			if p.Pending != nil && p.Pending.Asset.Name != u.Asset.Name {
				a.discard(p)
			}
			p.Pending = &u
		}
		if err := a.save(*p); err != nil {
			return err
		}
	}
	if a.valid(p.Pending) && (manual || p.Pending.id() != p.Skipped) {
		if _, err := os.Stat(filepath.Join(a.cache, p.Pending.Asset.Name)); err == nil {
			fmt.Println(p.Pending.id())
		}
	}
	return nil
}

func (a installation) bundledHelper() string {
	if runtime.GOOS == "windows" {
		return filepath.Join(a.root, "App", "RFMapUpdater.exe")
	}
	return filepath.Join(a.root, "Contents", "MacOS", "RFMapUpdater")
}

func (a installation) startWorker(args []string) error {
	// Windows locks the running executable. Run the installer outside the
	// payload so both Inno Setup and portable updates can replace the whole App.
	worker := a.bundledHelper()
	if runtime.GOOS == "windows" {
		source, err := os.Open(worker)
		if err != nil {
			return err
		}
		defer source.Close()
		worker = filepath.Join(a.cache, "install-worker.exe")
		if err := writeAtomic(worker, func(w io.Writer) error { _, err := io.Copy(w, source); return err }); err != nil {
			return err
		}
	}
	cmd := exec.Command(worker, append([]string{"apply", a.root}, args...)...)
	return startBackground(cmd)
}

func (a installation) run(args []string) error {
	lock, err := os.OpenFile(filepath.Join(a.prefs, "lock"), os.O_RDWR|os.O_CREATE, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err := lockFile(lock); err != nil {
		return err
	}
	p, err := a.read()
	if err != nil {
		return err
	}
	op := args[0]
	switch op {
	case "check", "manual":
		if p.InstallError != "" {
			message := p.InstallError
			p.InstallError = ""
			if err := a.save(p); err != nil {
				return err
			}
			return &installFailure{message}
		}
		return a.check(&p, op == "manual", time.Now())
	case "skip":
		if len(args) != 2 {
			return errors.New("expected a version to skip")
		}
		if p.Pending == nil || p.Pending.id() != args[1] {
			return nil
		}
		p.Skipped = p.Pending.id()
		a.discard(&p)
		return a.save(p)
	case "install", "apply":
		if len(args) != 4 {
			return errors.New("expected version, process ID and relaunch choice")
		}
		if !a.valid(p.Pending) || p.Pending.id() != args[1] {
			return nil
		}
		pid, err := strconv.Atoi(args[2])
		if err != nil || pid <= 0 {
			return errors.New("invalid viewer process ID")
		}
		if op == "install" {
			err = a.startWorker(args[1:])
		} else {
			err = a.apply(*p.Pending, pid)
		}
		if err != nil {
			p.InstallError = fmt.Sprintf("Could not install %s. %v", args[1], err)
			a.discard(&p)
			p.Checked = 0
		} else if op == "apply" {
			a.discard(&p)
			p.Skipped = ""
		}
		if saveErr := a.save(p); saveErr != nil {
			return saveErr
		}
		if op == "apply" && args[3] == "restart" {
			if openErr := launchApp(a.root); err == nil {
				err = openErr
			}
		}
		return err
	}
	return errors.New("unknown updater action")
}

func (a installation) apply(u update, pid int) error {
	if err := waitForExit(pid); err != nil {
		return err
	}
	// A second instance or an external installer may already have changed the
	// app while this viewer was open. Never replace a different installed build.
	identity, err := exec.Command(a.bundledHelper(), "identity").Output()
	if err != nil || strings.TrimSpace(string(identity)) != packageIdentity() {
		return errors.New("the installed copy changed while the viewer was open")
	}
	path := filepath.Join(a.cache, u.Asset.Name)
	if a.flavor != "setup.exe" {
		if err := verifiedFile(path, u.Asset); err != nil {
			return err
		}
	}
	return installPackage(a, path, u)
}

type installFailure struct{ message string }

func (e *installFailure) Error() string { return e.message }
func packageIdentity() string           { return component + " " + currentVersion + " " + currentBuild }

func main() {
	args := os.Args[1:]
	if len(args) == 1 && args[0] == "identity" {
		fmt.Println(packageIdentity())
		return
	}
	if len(args) < 2 {
		fmt.Fprintln(os.Stderr, "missing updater action or app path")
		os.Exit(1)
	}
	app, err := locate(args[1])
	if err == nil {
		err = app.run(append([]string{args[0]}, args[2:]...))
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		var failure *installFailure
		if errors.As(err, &failure) {
			os.Exit(2)
		}
		os.Exit(1)
	}
}
