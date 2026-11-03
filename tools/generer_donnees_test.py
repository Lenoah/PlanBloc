"""Fabrique des données de test à partir des fichiers reçus des deux autres groupes.

    python tools/generer_donnees_test.py

Entrées (data/sources/, jamais modifiées) :
  - attribution_planification.json   groupe « attribution » : enseignants, AA, groupes, attributions
  - dispo-export-*.json              groupe « disponibilités » : calendrier, créneaux, ressources

Sorties (data/) :
  - attribution_planification.json   les groupes sans enseignant en reçoivent un (heures = heures prévues ;
                                     à partir de 48 h, deux enseignants se partagent le cours)
  - dispo-export-<date>-test.json     l'export d'origine + une personne par enseignant, reliée par son email
                                     (champ `owner`), indisponible une demi-journée fixe par semaine

Le résultat est toujours le même (pas de hasard) : on peut relancer le script sans surprise.
"""
from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "data" / "sources"
OUT = ROOT / "data"
WEEK_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SPLIT_FROM = 48     # heures à partir desquelles deux enseignants se partagent un cours


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"écrit : {path.relative_to(ROOT)}")


def enrich_attributions(src: dict) -> dict:
    data = copy.deepcopy(src)
    teachers = [e["email"] for e in data["enseignants"]]
    load_h = {t: 0.0 for t in teachers}
    for a in data["attributions"]:
        load_h[a["enseignant"]] = load_h.get(a["enseignant"], 0) + a["heures"]
    hours_of = {a["code"]: a["heures_prevues"] for a in data["aa"]}
    done = {a["groupe"] for a in data["attributions"]}

    def least_loaded(exclude: str = "") -> str:
        return min((t for t in teachers if t != exclude), key=lambda t: (load_h[t], teachers.index(t)))

    for g in data["groupes"]:
        planned = hours_of.get(g["aa"], 0)
        if g["id"] in done or planned <= 0:
            continue
        if planned >= SPLIT_FROM:
            first = least_loaded()
            parts = [(first, planned / 2), (least_loaded(exclude=first), planned / 2)]
        else:
            parts = [(least_loaded(), planned)]
        for teacher, h in parts:
            h = int(h) if float(h).is_integer() else h
            data["attributions"].append({"groupe": g["id"], "enseignant": teacher, "heures": h})
            load_h[teacher] += h
        g["heures_attribuees"] = planned
        g["etat"] = "ok"

    for e in data["enseignants"]:
        total = sum(a["heures"] for a in data["attributions"] if a["enseignant"] == e["email"])
        e["total_heures"] = int(total) if float(total).is_integer() else total
    return data


def teachers_export(src: dict, teachers: list[dict], stamp: date) -> dict:
    data = copy.deepcopy(src)
    cal = data["calendar"]
    start, end = date.fromisoformat(cal["startDate"]), date.fromisoformat(cal["endDate"])
    open_days = {WEEK_DAYS.index(d) for d in cal["weekDays"]}
    holidays = {h["date"] for h in cal.get("holidays", [])}
    morning = [s["id"] for s in data["slots"][:2]]
    afternoon = [s["id"] for s in data["slots"][2:]]
    days = sorted(open_days)
    for i, t in enumerate(teachers):
        # Chaque enseignant est indisponible une demi-journée fixe par semaine.
        weekday = days[i % len(days)]
        slots = morning if (i // len(days)) % 2 == 0 else afternoon
        exceptions = []
        d = start
        while d <= end:
            if d.weekday() == weekday and d.isoformat() not in holidays:
                exceptions += [{"date": d.isoformat(), "slotId": s, "status": "unavailable",
                                "comment": "Indisponibilité de test"} for s in slots]
            d += timedelta(days=1)
        data["resources"].append({"id": f"test-ens-{i + 1:02d}", "type": "person", "name": t["nom"],
                                  "owner": t["email"], "exceptions": exceptions})
    data["meta"] = {"exportedAt": f"{stamp.isoformat()}T08:00:00+01:00",
                    "exportedBy": "données de test (tools/generer_donnees_test.py)"}
    return data


def main() -> None:
    attribution = enrich_attributions(load(SOURCES / "attribution_planification.json"))
    write(OUT / "attribution_planification.json", attribution)
    dispo_src = sorted(SOURCES.glob("dispo-export*.json"))[-1]
    stamp = date.today()
    write(OUT / f"dispo-export-{stamp.isoformat()}-test.json",
          teachers_export(load(dispo_src), attribution["enseignants"], stamp))


if __name__ == "__main__":
    main()
