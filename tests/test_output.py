"""Tests for stormlibpp.output."""

import io
import json

import pytest
import synapse.lib.output as s_output

import stormlibpp.output as output
from stormlibpp.errors import StormRaiseError


@pytest.fixture
def outp(monkeypatch):
    """Collect what the output module prints instead of writing it to stdout."""

    outp = s_output.OutPutStr()
    monkeypatch.setattr(output, "OUTP", outp)
    return outp


class TestHandleErr:
    def test_bad_syntax(self, outp):
        info = {"at": 10, "text": "inet:ipv4 +++", "mesg": "Unexpected token '+'"}
        output.handle_err(("err", ("BadSyntax", info)))
        assert str(outp) == (
            "inet:ipv4 +++\n" "          ^\n" "Syntax Error: Unexpected token '+'\n"
        )

    def test_bad_syntax_long_text(self, outp):
        text = "x" * 50 + " +++ " + "y" * 50
        info = {"at": 51, "text": text, "mesg": "Unexpected token"}
        output.handle_err(("err", ("BadSyntax", info)))
        lines = str(outp).splitlines()
        assert lines[0] == "..." + text[21:81] + "..."
        assert lines[1] == " " * 33 + "^"

    def test_bad_syntax_without_text(self, outp):
        # Not every BadSyntax error has the query text and position, ex. a bad tag name.
        for info in (
            {"mesg": "Invalid tag name."},
            {"mesg": "Invalid tag name.", "at": 3},
            {"mesg": "Invalid tag name.", "text": None},
        ):
            output.handle_err(("err", ("BadSyntax", info)))
        assert str(outp) == "ERROR: Invalid tag name.\n" * 3

    def test_storm_raise(self, outp):
        mesg = ("err", ("StormRaise", {"errname": "stormlibpp:exit", "mesg": "bye"}))
        with pytest.raises(StormRaiseError, match="stormlibpp:exit: bye"):
            output.handle_err(mesg)

        output.handle_err(mesg, storm_raise=False)
        assert str(outp) == "ERROR: bye\n"

    def test_other_storm_raise_is_printed(self, outp):
        mesg = ("err", ("StormRaise", {"errname": "foo:bar", "mesg": "nope"}))
        output.handle_err(mesg)
        assert str(outp) == "ERROR: nope\n"


class TestHandleMsg:
    def test_warn(self, outp):
        logfd = io.BytesIO()
        mesg = ("warn", {"mesg": "careful", "path": "/x", "code": 3})

        output.handle_msg(mesg, logfd=logfd)
        output.handle_msg(mesg, logfd=logfd)

        assert str(outp) == "WARNING: careful path=/x, code=3\n" * 2
        # The message isn't changed, so it's logged (and can be handled again) in full.
        assert mesg == ("warn", {"mesg": "careful", "path": "/x", "code": 3})
        logged = [json.loads(line) for line in logfd.getvalue().splitlines()]
        assert logged == [["warn", {"mesg": "careful", "path": "/x", "code": 3}]] * 2

    def test_warn_mesg_only(self, outp):
        output.handle_msg(("warn", {"mesg": "careful"}))
        assert str(outp) == "WARNING: careful\n"

    def test_storm_raise(self, outp):
        mesg = ("err", ("StormRaise", {"errname": "stormlibpp:exit", "mesg": "bye"}))
        with pytest.raises(StormRaiseError):
            output.handle_msg(mesg)
        assert str(outp) == ""

        logfd = io.BytesIO()
        output.handle_msg(mesg, storm_raise=False, logfd=logfd)
        assert str(outp) == "ERROR: bye\n"
        assert json.loads(logfd.getvalue()) == [
            "err",
            ["StormRaise", {"errname": "stormlibpp:exit", "mesg": "bye"}],
        ]

    def test_print_and_skips(self, outp):
        output.handle_msg(("print", {"mesg": "hi"}))
        output.handle_msg(("print", {"mesg": "skipped"}), print_skips=["print"])
        assert str(outp) == "hi\n"

    def test_node(self, outp):
        node = (
            ("inet:ipv4", 16843009),
            {
                "props": {"type": "unicast", ".created": 1},
                "tags": {"test": (None, None)},
                "repr": "1.1.1.1",
                "reprs": {".created": "1970/01/01 00:00:00.001"},
            },
        )
        output.handle_msg(("node", node))
        assert str(outp) == (
            "\ninet:ipv4=1.1.1.1\n"
            "        :type = unicast\n"
            "        .created = 1970/01/01 00:00:00.001\n"
            "        #test\n"
        )
