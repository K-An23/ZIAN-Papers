#!/usr/bin/env python3
"""Probe the arXiv export API; print OK / HTTP <code> / ERR <type>."""
import sys
import urllib.error
import urllib.request
import ssl

ctx = ssl.create_default_context()
url = (
    "https://export.arxiv.org/api/query"
    "?search_query=cat:cs.NE+AND+submittedDate:[202501010000+TO+202501072359]"
    "&start=0&max_results=2"
)
req = urllib.request.Request(
    url, headers={"User-Agent": "ZIAN-Papers-Crawler/2.0 (Academic Research)"}
)
try:
    with urllib.request.urlopen(req, context=ctx, timeout=60) as r:
        r.read()
    print("OK")
except urllib.error.HTTPError as e:
    print(f"HTTP {e.code}")
except Exception as e:
    print(f"ERR {type(e).__name__}")
sys.exit(0)
