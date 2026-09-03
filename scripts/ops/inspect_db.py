#!/usr/bin/env python3
"""Inspect the arxiv.db contents: tables, counts, year distribution."""
import sqlite3
import sys
from pathlib import Path

db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent.parent / "backend" / "db" / "arxiv.db"

con = sqlite3.connect(str(db_path))
cur = con.cursor()

cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
print("TABLES:", [r[0] for r in cur.fetchall()])

for table in ["papers", "crawl_log"]:
    try:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        print(f"COUNT {table}:", cur.fetchone()[0])
    except Exception as e:
        print(f"COUNT {table}: ERROR {e}")

try:
    cur.execute("SELECT year, COUNT(*) FROM papers GROUP BY year ORDER BY year")
    print("BY YEAR:", cur.fetchall())
except Exception as e:
    print("BY YEAR ERROR:", e)

try:
    cur.execute("SELECT primary_cat, COUNT(*) FROM papers GROUP BY primary_cat ORDER BY COUNT(*) DESC")
    print("BY PRIMARY_CAT:", cur.fetchall())
except Exception as e:
    print("BY PRIMARY_CAT ERROR:", e)

con.close()
