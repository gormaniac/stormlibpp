import argparse
import io
import re
import os
import pathlib


PATTERNS = {
    "TODO": re.compile(r"(((?:#|//)\s(TODO)\s-\s)(.+$))", re.MULTILINE),
    "NOTE": re.compile(r"(((?:#|//)\s(NOTE)\s-\s)(.+$))", re.MULTILINE),
    "FIXME": re.compile(r"(((?:#|//)\s(FIXME)\s-\s)(.+$))", re.MULTILINE),
    "BUG": re.compile(r"(((?:#|//)\s(BUG)\s-\s)(.+$))", re.MULTILINE),
    "HACK": re.compile(r"(((?:#|//)\s(HACK)\s-\s)(.+$))", re.MULTILINE),
    "ALL": re.compile(r"(((?:#|//)\s([A-Z]+|\!\!\!|\?\?\?)\s-\s)(.+$))", re.MULTILINE),
}


class CodeTags:
    def __init__(self, filename: str) -> None:
        self.tags: dict[str, list] = dict()
        self.filename = str(filename)

    def __repr__(self) -> str:
        return f'CodeTags(filename="{self.filename}")'
    
    def __str__(self) -> str:
        # NOTE - A StringIO's initial value is overwritten by writes, so write the header.
        out = io.StringIO()
        print(f"{self.filename}:", file=out)
        for tag, comments in self.tags.items():
            print(tag, file=out)
            for comment in comments:
                print(f"\t- {comment}", file=out)
        return out.getvalue()

    def add(self, tag_name: str, comment: str):
        if tag_name not in self.tags:
            self.tags[tag_name] = list()

        self.tags[tag_name].append(comment)

    @classmethod
    def find(
        cls,
        filename: str,
        only: str = "",
        normal: bool = False,
        all: bool = False,
    ):
        """Find all PEP-350 code tags in filename."""

        if all:
            patterns = [PATTERNS["ALL"]]
        elif normal:
            patterns = [ptrn for key, ptrn in PATTERNS.items() if key != "ALL"]
        elif only:
            try:
                patterns = [PATTERNS[only.upper()]]
            except KeyError as err:
                raise ValueError(
                    f"The specific code tag {only} is not supported"
                ) from err
        else:
            raise ValueError("Invalid options passed to CodeTags.find!")

        code_tags = cls(filename)

        try:
            with open(filename, "r", encoding="utf-8") as fd:
                fdata = fd.read()
                for pattern in patterns:
                    for match_obj in pattern.finditer(fdata):
                        code_tags.add(match_obj.group(3), match_obj.group(4))
        except (IOError, re.error) as e:
            raise RuntimeError(f"Unable to find code tags in {filename}: {e}")
        
        return code_tags

    def print(self, fd=None):
        print(str(self), file=fd)


def find_code_tags(
    folder: str,
    only: str = "",
    normal: bool = False,
    all: bool = False,
):
    """Walk folder and find PEP-350 code tags.

    Folders named ``.git``, ``doc`` or ``__pycache__`` under ``folder`` are skipped,
    as are files that aren't UTF-8 text.
    """

    skips = {".git", "doc", "__pycache__"}

    for dpath, dnames, fnames in os.walk(folder):

        # NOTE - Only names under folder count, not the path that leads to folder.
        dnames[:] = sorted(dname for dname in dnames if dname not in skips)

        for fname in fnames:
            if (fname.endswith(".yaml") or fname.endswith(".json")):
                continue
            fullpath = os.path.join(dpath, fname)
            try:
                code_tags = CodeTags.find(fullpath, only=only, normal=normal, all=all)
            except UnicodeDecodeError:
                # Not a text file.
                continue
            yield code_tags


def main():
    """The main function."""

    parser = argparse.ArgumentParser(
        description="Find all PEP-350 code tags in the project."
    )
    parser.add_argument(
        "-t",
        "--tag",
        help="A specific code tag to look for.",
        choices=[key.lower() for key in PATTERNS.keys() if key != "ALL"],
    )
    parser.add_argument(
        "-a",
        "--all",
        help="Look for all code tags  in PEP-350.",
        action="store_true"
    )

    args = parser.parse_args()

    if (not args.all) and (not args.tag):
        normal = True
    else:
        normal = False

    folder = pathlib.Path(__file__).parent.parent.resolve()/"src"

    # TODO - Figure out how to skip files with no tags found
    for code_tags in find_code_tags(folder, only=args.tag, normal=normal, all=args.all):
        code_tags.print()


if __name__ == "__main__":
    main()
