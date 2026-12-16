from __future__ import annotations

from urllib.parse import quote

from app.db import get_conn


def build_dictionary_links(word: str, lemma: str = "", language_code: str = "ru") -> list[dict[str, str]]:
    query_word = (lemma or word).strip()
    encoded = quote(query_word)
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, name, url_template, kind, enabled, language_code
            FROM dictionary_sources
            WHERE enabled = 1 AND language_code = ?
            ORDER BY sort_order ASC, id ASC
            """,
            (language_code,),
        ).fetchall()
    links: list[dict[str, str]] = []
    for r in rows:
        if not r["url_template"].lower().startswith(("http://", "https://")):
            continue
        links.append(
            {
                "id": str(r["id"]),
                "name": r["name"],
                "kind": r["kind"],
                "language_code": r["language_code"],
                "url": r["url_template"].replace("{word}", encoded),
            }
        )
    return links
