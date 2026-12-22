"""Offline triage of authored HTML for reader obstacles. Never fetch or run content."""
import argparse
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
from urllib.parse import unquote


VOID = set("area base br col embed hr img input link meta param source track wbr".split())
CONTROLS = {"button", "input", "select", "textarea", "a"}
ROLES = {"button", "switch", "link", "slider", "tab", "checkbox", "radio"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.nodes = []
        self.issues = set()
        self.objects = Counter()

    def flag(self, item, message):
        self.issues.add((item["line"], message))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        n = dict(tag=tag, attrs=a, line=self.getpos()[0], words=False, label=False,
                 title=False, headers=False, embedded=False)
        self.nodes.append(n)
        self.objects[tag] += 1
        if tag == "th":
            for parent in reversed(self.stack):
                if parent["tag"] == "table":
                    parent["headers"] = True
                    break
        if tag in ("svg", "title"):
            n["embedded"] = any(p["tag"] == "svg" for p in self.stack)
        if tag in CONTROLS:
            n["parents"] = [p for p in self.stack if p["tag"] == "label"]
        if tag == "img" and (a.get("alt") or "").strip():
            for p in self.stack:
                p["label"] = True
        if tag not in VOID:
            self.stack.append(n)

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, -1, -1):
            if self.stack[k]["tag"] == tag:
                del self.stack[k:]
                return

    def handle_data(self, text):
        if not text.strip() or any(n["tag"] in {"script", "style"} for n in self.stack):
            return
        if any(n["tag"] == "title" for n in self.stack):
            for n in self.stack:
                if n["tag"] == "svg":
                    n["title"] = True
        for n in self.stack:
            n["words"] = True

    def inspect(self):
        ids = {n["attrs"]["id"] for n in self.nodes if n["attrs"].get("id")}
        targets = ids | {n["attrs"].get("name") for n in self.nodes if n["tag"] == "a"}
        labels = {n["attrs"].get("for") for n in self.nodes
                  if n["tag"] == "label" and n["words"] and n["attrs"].get("for")}
        seen = set()
        previous = 0
        if self.objects["html"]:
            if not any(n["tag"] == "html" and n["attrs"].get("lang") for n in self.nodes):
                self.issues.add((1, "Declare the document language"))
            if not any(n["tag"] == "title" and n["words"] and not n["embedded"]
                       for n in self.nodes):
                self.issues.add((1, "Check the document title"))
            if not self.objects["h1"]:
                self.issues.add((1, "Check for a main heading"))
        for n in self.nodes:
            tag, a = n["tag"], n["attrs"]
            ident = a.get("id")
            if ident:
                if ident in seen:
                    self.flag(n, "Repeated ID can misdirect labels or links")
                seen.add(ident)
            for key in ("aria-controls", "aria-labelledby", "aria-describedby"):
                if any(i not in ids for i in (a.get(key) or "").split()):
                    self.flag(n, f"Check missing {key} target")
            if re.fullmatch("h[1-6]", tag):
                level = int(tag[1])
                if previous and level > previous + 1:
                    self.flag(n, "Check skipped heading level")
                if not n["words"] and not n["label"]:
                    self.flag(n, "Empty heading")
                previous = level
            if tag == "a":
                href = a.get("href") or ""
                if href.startswith("#") and len(href) > 1 and unquote(href[1:]) not in targets:
                    self.flag(n, "Unresolved local anchor")
            if tag == "table" and not n["headers"] and a.get("role") not in {"presentation","none"}:
                self.flag(n, "Table has no header cells")
            if tag == "img" and "alt" not in a:
                self.flag(n, "Image lacks alt attribute")
            named = bool((a.get("aria-label") or "").strip() or a.get("aria-labelledby"))
            if tag in ("svg","canvas") and not n["embedded"] and not named and not n["title"]:
                if a.get("aria-hidden") != "true" and a.get("role") not in ("none","presentation"):
                    self.flag(n, "Check graphic name and equivalent text or table")
            if tag in ("audio","video") and "autoplay" in a:
                self.flag(n, "Review autoplay, pause controls and static alternative")
            if tag in ("animate","animateTransform","animatetransform","animatemotion"):
                self.flag(n, "Check motion controls and reduced-motion behavior")
            if tag not in CONTROLS and ("onclick" in a or a.get("role") in ROLES):
                self.flag(n, "Test keyboard operation of custom control")
            if tag not in CONTROLS or named or ident in labels:
                continue
            if tag == "a" and "href" not in a:
                continue
            if tag in ("button","a") and (n["words"] or n["label"]):
                continue
            if any(p["words"] for p in n["parents"]):
                continue
            if tag == "input" and (a.get("type") in ("hidden","reset","submit") or
                                   (a.get("type") == "button" and a.get("value")) or a.get("alt")):
                continue
            self.flag(n, f"Check accessible name of {tag}")
        return sorted(self.issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", nargs="+", type=Path)
    bad = False
    for i, path in enumerate(parser.parse_args().pages, 1):
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            print(f"Page {i} needs manual inspection")
            bad = True
            continue
        try:
            page = Page()
            page.feed(path.read_text(encoding="utf-8-sig"))
            page.close()
            results = page.inspect()
        except (OSError, UnicodeError, ValueError, AssertionError):
            print(f"Page {i} could not be inspected")
            bad = True
            continue
        for line, message in results:
            print(f"Page {i}, line {line} · {message}")
        bad |= bool(results)
        print(f"Page {i} · {len(results)} items for human review")
    print("Static markup only. Manually check data, reading order, rendering, motion and interaction.")
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
