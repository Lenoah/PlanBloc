"""État de l'application : fichiers importés, séances placées et vérification des ressources.

Deux fichiers viennent des autres groupes (lecture seule) :
  - l'export du groupe « disponibilités » : calendrier, créneaux, personnes, locaux, matériel ;
  - le fichier du groupe « attribution » : enseignants, AA (cours), groupes (avec leurs filières) et
    qui enseigne combien d'heures à quel groupe.
Les enseignants sont reliés entre les deux fichiers par leur email (champ `owner` de l'export).

Ce qu'on place : une « activité » = une AA pour un groupe, donnée par un enseignant
(identifiant « groupe|email »). Une séance posée pour un groupe apparaît dans toutes les
filières de ce groupe.
"""
from __future__ import annotations

import math
import shutil
from dataclasses import dataclass, field
from datetime import date as Date
from datetime import time as Time
from datetime import timedelta
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Signal
from pydantic import ValidationError

from . import theme
from .models import WEEK_DAYS, AttributionFile, Block, Calendar, DispoExport, PlanningFile, Slot

KINDS = ("personne", "local", "materiel")
KIND_OF_TYPE = {"person": "personne", "local": "local", "equipment": "materiel"}
KIND_LABEL = {"personne": "Personnes", "local": "Locaux", "materiel": "Matériels"}
FIELD_OF_KIND = {"personne": "person_id", "local": "room_id", "materiel": "material_id"}
DISPO_PATTERN = "dispo-export*.json"
ATTR_PATTERN = "attribution*.json"
PLANNING_FILE = "planning.json"
DAY_NAMES = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
VISIBLE_WEEKS = 12
TRONC = "Tronc commun"
DISPO_GROUP = "Groupe « disponibilités » · lecture seule"
ATTR_GROUP = "Groupe « attribution » · lecture seule"
OUR_GROUP = "Notre groupe · sauvegarde"
PREVIEW_ID = "__apercu__"


def fmt_hours(h: float) -> str:
    h = float(h)
    return f"{int(h)} h" if h.is_integer() else f"{h:.1f} h".replace(".", ",")


def bloc_label(bloc: str) -> str:
    return f"Bloc {bloc}" if bloc.isdigit() else bloc


class DataError(Exception):
    """Fichier absent ou invalide."""


@dataclass
class Check:
    status: str          # ok | orange | rouge | incomplet
    lines: list[str]

    @property
    def is_conflict(self) -> bool:
        return self.status in ("orange", "rouge")


@dataclass
class FileReport:
    name: str
    origin: str
    ok: bool
    detail: str


@dataclass
class Res:
    """Une ressource. `key` = email pour une personne qui en a un, sinon l'identifiant de l'export."""
    key: str
    name: str
    kind: str
    owner: str = ""
    status: dict[tuple[Date, str], str] = field(default_factory=dict)
    in_export: bool = True       # False : enseignant connu par l'attribution mais absent de l'export


@dataclass
class Activity:
    """Une AA pour un groupe, donnée par un enseignant : ce qu'on glisse dans le planning."""
    id: str
    code: str
    name: str
    groupe_id: str
    groupe_nom: str
    options: tuple[str, ...]
    bloc: str
    person_id: str
    hours: float


def read_model(path: Path, model):
    if not path.exists():
        raise DataError(f"{path.name} : fichier introuvable.")
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        err = exc.errors()[0]
        where = ".".join(str(p) for p in err.get("loc", ())) or "contenu"
        raise DataError(f"{path.name} : {where} — {err.get('msg', 'valeur invalide')}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DataError(f"{path.name} : lecture impossible ({exc}).") from None


def latest(folder: Path, pattern: str) -> Optional[Path]:
    """Le plus récent des fichiers qui correspondent (la date est dans le nom)."""
    found = sorted(Path(folder).glob(pattern))
    return found[-1] if found else None


def find_dispo(folder: Path) -> Optional[Path]:
    return latest(folder, DISPO_PATTERN)


def default_export() -> DispoExport:
    """Calendrier provisoire, utilisé tant qu'aucun export n'est chargé."""
    today = Date.today()
    start = today - timedelta(days=today.weekday())
    return DispoExport(
        calendar=Calendar(start_date=start, end_date=start + timedelta(weeks=12, days=-3),
                          week_days=list(WEEK_DAYS[:5])),
        slots=[Slot(id="s1", start=Time(8), end=Time(10)), Slot(id="s2", start=Time(10, 30), end=Time(12, 30)),
               Slot(id="s3", start=Time(13, 30), end=Time(15, 30)), Slot(id="s4", start=Time(16), end=Time(18))])


def _bloc_order(bloc: str) -> tuple[int, str]:
    return (0, bloc.zfill(3)) if bloc.isdigit() else (1, bloc)


class Store(QObject):
    changed = Signal()
    message = Signal(str, str)      # (statut, texte)
    offset_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.export: DispoExport = default_export()
        self.dispo_path: Optional[Path] = None
        self.attr_path: Optional[Path] = None
        self.activities: list[Activity] = []
        self.resources: dict[str, list[Res]] = {k: [] for k in KINDS}
        self.blocks: list[Block] = []
        self.reports: list[FileReport] = []
        self.bloc = ""
        self.filiere = ""
        self.groupe = ""                    # "" = tous les groupes
        self.offset = 0
        self.dirty = False
        self.data_dir: Optional[Path] = None
        self.planning_path: Optional[Path] = None
        self._session: dict[str, int] = {}  # durée d'une séance choisie par activité
        self._res: dict[str, Res] = {}
        self._acts: dict[str, Activity] = {}
        self._multi_group: set[str] = set()
        self._color: dict[str, int] = {}
        self._pos: dict[str, tuple[int, int, int]] = {}
        self._at: dict[tuple[int, int, int], list[Block]] = {}
        self._count: dict[str, int] = {}
        self._checks: dict[str, Check] = {}
        self._set_calendar(self.export)

    # ------------------------------------------------------------------ calendrier
    def _set_calendar(self, export: DispoExport) -> None:
        cal = export.calendar
        self.cal: Calendar = cal
        self.slots: list[Slot] = list(export.slots)
        self.days: list[int] = sorted({WEEK_DAYS.index(d) for d in cal.week_days})
        self.monday0 = cal.start_date - timedelta(days=cal.start_date.weekday())
        self.weeks = (cal.end_date - self.monday0).days // 7 + 1
        self.holidays = {h.on: (h.label or "Congé") for h in cal.holidays}
        self._slot_index = {s.id: i for i, s in enumerate(self.slots)}

    @property
    def slot_minutes(self) -> int:
        return self.cal.slot_duration

    @property
    def block_hours(self) -> float:
        return self.slot_minutes / 60

    def date_of(self, week: int, day: int) -> Date:
        return self.monday0 + timedelta(days=7 * week + self.days[day])

    def day_name(self, day: int) -> str:
        return DAY_NAMES[self.days[day]]

    def day_state(self, week: int, day: int) -> str:
        """« ouvert », « hors » (avant le début / après la fin du calendrier) ou « conge »."""
        on = self.date_of(week, day)
        if on < self.cal.start_date or on > self.cal.end_date:
            return "hors"
        if on in self.holidays:
            return "conge"
        return "ouvert"

    def position(self, on: Date, slot_id: str) -> Optional[tuple[int, int, int]]:
        if on.weekday() not in self.days or slot_id not in self._slot_index:
            return None
        w = (on - self.monday0).days // 7
        if not 0 <= w < self.weeks:
            return None
        return w, self.days.index(on.weekday()), self._slot_index[slot_id]

    def pos(self, b: Block) -> tuple[int, int, int]:
        return self._pos.get(b.id) or self.position(b.on, b.slot_id) or (0, 0, 0)

    def time_label(self, s: int, span: int = 1) -> str:
        last = self.slots[min(s + span, len(self.slots)) - 1]
        return f"{self.slots[s].start:%H:%M}–{last.end:%H:%M}"

    def describe(self, b: Block) -> str:
        w, d, s = self.pos(b)
        return f"Semaine {w + 1} · {self.day_name(d)} {self.date_of(w, d):%d/%m} · {self.time_label(s, b.span)}"

    # ------------------------------------------------------------------ chargement
    def load_folder(self, folder: Path, dispo_path: Optional[Path] = None,
                    attr_path: Optional[Path] = None) -> list[FileReport]:
        folder = Path(folder)
        reports: list[FileReport] = []
        export = attr = None
        path = Path(dispo_path) if dispo_path else find_dispo(folder)
        if path is None:
            reports.append(FileReport("dispo-export-….json", DISPO_GROUP, False,
                                      f"Aucun fichier « {DISPO_PATTERN} » dans {folder}."))
        else:
            try:
                export = read_model(path, DispoExport)
                n = {k: 0 for k in KINDS}
                for r in export.resources:
                    n[KIND_OF_TYPE[r.type]] += 1
                unav = sum(1 for r in export.resources for e in r.exceptions if e.status == "unavailable")
                cal = export.calendar
                reports.append(FileReport(path.name, DISPO_GROUP, True,
                                          f"{cal.start_date:%d/%m/%Y} → {cal.end_date:%d/%m/%Y} · "
                                          f"{n['personne']} personnes, {n['local']} locaux, {n['materiel']} matériels · "
                                          f"{unav} indisponibilités"))
            except DataError as e:
                reports.append(FileReport(path.name, DISPO_GROUP, False, str(e)))
        apath = Path(attr_path) if attr_path else latest(folder, ATTR_PATTERN)
        if apath is None:
            reports.append(FileReport("attribution….json", ATTR_GROUP, False,
                                      f"Aucun fichier « {ATTR_PATTERN} » dans {folder}."))
        else:
            try:
                attr = read_model(apath, AttributionFile)
                detail = (f"{len(attr.enseignants)} enseignants · {len(attr.aa)} AA · {len(attr.groupes)} groupes · "
                          f"{len(attr.attributions)} attributions")
                if export:
                    owners = {(r.owner or "").lower() for r in export.resources if r.type == "person"}
                    missing = [e for e in attr.enseignants if e.email.lower() not in owners]
                    if missing:
                        detail += f" · {len(missing)} enseignants absents de l'export de disponibilités"
                reports.append(FileReport(apath.name, ATTR_GROUP, True, detail))
            except DataError as e:
                reports.append(FileReport(apath.name, ATTR_GROUP, False, str(e)))

        if not all(r.ok for r in reports):
            self.reports = reports
            self.changed.emit()
            return reports

        self.export, self.dispo_path, self.attr_path = export, path, apath
        self._set_calendar(export)
        self._load_resources(export, attr)
        self._load_activities(attr)
        self.data_dir = folder
        self.planning_path = folder / PLANNING_FILE
        self.blocks, self._session = [], {}
        self.offset = 0
        self._recompute()
        if self.planning_path.exists():
            try:
                skipped = self._apply_planning(read_model(self.planning_path, PlanningFile))
                detail = f"{len(self.blocks)} séances placées"
                if skipped:
                    detail += f" · {skipped} ignorées (hors calendrier ou cours disparu de l'attribution)"
                reports.append(FileReport(PLANNING_FILE, OUR_GROUP, True, detail))
            except DataError as e:
                reports.append(FileReport(PLANNING_FILE, OUR_GROUP, False, str(e)))
        self.reports = reports
        self.dirty = False
        self._fix_view()
        self._recompute()
        self.changed.emit()
        self.offset_changed.emit()
        n = len(self.conflicts())
        self.message.emit("ok" if n == 0 else "orange",
                          f"Planning chargé — {len(self.activities)} cours à planifier, {len(self.blocks)} séances placées"
                          + (f", {n} conflits à vérifier." if n else ", aucun conflit."))
        return reports

    def _load_resources(self, export: DispoExport, attr: AttributionFile) -> None:
        self.resources = {k: [] for k in KINDS}
        self._res = {}
        for r in export.resources:
            kind = KIND_OF_TYPE[r.type]
            key = (r.owner or "").lower() if kind == "personne" and r.owner else r.id
            res = Res(key, r.name, kind, r.owner or "", {(e.on, e.slot_id): e.status for e in r.exceptions})
            self._res[key] = res
            self.resources[kind].append(res)
        # Enseignants de l'attribution que l'export ne connaît pas encore.
        for e in attr.enseignants:
            key = e.email.lower()
            if key not in self._res:
                res = Res(key, e.nom, "personne", e.email, in_export=False)
                self._res[key] = res
                self.resources["personne"].append(res)
        for lst in self.resources.values():
            lst.sort(key=lambda r: r.name.lower())

    def _load_activities(self, attr: AttributionFile) -> None:
        aa = {a.code: a for a in attr.aa}
        by_group: dict[str, list] = {}
        for a in attr.attributions:
            by_group.setdefault(a.groupe, []).append(a)
        groups_per_aa: dict[str, int] = {}
        for g in attr.groupes:
            groups_per_aa[g.aa] = groups_per_aa.get(g.aa, 0) + 1
        self._multi_group = {c for c, n in groups_per_aa.items() if n > 1}
        acts: list[Activity] = []
        for g in attr.groupes:
            course = aa[g.aa]
            base = dict(code=course.code, name=course.intitule, groupe_id=g.id, groupe_nom=g.nom,
                        options=tuple(g.options), bloc=course.bloc)
            atts = [a for a in by_group.get(g.id, []) if a.heures > 0]
            if atts:
                for a in atts:
                    email = a.enseignant.lower()
                    acts.append(Activity(id=f"{g.id}|{email}", person_id=email, hours=a.heures, **base))
            elif course.heures_prevues > 0:        # pas encore attribué : enseignant à choisir
                acts.append(Activity(id=g.id, person_id="", hours=course.heures_prevues, **base))
        acts.sort(key=lambda a: (_bloc_order(a.bloc), a.code, a.groupe_nom, self.name(a.person_id)))
        self.activities = acts
        self._acts = {a.id: a for a in acts}
        # Une couleur par AA, la même dans toutes les filières ; numérotée dans chaque bloc.
        self._color, per_bloc = {}, {}
        for a in acts:
            if a.code not in self._color:
                self._color[a.code] = per_bloc.get(a.bloc, 0)
                per_bloc[a.bloc] = self._color[a.code] + 1

    def import_file(self, path: Path) -> list[FileReport]:
        """Copie un fichier d'un autre groupe dans le dossier de données puis recharge tout."""
        path = Path(path)
        folder = self.data_dir or path.parent
        target = folder / path.name
        if path.resolve() != target.resolve():
            shutil.copy2(path, target)
        if target.match(DISPO_PATTERN):
            return self.load_folder(folder, dispo_path=target)
        return self.load_folder(folder, attr_path=target)

    def open_planning(self, path: Path) -> None:
        pf = read_model(Path(path), PlanningFile)
        skipped = self._apply_planning(pf)
        self.planning_path = Path(path)
        self.dirty = False
        self._recompute()
        self.changed.emit()
        text = f"{Path(path).name} ouvert — {len(self.blocks)} séances."
        if skipped:
            text += f" {skipped} ignorées."
        self.message.emit("ok", text)

    def save(self, path: Optional[Path] = None) -> Path:
        path = Path(path) if path else self.planning_path
        if path is None:
            raise OSError("aucun fichier de planning défini")
        data = PlanningFile(blocks=self.blocks, session_hours=self._session)
        path.write_text(data.model_dump_json(by_alias=True, indent=2), encoding="utf-8")
        self.planning_path = path
        self.dirty = False
        self.changed.emit()
        self.message.emit("ok", f"Planning enregistré dans {path.name}.")
        return path

    def _apply_planning(self, pf: PlanningFile) -> int:
        self._session = {k: v for k, v in pf.session_hours.items() if k in self._acts}
        kept, skipped = [], 0
        for b in pf.blocks:
            p = self.position(b.on, b.slot_id)
            if b.activity_id in self._acts and p and p[2] + b.span <= len(self.slots):
                kept.append(b)
            else:
                skipped += 1
        self.blocks = kept
        return skipped

    def _recompute(self) -> None:
        self._pos, self._at, self._count = {}, {}, {}
        for b in self.blocks:
            w, d, s = self.position(b.on, b.slot_id) or (0, 0, 0)
            self._pos[b.id] = (w, d, s)
            for i in range(b.span):
                self._at.setdefault((w, d, s + i), []).append(b)
            self._count[b.activity_id] = self._count.get(b.activity_id, 0) + b.span
        self._checks = {b.id: self.evaluate(b, *self._pos[b.id]) for b in self.blocks}

    # ------------------------------------------------------------------ vue : bloc → filière → groupe
    def blocs(self) -> list[str]:
        return sorted({a.bloc for a in self.activities}, key=_bloc_order)

    def filieres(self, bloc: Optional[str] = None) -> list[str]:
        """Filières du bloc (d'après les options des groupes). « Tronc commun » s'il y a des groupes sans option."""
        bloc = self.bloc if bloc is None else bloc
        acts = [a for a in self.activities if a.bloc == bloc]
        names = sorted({o for a in acts for o in a.options}, key=str.lower)
        return ([TRONC] if any(not a.options for a in acts) else []) + names

    def groupes(self) -> list[str]:
        return sorted({a.groupe_nom for a in self.activities if self._in_view(a, with_group=False)})

    def set_view(self, bloc: Optional[str] = None, filiere: Optional[str] = None,
                 groupe: Optional[str] = None) -> None:
        before = (self.bloc, self.filiere, self.groupe)
        if bloc is not None and bloc != self.bloc:
            self.bloc, self.filiere, self.groupe = bloc, "", ""
        if filiere is not None and filiere != self.filiere:
            self.filiere, self.groupe = filiere, ""
        if groupe is not None:
            self.groupe = groupe
        self._fix_view()
        if (self.bloc, self.filiere, self.groupe) != before:
            self.changed.emit()
            left = sum(self.remaining_hours(a) for a in self.view_activities())
            self.message.emit("ok", f"{self.view_label()} — {len(self.view_activities())} cours, "
                                    f"{fmt_hours(left)} à placer.")

    def _fix_view(self) -> None:
        blocs = self.blocs()
        if self.bloc not in blocs:
            self.bloc = blocs[0] if blocs else ""
        fils = self.filieres()
        if self.filiere not in fils:
            self.filiere = next((f for f in fils if f != TRONC), fils[0] if fils else "")
        if self.groupe and self.groupe not in self.groupes():
            self.groupe = ""

    def view_label(self) -> str:
        parts = [bloc_label(self.bloc), self.filiere] + ([self.groupe] if self.groupe else [])
        return " · ".join(p for p in parts if p)

    def _in_view(self, a: Activity, with_group: bool = True) -> bool:
        if a.bloc != self.bloc:
            return False
        if self.filiere == TRONC:
            if a.options:
                return False
        elif a.options and self.filiere not in a.options:
            return False
        return not (with_group and self.groupe and a.groupe_nom != self.groupe)

    def view_activities(self) -> list[Activity]:
        return [a for a in self.activities if self._in_view(a)]

    def in_view(self, b: Block) -> bool:
        a = self._acts.get(b.activity_id)
        return bool(a and self._in_view(a))

    def audience(self, a: Activity) -> str:
        """Qui suit ce cours : « Bloc 2 · Chimie, Informatique » (+ le groupe s'il y en a plusieurs)."""
        who = ", ".join(a.options) if a.options else TRONC
        grp = f" · {a.groupe_nom}" if a.code in self._multi_group and a.groupe_nom else ""
        return f"{bloc_label(a.bloc)} · {who}{grp}"

    def audience_of(self, b: Block) -> str:
        a = self._acts.get(b.activity_id)
        return self.audience(a) if a else ""

    def _common_students(self, a: Activity, o: Activity) -> Optional[str]:
        """Les étudiants communs à deux cours (texte), ou None s'il n'y en a pas."""
        if a.groupe_id == o.groupe_id or a.bloc != o.bloc or a.code == o.code:
            return None      # même groupe (co-enseignement) ou autre groupe du même cours
        if a.code in self._multi_group and o.code in self._multi_group and a.groupe_nom != o.groupe_nom:
            return None
        if not a.options or not o.options:
            return ", ".join(a.options or o.options) or TRONC
        common = [x for x in a.options if x in o.options]
        return ", ".join(common) if common else None

    # ------------------------------------------------------------------ lecture
    def activity(self, act_id: str) -> Optional[Activity]:
        return self._acts.get(act_id)

    def activity_name(self, act_id: str) -> str:
        a = self._acts.get(act_id)
        return a.name if a else "?"

    def block(self, bid: str) -> Optional[Block]:
        return next((b for b in self.blocks if b.id == bid), None)

    def resource(self, key: str) -> Optional[Res]:
        return self._res.get(key)

    def name(self, key: str) -> str:
        r = self._res.get(key)
        return r.name if r else ""

    def kind_of(self, key: str) -> str:
        r = self._res.get(key)
        return r.kind if r else ""

    def colors(self, act: Optional[Activity]) -> tuple[str, str]:
        if act is None:
            return theme.PALETTE[-1]
        return theme.PALETTE[self._color.get(act.code, 0) % len(theme.PALETTE)]

    def blocks_at(self, w: int, d: int, s: int) -> list[Block]:
        return list(self._at.get((w, d, s), []))

    def placed_count(self, act_id: str) -> int:
        return self._count.get(act_id, 0)

    def total_blocks(self, act: Activity) -> int:
        return max(1, math.ceil(act.hours / self.block_hours - 1e-9))

    def remaining_blocks(self, act: Activity) -> int:
        return max(0, self.total_blocks(act) - self.placed_count(act.id))

    def remaining_hours(self, act: Activity) -> float:
        return max(0.0, act.hours - self.placed_count(act.id) * self.block_hours)

    def session_hours(self, act: Activity) -> int:
        return self._session.get(act.id, round(self.block_hours))

    def session_choices(self) -> list[int]:
        """Durées de séance possibles : 1 ou 2 créneaux (2 h ou 4 h avec des créneaux de 2 h)."""
        return [round(n * self.block_hours) for n in (1, 2)]

    def session_span(self, act: Activity) -> int:
        """Nombre de créneaux de la prochaine séance (4 h avec des créneaux de 2 h = 2), limité au reste."""
        want = max(1, math.ceil(self.session_hours(act) * 60 / self.slot_minutes - 1e-9))
        return min(want, self.remaining_blocks(act))

    def count_for_resource(self, key: str) -> int:
        return sum(1 for b in self.blocks if key in (b.person_id, b.room_id, b.material_id))

    def is_unavailable(self, key: str, w: int, d: int, s: int) -> bool:
        r = self._res.get(key)
        if r is None or not r.in_export or not 0 <= s < len(self.slots):
            return False
        return r.status.get((self.date_of(w, d), self.slots[s].id), self.cal.default_status) == "unavailable"

    def used_by(self, key: str, w: int, d: int, s: int, except_id: str = "") -> Optional[Block]:
        for o in self._at.get((w, d, s), []):
            if o.id != except_id and key in (o.person_id, o.room_id, o.material_id):
                return o
        return None

    def availability(self, key: str, b: Block) -> tuple[str, Optional[Block]]:
        """État d'une ressource sur tous les créneaux de la séance : libre, indisponible ou pris."""
        w, d, s = self.pos(b)
        cells = [(w, d, s + i) for i in range(b.span)]
        if any(self.is_unavailable(key, *c) for c in cells):
            return "indisponible", None
        for c in cells:
            other = self.used_by(key, *c, except_id=b.id)
            if other:
                return "pris", other
        return "libre", None

    def availability_label(self, key: str, b: Block) -> str:
        state, other = self.availability(key, b)
        if state == "pris":
            return f"{self.name(key)} — pris par {self.activity_name(other.activity_id)}"
        return f"{self.name(key)} — {state}"

    def check(self, b: Block) -> Check:
        return self._checks.get(b.id) or self.evaluate(b, *self.pos(b))

    def conflicts(self) -> list[Block]:
        out = [b for b in self.blocks if self.check(b).is_conflict]
        return sorted(out, key=lambda b: (b.on, self._slot_index.get(b.slot_id, 0)))

    def fits(self, w: int, d: int, s: int, span: int) -> Optional[str]:
        """None si la séance peut être posée à cet endroit, sinon la raison."""
        if not (0 <= w < self.weeks and 0 <= d < len(self.days)):
            return "En dehors du calendrier."
        state = self.day_state(w, d)
        if state == "conge":
            return f"{self.date_of(w, d):%d/%m} est un jour de congé."
        if state == "hors":
            return "Ce jour est en dehors de la période du calendrier."
        if s < 0 or s + span > len(self.slots):
            return (f"Une séance de {fmt_hours(span * self.block_hours)} doit tenir dans la journée : "
                    "choisissez un créneau plus tôt.")
        begin, end = self.slots[s].start, self.slots[s + span - 1].end
        for p in self.cal.breaks:
            if p.start < end and p.end > begin:
                return (f"La séance ne peut pas occuper « {p.name or 'la pause'} » "
                        f"({p.start:%H:%M}–{p.end:%H:%M}).")
        return None

    def evaluate(self, b: Block, w: int, d: int, s: int) -> Check:
        """Statut de la séance `b` si elle commençait en (w, d, s). Ne modifie rien."""
        reason = self.fits(w, d, s, b.span)
        if reason:
            return Check("rouge", [reason])
        cells = [(w, d, s + i) for i in range(b.span)]
        act = self._acts.get(b.activity_id)
        lines: list[str] = []
        used = bad = 0
        for key in (b.person_id, b.room_id, b.material_id):
            if not key:
                continue
            used += 1
            if any(self.is_unavailable(key, *c) for c in cells):
                bad += 1
                lines.append(f"{self.name(key) or key} n'est pas disponible.")
                continue
            other = next((o for c in cells if (o := self.used_by(key, *c, except_id=b.id))), None)
            if other:
                bad += 1
                where = "" if self.in_view(other) else f" ({self.audience_of(other)})"
                lines.append(f"{self.name(key) or key} est déjà pris par « {self.activity_name(other.activity_id)} »{where}.")
        clash = None
        if act:
            for c in cells:
                for o in self._at.get(c, []):
                    oa = self._acts.get(o.activity_id)
                    who = self._common_students(act, oa) if (o.id != b.id and oa) else None
                    if who:
                        clash = (oa, who)
                        break
                if clash:
                    break
        if clash:
            lines.append(f"Les étudiants ({clash[1]}) ont déjà « {clash[0].name} » à ce moment.")
        status = "ok"
        if used and bad == used:
            status = "rouge"
        elif bad or clash:
            status = "orange"
        if not b.person_id or not b.room_id:
            if status == "ok":
                status = "incomplet"
            lines.append("Aucun local choisi." if not b.room_id else "Aucun enseignant choisi.")
        person = self._res.get(b.person_id)
        if person and not person.in_export:
            lines.append(f"{person.name} n'a pas encore encodé ses disponibilités.")
        if status == "ok":
            lines.append("Tout est disponible, aucun conflit.")
        return Check(status, lines)

    def preview(self, kind: str, ident: str, offset: int, w: int, d: int, s: int) -> str:
        """Couleur à afficher sur la cellule (w, d, s) pendant un glisser : ok, orange ou rouge."""
        if kind == "new":
            act = self.activity(ident)
            if act is None or self.remaining_blocks(act) == 0:
                return "rouge"
            b = Block(id=PREVIEW_ID, activity_id=act.id, on=self.cal.start_date, slot_id=self.slots[0].id,
                      span=self.session_span(act), person_id=act.person_id)
        else:
            b = self.block(ident)
            if b is None:
                return "rouge"
        status = self.evaluate(b, w, d, s - offset).status
        return "ok" if status == "incomplet" else status

    # ------------------------------------------------------------------ modifications
    def _commit(self, kind: str, text: str) -> None:
        self.dirty = True
        self._recompute()
        self.changed.emit()
        self.message.emit(kind, text)

    def _issues(self, b: Block) -> str:
        chk = self.check(b)
        return "" if chk.status == "ok" else " — " + " ".join(chk.lines)

    @staticmethod
    def _new_id(prefix: str, existing: set[str]) -> str:
        n = len(existing) + 1
        while f"{prefix}{n}" in existing:
            n += 1
        return f"{prefix}{n}"

    def _move_to(self, b: Block, w: int, d: int, s: int) -> None:
        b.on = self.date_of(w, d)
        b.slot_id = self.slots[s].id

    def set_session_hours(self, act_id: str, hours: int) -> None:
        act = self.activity(act_id)
        if act is None or self.session_hours(act) == hours:
            return
        self._session[act_id] = hours
        self._commit("ok", f"« {act.name} » : prochaines séances de {fmt_hours(hours)}.")

    def place_new(self, act_id: str, w: int, d: int, s: int, room_id: str = "",
                  quiet: bool = False) -> Optional[Block]:
        act = self.activity(act_id)
        if act is None:
            return None
        if self.remaining_blocks(act) <= 0:
            self.message.emit("incomplet", f"« {act.name} » est déjà entièrement placée.")
            return None
        span = self.session_span(act)
        reason = self.fits(w, d, s, span)
        if reason:
            self.message.emit("rouge", f"« {act.name} » non placée : {reason}")
            return None
        b = Block(id=self._new_id("b", {x.id for x in self.blocks}), activity_id=act.id,
                  on=self.date_of(w, d), slot_id=self.slots[s].id, span=span, person_id=act.person_id,
                  room_id=room_id)
        self.blocks.append(b)
        self._recompute()
        if quiet:               # étalement : un seul message à la fin
            self.dirty = True
            return b
        text = (f"Séance de {fmt_hours(span * self.block_hours)} de « {act.name} » placée — "
                f"{self.day_name(d).lower()} {self.date_of(w, d):%d/%m}, {self.time_label(s, span)}. "
                f"Reste {fmt_hours(self.remaining_hours(act))}.")
        self._commit(self.check(b).status, text + self._issues(b))
        return b

    def repeat_plan(self, act_id: str, w: int, d: int, s: int) -> list[tuple[int, int]]:
        """Semaines (et nombre de créneaux) qu'un étalement « chaque semaine » occuperait, sans rien poser."""
        act = self.activity(act_id)
        if act is None:
            return []
        left = self.remaining_blocks(act)
        want = self.session_span(act) if left else 0
        plan = []
        for semaine in range(w, self.weeks):
            if left <= 0:
                break
            span = min(want, left)
            # Je saute les semaines où le jour n'est pas possible (congé, hors calendrier).
            if self.fits(semaine, d, s, span) is None:
                plan.append((semaine, span))
                left -= span
        return plan

    def room_free_weeks(self, room: str, plan: list[tuple[int, int]], d: int, s: int) -> int:
        """Nombre de semaines du plan où le local est libre (ni indisponible, ni pris)."""
        free = 0
        for w, span in plan:
            cells = [(w, d, s + i) for i in range(span)]
            if not any(self.is_unavailable(room, *c) or self.used_by(room, *c) for c in cells):
                free += 1
        return free

    def place_repeated(self, act_id: str, w: int, d: int, s: int, room_id: str = "") -> int:
        # Je place le même cours chaque semaine, avec le même local.
        act = self.activity(act_id)
        if act is None:
            return 0
        placed = [b for semaine, _ in self.repeat_plan(act_id, w, d, s)
                  if (b := self.place_new(act_id, semaine, d, s, room_id, quiet=True)) is not None]
        if not placed:
            self.message.emit("rouge", f"« {act.name} » : aucune séance placée.")
            return 0
        problems = sum(1 for b in placed if self.check(b).is_conflict)
        room = f", local {self.name(room_id)}" if room_id else ""
        text = (f"« {act.name} » étalé : {len(placed)} séances le {self.day_name(d).lower()} "
                f"{self.time_label(s, placed[0].span)}{room}. Reste {fmt_hours(self.remaining_hours(act))}.")
        if problems:
            text += f" {problems} séances en conflit : voir l'onglet Conflits."
        self._commit("orange" if problems else "ok", text)
        return len(placed)

    def move_block(self, bid: str, w: int, d: int, s: int) -> None:
        b = self.block(bid)
        if b is None or self.pos(b) == (w, d, s):
            return
        reason = self.fits(w, d, s, b.span)
        if reason:
            self.message.emit("rouge", f"Séance non déplacée : {reason}")
            return
        self._move_to(b, w, d, s)
        self._recompute()
        self._commit(self.check(b).status,
                     f"« {self.activity_name(b.activity_id)} » déplacée : {self.describe(b)}." + self._issues(b))
            # =====================================================
    # SELECTION ET DEPLACEMENT DE PLUSIEURS SEANCES
    # =====================================================

    def group_targets(self, ids, anchor, w, d, s):

        # Je récupère la séance utilisée comme référence.
        ref = self.block(anchor)

        if ref is None:
            return [], "Séance de référence introuvable."

        aw, ad, a_s = self.pos(ref)

        targets = []

        # Je calcule la nouvelle position de chaque séance.
        for bid in dict.fromkeys(ids):

            b = self.block(bid)

            if b is None:
                return [], "Une séance est introuvable."

            bw, bd, bs = self.pos(b)

            # Je conserve les écarts entre les séances.
            nw, nd = divmod(
                bw * len(self.days)
                + bd
                + (w - aw) * len(self.days)
                + d - ad,
                len(self.days)
            )

            ns = bs + s - a_s

            # Je vérifie si la nouvelle position est autorisée.
            reason = self.fits(nw, nd, ns, b.span)

            if reason:
                return [], reason

            targets.append((b, nw, nd, ns))

        return targets, None


    def move_group(self, ids, anchor, w, d, s):

        # Je vérifie toutes les destinations avant
        # de déplacer les séances sélectionnées.
        targets, reason = self.group_targets(
            ids, anchor, w, d, s
        )

        if reason or not targets:

            self.message.emit(
                "rouge",
                reason or "Aucune séance sélectionnée."
            )

            return False

        # Je déplace toutes les séances ensemble.
        for b, nw, nd, ns in targets:

            self._move_to(b, nw, nd, ns)

        # Je recalcule les positions et les conflits.
        self._recompute()

        # Je compte les séances qui présentent un conflit.
        bad = sum(
            self.check(b).is_conflict
            for b, *_ in targets
        )

        # J'affiche un message après le déplacement.
        self._commit(
            "orange" if bad else "ok",
            f"{len(targets)} séances déplacées "
            f"— {bad} en conflit."
        )

        return True


    def remove_group(self, ids):

        # Je récupère les identifiants sélectionnés.
        ids = set(ids)

        # Je compte les séances avant la suppression.
        before = len(self.blocks)

        # Je retire uniquement les séances sélectionnées.
        self.blocks = [
            b for b in self.blocks
            if b.id not in ids
        ]

        nombre = before - len(self.blocks)

        if nombre > 0:

            # Je recalcule les heures restantes
            # et les conflits du planning.
            self._recompute()

            # Je mets à jour l'application.
            self._commit(
                "incomplet",
                f"{nombre} séances retirées du planning."
            )

    def remove_block(self, bid: str) -> None:
        b = self.block(bid)
        if b is None:
            return
        self.blocks.remove(b)
        self._recompute()
        act = self.activity(b.activity_id)
        left = fmt_hours(self.remaining_hours(act)) if act else "?"
        self._commit("incomplet", f"Séance retirée — « {self.activity_name(b.activity_id)} » : reste {left} à placer.")

    def sessions_of(self, bid: str) -> list[Block]:
        """Toutes les séances du même cours (même AA, même groupe, même enseignant)."""
        b = self.block(bid)
        return [o for o in self.blocks if b and o.activity_id == b.activity_id]

    def set_block_resource(self, bid: str, field: str, value: str, all_sessions: bool = False) -> None:
        b = self.block(bid)
        if b is None or field not in FIELD_OF_KIND.values():
            return
        targets = [o for o in (self.sessions_of(bid) if all_sessions else [b]) if getattr(o, field) != (value or "")]
        if not targets:
            return
        for o in targets:
            setattr(o, field, value or "")
        self._recompute()
        chk = self.check(b)
        if all_sessions:
            bad = sum(1 for o in self.sessions_of(bid) if self.check(o).is_conflict)
            text = (f"Ressource modifiée sur {len(targets)} séances de « {self.activity_name(b.activity_id)} »"
                    + (f" — {bad} en conflit." if bad else " — aucun conflit."))
            self._commit("orange" if bad else "ok", text)
        else:
            self._commit(chk.status, "Ressource modifiée — " + " ".join(chk.lines))

    def shift_weeks(self, direction: int) -> None:
        new = self.offset + direction * VISIBLE_WEEKS
        if 0 <= new < self.weeks and new != self.offset:
            self.offset = new
            self.offset_changed.emit()
