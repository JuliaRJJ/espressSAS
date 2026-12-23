"""Russian engineering questions. Numeric constraints never come from generated Cypher."""

import re
from graph_search import chemistry

from .criteria import criteria

IFT = "oil_water_ift"
COMPAT = "water_compatibility_state"
POUR = "Pour_point_c"
N = r"[-+]?\d+(?:[.,]\d+)?(?:e[-+]?\d+)?"
OP = r"не более|не менее|не выше|не ниже|не превышает|не превышающей|менее|более|ниже|выше|меньше|больше|до|от|<=|>=|≤|≥|<|>|="
RANGE = rf"(?:(?P<op>{OP})\s*)?(?P<a>{N})(?:\s*(?:до|[-–—])\s*(?P<b>{N}))?\s*"
UNITS = {
    "salt": r"м?г\s*/\s*л|m?g\s*/\s*l",
    "temp": r"°\s*[сc]?|градус[а-я]*",
    "ift": r"[мm][нn]\s*/\s*[мm]",
    "conc": r"(?:мас[с.]*(?:\s*)|wt\s*)?%",
    "cmc": r"моль/л|mol/l|[мm]\b",
}
CLASSES = {
    "анионн": "anionic",
    "катионн": "cationic",
    "неион": "non-ionic",
    "амфотер": "zwitterionic",
    "цвиттер": "zwitterionic",
    "gemini": "gemini",
}
FOLLOW = r"из них|из найден|из этих|для них|для него|для нее|для неё|у них|у него|только |а при |а для |подробнее|перв(?:ый|ого|ую)|втор(?:ой|ого|ую)|трет(?:ий|ьего|ью)|сравни их|эти пав"
ADVANCED = r"синтез|маршрут|получени[яе]|как получить|синтезировать|минерализ|сол[её]ност|совместим|стабильн|застыван|мфн|\bift\b|межфазн|ранж|рейтинг|подбер|подобра|сравн|концентрац(?!и[яи] мицелл)|применени|прогноз|интерпол|экстрапол|экспериментальн|структуры пав|\bph\b|расч[её]тн"


def advanced(q):
    if re.search(chemistry.STRUCT, q, re.I):
        return True
    if re.search("измерен.+межфазн", q, re.IGNORECASE) and not re.search(
        ADVANCED.replace("|межфазн", ""), q, re.IGNORECASE
    ):
        return False
    return bool(
        re.search(ADVANCED, q, re.IGNORECASE)
        or re.search(
            r"\d\s*(?:м?г/л|m?g/l|%)|тепловая карта|происхожд|\b(?:ккм|cmc)\b.+\bмфн\b",
            q,
            re.IGNORECASE,
        )
    )


def bounds(m, scale=1):
    a = float(m["a"].replace(",", ".")) * scale
    b = float(m["b"].replace(",", ".")) * scale if m["b"] else None
    if abs(a) > 1e10 or (b is not None and (a > b or abs(b) > 1e10)):
        raise ValueError("Проверьте порядок и величину границ.")
    op = m["op"]
    if b is not None:
        return {"ge": a, "le": b}
    if op in ("от", "не ниже", "не менее", ">=", "≥"):
        return {"ge": a}
    if op in ("до", "не превышает", "не превышающей", "не выше", "не более", "<=", "≤"):
        return {"le": a}
    if op in ("выше", "более", "больше", ">"):
        return {"gt": a}
    if op in ("ниже", "менее", "меньше", "<"):
        return {"lt": a}
    return {"ge": a, "le": a}


def accepts(x, limits):
    if not limits:
        return True
    if x is None:
        return False
    return all(
        {"ge": x >= v, "le": x <= v, "gt": x > v, "lt": x < v}[op]
        for op, v in limits.items()
    )


def parse(question, previous=None):
    q = question.lower().replace("−", "-")
    q = re.sub(r"\b(до|от|ниже|выше|менее|более)\s+значени[яй]\s+", r"\1 ", q)
    q = re.sub(r"(?<=\d)\s+и\s+не выше\s+(?=\d)", " до ", q)
    follow = previous is not None and re.search(FOLLOW, q)
    p = dict(previous) if follow else {}
    if follow:
        p.pop("index", None)
        p["restrict"] = "из них" in q or not re.search(r"а при|а для", q)
        for i, word in enumerate(("перв", "втор", "трет")):
            if re.search(r"\b" + word, q):
                p["index"] = i
    keys = []
    for pattern, key in [
        (r"мфн|\bift\b|межфазн", IFT),
        (r"ккм|\bcmc\b|мицеллообразован", "cmc"),
        ("совместим|стабильн", COMPAT),
        ("застыван", POUR),
        ("помутнен", "Cloud_point_c"),
        ("крафта", "Krafft_temp_c"),
        ("поверхностн.+натяж", "air_water_tension_at_cmc"),
    ]:
        if re.search(pattern, q):
            keys.append(key)
    if IFT in keys and re.search("динамическ|по ху", q):
        keys[keys.index(IFT)] = (
            "IFT_dynamic_mN_m" if "динамическ" in q else "IFT_huh_mN_m"
        )
    if re.search(r"\bhlb\b", q):
        keys.append("HLB")
    synth = bool(re.search("синтез|маршрут|получени[ея]|как получить", q))
    origin = bool(
        re.search("происхожд|эксперимент|прогнозн|прогноза|расч[её]тн|два перечня", q)
    )
    mode = next(
        (
            mode
            for pattern, mode in [
                ("прогнозир|спрогноз|экстраполиру|интерполиру|^прогноз ", "prediction"),
                (
                    "эффективн.+концентрац|концентрац.+эффективн|зависимост",
                    "efficiency",
                ),
                ("применени|теплов", "map"),
                ("сравн", "compare"),
                ("структур", "structures"),
            ]
            if re.search(pattern, q)
        ),
        None,
    )
    if origin and not mode:
        mode = "origin"
    if keys:
        if follow:
            for old in p.get("codes", []):
                if old not in keys:
                    p.pop(old, None)
        p["codes"] = keys
    if not p.get("codes") and not synth and not (follow and p.get("routes")):
        p["codes"] = [IFT]
    if synth:
        p["routes"] = True
        p["required"] = not bool(
            re.search(r"и (?:покажи|выведи|укажи)|при наличии|если есть", q)
        )
    p["mode"] = mode or ("routes" if not p.get("codes") else "ranking")
    if p["mode"] == "origin":
        p["experimental"] = "только эксперимент" in q
        p["calculated"] = bool(re.search("только расч[её]т", q))
    p["metric"] = "median" if "медиан" in q else criteria.ranking_metric
    p["descending"] = "убыван" in q
    if "структур" in q:
        p["structures"] = True
    for word, value in CLASSES.items():
        if re.search(r"\b" + word, q):
            p["class"] = value
    if m := re.search(
        r"\b(\d{1,3})\s+(?:различных )?(?:пав\b|образц|веществ|результат)", q
    ):
        p["limit"] = max(1, int(m[1]))
    if p["mode"] == "ranking" and (
        m := re.search(r"\b(\d{1,3}|три|пять|десять)\s+измерен", q)
    ):
        p["measurement_limit"] = int(
            {"три": "3", "пять": "5", "десять": "10"}.get(m[1], m[1])
        )
    if m := re.search(r"\bph\s*" + RANGE, q):
        p["ph"] = bounds(m)
    local_bounds = {}
    for k, unit in UNITS.items():
        for m in re.finditer(
            r"(?<![\w.])" + RANGE + "(?P<unit>" + unit + r")(?!\w)", q
        ):
            key = k
            if (
                k == "temp"
                and POUR in keys
                and not re.search("при температур", q[: m.start()][-20:])
            ):
                key = POUR
            if k == "conc" and "cmc" in keys and "концентрац" not in q:
                key = "cmc"
                p["cmc_unit"] = "wt%"
            if k == "cmc":
                p["cmc_unit"] = "mol/L"
            if k == "ift":
                key = IFT
            if (
                k == "salt"
                and "cmc" in keys
                and not re.search("минерализ|сол[её]ност", q)
            ):
                key = "CMC_g_l"
                p["codes"] = [key if x == "cmc" else x for x in keys]
            limit = bounds(m, 1000 if key == "salt" and m["unit"][0] in "гg" else 1)
            if key == "salt":
                limit = {op: round(v, 8) for op, v in limit.items()}
            if key in local_bounds:
                if set(local_bounds[key]) & set(limit):
                    raise ValueError(
                        "Задайте один диапазон на параметр, например от 20 до 30 °C."
                    )
                limit = {**local_bounds[key], **limit}
            local_bounds[key] = p[key] = limit
    if p.get("codes") and IFT in p and IFT not in p["codes"]:
        if len(p["codes"]) == 1 and p["codes"][0] in (
            "IFT_dynamic_mN_m",
            "IFT_huh_mN_m",
            "air_water_tension_at_cmc",
        ):
            p[p["codes"][0]] = p.pop(IFT)
        else:
            raise ValueError("Проверьте, к какому свойству относится мН/м.")
    if (
        p.get("routes")
        and not p.get("codes")
        and any(v in p for v in ("salt", "temp", "conc", "ph"))
    ):
        raise ValueError(
            "Уточните свойство для подбора по условиям, например МФН или ККМ."
        )
    if (
        re.search("при температур|температуре", q)
        and "temp" not in p
        and POUR not in keys
    ):
        raise ValueError("Укажите температуру с единицей, например 60 °C.")
    if re.search("минерализ|сол[её]ност", q) and "salt" not in p:
        raise ValueError(
            "Укажите минерализацию с единицей, например 30 г/л или 30000 мг/л."
        )
    if re.search(r"(?:мфн|ккм)\s*(?:" + OP + r")\s*\d", q) and not any(
        k in p for k in (IFT, "cmc", "CMC_g_l")
    ):
        raise ValueError("Укажите единицу для порога, например МФН до 0,1 мН/м.")
    if p["mode"] == "prediction":
        if p.get("codes") != [IFT]:
            raise ValueError("Прогноз доступен для МФН нефть–вода.")
        p["method"] = (
            "extrapolate"
            if "экстрапол" in q
            else "interpolate"
            if "интерпол" in q
            else "ml"
        )
    if not follow or ("а для " in q and not p["restrict"]):
        names = re.findall(r'[«"]([^»"]+)[»"]', question)
        if not names:
            clean = re.sub(
                r"(?<![\w.])" + RANGE + "(?:" + "|".join(UNITS.values()) + r")(?!\w)",
                " ",
                q,
            )
            clean = re.sub(
                r"\b(?:пав|ph|ift|cmc|cas|gemini|ml|doi|smiles|c20|hlb)\b", " ", clean
            )
            names = re.findall(
                r"(?<!\w)(?:[a-z][a-z\d().+-]*(?:[ -]+(?:[a-z][a-z\d().+-]*|\d+\b))*|(?:твин|полисорбат)\s*[- ]?\d+|\d+-\d+-\d+)(?!\w)",
                clean,
            )
            names = [n.strip(" .") for n in names if len(n.strip(" .")) >= 2]
            if not names and (
                m := re.search(
                    r"(?:синтез[ау]?|получить|получения|для|ккм|сравни)\s+(?:пав\s+)?([а-яё][а-яё -]{2,}?)(?= при | в условиях| с минерал|[?.!]|$)",
                    q,
                )
            ):
                phrase = m[1].strip()
                if not re.search(
                    r"пав|веществ|вод|образц|услови|минерал|из них|мфн|данн|ккм|котор|этих|анион|катион|ионоген|стабил|эффектив|маршрут|синтез|концентрац|применен",
                    phrase,
                ):
                    names = phrase.split(" и ")
        if len(names) > 8:
            raise ValueError("Сравните за один раз не более восьми названий.")
        p["names"] = names
    if p["mode"] == "efficiency" and criteria.ift_max_mn_m is not None:
        p.setdefault(IFT, {"le": criteria.ift_max_mn_m})
    if POUR in keys and criteria.pour_point_max_c is not None:
        p.setdefault(POUR, {"le": criteria.pour_point_max_c})
    if p.get("method") == "extrapolate" and not criteria.allow_extrapolation:
        raise ValueError("Экстраполяция отключена в настройках.")
    if p["mode"] != "prediction":
        for key, delta in [
            ("temp", criteria.temperature_tolerance_c),
            ("salt", criteria.salinity_tolerance_percent),
        ]:
            b = p.get(key, {})
            if delta and "ge" in b and b["ge"] == b.get("le"):
                v = b["ge"]
                d = v * delta / 100 if key == "salt" else delta
                p[key] = {"ge": v - d, "le": v + d}
    if p.get("codes") == [IFT] and not keys and not follow:
        p["implicit_ift"] = True
    if mode in ("map", "efficiency") and p.get("codes") != [IFT]:
        raise ValueError(
            "Карта применения и эффективные концентрации строятся по МФН нефть–вода."
        )
    if p.get("mode") == "prediction" and any(k in p for k in ("ph", "medium", IFT)):
        raise ValueError(
            "Для прогноза МФН задайте вещество, температуру, минерализацию и массовую концентрацию без других фильтров."
        )
    if "без синтеза" in q:
        raise ValueError(
            "Для отбора доступны прямые маршруты синтеза или все результаты."
        )
    if synth and re.search(
        r"нескольк\w* (?:различн\w* |разн\w* )?маршрут|(?:более одного|минимум два|два и более) маршрут",
        q,
    ):
        p["multiple_routes"] = True
        p["catalog_routes"] = "каталог" in q
    if "описани" in q and synth:
        p["procedure"] = True
    if "в рассоле" in q:
        p["medium"] = "brine"
    if "в воде" in q and "cmc" in keys and "salt" not in p:
        p["medium"] = "water"
    if "salt" in p and min(p["salt"].values()) < 0:
        raise ValueError("Минерализация должна быть неотрицательной.")
    structural = chemistry.criteria(q)
    if structural:
        p["structure_filter"] = structural
        p["names"] = [
            name
            for name in p.get("names", [])
            if not re.fullmatch(chemistry.CHAIN, name, re.I)
            and not re.search(
                "ароматич|разветв|бензольн|фенильн|радикал|углеводород|алифатич", name
            )
        ]
        if (
            not keys
            and not follow
            and not any(k in p for k in ("salt", "temp", "conc", "ph", IFT))
        ):
            p.pop("implicit_ift", None)
            p["codes"] = []
            p["mode"] = "chemical"
        if structural.get("similar"):
            p.setdefault("limit", 10)
        if structural.get("catalog") and p.get("codes"):
            raise ValueError(
                "Уточните конкретный образец. Каталожные диапазоны не переносятся на измерения."
            )
    return p
