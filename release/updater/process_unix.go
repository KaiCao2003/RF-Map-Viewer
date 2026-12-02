//go:build !windows

package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"time"

	"golang.org/x/sys/unix"
)

func lockFile(f *os.File) error           { return unix.Flock(int(f.Fd()), unix.LOCK_EX) }
func startBackground(cmd *exec.Cmd) error { return cmd.Start() }

func waitForExit(pid int) error {
	deadline := time.Now().Add(time.Minute)
	for time.Now().Before(deadline) {
		err := unix.Kill(pid, 0)
		if errors.Is(err, unix.ESRCH) {
			return nil
		}
		if err != nil {
			return err
		}
		time.Sleep(200 * time.Millisecond)
	}
	return fmt.Errorf("viewer process %d is still running", pid)
}
