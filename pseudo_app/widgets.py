"""Bausteine der Oberfläche: Knöpfe, Dialoge, Ablagefläche, PDF-Seite."""
from __future__ import annotations

import copy
import html
import re
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QStyledItemDelegate, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
    QSizePolicy, QTableWidget, QTableWidgetItem, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from . import address, companies, custom, details, engine, history, pdf, profiles, theme
from .profiles import Settings
from .llm import assistant
from .names import WORD, fold, key, locate, parse_name
from .project import STYLE_CODE, STYLE_FAKE, list_projects
from .resolver import NameRef, german_date


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def button(text: str, slot, primary: bool = False, icon: str = "", quiet: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("primary" if primary else "quiet" if quiet else "")
    if primary:
        b.setDefault(True)
    if icon:
        b.setIcon(theme.icon(icon, theme.ON_ACCENT if primary else theme.ACCENT if quiet else theme.TEXT))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda: slot())
    return b


def tool(text: str, icon: str, slot, checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setIcon(theme.icon(icon, theme.TEXT, 21))
    b.setIconSize(QSize(21, 21))
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    b.setFixedSize(76, 66)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if checkable:
        b.toggled.connect(lambda on: b.setIcon(theme.icon(icon, theme.ON_ACCENT if on else theme.TEXT, 21)))
    b.clicked.connect(lambda: slot())
    return b


def row(*items) -> QHBoxLayout:
    box = QHBoxLayout()
    box.setSpacing(10)
    for item in items:
        box.addStretch() if item is None else box.addWidget(item)
    return box


def ask(parent, title: str, text: str, yes: str, no: str) -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    ok = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton(no, QMessageBox.ButtonRole.RejectRole))
    box.exec()
    return box.clickedButton() is ok


def choose(parent, title: str, text: str, answers: list[str]) -> int | None:
    """Mehrere Möglichkeiten zur Wahl. None = abgebrochen."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    buttons = [box.addButton(a, QMessageBox.ButtonRole.ActionRole) for a in answers]
    cancel = box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return next((n for n, b in enumerate(buttons) if b is box.clickedButton()), None)


def confirm(parent, title: str, text: str, details_: str, option: str = "") -> tuple[bool, bool]:
    """Löschen bestätigen: (ja, Zusatz angekreuzt). Vorgewählt ist „Abbrechen“."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=parent)
    box.setInformativeText(details_)
    check = QCheckBox(option)
    if option:
        box.setCheckBox(check)
    ok = box.addButton("Entfernen", QMessageBox.ButtonRole.DestructiveRole)
    cancel = box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is ok, bool(option) and check.isChecked()


def check_item(checked: bool, data, enabled: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                  if enabled else Qt.ItemFlag.ItemIsSelectable)
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    item.setData(Qt.ItemDataRole.UserRole, data)
    return item


def make_table(headers: list[str], stretch: dict[int, int], row_height: int = 46) -> QTableWidget:
    """`stretch`: Spalte -> feste Breite; alle übrigen teilen sich den Platz."""
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(row_height)
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setHighlightSections(False)
    for c in range(len(headers)):
        if c in stretch:
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(c, stretch[c])
        else:
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
    return table


class RowMarker(QStyledItemDelegate):
    """Hebt eine Zeile hervor, auch wenn ihre Zellen eigene Bedienelemente enthalten."""
    row = -1

    def paint(self, painter, option, index) -> None:
        if index.row() == self.row:
            painter.fillRect(option.rect, QColor(theme.SELECT))
        super().paint(painter, option, index)


def style_combo(current: str = STYLE_CODE) -> QComboBox:
    box = QComboBox()
    box.addItem("Nummern (Person_001)", STYLE_CODE)
    box.addItem("Ersatznamen (Clara Winterfeld)", STYLE_FAKE)
    box.setCurrentIndex(box.findData(current))
    return box


class FolderButton(QPushButton):
    """Zeigt einen festgelegten Ordner; Klick legt fest oder öffnet ein Menü."""

    def __init__(self, caption: str, unset: str, slot):
        super().__init__()
        self.setObjectName("folder")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.unset_hint = unset
        self.caption, self.unset, self.folder, self.problem = caption, unset, "", ""
        box = QHBoxLayout(self)
        box.setContentsMargins(13, 7, 13, 7)
        box.setSpacing(12)
        self._icon = label("", wrap=False)
        self._path = label("", "strong", wrap=False)
        self._path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(caption, "small", wrap=False))
        texts.addWidget(self._path)
        box.addWidget(self._icon)
        box.addLayout(texts, 1)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.clicked.connect(lambda: slot())

    def show_folder(self, folder: str, problem: str = "") -> None:
        self.folder, self.problem = folder, problem
        color = theme.WARN if problem else theme.ACCENT if folder else theme.MUTED
        self._icon.setPixmap(theme.icon("ordner", color, 20).pixmap(QSize(20, 20)))
        self.setToolTip(problem or folder or self.unset_hint)
        self.setAccessibleName(f"{self.caption}: {problem or folder or 'nicht festgelegt'}")
        self._elide()

    def _elide(self) -> None:
        text = self.problem or self.folder or self.unset
        mode = Qt.TextElideMode.ElideMiddle if self.folder and not self.problem else Qt.TextElideMode.ElideRight
        self._path.setText(self._path.fontMetrics().elidedText(text, mode, max(40, self.width() - 62)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()


def mode_combo(example: str, current: str = address.KEEP) -> QComboBox:
    """Stehen lassen, pseudonymisieren oder schwärzen."""
    box = QComboBox()
    box.addItem("Stehen lassen", address.KEEP)
    box.addItem(f"Pseudonymisieren ({example})", address.CODE)
    box.addItem("Schwärzen", address.BLACK)
    box.setCurrentIndex(box.findData(current))
    return box


def address_combo(current: str = address.KEEP) -> QComboBox:
    return mode_combo("Straße_001, Ort_001", current)


def company_combo() -> QComboBox:
    box = QComboBox()
    for text, mode in (("Automatisch (nach Gruppen)", companies.AUTO), ("Nach Gruppen (Stromanbieter_001)", companies.GROUPS),
                       ("Wie Personen (Person_001)", companies.AS_PERSON), ("Stehen lassen", companies.KEEP), ("Schwärzen", companies.BLACK)):
        box.addItem(text, mode)
    return box


class NameRow(QWidget):
    """Zeile „Name … Pseudonym“, optional mit zweiter Zeile und Knopf."""

    def __init__(self, name: str, code: str, note: str = "", action: tuple | None = None):
        super().__init__()
        self.setObjectName("clear")
        box = QVBoxLayout(self)
        box.setContentsMargins(4, 9, 4, 9)
        box.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(10)
        left = label(name, "strong", wrap=False)
        left.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left.setToolTip(name)
        top.addWidget(left, 1)
        if action:
            top.addWidget(button(action[0], action[1], quiet=True))
        elif code:
            top.addWidget(label(code, "code", wrap=False))
        box.addLayout(top)
        if note:
            box.addWidget(label(note, "small"))


def add_row(target: QListWidget, widget: QWidget, data=None) -> None:
    item = QListWidgetItem()
    item.setSizeHint(QSize(10, widget.sizeHint().height()))
    item.setData(Qt.ItemDataRole.UserRole, data)
    target.addItem(item)
    target.setItemWidget(item, widget)


class _PersonPainter(QStyledItemDelegate):
    """Zeichnet „Name … Pseudonym“ wie `NameRow`, aber ohne eigene Bedienelemente."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(10, option.fontMetrics.height() + 18)

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)           # Hintergrund und Trennlinie
        painter.save()
        area, right = option.rect.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        code = index.data(Qt.ItemDataRole.UserRole)
        painter.setFont(theme.mono())
        painter.setPen(QColor(theme.ACCENT))
        painter.drawText(area, right, code)
        area.setRight(area.right() - painter.fontMetrics().horizontalAdvance(code) - 10)
        font = QFont(option.font)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        name = QFontMetrics(font).elidedText(index.data(Qt.ItemDataRole.ToolTipRole), Qt.TextElideMode.ElideRight, area.width())
        painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.restore()


class PersonList(QListWidget):
    """Personen einer Datei. Auch Tausende erscheinen sofort, weil nur sichtbare Zeilen gezeichnet werden."""

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setUniformItemSizes(True)
        self.setItemDelegate(_PersonPainter(self))

    def show_people(self, people: list[tuple[str, str]]) -> None:
        """`people`: (echter Name, Pseudonym)"""
        self.clear()
        for name, code in people:
            item = QListWidgetItem()
            item.setToolTip(name)
            item.setData(Qt.ItemDataRole.UserRole, code)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}, {code}")
            self.addItem(item)


# ---- Dialoge -------------------------------------------------------------
class Dialog(QDialog):
    def __init__(self, parent, title: str, width: int):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(26, 24, 26, 22)
        self.box.setSpacing(14)
        self.box.addWidget(label(title, "subtitle"))


class PasswordDialog(Dialog):
    def __init__(self, parent, project_name: str):
        super().__init__(parent, f"„{project_name}“ öffnen", 420)
        self.edit = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="Passwort")
        self.error = label("Das Passwort stimmt nicht.", "warntext")
        self.error.hide()
        self.box.addWidget(self.edit)
        self.box.addWidget(self.error)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Öffnen", self.accept, True)))

    def wrong(self) -> None:
        self.edit.clear()
        self.error.show()
        self.edit.setFocus()


class OptionsDialog(Dialog):
    """Einstellungen eines Projekts oder, mit `name`, eines Bearbeitungsprofils."""

    def __init__(self, parent, settings: Settings, name: str | None = None, profile_id: str = "", rules: list | None = None):
        super().__init__(parent, "Optionen für dieses Projekt" if name is None else "Bearbeitungsprofil", 660)
        self.profile_id = profile_id            # Projekt: angewendetes Profil; Profil: das bearbeitete
        self.name_edit = QLineEdit(name or "", placeholderText="z. B. Arztbrief", maxLength=60)
        self.style_box, self.address_box = style_combo(settings.style), address_combo(settings.address_mode)
        self.company_box, self.rules = company_combo(), rules
        self.detail_boxes = {kind: mode_combo(f"{details.PREFIX[kind]}_001") for kind in details.KINDS}
        self.detail_boxes[details.BIRTH].insertItem(2, "Nur das Jahr behalten (1951)", details.YEAR)
        self.box.setSpacing(10)                     # alles muss auf kleine Laptops passen
        self.box.setContentsMargins(26, 18, 26, 18)
        form = QFormLayout()
        form.setSpacing(4)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        rows = [("Name des Profils", self.name_edit)] if name is not None else []
        rows += [("Namen ersetzen durch", self.style_box), ("Firmen", self.company_box), ("Adressen", self.address_box)]
        for text, field in rows + [(details.TITLES[k], box) for k, box in self.detail_boxes.items()]:
            field.setObjectName("compact")
            caption = label(text, "strong", wrap=False)
            caption.setMinimumHeight(36)
            caption.setBuddy(field)
            form.addRow(caption, field)
        self.box.addLayout(form)
        self.custom = copy.deepcopy(settings.custom)
        self.custom_button = button("", self.edit_custom)
        self.custom_button.setObjectName("compact")
        self.custom_button.setFixedHeight(36)
        self.custom_button.setAccessibleName("Eigene Angaben bearbeiten")
        caption = label("Eigene Angaben", "strong", wrap=False)
        caption.setMinimumHeight(36)
        form.addRow(caption, self.custom_button)
        self.meta_box = QCheckBox("Metadaten vollständig entfernen")
        self.meta_box.setToolTip("Titel, Schlagwörter, Erstell- und Bearbeitungszeiten, eigene Eigenschaften,\n"
                                 "Aufnahmeort und -datum eingefügter Fotos. Autor und Firma werden immer entfernt.")
        self.box.addWidget(self.meta_box)
        self.error = label("", "warntext")
        self.error.hide()
        self.box.addWidget(self.error)
        self.name_edit.textChanged.connect(lambda _: self.error.hide())
        cancel, buttons = button("Abbrechen", self.reject), [None]
        if name is None:
            self.box.addWidget(label("Geschwärztes und „nur das Jahr“ lässt sich nicht wiederherstellen.", "small"))
            self.profile_button = button("Als Profil speichern …", self.save_as_profile, quiet=True)
            self.rules_button = button("", self.edit_rules, quiet=True)
            self._count_rules()
            buttons = [self.rules_button, self.profile_button, None]
            ok = button("Übernehmen", self.accept, True)
        else:
            ok = button("Speichern", self._save_profile, True)
        self.box.addLayout(row(*buttons, cancel, ok))
        self.show_settings(settings)

    def _count_rules(self) -> None:
        self.rules_button.setText(f"Eigene Regeln ({len(self.rules)}) …" if self.rules else "Eigene Regeln …")

    def edit_rules(self) -> None:
        dialog = RulesDialog(self, self.rules or [])
        if dialog.exec():
            self.rules = dialog.rules()
            self._count_rules()

    def _show_custom(self) -> None:
        names = ", ".join(f.name for f in self.custom)
        self.custom_button.setText((names if len(names) < 50 else f"{len(self.custom)} Angaben") + " …" if names else "Hinzufügen, z. B. Kundennummer …")
        self.custom_button.setToolTip(names)

    def edit_custom(self) -> None:
        dialog = CustomDialog(self, self.custom, getattr(self, "folder", ""))
        if dialog.exec():
            self.custom = dialog.fields()
            self._show_custom()

    def show_settings(self, settings: Settings) -> None:
        self.custom = copy.deepcopy(settings.custom)
        self._show_custom()
        self.company_box.setCurrentIndex(self.company_box.findData(settings.companies))
        self.style_box.setCurrentIndex(self.style_box.findData(settings.style))
        self.address_box.setCurrentIndex(self.address_box.findData(settings.address_mode))
        for kind, box in self.detail_boxes.items():
            box.setCurrentIndex(box.findData(getattr(settings, kind)))
        self.meta_box.setChecked(settings.strip_metadata)

    def settings(self) -> Settings:
        return Settings(self.style_box.currentData(), self.address_box.currentData(),
                        *(self.detail_boxes[k].currentData() for k in details.KINDS), self.meta_box.isChecked(),
                        self.company_box.currentData(), self.custom)

    def _save_profile(self) -> None:
        try:
            self.profile_id = profiles.save(self.name_edit.text(), self.settings(), self.profile_id).id
        except profiles.ProfileError as e:
            self.error.setText(str(e))
            self.error.show()
        else:
            self.accept()

    def save_as_profile(self) -> None:
        dialog = NameDialog(self, "Als Profil speichern", "z. B. Arztbrief")
        if not dialog.exec():
            return
        old = profiles.by_name(dialog.edit.text())
        if old and not ask(self, "Profil ersetzen", f"Das Profil „{old.name}“ gibt es schon. Soll es mit den jetzigen "
                                                    "Einstellungen überschrieben werden?", "Überschreiben", "Abbrechen"):
            return
        saved = profiles.save(dialog.edit.text(), self.settings(), old.id if old else "")
        self.profile_id = saved.id
        self.profile_button.setText(f"Gespeichert als „{saved.name}“")


class CustomDialog(Dialog):
    """Eigene Angaben: was außerdem gesucht und ersetzt werden soll."""

    def __init__(self, parent, fields: list[custom.Field], folder: str = ""):
        super().__init__(parent, "Eigene Angaben", 860)
        self.box.addWidget(label("Was soll die App zusätzlich ersetzen? Zum Beispiel Kundennummer, Autokennzeichen oder Beruf. Sie sucht danach in "
                                 "Tabellenspalten und im Text. Beispiele helfen beim Erkennen, mehrere bitte mit Strichpunkt trennen. "
                                 "Bitte nur erfundene Beispiele eintragen, denn sie werden mit Profilen weitergegeben.", "info"))
        self.table = make_table(["Bezeichnung", "Beispiele (freiwillig)", "Was tun?", ""], {0: 200, 2: 218, 3: 56}, row_height=50)
        self.table.setMinimumHeight(230)
        self.box.addWidget(self.table, 1)
        self.error = label("", "warntext")
        self.error.hide()
        self.box.addWidget(self.error)
        self.add_button = button("Eigene Angabe hinzufügen", lambda: self.add(custom.Field("")), icon="plus")
        self.try_button = button("Ausprobieren …", self.try_out)
        self.try_button.setToolTip("Eine Datei auswählen und ansehen, was gefunden würde. Dabei wird nichts gespeichert.")
        self.box.addLayout(row(self.add_button, self.try_button, None, button("Abbrechen", self.reject), button("Übernehmen", self._done, True)))
        self.folder = folder
        for f in fields or [custom.Field("")]:
            self.add(f)

    def add(self, f: custom.Field) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = QLineEdit(f.name, placeholderText="z. B. Kundennummer", maxLength=40)
        name.setProperty("field", copy.deepcopy(f))         # Gelerntes gehört zur Zeile
        examples = QLineEdit(f.examples, placeholderText="z. B. K-12345; K-99887", maxLength=200)
        mode = QComboBox()
        mode.addItem("Pseudonymisieren", address.CODE)
        mode.addItem("Schwärzen", address.BLACK)
        mode.setCurrentIndex(mode.findData(f.mode))
        remove = button("", lambda: self._remove(remove), icon="schliessen", quiet=True)
        remove.setToolTip("Angabe löschen")
        remove.setAccessibleName("Angabe löschen")
        for c, widget in enumerate((name, examples, mode, remove)):
            widget.setObjectName("quiet" if c == 3 else "compact")
            holder = QWidget()
            holder.setObjectName("clear")
            box = QHBoxLayout(holder)
            box.setContentsMargins(0, 0, 10 if c < 3 else 0, 0)
            box.addWidget(widget)
            self.table.setCellWidget(r, c, holder)
        self.add_button.setEnabled(self.table.rowCount() < custom.MAX_FIELDS)
        name.setFocus()

    def _remove(self, widget: QWidget) -> None:
        self.table.removeRow(self.table.indexAt(widget.parentWidget().pos()).row())
        self.add_button.setEnabled(True)

    def fields(self) -> list[custom.Field]:
        out = []
        for r in range(self.table.rowCount()):
            name, examples, mode = (self.table.cellWidget(r, c).layout().itemAt(0).widget() for c in range(3))
            if name.text().strip():
                old, new = name.property("field"), custom.Field(name.text().strip(), examples.text().strip(), mode.currentData())
                if old.kind == new.kind:
                    new.learned, new.wrong = list(old.learned), list(old.wrong)
                out.append(new)
        return out

    def try_out(self) -> None:
        if not self._valid():
            return
        fields = self.fields()
        if not fields:
            self.error.setText("Bitte zuerst eine Bezeichnung eintragen.")
            self.error.show()
            return
        name, _ = QFileDialog.getOpenFileName(self, "Womit ausprobieren?", self.folder, "Excel, CSV, Word und PDF (*.xlsx *.xls *.csv *.docx *.doc *.pdf)")
        if name:
            self.folder = str(Path(name).parent)
            dialog = TrialDialog(self, Path(name), fields)
            if dialog.exec():
                self.table.setRowCount(0)
                for f in dialog.fields:
                    self.add(f)

    def _done(self) -> None:
        if self._valid():
            self.accept()

    def _valid(self) -> bool:
        self.error.hide()
        fields = self.fields()
        bad = next((f.name for f in fields if not any(c.isalpha() for c in f.name)), None)
        twice = next((f.name for i, f in enumerate(fields) if f.kind.casefold() in {g.kind.casefold() for g in fields[:i]}), None)
        if bad or twice:
            self.error.setText(f"„{bad}“ ist keine Bezeichnung. Bitte ein Wort eingeben." if bad else f"„{twice}“ steht doppelt in der Liste.")
            self.error.show()
        return not (bad or twice)


class _TrialThread(QThread):
    status, done, failed = Signal(str), Signal(object), Signal(str)

    def __init__(self, parent, path: Path, fields: list[custom.Field]):
        super().__init__(parent)
        self.path, self.fields, self.cancelled = path, copy.deepcopy(fields), False

    def say(self, text: str) -> None:
        if self.cancelled:
            raise InterruptedError
        self.status.emit(text)

    def run(self) -> None:
        try:
            assistant.fresh()
            result = engine.try_fields(self.path, self.fields, self.say)
        except InterruptedError:
            return
        except engine.FileProblem as e:
            self.failed.emit(str(e))
        except Exception as e:                          # nie ohne Meldung abstürzen
            self.failed.emit(f"Das hat nicht geklappt ({type(e).__name__}).")
        else:
            if not self.cancelled:
                self.done.emit(result)
        finally:
            assistant.stop()


class TrialDialog(Dialog):
    """Probelauf: Was findet die App mit diesen eigenen Angaben? Falsches abwählen, Fehlendes nachtragen."""

    def __init__(self, parent, path: Path, fields: list[custom.Field]):
        super().__init__(parent, "Ausprobieren", 860)
        self.fields, self.texts, self.rows = copy.deepcopy(fields), "", []
        self.info = label(f"{path.name} wird durchsucht. Es wird nichts gespeichert oder verändert.", "info")
        self.box.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.box.addWidget(self.bar)
        self.table = make_table(["", "Angabe", "Gefunden", "Im Text"], {0: 44, 1: 170, 2: 230}, row_height=52)
        self.table.setWordWrap(True)
        self.table.setMinimumHeight(260)
        self.box.addWidget(self.table, 1)
        self.missing = QLineEdit(placeholderText="Fehlt etwas? Hier so eintragen, wie es im Text steht", maxLength=100)
        self.kind_box = QComboBox()
        for f in self.fields:
            self.kind_box.addItem(f.name, f.kind)
        self.add_button = button("Ergänzen", self.add_missing)
        self.missing.returnPressed.connect(self.add_missing)
        self.box.addLayout(row(self.missing, self.kind_box, self.add_button))
        self.error = label("", "warntext")
        self.error.hide()
        self.box.addWidget(self.error)
        self.ok = button("Merken", self.save, True)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), self.ok))
        self._ready(False)
        self.thread_ = _TrialThread(self, path, self.fields)
        self.thread_.status.connect(self.info.setText)
        self.thread_.done.connect(self.show_result)
        self.thread_.failed.connect(self._failed)
        self.thread_.start()

    def _ready(self, on: bool) -> None:
        for w in (self.missing, self.kind_box, self.add_button, self.ok):
            w.setEnabled(on)
        self.bar.setVisible(not on)

    def _failed(self, message: str) -> None:
        self.bar.hide()
        self.info.setText(message)

    def show_result(self, result) -> None:
        self.texts = result.texts
        for hit in result.hits:
            self._add_row(*hit)
        empty = [f.name for f in self.fields if f.kind not in {k for k, _, _ in result.hits}]
        text = f"{len(result.hits)} Treffer. Falsche bitte abwählen, die App merkt sich das." if result.hits else "Nichts gefunden."
        if empty and result.hits:
            text += f" Nichts gefunden für: {', '.join(empty)}."
        if not assistant.ready() or result.unread:
            text += " Ohne das große Sprachmodell oder bei zu wenig Zeit wird nicht jede Stelle im Text gelesen."
        self.info.setText(text)
        self._ready(True)

    def _add_row(self, kind: str, value: str, around: str) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.rows.append((kind, value))
        self.table.setItem(r, 0, check_item(True, r))
        for c, text in enumerate((next(f.name for f in self.fields if f.kind == kind), value, around), 1):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if c != 2:
                item.setForeground(QColor(theme.MUTED))
            self.table.setItem(r, c, item)

    def add_missing(self) -> None:
        kind, problem = self.kind_box.currentData(), missing_problem(self.missing.text(), self.texts)
        value = " ".join(locate(self.texts, self.missing.text()).split())
        self.error.setText(problem or "Das steht schon in der Liste.")
        known = (kind, key(value)) in {(k, key(v)) for k, v in self.rows}
        self.error.setVisible(bool(problem or known))
        if not problem and not known:
            self._add_row(kind, value, "von dir ergänzt")
            self.table.scrollToBottom()
            next(f for f in self.fields if f.kind == kind).teach(value)
            self.missing.clear()

    def save(self) -> None:
        for r, (kind, value) in enumerate(self.rows):
            if self.table.item(r, 0).checkState() != Qt.CheckState.Checked:
                next(f for f in self.fields if f.kind == kind).reject(value)
        self.accept()

    def done(self, result: int) -> None:
        if self.thread_.isRunning():                        # vorzeitig geschlossen
            self.thread_.cancelled = True
            assistant.stop()
            self.setEnabled(False)
            self.thread_.wait(60000)
        super().done(result)


def missing_problem(value: str, text: str) -> str:
    """Warum sich ein nachgetragener Wert nicht verwenden lässt, sonst ""."""
    if len(key(value)) < 3:
        return "Bitte mindestens drei Buchstaben oder Ziffern eintragen, sonst würde zu viel ersetzt."
    return "" if locate(text, value) else "Das kommt so nicht vor. Bitte die Schreibweise prüfen."


class MissingDialog(Dialog):
    """Nachtragen, was in den Kopien stehen geblieben ist."""

    def __init__(self, parent, fields: list[custom.Field], text: str):
        super().__init__(parent, "Das fehlt noch", 560)
        self.text = text
        self.box.addWidget(label("Was ist in der Kopie stehen geblieben? Die App ersetzt es in allen Dateien dieses Durchlaufs und speichert die Kopien neu.", "info"))
        self.value = QLineEdit(placeholderText="So eintragen, wie es im Text steht", maxLength=120)
        self.value.textChanged.connect(lambda _: self.error.hide())
        self.kind = QComboBox()
        for name, kind in [("Name eines Menschen", "menschen"), ("Name einer Firma", "firmen"), ("Adresse", "anschriften")] + [(f.name, f.kind) for f in fields]:
            self.kind.addItem(name, kind)
        form = QFormLayout()
        form.setSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(label("Stelle", wrap=False), self.value)
        form.addRow(label("Das ist", wrap=False), self.kind)
        self.box.addLayout(form)
        self.error = label("", "warntext")
        self.error.hide()
        self.box.addWidget(self.error)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Ersetzen", self.check, True)))

    def check(self) -> None:
        problem = missing_problem(self.value.text(), self.text)
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        if not problem:
            self.accept()


class RulesDialog(Dialog):
    """Eigene Regeln: Firmen einer Gruppe zuordnen oder Texte immer entfernen."""

    def __init__(self, parent, rules: list[companies.Rule]):
        super().__init__(parent, "Eigene Regeln für dieses Projekt", 760)
        self.box.addWidget(label("Groß- und Kleinschreibung spielt keine Rolle. „Text entfernen“ nimmt eine direkt folgende Nummer mit, "
                                 "zum Beispiel „Aktenzeichen AZ-77/2026“. Regeln liegen verschlüsselt im Projekt.", "info"))
        self.table = make_table(["Was tun?", "Wenn der Text vorkommt", "Gruppe", ""], {0: 200, 3: 56}, row_height=50)
        self.table.setMinimumHeight(230)
        self.box.addWidget(self.table, 1)
        self.box.addLayout(row(button("Neue Regel", lambda: self.add(companies.Rule("group", "")), icon="plus"),
                               button("Importieren …", self.load_file), button("Exportieren …", self.export), None))
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Übernehmen", self.accept, True)))
        for rule in rules:
            self.add(rule)

    def add(self, rule: companies.Rule) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        kind = QComboBox()
        kind.addItem("Gruppe zuordnen", "group")
        kind.addItem("Text entfernen", "remove")
        kind.addItem("Ist ein Mensch", "person")
        kind.setCurrentIndex(kind.findData(rule.action))
        text = QLineEdit(rule.text, placeholderText="z. B. Vattenfall", maxLength=200)
        group = QLineEdit(rule.group, placeholderText="z. B. Stromanbieter", maxLength=40)
        kind.currentIndexChanged.connect(lambda _: group.setEnabled(kind.currentData() == "group"))
        group.setEnabled(rule.action == "group")
        remove = button("", lambda: self.table.removeRow(self.table.indexAt(remove.parentWidget().pos()).row()), icon="schliessen", quiet=True)
        remove.setToolTip("Regel löschen")
        remove.setAccessibleName("Regel löschen")
        for c, widget in enumerate((kind, text, group, remove)):
            widget.setObjectName("quiet" if c == 3 else "compact")
            holder = QWidget()
            holder.setObjectName("clear")
            box = QHBoxLayout(holder)
            box.setContentsMargins(0, 0, 10 if c < 3 else 0, 0)
            box.addWidget(widget)
            self.table.setCellWidget(r, c, holder)
        text.setFocus()

    def _fields(self, r: int) -> list:
        return [self.table.cellWidget(r, c).layout().itemAt(0).widget() for c in range(3)]

    def rules(self) -> list[companies.Rule]:
        out = []
        for r in range(self.table.rowCount()):
            kind, text, group = self._fields(r)
            action = kind.currentData()
            if text.text().strip() and (action != "group" or group.text().strip()):
                out.append(companies.Rule(action, text.text().strip(), group.text().strip() if action == "group" else ""))
        return out

    def export(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Regeln exportieren", f"Regeln{companies.SUFFIX}", f"Regeln (*{companies.SUFFIX})")
        if name and ask(self, "Regeln exportieren", "Die Datei ist nicht verschlüsselt. Gib sie nur weiter, wenn in den Regeln keine Namen "
                                                    "von Patienten oder Privatpersonen stehen.", "Exportieren", "Abbrechen"):
            try:
                companies.export_rules(self.rules(), Path(name if name.endswith(companies.SUFFIX) else name + companies.SUFFIX))
            except OSError as e:
                QMessageBox.warning(self, "Regeln exportieren", f"Die Regeln konnten nicht gespeichert werden: {e.strerror}")

    def load_file(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Regeln importieren", "", f"Regeln (*{companies.SUFFIX})")
        if name:
            try:
                new = companies.read_rules(Path(name))
            except ValueError as e:
                QMessageBox.warning(self, "Regeln importieren", str(e))
                return
            known = self.rules()
            for rule in new:
                if rule not in known:
                    self.add(rule)


class HelpDialog(Dialog):
    """Anleitung: links die Themen, rechts der Text."""

    def __init__(self, parent, topic: str = ""):
        super().__init__(parent, "Anleitung", 880)
        text = (theme.DATA / "anleitung.md").read_text("utf-8")
        self.topics = {part.partition("\n")[0].strip(): part.partition("\n")[2].strip() for part in ("\n" + text).split("\n# ")[1:]}
        self.list, self.view = QListWidget(), QTextBrowser()
        self.list.setFixedWidth(230)
        self.list.addItems(list(self.topics))
        for r in range(self.list.count()):
            self.list.item(r).setSizeHint(QSize(10, 38))
        self.view.document().setDocumentMargin(16)
        self.view.setOpenLinks(False)
        self.view.setMinimumHeight(400)
        self.list.currentTextChanged.connect(self._show)
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.list)
        body.addWidget(self.view, 1)
        self.box.addLayout(body, 1)
        self.box.addLayout(row(None, button("Schließen", self.accept, True)))
        self.list.setCurrentRow(list(self.topics).index(topic) if topic in self.topics else 0)

    def _show(self, topic: str) -> None:
        self.view.setMarkdown(f"## {topic}\n\n{self.topics[topic]}")
        self.view.document().setDocumentMargin(16)


class ReportDialog(Dialog):
    """Fehlerbericht ansehen und speichern. `build(Beschreibung)` liefert den Text."""

    def __init__(self, parent, build):
        super().__init__(parent, "Problem melden", 760)
        self.build = build
        self.box.addWidget(label("Der Bericht enthält nur Zahlen und Einstellungen, keine Namen, Texte oder Dateinamen. Die App verschickt nichts: "
                                 "Du speicherst die Datei und gibst sie selbst weiter.", "info"))
        self.note = QPlainTextEdit(placeholderText="Was ist passiert? Bitte keine echten Namen oder Texte eintragen, zum Beispiel: „Ein Nachname in der Kopfzeile blieb stehen“.")
        self.note.setFixedHeight(84)
        self.view = QPlainTextEdit(readOnly=True)
        self.view.setFont(theme.mono())
        self.view.setMinimumHeight(200)
        self.resize(760, 620)
        self.note.textChanged.connect(self._show)
        self.box.addWidget(self.note)
        self.box.addWidget(label("Das steht im Bericht", "strong"))
        self.box.addWidget(self.view, 1)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Bericht speichern …", self.save, True)))
        self._show()

    def _show(self) -> None:
        self.view.setPlainText(self.build(self.note.toPlainText()))

    def save(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Bericht speichern", "Pseudonymisierer-Bericht.txt", "Text (*.txt)")
        if name:
            try:
                Path(name).write_text(self.view.toPlainText(), "utf-8")
            except OSError as e:
                QMessageBox.warning(self, "Bericht speichern", f"Der Bericht konnte nicht gespeichert werden: {e.strerror}")
            else:
                self.accept()


class NameDialog(Dialog):
    def __init__(self, parent, title: str, hint: str):
        super().__init__(parent, title, 440)
        self.edit = QLineEdit(placeholderText=hint, maxLength=60)
        ok = button("Speichern", self.accept, True)
        ok.setEnabled(False)
        self.edit.textChanged.connect(lambda text: ok.setEnabled(bool(text.strip())))
        self.box.addWidget(self.edit)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), ok))


class ProfilesDialog(Dialog):
    """Bearbeitungsprofile anlegen, ändern, löschen und weitergeben."""

    def __init__(self, parent):
        super().__init__(parent, "Bearbeitungsprofile", 700)
        self.box.addWidget(label("Ein Profil speichert Einstellungen, keine Namen oder Patientendaten. Änderst du ein Profil, "
                                 "behalten Projekte ihre Einstellungen, bis du es dort neu anwendest.", "info"))
        self.list = QListWidget()
        self.list.setMinimumHeight(210)
        self.list.itemSelectionChanged.connect(self._update)
        self.list.itemDoubleClicked.connect(lambda _: self.edit())
        self.box.addWidget(self.list, 1)
        self.edit_button = button("Bearbeiten …", self.edit)
        self.delete_button = button("Löschen", self.delete)
        self.export_button = button("Exportieren …", self.export)
        self.box.addLayout(row(button("Neues Profil …", self.new), self.edit_button, self.delete_button, None))
        self.box.addLayout(row(self.export_button, button("Importieren …", self.load_file), None,
                               button("Schließen", self.accept, True)))
        self.fill()

    def fill(self, select: str = "") -> None:
        self.list.clear()
        for r, p in enumerate(profiles.load()):
            add_row(self.list, NameRow(p.name, "", p.settings.summary()), p.id)
            if p.id == select:
                self.list.setCurrentRow(r)
        self._update()

    def current(self) -> profiles.Profile | None:
        items = self.list.selectedItems()
        return profiles.get(items[0].data(Qt.ItemDataRole.UserRole)) if items else None

    def _update(self) -> None:
        for item in (self.edit_button, self.delete_button, self.export_button):
            item.setEnabled(bool(self.list.selectedItems()))

    def new(self) -> None:
        dialog = OptionsDialog(self, Settings(), "")
        if dialog.exec():
            self.fill(dialog.profile_id)

    def edit(self) -> None:
        if p := self.current():
            dialog = OptionsDialog(self, p.settings, p.name, p.id)
            if dialog.exec():
                self.fill(p.id)

    def delete(self) -> None:
        p = self.current()
        if p and ask(self, "Profil löschen", f"Soll das Profil „{p.name}“ gelöscht werden? Projekte behalten ihre Einstellungen.",
                     "Löschen", "Abbrechen"):
            profiles.delete(p.id)
            self.fill()

    def export(self) -> None:
        if p := self.current():
            safe = re.sub(r'[\\/:*?"<>|]', "_", p.name)
            name, _ = QFileDialog.getSaveFileName(self, "Profil exportieren", f"{safe}{profiles.SUFFIX}",
                                                  f"Bearbeitungsprofil (*{profiles.SUFFIX})")
            if name:
                try:
                    profiles.export(p, Path(name if name.endswith(profiles.SUFFIX) else name + profiles.SUFFIX))
                except OSError as e:
                    QMessageBox.warning(self, "Profil exportieren", f"Das Profil konnte nicht gespeichert werden: {e.strerror}")

    def load_file(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Profil importieren", "", f"Bearbeitungsprofil (*{profiles.SUFFIX})")
        if not name:
            return
        try:
            p = profiles.read_file(Path(name))
        except profiles.ProfileError as e:
            QMessageBox.warning(self, "Profil importieren", str(e))
            return
        old = profiles.get(p.id) or profiles.by_name(p.name)
        if old is None:
            saved = profiles.save(p.name, p.settings, p.id)
        elif old.settings == p.settings or ask(
                self, "Profil importieren", f"Das Profil „{old.name}“ gibt es schon mit anderen Einstellungen.\n\n"
                f"Bisher: {old.settings.summary()}\nNeu: {p.settings.summary()}", "Ersetzen", "Beide behalten"):
            saved = profiles.save(old.name, p.settings, old.id)
        else:
            saved = profiles.save(profiles.free_name(p.name), p.settings)
        self.fill(saved.id)


class NamesDialog(Dialog):
    """Bekannte Namen ansehen, zusammenlegen, trennen und löschen.

    `forget(Nummern, auch_anderes)` löscht und speichert, `regroup(Änderung)` ordnet neu zu und speichert; None = nur ansehen.
    """

    def __init__(self, parent, project, forget=None, regroup=None):
        super().__init__(parent, "Bekannte Namen", 940)
        self.project, self.forget, self.regroup = project, forget, regroup
        self.resize(940, 600)
        self.search = QLineEdit(placeholderText="Name oder Pseudonym suchen")
        self.search.textChanged.connect(lambda _: self._filter())
        self.box.addWidget(self.search)
        self.table = make_table(["Echter Name", "Geburtsdatum", "Nummer", "Ersatzname", "Gefundene Schreibweisen"], {1: 118, 2: 118})
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if forget else QAbstractItemView.SelectionMode.NoSelection)
        self.table.itemSelectionChanged.connect(self._update)
        self.box.addWidget(self.table, 1)
        self.remove_button = button("Ausgewählte entfernen", self.remove_selected)
        self.all_button = button("Alle entfernen …", self.remove_all)
        self.merge_button = button("Zusammenlegen …", self.merge)
        self.merge_button.setToolTip("Zwei Einträge sind derselbe Mensch: Mehrere Namen markieren")
        self.split_button = button("Trennen …", self.split)
        self.split_button.setToolTip("Unter einem Eintrag stecken zwei Menschen: Einen Namen mit mehreren Schreibweisen oder Geburtsdaten markieren")
        for b in (self.merge_button, self.split_button, self.remove_button, self.all_button):
            b.setVisible(forget is not None)
        self.hint = label("Namen anklicken, mehrere mit gedrückter Strg-Taste. Zum Zusammenlegen mindestens zwei markieren." if forget else
                          "Ändern und Entfernen geht erst, wenn die laufende Bearbeitung abgeschlossen ist.", "small")
        self.box.addWidget(self.hint)
        self.box.addLayout(row(self.merge_button, self.split_button, self.remove_button, self.all_button, None, button("Schließen", self.accept, True)))
        self._fill()

    def _fill(self) -> None:
        persons = list(self.project.persons.values())
        self.table.clearSelection()
        self.table.setRowCount(len(persons))
        for r, p in enumerate(persons):
            for c, text in enumerate((p.display, ", ".join(map(german_date, p.births)), f"Person_{p.id:03d}",
                                      f"{p.fake_first} {p.fake_last}", " | ".join(p.aliases))):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setData(Qt.ItemDataRole.UserRole, p.id)
                if c == 2:
                    item.setFont(theme.mono())
                    item.setForeground(QColor(theme.ACCENT))
                self.table.setItem(r, c, item)
        self._filter()

    def _filter(self) -> None:
        text = self.search.text().casefold()
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, not any(text in self.table.item(r, c).text().casefold() for c in range(self.table.columnCount())))
        self._update()

    def selected(self) -> set[int]:
        """Nur sichtbare Zeilen: durch die Suche ausgeblendete werden nie mitgelöscht."""
        return {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.table.selectionModel().selectedRows()
                if not self.table.isRowHidden(i.row())}

    def _other(self) -> int:
        return len(self.project.companies) + len(self.project.addresses) + len(self.project.details)

    def _update(self) -> None:
        count = len(self.selected())
        self.remove_button.setText(f"{count} Namen entfernen" if count > 1 else "Namen entfernen")
        self.merge_button.setEnabled(bool(self.regroup and 2 <= count <= 8))
        self.split_button.setEnabled(bool(self.regroup and count == 1 and self.project.can_split(next(iter(self.selected())))))
        self.remove_button.setEnabled(bool(self.forget and count))
        self.all_button.setEnabled(bool(self.forget and (self.project.persons or self._other())))

    def merge(self) -> None:
        ids = self.selected()
        dialog = MergeDialog(self, self.project, sorted(ids))
        if dialog.exec():
            self._regrouped(lambda project: project.merge(dialog.keep(), ids), "Zusammengelegt.")

    def split(self) -> None:
        pid = next(iter(self.selected()))
        dialog = SplitDialog(self, self.project, pid)
        if dialog.exec():
            self._regrouped(lambda project: project.split(pid, *dialog.chosen())[1], "Getrennt.")

    def _regrouped(self, change, done: str) -> None:
        stale = []
        if self.regroup(lambda project: stale.append(change(project))):
            self.project = self.parent().store.project
            self._fill()
            count = stale[0]
            self.hint.setText(done + ("" if not count else f" {'Eine fertige Kopie enthält' if count == 1 else f'{count} fertige Kopien enthalten'} noch die alte Zuordnung. "
                              f"In der Dateiliste {'ist sie' if count == 1 else 'sind sie'} angekreuzt: Dort einmal neu pseudonymisieren."))

    WARNING = ("In schon erstellten Kopien lassen sich diese Pseudonyme danach nicht mehr in die echten Namen zurückübersetzen. "
               "Das lässt sich nicht rückgängig machen.\n\nDie Originale und Kopien selbst bleiben unverändert. Kommt ein Name später "
               "wieder vor, bekommt er eine neue Nummer. In Projektsicherungen, die du selbst gespeichert hast, stehen die Namen weiterhin.")

    def remove_selected(self) -> None:
        ids = self.selected()
        names = [self.project.persons[p].display for p in sorted(ids)]
        what = f"„{names[0]}“" if len(names) == 1 else f"{len(names)} Namen"
        if ids and confirm(self, "Namen entfernen", f"{what} aus diesem Projekt entfernen?", self.WARNING)[0]:
            self._done(ids, False)

    def remove_all(self) -> None:
        count, other = len(self.project.persons), self._other()
        text = "Alle Namen aus diesem Projekt entfernen?" if count != 1 else "Den einzigen Namen aus diesem Projekt entfernen?"
        if self.search.text():
            text += " Das gilt auch für Namen, die durch die Suche gerade ausgeblendet sind."
        yes, more = confirm(self, "Alle Namen entfernen", text, self.WARNING,
                            f"Auch gespeicherte Firmen, Adressen und weitere Angaben entfernen ({other})" if other else "")
        if yes:
            self._done(set(self.project.persons), more)

    def _done(self, ids: set[int], other: bool) -> None:
        if self.forget(ids, other):
            self.project = self.parent().store.project
            self._fill()


def _short(text: str, size: int = 70) -> str:
    return text if len(text) <= size else text[:size - 1] + "…"


class MergeDialog(Dialog):
    """Mehrere Einträge sind derselbe Mensch. Welches Pseudonym gilt weiter?"""

    def __init__(self, parent, project, ids: list[int]):
        super().__init__(parent, "Zusammenlegen", 620)
        persons = [project.persons[p] for p in ids]
        self.box.addWidget(label("Diese Einträge werden zu einer Person. Welches Pseudonym soll sie behalten?"))
        used = {p.id: [f.relative for f in project.files_with({p.id})] for p in persons}
        first = max(persons, key=lambda p: (len(used[p.id]), -p.id))
        self.options: dict[int, QRadioButton] = {}
        for p in persons:
            born = f", geb. {', '.join(map(german_date, p.births))}" if p.births else ""
            files = used[p.id]
            where = "in keiner fertigen Kopie" if not files else "in " + ", ".join(files[:2]) + (f" und {len(files) - 2} weiteren" if len(files) > 2 else "")
            # „&“ ist in Knöpfen ein Sonderzeichen
            text = f"Person_{p.id:03d} oder {p.fake_first} {p.fake_last}\n{_short(p.display + born)}\n{_short(where)}".replace("&", "&&")
            self.options[p.id] = option = QRadioButton(text)
            option.setChecked(p is first)
            self.box.addWidget(option)
        days = {b for p in persons for b in p.births}
        if len(days) > 1:
            self.box.addWidget(label("Die Geburtsdaten sind verschieden. Ist es wirklich derselbe Mensch?", "warntext"))
        self.box.addWidget(label("Schon erstellte Kopien bleiben lesbar und lassen sich weiter zurückübersetzen.", "small"))
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Zusammenlegen", self.accept, True)))

    def keep(self) -> int:
        return next(p for p, option in self.options.items() if option.isChecked())


class SplitDialog(Dialog):
    """Unter einem Eintrag stecken zwei Menschen: ankreuzen, was zum anderen gehört."""

    def __init__(self, parent, project, pid: int):
        person = project.persons[pid]
        super().__init__(parent, f"„{_short(person.display, 40)}“ trennen", 620)
        self.person = person
        self.box.addWidget(label("Kreuze an, was zu einem anderen Menschen gehört. Daraus wird eine neue Person mit eigenem Pseudonym."))
        self.list = QListWidget()
        self.list.setObjectName("plain")
        for kind, values in (("name", person.aliases), ("birth", person.births)):
            for value in values:
                item = QListWidgetItem(value if kind == "name" else f"geboren am {german_date(value)}")
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setData(Qt.ItemDataRole.UserRole, (kind, value))
                self.list.addItem(item)
        self.list.setMinimumHeight(min(360, 44 * self.list.count() + 8))
        self.list.itemChanged.connect(lambda _: self._update())
        self.box.addWidget(self.list, 1)
        self.result_text = label("", "info")
        self.box.addWidget(self.result_text)
        self.box.addWidget(label("In schon erstellten Kopien haben beide noch dasselbe Pseudonym. Die App kreuzt sie in der Dateiliste zum Erneuern an.", "small"))
        self.ok = button("Trennen", self.accept, True)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), self.ok))
        self._update()

    def chosen(self) -> tuple[list[str], list[str]]:
        """(Schreibweisen, Geburtsdaten) der anderen Person."""
        items = [self.list.item(i) for i in range(self.list.count())]
        ticked = [tuple(i.data(Qt.ItemDataRole.UserRole)) for i in items if i.checkState() == Qt.CheckState.Checked]
        return [v for k, v in ticked if k == "name"], [v for k, v in ticked if k == "birth"]

    def _update(self) -> None:
        names, births = self.chosen()
        rest = [a for a in self.person.aliases if a not in names]
        rest_births = [b for b in self.person.births if b not in births]
        fine = bool(rest) and bool(names or births and rest_births)
        self.ok.setEnabled(fine)
        if fine:
            self.result_text.setText(f"Person_{self.person.id:03d} behält: {_short(', '.join(rest + [german_date(b) for b in rest_births]), 120)}\n"
                                     f"Neue Person: {_short(', '.join((names or [self.person.display]) + [german_date(b) for b in births]), 120)}")
        else:
            self.result_text.setText("Mindestens eine Schreibweise muss übrig bleiben." if not rest else
                                     "Mindestens ein Geburtsdatum muss übrig bleiben." if births else "Noch nichts angekreuzt.")


# ---- Rückfragen: zwei Personen nebeneinander
def _marked(name: str, other: str | None) -> str:
    """Name als HTML. Was im anderen Namen nicht vorkommt, ist hervorgehoben."""
    if other is None:
        return html.escape(name)
    theirs, out, at = {"herr", "herrn", "frau", *map(fold, WORD.findall(other))}, [], 0
    for m in WORD.finditer(name):
        word = html.escape(m.group())
        out += [html.escape(name[at:m.start()]), word if fold(m.group()) in theirs else f'<span style="color:{theme.WARN}">{word}</span>']
        at = m.end()
    return "".join(out) + html.escape(name[at:])


def person_html(name: str, births: list[str], lines: list[str], spots: list, other: str | None = None, dim: bool = False) -> str:
    """Eine Seite der Gegenüberstellung: Name, Geburtsdatum, Schreibweisen und Fundstellen."""
    strong, soft = (theme.FAINT, theme.FAINT) if dim else (theme.TEXT, theme.MUTED)
    parts = [f'<div style="color:{strong}; font-size:15px; font-weight:600">{_marked(name, None if dim else other)}</div>']
    if births:
        parts.append(f'<div style="color:{strong}">geb. {", ".join(map(german_date, births))}</div>')
    parts += [f'<div style="color:{soft}; font-size:13px">{html.escape(line)}</div>' for line in lines]
    for spot in spots:
        text = re.sub("»(.+?)«", r"<b>\1</b>", html.escape(spot.text))
        parts.append(f'<div style="color:{theme.FAINT}; font-size:12px; margin-top:6px">{html.escape(spot.place)}</div>')
        if text:
            parts.append(f'<div style="color:{soft}; font-size:13px">{text}</div>')
    return "".join(parts)


def ref_html(ref: NameRef, other: str | None = None, dim: bool = False) -> str:
    """Ein Name aus den gerade bearbeiteten Dateien."""
    spots = ref.spots[:2]
    more = [f"Kommt {ref.count}-mal vor"] if ref.count > len(spots) else []
    return person_html(ref.shown, [ref.birth] if ref.birth else [], more, spots, other, dim)


def known_html(person, resolver, other: str | None = None, dim: bool = False) -> str:
    """Eine Person, die schon eine Nummer hat."""
    spellings = [a for a in person.aliases if parse_name(a).display != person.display]
    lines = ["Auch geschrieben: " + " | ".join(spellings[:3]) + (" …" if len(spellings) > 3 else "")] if spellings else []
    spots = resolver.spots(person)[:2]
    if not spots:
        files = resolver.earlier_files(person)
        lines.append("Aus früheren Dateien: " + ", ".join(files[:3]) + (f" und {len(files) - 3} weiteren" if len(files) > 3 else "")
                     if files else "Aus früheren Dateien bekannt")
    return person_html(person.display, person.births, lines, spots, other, dim)


class PersonDialog(Dialog):
    """Irgendeine bekannte Person auswählen. `choice`: Nummer der Person oder ein Name, der selbst noch offen ist."""

    def __init__(self, parent, resolver, ref: NameRef):
        super().__init__(parent, f"Wer ist „{ref.shown}“?", 860)
        self.resize(860, 580)
        self.choice: int | NameRef | None = None
        self.search = QLineEdit(placeholderText="Name, Geburtsdatum oder Datei suchen")
        self.search.textChanged.connect(lambda _: self._filter())
        self.search.returnPressed.connect(self._done)
        self.box.addWidget(self.search)
        self.table = make_table(["Name", "Geburtsdatum", "Auch geschrieben", "Kommt vor in"], {1: 118})
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._update)
        self.table.itemDoubleClicked.connect(lambda _: self._done())
        self.box.addWidget(self.table, 1)
        self.hint = label("", "small")
        self.box.addWidget(self.hint)
        self.ok = button("Diese Person ist es", self._done, True)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), self.ok))
        rows = []
        for p in resolver.project.persons.values():
            files = [s.file for s in resolver.spots(p)] + resolver.earlier_files(p)
            rows.append((fold(f"{p.last} {p.first}"), p.id, p.display, ", ".join(map(german_date, p.births)),
                         " | ".join(a for a in p.aliases if a != p.display), files))
        for r in resolver.pending():
            if r is not ref:
                rows.append((fold(f"{r.name.last} {r.name.first}"), r, r.shown, german_date(r.birth) if r.birth else "",
                             "Hier ist selbst noch eine Frage offen", sorted(r.files)))
        rows.sort(key=lambda x: x[0])
        self.values = [x[1] for x in rows]
        self.table.setRowCount(len(rows))
        for r, (_, _, *texts, files) in enumerate(rows):
            for c, text in enumerate((*texts, ", ".join(dict.fromkeys(files)))):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c > 1:
                    item.setForeground(QColor(theme.MUTED))
                self.table.setItem(r, c, item)
        self._filter()

    def _shown(self) -> list[int]:
        return [r for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)]

    def _filter(self) -> None:
        wanted = fold(self.search.text()).split()
        for r in range(self.table.rowCount()):
            text = " ".join(fold(self.table.item(r, c).text()) for c in range(self.table.columnCount()))
            self.table.setRowHidden(r, not all(w in text for w in wanted))
        shown = self._shown()
        self.table.clearSelection()
        if wanted and len(shown) == 1:
            self.table.selectRow(shown[0])
        self.hint.setText("" if shown else "Niemand gefunden. Bitte anders suchen oder abbrechen und „Eine neue Person“ wählen.")
        self._update()

    def _picked(self) -> int | None:
        return next((i.row() for i in self.table.selectionModel().selectedRows() if not self.table.isRowHidden(i.row())), None)

    def _update(self) -> None:
        self.ok.setEnabled(self._picked() is not None)

    def _done(self) -> None:
        if (r := self._picked()) is not None:
            self.choice = self.values[r]
            self.accept()


class NewProjectDialog(Dialog):
    def __init__(self, parent):
        super().__init__(parent, "Neues Projekt", 540)
        self.name = QLineEdit(placeholderText="z. B. Geschäft1 oder Privat")
        self.pw1 = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText="mindestens 8 Zeichen")
        self.pw2 = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.error = label("", "warntext")
        self.error.hide()
        form = QFormLayout()
        form.setSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for text, field in (("Projektname", self.name), ("Passwort", self.pw1), ("Passwort wiederholen", self.pw2)):
            caption = label(text, wrap=False)
            caption.setMinimumHeight(42)
            caption.setBuddy(field)
            form.addRow(caption, field)
        self.box.addLayout(form)
        self.box.addWidget(label("Bewahre das Passwort sicher auf. Ohne Passwort lassen sich die echten Namen "
                                 "nicht wiederherstellen, auch nicht vom Entwickler.", "warn"))
        self.box.addWidget(label("Was ersetzt wird, stellst du danach unter „Optionen“ ein.", "small"))
        self.box.addWidget(self.error)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), button("Anlegen", self.check, True)))

    def check(self) -> None:
        name = self.name.text().strip()
        problem = ""
        if not name:
            problem = "Bitte einen Projektnamen eingeben."
        elif name.casefold() in {n.casefold() for n, _ in list_projects()}:
            problem = "Ein Projekt mit diesem Namen gibt es schon."
        elif len(self.pw1.text()) < 8:
            problem = "Das Passwort muss mindestens 8 Zeichen lang sein."
        elif self.pw1.text() != self.pw2.text():
            problem = "Die beiden Passwörter stimmen nicht überein."
        if problem:
            self.error.setText(problem)
            self.error.show()
        else:
            self.accept()


class DropArea(QFrame):
    dropped = Signal(list)

    def __init__(self, text: str = "Dateien oder Ordner hierher ziehen", height: int = 96):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(height)
        self.hint = label(text, "info")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        QVBoxLayout(self).addWidget(self.hint)

    def _active(self, on: bool) -> None:
        self.setProperty("active", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            self._active(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._active(False)

    def dropEvent(self, event) -> None:
        self._active(False)
        self.dropped.emit([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])


class RestoreDialog(Dialog):
    """Pseudonymisierte Dateien auswählen, die wieder echte Namen bekommen sollen."""

    def __init__(self, parent):
        super().__init__(parent, "Echte Namen wiederherstellen", 580)
        self.setMinimumHeight(460)
        self.paths: list[tuple[Path, Path]] = []
        drop = DropArea()
        drop.dropped.connect(self.add)
        self.list = QListWidget()
        self.list.setObjectName("plain")
        self.ok = button("Weiter", self.accept, True)
        self.ok.setEnabled(False)
        self.box.addWidget(label("Welche pseudonymisierten Dateien sollen wieder echte Namen bekommen? Es entsteht "
                                 "eine neue Kopie. Geschwärzte PDFs lassen sich nicht zurückübersetzen.", "info"))
        self.box.addWidget(drop)
        self.box.addLayout(row(button("Dateien auswählen …", self.pick), None))
        self.box.addWidget(self.list, 1)
        self.box.addLayout(row(None, button("Abbrechen", self.reject), self.ok))

    def add(self, inputs: list[Path]) -> None:
        good, _ = engine.collect_paths(inputs)
        known = {p for p, _ in self.paths}
        self.paths += [(p, r) for p, r in good if p not in known]
        self.list.clear()
        self.list.addItems([str(r) for _, r in self.paths])
        self.ok.setEnabled(bool(self.paths))

    def pick(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Dateien auswählen", "",
                                                "Excel, CSV und Word (*.xlsx *.xls *.csv *.docx *.doc)")
        self.add([Path(n) for n in names])


# ---- Dateibild und PDF-Seite ---------------------------------------------
class FileImage(QWidget):
    """Abbild der ausgewählten Datei: PDF als echte Seite, sonst eine Zeichnung.

    Balken zeigen, ob die Datei schon pseudonymisiert ist.
    """

    def __init__(self):
        super().__init__()
        self.image, self.table, self.done = QImage(), False, False

    def show_file(self, entry: history.FileRecord | None, done: bool) -> None:
        self.image, self.done = QImage(), done
        suffix = Path(entry.source).suffix.lower() if entry else ""
        self.table = suffix in (".xlsx", ".xls", ".csv")
        path = Path(entry.target if done else entry.source) if entry else None
        if suffix == ".pdf" and path and path.exists():
            try:
                data, w, h, stride = pdf.render(path.read_bytes(), 0, 60)
                self.image = QImage(data, w, h, stride, QImage.Format.Format_RGB888).copy()
            except Exception:                   # nur ein Vorschaubild: dann eben die Zeichnung
                pass
        self.setVisible(entry is not None)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#111315"))
        painter.drawRoundedRect(self.rect(), 6, 6)
        painter.setClipRect(self.rect())
        bar, line = QColor("#111111" if self.done else "#8d949c"), QColor("#c9ccd0")
        if not self.image.isNull():
            width = min(190, self.width() - 60)
            target = QRectF((self.width() - width) / 2, 20, width, width * self.image.height() / self.image.width())
            painter.drawImage(target, self.image)
        elif self.table:
            sheet = QRectF((self.width() - 200) / 2, 30, 200, 160)
            painter.fillRect(sheet, QColor("white"))
            painter.fillRect(QRectF(sheet.x(), sheet.y(), 200, 22), QColor("#e4e7ea"))
            for i, w in enumerate((52, 44, 58, 40, 50)):
                y = sheet.y() + 34 + i * 26
                painter.fillRect(QRectF(sheet.x() + 14, y, w, 10), bar)
                painter.fillRect(QRectF(sheet.x() + 96, y + 3, 36, 4), line)
                painter.fillRect(QRectF(sheet.x() + 154, y + 3, 26, 4), line)
                painter.fillRect(QRectF(sheet.x(), y + 18, 200, 1), QColor("#e4e7ea"))
        else:
            sheet = QRectF((self.width() - 176) / 2, 22, 176, 180)
            painter.fillRect(sheet, QColor("white"))
            for x, y, w, h, c in ((18, 18, 62, 11, bar), (18, 38, 78, 4, line), (18, 51, 60, 4, line),
                                  (18, 72, 70, 9, QColor("#43484e")), (18, 95, 140, 4, line), (18, 111, 78, 4, line),
                                  (102, 107, 54, 11, bar), (18, 124, 58, 11, bar), (82, 128, 76, 4, line),
                                  (18, 144, 140, 4, line)):
                painter.fillRect(QRectF(sheet.x() + x, sheet.y() + y, w, h), c)
        painter.end()


class PageView(QWidget):
    """Eine PDF-Seite mit Balken. Eigene Balken lassen sich ziehen, verschieben und ändern."""
    changed = Signal()                          # eigene Balken oder Auswahl haben sich geändert

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.image, self.bars, self.manual = QImage(), [], []
        self.file, self.number, self.scale = None, 0, 1.5       # scale: Bildpunkte je PDF-Punkt
        self.drawing = True
        self.selected: int | None = None        # Nummer des ausgewählten eigenen Balkens
        self.highlight = ""                     # Beschriftung, deren Balken umrandet werden
        self._history: dict[tuple[int, int], list[list]] = {}
        self._start: QPointF | None = None
        self._current: QPointF | None = None
        self._grab = ""                         # "neu", "schieben" oder Ecke "lo", "ro", "lu", "ru"
        self._before: tuple = ()
        self.set_drawing(True)

    def set_drawing(self, on: bool) -> None:
        self.drawing = on
        self.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)

    def show_page(self, file: engine.SourceFile, number: int, bars: list) -> None:
        self.file, self.number, self.bars = file, number, bars
        self.manual = file.manual.setdefault(number, [])
        self.selected, self.highlight, self._start = None, "", None
        self.set_scale(self.scale)
        self.changed.emit()

    def set_scale(self, scale: float) -> None:
        self.scale = max(0.5, min(4.0, scale))
        ratio = self.devicePixelRatioF()
        data, width, height, stride = pdf.render(self.file.data, self.number, round(72 * self.scale * ratio))
        self.image = QImage(data, width, height, stride, QImage.Format.Format_RGB888).copy()
        self.image.setDevicePixelRatio(ratio)
        self.setFixedSize(round(width / ratio), round(height / ratio))
        self.update()

    # ---- eigene Balken
    def _stack(self) -> list[list]:
        return self._history.setdefault((id(self.file), self.number), [])

    def _remember(self) -> None:
        self._stack().append(list(self.manual))

    def can_undo(self) -> bool:
        return bool(self.file and self._stack())

    def undo(self) -> None:
        if self.can_undo():
            self.manual[:] = self._stack().pop()
            self.selected = None
            self._notify()

    def remove(self, index: int | None = None) -> None:
        index = self.selected if index is None else index
        if index is not None and index < len(self.manual):
            self._remember()
            del self.manual[index]
            self.selected = None
            self._notify()

    def select(self, index: int | None, highlight: str = "") -> None:
        self.selected, self.highlight = index, highlight
        self.update()

    def _notify(self) -> None:
        self.update()
        self.changed.emit()

    # ---- Zeichnen
    def _screen(self, rect) -> QRectF:
        z = self.scale
        return QRectF(rect[0] * z, rect[1] * z, (rect[2] - rect[0]) * z, (rect[3] - rect[1]) * z)

    def _corners(self, area: QRectF) -> dict[str, QPointF]:
        return {"lo": area.topLeft(), "ro": area.topRight(), "lu": area.bottomLeft(), "ru": area.bottomRight()}

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.drawImage(0, 0, self.image)
        blue = QColor(theme.SELECTION_BLUE)
        for rect, text, angle in self.bars:
            area = self._screen(rect)
            painter.fillRect(area, QColor("black"))
            painter.save()
            painter.translate(area.center())
            painter.rotate(-angle)
            wide, high = (area.height(), area.width()) if angle in (90, 270) else (area.width(), area.height())
            font = painter.font()
            font.setPixelSize(max(5, int(min(high * 0.72, 1.7 * wide / max(len(text), 1)))))
            painter.setFont(font)
            painter.setPen(QColor("white" if text != address.BAR else "black"))
            painter.drawText(QRectF(-wide / 2, -high / 2, wide, high), Qt.AlignmentFlag.AlignCenter, text)
            painter.restore()
            if self.highlight and text == self.highlight:
                painter.setPen(QPen(blue, 2))
                painter.drawRect(area.adjusted(-2, -2, 2, 2))
        for i, rect in enumerate(self.manual):
            area = self._screen(rect)
            chosen = i == self.selected
            painter.fillRect(area, QColor(0, 0, 0, 185 if chosen else 255))
            if chosen:
                painter.setPen(QPen(blue, 2))
                painter.drawRect(area)
                painter.setBrush(QColor("white"))
                for corner in self._corners(area).values():
                    painter.drawRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8))
                painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._grab == "neu" and self._start and self._current:
            area = QRectF(self._start, self._current).normalized()
            painter.fillRect(area, QColor(0, 0, 0, 185))
            painter.setPen(QPen(blue, 2))
            painter.drawRect(area)
        painter.end()

    # ---- Maus und Tastatur
    def _hit(self, point: QPointF) -> int | None:
        return next((i for i in reversed(range(len(self.manual)))
                     if self._screen(self.manual[i]).contains(point)), None)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self._start = self._current = event.position()
        self._grab = "neu" if self.drawing else ""
        if self.selected is not None:           # Griffe gehen immer vor
            for name, corner in self._corners(self._screen(self.manual[self.selected])).items():
                if abs(corner.x() - point.x()) <= 8 and abs(corner.y() - point.y()) <= 8:
                    self._grab = name
        if not self._grab:
            self.selected = self._hit(point)
            self._grab = "schieben" if self.selected is not None else ""
        if self._grab not in ("", "neu"):
            self._before = self.manual[self.selected]
        self._notify()

    def mouseMoveEvent(self, event) -> None:
        if self._start is None:
            return
        self._current = event.position()
        if self._grab not in ("", "neu"):
            self.manual[self.selected] = self._moved()
        self.update()

    def _moved(self) -> tuple:
        dx = (self._current.x() - self._start.x()) / self.scale
        dy = (self._current.y() - self._start.y()) / self.scale
        x0, y0, x1, y1 = self._before
        if self._grab == "schieben":
            return x0 + dx, y0 + dy, x1 + dx, y1 + dy
        x0, x1 = (x0 + dx, x1) if self._grab[0] == "l" else (x0, x1 + dx)
        y0, y1 = (y0 + dy, y1) if self._grab[1] == "o" else (y0, y1 + dy)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def mouseReleaseEvent(self, event) -> None:
        if self._start is None:
            return
        self._current = event.position()
        if self._grab == "neu":
            area = QRectF(self._start, self._current).normalized() & QRectF(self.rect())
            if area.width() > 5 and area.height() > 5:
                z = self.scale
                self._remember()
                self.manual.append((area.left() / z, area.top() / z, area.right() / z, area.bottom() / z))
                self.selected = len(self.manual) - 1
            else:                               # nur geklickt: Balken auswählen
                self.selected = self._hit(self._current)
        elif self._grab:
            new = self._moved()
            self.manual[self.selected] = self._before
            if new != self._before and new[2] - new[0] > 2 and new[3] - new[1] > 2:
                self._remember()
                self.manual[self.selected] = new
        self._start = self._current = None
        self._grab = ""
        self._notify()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove()
        elif event.key() == Qt.Key.Key_Z and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.undo()
        else:
            super().keyPressEvent(event)
