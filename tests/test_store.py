"""Tests de la logique (sans interface) : python -m pytest

Données : le vrai calendrier du groupe « disponibilités » (data/sources/) avec trois enseignants
ajoutés, et un petit fichier d'attribution au format du groupe « attribution ».
Semaine 0 = 12/10 → 16/10 (le calendrier commence le mercredi 14/10) ; lundi 19/10 = (1, 0).
"""
import json
from datetime import date
from pathlib import Path

import pytest

from app.store import TRONC, Store, find_dispo

SOURCES = Path(__file__).resolve().parent.parent / "data" / "sources"
A, B, C = "a.prof@exemple.be", "b.prof@exemple.be", "c.prof@exemple.be"
A201 = "cmv4bf60c000306icnb3zzxcb"
A101 = "cmv4bf60c000006icbd9q366x"

ATTRIBUTION = {
    "format": "attribution-aa", "version": 2, "genere_le": "2026-10-20T15:21:01",
    "enseignants": [
        {"id": A, "nom": "Prof A", "email": A, "total_heures": 48},
        {"id": B, "nom": "Prof B", "email": B, "total_heures": 84},
        {"id": C, "nom": "Prof C", "email": C, "total_heures": 60},   # absent de l'export
    ],
    "aa": [
        {"code": "2ZZ0301", "intitule": "Mathématiques 3", "heures_prevues": 24},
        {"code": "2IN0001", "intitule": "Algorithmique", "heures_prevues": 12},
        {"code": "2CH0001", "intitule": "Chimie organique", "heures_prevues": 24},
        {"code": "2ZZ9999", "intitule": "Cours non attribué", "heures_prevues": 12},
        {"code": "1ZZ0201", "intitule": "Mathématiques 1", "heures_prevues": 36},
        {"code": "M2-GL", "intitule": "Génie logiciel", "heures_prevues": 48},
    ],
    "groupes": [
        {"id": "2ZZ0301-G1", "aa": "2ZZ0301", "nom": "Groupe 1", "options": ["Chimie", "Informatique"]},
        {"id": "2IN0001-G1", "aa": "2IN0001", "nom": "Groupe 1", "options": ["Informatique"]},
        {"id": "2CH0001-G1", "aa": "2CH0001", "nom": "Groupe 1", "options": ["Chimie"]},
        {"id": "2ZZ9999-G1", "aa": "2ZZ9999", "nom": "Groupe 1", "options": []},
        {"id": "1ZZ0201-G1", "aa": "1ZZ0201", "nom": "Groupe 1", "options": []},
        {"id": "M2-GL-G1", "aa": "M2-GL", "nom": "Groupe 1", "options": ["Électronique"]},
        {"id": "M2-GL-G2", "aa": "M2-GL", "nom": "Groupe 2", "options": ["Informatique"]},
    ],
    "attributions": [
        {"groupe": "2ZZ0301-G1", "enseignant": A, "heures": 24},
        {"groupe": "2IN0001-G1", "enseignant": B, "heures": 12},
        {"groupe": "2CH0001-G1", "enseignant": B, "heures": 24},
        {"groupe": "1ZZ0201-G1", "enseignant": C, "heures": 36},
        {"groupe": "M2-GL-G1", "enseignant": A, "heures": 24},
        {"groupe": "M2-GL-G1", "enseignant": C, "heures": 24},
        {"groupe": "M2-GL-G2", "enseignant": B, "heures": 48},
    ],
    "surplus_confirmes": [],
}
MATH3, ALGO, CHIMIE = f"2ZZ0301-G1|{A}", f"2IN0001-G1|{B}", f"2CH0001-G1|{B}"
GL1_A, GL1_C, GL2_B, MATH1 = f"M2-GL-G1|{A}", f"M2-GL-G1|{C}", f"M2-GL-G2|{B}", f"1ZZ0201-G1|{C}"


def person(rid: str, name: str, email: str, unavailable: list[tuple[str, str]] = ()) -> dict:
    return {"id": rid, "type": "person", "name": name, "owner": email,
            "exceptions": [{"date": d, "slotId": s, "status": "unavailable"} for d, s in unavailable]}


@pytest.fixture
def s(tmp_path) -> Store:
    dispo = json.loads(find_dispo(SOURCES).read_text(encoding="utf-8"))
    dispo["resources"] += [person("p-a", "Prof A", A, [("2026-10-19", f"s{i}") for i in range(1, 5)]),
                           person("p-b", "Prof B", B)]
    (tmp_path / "dispo-export-2026-11-03.json").write_text(json.dumps(dispo), encoding="utf-8")
    (tmp_path / "attribution_planification.json").write_text(json.dumps(ATTRIBUTION), encoding="utf-8")
    st = Store()
    reports = st.load_folder(tmp_path)
    assert all(r.ok for r in reports), [r.detail for r in reports if not r.ok]
    return st


def test_blocs_filieres_et_groupes_viennent_de_l_attribution(s):
    assert s.blocs() == ["1", "2", "M2"]
    assert s.filieres("2") == [TRONC, "Chimie", "Informatique"]
    assert s.filieres("1") == [TRONC]
    s.set_view(bloc="M2", filiere="Informatique")
    assert [a.id for a in s.view_activities()] == [GL2_B]
    s.set_view(bloc="2", filiere="Informatique")
    names = {a.name for a in s.view_activities()}
    assert names == {"Mathématiques 3", "Algorithmique", "Cours non attribué"}   # + tronc commun du bloc


def test_une_activite_par_enseignant(s):
    assert s.activity(GL1_A).hours == 24 and s.activity(GL1_C).hours == 24
    non_attribue = s.activity("2ZZ9999-G1")
    assert non_attribue.person_id == "" and non_attribue.hours == 12


def test_enseignant_relie_par_email(s):
    assert s.name(A) == "Prof A"
    assert s.resource(A).in_export
    assert not s.resource(C).in_export                          # connu seulement par l'attribution
    assert s.is_unavailable(A, 1, 0, 0)                          # lundi 19/10


def test_cours_partage_apparait_dans_toutes_ses_filieres(s):
    s.set_view(bloc="2", filiere="Informatique")
    b = s.place_new(MATH3, 0, 2, 0)
    assert s.in_view(b)
    s.set_view(filiere="Chimie")
    assert s.in_view(b)                                          # même séance, vue depuis Chimie
    s.set_view(bloc="M2", filiere="Électronique")
    assert not s.in_view(b)


def test_conflit_signale_depuis_l_autre_filiere(s):
    s.place_new(MATH3, 0, 2, 0)                                  # Chimie + Informatique, mercredi 08:00
    b = s.place_new(CHIMIE, 0, 2, 0)                             # Chimie seulement, même moment
    chk = s.check(b)
    assert chk.status == "orange"
    assert "Les étudiants (Chimie) ont déjà « Mathématiques 3 » à ce moment." in chk.lines
    s.set_view(bloc="2", filiere="Chimie")
    assert b in s.conflicts() and s.in_view(b)


def test_pas_de_conflit_entre_groupes_differents_du_meme_cours(s):
    s.place_new(GL1_A, 0, 2, 0)
    b = s.place_new(GL2_B, 0, 2, 0)
    assert not any("Les étudiants" in l for l in s.check(b).lines)


def test_co_enseignement_dans_le_meme_groupe(s):
    s.place_new(GL1_A, 0, 2, 0)
    b = s.place_new(GL1_C, 0, 2, 0)
    assert not any("Les étudiants" in l for l in s.check(b).lines)


def test_enseignant_indisponible_et_message_court(s):
    b = s.place_new(MATH3, 1, 0, 0)
    s.set_block_resource(b.id, "room_id", A201)                  # A.201 aussi indisponible le 19/10
    chk = s.check(b)
    assert chk.status == "rouge"
    assert chk.lines == ["Prof A n'est pas disponible.", "A.201 n'est pas disponible."]


def test_enseignant_sans_disponibilites_encodees(s):
    s.set_view(bloc="1", filiere=TRONC)
    b = s.place_new(MATH1, 0, 2, 0)
    assert "Prof C n'a pas encore encodé ses disponibilités." in s.check(b).lines


def test_seance_de_4h_et_pause(s):
    s.set_session_hours(MATH3, 4)
    assert s.place_new(MATH3, 0, 2, 1) is None                   # 10:30 → 15:30 traverse la pause
    b = s.place_new(MATH3, 0, 2, 0)
    assert b.span == 2 and s.remaining_hours(s.activity(MATH3)) == 20


def test_conge_hors_calendrier_et_apercu(s):
    assert s.place_new(MATH3, 4, 0, 0) is None                   # 09/11 congé
    assert s.place_new(MATH3, 0, 0, 0) is None                   # 12/10 avant le début
    assert s.preview("new", MATH3, 0, 0, 2, 0) == "ok"
    assert s.preview("new", MATH3, 0, 1, 0, 0) == "rouge"        # Prof A, seule ressource, indisponible
    assert s.blocks == []


def test_repetition_chaque_semaine(s):
    n = s.place_repeated(ALGO, 0, 2, 0)                          # 12 h = 6 séances de 2 h
    assert n == 6 and s.remaining_hours(s.activity(ALGO)) == 0


def test_etalement_avec_un_seul_choix_de_local(s):
    plan = s.repeat_plan(ALGO, 0, 2, 0)                          # mercredis 08:00, congés sautés
    assert [w for w, _ in plan] == [0, 1, 2, 3, 6, 7]
    assert s.room_free_weeks(A201, plan, 2, 0) == 5              # A.201 indisponible le 14/10
    assert s.place_repeated(ALGO, 0, 2, 0, room_id=A201) == 6
    assert all(b.room_id == A201 for b in s.blocks)
    assert sum(1 for b in s.blocks if s.check(b).is_conflict) == 1
    assert s.blocks == s.sessions_of(s.blocks[0].id)


def test_changer_le_local_de_tout_l_etalement(s):
    s.place_repeated(ALGO, 0, 2, 0, room_id=A201)
    first, second = s.blocks[0], s.blocks[1]
    s.set_block_resource(second.id, "room_id", A101)             # une seule séance
    assert first.room_id == A201 and second.room_id == A101
    s.set_block_resource(first.id, "room_id", A101, all_sessions=True)
    assert all(b.room_id == A101 for b in s.blocks)
    assert s.conflicts() == []


def test_deplacer_et_retirer(s):
    s.set_session_hours(MATH3, 4)
    b = s.place_new(MATH3, 0, 2, 0)
    assert s.preview("move", b.id, 1, 0, 3, 3) == "ok"          # 2e partie lâchée à 16:00 → début 13:30
    s.move_block(b.id, 0, 3, 2)
    assert b.on == date(2026, 10, 15) and b.slot_id == "s3"
    s.remove_block(b.id)
    assert s.remaining_hours(s.activity(MATH3)) == 24


def test_sauvegarde_et_rechargement(s, tmp_path):
    s.set_session_hours(MATH3, 4)
    s.place_new(MATH3, 0, 2, 0)
    path = s.save(tmp_path / "planning.json")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["blocks"][0]["activityId"] == MATH3 and saved["blocks"][0]["slotId"] == "s1"
    s2 = Store()
    s2.load_folder(tmp_path)
    assert len(s2.blocks) == 1 and s2.blocks[0].span == 2
    assert s2.session_hours(s2.activity(MATH3)) == 4
