"""Hauptfenster: Projekt -> Dateien -> Spalten -> Vorschläge -> Namen -> PDF -> Ergebnis."""
from __future__ import annotations

import hashlib
import html
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLineEdit,
    QListWidget, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import __version__, address, assist, companies, details, diagnose, engine, history, llm, pdf, profiles, theme, verdict
from .llm import assistant
from .names import locate, parse_name
from .profiles import Settings
from .project import BACKUP, FIRST, FULL, LAST, ProjectStore, WrongPassword, back_up, backup_name, data_dir, list_projects, load_backup
from .resolver import NameRef, Resolver, german_date
from .tables import COMPANY, NONE, REMOVE, SWAPPED, TEXT
from .widgets import (Dialog,
    DropArea, FileImage, FolderButton, HelpDialog, MissingDialog, NameRow, NamesDialog, NewProjectDialog, OptionsDialog, PageView, PersonDialog, ProfilesDialog, PasswordDialog, ReportDialog, RestoreDialog, RowMarker,
    add_row, ask, button, check_item, choose, known_html, label, make_table, ref_html, row, tool)

APP_NAME = "Pseudonymisierer"
NEW_PERSON, PICK_PERSON, NO_NAME = "Eine neue Person", "Andere bekannte Person wählen …", "Das ist kein Name"
PICK, NOBODY = "pick", "nobody"
CELL_MARGINS = (0, 12, 14, 12)          # Zellen der Rückfragen
CELL_PADDING = 16                       # so viel schmaler als die Spalte ist eine Zelle (theme.py, ::item)
IS_PERSON, IS_COMPANY = "Ist ein Mensch", "Ist eine Firma"
PAGES = ["start", "files", "columns", "questions", "review", "preview", "result", "work"]
STEPS = ["Dateien lesen", "Spalten verstehen", "Namen und andere Angaben suchen", "Ersetzen, prüfen und speichern"]
READ, UNDERSTAND, SEARCH, SAVE = range(4)
KINDS = [(NONE, "Kein Name"), (FULL, "Ganzer Name"), (SWAPPED, "Nachname Vorname"), (FIRST, "Vorname"), (LAST, "Nachname"),
         (COMPANY, "Firma"), (TEXT, "Text mit Namen"), (REMOVE, "Inhalt entfernen")]
TABLE_FILES = (".xlsx", ".xls", ".csv")
FILE_FILTER = "Excel, CSV, Word und PDF (*.xlsx *.xls *.csv *.docx *.doc *.pdf)"


@dataclass
class Point:
    """Offener Punkt, der keine Person betrifft: eine Spalte, ein zweifelhafter Name oder die Kontonummern."""
    raw: str
    reason: str
    options: list[tuple[str, object]]
    preset: object
    apply: object                       # bekommt den gewählten Wert
    category: str


class Cancelled(BaseException):
    """Vom Nutzer abgebrochen. Kein `Exception`, damit es niemand unterwegs als Dateifehler abfängt."""


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    stopped = Signal()
    progress = Signal(int)
    status = Signal(str)
    step = Signal(int)

    def __init__(self, parent: QObject, job):
        super().__init__(parent)
        self._job = job
        self.cancelled = False

    def _check(self) -> None:
        if self.cancelled:
            raise Cancelled

    def advance(self, count: int) -> None:
        self._check()
        self.progress.emit(count)

    def say(self, text: str) -> None:
        self._check()
        self.status.emit(text)

    def enter(self, step: int) -> None:
        self._check()
        self.step.emit(step)

    def run(self) -> None:
        try:
            result = self._job(self.advance)
            self._check()
        except Cancelled:
            self.stopped.emit()
        except Exception as e:                          # nie ohne Meldung abstürzen
            diagnose.record(e)
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.done.emit(result)


class Page(QWidget):
    """Seite mit Kopf, Inhalt und Fußleiste."""

    def __init__(self, title: str = "", info: str = ""):
        super().__init__()
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.title, self.info = label(title, "title"), label(info, "info")
        top = QVBoxLayout()
        top.setContentsMargins(28, 22, 28, 18)
        top.setSpacing(4)
        self.head = QHBoxLayout()
        self.head.setSpacing(8)
        self.head.addWidget(self.title, 1)
        top.addLayout(self.head)
        top.addWidget(self.info)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(28, 0, 28, 18)
        self.body.setSpacing(12)
        footer = QFrame()
        footer.setObjectName("footer")
        self.foot = QHBoxLayout(footer)
        self.foot.setContentsMargins(28, 13, 28, 13)
        self.foot.setSpacing(10)
        outer.addLayout(top)
        outer.addLayout(self.body, 1)
        outer.addWidget(footer)

    def footer(self, *items) -> None:
        for item in items:
            self.foot.addStretch() if item is None else self.foot.addWidget(item)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(960, 540)
        self.setAcceptDrops(True)
        screen = self.screen().availableGeometry()
        self.resize(min(1240, screen.width()), min(800, screen.height() - 40))
        self.store: ProjectStore | None = None
        self.paths: list[tuple[Path, Path]] = []
        self.files: list[engine.SourceFile] = []
        self.scan: engine.Scan | None = None
        self.resolver: Resolver | None = None
        self.load_errors: list[engine.FileResult] = []
        self.given: dict[tuple, tuple | None] = {}       # schon gegebene Antworten, überleben „Zurück“
        self.draft_store, self.draft_key = None, ""         # wohin die Antworten dieses Durchlaufs gesichert werden
        self.draft: dict[str, dict] = {"people": {}, "points": {}}
        self.restored = 0                       # so viele Antworten stammen aus einem abgebrochenen Durchlauf
        self.draft_timer = QTimer(self, singleShot=True, interval=300)
        self.draft_timer.timeout.connect(self._save_draft)
        self.restoring = False
        self.auto = False                       # True: nur bei Unsicherheit anhalten
        self.points: list[Point] = []           # offene Punkte neben den Rückfragen zu Personen
        self.work_step, self.step_since = 0, 0.0
        self.last_results: list[engine.FileResult] = []
        self.last_level = ""                    # Ampel des letzten Durchlaufs
        self.base = None                        # Projektstand vor dem letzten Speichern, solange Entscheidungen geändert werden
        self.scanning = self.scan_again = False
        self.states: dict[str, str] = {}
        self.running = False                    # Arbeit im Hintergrund
        self.folder_choice: Path | None = None  # vor dem Start gewählter Zielordner
        self.notice = ""                        # Hinweis über der Dateiliste, z. B. nach dem Abbrechen
        self.return_to = 0                      # PDF-Seite, die nach einer Korrektur wieder gezeigt wird
        self.stack = QStackedWidget()
        center = QWidget()
        center.setObjectName("page")
        box = QHBoxLayout(center)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._build_sidebar())
        box.addWidget(self.stack, 1)
        self.setCentralWidget(center)
        for build in (self._build_start, self._build_files, self._build_columns,
                      self._build_questions, self._build_review, self._build_preview, self._build_result, self._build_work):
            self.stack.addWidget(build())
        self.shield = QWidget(center)           # fängt Klicks ab, solange gearbeitet wird
        self.shield.setCursor(Qt.CursorShape.BusyCursor)
        self.shield.hide()
        self._fit()
        self.show_start()

    # ---- Hilfen ----------------------------------------------------------
    def _fit(self) -> None:
        """Auf kleinen Laptop-Bildschirmen Leisten und Dateibild verkleinern."""
        narrow = self.width() < 1180
        self.sidebar.setFixedWidth(196 if narrow else 224)
        self.details.setFixedWidth(274 if narrow else 312)
        self.help_buttons[0].setText("Hilfe" if narrow else "Anleitung")
        self.bar_side.setFixedWidth(274 if narrow else 312)
        self.profile_button.setMaximumWidth(140 if narrow else 280)
        self._show_profile()
        self.waiting.setVisible(not narrow)
        for column in (3, 4):               # steht auch im Detailbereich
            self.file_table.setColumnHidden(column, narrow)
        self._fit_drop()
        self.detail_image.setFixedHeight(104 if self.height() < 700 else 190)

    def _fit_drop(self) -> None:
        """Bei wenig Höhe gehört der Platz der Dateiliste."""
        show = self.height() >= 700 or not (self.store and self.store.project.files)
        self.drop.setVisible(show)
        self.files_body.setStretchFactor(self.drop_holder, 1 if show else 0)

    # Dateien dürfen überall im Fenster abgelegt werden, nicht nur im gestrichelten Feld
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and self.store and PAGES[self.stack.currentIndex()] == "files":
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.add_paths([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "bar_side"):
            self._fit()
            self.shield.setGeometry(self.shield.parentWidget().rect())

    def changeEvent(self, event) -> None:
        """Zurück im Fenster: Vielleicht wurden inzwischen Dateien abgelegt oder geändert."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.refresh_files()

    def _go(self, page: str) -> None:
        self.stack.setCurrentIndex(PAGES.index(page))
        self.sidebar.setVisible(page != "preview")      # beim Schwärzen zählt nur die Seite
        # Mitten in einem Durchlauf soll niemand aus Versehen das Projekt wechseln
        self.project_box.setEnabled(page in ("start", "files", "result"))
        self._update_sidebar()

    # ---- Arbeitsanzeige
    def _build_work(self) -> Page:
        """Zeigt durchgehend, was gerade passiert. Bleibt stehen, bis das Ergebnis oder eine Frage kommt."""
        page = Page("", "")
        self.work_title, self.work_info = page.title, page.info
        self.work_steps: list[QWidget] = []
        self.step_box = QVBoxLayout()
        self.step_box.setSpacing(10)
        self.work_bar = QProgressBar()
        self.work_bar.setTextVisible(False)
        self.work_detail = label("", "strong")
        self.work_time = label("", "info")
        page.body.addSpacing(6)
        page.body.addLayout(self.step_box)
        page.body.addSpacing(14)
        page.body.addWidget(self.work_bar)
        page.body.addWidget(self.work_detail)
        page.body.addWidget(self.work_time)
        page.body.addStretch(1)
        self.cancel_button = button("Abbrechen", self.cancel_work)
        page.footer(None, self.cancel_button)
        self.work_clock = QTimer(self)
        self.work_clock.setInterval(1000)
        self.work_clock.timeout.connect(self._tick)
        self.work_delay = QTimer(self)          # kurze Schritte sollen nicht flackern
        self.work_delay.setSingleShot(True)
        self.work_delay.timeout.connect(self._show_work)
        self.started, self.work_step, self.work_total = 0.0, READ, 0
        return page

    def _show_work(self) -> None:
        if self.running:
            self.before_work = self.before_work or PAGES[self.stack.currentIndex()]
            self._go("work")
            self.shield.hide()                  # hier gibt es nur „Abbrechen“

    def _measure(self, last: bool = False) -> None:
        """Dauer der Arbeitsschritte für den Fehlerbericht."""
        now = time.monotonic()
        if self.step_since:
            diagnose.step((["Lesen", "Namen einsetzen"] if self.restoring else ["Lesen", "Verstehen", "Suchen", "Speichern"])[self.work_step], now - self.step_since)
        self.step_since = 0.0 if last else now

    def _set_step(self, step: int) -> None:
        self._measure()
        self.work_step = step
        names = list(enumerate(["Dateien lesen", "Echte Namen einsetzen"] if self.restoring else STEPS))
        if not self.restoring and not any(p.suffix.lower() in TABLE_FILES for p, _ in self.paths):
            del names[UNDERSTAND]               # Word und PDF haben keine Spalten
        while self.step_box.count():
            old = self.step_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for n, name in names:
            state = "✓" if n < step else "●" if n == step else "○"
            line = label(f"{state}   {name}", "strong" if n == step else "info", wrap=False)
            line.setAccessibleName(f"{name}: {'erledigt' if n < step else 'läuft gerade' if n == step else 'kommt noch'}")
            if n == step:
                line.setStyleSheet(f"color: {theme.ACCENT};")
            self.step_box.addWidget(line)

    def _tick(self) -> None:
        seconds = int(time.monotonic() - self.started)
        self.work_time.setText(f"Läuft seit {seconds // 60}:{seconds % 60:02d} Minuten. Je nach PC kann das einige Minuten dauern, "
                               "du kannst das Fenster solange minimieren.")

    def _advance(self, count: int) -> None:
        """Nach der letzten Datei wird oft noch gerechnet: Der Balken läuft dann einfach weiter."""
        if count < self.work_total:
            self.work_bar.setRange(0, self.work_total)
            self.work_bar.setValue(count)
            self.work_detail.setText(f"Datei {count + 1} von {self.work_total}")
        else:
            self.work_bar.setRange(0, 0)

    def cancel_work(self) -> None:
        self.worker.cancelled = True
        self.cancel_button.setEnabled(False)
        self.work_detail.setText("Wird abgebrochen …")
        assistant.stop()                        # beendet eine laufende Frage sofort

    def _run(self, text: str, job, done, total: int = 0, step: int | None = None) -> None:
        """Lange Arbeit im Hintergrund. `step`: Schritt der Anzeige, None = kurze Zwischenrechnung."""
        if step == READ:
            diagnose.begin()
        if not self.running and step == READ:
            self.started = time.monotonic()
        elif not self.started:
            self.started = time.monotonic()
        self.running, self.work_total = True, total
        self.before_work = getattr(self, "before_work", "") if PAGES[self.stack.currentIndex()] == "work" else ""
        self.work_title.setText("Echte Namen werden eingesetzt" if self.restoring else
                                "Datei wird pseudonymisiert" if len(self.paths) == 1 else f"{len(self.paths)} Dateien werden pseudonymisiert")
        self.work_info.setText(", ".join(p.name for p, _ in self.paths[:3]) + (f" und {len(self.paths) - 3} weitere" if len(self.paths) > 3 else ""))
        self.setWindowTitle(f"{APP_NAME} – arbeitet …")
        self._set_step(self.work_step if step is None else step)
        self.work_detail.setText(text)
        self.work_bar.setRange(0, total)
        self.work_bar.setValue(0)
        saving = step == SAVE or self.restoring and step == UNDERSTAND
        self.cancel_button.setVisible(not saving)       # halb gespeicherte Kopien soll es nicht geben
        self.cancel_button.setEnabled(True)
        self._tick()
        self.work_clock.start()
        self.shield.setGeometry(self.shield.parentWidget().rect())
        self.shield.show()
        self.shield.raise_()
        if step is None or self.stack.currentIndex() == PAGES.index("work"):
            self.work_delay.start(300)
        else:
            self._show_work()
        self.worker = worker = Worker(self, job)

        def finish(then) -> None:
            self.running = False
            self._measure(last=True)
            self.work_delay.stop()
            self.shield.hide()
            then()
            if self.running:                    # es geht gleich mit dem nächsten Schritt weiter
                return
            self.work_clock.stop()
            self.started = 0.0
            self.setWindowTitle(APP_NAME)
            if PAGES[self.stack.currentIndex()] == "work":      # `then` hat keine neue Seite gezeigt
                self._go(self.before_work or "files")
            if not self.isActiveWindow():
                QApplication.alert(self)        # blinkt in der Taskleiste

        def broken(message: str) -> None:
            message += "\n\nPassiert das öfter, klicke links unten auf „Problem melden“."
            self._stopped("Abgebrochen, weil ein Fehler aufgetreten ist. Es wurden keine Kopien gespeichert.")
            QMessageBox.critical(self, "Fehler", f"Das hat leider nicht geklappt.\n\n{message}")

        worker.progress.connect(self._advance)
        worker.status.connect(self.work_detail.setText)
        worker.step.connect(self._set_step)
        worker.done.connect(lambda result: finish(lambda: done(result)))
        worker.stopped.connect(lambda: finish(lambda: self._stopped("Abgebrochen. Es wurden keine Kopien gespeichert.")))
        worker.failed.connect(lambda message: finish(lambda: broken(message)))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _stopped(self, notice: str) -> None:
        assistant.stop()
        self.notice = notice
        self.show_files()

    def closeEvent(self, event) -> None:
        if self.running and self.isVisible():
            if self.cancel_button.isHidden():
                self.worker.wait()              # Speichern noch zu Ende bringen
            elif ask(self, "Noch nicht fertig", "Es wird gerade noch gearbeitet. Wirklich abbrechen und schließen?", "Abbrechen und schließen",
                     "Weiterarbeiten"):
                if self.running:
                    self.cancel_work()
                    self.worker.wait(30000)
            else:
                event.ignore()
                return
        self._flush_draft()
        assistant.stop()
        super().closeEvent(event)

    # ---- Projektleiste ---------------------------------------------------
    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        box = QVBoxLayout(self.sidebar)
        box.setContentsMargins(14, 24, 14, 20)
        box.setSpacing(4)
        brand = label(APP_NAME, "brand", wrap=False)
        brand.setContentsMargins(12, 0, 0, 16)
        box.addWidget(brand)
        self.project_box = QWidget()
        self.project_box.setObjectName("clear")
        self.project_layout = QVBoxLayout(self.project_box)
        self.project_layout.setContentsMargins(0, 0, 0, 0)
        self.project_layout.setSpacing(4)
        area = QScrollArea()
        area.setWidget(self.project_box)
        area.setWidgetResizable(True)
        box.addWidget(area, 1)
        self.project_actions = [button("Bekannte Namen", self.show_names, icon="leute"),
                                button("Wiederherstellen", self.restore_files, icon="rueckgaengig"),
                                button("Projekt sichern", self.back_up, icon="sichern"),
                                button("Projekt schließen", self.show_start, icon="schliessen")]
        self.project_actions[1].setToolTip("In pseudonymisierten Dateien wieder die echten Namen einsetzen")
        for item in self.project_actions:
            item.setObjectName("project")
            box.addWidget(item)
        self.help_buttons = [button("Anleitung", lambda: HelpDialog(self).exec(), quiet=True), button("Problem melden", self.report_problem, quiet=True)]
        for item in self.help_buttons:
            item.setStyleSheet("padding: 6px 3px; min-width: 0;")
        links = row(*self.help_buttons, None)
        links.setContentsMargins(6, 0, 0, 0)
        links.setSpacing(4)
        box.addLayout(links)
        safe = QHBoxLayout()
        safe.setContentsMargins(12, 4, 0, 0)
        safe.setSpacing(9)
        lock = label("", wrap=False)
        lock.setPixmap(theme.icon("schloss", theme.MUTED, 16).pixmap(QSize(16, 16)))
        safe.addWidget(lock, 0, Qt.AlignmentFlag.AlignTop)
        safe.addWidget(label("Alles bleibt auf diesem Computer", "small"), 1)
        box.addLayout(safe)
        return self.sidebar

    def _update_sidebar(self) -> None:
        while self.project_layout.count():
            item = self.project_layout.takeAt(0)
            if old := item.widget():
                old.hide()                      # gelöscht wird erst später
                old.deleteLater()
        self.project_buttons: dict[str, QPushButton] = {}
        for name, path in list_projects():
            is_open = self.store is not None and self.store.path == path
            text = f"{name}   {len(self.store.project.files)}" if is_open and self.store.project.files else name
            entry = button(text, lambda p=path, n=name: self.open_project(p, n))
            entry.setObjectName("project")
            entry.setIcon(theme.icon("ordner" if is_open else "schloss", theme.TEXT if is_open else theme.MUTED))
            entry.setCheckable(True)
            entry.setChecked(is_open)
            entry.setToolTip("Geöffnet" if is_open else "Mit Passwort öffnen")
            self.project_layout.addWidget(entry)
            self.project_buttons[name] = entry
        add = button("Neues Projekt", self.new_project)
        add.setObjectName("project")
        add.setIcon(theme.icon("plus", theme.MUTED))
        self.project_layout.addWidget(add)
        self.project_layout.addStretch()
        for item in self.project_actions:
            item.setVisible(self.store is not None and self.project_box.isEnabled())

    # ---- Start -----------------------------------------------------------
    def _build_start(self) -> Page:
        page = Page()
        page.body.addStretch(2)
        self.start_title = label("", "title")
        self.start_info = label("", "info")
        self.start_info.setMaximumWidth(560)
        page.body.addWidget(self.start_title)
        page.body.addWidget(self.start_info)
        page.body.addSpacing(8)
        page.body.addLayout(row(button("Neues Projekt", self.new_project, True, icon="plus"), button("Projekt laden …", self.load_backup), None))
        page.body.addStretch(3)
        page.title.hide()
        page.info.hide()
        page.footer(label(f"Version {__version__}", "small", wrap=False), label(llm.state(), "small", wrap=False), None,
                    button("Sicherungsordner anzeigen", self.show_data_dir, quiet=True))
        return page

    def show_start(self) -> None:
        self._flush_draft()
        self.draft_store = None
        self.store, self.files, self.scan, self.resolver = None, [], None, None
        self.paths, self.restoring, self.given, self.base = [], False, {}, None
        known = bool(list_projects())
        self.start_title.setText("Welches Projekt möchtest du öffnen?" if known else "Lege dein erstes Projekt an")
        self.start_info.setText(
            ("Wähle links ein Projekt und gib das Passwort ein. " if known else "") +
            "Innerhalb eines Projekts bekommt dieselbe Person immer dasselbe Pseudonym.")
        self._go("start")

    def show_data_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))

    def new_project(self) -> None:
        dialog = NewProjectDialog(self)
        if dialog.exec():
            self.store = ProjectStore.create(dialog.name.text().strip(), dialog.pw1.text())
            self._save_list()
            self.show_files()

    def back_up(self) -> None:
        project = self.store.project
        last = f" Zuletzt gesichert am {german_date(project.last_backup)}." if project.last_backup else ""
        name, _ = QFileDialog.getSaveFileName(self, "Projekt sichern (am besten auf einem anderen Gerät)." + last,
                                              str(Path.home() / f"{re.sub(r'[^\w -]', '_', project.name)} {date.today():%Y-%m-%d}{BACKUP}"), f"Projektsicherung (*{BACKUP})")
        if not name:
            return
        target = Path(name if name.endswith(BACKUP) else name + BACKUP)
        try:
            back_up(self.store, target)
        except OSError as e:
            diagnose.record(e)
            QMessageBox.critical(self, "Projekt sichern", f"Die Sicherung konnte nicht gespeichert werden: {e.strerror or e}")
            return
        self._show_backup()
        QMessageBox.information(self, "Projekt gesichert", f"Gespeichert als {target.name}.\n\nDie Datei ist verschlüsselt und braucht das Passwort dieses Projekts. "
                                                           "Bewahre sie nicht nur auf diesem Computer auf.")

    def _show_backup(self) -> None:
        last = self.store.project.last_backup if self.store else ""
        self.project_actions[2].setToolTip(f"Zuletzt gesichert am {german_date(last)}" if last else "Dieses Projekt wurde noch nie gesichert")

    def load_backup(self) -> None:
        file, _ = QFileDialog.getOpenFileName(self, "Projekt laden", str(Path.home()), f"Projektsicherung (*{BACKUP} *.pseudo *.bak)")
        if not file:
            return
        try:
            name = backup_name(Path(file))
        except ValueError as e:
            QMessageBox.warning(self, "Projekt laden", str(e))
            return
        dialog = PasswordDialog(self, name)
        while dialog.exec():
            try:
                saved = ProjectStore.open(Path(file), dialog.edit.text()).project
                replace = False
                if name.casefold() in {n.casefold() for n, _ in list_projects()}:
                    when = f" vom {german_date(saved.last_backup)}" if saved.last_backup else ""
                    choice = choose(self, "Projekt laden", f"Ein Projekt „{name}“ gibt es schon. Was soll mit der Sicherung{when} geschehen?",
                                    ["Als zweites Projekt laden", "Vorhandenes ersetzen"])
                    if choice is None:
                        return
                    replace = choice == 1
                self.store = load_backup(Path(file), dialog.edit.text(), replace)
            except WrongPassword:
                dialog.wrong()
                continue
            except (ValueError, KeyError, TypeError, OSError) as e:
                diagnose.record(e)
                QMessageBox.critical(self, "Projekt laden", "Die Sicherung ist beschädigt oder stammt aus einer neueren Version der App.")
                return
            self.show_files()
            return

    def report_problem(self) -> None:
        def build(note: str) -> str:
            return diagnose.report(self.store.project if self.store else None, self.scan, self.last_results, self.last_level, note)
        ReportDialog(self, build).exec()

    def open_project(self, path: Path, name: str) -> None:
        if self.store is not None and self.store.path == path:
            self.show_files()
            return
        self._update_sidebar()                  # Klick hat den Knopf schon umgeschaltet
        dialog = PasswordDialog(self, name)
        while dialog.exec():
            try:
                self.store = ProjectStore.open(path, dialog.edit.text())
            except WrongPassword:
                dialog.wrong()
                continue
            except (ValueError, KeyError, TypeError, OSError):
                QMessageBox.critical(self, "Fehler", "Die Projektdatei ist beschädigt. Im "
                                     "Sicherungsordner liegt eine ältere Fassung mit der Endung .bak.")
                return
            self.show_files()
            return

    # ---- Dateien ---------------------------------------------------------
    def _build_files(self) -> QWidget:
        page = Page()
        self.files_title, self.files_info = page.title, page.info
        add = button("Dateien hinzufügen", lambda: None, icon="plus")
        menu = QMenu(add)
        menu.addAction("Dateien auswählen …", self.pick_files)
        menu.addAction("Ordner auswählen …", self.pick_folder)
        add.setMenu(menu)
        page.head.addWidget(add)
        page.body.setContentsMargins(0, 0, 0, 18)
        self.source_button = FolderButton("Quellordner", "Ordner festlegen …",
                                          lambda: self._folder_clicked("source"))
        self.target_button = FolderButton("Zielordner", "Ordner festlegen …",
                                          lambda: self._folder_clicked("target"))
        folders = row()
        folders.setContentsMargins(28, 0, 28, 4)
        folders.addWidget(self.source_button, 1)
        folders.addWidget(self.target_button, 1)
        page.body.addLayout(folders)
        self.all_button = button("Alle auswählen", lambda: self._choose_files(True), quiet=True)
        self.none_button = button("Keine auswählen", lambda: self._choose_files(False), quiet=True)
        choice = row(self.all_button, self.none_button, None)
        choice.setContentsMargins(20, 0, 28, 0)
        self.choice_row = QWidget()
        self.choice_row.setObjectName("clear")
        self.choice_row.setLayout(choice)
        page.body.addWidget(self.choice_row)
        self.file_table = make_table(["", "Datei", "Status", "Personen", "Zuletzt verarbeitet"],
                                     {0: 50, 2: 172, 3: 80, 4: 150}, row_height=52)
        self.file_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setIconSize(QSize(16, 16))
        self.file_table.itemChanged.connect(lambda _: self._count_chosen())
        self.file_table.itemSelectionChanged.connect(self._show_details)
        self.file_table.itemDoubleClicked.connect(lambda _: self.open_copy())
        page.body.addWidget(self.file_table, 3)
        self.source_button.unset_hint = "Neue Dateien aus diesem Ordner erscheinen von selbst in der Liste"
        self.target_button.unset_hint = "Kopien werden ohne Nachfrage in diesem Ordner gespeichert"
        self.drop = DropArea(height=64)
        self.drop.dropped.connect(self.add_paths)
        holder = QHBoxLayout()
        holder.setContentsMargins(28, 0, 28, 0)
        holder.addWidget(self.drop)
        page.body.addLayout(holder, 1)
        self.files_body, self.drop_holder = page.body, holder
        self.option_button = button("Optionen", self.edit_options)
        self.profile_button = button("", self._profile_menu, icon="runter")
        self.profile_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)      # Pfeil rechts vom Text
        self.waiting = label("", "info")
        self.next_button = button("", self.analyze, True)
        page.foot.addWidget(self.waiting, 1)
        page.foot.addStretch()
        page.footer(self.profile_button, self.option_button, self.next_button)

        both = QWidget()
        both.setObjectName("page")
        box = QHBoxLayout(both)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(page, 1)
        box.addWidget(self._build_details())
        return both

    def _build_details(self) -> QFrame:
        self.details = QFrame()
        self.details.setObjectName("aside")
        box = QVBoxLayout(self.details)
        box.setContentsMargins(22, 24, 22, 20)
        box.setSpacing(12)
        self.detail_image = FileImage()
        self.detail_name = label("", "subtitle")
        self.detail_state = label("", "info")
        self.detail_people = QListWidget()
        self.detail_people.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.detail_people.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.copy_button = button("Kopie öffnen", self.open_copy)
        self.edit_button = button("", self.edit_again, icon="balken")
        self.reveal_button = button("Ordner zeigen", self.reveal_copy, quiet=True)
        self.remove_button = button("Entfernen", self.remove_files, quiet=True)
        self.remove_button.setToolTip("Nur aus dieser Liste. Original und Kopie bleiben erhalten.")
        for item in (self.detail_image, self.detail_name, self.detail_state):
            box.addWidget(item)
        box.addWidget(self.detail_people, 1)
        box.addWidget(self.copy_button)
        box.addWidget(self.edit_button)
        box.addLayout(row(self.reveal_button, self.remove_button))
        return self.details

    def show_files(self) -> None:
        self.base = None
        self.files_title.setText(self.store.project.name)
        self._show_options()
        self._update_files()
        if self.file_table.rowCount() and not self._selected():
            self.file_table.selectRow(0)
        self._show_folders()
        self._go("files")
        self.refresh_files()

    # ---- Optionen und Profile
    def _show_options(self) -> None:
        self._show_backup()
        self.option_button.setToolTip(Settings.of(self.store.project).summary())
        self._show_profile()

    def _show_profile(self) -> None:
        if self.store is None:
            return
        profile, changed = profiles.state(self.store.project)
        text = "Kein Profil" if profile is None else f"{profile.name} (angepasst)" if changed else profile.name
        shown = text if profile is None or self.width() < 1180 else f"Profil: {text}"
        width = self.profile_button.maximumWidth() - 62
        self.profile_button.setText(self.profile_button.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight, width))
        self.profile_button.setAccessibleName(f"Bearbeitungsprofil: {text}")
        self.profile_button.setToolTip(f"Bearbeitungsprofil: {text}\n{Settings.of(self.store.project).summary()}")

    def _profile_menu(self) -> None:
        menu = self._build_profile_menu()
        menu.exec(self.profile_button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    def _build_profile_menu(self) -> QMenu:
        menu, (current, changed) = QMenu(self), profiles.state(self.store.project)
        menu.setToolTipsVisible(True)
        for p in profiles.load():
            action = menu.addAction(p.name, lambda p=p: self.apply_profile(p))
            action.setToolTip(p.settings.summary())
            action.setCheckable(True)
            action.setChecked(current is not None and p.id == current.id and not changed)
        known = {p.name.casefold() for p in profiles.load()}
        if fresh := [n for n, _ in profiles.TEMPLATES if n.casefold() not in known]:
            menu.addSection("Vorlagen")
            for name in fresh:
                action = menu.addAction(name, lambda name=name: self.apply_profile(profiles.from_template(name)))
                action.setToolTip(dict(profiles.TEMPLATES)[name].summary())
        menu.addSeparator()
        menu.addAction("Profile verwalten …", self.manage_profiles)
        return menu

    def apply_profile(self, profile: profiles.Profile) -> None:
        profile.settings.apply(self.store.project)
        self.store.project.profile = profile.id
        self._save_list()
        self._show_options()

    def manage_profiles(self) -> None:
        ProfilesDialog(self).exec()
        self._show_options()

    def edit_options(self) -> None:
        project = self.store.project
        dialog = OptionsDialog(self, Settings.of(project), profile_id=project.profile, rules=project.rules)
        if dialog.exec():
            dialog.settings().apply(project)
            project.rules = dialog.rules or []
            project.profile = dialog.profile_id
            self._save_list()
        self._show_options()

    # ---- Quell- und Zielordner
    def _show_folders(self, problem: str = "") -> None:
        project = self.store.project
        self.source_button.show_folder(project.source_dir, problem)
        self.target_button.show_folder(project.target_dir)
        self.drop.hint.setText("Weitere Dateien oder Ordner hierher ziehen" if project.source_dir
                               else "Dateien oder Ordner hierher ziehen")

    def _folder_clicked(self, which: str) -> None:
        source = which == "source"
        button_, current = (self.source_button, self.store.project.source_dir) if source else \
            (self.target_button, self.store.project.target_dir)
        choose = self.choose_source if source else self.choose_target
        if not current:
            choose()
            return
        menu = QMenu(self)
        menu.addAction("Anderen Ordner wählen …", choose)
        menu.addAction("Ordner öffnen", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(current)))
        menu.addAction("Nicht mehr verwenden", lambda: self._set_folder(which, ""))
        menu.exec(button_.mapToGlobal(QPoint(0, button_.height() + 4)))

    def _set_folder(self, which: str, folder: str) -> None:
        setattr(self.store.project, f"{which}_dir", folder)
        self._save_list()
        self._show_folders()
        self.refresh_files()

    def choose_source(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Aus welchem Ordner sollen Dateien geholt werden?",
                                                self.store.project.source_dir)
        if not name:
            return
        folder, target = Path(name).resolve(), self.store.project.target_dir
        if folder == Path.home().resolve() or folder.parent == folder:
            QMessageBox.warning(self, "Quellordner", "Dieser Ordner ist zu umfassend. Bitte einen eigenen Ordner "
                                                     "für die Originaldateien wählen.")
        elif target and folder == Path(target).resolve():
            QMessageBox.warning(self, "Quellordner", "Das ist schon der Zielordner. Originale und Kopien "
                                                     "brauchen getrennte Ordner.")
        else:
            self._set_folder("source", str(folder))

    def choose_target(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "In welchen Ordner sollen die Kopien?",
                                                self.store.project.target_dir or self.store.project.last_output)
        if not name:
            return
        folder, source = Path(name).resolve(), self.store.project.source_dir
        if source and folder == Path(source).resolve():
            QMessageBox.warning(self, "Zielordner", "Das ist schon der Quellordner. Originale und Kopien "
                                                    "brauchen getrennte Ordner.")
        elif self._cloud_ok(folder):
            self._set_folder("target", str(folder))

    def refresh_files(self) -> None:
        """Quellordner im Hintergrund durchsuchen und den Stand aller Dateien auffrischen."""
        if self.store is None or PAGES[self.stack.currentIndex()] != "files":
            return
        if self.scanning:                       # z. B. Ordner während einer Suche geändert
            self.scan_again = True
            return
        store, project = self.store, self.store.project
        source, target = project.source_dir, project.target_dir
        records = list(project.files.items())

        def job(_):
            found, other, problem = [], 0, ""
            if source:
                try:
                    found, other = engine.scan_folder(Path(source), Path(target) if target else None)
                except (engine.FileProblem, OSError):
                    problem = "Ordner nicht gefunden"
            return found, other, problem, {k: r.state() for k, r in records}

        self.scanning = True
        self.scan_worker = worker = Worker(self, job)
        worker.done.connect(lambda result: self._refreshed(store, *result))
        worker.finished.connect(self._scan_over)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _scan_over(self) -> None:
        again, self.scanning, self.scan_again = self.scan_again, False, False
        if again:
            self.refresh_files()

    def _refreshed(self, store: ProjectStore, found, other: int, problem: str, states: dict[str, str]) -> None:
        if self.store is not store or PAGES[self.stack.currentIndex()] != "files":
            return                              # inzwischen woanders
        added = history.add(store.project.files, found, store.project.excluded)
        if added:
            self._save_list()
        if added or states != self.states:
            self._update_files()
            if not self._selected() and self.file_table.rowCount():
                self.file_table.selectRow(0)
            self._update_sidebar()
        self._show_folders(problem)
        if other and not problem:
            self.source_button.setToolTip(f"{store.project.source_dir}\n{other} Dateien mit anderem Format "
                                          "werden übersprungen")

    def _update_files(self) -> None:
        """Dateiliste mit aktuellem Stand; wartende Dateien sind schon angekreuzt."""
        records = self.store.project.files
        # Eigene Häkchen behalten, solange sich am Stand der Datei nichts geändert hat
        kept = {i.data(Qt.ItemDataRole.UserRole): i.checkState() == Qt.CheckState.Checked
                for i in (self.file_table.item(r, 0) for r in range(self.file_table.rowCount()))}
        earlier, self.states = self.states, {k: r.state() for k, r in records.items()}
        table, before = self.file_table, set(self._selected())
        table.blockSignals(True)
        table.clearSelection()
        table.setRowCount(len(records))
        for r, (key, entry) in enumerate(records.items()):
            state = self.states[key]
            checked = kept[key] if key in kept and earlier.get(key) == state else state in history.PENDING
            table.setItem(r, 0, check_item(checked, key, enabled=state != history.NO_SOURCE))
            for c, text in enumerate((entry.relative, history.LABELS[state],
                                      str(entry.persons) if entry.done_at else "–", entry.when or "–"), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(entry.problem or entry.source)
                if c == 2:
                    item.setIcon(theme.dot(state))
                    if state != history.DONE:
                        item.setForeground(QColor(theme.STATES[state][0]))
                elif c > 2:
                    item.setForeground(QColor(theme.MUTED))
                table.setItem(r, c, item)
        table.blockSignals(False)
        for r in range(table.rowCount()):
            if table.item(r, 0).data(Qt.ItemDataRole.UserRole) in before:
                table.selectRow(r)
        table.setVisible(bool(records))
        self.choice_row.setVisible(bool(records))
        self._fit_drop()
        done = sum(1 for s in self.states.values() if s == history.DONE)
        people = len(self.store.project.persons)
        self.files_info.setObjectName("warntext" if self.notice else "info")
        self.files_info.setStyleSheet(f"color: {theme.WARN};" if self.notice else "")
        self.files_info.setText(self.notice or
            f"{done} von {len(records)} Dateien fertig, {people} bekannte Personen" if records else
            "Lege einen Quellordner fest oder ziehe Excel-, CSV-, Word- oder PDF-Dateien in das Feld. "
            "Die Originale werden nie verändert.")
        counts = Counter(self.states.values())
        parts = [f"{counts[s]} {text}" for s, text in (
            (history.OPEN, "offen"), (history.CHANGED, "geändert"), (history.LEAK, "zu prüfen"),
            (history.FAILED, "nicht verarbeitet"), (history.NO_COPY, "ohne Kopie"), (history.OUTDATED, "mit alter Zuordnung")) if counts[s]]
        self.waiting.setText(", ".join(parts) if parts else "Alles erledigt" if records else "")
        self._count_chosen()
        self._show_details()

    def _chosen(self) -> list[str]:
        items = [self.file_table.item(r, 0) for r in range(self.file_table.rowCount())]
        return [i.data(Qt.ItemDataRole.UserRole) for i in items
                if i.flags() & Qt.ItemFlag.ItemIsEnabled and i.checkState() == Qt.CheckState.Checked]

    def _choose_files(self, on: bool) -> None:
        """Alle Dateien ankreuzen (auch fertige) oder keine. Fehlende Originale bleiben außen vor."""
        self.file_table.blockSignals(True)
        for r in range(self.file_table.rowCount()):
            item = self.file_table.item(r, 0)
            if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.file_table.blockSignals(False)
        self.file_table.viewport().update()
        self._count_chosen()

    def _count_chosen(self) -> None:
        count = len(self._chosen())
        possible = sum(1 for r in range(self.file_table.rowCount())
                       if self.file_table.item(r, 0).flags() & Qt.ItemFlag.ItemIsEnabled)
        self.all_button.setEnabled(count < possible)
        self.none_button.setEnabled(count > 0)
        self.next_button.setEnabled(count > 0)
        self.next_button.setText("Keine Datei ausgewählt" if not count else
                                 "1 Datei pseudonymisieren" if count == 1 else f"{count} Dateien pseudonymisieren")

    def _selected(self) -> list[str]:
        rows = sorted({i.row() for i in self.file_table.selectedIndexes()})
        return [self.file_table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _show_details(self) -> None:
        """Rechte Spalte: was ist mit der ausgewählten Datei?"""
        keys = self._selected() if self.store else []
        entry = self.store.project.files[keys[0]] if len(keys) == 1 else None
        state = self.states[keys[0]] if entry else ""
        has_copy = bool(entry and entry.target) and Path(entry.target).exists()
        self.detail_people.clear()
        self.detail_image.show_file(entry, has_copy)
        for widget in (self.copy_button, self.edit_button, self.reveal_button):
            widget.setVisible(entry is not None)
        self.remove_button.setVisible(bool(keys))
        if entry is None:
            self.detail_name.setText(f"{len(keys)} Dateien ausgewählt" if keys else "")
            self.detail_state.setText("" if keys else "Wähle eine Datei, um zu sehen, wer darin vorkommt.")
            return
        self.detail_name.setText(Path(entry.source).name)
        people = "1 Person" if entry.persons == 1 else f"{entry.persons} Personen"
        self.detail_state.setText(entry.problem or (
            f"{history.LABELS[state]}\n{people}, {entry.when}" if entry.done_at else history.LABELS[state]))
        for pid in entry.person_ids:
            if person := self.store.project.persons.get(pid):
                add_row(self.detail_people, NameRow(person.display, f"Person_{pid:03d}"))
        self.copy_button.setEnabled(has_copy)
        self.reveal_button.setEnabled(has_copy)
        is_pdf = entry.source.lower().endswith(".pdf")
        self.edit_button.setText("Balken bearbeiten" if is_pdf and entry.done_at else
                                 "Erneut bearbeiten" if entry.done_at else "Nur diese Datei bearbeiten")
        self.edit_button.setEnabled(state != history.NO_SOURCE)

    def edit_again(self) -> None:
        entry = self.store.project.files[self._selected()[0]]
        self.folder_choice = None
        self._read_files([(Path(entry.source), Path(entry.relative))], restoring=False, auto=False)

    def open_copy(self) -> None:
        if self.copy_button.isEnabled() and len(self._selected()) == 1:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.store.project.files[self._selected()[0]].target))

    def reveal_copy(self) -> None:
        target = Path(self.store.project.files[self._selected()[0]].target)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))

    def remove_files(self) -> None:
        """Nur aus der Liste. Original, Kopie und bekannte Namen bleiben erhalten."""
        project = self.store.project
        for key in self._selected():
            project.files.pop(key, None)
            if project.source_dir and Path(project.source_dir) in Path(key).parents \
                    and key not in project.excluded:
                project.excluded.append(key)        # sonst käme die Datei gleich wieder
        self._save_list()
        self._update_files()
        self._update_sidebar()

    def _save_list(self) -> None:
        try:
            self.store.save()
        except OSError as e:
            QMessageBox.warning(self, "Dateiliste", "Die Dateiliste konnte nicht gespeichert werden: "
                                                    f"{e.strerror}")

    def add_paths(self, inputs: list[Path]) -> None:
        good, other = engine.collect_paths(inputs)
        wanted, project = {history.key(p) for p, _ in good}, self.store.project
        project.excluded = [k for k in project.excluded if k not in wanted]
        if history.add(project.files, good):
            self._save_list()
        self._update_files()
        if self.file_table.rowCount() and not self._selected():
            self.file_table.selectRow(0)
        self._update_sidebar()
        if other:
            names = "\n".join(p.name for p in other[:10]) + ("\n…" if len(other) > 10 else "")
            QMessageBox.information(self, "Nicht unterstützte Dateien",
                                    f"Diese Dateien werden NICHT verarbeitet:\n\n{names}")

    def restore_files(self) -> None:
        dialog = RestoreDialog(self)
        if dialog.exec():
            self.folder_choice = None
            self._read_files(dialog.paths, restoring=True)

    def pick_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Dateien auswählen", "", FILE_FILTER)
        if names:
            self.add_paths([Path(n) for n in names])

    def pick_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Ordner auswählen")
        if name:
            self.add_paths([Path(name)])

    def show_names(self) -> None:
        # Mitten in einem Durchlauf hängen Funde an den Personen: dann nur ansehen
        idle = PAGES[self.stack.currentIndex()] in ("files", "result")
        dialog = NamesDialog(self, self.store.project, self._forget if idle else None, self._regroup if idle else None)
        dialog.exec()

    def _forget(self, person_ids: set[int], other: bool) -> bool:
        """Namen endgültig aus dem Projekt löschen, auch aus der Sicherungskopie."""
        def change(project) -> None:
            project.forget(person_ids)
            if other:
                project.forget_other()
        done = self._change_names(change, 2)    # die Sicherungskopie enthält immer die vorletzte Fassung
        if done:
            self.store.forget_drafts()          # auch angefangene Antworten enthalten Namen
        return done

    def _regroup(self, change) -> bool:
        """Personen zusammenlegen oder trennen."""
        return self._change_names(change, 1)

    def _change_names(self, change, saves: int) -> bool:
        project = self.store.project.clone()
        change(project)
        previous, self.store.project = self.store.project, project
        try:
            for _ in range(saves):
                self.store.save()
        except OSError as e:
            self.store.project = previous
            QMessageBox.critical(self, "Fehler", f"Das Projekt konnte nicht gespeichert werden: {e.strerror}")
            return False
        self.before = self.base = self.scan = self.resolver = None          # frühere Stände enthalten die Namen noch
        self.change_button.hide()
        self.missing_button.hide()
        self._update_files()
        self._update_sidebar()
        return True

    # ---- Einlesen und Spalten --------------------------------------------
    def analyze(self, auto: bool = True) -> None:
        """`auto`: nur anhalten, wenn etwas unklar ist; sonst Seite für Seite."""
        records = [self.store.project.files[k] for k in self._chosen()]
        self.folder_choice, self.restoring, self.paths = None, False, [(Path(r.source), Path(r.relative)) for r in records]
        if auto:                                # erst der Ordner, dann läuft alles ohne Unterbrechung durch
            self.folder_choice = self._choose_folder()
            if not self.folder_choice:
                return
        self._read_files([(Path(r.source), Path(r.relative)) for r in records], restoring=False, auto=auto)

    def _read_files(self, paths: list[tuple[Path, Path]], restoring: bool, auto: bool = True) -> None:
        self.paths, self.restoring, self.auto, self.base = paths, restoring, auto and not restoring, None
        self.notice, self.return_to = "", 0
        project = self.store.project
        assistant.fresh()

        def job(progress):
            files, errors = [], []
            progress(0)
            for i, (path, relative) in enumerate(paths):
                try:
                    files.append(engine.load(path, relative, project, self.worker.say))
                except engine.FileProblem as e:
                    errors.append(engine.FileResult(path, error=str(e)))
                progress(i + 1)
            if not restoring and any(f.tables for f in files):
                self.worker.enter(UNDERSTAND)
                self.worker.say("Inhalte werden geprüft …")
                assist.judge(files, project, self.worker.say)
            return files, errors

        self._run("Dateien werden gelesen …", job, self._analyzed, len(paths), READ)

    def _analyzed(self, result) -> None:
        self.files, self.load_errors = result
        for file in self.files:                 # früher gezogene Balken bei unverändertem PDF
            entry = self.store.project.files.get(history.key(file.path))
            if file.is_pdf and entry and entry.digest == file.digest:
                file.manual = {int(n): [tuple(r) for r in bars] for n, bars in entry.manual.items()}
        if not self.files:
            self._finished([])
            return
        if self.restoring:
            self._export_restore()
            return
        self._load_draft()
        if any(f.tables for f in self.files) and not self.auto:
            self.show_columns()
        else:
            self.search_names()

    @property
    def work(self):
        """Projekt, auf dem gesucht wird. Beim nachträglichen Ändern der Stand vor dem letzten Speichern."""
        return self.base or self.store.project

    def _build_columns(self) -> Page:
        page = Page("Spalten prüfen", "In welchen Spalten stehen Namen oder Firmen? Erkannte Spalten sind schon ausgewählt, "
                                      "orange markierte bitte ansehen.")
        self.column_warning = label("", "warn")
        page.body.addWidget(self.column_warning)
        self.bank_warning = QWidget()
        self.bank_warning.setObjectName("clear")
        bank = row(label("Bankdatei erkannt: IBAN und Kontonummern bleiben mit den jetzigen Optionen stehen.", "warn"),
                   button("Pseudonymisieren", self._protect_accounts))
        bank.setContentsMargins(0, 0, 0, 0)
        bank.setStretch(0, 1)
        self.bank_warning.setLayout(bank)
        page.body.addWidget(self.bank_warning)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Datei, Blatt, Spalte", "Beispiele", "Enthält"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setRootIsDecorated(False)
        self.tree.setItemsExpandable(False)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(2, 208)
        page.body.addWidget(self.tree, 1)
        page.footer(button("Zurück", self.show_files), None, button("Weiter", self._columns_done, True))
        return page

    def _columns_done(self) -> None:
        for col in (c for f in self.files for t in f.tables for c in t.columns):
            col.judged, col.ask = False, ""     # gesehen und bestätigt
        self.search_names()

    def _kinds(self) -> list[tuple[str, str]]:
        """Auswahl für eine Spalte, samt eigenen Angaben."""
        return KINDS + [(f.kind, f.name) for f in self.store.project.custom]

    def show_columns(self) -> None:
        self.tree.clear()
        self.kind_boxes: dict[int, QComboBox] = {}
        for file in (f for f in self.files if f.tables):
            top = QTreeWidgetItem([str(file.relative)])
            font = top.font(0)
            font.setWeight(QFont.Weight.DemiBold)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            for table in file.tables:
                node = top
                if not file.csv_format:
                    node = QTreeWidgetItem([table.name + (" (ausgeblendet)" if table.hidden else "")])
                    top.addChild(node)
                for col in table.columns:
                    examples = " · ".join(col.examples)
                    item = QTreeWidgetItem([col.header, f"{examples}   ({col.note})" if col.note else examples])
                    item.setToolTip(1, item.text(1))
                    node.addChild(item)
                    combo = QComboBox()
                    combo.setObjectName("cell")
                    for value, text in self._kinds():
                        combo.addItem(text, value)
                    combo.setCurrentIndex(combo.findData(col.kind))
                    combo.currentIndexChanged.connect(
                        lambda _, col=col, combo=combo: self._set_kind(col, combo.currentData()))
                    self.tree.setItemWidget(item, 2, combo)
                    self.kind_boxes[id(col)] = combo
                    if not col.sure:
                        for c in range(2):
                            item.setForeground(c, QColor(theme.WARN))
                    elif col.kind == NONE:
                        for c in range(2):
                            item.setForeground(c, QColor(theme.MUTED))
        self.tree.expandAll()
        self.tree.setColumnWidth(0, 230 if self.width() < 1180 else 320)
        self._update_column_warning()
        self._go("columns")

    def _set_kind(self, col, kind: str) -> None:
        col.kind, col.chosen = kind, True
        # Der Verwendungszweck ist nur in Stücke geteilt: alle Teile gehören zusammen
        for table in (t for f in self.files for t in f.tables if col in t.columns):
            if col.index in table.purpose_cols:
                for other in table.columns:
                    if other.index in table.purpose_cols and other is not col:
                        other.kind, other.chosen = kind, True
                        if box := self.kind_boxes.get(id(other)):
                            box.blockSignals(True)
                            box.setCurrentIndex(box.findData(kind))
                            box.blockSignals(False)
        self._update_column_warning()

    def _protect_accounts(self) -> None:
        for project in {id(p): p for p in (self.store.project, self.work)}.values():
            project.detail_modes[details.ACCOUNT] = details.CODE
        self._save_list()
        self._show_options()
        self._update_column_warning()

    def _update_column_warning(self) -> None:
        self.bank_warning.setVisible(any(t.bank for f in self.files for t in f.tables) and
                                     self.store.project.detail_modes.get(details.ACCOUNT, details.KEEP) == details.KEEP)
        missing = [f"{f.relative.name}, {t.name}" if not f.csv_format else f.relative.name
                   for f in self.files for t in f.tables
                   if t.columns and all(c.kind == NONE for c in t.columns)]
        self.column_warning.setVisible(bool(missing))
        self.column_warning.setText("Hier ist noch keine Namensspalte ausgewählt: "
                                    + "; ".join(missing[:6]) + (" …" if len(missing) > 6 else ""))

    # ---- Vorschläge aus Dokumenten ---------------------------------------
    def search_names(self) -> None:
        project = self.work

        def job(_):
            scan = engine.Scan(self.files, project, status=lambda text: self.worker.say(text))      # überlebt diesen Arbeiter
            scan.ask_model(self.worker.say)
            return scan

        self._run("Namen werden gesucht …", job, self._searched, step=SEARCH)

    def _searched(self, scan: engine.Scan) -> None:
        self.scan = scan
        self.off: set[str] = set()              # abgewählte Zeilen der Prüfseite
        self.proceed = False
        self.points = self._open_points() if self.auto else []
        self.compare_names()

    # ---- Offene Punkte
    def _open_points(self) -> list[Point]:
        """Worüber sich Regeln und Sprachmodelle nicht einig sind."""
        points = []
        project = self.work
        if any(t.bank for f in self.files for t in f.tables) and not project.keep_accounts \
                and project.detail_modes.get(details.ACCOUNT, details.KEEP) == details.KEEP:
            points.append(Point("IBAN und Kontonummern", "Die Bankdatei enthält Kontonummern. Deine Antwort gilt für das ganze Projekt.",
                                [("Pseudonymisieren", True), ("Stehen lassen", False)], True, self._accounts_answered, "Bankdaten"))
        for file in self.files:
            for table in file.tables:
                for col in (c for c in table.columns if c.ask):
                    where = file.path.name if file.csv_format else f"{file.path.name}, {table.name}"
                    points.append(Point(f"Spalte „{col.header}“\n{where}", f"{col.ask}\n{' · '.join(col.examples)}", [(t, k) for k, t in self._kinds()],
                                        col.kind, lambda kind, table=table, col=col: self._column_answered(table, col, kind), "Spalten"))
        for item in (d for d in self.scan.own_doubts if d.answer is None):
            points.append(Point(item.value, f"Vielleicht eine übersehene Angabe „{item.name}“:\n{item.sentence}", [("Ersetzen", True), ("Stehen lassen", False)], True,
                                lambda on, item=item: self._own_answered(item, on), f"Ist das „{item.name}“?"))
        for item in self.scan.suggestions:
            if not item.accepted and not item.settled:
                points.append(Point(item.raw, f"Vermutlich kein Name.\n{item.contexts[0] if item.contexts else ''}",
                                    [("Ersetzen", True), ("Stehen lassen", False)], False,
                                    lambda on, item=item: self._name_answered(item, on), "Ist das ein Name?"))
        return points

    def _accounts_answered(self, replace: bool) -> bool:
        for project in {id(p): p for p in (self.store.project, self.work)}.values():
            project.keep_accounts = not replace
        if replace:
            self._protect_accounts()
        self._save_list()
        return False

    def _column_answered(self, table, col, kind: str) -> bool:
        """True, wenn deshalb neu gesucht werden muss."""
        changed = kind != col.kind
        col.ask, col.sure, col.judged, col.chosen = "", True, False, True
        if changed:
            table.set_kind(col, kind)
        return changed

    def _own_answered(self, item, on: bool) -> bool:
        item.answer = on
        if on:
            self.scan.add_own(item.kind, item.value, item.sentence)
        else:                                   # nicht noch einmal fragen
            for project in {id(p): p for p in (self.store.project, self.work)}.values():
                for field in (f for f in project.custom if f.kind == item.kind):
                    field.reject(item.value)
            self._save_list()
        return False

    def _name_answered(self, item, on: bool) -> bool:
        item.accepted, item.settled, item.chosen = on, True, True
        return False

    def _points_done(self, values: list) -> None:
        points, self.points = self.points, []
        again = [p.apply(v) for p, v in zip(points, values)]
        if any(again):
            project, before = self.work, self.scan

            def done(scan: engine.Scan) -> None:
                self.scan = scan
                self.compare_names()
            self._run("Namen werden gesucht …", lambda _: engine.Scan(self.files, project, before), done)
        else:
            self.compare_names()                # Antworten zu Personen stehen in self.given

    def add_extra(self) -> None:
        """Vom Nutzer ergänzter Name."""
        name = self.extra_name.text().strip()
        if len(name) < 2:
            return
        self._keep_choices()

        def done(count: int) -> None:
            if count:
                self.extra_name.clear()
                self.compare_names()
            else:
                self.scan.extra.remove(name)
                QMessageBox.information(self, "Nicht gefunden", f"„{name}“ kommt in den Dokumenten nicht vor. Bitte die Schreibweise prüfen.")

        self._run("Name wird gesucht …", lambda _: self.scan.add_name(name), done)

    def show_terms(self) -> None:
        dialog = Dialog(self, "Bleibt stehen", 620)
        dialog.box.addWidget(label("Diese Wörter hält die App für medizinische Fachbegriffe. Ist doch ein Name dabei, "
                                   "trage ihn auf der Prüfseite unten ein.", "info"))
        text = label(", ".join(self.scan.terms))
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        area = QScrollArea()
        area.setWidget(text)
        area.setWidgetResizable(True)
        area.setMinimumHeight(180)
        dialog.box.addWidget(area, 1)
        dialog.box.addLayout(row(None, button("Schließen", dialog.accept, True)))
        dialog.exec()

    # ---- Antworten sichern
    def _load_draft(self) -> None:
        """Antworten aus einem abgebrochenen Durchlauf mit genau diesen Dateien. Andere Dateien könnten andere Menschen meinen."""
        self._flush_draft()
        self.draft_store = self.store
        self.draft_key = hashlib.sha256("".join(sorted(f.digest for f in self.files)).encode()).hexdigest()
        saved = self.store.draft(self.draft_key)
        plain = lambda x: tuple(plain(y) for y in x) if isinstance(x, list) else x
        people = {plain(who): plain(answer) for who, answer in saved.get("people", [])}
        points = {plain(what): value for what, value in saved.get("points", [])}
        self.draft, self.restored = {"people": people, "points": points}, len(people) + len(points)
        self.given.update(people)

    def _keep_draft(self, kind: str, what: tuple, value) -> None:
        """Antwort merken und gleich darauf sichern. Beim nachträglichen Ändern gibt es schon fertige Kopien: dann nicht."""
        if self.base is not None or self.draft_store is None:
            return
        self.draft[kind][what] = value
        if value is None:
            del self.draft[kind][what]
        if not self.draft_timer.isActive():
            self.draft_timer.start()

    def _flush_draft(self) -> None:
        if self.draft_timer.isActive():
            self.draft_timer.stop()
            self._save_draft()

    def _save_draft(self) -> None:
        answers = {kind: list(found.items()) for kind, found in self.draft.items() if found}
        try:
            self.draft_store.save_draft(self.draft_key, answers)
        except OSError as e:
            self.draft_store = None             # nur einmal melden
            QMessageBox.warning(self, "Antworten sichern", "Deine Antworten konnten nicht zwischengespeichert werden. Du kannst weiterarbeiten, "
                                                           f"schließe die App aber erst, wenn die Kopien fertig sind. ({e.strerror})")

    def _drop_draft(self) -> None:
        """Fertig: Die Entscheidungen stehen jetzt im Projekt."""
        self.draft_timer.stop()
        self.draft = {"people": {}, "points": {}}
        if self.draft_store is not None:
            try:
                self.draft_store.save_draft(self.draft_key, {})
            except OSError as e:
                diagnose.record(e)              # schadet nicht: verschlüsselt und gilt nur für genau diese Dateien

    # ---- Rückfragen und Namen --------------------------------------------
    def compare_names(self, replay: bool = True) -> None:
        self.replay = replay                    # False: frühere Antworten noch einmal zeigen
        self._run("Namen werden verglichen …", lambda _: self.scan.resolver(self.auto).prepare(), self._compared)

    def _compared(self, resolver: Resolver) -> None:
        self.resolver = resolver
        self.round = 0
        self._ask_open()

    def _ask_open(self) -> None:
        """Alle offenen Fragen auf einer Seite; Folgefragen kommen in einer weiteren Runde."""
        self.questions = self.resolver.open_questions()
        while self.questions and all(self._earlier_answer(q) is not None for q in self.questions) and self.replay:
            for q in self.questions:            # schon einmal beantwortet, nichts Neues dazugekommen
                self._give_answer(q, self._earlier_answer(q))
            self.questions = self.resolver.open_questions()
        if self.questions or self.points:
            self.round += 1
            self.show_questions()
        elif not self.replay and not self.round:
            self._back_from_questions()         # „Zurück“, aber es gab hier gar keine Fragen
        else:
            self.show_review()

    def _build_questions(self) -> Page:
        page = Page("Rückfragen", "")
        self.question_title, self.question_info = page.title, page.info
        self.kind_box = QComboBox()
        self.kind_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind_box.setMinimumContentsLength(24)
        self.kind_box.currentIndexChanged.connect(lambda _: self._kind_chosen())
        self.only_open = QCheckBox("Nur offene zeigen")
        self.only_open.toggled.connect(self._only_open)
        self.undo_button = button("Rückgängig", self._undo_shown, quiet=True)
        self.undo_button.setToolTip("Nimmt die gemeinsam gegebenen Antworten zurück. Was du einzeln gewählt hast, bleibt.")
        self.same_button = button("Offene: dieselbe Person", lambda: self._answer_shown(True))
        self.other_button = button("Offene: neue Person", lambda: self._answer_shown(False))
        self.same_button.setToolTip("Gilt für alle angezeigten offenen Zeilen, bei denen nur eine Person in Frage kommt")
        self.other_button.setToolTip("Gilt für alle angezeigten offenen Zeilen: Jeder Name bekommt ein eigenes Pseudonym")
        page.body.addLayout(row(self.kind_box, self.only_open, None, self.same_button, self.other_button))
        self.question_table = make_table(["", "", ""], {2: 310}, row_height=56)
        self.question_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)      # Zeilen sind unterschiedlich hoch
        self.question_marker = RowMarker(self.question_table)
        self.question_table.setItemDelegate(self.question_marker)
        self.question_cells, self.fit_timer = [], QTimer(self, singleShot=True, interval=0)
        self.fit_timer.timeout.connect(self._fit_questions)
        self.question_table.horizontalHeader().sectionResized.connect(lambda *_: self.fit_timer.start())
        page.body.addWidget(self.question_table, 1)
        self.question_left = label("", "info", wrap=False)
        self.question_next = button("Weiter", self.questions_done, True)
        self.next_open = button("Nächste offene Frage", self.show_next_open)
        page.footer(button("Zurück", self._back_from_questions), self.question_left, self.next_open, self.undo_button, None, self.question_next)
        return page

    def _earlier_answer(self, question) -> "int | str | NameRef | None":
        """Früher gewählt: Nummer der Person, 0 = eine neue, NOBODY = kein Name, ein noch offener Name. None = noch nicht beantwortet."""
        kind, *what = self.given.get(question.ref.identity) or ("",)
        if kind == "new":
            return 0
        if kind == NOBODY:
            return NOBODY if question.may_be_no_name else None
        if kind == "ref":
            return self.resolver.find_ref(what[0])
        if kind == "person":
            pid, raw, birth = what
            found = [p.id for p in self.resolver.project.persons.values() if p.aliases[:1] == [raw] and "".join(p.births[:1]) == birth]
            return found[0] if len(found) == 1 else pid if pid in found else None
        return None

    def _remember_answer(self, question, value) -> None:
        if isinstance(value, NameRef):
            self.given[question.ref.identity] = ("ref", value.identity)
        elif value == NOBODY:
            self.given[question.ref.identity] = (NOBODY,)
        elif value:                             # Nummern können sich beim nächsten Vergleich ändern
            person = self.resolver.project.persons[value]
            self.given[question.ref.identity] = ("person", value, "".join(person.aliases[:1]), "".join(person.births[:1]))
        else:
            self.given[question.ref.identity] = ("new",) if value == 0 else None
        self._keep_draft("people", question.ref.identity, self.given[question.ref.identity])

    def _give_answer(self, question, value) -> None:
        if isinstance(value, NameRef):
            self.resolver.answer_same(value, question)
        elif value == NOBODY:
            self.resolver.answer_no_name(question)
        else:
            self.resolver.answer(value or None, question)

    def _answer_text(self, value) -> str:
        if isinstance(value, NameRef):
            return f"Das ist {value.shown}"
        person = self.resolver.project.persons[value]
        return f"Das ist {person.display}" + (f" (geb. {german_date(person.births[0])})" if person.births else "")

    def show_questions(self) -> None:
        table, count = self.question_table, len(self.points) + len(self.questions)
        table.setRowCount(0)
        table.setRowCount(count)
        table.setHorizontalHeaderLabels(["Worum geht es?", "Zum Vergleich", "Deine Entscheidung"] if self.points else
                                        ["Name in der Datei", "Schon bekannt", "Dieselbe Person?"])
        self.answer_boxes: list[QComboBox] = []
        self.question_cells: list[tuple] = []           # je Zeile: links, rechts, unter dem Auswahlfeld
        self.last_index: list[int] = []
        self.filled, self.filling = set(), False        # gemeinsam beantwortete Zeilen
        self._mark(-1)
        plain = lambda text, color: f'<div style="color:{color}">{html.escape(text).replace(chr(10), "<br>")}</div>'
        for r, p in enumerate(self.points):
            values, earlier = [v for _, v in p.options], self.draft["points"].get((p.category, p.raw))
            self._question_row(r, plain(p.raw, theme.TEXT), plain(p.reason, theme.MUTED), "", p.raw, [*p.options],
                               1 + values.index(earlier if earlier in values else p.preset))
        for r, q in enumerate(self.questions, len(self.points)):
            options = [(self._answer_text(person.id), person.id) for person, _ in q.candidates]
            earlier = self._earlier_answer(q)           # Antwort von vorhin wieder eintragen
            if earlier and earlier != NOBODY and all(earlier != v for _, v in options):
                options.append((self._answer_text(earlier), earlier))
            options += [(NEW_PERSON, 0), *([(NO_NAME, NOBODY)] if q.may_be_no_name else []), (PICK_PERSON, PICK)]
            other = q.candidates[0][0].display if len(q.candidates) == 1 else None
            self._question_row(r, ref_html(q.ref, other), "", q.category, q.raw, options,
                               next((i for i, (_, v) in enumerate(options, 1) if earlier is not None and v == earlier), 0))
            self._show_known(r)
        kinds = Counter(x.category for x in self._entries())
        self.kind_box.blockSignals(True)
        self.kind_box.clear()
        self.kind_box.addItem(f"Alle Fragen ({count})", "")
        for kind, count in kinds.most_common():
            self.kind_box.addItem(f"{kind} ({count})", kind)
        self.kind_box.blockSignals(False)
        self.kind_box.setVisible(len(kinds) > 1)
        self._set_only_open(False)
        self.undo_button.hide()
        for item in (self.same_button, self.other_button):
            item.setVisible(len(self.questions) > 1)
        self.question_title.setText("Offene Punkte" if self.points else "Rückfragen")
        self.question_info.setText(
            "Nur hier ist sich die App nicht sicher. Wo es einen Vorschlag gibt, ist er schon eingetragen." if self.points else
            ("Durch deine Antworten sind noch Fragen dazugekommen. " if self.round > 1 else "") +
            "Ist links und rechts derselbe Mensch gemeint? Dann bekommen beide Namen dasselbe Pseudonym. "
            "Was sich im Namen unterscheidet, ist orange.")
        if self.restored and self.replay and self.round == 1 and (back := sum(box.currentIndex() > 0 for box in self.answer_boxes[len(self.points):])):
            self.question_info.setText(f"{'Eine Antwort ist' if back == 1 else f'{back} Antworten sind'} vom letzten Mal noch eingetragen. " + self.question_info.text())
        self._filter_questions()
        self._count_open()
        self._go("questions")
        self._fit_questions()

    def _entries(self) -> list:
        """Alle Zeilen der Seite: erst offene Punkte, dann Rückfragen zu Personen."""
        return [*self.points, *self.questions]

    def _question_row(self, r: int, left: str, right: str, below: str, name: str, options: list[tuple[str, object]], current: int) -> None:
        cells = []
        for c, text in ((0, left), (1, right), (2, below)):
            text_label = label(text, "small" if c == 2 else "")
            text_label.setTextFormat(Qt.TextFormat.PlainText if c == 2 else Qt.TextFormat.RichText)
            text_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            holder = QWidget()
            holder.setObjectName("clear")
            layout = QVBoxLayout(holder)
            layout.setContentsMargins(*CELL_MARGINS)
            layout.setSpacing(6)
            if c == 2:
                layout.addWidget(box := self._answer_box(r, name, options, current))
                text_label.setVisible(bool(below))
            layout.addWidget(text_label)
            layout.addStretch()
            self.question_table.setItem(r, c, QTableWidgetItem())       # zeichnet die Trennlinie
            self.question_table.setCellWidget(r, c, holder)
            cells.append(text_label)
        self.question_cells.append(tuple(cells))
        self.answer_boxes.append(box)
        self.last_index.append(current)

    def _answer_box(self, r: int, name: str, options: list[tuple[str, object]], current: int) -> QComboBox:
        box = QComboBox()
        box.setObjectName("cell")
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.addItem("Bitte wählen", None)
        for text, value in options:
            box.addItem(text, value)
        box.setCurrentIndex(current)
        box.setToolTip(box.currentText() if current else "")
        box.currentIndexChanged.connect(lambda _: self._answered(r))
        box.setAccessibleName(f"{name}: Bitte wählen")
        box.wheelEvent = lambda event: event.ignore()       # beim Scrollen nichts verstellen
        return box

    def _show_known(self, r: int) -> None:
        """Rechte Seite: wer gemeint sein könnte. Nach der Antwort treten die übrigen zurück."""
        q, value = self.questions[r - len(self.points)], self.answer_boxes[r].currentData()
        parts = []
        candidates = [p for p, _ in q.candidates]
        picked = bool(value) and value != NOBODY and all(p.id != value for p in candidates)      # selbst herausgesucht
        if picked:
            parts.append(ref_html(value, q.raw) if isinstance(value, NameRef) else known_html(self.resolver.project.persons[value], self.resolver, q.raw))
        candidates.sort(key=lambda p: p.id != value)
        parts += [known_html(p, self.resolver, q.raw, value is not None and p.id != value) for p in candidates[:3]]
        if len(candidates) > 3:
            parts.append(f'<div style="color:{theme.MUTED}">und {len(candidates) - 3} weitere im Auswahlfeld</div>')
        reason = q.category if q.same_name else "\n".join(dict.fromkeys(reason for _, reason in q.candidates))
        self.question_cells[r][2].setText("Von dir ausgewählt" if picked else "Bleibt stehen und wird künftig nicht mehr gefragt" if value == NOBODY else reason)
        self.question_cells[r][1].setText('<div style="font-size:9px">&nbsp;</div>'.join(parts))

    def _fit_questions(self, rows: list[int] | None = None) -> None:
        """Zeilenhöhe nach dem Inhalt, auch wenn das Fenster schmaler wird."""
        left, top, right, bottom = CELL_MARGINS
        for r in range(len(self.question_cells)) if rows is None else rows:
            heights = [0 if c == 2 and not cell.text() else cell.heightForWidth(self.question_table.columnWidth(c) - CELL_PADDING - left - right)
                       for c, cell in enumerate(self.question_cells[r])]
            heights[2] += self.answer_boxes[r].sizeHint().height() + (6 if heights[2] else 0)
            self.question_table.setRowHeight(r, max(heights) + top + bottom + 2)

    def _open_rows(self, kind: str = "") -> list[int]:
        """Noch nicht beantwortete Zeilen, auf Wunsch nur die einer Art."""
        return [r for r, (q, box) in enumerate(zip(self._entries(), self.answer_boxes))
                if box.currentIndex() == 0 and (not kind or q.category == kind)]

    def _filter_questions(self, keep: "set[int] | frozenset[int]" = frozenset()) -> None:
        """`keep`: eben beantwortete Zeilen, die auch bei „Nur offene zeigen“ stehen bleiben."""
        kind, only = self.kind_box.currentData(), self.only_open.isChecked()
        for r, (q, box) in enumerate(zip(self._entries(), self.answer_boxes)):
            self.question_table.setRowHidden(r, bool(kind) and q.category != kind or only and box.currentIndex() != 0 and r not in keep)

    def _set_only_open(self, on: bool) -> None:
        self.only_open.blockSignals(True)
        self.only_open.setChecked(on)
        self.only_open.blockSignals(False)

    def _kind_chosen(self) -> None:
        if not self._open_rows(self.kind_box.currentData()):        # sonst wäre die Seite leer
            self._set_only_open(False)
        self._filter_questions()

    def _only_open(self, on: bool) -> None:
        if on and not self._open_rows(self.kind_box.currentData()):
            self._all_kinds()
        self._filter_questions()

    def _all_kinds(self) -> None:
        self.kind_box.blockSignals(True)
        self.kind_box.setCurrentIndex(0)
        self.kind_box.blockSignals(False)

    def show_next_open(self) -> None:
        """Springt zur nächsten offenen Zeile, nach der letzten wieder zur ersten."""
        rows = self._open_rows(self.kind_box.currentData())
        if not rows:
            self._all_kinds()                   # in dieser Art ist alles beantwortet
            rows = self._open_rows()
        if not rows:
            return
        self._filter_questions()
        target = next((r for r in rows if r > self.marked), rows[0])
        self._mark(target)
        self.question_table.scrollTo(self.question_table.model().index(target, 0), QAbstractItemView.ScrollHint.PositionAtCenter)
        self.answer_boxes[target].setFocus(Qt.FocusReason.OtherFocusReason)

    def _mark(self, index: int) -> None:
        self.marked = self.question_marker.row = index
        self.question_table.viewport().update()

    def _answer_shown(self, same: bool) -> None:
        """Füllt nur, was noch offen ist. Einzeln gegebene Antworten bleiben."""
        skipped, filled = 0, []
        self.filling = True
        for r in self._open_rows(self.kind_box.currentData()):
            if r < len(self.points):
                continue
            if same and len(self.questions[r - len(self.points)].candidates) != 1:
                skipped += 1
                continue
            self.answer_boxes[r].setCurrentIndex(1 if same else self.answer_boxes[r].findText(NEW_PERSON))
            filled.append(r)
        self.filling = False
        if filled:
            self.filled = set(filled)
        self.undo_button.setVisible(bool(self.filled))
        # Bleibt nichts offen, wäre die Seite bei „Nur offene zeigen“ leer.
        self._filter_questions(frozenset() if self._open_rows(self.kind_box.currentData()) else frozenset(filled))
        self._count_open()
        if skipped:
            self.question_left.setText(f"{self.question_left.text()}, davon {skipped} nicht eindeutig")

    def _undo_shown(self) -> None:
        self.filling = True
        for r in self.filled:
            self.answer_boxes[r].setCurrentIndex(0)
        self.filling, self.filled = False, set()
        self.undo_button.hide()
        self._filter_questions()
        self._count_open()

    def _hide_answered(self, index: int) -> None:
        """Bei „Nur offene zeigen“: Die eben beantwortete Zeile bleibt zum Korrigieren stehen, frühere verschwinden."""
        table = self.question_table
        gone = [r for r, box in enumerate(self.answer_boxes) if r != index and box.currentIndex() != 0 and not table.isRowHidden(r)]
        above, bar = sum(table.rowHeight(r) for r in gone if r < index), table.verticalScrollBar()
        at = bar.value()
        for r in gone:
            table.hideRow(r)
        table.updateGeometries()
        bar.setValue(at - above)                # die Zeile unter der Maus soll nicht wegspringen

    def _answered(self, index: int) -> None:
        box = self.answer_boxes[index]
        if box.currentData() == PICK:
            self._select_quietly(box, self.last_index[index])       # gilt, falls die Auswahl abgebrochen wird
            QTimer.singleShot(0, lambda: self.pick_person(index))
            return
        self.last_index[index] = box.currentIndex()
        box.setToolTip(box.currentText() if box.currentIndex() else "")
        if index >= len(self.points):
            self._remember_answer(self.questions[index - len(self.points)], box.currentData())
            self._show_known(index)
            self._fit_questions([index])
        else:
            point = self.points[index]
            self._keep_draft("points", (point.category, point.raw), box.currentData())
        if self.filling:                        # gemeinsame Antwort: Anzeige folgt am Ende
            return
        self.filled.discard(index)
        self.undo_button.setVisible(bool(self.filled))
        if self.only_open.isChecked():
            self._hide_answered(index)
        self._count_open()

    @staticmethod
    def _select_quietly(box: QComboBox, index: int) -> None:
        box.blockSignals(True)
        box.setCurrentIndex(index)
        box.blockSignals(False)

    def pick_person(self, index: int) -> None:
        """Jemanden wählen, den die App nicht vorgeschlagen hat."""
        box, question = self.answer_boxes[index], self.questions[index - len(self.points)]
        dialog = PersonDialog(self, self.resolver, question.ref)
        if not dialog.exec() or dialog.choice is None:
            return
        at = next((i for i in range(1, box.count()) if box.itemData(i) == dialog.choice), 0)
        if not at:
            at = box.findText(NEW_PERSON)
            box.blockSignals(True)
            box.insertItem(at, self._answer_text(dialog.choice), dialog.choice)
            box.blockSignals(False)
        box.setCurrentIndex(at)

    def _count_open(self) -> None:
        left = sum(1 for box in self.answer_boxes if box.currentIndex() == 0)
        self.question_left.setText("Alle Fragen beantwortet" if not left else f"{left} von {len(self.answer_boxes)} offen")
        self.question_next.setEnabled(left == 0)
        self.next_open.setVisible(left > 0)
        for item in (self.same_button, self.other_button):
            item.setEnabled(left > 0)

    def questions_done(self) -> None:
        self._flush_draft()
        if self.points:
            self._points_done([box.currentData() for box in self.answer_boxes[:len(self.points)]])
            return
        for q, box in zip(self.questions, self.answer_boxes):
            self._give_answer(q, box.currentData())
        self._ask_open()

    def _back_from_questions(self) -> None:
        if any(f.tables for f in self.files) and not self.auto:
            self.show_columns()
        else:
            self.show_files()

    def _build_review(self) -> Page:
        page = Page("Namen prüfen", "")
        self.review_info = page.info
        self.review = make_table(["", "Gefunden", "Person oder Gruppe", "Pseudonym"], {0: 44, 3: 230})
        page.body.addWidget(self.review, 1)
        self.review.itemChanged.connect(self._ticked)
        self.extra_name = QLineEdit(placeholderText="Fehlt ein Name? Hier eintragen, z. B. Erika Beispiel")
        self.extra_name.returnPressed.connect(self.add_extra)
        self.term_button = button("", self.show_terms, quiet=True)
        line = row(self.extra_name, button("Hinzufügen", self.add_extra), self.term_button)
        line.setContentsMargins(0, 0, 0, 0)
        self.extra_row = QWidget()
        self.extra_row.setObjectName("clear")
        self.extra_row.setLayout(line)
        page.body.addWidget(self.extra_row)
        self.review_next = button("", self.review_done, True)
        page.footer(button("Zurück", self._back_from_review), None, self.review_next)
        return page

    def _back_from_review(self) -> None:
        if self.given:           # Antworten noch einmal ansehen
            self._keep_choices()
            self.compare_names(replay=False)
        else:
            self._back_from_questions()

    def _row_key(self, value) -> str:
        """Bleibt gleich, auch wenn die Personen neu nummeriert werden."""
        if isinstance(value, int):
            person = self.resolver.project.persons[value]
            return f"person:{person.name.key}:{','.join(person.births)}"
        return str(value)

    def _keep_choices(self) -> bool:
        """Häkchen merken. True, wenn sich bei den unsicheren Funden etwas geändert hat."""
        changed, self.off = False, set()
        for r in range(self.review.rowCount()):
            item = self.review.item(r, 0)
            value, on = item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked
            if isinstance(value, str) and value.startswith("unsicher:"):
                found = self.scan.suggestions[int(value[9:])]
                changed, found.accepted = changed or found.accepted != on, on
                found.settled = found.chosen = True
            elif not on:
                self.off.add(self._row_key(value))
        for project in {id(p): p for p in (self.store.project, self.work)}.values():
            project.rules = list(self.resolver.project.rules)
        return changed

    def _ticked(self, item: QTableWidgetItem) -> None:
        value = item.data(Qt.ItemDataRole.UserRole) if item.column() == 0 else None
        if isinstance(value, str) and value.startswith("unsicher:") and (shown := self.review.item(item.row(), 3)):
            on = item.checkState() == Qt.CheckState.Checked
            shown.setText((shown.data(Qt.ItemDataRole.UserRole) or "wird ersetzt") if on else "bleibt stehen")
            shown.setForeground(QColor(theme.ACCENT if on else theme.MUTED))

    def _show_unsure(self, codes: dict[str, str]) -> None:
        """Unsichere Funde zuerst: Sie werden im Zweifel ersetzt, ein Blick genügt."""
        for r, item in enumerate(self.scan.suggestions):
            self.review.setItem(r, 0, check_item(item.accepted, f"unsicher:{r}"))
            for c, text in ((1, item.raw), (2, item.contexts[0] if item.contexts else ""), (3, "")):
                cell = QTableWidgetItem(text)
                cell.setToolTip("\n".join(item.contexts))
                if c == 2:
                    cell.setForeground(QColor(theme.WARN))
                elif c == 3:
                    cell.setData(Qt.ItemDataRole.UserRole, codes.get(item.raw, ""))
                    cell.setFont(theme.mono())
                self.review.setItem(r, c, cell)
            self._ticked(self.review.item(r, 0))

    def show_review(self) -> None:
        project = self.resolver.project
        spellings: dict[int, dict[str, None]] = {}
        refs = [s.ref for hit in self.scan.cells for s in hit.segments] + [h.ref for _, h in self.scan.hits if h.sure]
        for ref in refs:
            if ref is not None and ref.pid is not None:
                spellings.setdefault(ref.pid, {})[ref.raw] = None
        raws_by_key = {parse_name(s.raw).key: s.raw for s in self.scan.suggestions}
        codes = {raws_by_key[h.key]: project.pseudonym(h.ref.pid) for _, h in self.scan.hits
                 if h.key in raws_by_key and h.ref is not None and h.ref.pid is not None}
        unsure = len(self.scan.suggestions)
        book, more = self.scan.book, self.scan.details
        firms = self.scan.firms
        extra = unsure + len(spellings) + len(book.counts) + len(more.counts)
        self.review.setRowCount(0)
        self.review.setRowCount(extra + len(firms.counts) + len(firms.removed))
        self._show_unsure(codes)
        self._show_companies(extra)
        maybe_firms = self.scan.cell_names()
        same_name = project.key_index()         # einmal für alle: bei Tausenden Personen dauert das sonst Minuten
        for r, (pid, raws) in enumerate(sorted(spellings.items()), unsure):
            # Schon bekannte Personen sind in früheren Dateien ersetzt worden: nicht mehr abwählbar
            self.review.setItem(r, 0, check_item(True, pid, enabled=pid not in self.work.persons))
            person = project.persons[pid]
            shown = person.display + (f" (geb. {german_date(person.births[0])})" if len(
                same_name.get(person.name.key, ())) > 1 and person.births else "")
            for c, text in enumerate((" | ".join(raws), shown, project.pseudonym(pid)), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c == 1:
                    item.setForeground(QColor(theme.MUTED))
                elif c == 3:
                    item.setForeground(QColor(theme.ACCENT))
                    item.setFont(theme.mono())
                if c != 2 or pid not in maybe_firms:
                    self.review.setItem(r, c, item)
            if pid in maybe_firms:
                self._cell_box(r, shown, [IS_COMPANY, *companies.GROUP_NAMES], f"Wer oder was ist {shown}?", False,
                               lambda box, text=maybe_firms[pid]: box.currentIndex() > 0
                               and self._reclassify("group", text, companies.OTHER if box.currentText() == IS_COMPANY else box.currentText()))
        for r, number in enumerate(sorted(book.counts), unsure + len(spellings)):
            entry = book.entries[number]
            # Frühere Adressen darf man abwählen: gilt dann nur für die neuen Kopien
            self.review.setItem(r, 0, check_item(number not in book.skipped, f"adresse:{number}"))
            new = "geschwärzt" if book.mode == address.BLACK else \
                ", ".join(book.render(entry, kind) for kind, part in (("Straße", entry.street), ("Ort", entry.place)) if part)
            for c, text in enumerate((entry.display, "Adresse", new), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c == 2:
                    item.setForeground(QColor(theme.MUTED))
                elif c == 3 and book.mode == address.CODE:
                    item.setForeground(QColor(theme.ACCENT))
                    item.setFont(theme.mono())
                self.review.setItem(r, c, item)
        for r, name in enumerate(sorted(more.counts, key=lambda n: (details.order(more.entries[n].kind), more.entries[n].number)),
                                 unsure + len(spellings) + len(book.counts)):
            entry = more.entries[name]
            self.review.setItem(r, 0, check_item(name not in more.skipped, f"angabe:{name}"))
            hidden = more.mode(entry.kind) == address.BLACK
            for c, text in enumerate((entry.value, details.name_of(entry.kind),
                                      "geschwärzt" if hidden else more.render(name)), 1):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c == 2 or hidden and c == 3:
                    item.setForeground(QColor(theme.MUTED))
                elif c == 3:
                    item.setForeground(QColor(theme.ACCENT))
                    item.setFont(theme.mono())
                self.review.setItem(r, c, item)
        self.review_next.setText("Weiter zu den PDF-Seiten" if self._pdf_pages() else self._save_text())
        found = "1 Person" if len(spellings) == 1 else f"{len(spellings)} Personen"
        if book.counts:
            found += ", 1 Adresse" if len(book.counts) == 1 else f", {len(book.counts)} Adressen"
        if firms.counts:
            found += ", 1 Firma" if len(firms.counts) == 1 else f", {len(firms.counts)} Firmen"
        if more.counts:
            found += ", 1 weitere Angabe" if len(more.counts) == 1 else f", {len(more.counts)} weitere Angaben"
        found += " gefunden. "
        if unsure:
            found += "Orange: Hier ist sich die App nicht sicher und ersetzt im Zweifel. "
        for r in range(self.review.rowCount()):         # frühere Auswahl wieder eintragen
            item = self.review.item(r, 0)
            if self.off and item.flags() & Qt.ItemFlag.ItemIsEnabled and self._row_key(item.data(Qt.ItemDataRole.UserRole)) in self.off:
                item.setCheckState(Qt.CheckState.Unchecked)
        self.extra_row.setVisible(bool(self.scan.documents))
        self.term_button.setVisible(bool(self.scan.terms))
        self.term_button.setText(f"Bleibt stehen ({len(self.scan.terms)}) …")
        self.review_info.setText(found + (
            "Entferne das Häkchen, wenn etwas stehen bleiben soll, zum Beispiel die Adresse der eigenen Praxis."
            if book.counts or more.counts or firms.counts else "Entferne das Häkchen, falls etwas kein Name ist, zum Beispiel „Zwischensumme“."))
        if self.auto:                           # nichts mehr offen: gleich weiter
            self._after_review()
            return
        self._go("review")
        if self.proceed:                        # nur kurz neu zugeordnet, jetzt weiter wie gewünscht
            self.proceed = False
            self._after_review()

    def _cell_box(self, r: int, current: str, choices: list[str], name: str, editable: bool, changed) -> None:
        box = QComboBox()
        box.setObjectName("cell")
        box.setEditable(editable)
        if not editable:
            box.addItem(current)
        box.addItems(choices)
        box.setCurrentText(current)
        box.setAccessibleName(name)
        box.wheelEvent = lambda event: event.ignore()
        box.activated.connect(lambda _: changed(box))
        if editable:
            box.lineEdit().editingFinished.connect(lambda: changed(box))
        holder = QWidget()
        holder.setObjectName("clear")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 14, 0)
        layout.addWidget(box)
        self.review.setCellWidget(r, 2, holder)

    def _reclassify(self, action: str, text: str, group: str = "") -> None:
        """Mensch statt Firma oder umgekehrt: als Regel merken und neu zuordnen."""
        self.scan.firms.rename_rule(action, text, group)
        self._keep_choices()
        project, before = self.work, self.scan

        def done(scan: engine.Scan) -> None:
            self.scan = scan
            self.compare_names()

        # Erst nach dem Klick neu aufbauen, das Auswahlfeld lebt sonst noch
        QTimer.singleShot(0, lambda: self._run("Wird neu zugeordnet …", lambda _: engine.Scan(self.files, project, before), done))

    def _show_companies(self, start: int) -> None:
        """Firmen mit änderbarer Gruppe, danach durch Regeln entfernte Texte."""
        firms = self.scan.firms
        groups = sorted({c.group for c in self.resolver.project.companies} | set(companies.GROUP_NAMES), key=str.casefold)
        for r, key in enumerate(sorted(firms.counts, key=lambda k: (firms.entries[k].group.casefold(), firms.entries[k].number)), start):
            entry = firms.entries[key]
            self.review.setItem(r, 0, check_item(key not in firms.skipped, f"firma:{key}"))
            for c, text in ((1, entry.name), (3, entry.code if firms.text_mode != companies.BLACK else "geschwärzt")):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if c == 3:
                    item.setForeground(QColor(theme.ACCENT))
                    item.setFont(theme.mono())
                self.review.setItem(r, c, item)
            self._cell_box(r, entry.group, [IS_PERSON, *groups], f"Gruppe von {entry.name}", True, lambda box, k=key: self._move_company(k, box))
        for r, (text, count) in enumerate(sorted(firms.removed.items()), start + len(firms.counts)):
            self.review.setItem(r, 0, check_item(True, None, enabled=False))
            for c, shown in ((1, text), (2, f"eigene Regel, {count}-mal"), (3, "entfernt")):
                item = QTableWidgetItem(shown)
                item.setForeground(QColor(theme.MUTED if c > 1 else theme.TEXT))
                self.review.setItem(r, c, item)

    def _move_company(self, key: str, box: QComboBox) -> None:
        firms = self.scan.firms
        if box.currentText() == IS_PERSON:
            box.setCurrentText(firms.entries[key].group)
            self._reclassify("person", firms.entries[key].name)
            return
        if box.currentText().strip() and companies.clean_group(box.currentText()) != firms.entries[key].group:
            entry = firms.move(key, box.currentText())
            for r in range(self.review.rowCount()):
                if self.review.item(r, 0).data(Qt.ItemDataRole.UserRole) == f"firma:{key}":
                    self.review.item(r, 3).setText(entry.code if firms.text_mode != companies.BLACK else "geschwärzt")
        box.setCurrentText(firms.entries[key].group)

    def _unchecked(self) -> set[int]:
        """Abgewählte Personen; abgewählte Adressen und Angaben gehen gleich an ihre Bücher."""
        off = [self.review.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.review.rowCount())
               if self.review.item(r, 0).checkState() != Qt.CheckState.Checked]
        texts = [x.split(":", 1) for x in off if isinstance(x, str)]
        self.scan.book.finish({int(value) for kind, value in texts if kind == "adresse"})
        self.scan.details.finish({value for kind, value in texts if kind == "angabe"})
        self.scan.firms.finish({value for kind, value in texts if kind == "firma"})
        return {x for x in off if isinstance(x, int)}

    def review_done(self) -> None:
        if self._keep_choices():                # unsicheren Fund an- oder abgewählt
            self.proceed = True
            self.compare_names()
        else:
            self._after_review()

    def _after_review(self) -> None:
        # Digitale PDFs brauchen keinen Blick, gescannte schon: Die Texterkennung kann sich verlesen
        scanned = any(b.ocr for f in self.files if f.is_pdf for b in f.blocks)
        if self._pdf_pages() and (scanned or not self.auto):
            self.show_preview()
        else:
            self.export()

    # ---- Schwärzen -------------------------------------------------------
    def _pdf_pages(self) -> list[tuple[engine.SourceFile, int]]:
        return [(f, n) for f in self.files if f.is_pdf for n in range(pdf.page_count(f.data))]

    def _build_preview(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = QFrame()
        top.setObjectName("topbar")
        bar = QHBoxLayout(top)
        bar.setContentsMargins(16, 10, 20, 10)
        bar.setSpacing(12)
        self.preview_name = label("", "subtitle", wrap=False)
        self.page_back = button("", lambda: self._turn(-1), icon="links")
        self.page_next = button("", lambda: self._turn(1), icon="rechts")
        for item, name in ((self.page_back, "Vorige Seite"), (self.page_next, "Nächste Seite")):
            item.setToolTip(name)
            item.setAccessibleName(name)
            item.setFixedWidth(44)
        self.preview_info = label("", "info", wrap=False)
        self.save_button = button("Kopien speichern …", self.export, True)
        left = row(button("Namen", lambda: self._go("review"), icon="links", quiet=True), self.preview_name, None)
        middle = row(self.page_back, self.preview_info, self.page_next)
        bar.addLayout(left, 1)
        bar.addLayout(middle)
        bar.addLayout(row(None, self.save_button), 1)
        outer.addWidget(top)

        inner = QHBoxLayout()
        inner.setSpacing(0)
        tools = QFrame()
        tools.setObjectName("toolbar")
        tools.setFixedWidth(97)
        column = QVBoxLayout(tools)
        column.setContentsMargins(10, 16, 10, 16)
        column.setSpacing(6)
        self.draw_tool = tool("Balken", "balken", lambda: self._set_tool(True), checkable=True)
        self.pick_tool = tool("Auswahl", "zeiger", lambda: self._set_tool(False), checkable=True)
        self.undo_tool = tool("Zurück", "rueckgaengig", lambda: self.page_view.undo())
        self.draw_tool.setToolTip("Mit gedrückter Maustaste einen Balken ziehen")
        self.pick_tool.setToolTip("Eigene Balken verschieben, an den Ecken ändern, mit Entf löschen")
        self.undo_tool.setToolTip("Letzte Änderung zurücknehmen (Strg+Z)")
        for item in (self.draw_tool, self.pick_tool, self.undo_tool):
            column.addWidget(item)
        column.addStretch()
        column.addWidget(tool("Größer", "plus", lambda: self._zoom(1.25)))
        column.addWidget(tool("Kleiner", "minus", lambda: self._zoom(0.8)))
        inner.addWidget(tools)

        self.page_view = PageView()
        self.page_view.changed.connect(self._preview_changed)
        self.preview_area = QScrollArea()
        self.preview_area.setObjectName("desk")
        self.preview_area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.preview_area.setWidget(self.page_view)
        inner.addWidget(self.preview_area, 1)

        aside = self.bar_side = QFrame()
        aside.setObjectName("aside")
        side = QVBoxLayout(aside)
        side.setContentsMargins(22, 22, 22, 20)
        side.setSpacing(12)
        side.addWidget(label("Geschwärzt auf dieser Seite", "subtitle"))
        self.bar_list = QListWidget()
        self.bar_list.itemSelectionChanged.connect(self._bar_picked)
        side.addWidget(self.bar_list, 1)
        self.preview_hint = label("", "warntext")
        side.addWidget(self.preview_hint)
        inner.addWidget(aside)
        outer.addLayout(inner, 1)
        self._set_tool(True)
        return page

    def _set_tool(self, drawing: bool) -> None:
        self.draw_tool.setChecked(drawing)
        self.pick_tool.setChecked(not drawing)
        self.page_view.set_drawing(drawing)

    def _zoom(self, factor: float) -> None:
        self.page_view.set_scale(self.page_view.scale * factor)

    def show_preview(self) -> None:
        project, skip = self.resolver.project, self._unchecked()
        self.preview_pages, self.preview_at = self._pdf_pages(), 0
        self.preview_at, self.return_to = min(self.return_to, len(self.preview_pages) - 1), 0
        self.preview_bars = {id(f): engine.preview_bars(self.scan, project, f, skip)
                             for f in self.files if f.is_pdf}
        self.names_by_label = {project.pseudonym(p.id, kind): p.display
                               for p in project.persons.values() for kind in (FIRST, LAST, FULL)}
        book = self.scan.book
        if book.mode == address.CODE:
            for entry in book.entries.values():
                self.names_by_label |= {book.render(entry, "Straße"): entry.street, book.render(entry, "Ort"): entry.place}
        more = self.scan.details
        self.names_by_label |= {more.render(n): "Geburtsjahr" if more.mode(d.kind) == details.YEAR else d.value
                                for n, d in more.entries.items()}
        self.names_by_label |= {c.code: c.name for c in project.companies}
        self.names_by_label[address.BAR] = "Weitere Angaben"
        self.save_button.setText(self._save_text())
        self._go("preview")
        QApplication.processEvents()            # erst jetzt steht die Breite der Arbeitsfläche fest
        file, number = self.preview_pages[self.preview_at]
        width = pdf.page_width(file.data, number)
        self.page_view.scale = max(0.8, min(1.8, (self.preview_area.viewport().width() - 56) / width))
        self._turn(0)

    def _turn(self, step: int) -> None:
        self.preview_at += step
        file, number = self.preview_pages[self.preview_at]
        self.preview_name.setText(file.path.name)
        self.page_view.show_page(file, number, self.preview_bars[id(file)].get(number, []))
        self.preview_area.verticalScrollBar().setValue(0)
        self.page_back.setEnabled(self.preview_at > 0)
        self.page_next.setEnabled(self.preview_at < len(self.preview_pages) - 1)
        self.preview_info.setText(f"Seite {self.preview_at + 1} von {len(self.preview_pages)}")
        scanned = any(b.ocr for b in file.blocks if b.part == f"Seite {number + 1}")
        self.preview_hint.setText(
            ("Diese Seite ist gescannt. " if scanned else "") + "Unterschriften, Stempel und Handschrift erkennt "
            "die App nicht. Ziehe dort selbst einen Balken.")

    def _preview_changed(self) -> None:
        """Liste rechts: erkannte Namen dieser Seite und eigene Balken."""
        view = self.page_view
        self.undo_tool.setEnabled(view.can_undo())
        self.bar_list.blockSignals(True)
        self.bar_list.clear()
        for text, count in Counter(t for _, t, _ in view.bars if t).items():
            note = "einmal auf dieser Seite" if count == 1 else f"{count}-mal auf dieser Seite"
            code = "geschwärzt" if text == address.BAR else text
            undo = ("Kein Name", lambda text=text: self._no_name(text)) if self._review_rows(text) else None
            add_row(self.bar_list, NameRow(self.names_by_label.get(text, text), code, f"{code}, {note}" if undo else note, undo), text)
        for i in range(len(view.manual)):
            title = "Eigener Balken" if len(view.manual) == 1 else f"Eigener Balken {i + 1}"
            add_row(self.bar_list, NameRow(title, "", action=("Entfernen", lambda i=i: view.remove(i))), i)
            if i == view.selected:
                self.bar_list.setCurrentRow(self.bar_list.count() - 1)
        self.bar_list.blockSignals(False)

    def _review_rows(self, code: str) -> list[QTableWidgetItem]:
        """Häkchen der Prüfseite, die zu diesem Pseudonym gehören und sich abwählen lassen."""
        rows = [self.review.item(r, 0) for r in range(self.review.rowCount()) if self.review.item(r, 3) and self.review.item(r, 3).text() == code]
        return [i for i in rows if i.flags() & Qt.ItemFlag.ItemIsEnabled and i.checkState() == Qt.CheckState.Checked]

    def _no_name(self, code: str) -> None:
        """Fälschlich geschwärzt: überall wieder freigeben und für das Projekt merken."""
        for item in self._review_rows(code):
            item.setCheckState(Qt.CheckState.Unchecked)
        self.return_to = self.preview_at
        self.proceed = self._keep_choices()     # unsicherer Fund: neu zuordnen, danach geht es zur Vorschau zurück
        # Erst nach dem Klick neu aufbauen, der Knopf lebt sonst noch
        QTimer.singleShot(0, self.compare_names if self.proceed else self.show_preview)

    def _bar_picked(self) -> None:
        items = self.bar_list.selectedItems()
        data = items[0].data(Qt.ItemDataRole.UserRole) if items else None
        if isinstance(data, int):
            self.page_view.select(data)
        else:
            self.page_view.select(None, data or "")

    # ---- Speichern -------------------------------------------------------
    def _save_text(self) -> str:
        """Mit Punkten, wenn noch nach dem Ordner gefragt wird."""
        text = "Kopie speichern" if len(self.files) == 1 else "Kopien speichern"
        return text if self.store.project.target_dir else f"{text} …"

    def _cloud_ok(self, folder: Path) -> bool:
        return not engine.is_cloud_path(folder) or ask(
            self, "Cloud-Ordner", "Dieser Ordner gehört vermutlich zu einem Cloud-Dienst wie OneDrive. "
            "Die Dateien würden dann ins Internet hochgeladen.", "Trotzdem hier speichern", "Abbrechen")

    def _choose_folder(self) -> Path | None:
        project = self.store.project
        if self.folder_choice and self.folder_choice.is_dir():
            return self.folder_choice
        # Dateien mit echten Namen gehören nicht ungefragt zu den pseudonymisierten Kopien
        if project.target_dir and not self.restoring:
            try:
                Path(project.target_dir).mkdir(exist_ok=True)
                return Path(project.target_dir)
            except OSError:
                QMessageBox.warning(self, "Zielordner", "Der Zielordner ist nicht erreichbar. Bitte für dieses "
                                                        "Mal einen anderen Ordner wählen.")
        start = str(self.paths[0][0].parent) if self.restoring else \
            project.last_output or str(self.paths[0][0].parent)
        name = QFileDialog.getExistingDirectory(self, "Wohin sollen die Kopien gespeichert werden?", start)
        if not name:
            return None
        return Path(name) if self._cloud_ok(Path(name)) else None

    def export(self) -> None:
        folder = self._choose_folder()
        if not folder:
            if self.auto:                       # Ordner inzwischen weg und keiner gewählt: nichts verlieren
                self._go("review")
            return
        self.folder_choice = folder
        resolver = self.resolver
        resolver.exclude(self._unchecked())
        resolver.project.last_output = str(folder)
        # Erst die Zuordnung sichern, dann Dateien schreiben: sonst wäre sie evtl. verloren.
        previous, self.store.project = self.store.project, resolver.project
        resolver.project.files, resolver.project.excluded = previous.files, previous.excluded
        self.before = self.work if self.base else previous
        try:
            self.store.save()
        except OSError as e:
            self.store.project = previous
            QMessageBox.critical(self, "Fehler", f"Das Projekt konnte nicht gespeichert werden: {e.strerror}")
            return
        self._run("Kopien werden geschrieben …",
                  lambda progress: engine.pseudonymize(self.scan, resolver.project, folder, progress),
                  lambda results: self._finished(results, folder), len(self.files), SAVE)

    def _finished(self, results: list[engine.FileResult], folder: Path | None = None) -> None:
        """Stand jeder Datei im Projekt festhalten, dann Ergebnis zeigen."""
        assistant.stop()                        # Arbeitsspeicher freigeben
        if not self.restoring:
            read = {history.key(f.path): f for f in self.files}
            for result in self.load_errors + results:
                history.record(self.store.project.files, result, read.get(history.key(result.source)))
            self._save_list()
            if any(not r.error for r in results):
                self._drop_draft()
        self.show_result(self.load_errors + results, folder)

    def _export_restore(self) -> None:
        folder = self._choose_folder()
        if folder:
            self._run("Echte Namen werden eingesetzt …",
                      lambda progress: engine.restore(self.files, self.store.project, folder, progress),
                      lambda results: self._finished(results, folder), len(self.files), UNDERSTAND)

    def _build_result(self) -> Page:
        page = Page()
        self.result_title, self.result_info = page.title, page.info
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels(["Datei", "Ergebnis"])
        self.result_tree.setWordWrap(True)
        self.result_tree.setRootIsDecorated(False)
        self.result_tree.setItemsExpandable(False)
        self.result_tree.setIconSize(QSize(16, 16))
        self.result_tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.verdict = QFrame()
        self.verdict_title, self.verdict_text = label("", "subtitle"), label("")
        inside = QVBoxLayout(self.verdict)
        inside.setContentsMargins(16, 12, 16, 12)
        inside.setSpacing(4)
        inside.addWidget(self.verdict_title)
        inside.addWidget(self.verdict_text)
        page.body.addWidget(self.verdict)
        page.body.addWidget(self.result_tree, 1)
        self.folder_button = button("Ordner öffnen", self.open_folder)
        self.change_button = button("Entscheidungen ändern", self.change_decisions)
        self.change_button.setToolTip("Spalten, Namen und Firmen ansehen und die Kopien neu speichern")
        self.missing_button = button("Das fehlt noch …", self.add_missing)
        self.missing_button.setToolTip("Etwas nachtragen, das in den Kopien stehen geblieben ist")
        page.footer(self.change_button, self.missing_button, None, self.folder_button, button("Zur Dateiliste", self.show_files, True))
        return page

    def change_decisions(self) -> None:
        """Noch einmal Seite für Seite, ausgehend vom Stand vor dem Speichern. Die Kopien werden dabei ersetzt."""
        self.auto, self.base = False, self.before
        if any(f.tables for f in self.files):
            self.show_columns()
        else:
            self.compare_names()

    def add_missing(self) -> None:
        """Vom Nutzer nachgetragen: überall ersetzen und die Kopien neu speichern."""
        dialog = MissingDialog(self, self.before.custom, self.scan.all_text())
        if not dialog.exec():
            return
        kind, value = dialog.kind.currentData(), " ".join(dialog.value.text().split())
        self.auto, self.base, self.points = True, self.before, []
        if kind == "anschriften" and self.base.address_mode == address.KEEP:
            self.base.address_mode = address.CODE       # wer eine Adresse nachträgt, will Adressen ersetzt haben
        if field := next((f for f in self.base.custom if f.kind == kind), None):
            field.teach(value)
        else:
            self.scan.teach(kind, value)
            for table in (t for f in self.files if f.blocks is None for t in f.tables):     # steht es in einer Spalte, die niemand durchsucht?
                for col in (c for c in table.columns if c.kind == NONE):
                    if any(locate(table.text(r, col.index) or "", value) for r in range(table.data_start, len(table.rows))):
                        table.set_kind(col, TEXT)
        project, before = self.work, self.scan

        def done(scan: engine.Scan) -> None:
            self.scan = scan
            self.compare_names()
        self._run("Wird nachgetragen …", lambda _: engine.Scan(self.files, project, before), done, step=SEARCH)

    def _decisions(self) -> list[tuple[str, str]]:
        """Was die App selbst entschieden hat, in Stichworten."""
        out = []
        names = dict(self._kinds())
        for file in self.files:
            for table in file.tables:
                where = file.path.name if file.csv_format else f"{file.path.name}, {table.name}"
                changed = [f"{c.header} ({names.get(c.kind, c.kind)})" for c in table.columns if c.kind != NONE]
                stays = [c.header for c in table.columns if c.kind == NONE and c.index not in table.detail_cols
                         and c.index not in table.address_cols.values()]
                out.append((where, "Ersetzt oder durchsucht: " + (", ".join(changed) or "keine Spalte")))
                if stays:
                    out.append(("", "Nicht nach Namen durchsucht: " + ", ".join(stays)))
        more, own = self.scan.details, []
        for field in self.store.project.custom:
            values = [d.value if field.mode == address.BLACK else f"{d.value} = {d.code}" for n, d in more.entries.items()
                      if d.kind == field.kind and n in more.counts and n not in more.skipped]
            own.append((f"Eigene Angabe „{field.name}“", ", ".join(values[:40]) + (f" und {len(values) - 40} weitere" if len(values) > 40 else "")
                        if values else "nichts gefunden"))
        out += own
        if self.scan.documents and own and not assistant.ready():
            out.append(("Eigene Angaben: Hinweis", "Ohne großes Sprachmodell wurden nur beschriftete Werte, passende Spalten und Werte wie in den Beispielen gefunden."))
        elif self.scan.own_unread:
            out.append(("Eigene Angaben: Hinweis", f"Die Zeit reichte nicht für alles: {self.scan.own_unread} Textabschnitte hat das große Sprachmodell nicht gelesen."))
        if self.scan.unread and assistant.ready():
            out.append(("Kontrolllesung: Hinweis", f"Die Zeit reichte nicht für alles: {self.scan.unread} Textabschnitte hat das große Sprachmodell nicht noch einmal gelesen."))
        if self.restored:
            out.append(("Vom letzten Mal übernommen", "1 Antwort" if self.restored == 1 else f"{self.restored} Antworten"))
        doubt = [s.raw for s in self.scan.suggestions if s.accepted]
        names = " | ".join(self.scan.firms_in_text()).casefold()
        rest = self.scan.firms_left()
        left = [s.raw for s in self.scan.suggestions if not s.accepted and s.raw.casefold() not in names and s.raw not in rest]
        short = [f"{raw} = {person.display}" for raw, person in self.resolver.assumed.items()]
        for title, items in (("Im Zweifel ersetzt", doubt), ("Firmen in Texten", self.scan.firms_in_text()), ("Bleibt stehen, vermutlich kein Name", left),
                             ("Bleibt stehen, vermutlich Marke, Behörde oder gewöhnliches Wort", rest), ("Kurzformen zugeordnet", short)):
            if items:
                out.append((title, ", ".join(items[:40]) + (f" und {len(items) - 40} weitere" if len(items) > 40 else "")))
        return out

    def open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def show_result(self, results: list[engine.FileResult], folder: Path | None = None) -> None:
        self.folder = folder
        self.folder_button.setVisible(folder is not None)
        self.result_tree.clear()
        problems = 0
        for res in results:
            count = "1 Stelle ersetzt" if res.replaced == 1 else f"{res.replaced} Stellen ersetzt"
            if res.error:
                text, state = "Nicht verarbeitet", history.FAILED
            elif res.leaks:
                text, state = "Achtung: Es sind noch echte Namen enthalten", history.LEAK
            elif res.hints:
                text, state = f"{count}, bitte Hinweise ansehen", history.CHANGED
            else:
                text, state = count, history.DONE
            problems += state != history.DONE
            item = QTreeWidgetItem([(res.target or res.source).name, text])
            item.setIcon(1, theme.dot(state))
            if state != history.DONE:
                item.setForeground(1, QColor(theme.STATES[state][0]))
            for note in ([res.error] if res.error else []) + res.leaks + res.hints:
                child = QTreeWidgetItem(["", note])
                child.setForeground(1, QColor(theme.MUTED))
                child.setToolTip(1, note)
                item.addChild(child)
            self.result_tree.addTopLevelItem(item)
        shown = self._decisions() if folder and not self.restoring and self.scan else []
        self.change_button.setVisible(bool(shown))
        self.missing_button.setVisible(bool(shown))
        if shown:
            top = QTreeWidgetItem(["So hat die App entschieden", ""])
            for title, text in shown:
                child = QTreeWidgetItem([title, text])
                for c in range(2):
                    child.setForeground(c, QColor(theme.MUTED))
                    child.setToolTip(c, child.text(c))
                top.addChild(child)
            self.result_tree.addTopLevelItem(top)
        self.result_tree.expandAll()
        self.result_tree.setColumnWidth(0, 360)
        good, all_ = sum(1 for r in results if not r.error), len(results)
        what = "zurückübersetzt" if self.restoring else "pseudonymisiert"
        self.result_title.setText(
            f"Nicht geklappt: Keine der {all_} Dateien wurde {what}" if not good and all_ > 1 else f"Nicht geklappt: Die Datei wurde nicht {what}"
            if not good else f"Fertig: {good} von {all_} Dateien {what}" if good < all_ else
            f"Fertig: 1 Datei {what}" if all_ == 1 else f"Fertig: Alle {all_} Dateien {what}")
        saved = f"Gespeichert in {folder}. " if folder else ""
        project = self.store.project
        kept = [details.TITLES[k] for k in details.KINDS if project.detail_modes.get(k, details.KEEP) == details.KEEP]
        kept = (["Adressen"] if project.address_mode == address.KEEP else []) + kept + ["Diagnosen"]
        self.last_results = results
        self.verdict.setVisible(bool(folder) and not self.restoring)
        if folder and not self.restoring:
            self.last_level, reasons = verdict.judge(results, self.scan, assistant.ready())
            self.verdict.setObjectName(f"verdict_{self.last_level}")
            self.verdict.setStyleSheet(theme.verdict_style(self.last_level))
            self.verdict_title.setText(verdict.TITLES[self.last_level])
            self.verdict_text.setText("\n".join([f"• {r}" for r in reasons] + [verdict.ALWAYS]))
        self.result_info.setText(saved + "Mit den jetzigen Optionen bleiben zum Beispiel stehen: "
                                 + ", ".join(kept) + "." if not self.restoring else "Diese Dateien enthalten wieder echte Namen.")
        self._go("result")


def make_app() -> QApplication:
    if sys.platform == "win32":                 # eigene Kennung für die Taskleiste, dieselbe wie in installer.iss
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pseudonymisierer.App")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    theme.apply(app)
    app.setWindowIcon(theme.logo())
    return app


def _model_test() -> int:
    import time

    from .tables import Table
    if not assistant.available():
        print(llm.state(), llm.memory(), flush=True)
        return 8
    rows = [["Betreuung", "Mittel", "Verlauf"], ["Hannelore Strack", "Eliquis", "Rückruf"], ["Egon Wiebe", "Ramipril", "mit Herrn Reuter besprochen"],
            ["Fritz Uhde", "Novalgin", "wartet"]]
    table = Table("Test", rows)
    file, begin = engine.SourceFile(Path("test.xlsx"), Path("test.xlsx"), [table]), time.monotonic()
    table.detect({})
    assist.judge([file], ProjectStore.create("Selbsttest", "selbsttest").project)
    first = time.monotonic() - begin
    groups = assist.groups(["Süwag Vertrieb AG", "Motel One", "Schreinerei Holzwurm"])
    report = f"{[c.kind for c in table.columns]} {groups} erste Tabelle {first:.1f} s, Gruppen {time.monotonic() - begin - first:.1f} s"
    Path("selbsttest-modell.txt").write_text(report, "utf-8")
    assistant.stop()
    return 0 if [c.kind for c in table.columns] == [FULL, NONE, TEXT] and groups.get("Schreinerei Holzwurm") == "Handwerker" else 9


def _unexpected(kind, error, trace) -> None:
    """Fehler in der Oberfläche: merken und melden, statt still weiterzulaufen."""
    sys.__excepthook__(kind, error, trace)
    if issubclass(kind, Exception):
        diagnose.record(error)
        QMessageBox.critical(None, "Unerwarteter Fehler", "Das hat leider nicht geklappt. Deine Originale sind unverändert.\n\n"
                                                          "Mit „Problem melden“ links unten kannst du einen Bericht ohne persönliche Daten speichern.")


def main() -> int:
    app = make_app()
    if not any(a.startswith("--selbsttest") for a in sys.argv):
        sys.excepthook = _unexpected
    window = MainWindow()
    window.show()
    if "--selbsttest-ablauf" in sys.argv:   # vom Build genutzt: ein ganzer Durchlauf, während alle Verbindungen aufgezeichnet werden
        from . import selbsttest
        at = sys.argv.index("--selbsttest-ablauf")
        return selbsttest.run(app, window, Path(sys.argv[at + 1]), float(sys.argv[at + 2]))
    if "--selbsttest-modell" in sys.argv:   # vom Build genutzt: rechnet das große Sprachmodell nach der Installation?
        return _model_test()
    if "--selbsttest" in sys.argv:          # vom Build genutzt: funktioniert die fertige App wirklich?
        from PySide6.QtGui import QFontDatabase

        from .blocks import Block
        from .detect import detect
        from . import medicine
        from .names import PhraseIndex
        app.processEvents()
        hits = detect([Block("", 0, "Gestern rief Sabine Köhler aus Bonn an.")], PhraseIndex())
        if [h.raw for h in hits] != ["Sabine Köhler"]:
            return 3
        if not detect([Block("", 0, "Morbus Basedow und Clexane 40 mg")], PhraseIndex())[0].term \
                or not medicine.is_term("Azathioprin", 0, 11):
            return 6                        # Fachwortliste fehlt
        if "Sabine Köhler" not in pdf.self_test("Gestern rief Sabine Köhler aus Bonn an."):
            return 4
        from . import ner
        found = ner.find(["Miete Februar Emilia Stolte", "Vattenfall Europe Sales"])
        if not found[0] or not found[0][0].is_person or not found[1] or found[1][0].is_person or not companies.directory():
            return 7                            # zweites Sprachmodell oder Firmenverzeichnis fehlt
        if len(HelpDialog(window).topics) < 5 or window.windowIcon().isNull():
            return 9                            # Anleitung oder Logo fehlt
        return 0 if "IBM Plex Sans" in QFontDatabase.families() and not theme.icon("plus").isNull() else 5
    return app.exec()
