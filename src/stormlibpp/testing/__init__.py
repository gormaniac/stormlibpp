"""A pytest plugin and helpers for testing Storm services and Storm packages.

Enable the plugin from a project's ``tests/conftest.py``::

    pytest_plugins = ["stormlibpp.testing"]

It isn't registered as an auto-loaded entry point, so installing StormLib++ never changes
another project's test runs.

**Synapse deprecations fail the tests.** Synapse doesn't report deprecations through
Python's warnings module, so pytest's ``filterwarnings`` can't catch them. They're logged
instead:

- ``synapse.common.deprecated()`` logs "<name> is deprecated in <ver>..." for Python APIs,
  tools, and Storm APIs. It's lru_cached, so it only logs once per process.
- Storm runtime deprecations (``$lib.dict()``, deprecated props, ``cron.add --hourly``...)
  go through ``Snap.warn()``, which sends a Storm warn message and usually logs it too.
- Loading a Storm package logs deprecated package keys, ex. a command's forms key.

The plugin collects all three for each test and fails the test if any were seen. A test
that would have passed is reported as failed; deprecations only seen while the test's
fixtures are torn down (or in a test that didn't pass) are reported as a teardown error.
Mark a test with ``@pytest.mark.allow_synapse_deprecations`` if it has to exercise a
deprecated API on purpose.

Deprecations logged outside of a test, ex. a deprecated import at collection time, are
listed in the terminal summary and **fail the run**. Set the ``stormlibpp_outside_deprecations``
ini option to ``warn`` to only list them. Any other value is a usage error.

Class, module, package and session scoped fixtures are set up before, and torn down after,
a test's own collection starts and stops. So deprecations they log count as outside of a
test, and the ``allow_synapse_deprecations`` marker doesn't cover them.

**Local test servers work behind a proxy.** ``127.0.0.1`` and ``localhost`` are added to
``NO_PROXY``, so a fake upstream API on localhost is reached directly.

The helpers in ``stormlibpp.testing.checks`` cover the checks every service should have:
its versions match (``assertVersionsMatch``), its Storm lints clean (``stormLint``), and its
entry point starts (``assertMainHelp``).
"""

import logging
import os
import re

import pytest
import synapse.common as s_common
import synapse.lib.snap as s_snap

from .checks import assertMainHelp, assertVersionsMatch, findVersions, stormLint

__all__ = ["assertMainHelp", "assertVersionsMatch", "findVersions", "stormLint"]

for _var in ("NO_PROXY", "no_proxy"):
    _hosts = [h for h in os.environ.get(_var, "").split(",") if h]
    _hosts += [h for h in ("127.0.0.1", "localhost") if h not in _hosts]
    os.environ[_var] = ",".join(_hosts)


# Deprecation messages that aren't about the code under test.
_IGNORED = (
    # The Cortex's startup advice about its own unused deprecated model elements.
    re.compile(r"^Detected \d+ deprecated properties unlocked and not in use"),
    # Synapse's test model, loaded by getTestCore(), extends a deprecated type.
    re.compile(r"^The type test:\S+ is based on a deprecated type"),
)


class _SynDeprecations(logging.Handler):
    """Collects Synapse deprecation messages, per test and outside of tests."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.intest = None
        self.outside = set()

    def add(self, mesg: str) -> None:
        """Record a message if it's about a deprecation."""
        if "deprecat" not in mesg.lower() or any(r.search(mesg) for r in _IGNORED):
            return
        if self.intest is not None:
            self.intest.add(mesg)
        else:
            self.outside.add(mesg)

    def emit(self, record: logging.LogRecord) -> None:
        """Record deprecation messages logged by any synapse logger."""
        self.add(record.getMessage())


_SYN_DEPRS = _SynDeprecations()
# Attach at import, not in pytest_configure, so deprecations logged while the conftest
# that enables this plugin imports the code under test are seen too.
logging.getLogger("synapse").addHandler(_SYN_DEPRS)


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the ini option for deprecations logged outside of tests."""
    parser.addini(
        "stormlibpp_outside_deprecations",
        "fail (default) or warn when Synapse deprecations are logged outside of a test.",
        default="fail",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the opt out marker, and check the ini option before any test runs."""
    _failOutside(config)
    config.addinivalue_line(
        "markers",
        "allow_synapse_deprecations: don't fail the test for using deprecated Synapse APIs.",
    )


def _failOutside(config: pytest.Config) -> bool:
    mode = str(config.getini("stormlibpp_outside_deprecations")).strip().lower()
    if mode not in ("fail", "warn"):
        raise pytest.UsageError(
            f"stormlibpp_outside_deprecations must be fail or warn, not {mode!r}."
        )
    return mode == "fail"


def pytest_sessionfinish(session: pytest.Session, exitstatus) -> None:
    """Fail the run for deprecations logged outside of a test."""
    if _SYN_DEPRS.outside and _failOutside(session.config) and exitstatus == 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """List deprecations that were logged outside of a test, ex. at import time."""
    if _SYN_DEPRS.outside:
        fail = _failOutside(config)
        title = "Synapse deprecations outside of tests"
        terminalreporter.section(
            title + (" (failing the run)" if fail else ""), red=fail
        )
        for mesg in sorted(_SYN_DEPRS.outside):
            terminalreporter.line(mesg)
        if fail:
            terminalreporter.line("")
            terminalreporter.line(
                'To only list these, set stormlibpp_outside_deprecations = "warn" in your '
                "pytest config, or run with -o stormlibpp_outside_deprecations=warn."
            )


_SEEN = pytest.StashKey[set]()
"""The deprecations a test has used so far."""
_REPORTED = pytest.StashKey[set]()
"""The deprecations a test has already been failed for."""


def _usedMesg(seen: set) -> str:
    return "Used deprecated Synapse APIs:\n" + "\n".join(sorted(seen))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item):
    """Fail a test that would have passed, but used a deprecated Synapse API."""
    outcome = yield
    seen = item.stash.get(_SEEN, None)
    # A test that didn't pass, or is expected to fail, keeps its own outcome. Its
    # deprecations are reported when the fixture is torn down instead.
    if (
        not seen
        or outcome.excinfo is not None
        # unittest (so SynTest) tests keep their errors here instead of raising them.
        or getattr(item, "_excinfo", None)
        or item.get_closest_marker("xfail")
        or not hasattr(outcome, "force_exception")
    ):
        return
    item.stash[_REPORTED] = set(seen)
    outcome.force_exception(pytest.fail.Exception(_usedMesg(seen), pytrace=False))


def _allowed(request: pytest.FixtureRequest) -> bool:
    """Whether the test is marked with allow_synapse_deprecations."""
    if request.node.get_closest_marker("allow_synapse_deprecations"):
        return True
    # SynTest wraps its async test methods on the instance, which hides their marks from
    # pytest, so check the method on the class too.
    func = getattr(
        request.cls, getattr(request.node, "originalname", request.node.name), None
    )
    return any(
        m.name == "allow_synapse_deprecations" for m in getattr(func, "pytestmark", ())
    )


@pytest.fixture(autouse=True)
def _failOnSynapseDeprecations(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
):
    """Fail the test if it used a deprecated Synapse API."""
    if _allowed(request):
        # Still collect them, or they'd be counted as outside of a test and fail the run.
        _SYN_DEPRS.intest = set()
        try:
            yield
        finally:
            _SYN_DEPRS.intest = None
        return

    # Storm warn messages sent with log=False never reach the logging handler.
    warn = s_snap.Snap.warn

    async def _warn(self, mesg, log=True, **info):
        if not log:
            _SYN_DEPRS.add(mesg)
        return await warn(self, mesg, log=log, **info)

    monkeypatch.setattr(s_snap.Snap, "warn", _warn)

    # Let each test see deprecations already logged by an earlier test.
    s_common.deprecated.cache_clear()
    _SYN_DEPRS.intest = seen = set()
    request.node.stash[_SEEN] = seen
    try:
        yield
    finally:
        _SYN_DEPRS.intest = None

    # The test's call was already failed for these, see pytest_runtest_call().
    seen -= request.node.stash.get(_REPORTED, set())
    if seen:
        pytest.fail(_usedMesg(seen), pytrace=False)
