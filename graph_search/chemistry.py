"""Read-only, cached RDKit analysis. Never infer a concrete molecule from a formula."""

import re
from functools import lru_cache

from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator, rdMolDescriptors

GEN = rdFingerprintGenerator.GetMorganGenerator(
    radius=2, fpSize=2048, includeChirality=True
)
PATTERNS = {
    name: Chem.MolFromSmarts(smarts)
    for name, smarts in {
        "Бензольное кольцо": "c1ccccc1",
        "Сульфонат": "[#6]S(=O)(=O)[O-]",
        "Сульфат": "[#6]OS(=O)(=O)[O-]",
        "Карбоксилат": "C(=O)[O-]",
        "Гидроксильная группа": "[OX2H]",
        "Эфирная связь": "[CX4]O[CX4]",
        "Четвертичный аммоний": "[N+X4H0]",
        "Амид": "C(=O)N",
        "Сложный эфир": "C(=O)O[#6]",
        "Алкен": "[C]=[C]",
    }.items()
}


@lru_cache(maxsize=4096)
def analyse(smiles):
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if (
        not mol
        or not mol.GetNumAtoms()
        or any(not a.GetAtomicNum() for a in mol.GetAtoms())
    ):
        return None, None
    carbon = [a for a in mol.GetAtoms() if a.GetAtomicNum() == 6]
    # The induced graph is a forest. Exclude ring and carbonyl carbons.
    nodes = {
        a.GetIdx(): a
        for a in carbon
        if not a.IsInRing()
        and not any(
            b.GetBondTypeAsDouble() > 1 and b.GetOtherAtom(a).GetAtomicNum() != 6
            for b in a.GetBonds()
        )
    }
    edges = {
        i: [n.GetIdx() for n in a.GetNeighbors() if n.GetIdx() in nodes]
        for i, a in nodes.items()
    }

    def far(start):
        seen = {}
        stack = [(start, 1)]
        while stack:
            i, n = stack.pop()
            seen[i] = n
            stack.extend((j, n + 1) for j in edges[i] if j not in seen)
        return seen

    remaining = set(edges)
    chains = []
    while remaining:
        dist = far(next(iter(remaining)))
        remaining.difference_update(dist)
        chains.append(max(far(max(dist, key=dist.get)).values()))
    rings = rdMolDescriptors.CalcNumAromaticRings(mol)
    labels = [name for name, pat in PATTERNS.items() if mol.HasSubstructMatch(pat)]
    return dict(
        aromatic=bool(rings),
        rings=rings,
        benzene="Бензольное кольцо" in labels,
        aromatic_atoms=sum(a.GetIsAromatic() for a in mol.GetAtoms()),
        carbons=len(carbon),
        branched=any(len(adj) > 2 for adj in edges.values()),
        chain=max(chains, default=0),
        fragments=sorted(chains, reverse=True),
        groups=labels,
        double_bonds=sum(
            b.GetBondType() == Chem.BondType.DOUBLE for b in mol.GetBonds()
        ),
        hydrophobe="Ароматический фрагмент и цепь"
        if rings and chains
        else "Ароматический фрагмент"
        if rings
        else "Ациклический фрагмент"
        if chains
        else "Не определён",
    ), GEN.GetFingerprint(mol)


def product(raw):
    return (
        raw.get("product_smiles")
        or raw.get("product_smiles_raw")
        or (raw.get("reaction_smiles") or "").partition(">>")[2]
    )


def sample_smiles(s):
    return s["components"][0]["smiles"] if len(s["components"]) == 1 else None


def similarity(samples, uid):
    _, fp = analyse(sample_smiles(samples[uid]))
    if fp is None:
        return {}
    ids = []
    fps = []
    for key, s in samples.items():
        if key == uid:
            continue
        other = analyse(sample_smiles(s))[1]
        if other is not None:
            ids.append(key)
            fps.append(other)
    scores = DataStructs.BulkTanimotoSimilarity(fp, fps)
    return dict(sorted(zip(ids, scores), key=lambda x: (-x[1], x[0])))


def evidence(study, uid):
    s = study.samples.get(uid)
    entries = [
        e for e in study.catalog.values() if e["id"] == uid or uid in e["samples"]
    ]
    sources = []

    def add(source, status, smiles, **fields):
        features = analyse(smiles)[0]
        sources.append(
            dict(
                source=source,
                status=status if features else "Структура не определена",
                features=features,
                smiles=smiles,
                **fields,
            )
        )

    if s:
        for c in s["components"]:
            add(c["name"] or c["id"], "SMILES соединения", c["smiles"])
    for e in entries:
        add(
            e["name"],
            "Референс каталога",
            e["smiles"],
            hydrophobe=e["hydrophobe"],
            head=e["head"],
            formula=e["formula"],
        )
    for rid in (s or study.catalog.get(uid, {})).get("routes", []):
        r = study.routes[rid]["raw"]
        add(
            r.get("source_identifier") or rid,
            "Продукт · точная связь"
            if r.get("compound_match_status") == "exact_inchi_key"
            else "Представительный продукт",
            product(r),
        )
    known = [v["features"] for v in sources if v["features"]]
    conflicts = [
        label
        for k, label in [
            ("chain", "длина цепи"),
            ("branched", "разветвление"),
            ("rings", "ароматические кольца"),
            ("carbons", "число атомов C"),
        ]
        if len({v[k] for v in known}) > 1
    ]
    component = s["components"][0]["id"] if s and sample_smiles(s) else None
    return dict(sources=sources, conflicts=conflicts, component=component)


CHAIN = r"(?<!\w)[cс](\d{1,3})(?:\s*(?:[-–—]|до)\s*[cс]?\s*(\d{1,3}))?(?!\w)"
STRUCT = (
    r"ароматич|бензольн|фенильн|разветв|линейн\w* (?:цеп|радикал)|углеводородн|алкильн|похож|аналог|алифатич|структур\w* (?:из|в) синтез|"
    + CHAIN
)


def criteria(q):
    q = q.lower()
    f = {}
    if re.search("ароматич|алифатич", q):
        f["aromatic"] = not bool(
            re.search(r"без ароматич|неароматич|алифатич|не содержащ\w* ароматич", q)
        )
    if "алифатич" in q and re.search(r"\bароматич", q):
        f.pop("aromatic", None)
        f["compare_aromatic"] = True
    if re.search("бензольн|фенильн", q):
        f["benzene"] = not bool(re.search("без (?:бензольн|фенильн)", q))
    if re.search("разветв|линейн", q):
        f["branched"] = not bool(re.search("без разветв|неразветв|линейн", q))
    if m := re.search(CHAIN, q):
        a, b = int(m[1]), int(m[2] or m[1])
        if not 0 < a <= b:
            raise ValueError("Проверьте диапазон длины цепи.")
        f["chain"] = [a, b]
    if re.search("похож|аналог", q):
        f["similar"] = True
    if (
        "каталог" in q
        or "диапазон длины" in q
        or "структур" in q
        and "отсутств" in q
        and "синтез" in q
    ):
        f["catalog"] = True
    if "синтез" in q and "структур" in q and ("отсутств" in q or "нет в" in q):
        f.update(catalog=True, product_only=True)
    return f


def matches(features, filters):
    if not features:
        return False
    if any(
        k in filters and filters[k] != features[k]
        for k in ("aromatic", "branched", "benzene")
    ):
        return False
    if filters.get("branched") is False and features["chain"] < 2:
        return False
    lo, hi = filters.get("chain", (0, float("inf")))
    return lo <= features["chain"] <= hi


def select(study, f, allowed):
    result = {}
    if f.get("catalog") and f.get("similar"):
        raise ValueError(
            "Для поиска аналогов укажите одно соединение вне каталожного диапазона."
        )
    if f.get("catalog"):
        for e in study.catalog.values():
            if allowed is not None and e["id"] not in allowed:
                continue
            label = e.get("hydrophobe") or ""
            span = re.search(CHAIN, label, re.I)
            remaining = dict(f)
            if span and "chain" in f:
                lo, hi = remaining.pop("chain")
                if not lo <= int(span[1]) <= int(span[2] or span[1]) <= hi:
                    continue
            choices = [("Референс каталога", e["smiles"])] + [
                ("Продукт маршрута " + rid, product(study.routes[rid]["raw"]))
                for rid in e["routes"]
            ]
            if f.get("product_only"):
                if e.get("samples"):
                    continue
                choices = choices[1:]
            for origin, smiles in choices:
                features = analyse(smiles)[0]
                if matches(features, remaining) or (
                    span
                    and not features
                    and set(remaining) == {"catalog"}
                    and "chain" in f
                ):
                    result[e["id"]] = dict(
                        features=features, origin=origin, description=label
                    )
                    break
        return result
    sim = {}
    if f.get("similar"):
        valid = [
            uid
            for uid in (allowed or [])
            if uid in study.samples and sample_smiles(study.samples[uid])
        ]
        if len(valid) != 1:
            raise ValueError(
                "Укажите один образец с однозначной структурой. Можно использовать CAS или название в кавычках."
            )
        sim = similarity(study.samples, valid[0])
        allowed = set(sim)
    for uid, s in study.samples.items():
        if allowed is not None and uid not in allowed:
            continue
        features = analyse(sample_smiles(s))[0]
        if matches(features, f):
            result[uid] = dict(
                features=features, similarity=sim.get(uid), origin="SMILES соединения"
            )
    return result
