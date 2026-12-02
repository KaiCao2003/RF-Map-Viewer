//go:build !darwin && !windows

package main

import "errors"

func installPackage(installation, string, update) error {
	return errors.New("unsupported desktop platform")
}
func launchApp(string) error { return errors.New("unsupported desktop platform") }
