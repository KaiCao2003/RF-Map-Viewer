package main

import (
	"cmp"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

const releasesAPI = "https://api.github.com/repos/KaiCao2003/RF-Map-Viewer/releases"
const downloads = "https://github.com/KaiCao2003/RF-Map-Viewer/releases/download/"

var errGitHubNotFound = errors.New("GitHub returned 404 Not Found")

type asset struct {
	Name   string
	Digest string
	Size   int64
}

type release struct {
	Tag               string `json:"tag_name"`
	Draft, Prerelease bool
	Assets            []asset
}

type update struct {
	Version string
	Build   int
	Asset   asset
}

func (u update) id() string {
	if u.Build > 0 {
		return fmt.Sprintf("%s+%d", u.Version, u.Build)
	}
	return u.Version
}

func versionParts(s string) ([3]int, bool) {
	var parts [3]int
	fields := strings.Split(s, ".")
	if len(fields) != len(parts) {
		return parts, false
	}
	for i, field := range fields {
		n, err := strconv.Atoi(field)
		if err != nil || n < 0 || strconv.Itoa(n) != field {
			return parts, false
		}
		parts[i] = n
	}
	return parts, true
}

func (u update) newer(other update) bool {
	left, ok := versionParts(u.Version)
	if !ok {
		return false
	}
	right, _ := versionParts(other.Version)
	for i := range left {
		if order := cmp.Compare(left[i], right[i]); order != 0 {
			return order > 0
		}
	}
	return u.Build > other.Build
}

// A Python release can contain just macOS, or multiple Windows packaging builds.
func assetBuild(component, flavor, version, name string) (int, bool) {
	if flavor == "macos" {
		expected := "RF_Map_Viewer-python-" + version + "-full-macos-arm64.zip"
		if component == "swift" {
			expected = "RF_Map_Viewer-" + version + "-swift-macos-arm64.zip"
		}
		return 0, name == expected
	}
	prefix := "RF_Map_Viewer-python-" + version + "-full-windows-x64-"
	rest, ok := strings.CutPrefix(name, prefix)
	if !ok || component != "python" {
		return 0, false
	}
	if rest == flavor {
		return 0, true
	}
	digits, ok := strings.CutSuffix(rest, "-"+flavor)
	digits, hasBuild := strings.CutPrefix(digits, "build")
	build, err := strconv.Atoi(digits)
	return build, ok && hasBuild && err == nil && build > 0 && strconv.Itoa(build) == digits
}

func selectLatest(best update, releases []release, component, flavor string) update {
	for _, r := range releases {
		version, matches := strings.CutPrefix(r.Tag, component+"-v")
		if !matches || r.Draft || r.Prerelease {
			continue
		}
		for _, a := range r.Assets {
			build, matches := assetBuild(component, flavor, version, a.Name)
			candidate := update{version, build, a}
			if matches && candidate.newer(best) {
				best = candidate
			}
		}
	}
	return best
}

func get(client *http.Client, url string) (*http.Response, error) {
	req, err := http.NewRequest(http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "RF-Map-Viewer-Updater")
	response, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	if response.StatusCode != http.StatusOK {
		response.Body.Close()
		if response.StatusCode == http.StatusNotFound {
			return nil, errGitHubNotFound
		}
		return nil, fmt.Errorf("GitHub returned %s", response.Status)
	}
	return response, nil
}

func getJSON(client *http.Client, endpoint string, destination any) error {
	response, err := get(client, endpoint)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	return json.NewDecoder(response.Body).Decode(destination)
}

func releaseByTag(client *http.Client, endpoint, tag string) (release, error) {
	var r release
	if err := getJSON(client, endpoint+"/tags/"+tag, &r); err != nil {
		return release{}, err
	}
	if r.Tag != tag {
		return release{}, fmt.Errorf("expected GitHub release %s, received %s", tag, r.Tag)
	}
	return r, nil
}

func latestRelease(endpoint, component, flavor string, current update) (update, error) {
	client := &http.Client{Timeout: 20 * time.Second}
	// GitHub's releases list can lag behind an already published component tag.
	prefix := component + "-v"
	var refs []struct{ Ref string }
	refsURL := strings.TrimSuffix(endpoint, "/releases") + "/git/matching-refs/tags/" + prefix
	if err := getJSON(client, refsURL, &refs); err != nil {
		return update{}, err
	}
	var candidates []update
	for _, ref := range refs {
		version, matches := strings.CutPrefix(ref.Ref, "refs/tags/"+prefix)
		candidate := update{Version: version}
		// A new Windows build can be added to the currently installed version.
		if matches && (candidate.newer(current) || (flavor != "macos" && version == current.Version)) {
			candidates = append(candidates, candidate)
		}
	}
	sort.Slice(candidates, func(i, j int) bool { return candidates[i].newer(candidates[j]) })
	for _, candidate := range candidates {
		r, err := releaseByTag(client, endpoint, prefix+candidate.Version)
		if errors.Is(err, errGitHubNotFound) {
			continue // A tag can precede its published release.
		}
		if err != nil {
			return update{}, err
		}
		if best := selectLatest(current, []release{r}, component, flavor); best.newer(current) {
			return best, nil
		}
	}
	return current, nil
}

// A Windows Setup package crosses an elevation boundary. Confirm its digest
// against the published tag even when the staged metadata is already cached.
func publishedInstaller(endpoint string, pending update) (asset, error) {
	r, err := releaseByTag(&http.Client{Timeout: 20 * time.Second}, endpoint, "python-v"+pending.Version)
	if err != nil {
		return asset{}, err
	}
	published := selectLatest(update{}, []release{r}, "python", "setup.exe")
	if published != pending {
		return asset{}, fmt.Errorf("the Windows installer for %s changed on GitHub; check for updates again", pending.Version)
	}
	return published.Asset, nil
}

func copyVerified(dst io.Writer, src io.Reader, a asset) error {
	expected, ok := strings.CutPrefix(a.Digest, "sha256:")
	if !ok || len(expected) != sha256.Size*2 || a.Size <= 0 {
		return fmt.Errorf("GitHub did not provide a SHA-256 digest and size for %s", a.Name)
	}
	digest := sha256.New()
	n, err := io.Copy(io.MultiWriter(dst, digest), io.LimitReader(src, a.Size+1))
	if err != nil {
		return err
	}
	if n != a.Size || hex.EncodeToString(digest.Sum(nil)) != expected {
		return fmt.Errorf("%s failed SHA-256 or size verification", a.Name)
	}
	return nil
}

func verifiedFile(path string, a asset) error {
	file, err := os.Open(path)
	if err != nil {
		return err
	}
	defer file.Close()
	return copyVerified(io.Discard, file, a)
}

func download(dir, url string, a asset) error {
	dest := filepath.Join(dir, a.Name)
	if verifiedFile(dest, a) == nil {
		return nil
	}
	response, err := get(&http.Client{Timeout: 30 * time.Minute}, url)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	return writeAtomic(dest, func(w io.Writer) error { return copyVerified(w, response.Body, a) })
}

func writeAtomic(path string, write func(io.Writer) error) error {
	file, err := os.CreateTemp(filepath.Dir(path), ".partial-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	err = write(file)
	closeErr := file.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(file.Name(), path)
}
