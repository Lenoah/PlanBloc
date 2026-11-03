"""Colonne « Cours à planifier » : une carte avec jauge par cours (AA · groupe · enseignant)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..store import TRONC, fmt_hours
from . import dnd
from .common import Dot, ElidedLabel, Gauge, label, repolish


class ActivityCard(QFrame):
    def __init__(self, store, act, parent=None):
        super().__init__(parent)
        self.act_id = act.id
        self._press: QPoint | None = None
        self.setObjectName("ActCard")
        total, done = store.total_blocks(act), store.placed_count(act.id)
        self.full = done >= total
        _, line = store.colors(act)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 9, 10, 9)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(7)
        top.addWidget(Dot(line, 9))
        name = ElidedLabel(act.name)
        name.setStyleSheet("font-weight: 600; font-size: 13px; background: transparent;")
        top.addWidget(name, 1)
        top.addWidget(label("⋮⋮", color="#8a98a8"))
        lay.addLayout(top)
        info = QHBoxLayout()
        info.setContentsMargins(16, 1, 0, 7)
        info.setSpacing(6)
        person = ElidedLabel(store.name(act.person_id) or "Enseignant à attribuer")
        person.setStyleSheet(f"font-size: 12px; color: {theme.MUTED}; background: transparent;")
        person.setToolTip(person.fullText())
        info.addWidget(person, 1)
        # Durée d'une séance : un clic passe à la durée suivante (2 h → 4 h → 2 h).
        hours = store.session_hours(act)
        choices = store.session_choices()
        nxt = choices[(choices.index(hours) + 1) % len(choices)] if hours in choices else choices[0]
        session = QToolButton()
        session.setObjectName("SessionBtn")
        session.setText(f"séance {fmt_hours(hours)}")
        session.setCursor(Qt.CursorShape.PointingHandCursor)
        session.setToolTip(f"Chaque séance dure {fmt_hours(hours)}. Cliquez pour passer à {fmt_hours(nxt)}.")
        session.clicked.connect(lambda: store.set_session_hours(act.id, nxt))
        info.addWidget(session)
        lay.addLayout(info)
        shared = [o for o in act.options] if len(act.options) > 1 else ([] if act.options else [TRONC])
        code = f"{act.code} · {act.groupe_nom}" + (f" · avec {len(shared)} filières" if len(shared) > 1 else
                                                   f" · {TRONC.lower()}" if shared else "")
        where = label(code, size=11, color="#8a98a8")
        where.setContentsMargins(16, 0, 0, 6)
        where.setToolTip("Suivi par : " + (", ".join(act.options) or TRONC)
                         + ". Une séance placée ici apparaît dans toutes ces filières.")
        lay.addWidget(where)
        gauge = Gauge()
        gauge.set_values(total, done)
        lay.addWidget(gauge)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 5, 0, 0)
        bottom.addWidget(label(f"{fmt_hours(done * store.block_hours)} / {fmt_hours(act.hours)} placées",
                               size=11, muted=True))
        bottom.addStretch(1)
        bottom.addWidget(label("Complet" if self.full else f"reste {fmt_hours(store.remaining_hours(act))}",
                               size=11, bold=True, color="#1d7a43" if self.full else "#a16207"))
        lay.addLayout(bottom)

        # Hauteur fixe : avec beaucoup de cours, la liste défile au lieu d'écraser les cartes.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        if self.full:
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.6)
            self.setGraphicsEffect(eff)
            self.setToolTip("Toutes les heures de ce cours sont placées.")
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            span = store.session_span(act)
            self.setToolTip(f"Glissez sur un créneau pour poser une séance de {fmt_hours(span * store.block_hours)}"
                            + (f" ({span} créneaux consécutifs)." if span > 1 else "."))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self.full:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (self._press is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            dnd.start_drag(self, "new", self.act_id)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)


class ActivityRail(QFrame):
    """Déposer un bloc du planning ici le retire (sa jauge redevient jaune)."""

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setObjectName("Rail")
        self.setFixedWidth(268)
        self.setAcceptDrops(True)
        self.setProperty("dropHover", False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label("Cours à planifier", size=14, bold=True))
        self.count = label(muted=True)
        head.addWidget(self.count)
        head.addStretch(1)
        lay.addLayout(head)
        lay.addWidget(label("Glissez un cours sur un créneau : les cases se colorent en vert, orange ou "
                            "rouge selon les disponibilités. Glissez une séance ici pour la retirer.",
                            size=12, muted=True, wrap=True))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list = QWidget()
        self.list.setObjectName("Transparent")
        self.list_lay = QVBoxLayout(self.list)
        self.list_lay.setContentsMargins(0, 0, 2, 0)
        self.list_lay.setSpacing(8)
        self.list_lay.addStretch(1)
        scroll.setWidget(self.list)
        scroll.viewport().setStyleSheet("background: transparent;")
        lay.addWidget(scroll, 1)

        store.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        while self.list_lay.count() > 1:
            item = self.list_lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
        acts = self.store.view_activities()
        for act in acts:
            self.list_lay.insertWidget(self.list_lay.count() - 1, ActivityCard(self.store, act))
        left = sum(self.store.remaining_hours(a) for a in acts)
        self.count.setText(f"· {fmt_hours(left)} à placer")
        if not acts:
            empty = label("Aucun cours pour cette sélection.", size=12, muted=True, wrap=True)
            self.list_lay.insertWidget(0, empty)

    def _set_hover(self, on: bool) -> None:
        if self.property("dropHover") != on:
            self.setProperty("dropHover", on)
            repolish(self)

    def dragEnterEvent(self, e):
        data = dnd.decode(e.mimeData())
        if data and data[0] == "move":
            e.acceptProposedAction()
            self._set_hover(True)

    def dragMoveEvent(self, e):
        data = dnd.decode(e.mimeData())
        if data and data[0] == "move":
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._set_hover(False)

    def dropEvent(self, e):
        self._set_hover(False)
        data = dnd.decode(e.mimeData())
        if data and data[0] == "move":
            e.acceptProposedAction()
            bid = data[1]
            dnd.on_drop(lambda: self.store.remove_block(bid))
