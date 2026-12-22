"""Bedienoberfläche: Projekt -> Dateien -> Spalten -> Rückfragen -> Prüfen -> Ergebnis."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QProgressDialog, QPushButton, QRadioButton,
    QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

from . import __version__, engine, history, pdf
from .project import (FIRST, FULL, LAST, STYLE_CODE, STYLE_FAKE, ProjectStore, WrongPassword,
                      list_projects)
from .resolver import Question, Resolver, german_date
from .tables import NONE

APP_NAME = "Pseudonymisierer"
STATE_COLORS = {history.DONE: "#dff3e3", history.OPEN: "#eef0f3", history.CHANGED: "#fff4d6",
                history.NO_COPY: "#fff4d6", history.NO_SOURCE: "#eef0f3", history.LEAK: "#fbdcdc",
                history.FAILED: "#fbdcdc"}
PAGES = ["start", "files", "columns", "suggestions", "review", "preview", "result"]
KINDS = [(NONE, "Kein Name"), (FULL, "Ganzer Name"), (FIRST, "Vorname"), (LAST, "Nachname")]

STYLE = """
* { font-size: 14px; }
QMainWindow, QDialog, QStackedWidget, QScrollArea, #page { background: #f5f6f8; }
QLabel#title { font-size: 24px; font-weight: 600; color: #1d2733; }
QLabel#info { color: #55616e; }
QLabel#warn { background: #fff4d6; border: 1px solid #e8cf8a; border-radius: 6px; padding: 10px; color: #5b4500; }
QPushButton { padding: 9px 18px; border: 1px solid #c3cad2; border-radius: 6px; background: white; color: #1d2733; }
QPushButton:hover { background: #eef2f7; }
QPushButton:disabled { color: #a4acb5; background: #f0f1f3; }
QPushButton#primary { background: #1f5fbf; border-color: #1f5fbf; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #194f9f; }
QPushButton#primary:disabled { background: #a9bedd; border-color: #a9bedd; }
QFrame#drop { border: 2px dashed #8fa6c4; border-radius: 10px; background: white; }
QFrame#drop[active="true"] { border-color: #1f5fbf; background: #eaf2ff; }
QListWidget, QTreeWidget, QTableWidget { background: white; border: 1px solid #d5dae0; border-radius: 6px; }
QListWidget::item { padding: 8px; }
QComboBox { min-height: 28px; }
QLineEdit { padding: 6px; border: 1px solid #c3cad2; border-radius: 5px; background: white; }
"""


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def button(text: str, slot, primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
        b.setDefault(True)
    b.clicked.connect(lambda: slot())
    return b


def row(*items) -> QHBoxLayout:
    box = QHBoxLayout()
    for item in items:
        box.addStretch() if item is None else box.addWidget(item)
    return box


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int)
    status = Signal(str)

    def __init__(self, parent: QObject, job):
        super().__init__(parent)
        self._job = job

    def run(self) -> None:
        try:
            result = self._job(self.progress.emit)
        except Exception as e:                          # nie ohne Meldung abstürzen
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.done.emit(result)


class PasswordDialog(QDialog):
    def __init__(self, parent, project_name: str):
        super().__init__(parent)
        self.setWindowTitle("Projekt öffnen")
        self.edit = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.edit.setMinimumWidth(320)
        box = QVBoxLayout(self)
        box.addWidget(label(f"Passwort für „{project_name}“:"))
        box.addWidget(self.edit)
        box.addLayout(row(None, button("Abbrechen", self.reject), button("Öffnen", self.accept, True)))


class NewProjectDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Neues Projekt")
        self.setMinimumWidth(520)
        self.name = QLineEdit(placeholderText="z. B. Geschäft1 oder Privat")
        self.pw1 = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.pw2 = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.style_box = style_combo()
        self.error = label("", "warn")
        self.error.hide()
        form = QFormLayout()
        form.addRow("Projektname", self.name)
        form.addRow("Passwort", self.pw1)
        form.addRow("Passwort wiederholen", self.pw2)
        form.addRow("Pseudonyme", self.style_box)
        box = QVBoxLayout(self)
        box.addLayout(form)
        box.addWidget(label("Wichtig: Das Passwort bitte sicher aufbewahren. Ohne Passwort lassen "
                            "sich die echten Namen nicht wiederherstellen – auch nicht vom "
                            "Entwickler.", "warn"))
        box.addWidget(self.error)
        box.addLayout(row(None, button("Abbrechen", self.reject), button("Anlegen", self.check, True)))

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


def style_combo(current: str = STYLE_CODE) -> QComboBox:
    box = QComboBox()
    box.addItem("Nummern (Person_001)", STYLE_CODE)
    box.addItem("Realistische Ersatznamen (Clara Winterfeld)", STYLE_FAKE)
    box.setCurrentIndex(box.findData(current))
    return box


class QuestionDialog(QDialog):
    """Eine Rückfrage: Ist das dieselbe Person?"""

    def __init__(self, parent, question: Question):
        super().__init__(parent)
        self.setWindowTitle("Rückfrage")
        self.setMinimumWidth(560)
        self.choice: int | None = None
        self.group = QButtonGroup(self)
        box = QVBoxLayout(self)
        box.addWidget(label(f"Wer ist „{question.raw}“?", "title"))
        box.addWidget(label(question.text, "info"))
        area, inner = QScrollArea(), QWidget()
        inner.setObjectName("page")
        options = QVBoxLayout(inner)
        for person, reason in question.candidates:
            option = QRadioButton(f"Dieselbe Person wie „{person.display}“\n{reason}")
            self.group.addButton(option, person.id)
            options.addWidget(option)
        other = QRadioButton("Eine andere Person mit gleichem Namen" if question.same_name
                             else "Eine andere, neue Person")
        self.group.addButton(other, 0)
        options.addWidget(other)
        options.addStretch()
        area.setWidget(inner)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setMinimumHeight(min(90 + 55 * len(question.candidates), 380))
        box.addWidget(area)
        self.ok = button("Weiter", self.accept, True)
        self.ok.setEnabled(False)           # bewusst keine Vorauswahl
        self.group.idClicked.connect(lambda _: self.ok.setEnabled(True))
        box.addLayout(row(button("Vorgang abbrechen", self.reject), None, self.ok))

    def person_id(self) -> int | None:
        return self.group.checkedId() or None


class DropArea(QFrame):
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(130)
        text = label("Dateien oder Ordner hierher ziehen")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        QVBoxLayout(self).addWidget(text)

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


class RestoreDialog(QDialog):
    """Pseudonymisierte Dateien auswählen, die wieder echte Namen bekommen sollen."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Echte Namen wiederherstellen")
        self.setMinimumSize(560, 420)
        self.paths: list[tuple[Path, Path]] = []
        drop = DropArea()
        drop.dropped.connect(self.add)
        self.list = QListWidget()
        self.ok = button("Weiter", self.accept, True)
        self.ok.setEnabled(False)
        box = QVBoxLayout(self)
        box.addWidget(label("Welche pseudonymisierten Dateien sollen wieder echte Namen bekommen? Es entsteht "
                            "eine neue Kopie. Geschwärzte PDFs lassen sich nicht zurückübersetzen."))
        box.addWidget(drop)
        box.addLayout(row(button("Dateien auswählen …", self.pick), None))
        box.addWidget(self.list, 1)
        box.addLayout(row(None, button("Abbrechen", self.reject), self.ok))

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


class PageView(QWidget):
    """Eine PDF-Seite mit Balken; mit der Maus lassen sich eigene Balken ziehen."""
    DPI = 110

    def __init__(self):
        super().__init__()
        self.setMouseTracking(False)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.image, self.bars, self.manual = QImage(), [], []
        self.start = self.current = None

    def show_page(self, file: engine.SourceFile, number: int, bars: list) -> None:
        data, width, height, stride = pdf.render(file.data, number, self.DPI)
        self.image = QImage(data, width, height, stride, QImage.Format.Format_RGB888).copy()
        self.bars, self.manual = bars, file.manual.setdefault(number, [])
        self.start = self.current = None
        self.setFixedSize(width, height)
        self.update()

    def _screen(self, rect) -> QRectF:
        z = self.DPI / 72
        return QRectF(rect[0] * z, rect[1] * z, (rect[2] - rect[0]) * z, (rect[3] - rect[1]) * z)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.drawImage(0, 0, self.image)
        for rect, text, angle in self.bars:
            area = self._screen(rect)
            painter.fillRect(area, QColor("black"))
            painter.save()
            painter.translate(area.center())
            painter.rotate(-angle)
            wide, high = (area.height(), area.width()) if angle in (90, 270) else (area.width(), area.height())
            font = painter.font()
            font.setPixelSize(max(5, int(min(high * 0.75, 1.7 * wide / max(len(text), 1)))))
            painter.setFont(font)
            painter.setPen(QColor("white"))
            painter.drawText(QRectF(-wide / 2, -high / 2, wide, high), Qt.AlignmentFlag.AlignCenter, text)
            painter.restore()
        for rect in self.manual:
            painter.fillRect(self._screen(rect), QColor("#1a1a40"))
        if self.start and self.current:
            painter.setPen(QColor("#1f5fbf"))
            painter.fillRect(QRectF(self.start, self.current).normalized(), QColor(31, 95, 191, 90))
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = self.current = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self.start:
            self.current = event.position()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self.start:
            return
        area = QRectF(self.start, event.position()).normalized() & QRectF(self.rect())
        z = 72 / self.DPI
        if area.width() > 5 and area.height() > 5:
            self.manual.append((area.left() * z, area.top() * z, area.right() * z, area.bottom() * z))
        else:                                   # nur geklickt: eigenen Balken entfernen
            for rect in reversed(self.manual):
                if self._screen(rect).contains(event.position()):
                    self.manual.remove(rect)
                    break
        self.start = self.current = None
        self.update()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(980, 720)
        self.store: ProjectStore | None = None
        self.paths: list[tuple[Path, Path]] = []
        self.files: list[engine.SourceFile] = []
        self.scan: engine.Scan | None = None
        self.resolver: Resolver | None = None
        self.load_errors: list[engine.FileResult] = []
        self.busy: QProgressDialog | None = None
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self._build_start()
        self._build_files()
        self._build_columns()
        self._build_suggestions()
        self._build_review()
        self._build_preview()
        self._build_result()
        self.show_start()

    # ---- Hilfen ----------------------------------------------------------
    def _page(self, title: str, info: str) -> tuple[QVBoxLayout, QLabel, QLabel]:
        page = QWidget()
        page.setObjectName("page")
        box = QVBoxLayout(page)
        box.setContentsMargins(32, 26, 32, 26)
        box.setSpacing(12)
        head, sub = label(title, "title"), label(info, "info")
        box.addWidget(head)
        box.addWidget(sub)
        self.stack.addWidget(page)
        return box, head, sub

    def _go(self, page: str) -> None:
        self.stack.setCurrentIndex(PAGES.index(page))

    def _run(self, text: str, job, done, total: int = 0) -> None:
        """Lange Arbeit im Hintergrund, Oberfläche bleibt bedienbar."""
        self.busy = QProgressDialog(text, "", 0, total, self)
        self.busy.setCancelButton(None)
        self.busy.setWindowTitle(APP_NAME)
        self.busy.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.busy.setMinimumDuration(300)
        worker = Worker(self, job)

        def finish() -> None:
            if self.busy:
                self.busy.reset()
                self.busy.deleteLater()
                self.busy = None

        if total:
            worker.progress.connect(self.busy.setValue)
        worker.status.connect(self.busy.setLabelText)
        self.worker = worker
        worker.done.connect(lambda result: (finish(), done(result)))
        worker.failed.connect(lambda msg: (finish(), QMessageBox.critical(
            self, "Fehler", f"Das hat leider nicht geklappt.\n\n{msg}")))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    # ---- 1 Projekte ------------------------------------------------------
    def _build_start(self) -> None:
        box, _, _ = self._page("Projekte", "Innerhalb eines Projekts bekommt dieselbe Person immer "
                                           "dasselbe Pseudonym. Alles bleibt auf diesem Computer.")
        self.project_list = QListWidget()
        self.project_list.itemDoubleClicked.connect(lambda _: self.open_project())
        self.project_list.itemSelectionChanged.connect(
            lambda: self.open_button.setEnabled(bool(self.project_list.selectedItems())))
        box.addWidget(self.project_list, 1)
        self.open_button = button("Öffnen", self.open_project, True)
        box.addLayout(row(button("Neues Projekt …", self.new_project),
                          button("Sicherungsordner anzeigen", self.show_data_dir), None, self.open_button))
        box.addWidget(label(f"Version {__version__}", "info"))

    def show_start(self) -> None:
        self.store, self.files, self.scan, self.resolver = None, [], None, None
        self.paths, self.restoring = [], False
        self.project_list.clear()
        for name, path in list_projects():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.project_list.addItem(item)
        if self.project_list.count():
            self.project_list.setCurrentRow(0)
        self.open_button.setEnabled(self.project_list.count() > 0)
        self._go("start")

    def show_data_dir(self) -> None:
        from .project import data_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))

    def new_project(self) -> None:
        dialog = NewProjectDialog(self)
        if dialog.exec():
            self.store = ProjectStore.create(dialog.name.text().strip(), dialog.pw1.text(),
                                             dialog.style_box.currentData())
            self.show_files()

    def open_project(self) -> None:
        item = self.project_list.currentItem()
        if not item:
            return
        dialog = PasswordDialog(self, item.text())
        while dialog.exec():
            try:
                self.store = ProjectStore.open(Path(item.data(Qt.ItemDataRole.UserRole)), dialog.edit.text())
            except WrongPassword:
                QMessageBox.warning(self, "Falsches Passwort", "Das Passwort stimmt nicht.")
                dialog.edit.clear()
                continue
            except (ValueError, KeyError, TypeError, OSError):
                QMessageBox.critical(self, "Fehler", "Die Projektdatei ist beschädigt. Im "
                                     "Sicherungsordner liegt eine ältere Fassung mit der Endung .bak.")
                return
            self.show_files()
            return

    # ---- 2 Dateien -------------------------------------------------------
    def _build_files(self) -> None:
        box, self.files_title, self.files_info = self._page("", "")
        self.style_box = style_combo()
        box.addLayout(row(button("Bekannte Namen …", self.show_names),
                          button("Echte Namen wiederherstellen …", self.restore_files), None,
                          label("Pseudonyme:", wrap=False), self.style_box))
        drop = DropArea()
        drop.setMinimumHeight(90)
        drop.dropped.connect(self.add_paths)
        box.addWidget(drop)
        box.addLayout(row(button("Dateien auswählen …", self.pick_files),
                          button("Ordner auswählen …", self.pick_folder), None))
        self.file_table = make_table(["Auswahl", "Datei", "Status", "Personen", "Zuletzt verarbeitet"], 0)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.itemChanged.connect(lambda _: self._count_chosen())
        self.file_table.itemSelectionChanged.connect(self._update_actions)
        self.file_table.itemDoubleClicked.connect(lambda _: self.open_copy())
        box.addWidget(self.file_table, 1)
        self.copy_button = button("Kopie öffnen", self.open_copy)
        self.reveal_button = button("Ordner der Kopie zeigen", self.reveal_copy)
        self.remove_button = button("Aus Liste entfernen", self.remove_files)
        box.addLayout(row(self.copy_button, self.reveal_button, self.remove_button, None))
        self.next_button = button("", self.analyze, True)
        box.addLayout(row(button("Projekt schließen", self.show_start), None, self.next_button))

    def show_files(self) -> None:
        self.files_title.setText(f"Projekt „{self.store.project.name}“")
        self.style_box.setCurrentIndex(self.style_box.findData(self.store.project.style))
        self._update_files()
        self._go("files")

    def _update_files(self) -> None:
        """Dateiliste mit aktuellem Stand; wartende Dateien sind schon angekreuzt."""
        records = self.store.project.files
        states = {k: r.state() for k, r in records.items()}
        self.file_table.blockSignals(True)
        self.file_table.setRowCount(len(records))
        for r, (key, entry) in enumerate(records.items()):
            state = states[key]
            self.file_table.setItem(r, 0, check_item(state in history.PENDING, key,
                                                     enabled=state != history.NO_SOURCE))
            for c, text in enumerate((entry.relative, history.LABELS[state],
                                      str(entry.persons) if entry.done_at else "–", entry.when or "–"), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(entry.problem or entry.source)
                if c == 2:
                    item.setBackground(QColor(STATE_COLORS[state]))
                self.file_table.setItem(r, c, item)
        self.file_table.blockSignals(False)
        done = sum(1 for s in states.values() if s == history.DONE)
        count = f"{done} von {len(records)} Dateien fertig, " if records else ""
        self.files_info.setText(
            f"{count}{len(self.store.project.persons)} bekannte Personen. Unterstützt werden Excel, CSV, "
            "Word und PDF. Die Originaldateien werden nie verändert.")
        self._count_chosen()
        self._update_actions()

    def _chosen(self) -> list[str]:
        return [self.file_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                for r in range(self.file_table.rowCount())
                if self.file_table.item(r, 0).flags() & Qt.ItemFlag.ItemIsEnabled
                and self.file_table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _count_chosen(self) -> None:
        count = len(self._chosen())
        self.next_button.setEnabled(count > 0)
        self.next_button.setText("Keine Datei ausgewählt" if not count else
                                 "1 Datei pseudonymisieren" if count == 1 else f"{count} Dateien pseudonymisieren")

    def _selected(self) -> list[str]:
        rows = sorted({i.row() for i in self.file_table.selectedIndexes()})
        return [self.file_table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _update_actions(self) -> None:
        picked = [self.store.project.files[k] for k in self._selected()] if self.store else []
        has_copy = len(picked) == 1 and bool(picked[0].target) and Path(picked[0].target).exists()
        self.copy_button.setEnabled(has_copy)
        self.reveal_button.setEnabled(has_copy)
        self.remove_button.setEnabled(bool(picked))

    def open_copy(self) -> None:
        if self.copy_button.isEnabled():
            target = self.store.project.files[self._selected()[0]].target
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    def reveal_copy(self) -> None:
        target = Path(self.store.project.files[self._selected()[0]].target)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))

    def remove_files(self) -> None:
        """Nur aus der Liste. Original, Kopie und bekannte Namen bleiben erhalten."""
        for key in self._selected():
            self.store.project.files.pop(key, None)
        self._save_list()
        self._update_files()

    def _save_list(self) -> None:
        try:
            self.store.save()
        except OSError as e:
            QMessageBox.warning(self, "Dateiliste", "Die Dateiliste konnte nicht gespeichert werden: "
                                                    f"{e.strerror}")

    def add_paths(self, inputs: list[Path]) -> None:
        good, other = engine.collect_paths(inputs)
        if history.add(self.store.project.files, good):
            self._save_list()
        self._update_files()
        if other:
            names = "\n".join(p.name for p in other[:10]) + ("\n…" if len(other) > 10 else "")
            QMessageBox.information(self, "Nicht unterstützte Dateien",
                                    f"Diese Dateien werden NICHT verarbeitet:\n\n{names}")

    def restore_files(self) -> None:
        dialog = RestoreDialog(self)
        if dialog.exec():
            self._read_files(dialog.paths, restoring=True)

    def pick_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Dateien auswählen", "",
                                                "Excel, CSV, Word und PDF (*.xlsx *.xls *.csv *.docx *.doc *.pdf)")
        if names:
            self.add_paths([Path(n) for n in names])

    def pick_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Ordner auswählen")
        if name:
            self.add_paths([Path(name)])

    def show_names(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Bekannte Namen")
        dialog.resize(760, 480)
        persons = list(self.store.project.persons.values())
        table = make_table(["Echter Name", "Geburtsdatum", "Nummer", "Ersatzname", "Gefundene Schreibweisen"], len(persons))
        for r, p in enumerate(persons):
            for c, text in enumerate((p.display, ", ".join(map(german_date, p.births)), f"Person_{p.id:03d}", f"{p.fake_first} {p.fake_last}",
                                      " | ".join(p.aliases))):
                table.setItem(r, c, QTableWidgetItem(text))
        box = QVBoxLayout(dialog)
        box.addWidget(table)
        box.addLayout(row(None, button("Schließen", dialog.accept, True)))
        dialog.exec()

    # ---- 3 Spalten -------------------------------------------------------
    def analyze(self) -> None:
        records = [self.store.project.files[k] for k in self._chosen()]
        self._read_files([(Path(r.source), Path(r.relative)) for r in records], restoring=False)

    def _read_files(self, paths: list[tuple[Path, Path]], restoring: bool) -> None:
        self.paths, self.restoring = paths, restoring
        project = self.store.project

        def job(progress):
            files, errors = [], []
            for i, (path, relative) in enumerate(paths):
                try:
                    files.append(engine.load(path, relative, project, self.worker.status.emit))
                except engine.FileProblem as e:
                    errors.append(engine.FileResult(path, error=str(e)))
                progress(i + 1)
            return files, errors

        self._run("Dateien werden gelesen …", job, self._analyzed, len(paths))

    def _analyzed(self, result) -> None:
        self.files, self.load_errors = result
        for file in self.files:                 # früher gezogene Balken bei unverändertem PDF
            entry = self.store.project.files.get(history.key(file.path))
            if file.is_pdf and entry and entry.digest == file.digest:
                file.manual = {int(n): [tuple(r) for r in bars] for n, bars in entry.manual.items()}
        if not self.files:
            self._finished([])
        elif self.restoring:
            self._export_restore()
        elif any(f.tables for f in self.files):
            self.show_columns()
        else:
            self.search_names()

    def _build_columns(self) -> None:
        box, _, _ = self._page("Spalten prüfen", "In welchen Spalten stehen Namen? Erkannte Spalten sind "
                               "schon ausgewählt, gelb markierte bitte ansehen. Bei Bedarf rechts ändern.")
        self.column_warning = label("", "warn")
        box.addWidget(self.column_warning)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Datei / Blatt / Spalte", "Beispiele", "Enthält"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        box.addWidget(self.tree, 1)
        box.addLayout(row(button("Zurück", lambda: self._go("files")), None,
                          button("Weiter", self.search_names, True)))

    def show_columns(self) -> None:
        self.tree.clear()
        for file in (f for f in self.files if f.tables):
            top = QTreeWidgetItem([str(file.relative)])
            self.tree.addTopLevelItem(top)
            for table in file.tables:
                name = table.name + (" (ausgeblendet)" if table.hidden else "")
                node = QTreeWidgetItem([name])
                if not file.csv_format:
                    top.addChild(node)
                else:
                    node = top
                for col in table.columns:
                    item = QTreeWidgetItem([col.header, " · ".join(col.examples)])
                    node.addChild(item)
                    combo = QComboBox()
                    for value, text in KINDS:
                        combo.addItem(text, value)
                    combo.setCurrentIndex(combo.findData(col.kind))
                    combo.currentIndexChanged.connect(
                        lambda _, col=col, combo=combo: self._set_kind(col, combo.currentData()))
                    self.tree.setItemWidget(item, 2, combo)
                    if col.note:
                        item.setText(1, f"{item.text(1)}   ({col.note})")
                    if not col.sure:
                        for c in range(3):
                            item.setBackground(c, QColor("#fff4d6"))
        self.tree.expandAll()
        self.tree.setColumnWidth(0, 330)
        self.tree.setColumnWidth(1, 400)
        self._update_column_warning()
        self._go("columns")

    def _set_kind(self, col, kind: str) -> None:
        col.kind = kind
        self._update_column_warning()

    def _update_column_warning(self) -> None:
        missing = [f"{f.relative.name} → {t.name}" if not f.csv_format else f.relative.name
                   for f in self.files for t in f.tables
                   if t.columns and all(c.kind == NONE for c in t.columns)]
        self.column_warning.setVisible(bool(missing))
        self.column_warning.setText("Hier ist noch keine Namensspalte ausgewählt: "
                                    + ", ".join(missing[:6]) + (" …" if len(missing) > 6 else ""))

    # ---- 4 Vorschläge aus Dokumenten -------------------------------------
    def search_names(self) -> None:
        project = self.store.project
        self._run("Namen werden gesucht …", lambda _: engine.Scan(self.files, project), self._searched)

    def _searched(self, scan: engine.Scan) -> None:
        self.scan = scan
        if scan.documents:
            self.show_suggestions()
        else:
            self.compare_names()

    def _build_suggestions(self) -> None:
        box, _, self.suggest_info = self._page("Vorschläge aus den Dokumenten", "")
        self.suggest = make_table(["Ersetzen", "Vielleicht ein Name", "Anzahl", "Textstelle"], 0)
        self.suggest.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.suggest.setWordWrap(True)
        box.addWidget(self.suggest, 1)
        box.addLayout(row(button("Alle ankreuzen", lambda: self._check_all(True)),
                          button("Alle abwählen", lambda: self._check_all(False)), None))
        box.addWidget(label("Sicher gefunden", "info"))
        self.sure_list = label("")
        area = QScrollArea()
        area.setWidget(self.sure_list)
        area.setWidgetResizable(True)
        area.setMaximumHeight(90)
        self.sure_list.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.sure_list.setMargin(8)
        box.addWidget(area)
        self.extra_name = QLineEdit(placeholderText="Fehlt ein Name? Hier eintragen, z. B. Erika Beispiel")
        self.extra_name.returnPressed.connect(self.add_extra)
        box.addLayout(row(self.extra_name, button("Hinzufügen", self.add_extra)))
        box.addLayout(row(button("Zurück", self._back_from_suggestions), None,
                          button("Weiter", self.suggestions_done, True)))

    def _back_from_suggestions(self) -> None:
        self._go("columns" if any(f.tables for f in self.files) else "files")

    def show_suggestions(self) -> None:
        items = self.scan.suggestions
        self.suggest.setRowCount(len(items))
        for r, item in enumerate(items):
            self.suggest.setItem(r, 0, check_item(item.accepted, r))
            for c, text in enumerate((item.raw, str(item.count), "\n".join(item.contexts)), 1):
                self.suggest.setItem(r, c, QTableWidgetItem(text))
        self.suggest.resizeRowsToContents()
        sure = dict.fromkeys(h.raw for _, h in self.scan.hits if h.sure)
        self.sure_list.setText(", ".join(sure) or "–")
        self.suggest_info.setText(
            "Bei diesen Wörtern ist sich die App nicht sicher. Häkchen entfernen, wenn es kein Name ist."
            if items else "Es gibt keine unsicheren Funde. Bitte prüfen, ob unten ein Name fehlt.")
        self._go("suggestions")

    def _check_all(self, on: bool) -> None:
        for r in range(self.suggest.rowCount()):
            self.suggest.item(r, 0).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _read_suggestions(self) -> None:
        for r, item in enumerate(self.scan.suggestions):
            item.accepted = self.suggest.item(r, 0).checkState() == Qt.CheckState.Checked

    def add_extra(self) -> None:
        name = self.extra_name.text().strip()
        if len(name) < 2:
            return
        self._read_suggestions()

        def done(count: int) -> None:
            self.show_suggestions()
            if count:
                self.extra_name.clear()
            else:
                QMessageBox.information(self, "Nicht gefunden",
                                        f"„{name}“ kommt in den Dokumenten nicht vor. Bitte die "
                                        "Schreibweise prüfen.")

        self._run("Name wird gesucht …", lambda _: self.scan.add_name(name), done)

    def suggestions_done(self) -> None:
        self._read_suggestions()
        self.compare_names()

    # ---- Rückfragen und Prüfen -------------------------------------------
    def compare_names(self) -> None:
        self._run("Namen werden verglichen …", lambda _: self.scan.resolver(), self._compared)

    def _compared(self, resolver: Resolver) -> None:
        self.resolver = resolver
        while question := resolver.next_question():
            dialog = QuestionDialog(self, question)
            if not dialog.exec():
                return                      # zurück zur vorigen Seite, nichts gespeichert
            resolver.answer(dialog.person_id())
        self.show_review()

    def _build_review(self) -> None:
        box, _, self.review_info = self._page("Namen prüfen", "")
        self.review_next = button("", self.review_done, True)
        self.review = make_table(["Ersetzen", "Gefunden", "Person", "Pseudonym"], 0)
        box.addWidget(self.review, 1)
        box.addLayout(row(button("Zurück", self._back_from_review), None,
                          self.review_next))

    def _back_from_review(self) -> None:
        self._go("suggestions") if self.scan.documents else self._go("columns")

    def show_review(self) -> None:
        project = self.resolver.project
        project.style = self.style_box.currentData()
        spellings: dict[int, dict[str, None]] = {}
        refs = [s.ref for hit in self.scan.cells for s in hit.segments] + [h.ref for _, h in self.scan.hits]
        for ref in refs:
            if ref is not None and ref.pid is not None:
                spellings.setdefault(ref.pid, {})[ref.raw] = None
        self.review.setRowCount(len(spellings))
        for r, (pid, raws) in enumerate(sorted(spellings.items())):
            # Schon bekannte Personen sind in früheren Dateien ersetzt worden: nicht mehr abwählbar
            self.review.setItem(r, 0, check_item(True, pid, enabled=pid not in self.store.project.persons))
            person = project.persons[pid]
            shown = person.display + (f" (geb. {german_date(person.births[0])})" if len(
                project.key_index().get(person.name.key, ())) > 1 and person.births else "")
            for c, text in enumerate((" | ".join(raws), shown, project.pseudonym(pid)), 1):
                self.review.setItem(r, c, QTableWidgetItem(text))
        self.review_next.setText("Weiter" if self._pdf_pages() else "Kopien speichern …")
        self.review_info.setText(f"{len(spellings)} Personen gefunden. Falls etwas kein Name ist "
                                 "(z. B. „Zwischensumme“), das Häkchen entfernen.")
        self._go("review")

    def _unchecked(self) -> set[int]:
        return {self.review.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.review.rowCount())
                if self.review.item(r, 0).checkState() != Qt.CheckState.Checked}

    def review_done(self) -> None:
        if self._pdf_pages():
            self.show_preview()
        else:
            self.export()

    # ---- PDF-Vorschau ----------------------------------------------------
    def _pdf_pages(self) -> list[tuple[engine.SourceFile, int]]:
        return [(f, n) for f in self.files if f.is_pdf for n in range(pdf.page_count(f.data))]

    def _build_preview(self) -> None:
        box, _, self.preview_info = self._page("PDF-Seiten ansehen", "")
        box.addWidget(label("Unterschriften, Stempel und Handschrift erkennt die App nicht. Bitte mit "
                            "gedrückter Maustaste einen Balken darüberziehen. Ein Klick auf einen selbst "
                            "gezogenen Balken entfernt ihn wieder.", "warn"))
        self.page_view = PageView()
        area = QScrollArea()
        area.setWidget(self.page_view)
        area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.preview_area = area
        box.addWidget(area, 1)
        self.page_back = button("◀ Vorige Seite", lambda: self._turn(-1))
        self.page_next = button("Nächste Seite ▶", lambda: self._turn(1))
        box.addLayout(row(button("Zurück", lambda: self._go("review")), None, self.page_back, self.page_next,
                          None, button("Kopien speichern …", self.export, True)))

    def show_preview(self) -> None:
        self.preview_pages, self.preview_at = self._pdf_pages(), 0
        skip = self._unchecked()
        self.preview_bars = {id(f): engine.preview_bars(self.scan, self.resolver.project, f, skip)
                             for f in self.files if f.is_pdf}
        self._turn(0)
        self._go("preview")

    def _turn(self, step: int) -> None:
        self.preview_at += step
        file, number = self.preview_pages[self.preview_at]
        self.page_view.show_page(file, number, self.preview_bars[id(file)].get(number, []))
        self.preview_area.verticalScrollBar().setValue(0)
        self.page_back.setEnabled(self.preview_at > 0)
        self.page_next.setEnabled(self.preview_at < len(self.preview_pages) - 1)
        self.preview_info.setText(f"{file.relative} – Seite {number + 1}   "
                                  f"({self.preview_at + 1} von {len(self.preview_pages)})")

    # ---- 5 Speichern -----------------------------------------------------
    def _choose_folder(self) -> Path | None:
        start = self.store.project.last_output or str(self.paths[0][0].parent)
        name = QFileDialog.getExistingDirectory(self, "Wohin sollen die Kopien gespeichert werden?", start)
        if not name:
            return None
        folder = Path(name)
        if engine.is_cloud_path(folder):
            answer = QMessageBox.question(
                self, "Cloud-Ordner", "Dieser Ordner gehört vermutlich zu einem Cloud-Dienst wie OneDrive. "
                "Die Dateien würden dann ins Internet hochgeladen.\n\nTrotzdem hier speichern?")
            if answer != QMessageBox.StandardButton.Yes:
                return None
        return folder

    def export(self) -> None:
        folder = self._choose_folder()
        if not folder:
            return
        resolver = self.resolver
        resolver.exclude(self._unchecked())
        resolver.project.last_output = str(folder)
        # Erst die Zuordnung sichern, dann Dateien schreiben: sonst wäre sie evtl. verloren.
        previous, self.store.project = self.store.project, resolver.project
        try:
            self.store.save()
        except OSError as e:
            self.store.project = previous
            QMessageBox.critical(self, "Fehler", f"Das Projekt konnte nicht gespeichert werden: {e.strerror}")
            return
        self._run("Kopien werden geschrieben …",
                  lambda progress: engine.pseudonymize(self.scan, resolver.project, folder, progress),
                  lambda results: self._finished(results, folder), len(self.files))

    def _finished(self, results: list[engine.FileResult], folder: Path | None = None) -> None:
        """Stand jeder Datei im Projekt festhalten, dann Ergebnis zeigen."""
        if not self.restoring:
            read = {history.key(f.path): f for f in self.files}
            for result in self.load_errors + results:
                history.record(self.store.project.files, result, read.get(history.key(result.source)))
            self._save_list()
        self.show_result(self.load_errors + results, folder)

    def _export_restore(self) -> None:
        folder = self._choose_folder()
        if folder:
            self._run("Echte Namen werden eingesetzt …",
                      lambda progress: engine.restore(self.files, self.store.project, folder, progress),
                      lambda results: self.show_result(self.load_errors + results, folder), len(self.files))

    def _build_result(self) -> None:
        box, self.result_title, self.result_info = self._page("", "")
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels(["Datei", "Ergebnis"])
        self.result_tree.setWordWrap(True)
        box.addWidget(self.result_tree, 1)
        self.folder_button = button("Ordner öffnen", self.open_folder)
        box.addLayout(row(button("Zur Dateiliste", self.show_files), None, self.folder_button,
                          button("Fertig", self.show_start, True)))

    def open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def show_result(self, results: list[engine.FileResult], folder: Path | None = None) -> None:
        self.folder = folder
        self.folder_button.setVisible(folder is not None)
        self.result_tree.clear()
        problems = 0
        for res in results:
            if res.error:
                status, color = "Nicht verarbeitet", "#fbdcdc"
            elif res.leaks:
                status, color = "ACHTUNG: noch echte Namen enthalten", "#fbdcdc"
            elif res.hints:
                status, color = f"{res.replaced} Stellen ersetzt – bitte Hinweise ansehen", "#fff4d6"
            else:
                status, color = f"{res.replaced} Stellen ersetzt", "#dff3e3"
            problems += bool(res.error or res.leaks or res.hints)
            item = QTreeWidgetItem([(res.target or res.source).name, status])
            for c in range(2):
                item.setBackground(c, QColor(color))
            for text in ([res.error] if res.error else []) + res.leaks + res.hints:
                item.addChild(QTreeWidgetItem(["", text]))
            self.result_tree.addTopLevelItem(item)
        self.result_tree.expandAll()
        self.result_tree.setColumnWidth(0, 380)
        self.result_title.setText("Fertig" if not problems else "Fertig – bitte Hinweise ansehen")
        self.result_info.setText("Bitte die Kopien vor dem Weitergeben kurz ansehen. Ersetzt werden nur "
                                 "Namen – Geburtsdatum, Geschlecht, Adressen usw. bleiben stehen."
                                 if not self.restoring else
                                 "Diese Dateien enthalten wieder echte Namen.")
        self._go("result")


def check_item(checked: bool, data, enabled: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled if enabled
                  else Qt.ItemFlag.NoItemFlags)
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    item.setData(Qt.ItemDataRole.UserRole, data)
    return item


def make_table(headers: list[str], rows: int) -> QTableWidget:
    table = QTableWidget(rows, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    if headers[0] in ("Ersetzen", "Auswahl"):
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    return table


def make_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    palette = QPalette()                    # helles Aussehen, unabhängig vom Dunkelmodus
    for role, color in ((QPalette.ColorRole.Window, "#f5f6f8"), (QPalette.ColorRole.Base, "#ffffff"),
                        (QPalette.ColorRole.Text, "#1d2733"), (QPalette.ColorRole.WindowText, "#1d2733"),
                        (QPalette.ColorRole.Button, "#ffffff"), (QPalette.ColorRole.ButtonText, "#1d2733"),
                        (QPalette.ColorRole.AlternateBase, "#f5f6f8"),
                        (QPalette.ColorRole.PlaceholderText, "#8a94a0")):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    return app


def main() -> int:
    app = make_app()
    window = MainWindow()
    window.show()
    if "--selbsttest" in sys.argv:          # vom Build genutzt: funktioniert die fertige App wirklich?
        from .detect import detect
        from .blocks import Block
        from .names import PhraseIndex
        app.processEvents()
        hits = detect([Block("", 0, "Gestern rief Sabine Köhler aus Bonn an.")], PhraseIndex())
        if [h.raw for h in hits] != ["Sabine Köhler"]:
            return 3
        return 0 if "Sabine Köhler" in pdf.self_test("Gestern rief Sabine Köhler aus Bonn an.") else 4
    return app.exec()
