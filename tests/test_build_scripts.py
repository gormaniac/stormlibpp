"""Tests for the Makefile, the scripts in scripts/pkgs/ and the GitHub workflows.

The shell scripts run in a temporary directory with stand-ins for ``make`` and ``pipenv`` on the
PATH, so nothing is built or pushed.
"""

import os
import pathlib
import re
import shutil
import stat
import subprocess

import pytest
import yaml

from . import DIRNAME

ROOT = pathlib.Path(DIRNAME)
SCRIPTS = ROOT / "scripts" / "pkgs"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))

needsMake = pytest.mark.skipif(shutil.which("make") is None, reason="make isn't installed")
needsBash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash isn't installed")


@pytest.fixture
def sandbox(tmp_path):
    """A project directory with two packages, and logging make/pipenv stand-ins on the PATH."""

    for pkg in ("alpha", "beta"):
        pkgdir = tmp_path / "src" / "pkgs" / pkg
        pkgdir.mkdir(parents=True)
        (pkgdir / "README.md").write_text(f"# {pkg}\n")
    (tmp_path / "doc" / "pkgs").mkdir(parents=True)

    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls.log"
    for name in ("make", "pipenv"):
        path = bindir / name
        path.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "{name} $*" >> "{log}"\n'
            f'if [ -n "${{FAIL_ON:-}}" ] && [[ "{name} $*" == *"$FAIL_ON"* ]]; then exit 7; fi\n'
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run(script, *args, **env):
        return subprocess.run(
            [str(SCRIPTS / script), *args],
            cwd=tmp_path,
            env={**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", **env},
            capture_output=True,
            text=True,
        )

    def calls():
        return log.read_text().splitlines() if log.exists() else []

    return tmp_path, run, calls


@pytest.mark.parametrize("script", ["build.sh", "copy-docs.sh", "push.sh"])
def test_scripts_are_strict_bash(script):
    """Each script names bash (pipefail isn't POSIX sh), stops on errors, and is executable."""

    path = SCRIPTS / script
    lines = path.read_text().splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert lines[1] == "set -euo pipefail"
    assert os.access(path, os.X_OK)


@needsBash
def test_push_requires_cortex(sandbox):
    """push.sh without a Cortex URL fails with a message, before building anything."""

    tmp, run, calls = sandbox
    for args in ((), ("",)):
        proc = run("push.sh", *args)
        assert proc.returncode == 1
        assert "Must specify the CORTEX" in proc.stderr
        assert proc.stdout == ""
    assert calls() == []
    assert not (tmp / "dist").exists()


@needsBash
def test_push_pushes_each_package(sandbox):
    tmp, run, calls = sandbox
    proc = run("push.sh", "tcp://user:pass@cortex:27492")
    assert proc.returncode == 0, proc.stderr
    assert calls() == [
        "make build-storm",
        "pipenv run python3 -m synapse.tools.storm.pkg.gen --push tcp://user:pass@cortex:27492 dist/alpha.json",
        "pipenv run python3 -m synapse.tools.storm.pkg.gen --push tcp://user:pass@cortex:27492 dist/beta.json",
    ]
    assert (tmp / "dist").is_dir()


@needsBash
def test_push_stops_on_failure(sandbox):
    """A failed build pushes nothing, and a failed push stops the script."""

    tmp, run, calls = sandbox
    proc = run("push.sh", "tcp://cortex", FAIL_ON="build-storm")
    assert proc.returncode == 7
    assert calls() == ["make build-storm"]

    (tmp / "calls.log").unlink()
    proc = run("push.sh", "tcp://cortex", FAIL_ON="dist/alpha.json")
    assert proc.returncode == 7
    assert len(calls()) == 2
    assert "beta" not in "".join(calls())


@needsBash
def test_build_builds_each_package(sandbox):
    tmp, run, calls = sandbox
    proc = run("build.sh")
    assert proc.returncode == 0, proc.stderr
    assert calls() == [
        "pipenv run python3 -m synapse.tools.storm.pkg.gen --save dist/alpha.json src/pkgs/alpha/alpha.yaml",
        "pipenv run python3 -m synapse.tools.storm.pkg.gen --save dist/beta.json src/pkgs/beta/beta.yaml",
        "pipenv run python3 scripts/pkgs/pin_stix_config.py dist/stix.json",
    ]

    (tmp / "calls.log").unlink()
    proc = run("build.sh", FAIL_ON="alpha.yaml")
    assert proc.returncode == 7
    assert len(calls()) == 1


@needsBash
def test_copy_docs(sandbox):
    tmp, run, calls = sandbox
    proc = run("copy-docs.sh")
    assert proc.returncode == 0, proc.stderr
    assert (tmp / "doc" / "pkgs" / "alpha.md").read_text() == "# alpha\n"
    assert (tmp / "doc" / "pkgs" / "beta.md").read_text() == "# beta\n"

    # A package without a README fails the docs build instead of being skipped.
    (tmp / "src" / "pkgs" / "alpha" / "README.md").unlink()
    proc = run("copy-docs.sh")
    assert proc.returncode != 0
    assert "README.md" in proc.stderr


def test_package_docs_match_readmes():
    """Every package has a README (copy-docs.sh needs one), and committed doc copies are current."""

    for pkgdir in sorted((ROOT / "src" / "pkgs").iterdir()):
        readme = pkgdir / "README.md"
        assert readme.is_file(), pkgdir.name
    doc = ROOT / "doc" / "pkgs" / "utils.md"
    assert doc.read_text() == (ROOT / "src" / "pkgs" / "utils" / "README.md").read_text()


def makefileTargets():
    text = (ROOT / "Makefile").read_text()
    phony = re.findall(r"^\.PHONY: *(\S+)$", text, flags=re.M)
    targets = re.findall(r"^([a-zA-Z0-9_-]+):(?!=)", text, flags=re.M)
    return text, phony, targets


def test_makefile_phony_matches_targets():
    """Every .PHONY names a real target, and every target is .PHONY (ex. push-storm, not push)."""

    _, phony, targets = makefileTargets()
    assert sorted(phony) == sorted(targets)
    assert len(set(targets)) == len(targets)
    assert "push-storm" in targets
    assert "push" not in targets


def test_documented_make_targets_exist():
    """The make targets the docs and workflows tell people to run exist."""

    _, _, targets = makefileTargets()
    paths = [*sorted((ROOT / "doc").glob("*.md")), *sorted((ROOT / "doc" / "pkgs").glob("*.md")), ROOT / "README.md", *WORKFLOWS]
    used = set()
    for path in paths:
        if path.exists():
            # Commands only (a line, a `code span`, a workflow run: or after &&), not prose.
            used.update(re.findall(r"(?:^\s*|`|&& |run: )make ([a-z][a-z0-9-]+)", path.read_text(), flags=re.M))
    assert "push-storm" in used
    assert used - set(targets) == set()


@needsMake
def test_make_push_storm():
    proc = subprocess.run(
        ["make", "-n", "push-storm", "CORTEX=tcp://cortex"], cwd=ROOT, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "./scripts/pkgs/push.sh tcp://cortex"


@needsMake
def test_make_release_order():
    """release needs a VERSION, and changes the version after clean and setup."""

    proc = subprocess.run(["make", "-n", "release", "VERSION="], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0  # -n only prints the check
    proc = subprocess.run(["make", "require-version", "VERSION="], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode != 0
    assert "VERSION=#.#.# is required" in proc.stderr
    proc = subprocess.run(["make", "require-version", "VERSION=1.2.3"], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr

    text, _, _ = makefileTargets()
    prereqs = re.search(r"^release: *([^#\n]*)", text, flags=re.M).group(1).split()
    assert prereqs[0] == "require-version"
    for early, late in (("clean", "change-version"), ("setup", "change-version"), ("change-version", "build"), ("build", "docs")):
        assert prereqs.index(early) < prereqs.index(late), (early, late)

    # Every script in the recipe runs in the project's environment.
    recipe = text.split("\nrelease:", 1)[1].split("\n.PHONY", 1)[0]
    for line in recipe.splitlines():
        if "python3" in line:
            assert line.strip().startswith("pipenv run python3"), line


def test_dependencies_declared():
    """Third party modules stormlibpp imports are declared, not left to Synapse's dependencies."""

    import tomllib

    with open(ROOT / "pyproject.toml", "rb") as fd:
        project = tomllib.load(fd)["project"]
    declared = {re.split(r"[<>=!~ \[]", dep, maxsplit=1)[0].lower() for dep in project["dependencies"]}
    assert {"synapse", "marko", "aiohttp", "pyyaml"} <= declared

    pipfile = (ROOT / "Pipfile").read_text().split("[dev-packages]")[0]
    for name in ("synapse", "marko", "aiohttp", "pyyaml"):
        assert re.search(rf"^{name} *=", pipfile, flags=re.M), name


def steps(workflow):
    for jobname, job in workflow["jobs"].items():
        for step in job.get("steps", ()):
            yield jobname, job, step


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_hardening(path):
    """Workflows parse, default to a read-only token, pin actions and keep expressions out of scripts."""

    text = path.read_text()
    workflow = yaml.safe_load(text)

    # Only read access by default, a job that needs more asks for it.
    assert workflow.get("permissions") == {"contents": "read"}

    for jobname, job, step in steps(workflow):
        # ${{ }} in a script is pasted into it before the shell runs. Values go through env.
        assert "${{" not in step.get("run", ""), (jobname, step.get("name"))

    # Actions are pinned to a commit, with the version as a comment.
    uses = re.findall(r"^\s*(?:- )?uses: *(.*)$", text, flags=re.M)
    assert uses
    for line in uses:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*", line), line


def loadWorkflow(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())


def test_release_workflow_gates_publishing():
    """Nothing is published unless the tag is on main and the tests pass, in a job without secrets."""

    workflow = loadWorkflow("release.yml")
    verify = workflow["jobs"]["verify"]
    release = workflow["jobs"]["release"]

    assert release["needs"] == "verify"
    assert release["permissions"] == {"contents": "write"}
    assert "permissions" not in verify

    runs = [step.get("run", "") for step in verify["steps"]]
    assert any("git merge-base --is-ancestor HEAD refs/remotes/origin/main" in run for run in runs)
    assert "make tests" in runs and "make lint-storm" in runs
    checkout = verify["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert "secrets." not in str(verify)

    # A changelog failure isn't swallowed.
    assert "|| true" not in str(release)
    names = [step.get("name") for step in release["steps"]]
    assert names.index("Extract release notes from CHANGELOG") < names.index("Publish to PyPI")


@needsBash
@pytest.mark.parametrize(
    "status, expect, output",
    [(0, 0, "notes"), (1, 0, "::warning::"), (2, 2, "::error::"), (3, 3, "::error::")],
)
def test_release_notes_step(tmp_path, status, expect, output):
    """The release notes step: no entry (exit 1) warns, any other failure stops the release."""

    workflow = loadWorkflow("release.yml")
    (step,) = [s for s in workflow["jobs"]["release"]["steps"] if s.get("name") == "Extract release notes from CHANGELOG"]
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "changelog.py").write_text(f"import sys\nprint('notes')\nsys.exit({status})\n")
    proc = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "RELEASE_TAG": "v1.2.3"},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == expect
    notes = (tmp_path / "release-notes.md").read_text()
    assert output in proc.stdout + notes
    if status == 0:
        assert notes == "notes\n"
    if status == 1:
        assert notes == ""


def test_prepare_release_keeps_token_out_of_checkout():
    """RELEASE_TOKEN only reaches the step that pushes."""

    workflow = loadWorkflow("prepare-release.yml")
    jobsteps = workflow["jobs"]["tag"]["steps"]
    (checkout,) = [s for s in jobsteps if "actions/checkout@" in s.get("uses", "")]
    assert checkout["with"]["persist-credentials"] is False
    assert "token" not in checkout["with"]

    withtoken = [s["name"] for s in jobsteps if "secrets.RELEASE_TOKEN" in str(s)]
    assert withtoken == ["Require RELEASE_TOKEN", "Commit, tag, and push"]
    assert jobsteps[-1]["name"] == "Commit, tag, and push"
    push = jobsteps[-1]["run"]
    assert "http.https://github.com/.extraheader" in push
    assert push.rstrip().splitlines()[-1].strip().startswith("git push --atomic origin")


@pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None, reason="needs git and bash")
def test_prepare_release_push_authenticates(tmp_path):
    """The push step's git settings send the token as a basic auth header, without storing it."""

    import base64
    import http.server
    import threading

    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/"
        workflow = loadWorkflow("prepare-release.yml")
        script = workflow["jobs"]["tag"]["steps"][-1]["run"]
        # Only the authentication lines, pointed at the local server instead of github.com.
        lines = [l for l in script.splitlines() if re.match(r"\s*(auth=|export GIT_CONFIG_)", l)]
        assert len(lines) == 4
        auth = "\n".join(lines).replace("https://github.com/", base)

        env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        env.update(RELEASE_TOKEN="tok_" + "a" * 90, NO_PROXY="127.0.0.1", HOME=str(tmp_path),
                   GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        cmds = f"""
        git init -q repo && cd repo
        git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m x
        git remote add origin {base}owner/repo
        {auth}
        git push --atomic origin HEAD:main || true
        git config --local --list
        """
        proc = subprocess.run(["bash", "-e", "-c", cmds], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
    finally:
        server.shutdown()
        server.server_close()

    expect = base64.b64encode(b"x-access-token:tok_" + b"a" * 90).decode()
    assert seen and seen[0].lower() == f"basic {expect}".lower()
    assert "extraheader" not in proc.stdout
    assert "tok_" not in proc.stdout
