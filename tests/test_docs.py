"""Check that relative links and heading anchors in the Markdown files resolve."""

import re
import unittest
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

from pyvidsort.archive import SUPPORTED
from pyvidsort.catalog import SONY

ROOT = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[`~]*[ \t]*$", re.MULTILINE | re.DOTALL)
CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
LINK = re.compile(
    r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|^\[[^\]]+\]:\s*(\S+)", re.MULTILINE
)
SOURCE = re.compile(r"\b(?:href|src|srcset)=\"([^\"]+)\"")
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
ANCHOR = re.compile(r"<a\s+(?:id|name)=\"([^\"]+)\"")


def pages():
    folders = (ROOT, ROOT / ".github", ROOT / "native", ROOT / "tests", ROOT / "tools")
    found = [page for folder in folders for page in folder.glob("*.md")]
    return sorted([*found, *(ROOT / "docs").rglob("*.md")])


def anchors(text):
    """Return the anchors GitHub generates for the headings of one page."""
    text = FENCE.sub("", text)
    names, seen = set(ANCHOR.findall(text)), Counter()
    for title in HEADING.findall(text):
        title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", title).replace("`", "")
        name = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        names.add(f"{name}-{seen[name]}" if seen[name] else name)
        seen[name] += 1
    return names


def links(text):
    text = CODE.sub("", FENCE.sub("", text))
    return [a or b for a, b in LINK.findall(text)] + SOURCE.findall(text)


def problems(root, files):
    texts = {page: page.read_text(encoding="utf-8") for page in files}
    for page, text in texts.items():
        for link in links(text):
            if re.match(r"[a-z][a-z0-9+.-]*:|//", link, re.IGNORECASE):
                continue
            path, _, anchor = link.partition("#")
            target = (page.parent / unquote(path)).resolve() if path else page
            name = f"{page.relative_to(root)}: {link}"
            if root not in (target, *target.parents) or not target.exists():
                yield f"{name} has no target"
            elif anchor and target.suffix == ".md":
                text = texts.get(target) or target.read_text(encoding="utf-8")
                if unquote(anchor) not in anchors(text):
                    yield f"{name} has no matching heading"


class DocumentationTests(unittest.TestCase):
    @unittest.skipUnless((ROOT / "docs").is_dir(), "Requires a source checkout")
    def test_relative_links_resolve(self):
        files = pages()
        self.assertGreater(len(files), 50)
        self.assertEqual(list(problems(ROOT, files)), [])

    @unittest.skipUnless((ROOT / "docs").is_dir(), "Requires a source checkout")
    def test_guides_name_every_file_type_that_belongs_to_a_clip(self):
        guide = ROOT / "docs/guide"
        text = (guide / "batch-and-exchange.md").read_text(encoding="utf-8")
        (types,) = re.findall(r"The whole clip is copied, with its ([\w\s,]+?)\s+files\.", text)
        self.assertEqual({"." + t.lower() for t in re.split(r",\s+|\s+and\s+", types)}, SUPPORTED)
        rows = (guide / "scanning.md").read_text(encoding="utf-8")
        for page in (text, rows):
            for suffix, tag in SONY.items():
                self.assertIn(f"`C0001{tag.upper()}{suffix.upper()}`", page)

    def test_anchors_follow_github_headings(self):
        text = '# One `two` & [three](x.md)\n## Same\n## Same\n```\n# code\n```\n<a id="own"></a>\n'
        self.assertEqual(anchors(text), {"one-two--three", "same", "same-1", "own"})

    def test_links_skip_code(self):
        text = (
            '[a](one.md) `[b](two.md)`\n```\n[c](three.md)\n```\n[d]: four.md\n<img src="five.gif">'
        )
        self.assertEqual(links(text), ["one.md", "four.md", "five.gif"])


if __name__ == "__main__":
    unittest.main()
