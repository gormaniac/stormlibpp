"""Tests for stormlibpp.stormpkg."""

import os
import sys
import types

import pytest
import stormlibpp


class TestStormPkg:
    def test_not_subclass(self):
        with pytest.raises(RuntimeError):
            stormlibpp.StormPkg()

    def test_missing_proto(self):
        class X(stormlibpp.StormPkg):
            """If using StormPkg defaults, we can just define a docstring.
            
            We could also just write ``pass``.
            """

        with pytest.raises(stormlibpp.errors.StormPkgNoProtoError):
            X()

    def test_bad_pkg_name(self):
        class Bad(stormlibpp.StormPkg):
            proto_name = "badname"

        with pytest.raises(stormlibpp.errors.StormPkgBadDefError):
            Bad()

    def test_missing_storm_file(self):
        class Missing(stormlibpp.StormPkg):
            proto_name = "missingstorm"

        with pytest.raises(stormlibpp.errors.StormPkgNoProtoError):
            Missing(proto_dir=os.path.abspath(os.path.dirname(__file__)))

    def test_multi_pkg(self):
        class Test(stormlibpp.StormPkg):
            pass

        class OtherTest(stormlibpp.StormPkg):
            pass

        test = Test()
        othertest = OtherTest()

        assert isinstance(test.asdict(), dict)
        assert isinstance(othertest.pkgdef, dict)
        assert "othertest.lib" in othertest.modnames

    def test_storm_parse(self):
        class BadStorm(stormlibpp.StormPkg):
            pass

        with pytest.raises(stormlibpp.errors.StormPkgSyntaxError):
            BadStorm()

    def test_storm_parse_disable(self):
        class BadStorm(stormlibpp.StormPkg):
            pass

        assert "badstorm" in BadStorm(check_syntax=False).cmdnames

    def test_subclass_of_subclass(self):
        class Base(stormlibpp.StormPkg):
            proto_name = "test"

        class Test(Base):
            pass

        assert Test().pkg_name == "test"


PROTO = """
name: {name}
version: 0.0.1
synapse_version: ">=2.162.0,<3.0.0"
{body}
"""


def write_proto(dirn, name: str, body: str) -> str:
    """Write a package proto with ``body`` to ``dirn`` and return the directory."""

    (dirn / f"{name}.yaml").write_text(PROTO.format(name=name, body=body))
    return str(dirn)


class TestStormPkgSyntax:
    def test_cmd_and_mod_share_name(self, tmp_path):
        class Dup(stormlibpp.StormPkg):
            pass

        body = """
modules:
  - name: dup
commands:
  - name: dup
    descr: A command with a syntax error.
"""
        proto_dir = write_proto(tmp_path, "dup", body)
        for kind, code in (
            ("modules", "function ok() { return((1)) }"),
            ("commands", "inet:ipv4 +++"),
        ):
            (tmp_path / "storm" / kind).mkdir(parents=True)
            (tmp_path / "storm" / kind / "dup").write_text(code)

        with pytest.raises(
            stormlibpp.errors.StormPkgSyntaxError, match="The dup command from dup.yaml"
        ):
            Dup(proto_dir=proto_dir)

        pkg = Dup(proto_dir=proto_dir, check_syntax=False)
        assert pkg.cmdnames == ["dup"]
        assert pkg.modnames == ["dup"]

    def test_onload(self, tmp_path):
        class OnLoad(stormlibpp.StormPkg):
            pass

        proto_dir = write_proto(tmp_path, "onload", 'onload: "inet:ipv4 +++"')
        with pytest.raises(stormlibpp.errors.StormPkgSyntaxError, match="onload from"):
            OnLoad(proto_dir=proto_dir)

        proto_dir = write_proto(tmp_path, "onload", 'onload: "$lib.print(loaded)"')
        assert OnLoad(proto_dir=proto_dir).pkg_name == "onload"

    def test_inits(self, tmp_path):
        class Inits(stormlibpp.StormPkg):
            pass

        body = """
inits:
  key: inits:version
  versions:
    - version: 1
      name: first
      query: "$lib.print(first)"
    - version: 2
      name: second
      query: "{query}"
"""
        proto_dir = write_proto(tmp_path, "inits", body.format(query="inet:ipv4 +++"))
        with pytest.raises(
            stormlibpp.errors.StormPkgSyntaxError, match="The second init from"
        ):
            Inits(proto_dir=proto_dir)

        proto_dir = write_proto(tmp_path, "inits", body.format(query="$lib.print(b)"))
        assert Inits(proto_dir=proto_dir).pkg_name == "inits"

    def test_syntax_error_mesg(self):
        class BadStorm(stormlibpp.StormPkg):
            pass

        with pytest.raises(stormlibpp.errors.StormPkgSyntaxError) as exc:
            BadStorm()
        assert "The badstorm command from badstorm.yaml" in str(exc.value)
        assert "line 1, column" in str(exc.value)


class TestStormPkgLoadErrors:
    def test_bad_yaml(self, tmp_path):
        class BadYaml(stormlibpp.StormPkg):
            pass

        (tmp_path / "badyaml.yaml").write_text("name: [unclosed\nversion: {")
        with pytest.raises(stormlibpp.errors.StormPkgBadDefError):
            BadYaml(proto_dir=str(tmp_path))

    def test_module_not_imported(self):
        class NoMod(stormlibpp.StormPkg):
            pass

        NoMod.__module__ = "stormlibpp_tests.not_imported"
        with pytest.raises(stormlibpp.errors.StormPkgResolveError):
            NoMod()

    def test_module_without_file(self, monkeypatch):
        class NoFile(stormlibpp.StormPkg):
            pass

        for mod in (types.ModuleType("nofile"), types.SimpleNamespace(__file__=None)):
            monkeypatch.setitem(sys.modules, "stormlibpp_tests.nofile", mod)
            NoFile.__module__ = "stormlibpp_tests.nofile"
            with pytest.raises(stormlibpp.errors.StormPkgResolveError):
                NoFile()
