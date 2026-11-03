# Planificateur d'activités

Application desktop (Python 3.12 + PySide6) pour construire le planning prévisionnel d'une filière à partir des
fichiers de disponibilité fournis par le groupe « disponibilités ». Pas de base de données : uniquement des fichiers JSON.

## Installation et lancement

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate    —    macOS/Linux : source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Tests de la logique : `python -m pytest`

## Utilisation

- **Planning** : choisissez **Bloc → Filière → Groupe** en haut. La colonne de gauche liste les cours de cette
  sélection. Glissez un cours sur un créneau : chaque case se colore en **vert**, **orange** ou **rouge**.
  On peut placer une seule séance ou la répéter chaque semaine.
- Un cours suivi par plusieurs filières (même groupe) n'est placé qu'une fois : la séance apparaît dans
  l'horaire de chacune de ses filières, et ses conflits y sont signalés aussi.
- Durée d'une séance : cliquez « séance 2 h » sur la carte pour passer à 4 h (deux créneaux consécutifs).
- La couleur reste celle du cours ; un problème ajoute un cadre orange ou rouge et ⚠.
- **Calque** : survolez le nom d'un enseignant ou d'un local dans une séance et appuyez sur **D** (Échap pour fermer).
- Glissez une séance ailleurs pour la déplacer, sur la colonne de gauche (ou ✕) pour la retirer ; cliquez-la pour
  choisir l'enseignant, le local et le matériel.
- **Affichage** : par défaut la grille est ajustée à la fenêtre (toutes les semaines et tous les jours visibles ;
  dans une petite case, seul le nom du cours s'affiche). Zoom : boutons − / + en haut à droite,
  Ctrl + molette, Ctrl + / Ctrl −. Bouton ⤢ ou Ctrl 0 : revenir à l'affichage ajusté.
- **Cours** : tableau des cours de la sélection. **Personnes / Locaux / Matériels** : consultation, tous blocs.
- **Conflits** : toutes les séances à problème, bouton « Corriger ».
- **Paramètres** : calendrier (lecture seule), import d'un fichier d'un autre groupe, ouvrir / enregistrer.
- **Exporter PDF** : horaire de la sélection. `Ctrl+S` enregistre `data/planning.json`.

## Structure

```
main.py                  point d'entrée
app/models.py            formats JSON des deux autres groupes et de notre sauvegarde (Pydantic)
app/store.py             calendrier, état, règles de vérification, aperçu, opérations
app/theme.py             couleurs + feuille de style Qt
app/ui/grid.py           grille du planning, blocs, cellules
app/ui/rail.py           colonne des activités avec jauges
app/ui/dialogs.py        pop-ups : bloc, nouvelle activité, export PDF
app/ui/pages.py          onglets
app/ui/dnd.py            glisser-déposer
app/main_window.py       fenêtre, barre d'onglets
data/                    fichiers d'exemple
tests/                   tests pytest
tools/                   génération des données de test
```

## Fichiers (dossier `data/`)

Notre application ne crée ni les cours, ni les filières, ni les enseignants, ni le calendrier : tout vient
des deux autres groupes. Nous plaçons les séances dans le temps et signalons les conflits.

| Fichier | Origine | Contenu |
|---|---|---|
| `dispo-export-AAAA-MM-JJ….json` | groupe « disponibilités » (lecture seule) | `calendar` (période, jours, `slotDuration`, pauses, congés), `slots`, `resources` (personnes, locaux, matériel) et leurs `exceptions` |
| `attribution….json` | groupe « attribution » (lecture seule) | `enseignants` (email), `aa` (cours), `groupes` (avec leurs `options` = filières), `attributions` (groupe · enseignant · heures) |
| `planning.json` | notre sauvegarde | `blocks[{id,activityId,date,slotId,span,personId,roomId,materialId}]`, `sessionHours` |

- S'il y a plusieurs fichiers d'un même groupe dans `data/`, le plus récent (d'après le nom) est utilisé.
- **Enseignants** : reliés entre les deux fichiers par leur **email** (`owner` dans l'export de disponibilités).
  Un enseignant absent de l'export est signalé (« n'a pas encore encodé ses disponibilités »).
- **Bloc** : 1er chiffre du code de l'AA (`2ZZ0301` → bloc 2) ; sinon le préfixe (`M2-GL` → M2).
- **Filières** : les `options` des groupes. Un groupe sans option est en **tronc commun** : il apparaît dans
  toutes les filières de son bloc (et dans l'entrée « Tronc commun »).
- **Ce qu'on place** : une AA pour un groupe, donnée par un enseignant (`activityId` = `groupe|email`).
  Un groupe à deux enseignants donne deux cartes, chacune avec ses heures.
- **Durée d'une séance** (2 h ou 4 h) : choisie par nous dans la carte du cours, enregistrée dans `planning.json`.

### Données de test

`data/sources/` contient les derniers fichiers reçus tels quels (les versions précédentes sont dans `data/sources/archives/`). `python tools/generer_donnees_test.py` fabrique à partir
d'eux les fichiers de `data/` : chaque groupe sans enseignant en reçoit un (deux à partir de 48 h), et l'export
de disponibilités reçoit une personne par enseignant (même email), indisponible une demi-journée par semaine.

## Règles de vérification (par séance, sur tous ses créneaux)

- Une ressource pose problème si elle est indisponible, ou déjà prise par une autre séance (de n'importe quel
  bloc ou filière).
- **Mêmes étudiants au même moment** : deux séances dont les groupes ont une filière en commun (ou dont l'un est
  en tronc commun), dans le même bloc. Pas de conflit entre deux groupes différents d'un même cours, ni entre
  deux enseignants d'un même groupe (co-enseignement).
- OK : tout est libre · Orange : au moins un problème · Rouge : aucune ressource associée n'est disponible
  (sans local choisi, un enseignant indisponible suffit). Le message cite uniquement les ressources en cause.
- Incomplet (pointillés) : pas de local ou pas d'enseignant.
- Refusé (rien n'est posé) : jour de congé, hors calendrier, séance qui dépasse la fin de journée
  ou qui occupe une pause.

## Exécutable standalone

```bash
pyinstaller --noconfirm --windowed --name Planificateur main.py
```

Copiez ensuite le dossier `data/` à côté de `dist/Planificateur/Planificateur.exe`.

## Prévu plus tard

Vue par niveau / classe.
