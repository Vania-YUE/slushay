"""Compile OpenRussian data (CC BY-SA 4.0) into a local derivative index."""

import argparse
import csv
import hashlib
import re
import sqlite3
from pathlib import Path
from urllib.request import urlopen

DATA = Path(__file__).resolve().parents[2] / "data"
BASE = "https://raw.githubusercontent.com/Badestrand/russian-dictionary/master/"


def forms(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        slots = [
            "accented",
            *rows.fieldnames[{"verbs": 6, "nouns": 10}.get(path.stem, 4) :],
        ]
        for row in rows:
            for slot in slots:
                value = row[slot] or (row["bare"] if slot == "accented" else "")
                for part in re.split("[,;]", value):
                    form = (
                        part.strip(" ()")
                        .lower()
                        .replace("'", "\u0301")
                        .replace("ё́", "ё")
                    )
                    if not form or form == "-":
                        continue
                    raw = form.replace("\u0301", "")
                    yield (
                        raw.replace("ё", "е"),
                        raw,
                        form,
                        row["bare"].lower(),
                        path.stem,
                        slot,
                        f"{path.name}:{rows.line_num}",
                    )


def build(refresh=False):
    folder = DATA / "lexicon_raw"
    folder.mkdir(parents=True, exist_ok=True)
    target = DATA / "ru_stress_lexicon.db"
    tmp = target.with_suffix(".building")
    db = sqlite3.connect(tmp)
    try:
        db.executescript("""
            DROP TABLE IF EXISTS lexicon_meta;
            DROP TABLE IF EXISTS lexicon_forms;
            CREATE TABLE lexicon_meta(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE lexicon_forms(normalized TEXT,surface_lower TEXT,stressed TEXT,
                                       lemma TEXT,pos TEXT,slot TEXT,ref TEXT);
        """)
        meta = {"source": BASE, "license": "OpenRussian CC BY-SA 4.0"}
        for name in ("nouns", "verbs", "adjectives", "others"):
            path = folder / (name + ".csv")
            if refresh or not path.exists():
                with urlopen(BASE + path.name, timeout=90) as response:
                    data = response.read()
                if not data.startswith(b"bare\taccented"):
                    raise ValueError(path)
                path.write_bytes(data)
            meta[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            db.executemany(
                "INSERT INTO lexicon_forms VALUES(?,?,?,?,?,?,?)", forms(path)
            )
        # The historical export conflates satin and atlas. Current headword #27321.
        db.execute(
            "INSERT INTO lexicon_forms VALUES(?,?,?,?,?,?,?)",
            (
                "атлас",
                "атлас",
                "атла́с",
                "атлас",
                "nouns",
                "accented",
                "https://en.openrussian.org/ru/атлас#27321",
            ),
        )
        db.executemany("INSERT INTO lexicon_meta VALUES(?,?)", meta.items())
        db.executescript("""
            CREATE INDEX idx_norm ON lexicon_forms(normalized);
            CREATE INDEX idx_surface ON lexicon_forms(surface_lower);
        """)
        print(
            db.execute(
                "SELECT count(*), count(distinct normalized) FROM lexicon_forms"
            ).fetchone()
        )
    finally:
        db.close()
    tmp.replace(target)
    print(target.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    build(parser.parse_args().refresh)
