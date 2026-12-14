"""Tests for the stormlibpp.import CLI."""

import contextlib
import importlib
import json

import pytest
import synapse.exc as s_exc
import synapse.telepath as s_telepath
import synapse.tests.utils as s_test

# NOTE - "import" is a keyword, so the module can't be imported with a statement.
s_import = importlib.import_module("stormlibpp.import")


def _nocreds(*args, **kwargs):
    raise AssertionError("Credentials must not be prompted for!")


@pytest.fixture(autouse=True)
def _no_prompts(monkeypatch):
    """Fail, rather than hang, if anything tries to prompt for credentials."""
    monkeypatch.delenv("CORTEX_USER", raising=False)
    monkeypatch.delenv("CORTEX_PASS", raising=False)
    monkeypatch.setattr("builtins.input", _nocreds)
    monkeypatch.setattr("getpass.getpass", _nocreds)


async def _run(*argv):
    """Run the import CLI like ``python -m stormlibpp.import`` would."""
    return await s_import.main([str(arg) for arg in argv])


def _logged(path, mtype="print"):
    """Get the ``mesg`` (or the body) of every message of one type in an import logfile."""
    mesgs = [json.loads(line) for line in path.read_text().splitlines()]
    return [
        mesg[1].get("mesg") if isinstance(mesg[1], dict) else mesg[1]
        for mesg in mesgs
        if mesg[0] == mtype
    ]


class TestFindDataFiles:
    def test_names(self, tmp_path):
        script = str(tmp_path / "foo.storm")
        files = [
            str(tmp_path / name)
            for name in (
                "foo.csv",
                "foo_1.csv",
                "foo_22.json",
                "foo.txt",
                "foobar.csv",
                "foo_bar.csv",
                "foo_1x.csv",
                "afoo.csv",
                "foo.yaml",
            )
        ] + [str(tmp_path / "sub" / "foo.csv")]

        assert s_import.find_data_files(script, files) == [
            (str(tmp_path / "foo.csv"), "csv"),
            (str(tmp_path / "foo_1.csv"), "csv"),
            (str(tmp_path / "foo_22.json"), "json"),
            (str(tmp_path / "foo.txt"), "txt"),
        ]

    def test_name_is_literal(self, tmp_path):
        script = str(tmp_path / "a.b+c.storm")
        files = [str(tmp_path / "a.b+c.csv"), str(tmp_path / "aXbbc.csv")]
        assert s_import.find_data_files(script, files) == [(files[0], "csv")]


class TestLocal(s_test.SynTest):
    """End to end runs against a temp Cortex (--local)."""

    @pytest.fixture(autouse=True)
    def _fixtures(self, tmp_path, capsys, monkeypatch):
        self.tmp_path = tmp_path
        self.capsys = capsys
        self.monkeypatch = monkeypatch

    async def test_basic(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        scripts = tmp_path / "scripts"
        (scripts / "sub").mkdir(parents=True)
        (scripts / "01.storm").write_text("[ inet:fqdn=first.example ] $lib.print(one)")
        (scripts / "sub" / "02.storm").write_text(
            "inet:fqdn=first.example $lib.print(`two {$node.repr()}`)"
        )

        # get_cortex_creds is never called, and the builtin prompts are never reached.
        assert await _run("--local", scripts) == 0
        out = capsys.readouterr().out
        assert "one" in out
        assert "two first.example" in out
        assert out.index("one") < out.index("two first.example")

    async def test_no_cred_prompt(self):
        tmp_path = self.tmp_path
        monkeypatch = self.monkeypatch
        (tmp_path / "a.storm").write_text("$lib.print(hi)")
        monkeypatch.setattr(s_import, "get_cortex_creds", _nocreds)
        assert await _run("--local", tmp_path) == 0

    async def test_local_and_cortex(self):
        tmp_path = self.tmp_path
        retn = await _run("--local", "--cortex", "tcp://127.0.0.1:1", tmp_path)
        assert "both cortex and local" in retn

    async def test_stormopts_file(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "a.storm").write_text("$lib.print(`opt={$foo}`)")
        opts = tmp_path / "opts.yaml"
        opts.write_text("vars:\n  foo: bar\n")

        assert await _run("--local", "--stormopts-file", opts, scripts) == 0
        assert "opt=bar" in capsys.readouterr().out

    async def test_stormopts_file_empty(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "a.storm").write_text("$lib.print(ran)")
        opts = tmp_path / "opts.yaml"
        opts.write_text("# nothing here\n")

        assert await _run("--local", "--stormopts-file", opts, scripts) == 0
        assert "ran" in capsys.readouterr().out

    async def test_stormopts_file_invalid(self):
        tmp_path = self.tmp_path
        opts = tmp_path / "opts.yaml"
        opts.write_text("- a\n- list\n")
        assert "must define a mapping" in await _run(
            "--local", "--stormopts-file", opts, tmp_path
        )

        assert "Unable to load the stormopts file" in await _run(
            "--local", "--stormopts-file", tmp_path / "missing.yaml", tmp_path
        )

    async def test_view_is_used(self):
        tmp_path = self.tmp_path
        (tmp_path / "a.storm").write_text("[ inet:fqdn=view.example ]")
        # A temp Cortex has no such view, so the script fails if --view is used.
        with pytest.raises(s_exc.NoSuchView):
            await _run("--local", "--view", "a" * 32, tmp_path)

    async def test_data_file_matching(self):
        tmp_path = self.tmp_path
        text = "for $row in $rows { $lib.print(`{$name}:{$row.0}`) }"
        (tmp_path / "foo.storm").write_text("$name=foo " + text)
        (tmp_path / "foobar.storm").write_text("$name=foobar " + text)
        (tmp_path / "foo.csv").write_text("a,1\n")
        (tmp_path / "foo_1.csv").write_text("b,2\n")
        (tmp_path / "foo_x.csv").write_text("nope,0\n")
        (tmp_path / "foobar.csv").write_text("c,3\n")
        (tmp_path / "foobar_2.csv").write_text("d,4\n")
        log = tmp_path / "log.jsonl"

        assert await _run("--local", "--logfile", log, tmp_path) == 0
        assert _logged(log) == ["foo:a", "foo:b", "foobar:c", "foobar:d"]

    async def test_storm_errors_exit_nonzero(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        (tmp_path / "1.storm").write_text("[ inet:ipv4=notanip ]")
        (tmp_path / "2.storm").write_text('$lib.print("still ran")')
        (tmp_path / "3.storm").write_text("for $row in $rows { [ inet:ipv4=$row.0 ] }")
        (tmp_path / "3.csv").write_text("alsonotanip\n")
        (tmp_path / "4.storml").write_text("$lib.print(line)\n[ inet:ipv4=nope ]\n")
        log = tmp_path / "log.jsonl"

        assert await _run("--local", "--logfile", log, tmp_path) == 1
        out = capsys.readouterr().out
        # Errors don't stop the import.
        assert "still ran" in out
        assert "3 Storm error(s)" in out
        assert len(_logged(log, "err")) == 3

    async def test_logfile_closed_on_exception(self):
        tmp_path = self.tmp_path
        monkeypatch = self.monkeypatch
        (tmp_path / "a.storm").write_text("$lib.print(hi)")
        fds = []
        genfile = s_import.s_common.genfile

        def _genfile(*args):
            fds.append(genfile(*args))
            return fds[-1]

        async def _boom(*args, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(s_import.s_common, "genfile", _genfile)
        monkeypatch.setattr(s_import, "import_storm_text", _boom)

        with pytest.raises(RuntimeError, match="boom"):
            await _run("--local", "--logfile", tmp_path / "log.jsonl", tmp_path)
        assert fds and fds[0].closed

    async def test_storml_with_data_file(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        (tmp_path / "lines.storml").write_text(
            "// a comment\n$lib.print(first) | spin\n\n$lib.print(second) | spin\n"
        )
        (tmp_path / "lines.csv").write_text("a\nb\n")
        log = tmp_path / "log.jsonl"

        assert await _run("--local", "--logfile", log, tmp_path) == 0
        assert _logged(log) == ["first", "second"]
        # Each line ran in its own runtime, not all lines at once per data file.
        assert len(_logged(log, "init")) == 2
        out = capsys.readouterr().out
        assert "Data files are not supported for .storml scripts" in out

    async def test_storml_shares_name_with_storm(self):
        tmp_path = self.tmp_path
        capsys = self.capsys
        (tmp_path / "both.storml").write_text("$lib.print(line)\n")
        (tmp_path / "both.storm").write_text(
            "for $row in $rows { $lib.print(`row {$row.0}`) }"
        )
        (tmp_path / "both.csv").write_text("a\n")
        log = tmp_path / "log.jsonl"

        assert await _run("--local", "--logfile", log, tmp_path) == 0
        assert _logged(log) == ["row a", "line"]
        # The data file belongs to both.storm, so there's nothing to warn about.
        assert "not supported" not in capsys.readouterr().out

    def _header_files(self, tmp_path):
        (tmp_path / "c.storm").write_text(
            "for $row in $rows { $lib.print(`csv {$row.0}`) }"
        )
        (tmp_path / "c.csv").write_text('"multi\nline header",other\nr1,x\nr2,y\n')
        (tmp_path / "t.storm").write_text("for $row in $rows { $lib.print(`txt {$row}`) }")
        (tmp_path / "t.txt").write_text("l1\nl2\n")
        (tmp_path / "j.storm").write_text(
            "for ($key, $valu) in $rows { $lib.print(`json {$key}`) }"
        )
        (tmp_path / "j.json").write_text('{"k1": 1,\n"k2": 2}\n')
        return tmp_path / "log.jsonl"

    async def test_csv_header(self):
        tmp_path = self.tmp_path
        log = self._header_files(tmp_path)
        assert await _run("--local", "--csv-header", "--logfile", log, tmp_path) == 0
        # Only the CSV loses its (multi-line) header row.
        assert _logged(log) == [
            "csv r1",
            "csv r2",
            "json k1",
            "json k2",
            "txt l1",
            "txt l2",
        ]

    async def test_no_csv_header(self):
        tmp_path = self.tmp_path
        log = self._header_files(tmp_path)
        assert await _run("--local", "--logfile", log, tmp_path) == 0
        assert _logged(log)[:3] == ["csv multi\nline header", "csv r1", "csv r2"]


class TestCortex(s_test.SynTest):
    """Runs against a test Cortex, to check what the import did to it."""

    async def test_view(self):
        async with self.getTestCore() as core:
            fork = await core.callStorm("return($lib.view.get().fork().iden)")

            @contextlib.asynccontextmanager
            async def core_obj():
                yield core

            with self.getTestDir() as dirn, pytest.MonkeyPatch.context() as patch:
                patch.setattr(s_import, "get_cortex_obj", lambda **kwargs: core_obj)
                with open(f"{dirn}/a.storm", "w") as fd:
                    fd.write("[ inet:fqdn=view.example ]")

                self.eq(0, await s_import.main(["--local", "--view", fork, dirn]))

            self.len(0, await core.nodes("inet:fqdn=view.example"))
            self.len(1, await core.nodes("inet:fqdn=view.example", opts={"view": fork}))

    async def _connect(self, argv, creds=_nocreds):
        """Run main with a fake Cortex factory, return (get_cortex_obj kwargs, teleenv used)."""
        seen = {"teleenv": False}

        async with self.getTestCore() as core:

            @contextlib.asynccontextmanager
            async def core_obj():
                yield core

            def get_cortex_obj(**kwargs):
                seen["kwargs"] = kwargs
                return core_obj

            @contextlib.asynccontextmanager
            async def withTeleEnv():
                seen["teleenv"] = True
                yield

            with self.getTestDir() as dirn, pytest.MonkeyPatch.context() as patch:
                patch.setattr(s_import, "get_cortex_obj", get_cortex_obj)
                patch.setattr(s_import, "get_cortex_creds", creds)
                patch.setattr(s_telepath, "withTeleEnv", withTeleEnv)
                self.eq(0, await s_import.main([*argv, dirn]))

        return seen["kwargs"], seen["teleenv"]

    async def test_telepath_uses_tele_env(self):
        kwargs, teleenv = await self._connect(["--cortex", "aha://cortex..."])
        self.true(teleenv)
        self.eq(kwargs["cortex"], "aha://cortex...")
        self.false(kwargs["http"])
        self.true(kwargs["ssl_verify"])
        self.eq(("", ""), (kwargs["username"], kwargs["password"]))

    async def test_http_gets_creds(self):
        kwargs, teleenv = await self._connect(
            ["--cortex", "https://cortex.example", "--http", "--no-verify", "--user", "me"],
            creds=lambda user: (user, "secret"),
        )
        self.false(teleenv)
        self.true(kwargs["http"])
        self.false(kwargs["ssl_verify"])
        self.eq(("me", "secret"), (kwargs["username"], kwargs["password"]))

    async def test_telepath(self):
        """A real Telepath connection, through stormlibpp.utils.get_cortex_obj."""
        async with self.getTestCore() as core:
            with self.getTestDir() as dirn:
                with open(f"{dirn}/a.storm", "w") as fd:
                    fd.write("[ inet:fqdn=telepath.example ]")

                self.eq(0, await s_import.main(["--cortex", core.getLocalUrl(), dirn]))

            self.len(1, await core.nodes("inet:fqdn=telepath.example"))
