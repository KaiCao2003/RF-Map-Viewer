package main

import (
	"archive/zip"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

const inventory = "rfmap-files.txt"

func unpackPortable(archive, stage string) error {
	z, err := zip.OpenReader(archive)
	if err != nil {
		return err
	}
	defer z.Close()
	for _, entry := range z.File {
		name := strings.TrimSuffix(strings.ReplaceAll(entry.Name, "\\", "/"), "/")
		local, err := filepath.Localize(name)
		if err != nil || !filepath.IsLocal(local) {
			return fmt.Errorf("invalid ZIP entry %q", name)
		}
		if entry.FileInfo().IsDir() {
			continue
		}
		if !strings.HasPrefix(name, "App/") && name != "Resources/README.md" {
			return fmt.Errorf("unexpected ZIP entry %q", name)
		}
		dest := filepath.Join(stage, local)
		if err := os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
			return err
		}
		src, err := entry.Open()
		if err != nil {
			return err
		}
		err = writeAtomic(dest, func(w io.Writer) error { _, err := io.Copy(w, src); return err })
		src.Close()
		if err != nil {
			return err
		}
	}
	for _, name := range []string{"App/RF Map Viewer.exe", "App/RFMapUpdater.exe", "App/" + inventory, "Resources/README.md"} {
		info, err := os.Stat(filepath.Join(stage, name))
		if err != nil || !info.Mode().IsRegular() {
			return fmt.Errorf("portable package is missing %s", name)
		}
	}
	return nil
}

// Portable users can keep files alongside the executable. Carry over everything
// outside the old package inventory while allowing obsolete shipped DLLs to disappear.
func preservePersonalFiles(oldApp, newApp string) error {
	contents, err := os.ReadFile(filepath.Join(oldApp, inventory))
	if err != nil {
		return err
	}
	shipped := map[string]bool{inventory: true}
	for _, name := range strings.Split(string(contents), "\n") {
		shipped[strings.ToLower(strings.TrimSuffix(name, "\r"))] = true
	}
	return filepath.WalkDir(oldApp, func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(oldApp, path)
		if err != nil || rel == "." {
			return err
		}
		dest := filepath.Join(newApp, rel)
		if entry.IsDir() {
			return os.MkdirAll(dest, 0700)
		}
		if shipped[strings.ToLower(filepath.ToSlash(rel))] {
			return nil
		}
		if _, err := os.Lstat(dest); !errors.Is(err, os.ErrNotExist) {
			return fmt.Errorf("a personal file already uses the new package path %s", rel)
		}
		if entry.Type()&os.ModeSymlink != 0 {
			target, err := os.Readlink(path)
			if err != nil {
				return err
			}
			return os.Symlink(target, dest)
		}
		if err := os.Link(path, dest); err == nil {
			return nil
		}
		src, err := os.Open(path)
		if err != nil {
			return err
		}
		defer src.Close()
		return writeAtomic(dest, func(w io.Writer) error { _, err := io.Copy(w, src); return err })
	})
}

// installPortable only replaces the App payload and the distributed README.
// A portable extraction root may also be the user's Desktop or a data directory.
func installPortable(root, archive string) error {
	stage, err := os.MkdirTemp(root, ".rfmap-update-")
	if err != nil {
		return err
	}
	cleanup := true
	defer func() {
		if cleanup {
			os.RemoveAll(stage)
		}
	}()
	if err := unpackPortable(archive, stage); err != nil {
		return err
	}
	app, next, backup := filepath.Join(root, "App"), filepath.Join(stage, "App"), filepath.Join(stage, "previous")
	if err := preservePersonalFiles(app, next); err != nil {
		return err
	}
	readme, err := os.ReadFile(filepath.Join(stage, "Resources", "README.md"))
	if err != nil {
		return err
	}
	if err := os.Rename(app, backup); err != nil {
		return err
	}
	if err = os.Rename(next, app); err == nil {
		err = writeAtomic(filepath.Join(root, "Resources", "README.md"), func(w io.Writer) error { _, err := w.Write(readme); return err })
		if err == nil {
			return nil
		}
		if moveErr := os.Rename(app, next); moveErr != nil {
			cleanup = false
			return fmt.Errorf("%w; previous application preserved at %s", moveErr, backup)
		}
	}
	if restoreErr := os.Rename(backup, app); restoreErr != nil {
		cleanup = false
		return fmt.Errorf("%w; previous application preserved at %s", restoreErr, backup)
	}
	return err
}
