"""Grille du planning : semaines en colonnes, jours et créneaux en lignes."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal, QEvent, QRect

from PySide6.QtGui import (
    QBrush, QColor, QPainter, QPen,
    QShortcut, QKeySequence
)

from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame,
    QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QDialog, QRadioButton,
    QButtonGroup, QToolButton, QVBoxLayout,
    QGraphicsDropShadowEffect, QMessageBox, QRubberBand, QWidget
)

from .. import theme
from ..store import VISIBLE_WEEKS
from . import dnd
from .common import ElidedLabel


HEAD_CSS = "background: #f6f8fb; border-bottom: 1px solid #dfe5ec;"

OVERLAY_HINT = (
    "Survolez un nom et appuyez sur D "
    "pour voir ses disponibilités."
)

PREVIEW_FILL = {
    "ok": "#e3f6e9",
    "orange": "#fff1dc",
    "rouge": "#ffe3e4"
}

OVERLAY_FILL = {
    "libre": "#e3f6e9",
    "pris": "#fff1dc",
    "indisponible": "#ffe3e4"
}

OVERLAY_LINE = {
    "libre": "ok",
    "pris": "orange",
    "indisponible": "rouge"
}


def resource_label(store, rid: str, placeholder: str):

    lab = ElidedLabel(store.name(rid) or placeholder)
    lab.setProperty("rid", rid)
    lab.setAttribute(Qt.WidgetAttribute.WA_Hover)
    lab.setObjectName("ResName")

    return lab


# =========================================================
# CARTE D'UNE SEANCE
# =========================================================

class BlockCard(QFrame):

    clicked = Signal(str)
    selection_requested = Signal(str)
    remove_requested = Signal(str)

    def __init__(
        self, store, block, part: int,
        editable: bool, resource_kind: str = "",
        parent=None
    ):

        super().__init__(parent)

        self.block_id = block.id
        self.person_id = block.person_id
        self.part = part
        self.editable = editable
        self._press = None
        self._selected = False

        self.setObjectName("BlockCard")

        chk = store.check(block)
        act = store.activity(block.activity_id)
        fill, line = store.colors(act)

        warn = editable and chk.is_conflict

        if warn:
            border = (
                f"2px solid "
                f"{theme.STATUS[chk.status]['border']}"
            )

        elif editable and chk.status == "incomplet":
            border = "1px dashed #8a98a8"

        else:
            border = "1px solid transparent"

        self.setStyleSheet(
            f"""
            #BlockCard {{
                background: {fill};
                border: {border};
                border-left: 4px solid {line};
                border-radius: 5px;
            }}

            QLabel {{
                background: transparent;
                border: none;
            }}
            """
        )

        # Je conserve le style original du cours.
        self._normal_style = self.styleSheet()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 3, 4, 4)
        lay.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(4)

        if warn:

            icon = QLabel("⚠")

            icon.setStyleSheet(
                f"color: {theme.STATUS[chk.status]['border']};"
                "font-weight: 700; font-size: 12px;"
            )

            top.addWidget(icon)

        # Je crée un indicateur pour la sélection.
        self.selection_icon = QLabel("✓")

        self.selection_icon.setStyleSheet("""
            background: #2563eb;
            color: white;
            border-radius: 7px;
            font-weight: 700;
            font-size: 10px;
        """)

        self.selection_icon.setFixedSize(14, 14)

        self.selection_icon.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.selection_icon.hide()

        top.addWidget(self.selection_icon)

        title = ElidedLabel(act.name if act else "?")

        title.setStyleSheet(
            "font-weight: 600; font-size: 12px;"
        )

        top.addWidget(title, 1)

        if block.span > 1:

            tag = QLabel(f"{part + 1}/{block.span}")

            tag.setStyleSheet(
                "color: #4a5a6b; font-size: 10px;"
            )

            tag.setToolTip(
                f"Séance de {block.span} créneaux consécutifs"
            )

            top.addWidget(tag)

        self.close_btn = QToolButton()

        self.close_btn.setText("✕")
        self.close_btn.setFixedSize(18, 18)

        self.close_btn.setToolTip(
            "Retirer cette séance du planning"
        )

        self.close_btn.setCursor(
            Qt.CursorShape.PointingHandCursor
        )

        self.close_btn.setStyleSheet("""
            QToolButton {
                background: #ffffff;
                border: none;
                border-radius: 4px;
                font-size: 10px;
            }

            QToolButton:hover {
                background: #ffe9ea;
                color: #c92a2a;
            }
        """)

        self.close_btn.hide()

        self.close_btn.clicked.connect(
            lambda: self.remove_requested.emit(self.block_id)
        )

        top.addWidget(self.close_btn)

        lay.addLayout(top)

        sub = QHBoxLayout()
        sub.setSpacing(3)

        self._sub = []

        if resource_kind == "personne":

            names = [
                resource_label(
                    store, block.room_id,
                    "Local à choisir"
                )
            ]

        elif resource_kind in ("local", "materiel"):

            names = [
                resource_label(
                    store, block.person_id,
                    "Enseignant à choisir"
                )
            ]

        else:

            names = [
                resource_label(
                    store, block.room_id, "Local ?"
                ),

                resource_label(
                    store, block.person_id, "Enseignant ?"
                )
            ]

        for i, n in enumerate(names):

            n.setStyleSheet("""
                QLabel {
                    font-size: 11px;
                    color: #4a5a6b;
                }

                QLabel:hover {
                    color: #2563eb;
                }
            """)

            if i:

                dot = QLabel("·")

                dot.setStyleSheet(
                    "font-size: 11px; color: #4a5a6b;"
                )

                sub.addWidget(dot)
                self._sub.append(dot)

            sub.addWidget(n, 1)
            self._sub.append(n)

        lay.addLayout(sub)

        tip = [store.audience_of(block)]

        if editable:
            tip += list(chk.lines)

        tip.append(OVERLAY_HINT)

        if editable:
            tip.append("Ctrl + clic : sélectionner la séance.")

        self.setToolTip("\n".join(tip))

        self.setMinimumHeight(18)

        if editable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)


    def set_selected(self, selected):

        # Je mets en évidence les séances sélectionnées.
        self._selected = selected

        self.selection_icon.setVisible(selected)

        if selected:

            self.setStyleSheet(
                self._normal_style +
                """
                #BlockCard {
                    background: #dbeafe;
                    border: 2px solid #2563eb;
                    border-left: 4px solid #1d4ed8;
                    border-radius: 6px;
                }
                """
            )

        else:

            self.setStyleSheet(self._normal_style)


    def set_full(self, full: bool):

        for w in self._sub:
            w.setVisible(full)


    def enterEvent(self, e):

        if self.editable:
            self.close_btn.show()

        super().enterEvent(e)


    def leaveEvent(self, e):

        self.close_btn.hide()

        super().leaveEvent(e)


    def mousePressEvent(self, e):

        if e.button() == Qt.MouseButton.LeftButton:

            # Ctrl + clic permet de sélectionner plusieurs cours.
            if (
                self.editable
                and e.modifiers()
                & Qt.KeyboardModifier.ControlModifier
            ):

                self._press = None

                self.selection_requested.emit(self.block_id)

                e.accept()

                return

            self._press = e.position().toPoint()

        super().mousePressEvent(e)


    def mouseMoveEvent(self, e):

        if (
            self.editable
            and self._press is not None
            and e.buttons() & Qt.MouseButton.LeftButton
            and (
                e.position().toPoint() - self._press
            ).manhattanLength() >= QApplication.startDragDistance()
        ):

            self._press = None

            self.close_btn.hide()

            dnd.start_drag(
                self, "move", self.block_id, self.part
            )

            return

        super().mouseMoveEvent(e)


    def mouseReleaseEvent(self, e):

        if (
            e.button() == Qt.MouseButton.LeftButton
            and self._press is not None
        ):

            self._press = None

            if self.editable:
                self.clicked.emit(self.block_id)

            return

        super().mouseReleaseEvent(e)


# =========================================================
# CELLULE DU PLANNING
# =========================================================

class Cell(QFrame):

    dropped = Signal(str, str, int, int, int, int)

    drag_hover = Signal(object, bool)

    def __init__(
        self, editable: bool,
        first_row: bool, parent=None
    ):

        super().__init__(parent)

        self.editable = editable
        self.first_row = first_row

        self.week = self.day = self.slot = 0

        self.mode = "ouvert"
        self.unavailable = False
        self.preview = None
        self.overlay = None
        self.hover = False

        self.cards = []

        self.lay = QVBoxLayout(self)

        self.lay.setContentsMargins(3, 3, 3, 3)
        self.lay.setSpacing(2)

        self.note = QLabel()

        self.note.setStyleSheet("""
            color: #6b7a8b;
            font-size: 11px;
            font-style: italic;
            background: transparent;
        """)

        self.note.setWordWrap(True)
        self.note.hide()

        self.lay.addWidget(self.note)
        self.lay.addStretch(1)


    def configure(
        self, week, day, slot,
        mode, unavailable, note=""
    ):

        self.week = week
        self.day = day
        self.slot = slot

        self.mode = mode
        self.unavailable = unavailable

        self.setAcceptDrops(
            self.editable and mode == "ouvert"
        )

        self.set_note(note)
        self.update()


    def set_note(self, text):

        self.note.setText(text)
        self.note.setVisible(bool(text))


    def set_preview(self, status):

        if status != self.preview:

            self.preview = status
            self.update()


    def set_hover(self, on):

        if on != self.hover:

            self.hover = on
            self.update()


    def clear_cards(self):

        for c in self.cards:

            self.lay.removeWidget(c)

            c.hide()
            c.deleteLater()

        self.cards = []


    def add_card(self, card):

        self.lay.insertWidget(
            self.lay.count() - 1, card
        )

        self.cards.append(card)

        self._fit_cards()


    def _fit_cards(self):

        if self.cards:

            free = (
                self.height()
                - 6
                - 2 * (len(self.cards) - 1)
                - (
                    self.note.height()
                    if self.note.isVisible()
                    else 0
                )
            )

            full = free / len(self.cards) >= 36

            for c in self.cards:
                c.set_full(full)


    def resizeEvent(self, e):

        super().resizeEvent(e)

        self._fit_cards()


    def dragEnterEvent(self, e):

        if dnd.decode(e.mimeData()):

            e.acceptProposedAction()

            self.drag_hover.emit(self, True)


    def dragMoveEvent(self, e):

        if dnd.decode(e.mimeData()):

            e.acceptProposedAction()


    def dragLeaveEvent(self, e):

        self.drag_hover.emit(self, False)


    def dropEvent(self, e):

        self.drag_hover.emit(self, False)

        data = dnd.decode(e.mimeData())

        if data:

            e.acceptProposedAction()

            self.dropped.emit(
                data[0], data[1], data[2],
                self.week, self.day, self.slot
            )


    def paintEvent(self, e):

        p = QPainter(self)

        r = self.rect()

        hatch = QBrush(
            QColor("#d9dfe7"),
            Qt.BrushStyle.BDiagPattern
        )

        if self.mode == "vide":

            p.fillRect(r, QColor("#f6f8fb"))

        elif self.mode == "hors":

            p.fillRect(r, QColor("#f3f5f8"))

        elif self.mode == "conge":

            p.fillRect(r, QColor("#f1f3f6"))
            p.fillRect(r, hatch)

        elif self.preview:

            p.fillRect(
                r, QColor(PREVIEW_FILL[self.preview])
            )

        elif self.overlay:

            p.fillRect(
                r, QColor(OVERLAY_FILL[self.overlay])
            )

            if self.overlay == "indisponible":

                p.fillRect(
                    r,
                    QBrush(
                        QColor("#f3b3b5"),
                        Qt.BrushStyle.BDiagPattern
                    )
                )

        elif self.unavailable:

            p.fillRect(r, QColor("#f1f3f6"))
            p.fillRect(r, hatch)

        else:

            p.fillRect(r, QColor("#ffffff"))

        p.setPen(
            QColor(
                theme.LINE_DAY
                if self.first_row
                else theme.LINE_SOFT
            )
        )

        p.drawLine(r.topLeft(), r.topRight())

        p.setPen(QColor(theme.LINE_SOFT))

        p.drawLine(r.topLeft(), r.bottomLeft())

        if self.preview and self.mode == "ouvert":

            p.setPen(
                QPen(
                    QColor(
                        theme.STATUS[self.preview]["border"]
                    ),
                    1
                )
            )

            p.drawRect(r.adjusted(1, 1, -2, -2))

        if self.hover:

            p.setPen(QPen(QColor(theme.ACCENT), 3))

            p.drawRect(r.adjusted(1, 1, -2, -2))


# =========================================================
# FENETRE DE PLANIFICATION D'UNE SEANCE
# =========================================================

class PlacementDialog(QDialog):

    def __init__(self, store, act, w, d, s, parent=None):

        super().__init__(parent)

        self.store = store
        self.act = act
        self.w = w
        self.d = d
        self.s = s

        span = store.session_span(act)

        nom_cours = act.name

        jour = (
            f"{store.day_name(d)} "
            f"{store.date_of(w, d):%d/%m}"
        )

        horaire = store.time_label(s, span)

        self.plan = store.repeat_plan(act.id, w, d, s)

        self.room_id = ""
        self.choix = "une_fois"

        self.setWindowTitle("Planifier une séance")
        self.setFixedWidth(500)
        self.setObjectName("PlacementDialog")

        self.setStyleSheet("""
            QDialog#PlacementDialog {
                background-color: #ffffff;
            }

            QLabel {
                background: transparent;
                color: #1e293b;
            }

            QPushButton {
                border: none;
                border-radius: 9px;
                padding: 12px 18px;
                font-size: 13px;
                font-weight: 600;
            }

            QPushButton#CancelButton {
                background-color: #eef2f7;
                color: #475569;
            }

            QPushButton#CancelButton:hover {
                background-color: #e2e8f0;
            }

            QPushButton#ConfirmButton {
                background-color: #315edb;
                color: white;
            }

            QPushButton#ConfirmButton:hover {
                background-color: #244fc0;
            }

            QPushButton#ChoiceCard {
                text-align: left;
                border: 2px solid #e0e6ef;
                border-radius: 12px;
                background-color: white;
                color: #1e293b;
                padding: 15px;
                font-size: 13px;
            }

            QPushButton#ChoiceCard:checked {
                background-color: #eef3ff;
                border: 2px solid #4468e9;
            }

            QPushButton#ChoiceCard:hover {
                border: 2px solid #92aaf5;
            }
        """)

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Je crée l'en-tête de la fenêtre.
        header = QFrame()

        header.setStyleSheet(
            "background-color: #182b50;"
        )

        header_layout = QVBoxLayout(header)

        header_layout.setContentsMargins(26, 18, 26, 18)
        header_layout.setSpacing(6)

        titre = QLabel("Planifier une séance")

        titre.setStyleSheet(
            "color: white; font-size: 21px; font-weight: 700;"
        )

        header_layout.addWidget(titre)

        sous_titre = QLabel(
            "Personnalisez la fréquence de votre cours"
        )

        sous_titre.setStyleSheet(
            "color: #c8d5e9; font-size: 12px;"
        )

        header_layout.addWidget(sous_titre)

        layout.addWidget(header)

        contenu = QFrame()

        contenu.setStyleSheet(
            "QFrame { background-color: white; }"
        )

        corps = QVBoxLayout(contenu)

        corps.setContentsMargins(26, 18, 26, 20)
        corps.setSpacing(12)

        # Je crée une carte avec les informations du cours.
        info = QFrame()

        info.setObjectName("CourseInfo")

        info.setStyleSheet("""
            QFrame#CourseInfo {
                background-color: #f3f6fb;
                border-radius: 12px;
            }
        """)

        info_layout = QVBoxLayout(info)

        info_layout.setContentsMargins(16, 15, 16, 15)
        info_layout.setSpacing(9)

        nom = QLabel("📘  " + nom_cours)

        nom.setWordWrap(True)

        nom.setStyleSheet(
            "font-size: 15px; font-weight: 700; color: #172b4d;"
        )

        info_layout.addWidget(nom)

        horaire_label = QLabel(
            f"📅  {jour}          ◷  {horaire}"
        )

        horaire_label.setStyleSheet(
            "font-size: 12px; color: #64748b;"
        )

        info_layout.addWidget(horaire_label)

        corps.addWidget(info)

        label = QLabel("Fréquence du cours")

        label.setStyleSheet(
            "font-size: 14px; font-weight: 700; color: #172b4d;"
        )

        corps.addWidget(label)

        # Je conserve les deux possibilités de planification.
        self.option_unique = QPushButton(
            "◉   Une seule séance\n"
            "       Uniquement la semaine sélectionnée"
        )

        self.option_unique.setObjectName("ChoiceCard")
        self.option_unique.setCheckable(True)
        self.option_unique.setChecked(True)
        self.option_unique.setMinimumHeight(66)

        weeks = [w + 1 for w, _ in self.plan]

        detail = (
            f"{len(weeks)} séances, "
            f"semaines {weeks[0]} à {weeks[-1]}"
            if weeks
            else "aucune semaine possible"
        )

        self.option_repetition = QPushButton(
            "◷   Chaque semaine\n"
            f"       Même jour et même horaire · {detail}"
        )

        self.option_repetition.setObjectName("ChoiceCard")
        self.option_repetition.setCheckable(True)
        self.option_repetition.setMinimumHeight(66)
        self.option_repetition.setEnabled(bool(self.plan))

        groupe = QButtonGroup(self)

        groupe.setExclusive(True)

        groupe.addButton(self.option_unique)
        groupe.addButton(self.option_repetition)

        corps.addWidget(self.option_unique)
        corps.addWidget(self.option_repetition)

        # Je conserve le choix du local.
        titre_local = QLabel("Local")

        titre_local.setStyleSheet(
            "font-size: 14px; font-weight: 700; color: #172b4d;"
        )

        corps.addWidget(titre_local)

        self.local = QComboBox()

        self.local.setMinimumHeight(34)

        corps.addWidget(self.local)

        self.local_info = QLabel()

        self.local_info.setWordWrap(True)

        self.local_info.setStyleSheet(
            "font-size: 12px; color: #64748b;"
        )

        corps.addWidget(self.local_info)

        groupe.buttonToggled.connect(
            lambda *_: self._fill_rooms()
        )

        self._fill_rooms()

        boutons = QHBoxLayout()

        boutons.setSpacing(10)

        annuler = QPushButton("Annuler")

        annuler.setObjectName("CancelButton")

        annuler.clicked.connect(self.reject)

        confirmer = QPushButton("Confirmer  →")

        confirmer.setObjectName("ConfirmButton")

        confirmer.clicked.connect(self.valider)

        confirmer.setDefault(True)

        boutons.addStretch()

        boutons.addWidget(annuler)
        boutons.addWidget(confirmer)

        corps.addSpacing(6)

        corps.addLayout(boutons)

        layout.addWidget(contenu)


    def _fill_rooms(self):

        st = self.store

        repeat = self.option_repetition.isChecked()

        plan = (
            self.plan
            if repeat
            else [(self.w, st.session_span(self.act))]
        )

        current = (
            self.local.currentData()
            if self.local.count()
            else ""
        )

        rows = [
            (
                st.room_free_weeks(
                    r.key, plan, self.d, self.s
                ),
                r
            )
            for r in st.resources["local"]
        ]

        rows.sort(
            key=lambda x: (-x[0], x[1].name.lower())
        )

        self.local.blockSignals(True)

        self.local.clear()

        self.local.addItem("— choisir plus tard —", "")

        for free, r in rows:

            if repeat:

                state = (
                    "libre toutes les semaines"
                    if free == len(plan)
                    else f"libre {free} semaines sur {len(plan)}"
                )

            else:

                state = (
                    "libre"
                    if free
                    else "occupé ou indisponible"
                )

            self.local.addItem(
                f"{r.name} — {state}", r.key
            )

            color = (
                "#1d7a43"
                if free == len(plan)
                else "#a15c00"
                if free
                else "#b42323"
            )

            self.local.setItemData(
                self.local.count() - 1,
                QColor(color),
                Qt.ItemDataRole.ForegroundRole
            )

        self.local.setCurrentIndex(
            max(0, self.local.findData(current))
        )

        self.local.blockSignals(False)

        self.local_info.setText(
            "Le local choisi sera utilisé pour toutes les séances "
            "de l'étalement ; vous pourrez le changer ensuite "
            "dans la pop-up d'une séance."
            if repeat
            else "Vous pourrez le changer ensuite "
                 "dans la pop-up de la séance."
        )


    def showEvent(self, e):

        super().showEvent(e)

        screen = (
            self.parentWidget() or self
        ).screen().availableGeometry()

        self.setMaximumHeight(screen.height() - 40)

        self.adjustSize()

        ref = (
            self.parentWidget().frameGeometry()
            if self.parentWidget()
            else screen
        )

        geo = self.frameGeometry()

        geo.moveCenter(ref.center())

        geo.moveTop(
            max(
                screen.top() + 20,
                min(
                    geo.top(),
                    screen.bottom() - geo.height() - 20
                )
            )
        )

        geo.moveLeft(
            max(
                screen.left(),
                min(
                    geo.left(),
                    screen.right() - geo.width()
                )
            )
        )

        self.move(geo.topLeft())


    def valider(self):

        if self.option_repetition.isChecked():

            self.choix = "repetition"

        else:

            self.choix = "une_fois"

        self.room_id = self.local.currentData() or ""

        self.accept()


# =========================================================
# GRILLE PRINCIPALE DU PLANNING
# =========================================================

class PlanningGrid(QFrame):

    block_clicked = Signal(str)
    zoom_changed = Signal()

    CELL_W = 110
    CELL_H = 52

    FIT_W = 40
    FIT_H = 20

    ZOOM_MIN = 0.5
    ZOOM_MAX = 2.0
    ZOOM_STEP = 0.1

    def __init__(self, store, editable=True, parent=None):

        super().__init__(parent)

        self.setObjectName("Card")

        self.store = store
        self.editable = editable

        self.zoom = None
        self._fit_zoom = 0.0

        self.resource_id = None
        self.overlay_id = None

        self._drag = None
        self._shape = None

        self.cells = {}
        self.heads = []
        self.corner = None

        # Je mémorise les séances sélectionnées.
        self.selected_ids = set()

        self._moving_group = False

        self._selection_view = None

        self.grid = QGridLayout(self)

        self.grid.setContentsMargins(1, 1, 1, 1)
        self.grid.setSpacing(0)

        store.changed.connect(self.refresh)
        store.offset_changed.connect(self.refresh)

        if editable:

            self.setFocusPolicy(
                Qt.FocusPolicy.StrongFocus
            )

            dnd.hub.started.connect(self._drag_started)
            dnd.hub.finished.connect(self._drag_finished)

            # Je crée la nouvelle barre d'actions.
            self._create_selection_bar()

            # Échap permet d'annuler la sélection.
            self._escape = QShortcut(
                QKeySequence("Escape"), self
            )

            self._escape.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )

            self._escape.activated.connect(
                self._clear_selection
            )

            # Suppr permet de supprimer les séances sélectionnées.
            self._delete_shortcut = QShortcut(
                QKeySequence("Delete"), self
            )

            self._delete_shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )

            self._delete_shortcut.activated.connect(
                self._delete_selection
            )

        self.refresh()

        # Je mémorise le début de la sélection.
        self._rectangle_start = None

        # Je mémorise les séances sélectionnées
        # avant de dessiner le rectangle.
        self._selection_initiale = set()

        # Je vérifie si une sélection est en cours.
        self._rectangle_active = False

        self._rubber_band = None

        if self.editable:

            # Je crée le rectangle de sélection.
            self._rubber_band = QRubberBand(
                QRubberBand.Shape.Rectangle,
                self
            )

            self._rubber_band.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents
            )

            self._rubber_band.hide()

            # Je détecte les actions de la souris
            # sur les cellules et les cartes du planning.
            QApplication.instance().installEventFilter(self)

            # Ctrl + A permet de sélectionner
            # toutes les séances visibles.
            self._select_all_shortcut = QShortcut(
                QKeySequence("Ctrl+A"),
                self
            )

            self._select_all_shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )

            self._select_all_shortcut.activated.connect(
                self._select_all_sessions
            )

            # J'explique les raccourcis à l'utilisateur.
            self.setToolTip(
                "Shift + glisser : sélection par rectangle\n"
                "Ctrl + clic : ajouter ou retirer une séance\n"
                "Ctrl + A : sélectionner toutes les séances\n"
                "Suppr : supprimer la sélection\n"
                "Échap : annuler la sélection"
            )



    def _is_planning_widget(self, widget):

        if widget is self:
            return True

        # Je vérifie si le widget appartient à la grille.
        if not isinstance(widget, QWidget):
            return False

        # Je ne sélectionne pas les séances lorsque
        # l'utilisateur clique sur la barre d'actions.
        if hasattr(self, "bar"):

            if widget is self.bar:
                return False

            if self.bar.isAncestorOf(widget):
                return False

        return self.isAncestorOf(widget)


    # =====================================================
    # JE DETECTE LES ACTIONS DE LA SOURIS
    # =====================================================

    def eventFilter(self, obj, event):

        # Je conserve le fonctionnement des vues
        # qui ne sont pas modifiables.
        if not getattr(self, "editable", False) or not hasattr(self, "_rectangle_active"):
            return super().eventFilter(obj, event)

        if not self.isVisible():
            return super().eventFilter(obj, event)

        event_type = event.type()

        # Je traite le déplacement collectif avant la sélection.
        if self._moving_group and not self._rectangle_active:
            if QApplication.activeModalWidget() is None:
                if event_type == QEvent.Type.MouseMove:
                    self._preview_group_destination(self._destination_cell(obj))
                elif event_type == QEvent.Type.MouseButtonPress:
                    if (event.button() == Qt.MouseButton.LeftButton
                            and not event.modifiers()):
                        cell = self._destination_cell(obj)
                        if cell is not None:
                            self._confirm_group_destination(cell)
                            return True
                elif event_type == QEvent.Type.KeyPress:
                    if event.key() == Qt.Key.Key_Escape:
                        self._clear_selection()
                        return True

        # -------------------------------------------------
        # DEBUT DE LA SELECTION
        # -------------------------------------------------

        if event_type == QEvent.Type.MouseButtonPress:

            if (
                event.button() == Qt.MouseButton.LeftButton
                and event.modifiers()
                & Qt.KeyboardModifier.ShiftModifier
                and self._is_planning_widget(obj)
                and QApplication.activeModalWidget() is None
            ):

                # Je récupère la position de la souris
                # dans les coordonnées du planning.
                position = self.mapFromGlobal(
                    event.globalPosition().toPoint()
                )

                # Je démarre la sélection par rectangle.
                self._start_rectangle(
                    position,
                    event.modifiers()
                )

                event.accept()

                return True

        # -------------------------------------------------
        # AGRANDISSEMENT DU RECTANGLE
        # -------------------------------------------------

        elif event_type == QEvent.Type.MouseMove:

            if self._rectangle_active:

                position = self.mapFromGlobal(
                    event.globalPosition().toPoint()
                )

                self._update_rectangle(position)

                event.accept()

                return True

        # -------------------------------------------------
        # FIN DE LA SELECTION
        # -------------------------------------------------

        elif event_type == QEvent.Type.MouseButtonRelease:

            if (
                self._rectangle_active
                and event.button()
                == Qt.MouseButton.LeftButton
            ):

                position = self.mapFromGlobal(
                    event.globalPosition().toPoint()
                )

                self._update_rectangle(position)

                self._finish_rectangle()

                event.accept()

                return True

        # -------------------------------------------------
        # ANNULATION AVEC LA TOUCHE ECHAP
        # -------------------------------------------------

        elif event_type == QEvent.Type.KeyPress:

            if (
                self._rectangle_active
                and event.key() == Qt.Key.Key_Escape
            ):

                self._finish_rectangle()

                self._clear_selection()

                event.accept()

                return True

        return super().eventFilter(obj, event)


    # =====================================================
    # DEBUT DU RECTANGLE DE SELECTION
    # =====================================================

    def _start_rectangle(self, position, modifiers):

        self.setFocus()

        # Je mémorise le point de départ.
        self._rectangle_start = position

        self._rectangle_active = True

        if self._moving_group:
            self._reset_group_preview()
        self._moving_group = False

        # Ctrl + Shift permet de conserver
        # la sélection précédente.
        if modifiers & Qt.KeyboardModifier.ControlModifier:

            self._selection_initiale = set(
                self.selected_ids
            )

        else:

            # Shift seul crée une nouvelle sélection.
            self._selection_initiale = set()

            self.selected_ids.clear()

        # Je crée un rectangle vide au départ.
        self._rubber_band.setGeometry(
            QRect(position, position)
        )

        # Je cache la barre pendant la sélection
        # pour ne pas masquer les cours.
        self.bar.hide()

        # Je change le curseur de la souris.
        self.setCursor(
            Qt.CursorShape.CrossCursor
        )

        # Je garde le contrôle de la souris
        # pendant le dessin du rectangle.
        self.grabMouse()

        self._rubber_band.show()

        self._rubber_band.raise_()


    # =====================================================
    # MISE A JOUR DU RECTANGLE
    # =====================================================

    def _update_rectangle(self, position):

        if self._rectangle_start is None:
            return

        # Je calcule la taille du rectangle.
        rectangle = QRect(
            self._rectangle_start,
            position
        ).normalized()

        # Je limite le rectangle à la grille.
        rectangle = rectangle.intersected(
            self.rect()
        )

        # J'affiche le rectangle pendant
        # le déplacement de la souris.
        self._rubber_band.setGeometry(rectangle)

        self._rubber_band.raise_()

        # Je conserve la sélection précédente
        # uniquement si Ctrl + Shift est utilisé.
        selection = set(
            self._selection_initiale
        )

        # Je parcours toutes les cellules du planning.
        for cell in self.cells.values():

            # Je parcours toutes les séances de la cellule.
            for card in cell.cards:

                if not card.isVisible():
                    continue

                # Je récupère la position de la séance
                # par rapport à la grille principale.
                card_position = card.mapTo(
                    self,
                    QPoint(0, 0)
                )

                # Je crée le rectangle de la séance.
                card_rectangle = QRect(
                    card_position,
                    card.size()
                )

                # Si le rectangle touche une séance,
                # je sélectionne automatiquement cette séance.
                if rectangle.intersects(card_rectangle):

                    selection.add(card.block_id)

        # Je mémorise toutes les séances sélectionnées.
        self.selected_ids = selection

        # Je change immédiatement leur apparence.
        for cell in self.cells.values():

            for card in cell.cards:

                selected = card.block_id in self.selected_ids
                if card._selected != selected:
                    card.set_selected(selected)

        # Je garde le rectangle au premier plan.
        self._rubber_band.raise_()


    # =====================================================
    # FIN DE LA SELECTION PAR RECTANGLE
    # =====================================================

    def _finish_rectangle(self):

        if not self._rectangle_active:
            return

        self._rectangle_active = False

        self._rectangle_start = None

        self._selection_initiale.clear()

        # Je libère la souris.
        self.releaseMouse()

        # Je cache le rectangle.
        self._rubber_band.hide()

        # Je rétablis le curseur normal.
        self.unsetCursor()

        # J'affiche la barre moderne avec le nombre
        # de séances et le nombre total d'heures.
        self._sync_selection()

        nombre = len(self.selected_ids)

        if nombre > 0:

            self.store.message.emit(
                "ok",
                f"{nombre} séance(s) sélectionnée(s)."
            )


    # =====================================================
    # SELECTIONNER TOUTES LES SEANCES AVEC CTRL + A
    # =====================================================

    def _select_all_sessions(self):

        if not self.editable:
            return

        if self._rectangle_active:
            self._finish_rectangle()

        # Je sélectionne toutes les séances
        # actuellement affichées dans le planning.
        self.selected_ids = {
            card.block_id
            for cell in self.cells.values()
            for card in cell.cards
            if card.isVisible()
        }

        self._moving_group = False

        # Je mets à jour les couleurs et la barre.
        self._sync_selection()

        self.store.message.emit(
            "ok",
            f"{len(self.selected_ids)} séance(s) sélectionnée(s)."
        )


    # =====================================================
    # ANNULATION DE LA SELECTION
    # =====================================================

    # =====================================================
    # FERMETURE OU MASQUAGE DU PLANNING
    # =====================================================

    def hideEvent(self, event):

        # Je libère la souris si l'utilisateur
        # change d'onglet pendant la sélection.
        if getattr(self, "_rectangle_active", False):

            self._finish_rectangle()

        if getattr(self, "_moving_group", False):
            self._moving_group = False
            self._reset_group_preview()
            self._sync_selection()
        super().hideEvent(event)



    # =====================================================
    # NOUVELLE BARRE D'ACTIONS MODERNE
    # =====================================================

    def _create_selection_bar(self):

        # Je crée une barre flottante bleu nuit.
        self.bar = QFrame(self)

        self.bar.setObjectName("SelectionBar")

        self.bar.setStyleSheet("""
            QFrame#SelectionBar {
                background-color: #182b50;
                border: 1px solid #30466b;
                border-radius: 16px;
            }

            QLabel {
                color: white;
                background: transparent;
                border: none;
            }

            QPushButton {
                color: white;
                border: none;
                border-radius: 9px;
                padding: 12px 18px;
                font-size: 13px;
                font-weight: 600;
            }
        """)

        # J'ajoute une ombre pour donner un effet flottant.
        shadow = QGraphicsDropShadowEffect(self.bar)

        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(15, 23, 42, 110))

        self.bar.setGraphicsEffect(shadow)

        layout = QHBoxLayout(self.bar)

        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # Je crée le compteur des séances sélectionnées.
        self.selection_count = QLabel("0")

        self.selection_count.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.selection_count.setFixedSize(46, 46)

        self.selection_count.setStyleSheet("""
            background-color: #304d80;
            color: #bfdbfe;
            font-size: 23px;
            font-weight: 700;
            border-radius: 11px;
        """)

        layout.addWidget(self.selection_count)

        # Je crée les informations de la sélection.
        infos = QVBoxLayout()

        infos.setSpacing(3)

        self.selection_label = QLabel()

        self.selection_label.setStyleSheet("""
            color: white;
            font-size: 14px;
            font-weight: 700;
        """)

        self.hours_label = QLabel()

        self.hours_label.setStyleSheet("""
            color: #b9c9df;
            font-size: 12px;
        """)

        infos.addWidget(self.selection_label)
        infos.addWidget(self.hours_label)

        layout.addLayout(infos)

        # Je crée le bouton bleu pour déplacer.
        self.move_btn = QPushButton("✥  Déplacer")

        self.move_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563eb;
            }

            QPushButton:hover {
                background-color: #3b82f6;
            }

            QPushButton:pressed {
                background-color: #1d4ed8;
            }
        """)

        self.move_btn.setToolTip(
            "Déplacer toutes les séances sélectionnées"
        )

        self.move_btn.clicked.connect(self._arm_move)

        # Je crée le bouton rouge pour supprimer.
        self.delete_btn = QPushButton("Supprimer")

        self.delete_btn.setStyleSheet("""
            QPushButton {
                background-color: #be123c;
            }

            QPushButton:hover {
                background-color: #e11d48;
            }

            QPushButton:pressed {
                background-color: #9f1239;
            }
        """)

        self.delete_btn.setToolTip(
            "Supprimer les séances sélectionnées (Suppr)"
        )

        self.delete_btn.clicked.connect(
            self._delete_selection
        )

        # Je crée le bouton pour annuler la sélection.
        self.cancel_btn = QPushButton("✕")

        self.cancel_btn.setToolTip(
            "Annuler la sélection (Échap)"
        )

        self.cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #475569;
            }

            QPushButton:hover {
                background-color: #64748b;
            }
        """)

        self.cancel_btn.clicked.connect(
            self._clear_selection
        )

        for btn in (
            self.move_btn,
            self.delete_btn,
            self.cancel_btn
        ):

            btn.setCursor(
                Qt.CursorShape.PointingHandCursor
            )

            layout.addWidget(btn)

        # Je cache la barre au démarrage.
        self.bar.hide()


    def _toggle_selection(self, bid):

        # Je sélectionne ou désélectionne une séance.
        self.setFocus()

        if bid in self.selected_ids:

            self.selected_ids.remove(bid)

        else:

            self.selected_ids.add(bid)

        if self._moving_group:
            self._reset_group_preview()
        self._moving_group = False

        self._sync_selection()


    def _clear_selection(self):

        if getattr(self, "_rectangle_active", False):
            self._finish_rectangle()

        # Je vide la sélection.
        self.selected_ids.clear()

        if self._moving_group:
            self._reset_group_preview()
        self._moving_group = False

        self._sync_selection()


    def _sync_selection(self):

        if not self.editable:

            return

        # Je récupère uniquement les séances visibles.
        visible = {
            card.block_id
            for cell in self.cells.values()
            for card in cell.cards
        }

        self.selected_ids.intersection_update(visible)

        # Je change la couleur des séances sélectionnées.
        for cell in self.cells.values():

            for card in cell.cards:

                card.set_selected(
                    card.block_id in self.selected_ids
                )

        nombre = len(self.selected_ids)

        # Je calcule le nombre total d'heures.
        heures = sum(
            b.span * self.store.block_hours
            for bid in self.selected_ids
            if (b := self.store.block(bid))
        )

        self.selection_count.setText(str(nombre))

        if nombre == 1:

            self.selection_label.setText(
                "Séance sélectionnée"
            )

        else:

            self.selection_label.setText(
                "Séances sélectionnées"
            )

        if self._moving_group:

            self.hours_label.setText(
                "Cliquez sur le nouveau créneau"
            )

        else:

            self.hours_label.setText(
                f"{heures:g} heures au total"
            )

        self.bar.setVisible(nombre > 0)

        self._position_bar()


    def _position_bar(self):

        # Je centre la barre en bas de la grille.
        if self.editable and hasattr(self, "bar"):

            self.bar.adjustSize()

            x = (
                self.width() - self.bar.width()
            ) // 2

            y = (
                self.height() - self.bar.height() - 15
            )

            self.bar.move(max(0, x), max(0, y))

            self.bar.raise_()


    def resizeEvent(self, e):

        super().resizeEvent(e)

        self._position_bar()


    def _arm_move(self):
        if len(self.selected_ids) < 2:
            self.store.message.emit("orange", "Sélectionnez au moins deux séances.")
            return

        # Je prépare le déplacement collectif par clic.
        self._moving_group = True
        self.setFocus()
        for cell in self.cells.values():
            cell.setMouseTracking(True)
            for widget in cell.findChildren(QWidget):
                widget.setMouseTracking(True)
        self.store.message.emit(
            "ok", "Survolez puis cliquez sur la destination de la première séance."
        )
        self._sync_selection()

    def _destination_cell(self, widget):
        # Je retrouve la cellule sous la souris, même sur une carte.
        if not self._is_planning_widget(widget):
            return None
        while widget is not None and widget is not self:
            if isinstance(widget, Cell):
                return widget
            widget = widget.parentWidget()
        return None

    def _group_anchor(self):
        # Je prends la première séance dans l'ordre chronologique.
        blocks = [self.store.block(bid) for bid in self.selected_ids]
        blocks = [b for b in blocks if b is not None]
        return min(blocks, key=lambda b: (self.store.pos(b), b.id)) if blocks else None

    def _reset_group_preview(self):
        for cell in self.cells.values():
            cell.set_preview(None)
            cell.set_hover(False)

    def _preview_group_destination(self, cell):
        self._reset_group_preview()
        anchor = self._group_anchor()
        if cell is None or anchor is None:
            return
        targets, reason = self.store.group_targets(
            self.selected_ids, anchor.id, cell.week, cell.day, cell.slot
        )
        if reason or not targets:
            cell.set_preview("rouge")
            cell.set_hover(True)
            return
        # Orange : destination possible, conflits à recalculer.
        for block, w, d, s in targets:
            for i in range(block.span):
                target = self.cells.get((d, s + i, w - self.store.offset))
                if target is not None:
                    target.set_preview("orange")
                    target.set_hover(True)

    def _confirm_group_destination(self, cell):
        anchor = self._group_anchor()
        if anchor is None:
            return
        ids = set(self.selected_ids)
        w, d, s = cell.week, cell.day, cell.slot
        targets, reason = self.store.group_targets(ids, anchor.id, w, d, s)
        if reason or not targets:
            self.store.message.emit("rouge", reason or "Destination impossible.")
            return
        self._moving_group = False
        self._reset_group_preview()
        # Je reporte la modification après l'événement de souris.
        def appliquer():
            if self.store.move_group(ids, anchor.id, w, d, s):
                self._clear_selection()
            else:
                self._sync_selection()
        QTimer.singleShot(0, appliquer)

    def _delete_selection(self):

        # Je récupère les séances sélectionnées.
        ids = set(self.selected_ids)

        if not ids:
            return

        nombre = len(ids)

        heures = sum(
            b.span * self.store.block_hours
            for bid in ids
            if (b := self.store.block(bid))
        )

        # Je crée une fenêtre personnalisée sans bordure Windows.
        dialogue = QDialog(self.window())

        dialogue.setWindowTitle("Suppression collective")

        dialogue.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
        )

        dialogue.setModal(True)
        dialogue.setFixedWidth(480)

        dialogue.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )

        layout = QVBoxLayout(dialogue)
        layout.setContentsMargins(18, 18, 18, 18)

        # Je crée le cadre principal.
        cadre = QFrame()
        cadre.setObjectName("DeleteDialog")

        cadre.setStyleSheet("""
            QFrame#DeleteDialog {
                background-color: white;
                border: 1px solid #e2e8f0;
                border-radius: 18px;
            }

            QLabel {
                background: transparent;
                border: none;
            }

            QPushButton {
                border: none;
                border-radius: 10px;
                padding: 13px 20px;
                font-size: 13px;
                font-weight: 600;
            }
        """)

        # J'ajoute une ombre moderne.
        shadow = QGraphicsDropShadowEffect(cadre)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(15, 23, 42, 100))

        cadre.setGraphicsEffect(shadow)

        layout.addWidget(cadre)

        principal = QVBoxLayout(cadre)
        principal.setContentsMargins(0, 0, 0, 0)
        principal.setSpacing(0)

        # ================================================
        # EN-TETE BLEU NUIT
        # ================================================

        header = QFrame()
        header.setObjectName("DeleteHeader")

        header.setStyleSheet("""
            QFrame#DeleteHeader {
                background-color: #182b50;
                border-top-left-radius: 18px;
                border-top-right-radius: 18px;
            }
        """)

        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(24, 16, 24, 20)
        header_layout.setSpacing(8)

        ligne_header = QHBoxLayout()

        categorie = QLabel(
            "PLANBLOC / GESTION DES SÉANCES"
        )

        categorie.setStyleSheet("""
            color: #b9c9df;
            font-size: 10px;
            font-weight: 600;
        """)

        fermer = QToolButton()
        fermer.setText("✕")
        fermer.setFixedSize(28, 28)

        fermer.setStyleSheet("""
            QToolButton {
                background-color: #30466b;
                color: white;
                border: none;
                border-radius: 7px;
            }

            QToolButton:hover {
                background-color: #be123c;
            }
        """)

        fermer.setCursor(
            Qt.CursorShape.PointingHandCursor
        )

        fermer.clicked.connect(dialogue.reject)

        ligne_header.addWidget(categorie)
        ligne_header.addStretch()
        ligne_header.addWidget(fermer)

        header_layout.addLayout(ligne_header)

        titre = QLabel("Suppression collective")

        titre.setStyleSheet("""
            color: white;
            font-size: 21px;
            font-weight: 700;
        """)

        header_layout.addWidget(titre)

        principal.addWidget(header)

        # ================================================
        # CONTENU DE LA FENETRE
        # ================================================

        contenu = QFrame()

        corps = QVBoxLayout(contenu)
        corps.setContentsMargins(24, 22, 24, 24)
        corps.setSpacing(15)

        # Je crée une icône de suppression.
        icone = QLabel("🗑")

        icone.setFixedSize(58, 58)

        icone.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        icone.setStyleSheet("""
            background-color: #fff1f2;
            color: #be123c;
            border-radius: 15px;
            font-size: 29px;
        """)

        corps.addWidget(icone)

        question = QLabel("Supprimer la sélection ?")

        question.setStyleSheet("""
            color: #172b4d;
            font-size: 21px;
            font-weight: 700;
        """)

        corps.addWidget(question)

        description = QLabel(
            "Les séances sélectionnées seront "
            "retirées du planning."
        )

        description.setWordWrap(True)

        description.setStyleSheet("""
            color: #64748b;
            font-size: 13px;
        """)

        corps.addWidget(description)

        # ================================================
        # RESUME DES SEANCES SELECTIONNEES
        # ================================================

        resume = QFrame()
        resume.setObjectName("DeleteSummary")

        resume.setStyleSheet("""
            QFrame#DeleteSummary {
                background-color: #f1f5f9;
                border-radius: 12px;
            }
        """)

        resume_layout = QHBoxLayout(resume)
        resume_layout.setContentsMargins(16, 15, 16, 15)
        resume_layout.setSpacing(15)

        # J'affiche le nombre de séances et d'heures.
        for libelle, valeur in (
            ("Séances sélectionnées", str(nombre)),
            ("Heures libérées", f"{heures:g} h")
        ):

            colonne = QVBoxLayout()
            colonne.setSpacing(5)

            label = QLabel(libelle)

            label.setStyleSheet("""
                color: #64748b;
                font-size: 11px;
            """)

            compteur = QLabel(valeur)

            compteur.setStyleSheet("""
                color: #182b50;
                font-size: 26px;
                font-weight: 700;
            """)

            colonne.addWidget(label)
            colonne.addWidget(compteur)

            resume_layout.addLayout(colonne, 1)

        corps.addWidget(resume)

        information = QLabel(
            "ⓘ  Les heures restantes et les conflits "
            "seront automatiquement recalculés."
        )

        information.setWordWrap(True)

        information.setStyleSheet("""
            color: #64748b;
            font-size: 12px;
        """)

        corps.addWidget(information)

        separation = QFrame()
        separation.setFixedHeight(1)

        separation.setStyleSheet(
            "background-color: #e2e8f0;"
        )

        corps.addWidget(separation)

        # ================================================
        # BOUTONS ANNULER ET SUPPRIMER
        # ================================================

        boutons = QHBoxLayout()
        boutons.setSpacing(12)

        annuler = QPushButton("Annuler")

        annuler.setStyleSheet("""
            QPushButton {
                background-color: #eef2f7;
                color: #475569;
            }

            QPushButton:hover {
                background-color: #e2e8f0;
            }

            QPushButton:pressed {
                background-color: #cbd5e1;
            }
        """)

        annuler.clicked.connect(dialogue.reject)

        supprimer = QPushButton("Supprimer")

        supprimer.setStyleSheet("""
            QPushButton {
                background-color: #be123c;
                color: white;
            }

            QPushButton:hover {
                background-color: #e11d48;
            }

            QPushButton:pressed {
                background-color: #9f1239;
            }
        """)

        supprimer.clicked.connect(dialogue.accept)

        for bouton in (annuler, supprimer):

            bouton.setMinimumHeight(44)

            bouton.setCursor(
                Qt.CursorShape.PointingHandCursor
            )

        annuler.setDefault(True)
        supprimer.setAutoDefault(False)

        boutons.addWidget(annuler, 1)
        boutons.addWidget(supprimer, 1)

        corps.addLayout(boutons)

        principal.addWidget(contenu)

        # Je centre la fenêtre dans l'application.
        dialogue.adjustSize()

        position = dialogue.frameGeometry()

        position.moveCenter(
            self.window().frameGeometry().center()
        )

        dialogue.move(position.topLeft())

        # Je supprime les séances uniquement
        # si l'utilisateur confirme.
        if dialogue.exec() == QDialog.DialogCode.Accepted:

            self._clear_selection()

            self.store.remove_group(ids)

    # =====================================================
    # RESSOURCES ET CONSTRUCTION DE LA GRILLE
    # =====================================================

    def set_resource(self, rid):

        self.resource_id = rid

        self.refresh()


    def set_overlay(self, rid):

        self.overlay_id = rid

        self.refresh()


    def _build(self):

        while self.grid.count():

            item = self.grid.takeAt(0)

            w = item.widget()

            if w:

                w.hide()
                w.deleteLater()

        self.cells.clear()
        self.heads.clear()

        st = self.store

        ns = len(st.slots)

        self.corner = QLabel()

        self.corner.setStyleSheet(
            HEAD_CSS +
            "padding: 0 12px;"
            "font-weight: 600;"
            "color: #4a5a6b;"
        )

        self.grid.addWidget(
            self.corner, 0, 0, 1, 2
        )

        # Je conserve l'affichage des 12 semaines.
        for ci in range(VISIBLE_WEEKS):

            h = QLabel()

            h.setTextFormat(
                Qt.TextFormat.RichText
            )

            h.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )

            h.setStyleSheet(
                HEAD_CSS +
                "border-left: 1px solid #e3e8ee;"
                "padding: 7px 4px;"
            )

            self.grid.addWidget(h, 0, 2 + ci)

            self.heads.append(h)

        for d, wd in enumerate(st.days):

            tint, line = theme.DAY_TINTS[
                wd % len(theme.DAY_TINTS)
            ]

            day = QLabel(st.day_name(d))

            day.setFixedWidth(84)

            day.setStyleSheet(
                f"background: {tint};"
                f"border-left: 4px solid {line};"
                f"border-top: 1px solid {theme.LINE_DAY};"
                "padding-left: 7px;"
                "font-weight: 600;"
                "font-size: 12px;"
            )

            self.grid.addWidget(
                day, 1 + d * ns, 0, ns, 1
            )

            for s, sl in enumerate(st.slots):

                row = 1 + d * ns + s

                top = (
                    theme.LINE_DAY
                    if s == 0
                    else theme.LINE_SOFT
                )

                t = QLabel(sl.label("–"))

                t.setFixedWidth(96)

                t.setStyleSheet(
                    "background: #fafbfd;"
                    "color: #4a5a6b;"
                    "font-size: 12px;"
                    f"border-top: 1px solid {top};"
                    "padding: 0 8px;"
                )

                self.grid.addWidget(t, row, 1)

                self.grid.setRowStretch(row, 1)

                for ci in range(VISIBLE_WEEKS):

                    cell = Cell(
                        self.editable,
                        first_row=(s == 0)
                    )

                    cell.setMinimumSize(
                        *self._cell_min()
                    )

                    cell.dropped.connect(self._on_drop)

                    cell.drag_hover.connect(self._on_hover)

                    self.grid.addWidget(
                        cell, row, 2 + ci
                    )

                    self.cells[(d, s, ci)] = cell

        for ci in range(VISIBLE_WEEKS):

            self.grid.setColumnStretch(2 + ci, 1)


    def _visible_blocks(self, w, d, s):

        st = self.store

        blocks = st.blocks_at(w, d, s)

        if self.editable:

            return [
                b for b in blocks
                if st.in_view(b)
            ]

        rid = self.resource_id

        return [
            b for b in blocks
            if rid and rid in (
                b.person_id,
                b.room_id,
                b.material_id
            )
        ]


    def _overlay_state(self, w, d, s):

        st = self.store

        rid = self.overlay_id

        if st.is_unavailable(rid, w, d, s):

            return "indisponible", "Indisponible"

        other = st.used_by(rid, w, d, s)

        if other:

            if st.in_view(other):

                return "pris", ""

            return (
                "pris",
                f"Pris · {st.activity_name(other.activity_id)} "
                f"({st.audience_of(other)})"
            )

        return "libre", ""


    # =====================================================
    # ACTUALISATION DU PLANNING
    # =====================================================

    def refresh(self):

        st = self.store

        # J'annule la sélection si les filtres changent.
        current_view = (
            st.bloc,
            st.filiere,
            st.groupe,
            st.offset
        )

        if current_view != self._selection_view:

            self.selected_ids.clear()

            self._moving_group = False

            self._selection_view = current_view

        shape = (
            tuple(st.days),
            tuple(s.id for s in st.slots)
        )

        self.setUpdatesEnabled(False)

        try:

            if shape != self._shape:

                self._build()

                self._shape = shape

            rid = self.resource_id

            self.corner.setText(
                st.name(rid)
                if not self.editable and rid
                else "Jour / Créneau"
            )

            last_day = len(st.days) - 1

            for ci, h in enumerate(self.heads):

                w = st.offset + ci

                if w < st.weeks:

                    h.setText(
                        f"<b>Semaine {w + 1}</b><br>"
                        "<span style='color:#5b6b7c; font-size:11px'>"
                        f"{st.date_of(w, 0):%d/%m} – "
                        f"{st.date_of(w, last_day):%d/%m}"
                        "</span>"
                    )

                else:

                    h.setText("")

            for (d, s, ci), cell in self.cells.items():

                w = st.offset + ci

                cell.clear_cards()

                cell.overlay = None
                cell.preview = None

                if w >= st.weeks:

                    cell.configure(
                        w, d, s, "vide", False
                    )

                    continue

                mode = st.day_state(w, d)

                note = (
                    st.holidays.get(st.date_of(w, d), "")
                    if mode == "conge"
                    else ""
                )

                unav = bool(
                    mode == "ouvert"
                    and not self.editable
                    and rid
                    and st.is_unavailable(rid, w, d, s)
                )

                if unav:

                    note = "Indisponible"

                if (
                    mode == "ouvert"
                    and self.editable
                    and self.overlay_id
                ):

                    cell.overlay, note = (
                        self._overlay_state(w, d, s)
                    )

                cell.configure(
                    w, d, s, mode, unav, note
                )

                for b in self._visible_blocks(w, d, s):

                    kind = (
                        st.kind_of(rid)
                        if not self.editable and rid
                        else ""
                    )

                    card = BlockCard(
                        st,
                        b,
                        s - st.pos(b)[2],
                        self.editable,
                        kind
                    )

                    if self.editable:

                        card.clicked.connect(
                            self.block_clicked
                        )

                        # Je connecte la sélection multiple.
                        card.selection_requested.connect(
                            self._toggle_selection
                        )

                        card.remove_requested.connect(
                            self._remove
                        )

                    cell.add_card(card)

        finally:

            self.setUpdatesEnabled(True)

        self._sync_selection()


    # =====================================================
    # APERCU PENDANT LE GLISSER-DEPOSER
    # =====================================================

    def _drag_started(self, kind, ident, part):

        st = self.store

        if not self.isVisible():

            return

        if self._moving_group:
            self._moving_group = False
            self._reset_group_preview()

        if kind == "new":

            act = st.activity(ident)

            span = st.session_span(act) if act else 1

        else:

            b = st.block(ident)

            span = b.span if b else 1

        self._drag = (
            kind, ident, part, max(1, span)
        )

        # Je vérifie si le déplacement concerne plusieurs séances.
        group_move = (
            kind == "move"
            and ident in self.selected_ids
            and len(self.selected_ids) > 1
        )

        # Je cache temporairement la barre pendant le déplacement.
        if self.editable:

            self.bar.hide()

        for (d, s, ci), cell in self.cells.items():

            w = st.offset + ci

            if cell.mode != "ouvert":

                cell.set_preview(None)

                continue

            if group_move:

                targets, reason = st.group_targets(
                    self.selected_ids,
                    ident,
                    w,
                    d,
                    s - part
                )

                # Rouge : déplacement impossible.
                # Orange : destination possible,
                # les conflits seront recalculés après le dépôt.
                cell.set_preview(
                    "rouge" if reason else "orange"
                )

            else:

                # Je conserve l'aperçu original.
                cell.set_preview(
                    st.preview(kind, ident, part, w, d, s)
                )


    def _drag_finished(self):

        self._drag = None

        for cell in self.cells.values():

            cell.set_preview(None)

            cell.set_hover(False)

        self._sync_selection()


    def _on_hover(self, cell, entered):

        for c in self.cells.values():

            c.set_hover(False)

        if not entered or not self._drag:

            return

        kind, ident, part, span = self._drag

        # Je montre toutes les futures positions du groupe.
        if (
            kind == "move"
            and ident in self.selected_ids
            and len(self.selected_ids) > 1
        ):

            targets, reason = self.store.group_targets(
                self.selected_ids,
                ident,
                cell.week,
                cell.day,
                cell.slot - part
            )

            if not reason:

                for b, w, d, s in targets:

                    for i in range(b.span):

                        c = self.cells.get(
                            (
                                d,
                                s + i,
                                w - self.store.offset
                            )
                        )

                        if c:

                            c.set_hover(True)

            return

        # Je conserve l'aperçu d'une séance individuelle.
        ci = cell.week - self.store.offset

        for i in range(span):

            c = self.cells.get(
                (
                    cell.day,
                    cell.slot - part + i,
                    ci
                )
            )

            if c:

                c.set_hover(True)


    # =====================================================
    # DEPOT D'UNE OU PLUSIEURS SEANCES
    # =====================================================

    def _on_drop(self, kind, ident, part, w, d, s):

        st = self.store

        start = s - part

        if kind == "new":

            def choisir_placement():

                act = st.activity(ident)

                if act is None:

                    return

                span = st.session_span(act)

                if st.fits(w, d, start, span) is not None:

                    st.place_new(ident, w, d, start)

                    return

                fenetre = PlacementDialog(
                    st,
                    act,
                    w,
                    d,
                    start,
                    self.window()
                )

                if (
                    fenetre.exec()
                    != QDialog.DialogCode.Accepted
                ):

                    return

                # Je place une seule séance.
                if fenetre.choix == "une_fois":

                    st.place_new(
                        ident,
                        w,
                        d,
                        start,
                        fenetre.room_id
                    )

                # Je conserve la répétition hebdomadaire.
                elif fenetre.choix == "repetition":

                    st.place_repeated(
                        ident,
                        w,
                        d,
                        start,
                        fenetre.room_id
                    )

            dnd.on_drop(choisir_placement)

        elif kind == "move":

            # Je déplace toutes les séances sélectionnées.
            if (
                ident in self.selected_ids
                and len(self.selected_ids) > 1
            ):

                ids = set(self.selected_ids)

                def move_selected():

                    success = st.move_group(
                        ids,
                        ident,
                        w,
                        d,
                        start
                    )

                    if success:

                        self._clear_selection()

                    else:

                        self._sync_selection()

                dnd.on_drop(move_selected)

                return

            # Je conserve le déplacement individuel.
            dnd.on_drop(
                lambda: st.move_block(
                    ident, w, d, start
                )
            )


    def _remove(self, bid):

        QTimer.singleShot(
            0,
            lambda: self.store.remove_block(bid)
        )


    # =====================================================
    # ZOOM ET DEZOOM DU PLANNING
    # =====================================================

    def _cell_min(self):

        if self.zoom is None:

            return self.FIT_W, self.FIT_H

        return (
            round(self.CELL_W * self.zoom),
            round(self.CELL_H * self.zoom)
        )


    def current_zoom(self):

        if self.zoom is not None:

            return self.zoom

        cell = next(
            iter(self.cells.values()), None
        )

        return (
            cell.height() / self.CELL_H
            if cell and cell.height() > 0
            else 1.0
        )


    def set_zoom(self, zoom):

        if zoom is not None:

            zoom = round(
                max(
                    self.ZOOM_MIN,
                    min(self.ZOOM_MAX, zoom)
                ),
                2
            )

        if zoom == self.zoom:

            return

        if self.zoom is None:

            self._fit_zoom = self.current_zoom()

        self.zoom = zoom

        size = self._cell_min()

        for cell in self.cells.values():

            cell.setMinimumSize(*size)

        self.grid.invalidate()

        self.updateGeometry()

        self.zoom_changed.emit()

        self._position_bar()


    def zoom_in(self):

        self.set_zoom(
            self.current_zoom() + self.ZOOM_STEP
        )


    def zoom_out(self):

        if self.zoom is None:

            return

        z = self.zoom - self.ZOOM_STEP

        self.set_zoom(
            None
            if z <= self._fit_zoom + 1e-6
            else z
        )


    def zoom_fit(self):

        self.set_zoom(None)


    def wheelEvent(self, event):

        # Je conserve le zoom avec Ctrl + molette.
        if (
            event.modifiers()
            & Qt.KeyboardModifier.ControlModifier
        ):

            direction = event.angleDelta().y()

            if direction > 0:

                self.zoom_in()

            elif direction < 0:

                self.zoom_out()

            event.accept()

            return

        super().wheelEvent(event)