"""Render the desktop user guide as a self-contained web page."""

import argparse
from html import escape
from pathlib import Path
import re
from string import Template
from urllib.parse import urljoin

from markdown_it import MarkdownIt


RELEASE = Path(__file__).resolve().parent
README_URL = "https://github.com/KaiCao2003/RF-Map-Viewer/blob/main/python/README.md"


def render_guide(source: str) -> str:
    guide = source.split("\n## User Guide — Stable RF Map Viewer\n", 1)[1].split("\n## ", 1)[0]
    # The web navigation is generated from the headings so each link has a matching target.
    intro, contents = guide.split("\n### Contents\n", 1)
    _, sections = contents.split("\n### ", 1)
    markdown = MarkdownIt("commonmark", {"html": False}).enable("table")
    tokens = markdown.parse(intro + "\n### " + sections.rstrip().removesuffix("---"))
    links = []
    for i, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h3":
            title = tokens[i + 1].content
            anchor = re.sub(r"[^\w]+", "-", title.casefold()).strip("-")
            token.attrSet("id", anchor)
            token.tag = tokens[i + 2].tag = "h2"
            links.append(f'<li><a href="#{anchor}">{escape(title)}</a></li>')
        for child in token.children or ():
            if child.type == "link_open":
                href = child.attrs["href"]
                if not href.startswith("#"):
                    child.attrSet("href", urljoin(README_URL, href))

    template = Template((RELEASE / "help-template.html").read_text(encoding="utf-8"))
    return template.substitute(
        navigation="\n".join(links),
        article=markdown.renderer.render(tokens, markdown.options, {}),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination HTML file.")
    destination = parser.parse_args().output
    source = (RELEASE.parent / "python" / "README.md").read_text(encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_guide(source), encoding="utf-8")
