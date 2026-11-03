"""Formats des fichiers JSON, validés avec Pydantic."""
from __future__ import annotations

from datetime import date as Date
from datetime import datetime as DateTime
from datetime import time as Time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

WEEK_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class Model(BaseModel):
    """Base : champs Python en snake_case, JSON en camelCase."""
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


def _minutes(t: Time) -> int:
    return t.hour * 60 + t.minute


# ---------------------------------------------------------------- export du groupe « disponibilités »
class Slot(Model):
    id: str
    start: Time
    end: Time

    @model_validator(mode="after")
    def _check_order(self):
        if self.end <= self.start:
            raise ValueError(f"créneau {self.id} : l'heure de fin doit suivre l'heure de début")
        return self

    @property
    def minutes(self) -> int:
        return _minutes(self.end) - _minutes(self.start)

    def label(self, sep: str = " – ") -> str:
        return f"{self.start:%H:%M}{sep}{self.end:%H:%M}"


class Break(Model):
    name: str = ""
    start: Time
    end: Time


class Holiday(Model):
    on: Date = Field(alias="date")
    label: Optional[str] = None


class Calendar(Model):
    name: str = ""
    start_date: Date
    end_date: Date
    week_days: list[Literal[WEEK_DAYS]] = Field(min_length=1)
    day_start: Optional[Time] = None
    day_end: Optional[Time] = None
    slot_duration: int = Field(120, ge=15)
    slot_gap: int = 0
    breaks: list[Break] = Field(default_factory=list)
    holidays: list[Holiday] = Field(default_factory=list)
    default_status: Literal["available", "unavailable"] = "available"

    @model_validator(mode="after")
    def _check_dates(self):
        if self.end_date < self.start_date:
            raise ValueError("endDate doit suivre startDate")
        return self


class Exception_(Model):
    """Exception à la disponibilité par défaut, pour un créneau d'une date."""
    on: Date = Field(alias="date")
    slot_id: str
    status: Literal["available", "unavailable"]
    comment: Optional[str] = None


class Resource(Model):
    id: str
    type: Literal["person", "local", "equipment"]
    name: str
    owner: Optional[str] = None
    exceptions: list[Exception_] = Field(default_factory=list)


class Meta(Model):
    exported_at: Optional[DateTime] = None
    exported_by: Optional[str] = None


class DispoExport(Model):
    """dispo-export-AAAA-MM-JJ.json — produit par le groupe « disponibilités » (lecture seule)."""
    meta: Optional[Meta] = None
    calendar: Calendar
    slots: list[Slot] = Field(min_length=1)
    resources: list[Resource] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_slots(self):
        ids = [s.id for s in self.slots]
        if len(set(ids)) != len(ids):
            raise ValueError("deux créneaux ont le même identifiant")
        for s in self.slots:
            if s.minutes != self.calendar.slot_duration:
                raise ValueError(f"le créneau {s.id} dure {s.minutes} min au lieu de "
                                 f"{self.calendar.slot_duration} (slotDuration)")
        self.slots.sort(key=lambda s: s.start)
        return self


# ---------------------------------------------------------------- fichier du groupe « attribution »
class Plain(BaseModel):
    """Base pour le fichier d'attribution : ses clés sont déjà en snake_case."""
    model_config = ConfigDict(extra="ignore")


class Enseignant(Plain):
    id: str
    nom: str
    email: str
    total_heures: float = 0


class AA(Plain):
    """Activité d'apprentissage (le cours) : c'est ce qu'on place dans le planning."""
    code: str
    intitule: str
    heures_prevues: float = 0

    @property
    def bloc(self) -> str:
        """1er chiffre du code (2ZZ0301 → « 2 »), sinon le préfixe (M2-GL → « M2 »)."""
        return self.code[0] if self.code[:1].isdigit() else self.code.split("-")[0]


class Groupe(Plain):
    """Les étudiants qui suivent une AA ensemble. `options` = les filières concernées
    (une seule : cours propre à la filière ; plusieurs ou aucune : tronc commun)."""
    id: str
    aa: str
    nom: str = ""
    options: list[str] = Field(default_factory=list)
    heures_attribuees: float = 0
    etat: str = ""
    surplus_confirme: bool = False


class Attribution(Plain):
    groupe: str
    enseignant: str
    heures: float
    aa: str = ""            # depuis la version du 03/11 : code et intitulé de l'AA, redondants avec le groupe
    intitule: str = ""


class SurplusConfirme(Plain):
    groupe: str
    ecart: float = 0
    justification: str = ""


class AttributionFile(Plain):
    """attribution*.json — produit par le groupe « attribution » (lecture seule)."""
    format: str = ""
    version: int = 0
    genere_le: Optional[DateTime] = None
    enseignants: list[Enseignant] = Field(default_factory=list)
    aa: list[AA] = Field(default_factory=list)
    groupes: list[Groupe] = Field(default_factory=list)
    attributions: list[Attribution] = Field(default_factory=list)
    surplus_confirmes: list[SurplusConfirme] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_refs(self):
        codes = {a.code for a in self.aa}
        groupes = {g.id for g in self.groupes}
        for g in self.groupes:
            if g.aa not in codes:
                raise ValueError(f"le groupe {g.id} renvoie à l'AA inconnue {g.aa}")
        aa_of = {g.id: g.aa for g in self.groupes}
        emails = {e.email.lower() for e in self.enseignants}
        for a in self.attributions:
            if a.groupe not in groupes:
                raise ValueError(f"une attribution renvoie au groupe inconnu {a.groupe}")
            if a.aa and a.aa != aa_of[a.groupe]:
                raise ValueError(f"l'attribution du groupe {a.groupe} indique l'AA {a.aa} au lieu de {aa_of[a.groupe]}")
            if a.enseignant.lower() not in emails:
                raise ValueError(f"l'attribution du groupe {a.groupe} renvoie à l'enseignant inconnu {a.enseignant}")
        return self


# ---------------------------------------------------------------- nos fichiers
class Block(Model):
    """Une séance posée dans la grille : `span` créneaux consécutifs à partir de `slot_id`.
    `activity_id` = « groupe|email de l'enseignant ». `person_id` = email de l'enseignant."""
    id: str
    activity_id: str
    on: Date = Field(alias="date")
    slot_id: str
    span: int = Field(1, ge=1)
    person_id: str = ""
    room_id: str = ""
    material_id: str = ""


class PlanningFile(Model):
    """planning.json — sauvegarde du planning (usage interne uniquement)."""
    blocks: list[Block] = Field(default_factory=list)
    session_hours: dict[str, int] = Field(default_factory=dict)   # durée d'une séance choisie par activité
