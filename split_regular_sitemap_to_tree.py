"""Split a regular urlset sitemap into tree-based sitemap files.

Input:
- A regular sitemap urlset (not sitemapindex)

Outputs:
- public/sitemap.xml (sitemap index)
- public/sitemaps/sitemap-static.xml
- public/sitemaps/sitemap-docs.xml
- public/sitemaps/sitemap-blog.xml
- public/sitemaps/sitemap-legacy.xml (only if non-empty)
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import pathlib
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
SCHEMA_LOC = "http://www.sitemaps.org/schemas/sitemap/0.9 http://www.sitemaps.org/schemas/sitemap/0.9/sitemap.xsd"
PRIORITY_DEFAULT = "0.51"

HUB_PAGES = {"/", "/docs", "/blog"}
HIGH_INTENT_SITE_PAGES = {
    "/api-testing", "/integration-testing", "/unit-test-generator", "/pricing", "/code-coverage",
    "/contract-testing", "/test-case-generator", "/test-data-generator", "/devscribe",
}
HIGH_INTENT_DOC_EXACT = {
    "/docs/security", "/docs/quickstart/code-coverage",
    "/docs/concepts/reference/glossary/code-coverage",
    "/docs/concepts/reference/glossary/integration-testing",
    "/docs/keploy-explained/api-testing-faq", "/docs/keploy-explained/integration-testing-faq",
}
LEGACY_PATTERNS = [re.compile(r"^/docs/(1\.0\.0|2\.0\.0)(/|$)")]


@dataclass
class Entry:
    loc: str
    lastmod: str
    priority: str


def parse_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    if "T" in value:
        value = value.split("T", 1)[0]

    try:
        dt.datetime.strptime(value, "%Y-%m-%d")
        return value
    except ValueError:
        pass

    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed is not None:
            return parsed.date().isoformat()
    except (TypeError, ValueError):
        pass

    return None


def canonicalize_url(raw_url: str, canonical_host: str) -> Optional[str]:
    raw_url = raw_url.strip()
    if not raw_url:
        return None

    parts = urllib.parse.urlsplit(raw_url)
    if parts.scheme not in {"http", "https"}:
        return None

    host = parts.netloc.lower().replace("www.", "")
    if host != canonical_host:
        return None

    path = re.sub(r"//+", "/", parts.path or "/")
    if not path.startswith("/"):
        path = "/" + path
    if path != "/":
        path = path.rstrip("/")

    return urllib.parse.urlunsplit(("https", canonical_host, path, "", ""))


def infer_priority(url: str, existing_priority: Optional[str]) -> str:
    if existing_priority in {"1.00", "0.80", "0.64", "0.51", "0.41"}:
        return existing_priority

    path = urllib.parse.urlsplit(url).path or "/"
    if path in HUB_PAGES:
        return "1.00"
    if path in HIGH_INTENT_SITE_PAGES:
        return "0.80"
    if path.startswith("/docs/running-keploy"):
        return "0.80"
    if path.startswith("/docs/ci-cd"):
        return "0.80"
    if path.startswith("/docs/dependencies"):
        return "0.80"
    if path.startswith("/docs/keploy-cloud"):
        return "0.80"
    if path in HIGH_INTENT_DOC_EXACT:
        return "0.80"
    if path.startswith("/docs/quickstart/"):
        return "0.64"
    if path.startswith("/docs/server/sdk-installation/"):
        return "0.64"
    if path.startswith("/blog/") and path != "/blog":
        return "0.64"
    return PRIORITY_DEFAULT


def classify_bucket(path: str) -> str:
    for pattern in LEGACY_PATTERNS:
        if pattern.match(path):
            return "legacy"
    if path.startswith("/docs"):
        return "docs"
    if path.startswith("/blog"):
        return "blog"
    return "static"


def read_urlset_entries(source: pathlib.Path, canonical_host: str) -> Dict[str, Entry]:
    root = ET.parse(source).getroot()
    if not root.tag.lower().endswith("urlset"):
        raise RuntimeError("Source must be a regular urlset sitemap, not sitemapindex")

    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    dedup: Dict[str, Entry] = {}

    for u in root.findall(".//{*}url"):
        loc_elem = u.find("{*}loc")
        if loc_elem is None or not loc_elem.text:
            continue
        canon = canonicalize_url(loc_elem.text, canonical_host)
        if not canon:
            continue

        lm_elem = u.find("{*}lastmod")
        pr_elem = u.find("{*}priority")
        lastmod = parse_date(lm_elem.text if lm_elem is not None else None) or today
        priority = infer_priority(canon, pr_elem.text.strip() if (pr_elem is not None and pr_elem.text) else None)

        if canon not in dedup:
            dedup[canon] = Entry(loc=canon, lastmod=lastmod, priority=priority)
        elif lastmod > dedup[canon].lastmod:
            dedup[canon].lastmod = lastmod

    return dedup


def build_urlset(entries: Sequence[Entry]) -> ET.ElementTree:
    urlset = ET.Element("urlset", {"xmlns": SITEMAP_NS, "xmlns:xsi": XSI_NS, "xsi:schemaLocation": SCHEMA_LOC})
    for e in entries:
        node = ET.SubElement(urlset, "url")
        ET.SubElement(node, "loc").text = e.loc
        ET.SubElement(node, "lastmod").text = e.lastmod
        ET.SubElement(node, "priority").text = e.priority
    tree = ET.ElementTree(urlset)
    ET.indent(tree, space="  ")
    return tree


def build_index(rows: Sequence[Tuple[str, str]]) -> ET.ElementTree:
    idx = ET.Element("sitemapindex", {"xmlns": SITEMAP_NS, "xmlns:xsi": XSI_NS, "xsi:schemaLocation": SCHEMA_LOC})
    for loc, lm in rows:
        sm = ET.SubElement(idx, "sitemap")
        ET.SubElement(sm, "loc").text = loc
        ET.SubElement(sm, "lastmod").text = lm
    tree = ET.ElementTree(idx)
    ET.indent(tree, space="  ")
    return tree


def write_xml(tree: ET.ElementTree, path: pathlib.Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Split regular sitemap into tree-based sitemap files")
    parser.add_argument("--source", required=True, help="Path to regular urlset sitemap XML")
    parser.add_argument("--public-dir", default="public", help="Public output root")
    parser.add_argument("--canonical-host", default="keploy.io", help="Canonical host")
    args = parser.parse_args()

    source = pathlib.Path(args.source)
    if not source.exists():
        raise SystemExit(f"Source file not found: {source}")

    public_dir = pathlib.Path(args.public_dir)
    canonical_host = args.canonical_host.lower().replace("www.", "")

    entries = read_urlset_entries(source, canonical_host=canonical_host)

    buckets: Dict[str, List[Entry]] = {"static": [], "docs": [], "blog": [], "legacy": []}
    for e in entries.values():
        bucket = classify_bucket(urllib.parse.urlsplit(e.loc).path or "/")
        buckets[bucket].append(e)

    for b in buckets:
        buckets[b].sort(key=lambda x: x.loc)

    child = [
        ("static", public_dir / "sitemaps" / "sitemap-static.xml", f"https://{canonical_host}/sitemaps/sitemap-static.xml"),
        ("docs", public_dir / "sitemaps" / "sitemap-docs.xml", f"https://{canonical_host}/sitemaps/sitemap-docs.xml"),
        ("blog", public_dir / "sitemaps" / "sitemap-blog.xml", f"https://{canonical_host}/sitemaps/sitemap-blog.xml"),
        ("legacy", public_dir / "sitemaps" / "sitemap-legacy.xml", f"https://{canonical_host}/sitemaps/sitemap-legacy.xml"),
    ]

    index_rows: List[Tuple[str, str]] = []
    for name, path, url in child:
        rows = buckets[name]
        if name == "legacy" and not rows:
            if path.exists():
                path.unlink()
            continue
        if not rows:
            continue

        write_xml(build_urlset(rows), path)
        index_rows.append((url, max(r.lastmod for r in rows)))

    write_xml(build_index(index_rows), public_dir / "sitemap.xml")

    print(f"Total canonical URLs: {len(entries)}")
    for b in ["static", "docs", "blog", "legacy"]:
        print(f"{b}: {len(buckets[b])}")
    print("Generated sitemap index at public/sitemap.xml")
    print("Generated child sitemaps at public/sitemaps/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
