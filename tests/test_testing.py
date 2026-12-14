"""Tests for stormlibpp.testing."""

import pytest

from stormlibpp.testing import (
    assertMainHelp,
    assertVersionsMatch,
    findVersions,
    stormLint,
)

pytest_plugins = ["pytester"]


def _svc(tmp_path, pyver="0.1.0", initver="0.1.0", yamlver="0.1.0", lockver="0.1.0"):
    """Write a minimal Storm service project and return its path."""

    root = tmp_path / "svc"
    pkg = root / "src" / "mysvc"
    (pkg / "pkgproto").mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "my_svc"\nversion = "{pyver}"\n'
    )
    (pkg / "__init__.py").write_text(f'"""My svc."""\n\n__version__ = "{initver}"\n')
    (pkg / "pkgproto" / "slib.my.yaml").write_text(
        f"name: slib.my\nversion: {yamlver}\n"
    )
    if lockver is not None:
        (root / "uv.lock").write_text(
            'version = 1\n\n[[package]]\nname = "synapse"\nversion = "2.256.0"\n\n'
            f'[[package]]\nname = "my-svc"\nversion = "{lockver}"\n'
        )
    return root


class TestVersions:
    def test_match(self, tmp_path):
        root = _svc(tmp_path)
        assert findVersions(root) == {
            "pyproject.toml": "0.1.0",
            "src/mysvc/__init__.py": "0.1.0",
            "src/mysvc/pkgproto/slib.my.yaml": "0.1.0",
            "uv.lock": "0.1.0",
        }
        assert assertVersionsMatch(root) == "0.1.0"

    def test_no_lock(self, tmp_path):
        root = _svc(tmp_path, lockver=None)
        assert "uv.lock" not in findVersions(root)
        assertVersionsMatch(root)

    @pytest.mark.parametrize(
        "kwargs", [{"initver": "0.2.0"}, {"yamlver": "0.2.0"}, {"lockver": "0.0.9"}]
    )
    def test_mismatch(self, tmp_path, kwargs):
        root = _svc(tmp_path, **kwargs)
        with pytest.raises(AssertionError, match="don't match"):
            assertVersionsMatch(root)

    def test_missing_yaml(self, tmp_path):
        root = _svc(tmp_path)
        (root / "src" / "mysvc" / "pkgproto" / "slib.my.yaml").unlink()
        with pytest.raises(AssertionError, match="package prototype"):
            assertVersionsMatch(root)


    def test_files_are_read_as_utf8(self, tmp_path, monkeypatch):
        root = _svc(tmp_path)
        for path in (
            root / "pyproject.toml",
            root / "src" / "mysvc" / "__init__.py",
            root / "src" / "mysvc" / "pkgproto" / "slib.my.yaml",
            root / "uv.lock",
        ):
            text = path.read_text(encoding="utf-8")
            path.write_text("# caf\u00e9 \u2603\n" + text, encoding="utf-8")
        # Whatever the locale's preferred encoding is.
        monkeypatch.setattr("io.text_encoding", lambda encoding, *args: encoding or "ascii")
        assert assertVersionsMatch(root) == "0.1.0"


class TestChecks:
    def test_storm_lint(self, tmp_path):
        (tmp_path / "ok.storm").write_text("$x = (1)\n$lib.print($x)\n")
        assert stormLint(tmp_path / "ok.storm", select="E") == []

        (tmp_path / "bad.storm").write_text("$x = (\n")
        findings = stormLint(tmp_path / "bad.storm", select="E")
        assert findings

    def test_storm_lint_usage_error(self, tmp_path):
        with pytest.raises(RuntimeError, match="Storm linter failed"):
            stormLint(tmp_path / "missing.storm", select="NOPE")

    def test_main_help(self):
        assert "usage" in assertMainHelp("synapse.tools.storm.lint").lower()
        with pytest.raises(AssertionError, match="exited"):
            assertMainHelp("stormlibpp.no_such_module")


class TestPlugin:
    def test_fails_deprecated_api(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import synapse.common as s_common

            def test_uses_deprecated():
                s_common.deprecated("old.thing", curv="2.1.0")

            def test_clean():
                pass
            """)
        result = pytester.runpytest_subprocess()
        # The test itself is failed, it isn't a passed test with a teardown error.
        result.assert_outcomes(passed=1, failed=1)
        result.stdout.fnmatch_lines(
            [
                "*Used deprecated Synapse APIs*",
                "*old.thing is deprecated*",
                "FAILED test_fails_deprecated_api.py::test_uses_deprecated*",
            ]
        )

    def test_fails_syntest_method(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import pytest
            import synapse.common as s_common
            import synapse.tests.utils as s_test

            class TestIt(s_test.SynTest):
                async def test_uses_deprecated(self):
                    s_common.deprecated("old.syntest", curv="2.1.0")

                async def test_failing(self):
                    s_common.deprecated("old.failing", curv="2.1.0")
                    self.eq(1, 2)

                @pytest.mark.allow_synapse_deprecations
                async def test_allowed(self):
                    s_common.deprecated("old.allowed", curv="2.1.0")
            """)
        result = pytester.runpytest_subprocess()
        # test_failing keeps its own failure, so its deprecations are a teardown error.
        result.assert_outcomes(passed=1, failed=2, errors=1)
        result.stdout.fnmatch_lines(["*old.syntest is deprecated*"])
        result.stdout.fnmatch_lines(["*AssertionError: 1 != 2*"])
        result.stdout.fnmatch_lines(["*ERROR at teardown of TestIt.test_failing*"])
        result.stdout.no_fnmatch_line("*old.allowed is deprecated*")

    def test_subtests_keep_their_outcomes(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import unittest
            import synapse.common as s_common

            class TestIt(unittest.TestCase):
                def test_subtests(self):
                    for name in ("one", "two", "three"):
                        with self.subTest(name=name):
                            s_common.deprecated(f"old.{name}", curv="2.1.0")
                            self.assertNotEqual(name, "two")
            """)
        result = pytester.runpytest_subprocess("-rA")
        # Only the failing subtest and the test itself fail, passing subtests still pass.
        result.stdout.fnmatch_lines(
            [
                "*TestIt.test_subtests (name='two')*",
                "*TestIt.test_subtests _*",
                "Used deprecated Synapse APIs:",
                "SUBFAILED(name='two') *::TestIt::test_subtests*",
                "FAILED *::TestIt::test_subtests*",
                "*= 2 failed*",
            ]
        )
        result.stdout.no_fnmatch_line("*SUBFAILED(name='one')*")
        result.stdout.no_fnmatch_line("*SUBFAILED(name='three')*")
        result.stdout.no_fnmatch_line("ERROR *")

    def test_deprecations_outside_the_call(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import pytest
            import synapse.common as s_common

            @pytest.fixture
            def setup_deprecated():
                s_common.deprecated("old.setup", curv="2.1.0")

            @pytest.fixture
            def teardown_deprecated():
                yield
                s_common.deprecated("old.teardown", curv="2.1.0")

            def test_setup(setup_deprecated):
                pass

            def test_teardown(teardown_deprecated):
                pass

            def test_both(setup_deprecated, teardown_deprecated):
                pass

            def test_failing():
                s_common.deprecated("old.failing", curv="2.1.0")
                assert False, "the real failure"

            @pytest.mark.xfail
            def test_xfail():
                s_common.deprecated("old.xfail", curv="2.1.0")
                assert False
            """)
        result = pytester.runpytest_subprocess("-rA")
        # test_setup and test_both fail in their call. test_teardown passed before its
        # deprecation was seen, and test_failing keeps its own failure: those two get a
        # teardown error. test_both gets one too, for old.teardown only. An xfail mark
        # covers the teardown error too, as it did before.
        result.assert_outcomes(passed=1, failed=3, errors=3, xfailed=2)
        for line in (
            "*the real failure*",
            "FAILED test_deprecations_outside_the_call.py::test_setup*",
            "FAILED test_deprecations_outside_the_call.py::test_both*",
            "FAILED test_deprecations_outside_the_call.py::test_failing*",
            "ERROR test_deprecations_outside_the_call.py::test_teardown*",
            "ERROR test_deprecations_outside_the_call.py::test_both*",
            "ERROR test_deprecations_outside_the_call.py::test_failing*",
        ):
            result.stdout.fnmatch_lines([line])
        result.stdout.fnmatch_lines(
            ["*ERROR at teardown of test_both*", "*Used deprecated*", "*old.teardown is*"]
        )

    def test_allow_marker(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import pytest
            import synapse.common as s_common

            @pytest.mark.allow_synapse_deprecations
            def test_uses_deprecated():
                s_common.deprecated("old.marked", curv="2.1.0")
            """)
        result = pytester.runpytest_subprocess()
        result.assert_outcomes(passed=1)
        # Its deprecations don't count as outside of a test either.
        assert result.ret == pytest.ExitCode.OK
        result.stdout.no_fnmatch_line("*outside of tests*")

    def _outside(self, pytester, ini=""):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        if ini:
            pytester.makeini(f"[pytest]\nstormlibpp_outside_deprecations = {ini}\n")
        # A deprecation logged when the test module is imported, at collection time.
        pytester.makepyfile("""
            import synapse.common as s_common

            s_common.deprecated("old.import.time", curv="2.1.0")

            def test_ok():
                pass
            """)
        return pytester.runpytest_subprocess()

    def test_outside_fails_run(self, pytester):
        result = self._outside(pytester)
        result.assert_outcomes(passed=1)
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(
            [
                "*outside of tests (failing the run)*",
                "*old.import.time*",
                '*set stormlibpp_outside_deprecations = "warn"*-o stormlibpp_outside_deprecations=warn*',
            ]
        )

    def test_outside_warn(self, pytester):
        result = self._outside(pytester, ini="warn")
        assert result.ret == pytest.ExitCode.OK
        # The hint is only for runs that fail.
        result.stdout.no_fnmatch_line("*set stormlibpp_outside_deprecations*")
        result.stdout.fnmatch_lines(["*Synapse deprecations outside of tests*"])

    def test_bad_ini_value(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makeini("[pytest]\nstormlibpp_outside_deprecations = bogus\n")
        pytester.makepyfile("def test_ok():\n    pass\n")
        result = pytester.runpytest_subprocess()
        # A usage error before any test runs, even though nothing was deprecated.
        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(
            ["*stormlibpp_outside_deprecations must be fail or warn, not 'bogus'*"]
        )
        result.stdout.no_fnmatch_line("*INTERNALERROR*")
        result.stdout.no_fnmatch_line("*1 passed*")

    def test_bad_ini_value_with_outside_deprecations(self, pytester):
        result = self._outside(pytester, ini="bogus")
        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stdout.no_fnmatch_line("*INTERNALERROR*")

    def test_module_fixture_counts_as_outside(self, pytester):
        pytester.makeconftest('pytest_plugins = ["stormlibpp.testing"]')
        pytester.makepyfile("""
            import pytest
            import synapse.common as s_common

            @pytest.fixture(scope="module")
            def shared():
                s_common.deprecated("old.module.fixture", curv="2.1.0")

            @pytest.mark.allow_synapse_deprecations
            def test_ok(shared):
                pass
            """)
        result = pytester.runpytest_subprocess()
        result.assert_outcomes(passed=1)
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(
            ["*outside of tests (failing the run)*", "*old.module.fixture*"]
        )
