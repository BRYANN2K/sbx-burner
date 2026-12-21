package main

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/BRYANN2K/sbx-burner/internal/catalog"
	"github.com/BRYANN2K/sbx-burner/internal/engine"
	"github.com/BRYANN2K/sbx-burner/internal/sandboxes"
)

func TestMissingInputsNamesEveryRequiredInput(t *testing.T) {
	r := catalog.Recipe{ID: "pentest/x", Scope: "required", TargetMode: "required", Targets: []string{"image", "port", "url"}}
	got := strings.Join(missingInputs(r, engine.RunOptions{}), "; ")
	for _, want := range []string{"--target-image", "--target-url", "--scope"} {
		if !strings.Contains(got, want) {
			t.Fatalf("missing %q in %q", want, got)
		}
	}
	if m := missingInputs(r, engine.RunOptions{TargetImage: "nginx:1", Scope: "s.yaml"}); len(m) != 0 {
		t.Fatalf("unexpected %v", m)
	}
}

func TestReorderKeepsFlagValues(t *testing.T) {
	got := reorder([]string{"web-x", "--target-image", "img:1", "--dry-run"})
	if strings.Join(got, " ") != "--target-image img:1 --dry-run web-x" {
		t.Fatalf("got %v", got)
	}
}

func TestRunArgsMatchEngineFlags(t *testing.T) {
	args := strings.Join(engine.RunOptions{Recipe: "pentest/x", TargetImage: "ghcr.io/a/b:1", TargetPort: "8080", Agent: "claude", DryRun: true}.Args(), " ")
	for _, want := range []string{"run pentest/x", "--target-image=ghcr.io/a/b:1", "--target-port=8080", "--agent=claude", "--dry-run", "--runs-dir"} {
		if !strings.Contains(args, want) {
			t.Fatalf("missing %q in %q", want, args)
		}
	}
}

func TestScopeNewOutIsAbsolute(t *testing.T) {
	got := absPaths("scope", []string{"new", "pentest/api-greybox", "--target-port", "3000", "--out", "rel/s.yaml"})
	if !filepath.IsAbs(got[5]) || !strings.HasSuffix(got[5], "rel/s.yaml") {
		t.Fatalf("--out not made absolute: %v", got)
	}
}

func TestSandboxesAndBurnCommands(t *testing.T) {
	home := t.TempDir()
	t.Setenv("BURNER_HOME", home)
	_ = sandboxes.Add(home, sandboxes.Entry{Name: "lab-a-000001", Recipe: "devsecops/secrets-scan", Agent: "codex", Created: time.Now()})
	_ = sandboxes.Add(home, sandboxes.Entry{Name: "lab-b-000002", Recipe: "pentest/web-recon", Agent: "codex", Created: time.Now()})
	live := map[string]string{"lab-a-000001": "stopped", "lab-b-000002": "running"}
	var removed []string
	origL, origR := sbxLister, sbxRemover
	defer func() { sbxLister, sbxRemover = origL, origR }()
	sbxLister = func(context.Context) (map[string]string, error) { return live, nil }
	sbxRemover = func(_ context.Context, n string) error { removed = append(removed, n); delete(live, n); return nil }
	var out, errb bytes.Buffer
	if code := cmdSandboxes(context.Background(), []string{"--json"}, &out, &errb); code != 0 || !strings.Contains(out.String(), "lab-a-000001") {
		t.Fatalf("sandboxes: %d %s %s", code, out.String(), errb.String())
	}
	if code := cmdBurn(context.Background(), []string{"claude-x"}, &out, &errb); code == 0 {
		t.Fatal("burned a sandbox burner did not keep")
	}
	if code := cmdBurn(context.Background(), []string{"--kept"}, &out, &errb); code != 0 || len(removed) != 2 {
		t.Fatalf("burn --kept: %d %v", code, removed)
	}
}

func TestPreviewArgsResolvePathsFromTheUsersFolder(t *testing.T) {
	cwd := t.TempDir()
	if err := os.Mkdir(filepath.Join(cwd, "app"), 0o755); err != nil {
		t.Fatal(err)
	}
	got := previewArgs(cwd, []string{"app", "--app-cmd", "run.sh", "--app-port", "8000", "--app-env=.env.test", "--dry-run"})
	want := []string{filepath.Join(cwd, "app"), "--app-cmd", "run.sh", "--app-port", "8000", "--app-env=" + filepath.Join(cwd, ".env.test"), "--dry-run", "--runs-dir", filepath.Join(cwd, "runs")}
	if strings.Join(got, "\x00") != strings.Join(want, "\x00") {
		t.Fatalf("got %q, want %q", got, want)
	}
	// A remote APP and an absolute or given runs dir are left alone.
	got = previewArgs(cwd, []string{"--runs-dir", "out", "owner/app@main", "--host-port", "18080"})
	want = []string{"--runs-dir", filepath.Join(cwd, "out"), "owner/app@main", "--host-port", "18080"}
	if strings.Join(got, "\x00") != strings.Join(want, "\x00") {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestHelpListsPreview(t *testing.T) {
	var out bytes.Buffer
	if code := run(context.Background(), []string{"help"}, &out, &out); code != exitOK || !strings.Contains(out.String(), "burner preview APP") {
		t.Fatalf("help (exit %d) does not list preview", code)
	}
}

func TestExecArgsResolvePathsFromTheUsersFolder(t *testing.T) {
	cwd := t.TempDir()
	if err := os.Mkdir(filepath.Join(cwd, "app"), 0o755); err != nil {
		t.Fatal(err)
	}
	// The value of --cmd is never taken for APP, even when it names a folder.
	got := previewArgs(cwd, []string{"--cmd", "app", "app", "--timeout-min", "5", "--app-env", ".env.test", "--json"})
	want := []string{"--cmd", "app", filepath.Join(cwd, "app"), "--timeout-min", "5", "--app-env", filepath.Join(cwd, ".env.test"), "--json", "--runs-dir", filepath.Join(cwd, "runs")}
	if strings.Join(got, "\x00") != strings.Join(want, "\x00") {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestHelpListsExec(t *testing.T) {
	var out bytes.Buffer
	if code := run(context.Background(), []string{"help"}, &out, &out); code != exitOK || !strings.Contains(out.String(), "burner exec APP --cmd CMD") {
		t.Fatalf("help (exit %d) does not list exec", code)
	}
}
