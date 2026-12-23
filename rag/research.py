"""Selection, aggregation and short-lived, isolated follow-up context."""

import re
from graph_search import chemistry
from collections import OrderedDict, defaultdict
from functools import cached_property
from secrets import token_urlsafe
from statistics import median
from time import monotonic

from graph_search.names import resolve
from graph_search.search import require_ready
from graph_search.study import Study

from .analytics import Neighbours, estimate, series
from .selection import CLASSES, COMPAT, FOLLOW, IFT, POUR, accepts, advanced, parse

STATUS = {"Soluble": "Растворимо", "Sediment": "Осадок", "Opalescence": "Опалесценция"}


def exact(plan, k):
    b = plan.get(k, {})
    if "ge" not in b or b["ge"] != b.get("le"):
        raise ValueError(
            "Для прогноза задайте точные условия, например «Прогноз МФН APG при 30 г/л, 30 °C и 0,6%»."
        )
    return b["ge"]


def matches(r, p):
    if not all(accepts(r[k], p.get(k)) for k in ("salt", "temp")):
        return False
    if p.get("medium") and p["medium"] != r["condition"].get("medium"):
        return False
    if not accepts(r["condition"].get("ph"), p.get("ph")):
        return False
    if (
        p.get("conc")
        and p["mode"] != "prediction"
        and (
            r["condition"].get("surfactant_concentration_unit") != "wt%"
            or not accepts(r["conc"], p["conc"])
        )
    ):
        return False
    if r["code"] == "cmc" and p.get("cmc_unit") and p["cmc_unit"] != r["unit"]:
        return False
    if p.get("experimental") and not r["origin"].startswith("Эксперимент"):
        return False
    return not p.get("calculated") or bool(r["calculated"])


def group(sample, rows, metric):
    by_unit = defaultdict(list)
    for r in rows:
        if r["value"] is not None:
            by_unit[(r["code"], r["unit"])].append(r["value"])
    stats = [
        {
            "code": k,
            "unit": u,
            "min": min(v),
            "max": max(v),
            "median": median(v),
            "n": len(v),
        }
        for (k, u), v in by_unit.items()
    ]
    return dict(
        **sample,
        rows=rows,
        stats=stats,
        score=stats[0][metric] if len(stats) == 1 else None,
        source_count=len({s["uid"] for r in rows for s in r["sources"]}),
    )


class Research(Study):
    def __init__(self, db):
        super().__init__(db)
        self.sessions = OrderedDict()
        self.exports = OrderedDict()

    @cached_property
    def model(self):
        return Neighbours(self.samples, self.facts(IFT))

    def remember(self, p, ids):
        token = token_urlsafe(24)
        self.sessions[token] = (monotonic(), p, ids)
        while len(self.sessions) > 128:
            self.sessions.popitem(last=False)
        return token

    def search(self, q, context=None):
        follow = bool(re.search(FOLLOW, q, re.IGNORECASE))
        if not advanced(q) and not (context and follow):
            return

        require_ready(self.db)
        ts, prev, ids = self.sessions.get(context, (0, None, []))
        if context and follow and (prev is None or monotonic() - ts > 3600):
            raise ValueError("Срок контекста истёк. Повторите исходный поиск.")
        if not prev and re.search(
            "из них|из найденных|для них|для него|сравни их", q, re.IGNORECASE
        ):
            raise ValueError("Сначала выполните поиск, чтобы уточнить выборку.")
        p = parse(q, prev)
        if "index" in p:
            if p["index"] >= len(ids):
                raise ValueError("Такого номера в предыдущей выборке нет.")
            ids = [ids[p["index"]]]
        allowed = set(ids) if p.get("restrict") or "index" in p else None
        names = p.get("names", [])
        catalog = set()
        if names and allowed is None:
            allowed = set()
            for name in names:
                hits = resolve(self.db, name)
                if len(name) <= 5:
                    # A short product code may also be the prefix of an unrelated InChIKey.
                    aliases = [
                        s
                        for s in self.samples.values()
                        if re.search(
                            r"(?<!\w)" + re.escape(name) + r"(?!\w)",
                            s["name"] or "",
                            re.IGNORECASE,
                        )
                    ]
                    hits = hits + [s for s in aliases if s not in hits]
                    hits = [
                        s
                        for s in hits
                        if not re.fullmatch(
                            "[A-Z]{14}-[A-Z]{10}-[A-Z]", s.get("name") or ""
                        )
                        or s.get("hit")
                    ]
                allowed.update(s.get("uid", s.get("id")) for s in hits)
                for e in self.catalog.values():
                    if any(
                        name.casefold() in (e[k] or "").casefold()
                        for k in ("name", "family", "cas", "reference")
                    ):
                        catalog.add(e["id"])
                        if not hits:
                            allowed.update(e["samples"])
        warnings = []
        structural = p.get("structure_filter")
        if structural:
            if structural.get("catalog") and names:
                allowed = catalog
            selected = chemistry.select(self, structural, allowed)
            allowed = set(selected)
            if structural.get("similar"):
                warnings.append(
                    "Сходство по Танимото для Morgan (радиус 2, 2048 бит). Оно не гарантирует одинаковых свойств или применимости маршрута синтеза."
                )
            if structural.get("product_only"):
                warnings.append(
                    "У позиции каталога есть структура продукта маршрута, но нет прямой связи через продукт с образцом. Вещество может присутствовать в базе под другим обозначением."
                )
            if structural.get("catalog"):
                warnings.append(
                    "Диапазон гидрофоба взят из каталога, если указан. Структура представителя или продукта может отличаться от состава товарной смеси."
                )
            else:
                warnings.append(
                    "Отбор по SMILES одного компонента. Смеси и образцы без однозначной структуры исключены. Длина цепи — самый длинный путь по внециклическим атомам углерода без карбонильных групп."
                )

        if p.get("index") is not None and p.get("codes"):
            p.pop("limit", None)
        if p.get("class"):
            warnings.append(
                "Класс определён по компонентам образца. Для смесей проверьте состав."
            )
        if p.get("implicit_ift"):
            warnings.append("Для подбора по умолчанию использовано МФН нефть–вода.")
        if len(p.get("codes", [])) > 1:
            warnings.append(
                "Все свойства найдены для одного образца. Условия проверены отдельно для каждого измерения."
            )

        def route_ok(routes):
            return (not p.get("multiple_routes") or len(set(routes)) > 1) and (
                not p.get("procedure")
                or any(self.routes[i]["raw"].get("procedure") for i in routes)
            )

        def eligible(s):
            return (
                (allowed is None or s["id"] in allowed)
                and route_ok(s["routes"])
                and (not p.get("required") or bool(s["routes"]))
                and (
                    not p.get("class")
                    or any(p["class"] in (c["class"] or "") for c in s["components"])
                )
            )

        extra = []
        groups = []
        predictions = []
        codes = p.get("codes", [])
        mode = p["mode"]
        if structural and not codes:
            for uid, desc in selected.items():
                sample = self.samples.get(uid)
                if sample is None:
                    e = self.catalog[uid]
                    sample = dict(**e, components=[], catalog=True)
                if eligible(sample):
                    groups.append(group(sample, [], p["metric"]))
        elif not codes and p.get("multiple_routes") and not p.get("catalog_routes"):
            for sample in self.samples.values():
                if eligible(sample):
                    groups.append(
                        group(
                            {**sample, "routes": sorted(set(sample["routes"]))},
                            [],
                            p["metric"],
                        )
                    )
            warnings.append(
                "У каждого образца есть минимум два разных маршрута с прямой связью через соединение. Для поиска по позициям каталога уточните «в каталоге ПАВ96»."
            )
        elif not codes:
            if (
                not p.get("catalog_routes")
                and allowed is not None
                and any(uid in self.samples for uid in allowed)
            ):
                for s in self.samples.values():
                    if eligible(s):
                        groups.append(group(s, [], p["metric"]))
            seen = {rid for s in groups for rid in s["routes"]}
            for e in self.catalog.values():
                if allowed is not None and e["id"] not in catalog | allowed:
                    continue
                if p.get("class") and not any(
                    label in (e["kind"] or "").lower()
                    for label, key in CLASSES.items()
                    if key == p["class"]
                ):
                    continue
                routes = [i for i in e["routes"] if i not in seen]
                if routes and route_ok(routes):
                    groups.append(
                        group(
                            dict(
                                **{**e, "routes": routes}, components=[], catalog=True
                            ),
                            [],
                            p["metric"],
                        )
                    )
            warnings.append(
                "Каталог может описывать смесь или представительную структуру. Точное совпадение относится к соединению в графе."
            )
        else:
            if mode == "origin" and IFT in codes:
                codes = codes + ["IFT_huh_mN_m"]
                warnings.append(
                    "Расчёт по Huh выделен отдельно. Готовых прогнозов и экстраполяций в этом слепке нет."
                )
            if COMPAT in codes:
                warnings.append(
                    "Показаны наблюдения, включая неблагоприятные. Растворимость сама по себе не подтверждает стабильность."
                )
            if POUR in codes:
                warnings.append(
                    "У измерений застывания нет минерализации. Без порога показаны значения по возрастанию."
                )
            if mode == "map":
                warnings.append(
                    "Карта показывает минимумы МФН в испытанных точках. Без критерия оптимальности это обзор условий."
                )
            if mode == "efficiency":
                warnings.append(
                    "Серии разделены по источнику, методу и известным условиям. Отмечены только испытанные концентрации."
                )
                if not p.get(IFT):
                    warnings.append(
                        "Порог не задан. Отмечены точки с минимальной медианой МФН в каждой серии."
                    )
            if mode == "prediction":
                warnings.append(
                    "Исследовательская оценка МФН, мН/м. Большая неопределённость. Состав нефти и воды может различаться."
                )
                x = exact(p, "conc")
                if x <= 0:
                    raise ValueError("Концентрация должна быть положительной.")
                if not names and allowed is None:
                    raise ValueError("Укажите название ПАВ для прогноза.")
            if mode == "prediction" and p["method"] == "ml":
                t, salt = exact(p, "temp"), exact(p, "salt")
                for s in self.samples.values():
                    if eligible(s) and (pred := self.model.run(s, t, salt, x)):
                        groups.append(dict(group(s, [], p["metric"]), prediction=pred))
                if not groups:
                    warnings.append(
                        "Проверьте название, наличие единственной структуры и диапазон обучающих данных."
                    )
            else:
                buckets = defaultdict(list)
                missing = 0
                for code in codes:
                    for r in self.facts(code):
                        s = self.samples.get(r["id"]) or {
                            "id": r["id"],
                            "name": r["reported"],
                            "components": [],
                            "routes": [],
                            "kind": r["kind"],
                        }
                        if not eligible(s):
                            continue
                        if r["kind"] == "source_parameter":
                            if accepts(r["value"], p.get(code)):
                                extra.append(r)
                            continue
                        if not matches(r, p):
                            if any(p.get(k) and r[k] is None for k in ("temp", "salt")):
                                missing += 1
                            continue
                        if mode not in ("efficiency", "prediction") and not accepts(
                            r["value"],
                            p.get(
                                IFT
                                if mode == "origin" and code == "IFT_huh_mN_m"
                                else code
                            ),
                        ):
                            continue
                        buckets[s["id"]].append(
                            dict(r, label=STATUS.get(r["category"], r["category"]))
                        )
                if missing and (not buckets or COMPAT in codes):
                    warnings.append(
                        f"У {missing} записей отсутствует запрошенная температура или минерализация. Они исключены."
                    )
                if (
                    mode == "origin"
                    and not p.get("experimental")
                    and not p.get("calculated")
                ):
                    warnings.append(
                        "При неизвестном методе происхождение не подтверждено. Используйте вкладки для отдельных списков."
                    )
                for uid, rows in buckets.items():
                    s = self.samples.get(uid) or {
                        "id": uid,
                        "name": rows[0]["reported"],
                        "components": [],
                        "routes": [],
                        "kind": rows[0]["kind"],
                    }
                    if mode in ("efficiency", "prediction"):
                        for subset in series(rows):
                            if mode == "prediction":
                                pred = estimate(subset, x, p["method"] == "extrapolate")
                                if pred:
                                    groups.append(
                                        dict(
                                            group(s, subset, p["metric"]),
                                            prediction=pred,
                                        )
                                    )
                            else:
                                meds = {
                                    v: median(
                                        r["value"] for r in subset if r["conc"] == v
                                    )
                                    for v in {r["conc"] for r in subset}
                                }
                                good = (
                                    sorted(
                                        v for v, y in meds.items() if accepts(y, p[IFT])
                                    )
                                    if p.get(IFT)
                                    else sorted(
                                        v
                                        for v, y in meds.items()
                                        if y == min(meds.values())
                                    )
                                )
                                groups.append(
                                    dict(
                                        group(s, subset, p["metric"]),
                                        effective=good,
                                        curve=sorted(meds.items()),
                                    )
                                )
                    elif mode == "origin":
                        for origin in sorted({r["origin"] for r in rows}):
                            groups.append(
                                dict(
                                    group(
                                        s,
                                        [r for r in rows if r["origin"] == origin],
                                        p["metric"],
                                    ),
                                    origin=origin,
                                )
                            )
                    elif set(codes).issubset({r["code"] for r in rows}):
                        groups.append(group(s, rows, p["metric"]))
                if (
                    mode == "origin"
                    and IFT in codes
                    and not (p.get("experimental") or p.get("calculated"))
                ):
                    # Generate separate estimates only at documented conditions.
                    # Exclude all training records with the target structure.
                    for uid, rows in buckets.items():
                        if uid not in self.samples:
                            continue
                        s = self.samples[uid]
                        points = []
                        for r in rows:
                            if (
                                r["code"] != IFT
                                or None in (r["temp"], r["salt"], r["conc"])
                                or r["condition"].get("surfactant_concentration_unit")
                                != "wt%"
                            ):
                                continue
                            v = self.model.run(
                                s,
                                r["temp"],
                                r["salt"],
                                r["conc"],
                                exclude_structure=True,
                            )
                            if v and accepts(v["value"], p.get(IFT)):
                                points.append(dict(**v, reference=r["uid"]))
                        if points:
                            predictions.append(
                                {"id": uid, "name": s["name"], "points": points}
                            )
                    if predictions:
                        warnings.append(
                            "Отдельный список содержит новые оценки kNN в известных точках без обучения на целевой структуре. Погрешность высока."
                        )
                if mode == "prediction" and not groups:
                    warnings.append(
                        "Нужны минимум три концентрации в одной серии и новая точка в пределах выбранного метода."
                    )
            if IFT in codes and mode != "prediction":
                warnings.append(
                    "Для сравнения проверьте температуру, концентрацию, состав воды и нефтяную фазу. Условия могут различаться."
                )
        groups.sort(
            key=lambda g: (
                g.get("origin", ""),
                g["score"] is None,
                (g["stats"][0]["unit"] or "") if g["stats"] else "",
                (g["score"] or 0) * (-1 if p["descending"] else 1),
                g["name"] or g["id"],
            )
        )
        if structural and structural.get("similar"):
            groups.sort(key=lambda g: -selected[g["id"]]["similarity"])
        total = len(groups)
        groups = groups[: p.get("limit")]
        if p.get("measurement_limit"):
            left = p["measurement_limit"]
            page = []
            for g in groups:
                if left <= 0:
                    break
                rows = g["rows"][:left]
                if rows:
                    page.append(
                        group(
                            self.samples.get(g["id"])
                            or {
                                k: g[k]
                                for k in ("id", "name", "kind", "components", "routes")
                            },
                            rows,
                            p["metric"],
                        )
                    )
                    left -= len(rows)
            groups = page
        if structural:
            for g in groups:
                g["chemistry"] = selected[g["id"]]
                if structural.get("compare_aromatic"):
                    g["origin"] = (
                        "С ароматическим кольцом"
                        if (g["chemistry"]["features"] or {}).get("aromatic")
                        else "Без ароматических колец"
                    )
        n = len({r["uid"] for g in groups for r in g["rows"]})
        ids = list(dict.fromkeys(g["id"] for g in groups))
        routes = {i: self.routes[i] for g in groups for i in g["routes"]}
        count = sum(bool(g["routes"]) for g in groups)
        msg = f"Позиций — {len(ids)}. Измерений — {n}. Маршрутов — {len(routes)}."
        if mode == "origin":
            for label in ("Эксперимент", "Расчёт", "Метод"):
                if not any(g["origin"].startswith(label) for g in groups):
                    warnings.append(f"Категория «{label}» — 0 подходящих записей.")
        if groups and structural and not codes:
            msg = f"Найдено позиций по структуре — {total}. Показано — {len(groups)}."
        elif groups and not codes:
            msg = f"Позиций в выдаче — {len(ids)}. Найдено маршрутов — {len(routes)}, из них с описанием процедуры — {sum(bool(v['raw'].get('procedure')) for v in routes.values())}."
        elif groups and mode == "prediction":
            msg = "Получены исследовательские оценки МФН. Раскройте опорные данные перед интерпретацией."
        elif groups and n:
            msg = f"Подходящих образцов — {len(ids)}, измерений — {n}. С маршрутом синтеза компонента — {len({g['id'] for g in groups if g['routes']})}."
        if not groups:
            msg = "Точных совпадений нет. Попробуйте изменить условия или проверить название."
        if p.get("names") and not groups and allowed:
            alternatives = sorted(
                {
                    r["salt"] / 1000
                    for code in codes
                    for r in self.facts(code)
                    if r["id"] in allowed and r["salt"] is not None
                }
            )
            if alternatives:
                warnings.append(
                    "Доступная минерализация, г/л — "
                    + ", ".join(f"{a:g}" for a in alternatives[:20])
                )
        if p.get("limit") and total > len(groups):
            warnings.append(
                f"Показаны первые {len(groups)} из {total} групп по заданному ограничению."
            )
        notes = extra
        if COMPAT in codes:
            notes = [
                r
                for code in ("stability_profile", "salinity_tolerance_profile")
                for r in self.facts(code)
                if not names
                or any(name in (r["reported"] or "").lower() for name in names)
            ]
        token = self.remember(p, ids)
        predictions = [v for v in predictions if v["id"] in ids]
        self.exports[token] = (groups, routes, msg, warnings, predictions)
        while len(self.exports) > 8:
            self.exports.popitem(last=False)
        return {
            "status": "answered" if groups else "empty",
            "answer": msg,
            "answer_mode": "template",
            "plan": p,
            "filters": p,
            "summary": {
                "total": n,
                "samples": len(ids),
                "groups": total,
                "with_routes": count,
            },
            "items": groups,
            "has_more": False,
            "warnings": warnings,
            "routes": routes,
            "notes": notes,
            "predictions": predictions,
            "context": token,
            "research": True,
        }
