package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"

	"golang.org/x/sys/windows"
)

func lockFile(f *os.File) error {
	return windows.LockFileEx(windows.Handle(f.Fd()), windows.LOCKFILE_EXCLUSIVE_LOCK, 0, 1, 0, &windows.Overlapped{})
}

func startBackground(cmd *exec.Cmd) error {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	return cmd.Start()
}

func waitForExit(pid int) error {
	handle, err := windows.OpenProcess(windows.SYNCHRONIZE, false, uint32(pid))
	if errors.Is(err, windows.ERROR_INVALID_PARAMETER) {
		return nil
	}
	if err != nil {
		return err
	}
	defer windows.CloseHandle(handle)
	status, err := windows.WaitForSingleObject(handle, 60000)
	if err != nil {
		return err
	}
	if status != windows.WAIT_OBJECT_0 {
		return errors.New("the viewer is still running")
	}
	return nil
}

func installPackage(a installation, file string, u update) error {
	if a.flavor == "portable.zip" {
		return installPortable(a.root, file)
	}
	published, err := publishedInstaller(releasesAPI, u)
	if err != nil {
		return err
	}
	path, err := windows.UTF16PtrFromString(file)
	if err != nil {
		return err
	}
	// Deny writes and renames through verification, the UAC prompt and Setup.
	handle, err := windows.CreateFile(path, windows.GENERIC_READ, windows.FILE_SHARE_READ, nil, windows.OPEN_EXISTING, windows.FILE_ATTRIBUTE_NORMAL, 0)
	if err != nil {
		return err
	}
	installer := os.NewFile(uintptr(handle), file)
	defer installer.Close()
	if err := copyVerified(io.Discard, installer, published); err != nil {
		return err
	}
	// Elevate the verified Inno installer only. The viewer and its next launch
	// retain the original user's privileges, even for a custom install folder.
	const script = `$ErrorActionPreference = 'Stop'
$arguments = '/SILENT /NORESTART /NOCLOSEAPPLICATIONS /DIR="' + $env:RFM_UPDATE_ROOT + '"'
$p = Start-Process -FilePath $env:RFM_UPDATE_SETUP -Verb RunAs -ArgumentList $arguments -Wait -PassThru
exit $p.ExitCode`
	shell := filepath.Join(os.Getenv("SystemRoot"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
	cmd := exec.Command(shell, "-NoProfile", "-NonInteractive", "-Command", script)
	cmd.Env = append(os.Environ(), "RFM_UPDATE_ROOT="+a.root, "RFM_UPDATE_SETUP="+file)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	if out, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("Windows Setup: %w %s", err, out)
	}
	return nil
}

func launchApp(root string) error {
	cmd := exec.Command(filepath.Join(root, "App", "RF Map Viewer.exe"))
	cmd.Dir = filepath.Join(root, "Resources")
	return cmd.Start()
}
