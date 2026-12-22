"""Resolve names without erasing chemically significant punctuation."""
import re

# Only compact separated trade-name suffixes, never strip chemical locants or signs.
TRADE = re.compile(r'([a-zа-яё]{2,})[\s‐‑–-]*(\d+)', re.I)


def variants(name):
    key = name.strip().casefold()
    if key in ('твин', 'полисорбат', 'polysorbate'):
        return [key, 'tween']
    if key in ('sds', 'додецилсульфат натрия', 'sodium dodecyl sulfate'):
        return [key, '151-21-3']
    match = TRADE.fullmatch(key)
    if not match:
        return [key]
    prefix, number = match.groups()
    prefixes = ('tween', 'твин', 'polysorbate', 'полисорбат') if prefix in (
        'tween', 'твин', 'polysorbate', 'полисорбат') else (prefix,)
    return sorted({key} | {p + sep + number for p in prefixes for sep in ('', ' ', '-', '‑', '–', '‐')})


DIRECTORY = '''
MATCH (s:Sample)
OPTIONAL MATCH (s)-[:HAS_COMPONENT]->(c:Compound)
WITH s, c, [s.name, c.name, c.iupac_name, c.pubchem_title, c.cas] +
    split(coalesce(c.synonyms,''),' | ') + split(coalesce(c.cas_all,''),' | ') AS names
WITH s, [n IN names WHERE n IS NOT NULL AND toLower(trim(n)) IN $variants | n] AS aliases
WHERE size(aliases)>0 OR any(n IN [s.name,c.name,c.iupac_name,c.pubchem_title]
    WHERE toLower(n) CONTAINS $q OR ($family AND toLower(n) CONTAINS "tween"))
WITH s, collect(head(aliases)) AS hits
RETURN s.uid AS uid, s.name AS name, s.kind AS kind, head(hits) AS hit
ORDER BY s.name, s.uid
'''


def resolve(db, q):
    if not q:
        return []
    matches = db.read(DIRECTORY, {'variants': variants(q), 'q': q.lower(), 'family': q.casefold() in ('твин', 'полисорбат', 'polysorbate')})
    return [s for s in matches if s['hit']] or matches
