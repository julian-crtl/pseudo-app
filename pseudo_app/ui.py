"""Bedienoberfläche: Projekt -> Dateien -> Spalten -> Rückfragen -> Prüfen -> Ergebnis."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QProgressDialog, QPushButton, QRadioButton,
    QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

from . import __version__, engine
from .names import parse_name
from .project import (FIRST, FULL, LAST, STYLE_CODE, STYLE_FAKE, ProjectStore, WrongPassword,
                      list_projects)
from .resolver import Question, Resolver
from .tables import NONE

APP_NAME = "Pseudonymisierer"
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
        times = "einmal" if question.count == 1 else f"{question.count}-mal"
        box.addWidget(label(f"Wer ist „{question.raw}“?", "title"))
        box.addWidget(label(f"Der Name kommt {times} vor und ähnelt einem bekannten Namen.", "info"))
        area, inner = QScrollArea(), QWidget()
        inner.setObjectName("page")
        options = QVBoxLayout(inner)
        for person, reason in question.candidates:
            option = QRadioButton(f"Dieselbe Person wie „{person.display}“\n{reason}")
            self.group.addButton(option, person.id)
            options.addWidget(option)
        other = QRadioButton("Eine andere, neue Person")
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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(980, 720)
        self.store: ProjectStore | None = None
        self.paths: list[tuple[Path, Path]] = []
        self.files: list[engine.SourceFile] = []
        self.hits: list[engine.CellHit] = []
        self.resolver: Resolver | None = None
        self.load_errors: list[engine.FileResult] = []
        self.busy: QProgressDialog | None = None
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self._build_start()
        self._build_files()
        self._build_columns()
        self._build_review()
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
        self.store, self.files, self.hits, self.resolver = None, [], [], None
        self.paths = []
        self.project_list.clear()
        for name, path in list_projects():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.project_list.addItem(item)
        if self.project_list.count():
            self.project_list.setCurrentRow(0)
        self.open_button.setEnabled(self.project_list.count() > 0)
        self.stack.setCurrentIndex(0)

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
        self.mode_do = QRadioButton("Namen durch Pseudonyme ersetzen")
        self.mode_undo = QRadioButton("Echte Namen wiederherstellen")
        self.mode_do.setChecked(True)
        self.mode_do.toggled.connect(lambda _: self._update_files())
        self.style_box = style_combo()
        box.addLayout(row(self.mode_do, self.mode_undo, None, label("Pseudonyme:", wrap=False), self.style_box))
        drop = DropArea()
        drop.dropped.connect(self.add_paths)
        box.addWidget(drop)
        box.addLayout(row(button("Dateien auswählen …", self.pick_files),
                          button("Ordner auswählen …", self.pick_folder), None,
                          button("Liste leeren", self.clear_paths)))
        self.file_list = QListWidget()
        box.addWidget(self.file_list, 1)
        self.next_button = button("Weiter", self.analyze, True)
        box.addLayout(row(button("Projekt schließen", self.show_start),
                          button("Bekannte Namen …", self.show_names), None, self.next_button))

    def show_files(self) -> None:
        self.paths = []
        self.files_title.setText(f"Projekt „{self.store.project.name}“")
        self.style_box.setCurrentIndex(self.style_box.findData(self.store.project.style))
        self.mode_do.setChecked(True)
        self._update_files()
        self.stack.setCurrentIndex(1)

    def _update_files(self) -> None:
        self.file_list.clear()
        self.file_list.addItems([str(rel) for _, rel in self.paths])
        self.next_button.setEnabled(bool(self.paths))
        self.style_box.setEnabled(self.mode_do.isChecked())
        self.files_info.setText(
            f"{len(self.store.project.persons) if self.store else 0} bekannte Personen. "
            "Unterstützt werden derzeit Excel (.xlsx, .xls) und CSV. "
            "Die Originaldateien werden nie verändert.")

    def add_paths(self, inputs: list[Path]) -> None:
        good, other = engine.collect_paths(inputs)
        known = {p.resolve() for p, _ in self.paths}
        self.paths += [(p, r) for p, r in good if p.resolve() not in known]
        self._update_files()
        if other:
            names = "\n".join(p.name for p in other[:10]) + ("\n…" if len(other) > 10 else "")
            QMessageBox.information(self, "Nicht unterstützte Dateien",
                                    "Diese Dateien werden NICHT verarbeitet (Word und PDF folgen in "
                                    f"einer späteren Version):\n\n{names}")

    def pick_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Dateien auswählen", "",
                                                "Tabellen (*.xlsx *.xls *.csv)")
        if names:
            self.add_paths([Path(n) for n in names])

    def pick_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Ordner auswählen")
        if name:
            self.add_paths([Path(name)])

    def clear_paths(self) -> None:
        self.paths = []
        self._update_files()

    def show_names(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Bekannte Namen")
        dialog.resize(760, 480)
        persons = list(self.store.project.persons.values())
        table = make_table(["Echter Name", "Nummer", "Ersatzname", "Gefundene Schreibweisen"], len(persons))
        for r, p in enumerate(persons):
            for c, text in enumerate((p.display, f"Person_{p.id:03d}", f"{p.fake_first} {p.fake_last}",
                                      " | ".join(p.aliases))):
                table.setItem(r, c, QTableWidgetItem(text))
        box = QVBoxLayout(dialog)
        box.addWidget(table)
        box.addLayout(row(None, button("Schließen", dialog.accept, True)))
        dialog.exec()

    # ---- 3 Spalten -------------------------------------------------------
    def analyze(self) -> None:
        project, paths = self.store.project, list(self.paths)

        def job(progress):
            files, errors = [], []
            for i, (path, relative) in enumerate(paths):
                try:
                    files.append(engine.load(path, relative, project))
                except engine.FileProblem as e:
                    errors.append(engine.FileResult(path, error=str(e)))
                progress(i + 1)
            return files, errors

        self._run("Dateien werden gelesen …", job, self._analyzed, len(paths))

    def _analyzed(self, result) -> None:
        self.files, self.load_errors = result
        if not self.files:
            self.show_result(self.load_errors)
        elif self.mode_undo.isChecked():
            self._export_restore()
        else:
            self.show_columns()

    def _build_columns(self) -> None:
        box, _, _ = self._page("Spalten prüfen", "In welchen Spalten stehen Namen? Erkannte Spalten sind "
                               "schon ausgewählt, gelb markierte bitte ansehen. Bei Bedarf rechts ändern.")
        self.column_warning = label("", "warn")
        box.addWidget(self.column_warning)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Datei / Blatt / Spalte", "Beispiele", "Enthält"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        box.addWidget(self.tree, 1)
        box.addLayout(row(button("Zurück", lambda: self.stack.setCurrentIndex(1)), None,
                          button("Weiter", self.columns_done, True)))

    def show_columns(self) -> None:
        self.tree.clear()
        for file in self.files:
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
        self.stack.setCurrentIndex(2)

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

    def columns_done(self) -> None:
        project = self.store.project

        def job(_):
            hits, mentions, genders = engine.find_names(self.files, project)
            return hits, Resolver(project, mentions, genders)

        self._run("Namen werden verglichen …", job, self._names_found)

    # ---- 4 Rückfragen und Prüfen -----------------------------------------
    def _names_found(self, result) -> None:
        self.hits, self.resolver = result
        engine.remember_columns(self.resolver.project, self.files)
        while question := self.resolver.next_question():
            dialog = QuestionDialog(self, question)
            if not dialog.exec():
                return                      # zurück zu den Spalten, nichts gespeichert
            self.resolver.answer(dialog.person_id())
        self.show_review()

    def _build_review(self) -> None:
        box, _, self.review_info = self._page("Namen prüfen", "")
        self.review = make_table(["Ersetzen", "Gefunden", "Person", "Pseudonym"], 0)
        box.addWidget(self.review, 1)
        box.addLayout(row(button("Zurück", lambda: self.stack.setCurrentIndex(2)), None,
                          button("Kopien speichern …", self.export, True)))

    def show_review(self) -> None:
        resolver = self.resolver
        resolver.project.style = self.style_box.currentData()
        spellings: dict[int, list[str]] = {}
        for hit in self.hits:
            for seg in hit.segments:
                pid = resolver.assignment.get(parse_name(seg.raw).key) if seg.raw else None
                if pid is not None and seg.raw not in spellings.setdefault(pid, []):
                    spellings[pid].append(seg.raw)
        self.review.setRowCount(len(spellings))
        for r, (pid, raws) in enumerate(sorted(spellings.items())):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            check.setData(Qt.ItemDataRole.UserRole, pid)
            self.review.setItem(r, 0, check)
            person = resolver.project.persons[pid]
            for c, text in enumerate((" | ".join(raws), person.display,
                                      resolver.project.pseudonym(pid)), 1):
                self.review.setItem(r, c, QTableWidgetItem(text))
        self.review_info.setText(f"{len(spellings)} Personen gefunden. Falls etwas kein Name ist "
                                 "(z. B. „Zwischensumme“), das Häkchen entfernen.")
        self.stack.setCurrentIndex(3)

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
        off = {self.review.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.review.rowCount())
               if self.review.item(r, 0).checkState() != Qt.CheckState.Checked}
        resolver.exclude(off, self.store.project)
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
                  lambda progress: engine.pseudonymize(self.files, self.hits, resolver.project,
                                                       resolver.assignment, folder, progress),
                  lambda results: self.show_result(self.load_errors + results, folder), len(self.files))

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
        box.addLayout(row(button("Weitere Dateien", self.show_files), None, self.folder_button,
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
                                 if self.mode_do.isChecked() else
                                 "Diese Dateien enthalten wieder echte Namen.")
        self.stack.setCurrentIndex(4)


def make_table(headers: list[str], rows: int) -> QTableWidget:
    table = QTableWidget(rows, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    if headers[0] == "Ersetzen":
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
    if "--selbsttest" in sys.argv:          # vom Build genutzt: startet die fertige App wirklich?
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, app.quit)
    return app.exec()
