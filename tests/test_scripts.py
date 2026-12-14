"""Tests for the project's maintenance scripts in scripts/."""

import importlib.util
import pathlib
import subprocess
import sys

import pytest

SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts"


def _load(name):
    """Import a script by file path - scripts/ isn't a package."""
    spec = importlib.util.spec_from_file_location(f"_script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def code_tags():
    return _load("code_tags")


class TestCodeTags:
    def test_str_keeps_filename_header(self, code_tags):
        tags = code_tags.CodeTags("some/file.py")
        assert str(tags) == "some/file.py:\n"

        tags.add("TODO", "first")
        tags.add("TODO", "second")
        tags.add("NOTE", "third")
        assert str(tags) == (
            "some/file.py:\nTODO\n\t- first\n\t- second\nNOTE\n\t- third\n"
        )

    def test_find(self, code_tags, tmp_path):
        path = tmp_path / "a.py"
        path.write_text("# TODO - do it\nx = 1  # NOTE - noted\n// FIXME - storm too\n")
        assert code_tags.CodeTags.find(path, normal=True).tags == {
            "TODO": ["do it"],
            "NOTE": ["noted"],
            "FIXME": ["storm too"],
        }
        assert code_tags.CodeTags.find(path, only="note").tags == {"NOTE": ["noted"]}

    def test_walk_skips_by_name_under_root(self, code_tags, tmp_path):
        # "doc" and ".git" in the path that leads to the folder must not skip everything.
        root = tmp_path / "my.github-docs" / "src"
        for dirn in ("pkg", "pkg/doc", "pkg/doctor", "pkg/__pycache__", ".git"):
            (root / dirn).mkdir(parents=True)
            (root / dirn / "a.py").write_text("# TODO - found\n")

        found = {
            pathlib.Path(tags.filename).relative_to(root).as_posix()
            for tags in code_tags.find_code_tags(root, normal=True)
            if tags.tags
        }
        assert found == {"pkg/a.py", "pkg/doctor/a.py"}

    def test_walk_skips_binary_files(self, code_tags, tmp_path):
        (tmp_path / "a.bin").write_bytes(b"\xff\xfe\x00# TODO - nope\n\x80")
        (tmp_path / "b.py").write_text("# TODO - café\n", encoding="utf-8")

        found = list(code_tags.find_code_tags(tmp_path, normal=True))
        assert [pathlib.Path(tags.filename).name for tags in found] == ["b.py"]
        assert found[0].tags == {"TODO": ["café"]}


class TestChangeVer:
    @pytest.fixture(autouse=True)
    def _tomlkit(self):
        pytest.importorskip("tomlkit")

    def _project(self, tmp_path, init='__version__ = "0.1.0"\n'):
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname = "mypkg"  # keep me\nversion = "0.1.0"\n'
        )
        (tmp_path / "src" / "mypkg").mkdir(parents=True)
        (tmp_path / "src" / "mypkg" / "__init__.py").write_text(
            '"""My pkg."""\n\n' + init + "\nOTHER = 1\n"
        )
        return tmp_path

    def _run(self, root, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "changever.py"), *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )

    def _files(self, root):
        return (
            (root / "pyproject.toml").read_text(),
            (root / "src" / "mypkg" / "__init__.py").read_text(),
        )

    @pytest.mark.parametrize(
        "old,new",
        [
            ('__version__ = "0.1.0"\n', '__version__ = "1.2.3"\n'),
            ("__version__ = '0.1.0'\n", "__version__ = '1.2.3'\n"),
            ('__version__="0.1.0"  # the "version"\n', '__version__="1.2.3"  # the "version"\n'),
        ],
    )
    def test_changes_both_files(self, tmp_path, old, new):
        root = self._project(tmp_path, init=old)
        proc = self._run(root, "1.2.3")
        assert proc.returncode == 0, proc.stdout + proc.stderr

        pyproject, init = self._files(root)
        assert pyproject == '[project]\nname = "mypkg"  # keep me\nversion = "1.2.3"\n'
        assert init == '"""My pkg."""\n\n' + new + "\nOTHER = 1\n"
        assert sorted(path.name for path in root.iterdir()) == ["pyproject.toml", "src"]

    def test_no_version_changes_nothing(self, tmp_path):
        root = self._project(tmp_path, init="VERSION = (0, 1, 0)\n")
        before = self._files(root)

        proc = self._run(root, "1.2.3")
        assert proc.returncode == 1
        assert "Unable to find a __version__" in proc.stdout
        assert self._files(root) == before

    @pytest.mark.parametrize("version", ['1.0"; import os', "1.0\\g<1>", "1.0\n2.0", ""])
    def test_bad_version_changes_nothing(self, tmp_path, version):
        root = self._project(tmp_path)
        before = self._files(root)

        proc = self._run(root, version)
        assert proc.returncode == 1
        assert "not a valid version" in proc.stdout
        assert self._files(root) == before

    def test_missing_version_arg(self, tmp_path):
        root = self._project(tmp_path)
        before = self._files(root)
        proc = self._run(root)
        assert proc.returncode == 1
        assert "Must specify a version" in proc.stdout
        assert self._files(root) == before

    def test_pre_release_version(self, tmp_path):
        root = self._project(tmp_path)
        assert self._run(root, "2.0.0rc1+local.1").returncode == 0
        assert 'version = "2.0.0rc1+local.1"' in self._files(root)[0]
        assert '__version__ = "2.0.0rc1+local.1"' in self._files(root)[1]


class TestBuildStixConf:
    def test_check(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "build_stix_conf.py"), "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
