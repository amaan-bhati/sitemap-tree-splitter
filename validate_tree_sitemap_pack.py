"""Validate tree sitemap pack best-practice constraints."""

from __future__ import annotations

import argparse
import pathlib
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import List, Set


def canonicalize(url: str) -> str:
    p = urllib.parse.urlsplit(url.strip())
    scheme = p.scheme.lower()
    host = p.netloc.lower().replace("www.", "")
    path = re.sub(r"//+", "/", p.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, host, path, "", ""))


def read_urlset_locs(path: pathlib.Path) -> List[str]:
    if not path.exists():
        return []
    root = ET.parse(path).getroot()
    return [n.text.strip() for n in root.findall(".//{*}url/{*}loc") if n.text]


def read_index_locs(path: pathlib.Path) -> List[str]:
    if not path.exists():
        return []
    root = ET.parse(path).getroot()
    return [n.text.strip() for n in root.findall(".//{*}sitemap/{*}loc") if n.text]


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate tree sitemap files")
    parser.add_argument("--public-dir", default="public")
    parser.add_argument("--canonical-host", default="keploy.io")
    args = parser.parse_args()

    public_dir = pathlib.Path(args.public_dir)
    host = args.canonical_host.lower().replace("www.", "")

    index = public_dir / "sitemap.xml"
    children = [
        public_dir / "sitemaps" / "sitemap-static.xml",
        public_dir / "sitemaps" / "sitemap-docs.xml",
        public_dir / "sitemaps" / "sitemap-blog.xml",
    ]
    legacy = public_dir / "sitemaps" / "sitemap-legacy.xml"
    if legacy.exists():
        children.append(legacy)

    errors: List[str] = []

    if not index.exists():
        errors.append("Missing sitemap index: public/sitemap.xml")
    else:
        index_locs = set(read_index_locs(index))
        expected = {f"https://{host}/sitemaps/{p.name}" for p in children}
        if index_locs != expected:
            errors.append("Index loc entries do not match expected child sitemap URLs")

    seen: Set[str] = set()
    overlap: Set[str] = set()

    for c in children:
        if not c.exists():
            errors.append(f"Missing child sitemap: {c}")
            continue

        for loc in read_urlset_locs(c):
            canon = canonicalize(loc)
            parts = urllib.parse.urlsplit(canon)
            if parts.scheme != "https":
                errors.append(f"Non-https URL: {loc}")
            if parts.netloc != host:
                errors.append(f"Non-canonical host URL: {loc}")
            if loc != canon:
                errors.append(f"Non-canonical form URL: {loc} (expected {canon})")

            if canon in seen:
                overlap.add(canon)
            seen.add(canon)

    if overlap:
        errors.append(f"URLs duplicated across child sitemaps: {len(overlap)}")

    robots = public_dir / "robots.txt"
    if robots.exists():
        txt = robots.read_text(encoding="utf-8", errors="ignore")
        if f"Sitemap: https://{host}/sitemap.xml" not in txt:
            errors.append(f"robots.txt should contain: Sitemap: https://{host}/sitemap.xml")

    if errors:
        print("Validation failed:")
        for e in errors:
            print(f"- {e}")
        return 1

    print("Validation passed")
    print(f"Total unique canonical URLs across child sitemaps: {len(seen)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
