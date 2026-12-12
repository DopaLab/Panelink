import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from .archive import ARCHIVES, FORMATS, export_archive
from .editor import apply_history, chapter_errors, glossary_issues, history_frame, move_region, region_box
from .repair import REPAIR_PROMPT, export_repairs, parse_repairs, warning_location
from .page_exchange import export_page, identify_page, import_page, lettering_brief

from PySide6.QtCore import QFile, QSettings, QMimeData, QUrl, QSignalBlocker, QThread, Qt
from PySide6.QtGui import QGuiApplication, QImage, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFormLayout, QInputDialog, QLineEdit, QMenu,
    QDialog, QFileDialog, QFontDialog, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from .dialogs import BatchDialog, GlossaryDialog, LetterDialog, ResponseDialog
from .handshake import PROMPT, EXTRA, SHEET, checked_edit, parse_response, rows, write_bundle
from .render import export_pdf, render_page
from .store import atomic, filename
from .widgets import ASSETS, ChapterDialog, PageCanvas, button, card, combo, label, message


class Job(QThread):
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation()
        except Exception as error:
            self.error = error


class Studio(QMainWindow):
    def __init__(self, library):
        super().__init__()
        self.library = library
        self.settings = QSettings(str(library.root/"preferences.ini"),QSettings.Format.IniFormat)
        self.project = None
        self.projects = []
        self.page = 1
        self.page_cache = {}
        self.job = None
        self.undo_history = []
        self.redo_history = []
        self.setWindowTitle("Panelink")
        self.resize(1380, 900)
        self.setMinimumSize(1040, 640)
        self.setAcceptDrops(True)
        shell = QWidget()
        self.setCentralWidget(shell)
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar())
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.stack.addWidget(self.welcome())
        self.stack.addWidget(self.workspace())
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedSize(120, 7)
        self.statusBar().addPermanentWidget(self.progress)
        self.progress.hide()
        self.statusBar().showMessage("Library stored on this device")
        self.refresh_library(self.settings.value("last_chapter",""))
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chapter)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)
        QShortcut(QKeySequence("Escape"), self, activated=self.cancel_drawing)
        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self.navigate(-1))
        QShortcut(QKeySequence("Alt+Right"), self, activated=lambda: self.navigate(1))

    def sidebar(self):
        pane, layout = card("sidebar", (18, 22, 17, 15))
        pane.setFixedWidth(230)
        brand = QHBoxLayout()
        mark = label()
        mark.setPixmap(self.logo(49))
        brand.addWidget(mark)
        brand.addWidget(label("Panelink", "brand"), 1)
        layout.addLayout(brand)
        layout.addSpacing(15)
        layout.addWidget(button("+  New chapter", self.new_chapter, "primary"))
        layout.addSpacing(13)
        layout.addWidget(label("CHAPTER LIBRARY", "eyebrow"))
        self.chapter_list = QListWidget()
        self.chapter_list.setObjectName("chapters")
        self.chapter_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chapter_list.currentRowChanged.connect(self.open_chapter)
        self.chapter_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.chapter_list.customContextMenuRequested.connect(self.chapter_menu)
        layout.addWidget(self.chapter_list, 1)
        layout.addWidget(button("Handoff guide", lambda: self.guide(None), "quiet"))
        return pane

    @staticmethod
    def logo(size):
        return QPixmap(str(ASSETS / "logo.png")).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation)

    def welcome(self):
        pane, layout = card("welcome", (34, 31, 34, 31))
        layout.setSpacing(19)
        hero, hero_layout = card("hero", (33, 34, 31, 34))
        spread = QHBoxLayout()
        copy_layout = QVBoxLayout()
        copy_layout.setSpacing(10)
        copy_layout.addWidget(label("COMIC TRANSLATION STUDIO", "eyebrow"))
        copy_layout.addWidget(label("Translate your\nnext chapter.", "hero-title"))
        copy_layout.addWidget(label("Open a raw PDF or ordered images. Use your AI for translation and letter the finished pages here.", "muted", True))
        call_to_action = button("Create a chapter", self.new_chapter, "primary")
        copy_layout.addSpacing(8)
        copy_layout.addWidget(call_to_action, 0, Qt.AlignmentFlag.AlignLeft)
        spread.addLayout(copy_layout, 1)
        mark = label()
        mark.setPixmap(self.logo(205))
        spread.addWidget(mark, 0, Qt.AlignmentFlag.AlignCenter)
        hero_layout.addLayout(spread)
        layout.addWidget(hero)
        stages = QHBoxLayout()
        stages.setSpacing(12)
        for title, description in (
            ("Prepare", "Export page images, grid references, and the series glossary in one ZIP."),
            ("Translate", "Upload the handoff to a vision-capable AI and bring its JSON response back."),
            ("Review & export", "Check cleanup, adjust lettering, and save the chapter as a PDF."),
        ):
            tile, details = card()
            details.addWidget(label(title, "section"))
            details.addWidget(label(description, "muted", True))
            details.addStretch()
            tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tile.setMinimumHeight(113)
            stages.addWidget(tile, 1)
        layout.addLayout(stages)
        layout.addStretch()
        return pane

    def workspace(self):
        pane, layout = card("workspace", (0, 0, 0, 0))
        layout.setSpacing(0)
        header, top = card("header", (23, 16, 23, 13))
        headings = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(2)
        self.series = label(name="eyebrow")
        self.title = label(name="title", wrap=True)
        names.addWidget(self.series)
        names.addWidget(self.title)
        headings.addLayout(names, 1)
        progress_card, progress_layout = card("chapter-progress", (12, 7, 12, 9))
        self.completion = label(name="status")
        self.chapter_progress = QProgressBar()
        self.chapter_progress.setObjectName("chapter-meter")
        self.chapter_progress.setTextVisible(False)
        self.chapter_progress.setFixedHeight(6)
        progress_layout.addWidget(self.completion)
        progress_layout.addWidget(self.chapter_progress)
        headings.addWidget(progress_card)
        top.addLayout(headings)
        workflow = QHBoxLayout()
        self.handoff = button("Next AI handoff", self.make_bundle, "primary")
        self.receive = button("Import AI response", self.receive_response)
        self.pdf = button("Export chapter")
        menu = QMenu(self.pdf)
        self.archive_action = menu.addAction("Comic archive…",self.make_archive)
        self.pdf_action = menu.addAction("Translated PDF…",lambda:self.make_pdf(True))
        self.zip_action = menu.addAction("Translated ZIP…", self.make_translated_zip)
        menu.addAction("Source PDF…",lambda:self.make_pdf(False))
        self.pdf.setMenu(menu)
        workflow.addWidget(self.handoff)
        workflow.addWidget(self.receive)
        workflow.addWidget(self.pdf)
        page_tools = button("Page tools")
        page_menu = QMenu(page_tools)
        page_menu.addAction("Copy page for cleanup", lambda: self.copy_page_handoff(False))
        page_menu.addAction("Save page for cleanup…", self.export_cleanup_page)
        page_menu.addSeparator()
        self.copy_lettering = page_menu.addAction("Copy page with lettering brief", lambda: self.copy_page_handoff(True))
        self.save_lettering = page_menu.addAction("Save page and lettering brief…", lambda: self.export_cleanup_page(True))
        self.copy_brief = page_menu.addAction("Copy lettering brief only", self.copy_lettering_brief)
        page_menu.addSeparator()
        self.paste_page = page_menu.addAction("Paste returned page", self.paste_returned_page)
        self.return_page = page_menu.addAction("Open returned image…", self.import_cleanup_page)
        page_menu.addSeparator()
        self.restore_page = page_menu.addAction("Restore original artwork", self.restore_original_page)
        page_menu.addSeparator()
        self.copy_ai_action = page_menu.addAction("Copy imported AI text for this page", self.copy_ai_text)
        page_menu.addAction("Chapter error summary…", self.review_chapter_errors)
        page_menu.addAction("Chapter transcript…", self.open_transcript)
        page_menu.addAction("Series translation preferences…", self.edit_series_preferences)
        page_menu.addAction("Import targeted repair…", self.import_targeted_repair)
        page_tools.setMenu(page_menu)
        workflow.addWidget(page_tools)
        workflow.addStretch()
        workflow.addWidget(button("Glossary", self.review_glossary))
        self.last_handoff = button("Last handoff", lambda: self.guide(None))
        workflow.addWidget(self.last_handoff)
        top.addLayout(workflow)
        layout.addWidget(header)
        body = QSplitter()
        body.setChildrenCollapsible(False)
        page_group, page_layout = card("page-group", (17, 12, 0, 12))
        controls = QHBoxLayout()
        self.previous = button("‹", lambda: self.navigate(-1))
        self.previous.setToolTip("Previous page · Alt+Left")
        self.next = button("›", lambda: self.navigate(1))
        self.next.setToolTip("Next page · Alt+Right")
        self.page_menu = combo(())
        self.page_menu.setMinimumWidth(92)
        self.page_menu.currentIndexChanged.connect(self.select_page)
        self.mode = combo(("Translated", "Original", "Cleaned", "Text on original"))
        self.mode.currentIndexChanged.connect(self.show_page)
        self.zoom = combo(("Fit width", "Fit page", "50%", "75%", "100%", "150%"))
        self.zoom.currentIndexChanged.connect(self.resize_canvas)
        self.grid = button("Grid", self.toggle_guides)
        self.grid.setCheckable(True)
        self.undo_button = button("Undo", self.undo)
        self.undo_button.setToolTip("Undo the last lettering edit (Ctrl+Z)")
        self.undo_button.setEnabled(False)
        self.redo_button = button("Redo", self.redo)
        self.redo_button.setToolTip("Redo the last undone edit (Ctrl+Y)")
        self.redo_button.setEnabled(False)
        for control in (self.previous, self.page_menu, self.next, self.mode):
            controls.addWidget(control)
        controls.addStretch()
        controls.addWidget(self.zoom)
        controls.addWidget(self.grid)
        page_layout.addLayout(controls)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll.setObjectName("canvas")
        self.canvas = PageCanvas()
        self.canvas.drawn.connect(self.draw_box)
        self.canvas.picked.connect(self.pick_seed)
        self.canvas.brushed.connect(self.paint_cleanup)
        self.canvas.region_selected.connect(lambda index: self.edit_list.setCurrentRow(index))
        self.canvas.region_opened.connect(self.edit_details)
        self.canvas.region_moved.connect(self.drag_region)
        self.canvas.region_resized.connect(self.resize_text_region)
        self.scroll.setWidget(self.canvas)
        page_layout.addWidget(self.scroll, 1)
        body.addWidget(page_group)
        review, review_layout = card("review", (5, 12, 17, 12))
        review.setMinimumWidth(305)
        review.setMaximumWidth(490)
        inspector, inspector_layout = card()
        heading = QHBoxLayout()
        heading.addWidget(label("Lettering", "section"), 1)
        heading.addWidget(self.undo_button)
        heading.addWidget(self.redo_button)
        inspector_layout.addLayout(heading)
        layers = QHBoxLayout()
        self.layer = combo(("Text layer","Cleanup layer"))
        self.layer.setToolTip("Choose which layer dragging and Remove affect.")
        self.layer.currentIndexChanged.connect(self.change_editing_layer)
        layers.addWidget(self.layer,1)
        layers.addWidget(button("Font…", self.choose_font, "quiet"))
        inspector_layout.addLayout(layers)
        self.edit_help = label(name="muted", wrap=True)
        inspector_layout.addWidget(self.edit_help)
        self.edit_list = QListWidget()
        self.edit_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit_list.currentRowChanged.connect(self.highlight)
        self.edit_list.itemDoubleClicked.connect(self.edit_details)
        self.edit_list.setMaximumHeight(99)
        self.edit_list.setMinimumHeight(55)
        inspector_layout.addWidget(self.edit_list, 1)
        editor, quick = card("quick-editor", (10, 9, 10, 10))
        self.quick_editor = editor
        quick.addWidget(label("Translation", "eyebrow"))
        self.quick_text = QPlainTextEdit()
        self.quick_text.setPlaceholderText("Select a lettering region")
        self.quick_text.setFixedHeight(76)
        quick.addWidget(self.quick_text)
        formatting = QHBoxLayout()
        self.quick_bold = button("B")
        self.quick_italic = button("I")
        self.quick_outline = button("Outline")
        for control, tip in ((self.quick_bold,"Bold"),(self.quick_italic,"Italic"),(self.quick_outline,"Toggle text outline")):
            control.setCheckable(True)
            control.setToolTip(tip)
            formatting.addWidget(control)
        formatting.addStretch()
        formatting.addWidget(button("Apply", self.apply_quick_edit, "primary"))
        quick.addLayout(formatting)
        inspector_layout.addWidget(editor)
        actions = QHBoxLayout()
        self.add_edit = button("+ Region", lambda: self.start_tool("add"))
        self.adjust = button("Move text", lambda: self.start_tool("box"))
        self.details = button("Edit…", self.edit_details)
        for control in (self.add_edit, self.adjust, self.details):
            actions.addWidget(control)
        inspector_layout.addLayout(actions)
        masks = QHBoxLayout()
        self.erase = button("Cleanup box", lambda: self.start_tool("erase"))
        self.erase.setToolTip("Draw an erase region around the source lettering or balloon")
        self.seed = button("Seed", lambda: self.start_tool("seed"))
        self.seed.setToolTip("Pick a clear point inside the original balloon. Switch to Original if needed.")
        self.remove = button("Remove", self.remove_edit, "quiet")
        for control in (self.erase, self.seed, self.remove):
            masks.addWidget(control)
        inspector_layout.addLayout(masks)
        touchups = QHBoxLayout()
        brush = button("Cleanup brush")
        brush_menu = QMenu(brush)
        for caption, mode in (("Paint sampled color","solid"),("Inpaint strokes","inpaint"),("Blur strokes","blur")):
            brush_menu.addAction(caption, lambda checked=False, mode=mode: self.start_brush(mode))
        brush_menu.addSeparator()
        brush_menu.addAction("Brush width…", self.change_brush_width)
        self.trim_brush_action = brush_menu.addAction("Erase part of selected stroke", lambda: self.start_brush("trim"))
        self.manual_cleanup = brush_menu.addAction("Use manual cleanup for selected text", self.use_manual_cleanup)
        brush.setMenu(brush_menu)
        touchups.addWidget(brush)
        self.add_note = button("Add note", lambda: self.start_tool("note"))
        touchups.addWidget(self.add_note)
        inspector_layout.addLayout(touchups)
        self.place_caption = button("Place small caption", lambda: self.start_tool("caption"))
        inspector_layout.addWidget(self.place_caption)
        self.warning = label(name="warning", wrap=True)
        self.warning.hide()
        inspector_layout.addWidget(self.warning)
        self.cancel_edit = button("Cancel drawing", self.cancel_drawing, "quiet")
        self.cancel_edit.hide()
        inspector_layout.addWidget(self.cancel_edit)
        self.notes = label(name="muted", wrap=True)
        inspector_layout.addWidget(self.notes)
        self.repair = button("Repair placement…", self.repair_region, "accent")
        inspector_layout.addWidget(self.repair)
        self.blank = button("Mark page as no edits", self.mark_blank, "quiet")
        inspector_layout.addWidget(self.blank)
        inspector_scroll = QScrollArea()
        inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inspector_scroll.setWidgetResizable(True)
        inspector_scroll.setWidget(inspector)
        review_layout.addWidget(inspector_scroll, 1)
        body.addWidget(review)
        body.setStretchFactor(0, 4)
        body.setStretchFactor(1, 2)
        body.setSizes([800, 330])
        body.splitterMoved.connect(self.resize_canvas)
        layout.addWidget(body, 1)
        return pane

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "canvas"):
            self.resize_canvas()

    def resize_canvas(self):
        if not hasattr(self, "canvas") or self.canvas.pixmap.isNull():
            return
        choice = self.zoom.currentText()
        if choice in ("Fit width", "Fit page"):
            width = max(100, min(1800, self.scroll.width() - 20))
            if choice == "Fit page":
                width = min(width, max(1, (self.scroll.height() - 8) * self.canvas.pixmap.width()
                                       // self.canvas.pixmap.height()))
        else:
            page = self.project["pages"][self.page - 1]
            width = max(100, min(4500, page["width"] * int(choice[:-1]) // 100))
        height_limit = 120_000
        maximum = max(1, height_limit * self.canvas.pixmap.width() // self.canvas.pixmap.height())
        self.canvas.set_page(self.canvas.pixmap, min(width, maximum))

    def refresh_library(self, selected=None):
        self.projects = self.library.projects()
        with QSignalBlocker(self.chapter_list):
            self.chapter_list.clear()
            for index, project in enumerate(self.projects):
                self.chapter_list.addItem(f'{project["title"]}\n{project["series"]}')
                if project["id"] == selected:
                    self.chapter_list.setCurrentRow(index)
        if selected:
            self.open_chapter(self.chapter_list.currentRow())

    def open_chapter(self, index):
        if index < 0 or self.job:
            return
        self.project = self.projects[index]
        self.settings.setValue("last_chapter",self.project["id"])
        saved_page = self.settings.value("page/"+self.project["id"],1,type=int)
        self.page = max(1,min(len(self.project["pages"]),saved_page))
        history = self.project.get("history",{})
        self.undo_history = history.get("undo",[])
        self.redo_history = history.get("redo",[])
        self.undo_button.setEnabled(bool(self.undo_history))
        self.redo_button.setEnabled(bool(self.redo_history))
        self.page_cache.clear()
        self.stack.setCurrentIndex(1)
        self.title.setText(self.project["title"])
        self.series.setText(f'{self.project["series"]}   /   {self.project["target"]}')
        self.setWindowTitle(f'{self.project["title"]} — Panelink')
        with QSignalBlocker(self.page_menu):
            self.page_menu.clear()
            for page in self.project["pages"]:
                self.page_menu.addItem(f'Page {page["number"]} / {len(self.project["pages"])}')
                self.page_menu.setItemData(page["number"] - 1, page["name"], Qt.ItemDataRole.ToolTipRole)
            self.page_menu.setCurrentIndex(self.page-1)
        self.update_status()
        self.show_page()

    def update_status(self):
        count = len(self.project["plans"])
        total = len(self.project["pages"])
        self.completion.setText(f"{count} / {total} pages prepared")
        self.chapter_progress.setRange(0,total)
        self.chapter_progress.setValue(count)
        self.pdf_action.setEnabled(count == total)
        self.zip_action.setEnabled(count == total)
        self.handoff.setText("Export AI ZIP" if count == total else "Next AI handoff")
        self.last_handoff.setEnabled(bool(self.project.get("last_zip")))
        self.receive.setEnabled(bool(self.project["handoffs"]))

    def chapter_menu(self, position):
        item = self.chapter_list.itemAt(position)
        if item is None or self.job:
            return
        project = self.projects[self.chapter_list.row(item)]
        menu = QMenu(self.chapter_list)
        remove = menu.addAction("Move chapter to Recycle Bin…")
        if menu.exec(self.chapter_list.viewport().mapToGlobal(position)) == remove:
            self.remove_chapter(project)

    def remove_chapter(self, project):
        if QMessageBox.question(self, "Remove chapter",
                                f'Move “{project["title"]}” and its saved edits to the Recycle Bin?',
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        directory = QFile(str(self.library.folder(project)))
        if not directory.moveToTrash():
            message(self, directory.errorString())
            return
        selected = self.project["id"] if self.project else ""
        if selected == project["id"]:
            self.project = None
            selected = ""
            self.page_cache.clear()
            self.undo_history.clear()
            self.redo_history.clear()
            self.settings.remove("last_chapter")
            self.stack.setCurrentIndex(0)
            self.setWindowTitle("Panelink")
        self.refresh_library(selected)

    def register_page_ticket(self, token, lettered):
        old_lettered = set(self.project.get("lettered_tickets", []))
        tickets = {key: number for key, number in self.project.get("page_tickets", {}).items()
                   if number != self.page or ((key in old_lettered) != lettered)}
        kinds = (old_lettered & tickets.keys()) | ({token} if lettered else set())
        saved = self.update_project(page_tickets={**tickets, token:self.page}, lettered_tickets=sorted(kinds))
        if saved:
            self.return_page.setEnabled(True)
            self.paste_page.setEnabled(True)
        return saved

    def copy_page_handoff(self, lettered):
        try:
            brief = lettering_brief(self.project,self.page) if lettered else ""
            token = uuid4().hex[:12]
            with TemporaryDirectory(prefix="panelink-clipboard-") as folder:
                path = Path(folder) / "page.png"
                export_page(self.library.original(self.project,self.page),path,token)
                contents = path.read_bytes()
            photo = QImage.fromData(contents)
            if photo.isNull():
                raise ValueError("Could not read the page for copying.")
        except (OSError, ValueError) as error:
            message(self,error)
            return
        if not self.register_page_ticket(token,lettered):
            return
        mime = QMimeData()
        mime.setImageData(photo)
        mime.setData("image/png",contents)
        if brief:
            mime.setText(brief)
        QGuiApplication.clipboard().setMimeData(mime)
        self.statusBar().showMessage(f"Page {self.page} copied" + (" with its lettering brief" if brief else " for cleanup"))

    def copy_lettering_brief(self):
        try:
            brief = lettering_brief(self.project,self.page)
        except ValueError as error:
            message(self,error)
            return
        QGuiApplication.clipboard().setText(brief)
        self.statusBar().showMessage("Copied the exact saved page translations")

    def export_cleanup_page(self, lettered=False):
        token = uuid4().hex[:12]
        suggested = filename(self.project["title"]) + f" - page {self.page:04d} - panelink-{token}.png"
        path, _ = QFileDialog.getSaveFileName(self,"Save page for AI editing",self.suggest("page_repair",suggested),"PNG (*.png)")
        if not path:
            return
        try:
            brief = lettering_brief(self.project,self.page) if lettered else ""
            export_page(self.library.original(self.project,self.page),path,token)
            if brief:
                with atomic(Path(path).with_suffix(".txt")) as temporary:
                    temporary.write_text(brief,encoding="utf-8")
        except (OSError, ValueError) as error:
            message(self,error)
            return
        if self.register_page_ticket(token,lettered):
            self.remember("page_repair",path)
            self.statusBar().showMessage("Page and lettering brief saved" if brief else "Page saved for cleanup")

    def import_cleanup_page(self):
        path, _ = QFileDialog.getOpenFileName(self,"Open returned image",self.suggest("page_return"),
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.avif)")
        if path and self.apply_returned_page(path):
            self.remember("page_return",path)

    def paste_returned_page(self):
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is None:
            message(self,"Copy an image first.")
            return
        files = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        if len(files) == 1:
            self.apply_returned_page(files[0])
            return
        try:
            with TemporaryDirectory(prefix="panelink-return-") as folder:
                path = Path(folder) / "returned.png"
                if mime.hasFormat("image/png") and not files:
                    path.write_bytes(bytes(mime.data("image/png")))
                elif mime.hasImage() and not files:
                    image = clipboard.image()
                    if image.isNull() or not image.save(str(path),"PNG"):
                        raise ValueError("Could not read the clipboard image.")
                else:
                    raise ValueError("Copy one image or image file, then paste it here.")
                self.apply_returned_page(path)
        except (OSError, ValueError) as error:
            message(self,error)

    def apply_returned_page(self, path):
        tickets = self.project.get("page_tickets",{})
        lettered_tickets = self.project.get("lettered_tickets",[])
        try:
            try:
                token = identify_page(path,tickets)
            except ValueError as error:
                if not str(error).startswith("Choose the return file") or not tickets:
                    raise
                candidates = sorted(tickets,key=lambda key:(tickets[key] != self.page,tickets[key],key))
                choices = [f"Page {tickets[key]} · " + ("Finished lettering" if key in lettered_tickets else "Clean artwork")
                           for key in candidates]
                selected, accepted = QInputDialog.getItem(self,"Match returned page","Choose the page and return type",
                                                          choices,0,False)
                if not accepted:
                    return False
                token = candidates[choices.index(selected)]
            number = tickets[token]
            name = import_page(path,self.library.folder(self.project),self.project["pages"][number-1])
        except (OSError, ValueError) as error:
            message(self,error)
            return False
        lettered = token in lettered_tickets
        completed = set(self.project.get("lettered_pages",[])) - {str(number)}
        if lettered:
            completed.add(str(number))
        if self.change_plans(self.project["plans"],clean_pages={**self.project.get("clean_pages",{}),str(number):name},
                             lettered_pages=sorted(completed)):
            self.page_cache.clear()
            self.mode.setCurrentIndex(0)
            self.page_menu.setCurrentIndex(number-1)
            self.show_page()
            self.statusBar().showMessage(f'{"Finished lettering" if lettered else "Cleaned artwork"} applied to page {number}')
            return True
        return False

    def restore_original_page(self):
        clean = self.project.get("clean_pages",{}).copy()
        lettered = [page for page in self.project.get("lettered_pages",[]) if page != str(self.page)]
        if clean.pop(str(self.page),None) and self.change_plans(self.project["plans"],clean_pages=clean,lettered_pages=lettered):
            self.page_cache.clear()
            self.show_page()

    def worker(self, description, operation, finished):
        if self.job:
            return
        self.job = Job(operation, self)
        self.job.finished.connect(lambda: self.finish_job(finished))
        self.centralWidget().setEnabled(False)
        self.progress.show()
        self.statusBar().showMessage(description)
        self.job.start()

    def finish_job(self, callback):
        job, self.job = self.job, None
        self.centralWidget().setEnabled(True)
        self.progress.hide()
        self.statusBar().clearMessage()
        job.deleteLater()
        if job.error:
            message(self, job.error)
        else:
            try:
                callback(job.result)
            except (ValueError, OSError) as error:
                message(self, error)

    def closeEvent(self, event):
        if self.job:
            self.statusBar().showMessage("Wait for the current operation to finish before closing.")
            event.ignore()
        else:
            super().closeEvent(event)

    def new_chapter(self, files=()):
        if self.job:
            return
        dialog = ChapterDialog(self, self.projects, files or ())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.worker("Importing source pages…", lambda: self.library.create(dialog.details, dialog.sources),
                        lambda project: self.refresh_library(project["id"]))

    def dragEnterEvent(self, event):
        if not self.job and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.new_chapter([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
        event.acceptProposedAction()

    def make_bundle(self):
        total = len(self.project["pages"])
        pending = [n for n in range(1,total+1) if str(n) not in self.project["plans"]]
        start = pending[0] if pending else self.page
        dialog = BatchDialog(self,total,start)
        batch_size = self.settings.value("batch_size",6,type=int)
        last = start
        while last<total and last-start+1<batch_size and (not pending or str(last+1) not in self.project["plans"]):
            last+=1
        suggested_last = last
        dialog.last.setValue(last)
        dialog.quality.setCurrentText(self.settings.value("quality","Compact"))
        dialog.workflow.setCurrentIndex(self.settings.value("workflow",0,type=int))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        first, last = dialog.first.value(), dialog.last.value()
        pages = list(range(first, last + 1))
        name, _ = QFileDialog.getSaveFileName(self, "Save AI handoff",
                                              self.suggest("handoff",self.export_name(f"pp {first:04d}-{last:04d}", "zip")),
                                              "AI handoff (*.zip)")
        if not name:
            return
        project = self.project

        self.remember("handoff",name)
        if (first, last) != (start, suggested_last):
            self.settings.setValue("batch_size", last-first+1)
        self.settings.setValue("quality",dialog.quality.currentText())
        self.settings.setValue("workflow",dialog.workflow.currentIndex())
        mapping = {}
        sheet = dialog.workflow.currentIndex() == 1
        quality = dialog.quality.currentText()
        def complete(identity):
            updated = self.update_project(last_zip=str(Path(name).absolute()),last_sheet=sheet,last_batch=pages,handoffs={**project["handoffs"], identity: pages},
                maps={**project.get("maps",{}),identity:mapping},
                sheets=project.get("sheets",[]) + ([identity] if sheet else []))
            if updated:
                self.statusBar().showMessage(f"AI handoff saved · {Path(name).name}")
                self.guide(sheet)

        self.worker("Building AI handoff…", lambda: write_bundle(self.library, project, pages, name, quality, sheet, mapping), complete)

    def receive_response(self):
        dialog = ResponseDialog(self, lambda text: parse_response(text, self.project))
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        problems = getattr(dialog,"problems",None)
        if not accepted:
            if problems:
                self.update_project(last_ai_issues=problems)
            return
        plans, proposals = dialog.result
        if not plans:
            return
        overlap = set(plans).intersection(self.project["plans"])
        if overlap and QMessageBox.question(
            self, "Replace existing lettering?",
            f"Replace saved lettering on {len(overlap)} page(s) with this response? Ctrl+Z restores the previous state.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        existing = self.project["proposals"].copy()
        approved = self.library.glossary(self.project)
        for term in proposals:
            if term not in approved and term not in existing:
                existing.append(term)
        for number, edits in plans.items():
            edits.extend(edit for edit in self.project["plans"].get(number,[])
                         if edit.get("brush") or edit.get("over_finished"))
        snapshots = self.project.get("ai_text",{}).copy()
        for number, edits in plans.items():
            snapshots[number] = "\n\n".join(edit["text"] for edit in edits
                                           if edit["text"] and not edit.get("over_finished") and not edit.get("brush"))
        if self.change_plans({**self.project["plans"], **plans}, existing,
                             ai_text=snapshots,last_ai_issues=problems or []):
            first = min(map(int, plans))
            self.mode.setCurrentIndex(0)
            self.page_menu.setCurrentIndex(first - 1)
            self.statusBar().showMessage(f"Imported {len(plans)} page(s) · {len(existing)} glossary proposal(s)")

    def copy_ai_text(self):
        text = self.project.get("ai_text",{}).get(str(self.page))
        if text is None:
            text = "\n\n".join(edit["text"] for edit in self.edits() if edit["text"])
        if text:
            QGuiApplication.clipboard().setText(text)
            self.statusBar().showMessage(f"Copied page {self.page} text")

    def review_chapter_errors(self):
        project = self.project
        glossary = self.library.glossary(project)
        self.worker("Checking chapter for errors…",lambda:chapter_errors(self.library,project)+glossary_issues(project,glossary),
                    lambda warnings:self.show_chapter_errors(project,warnings))

    def show_chapter_errors(self, project, warnings):
        report = [f'{project["series"]} / {project["title"]}']
        if warnings:
            report.extend(("", "Cleanup and lettering issues", *warnings))
        if problems := project.get("last_ai_issues"):
            report.extend(("", "Most recent AI import issues", *problems))
        if not warnings and not problems:
            report.extend(("","No cleanup, lettering or import errors found."))
        pending = [str(page["number"]) for page in project["pages"] if str(page["number"]) not in project["plans"]]
        if pending:
            report.extend(("", "Pages awaiting translation or review", ", ".join(pending)))
        dialog = QDialog(self)
        dialog.setWindowTitle("Chapter error summary")
        dialog.resize(630,470)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Chapter error summary","title"))
        issue_list = QListWidget()
        issue_list.addItems([*warnings,*project.get("last_ai_issues",[])])
        if issue_list.count():
            issue_list.setMaximumHeight(130)
            layout.addWidget(issue_list)
        def jump(item):
            number,index = warning_location(item.text())
            if number and 1 <= number <= len(project["pages"]):
                dialog.accept()
                self.reveal_edit(number,index)
        issue_list.itemDoubleClicked.connect(jump)
        field = QPlainTextEdit(REPAIR_PROMPT+"\n\n"+"\n".join(report))
        field.setReadOnly(True)
        layout.addWidget(field)
        actions = QHBoxLayout()
        open_issue = button("Go to issue",lambda: jump(issue_list.currentItem()) if issue_list.currentItem() else None)
        open_issue.setEnabled(bool(issue_list.count()))
        actions.addWidget(open_issue)
        actions.addWidget(button("Copy report",lambda: QGuiApplication.clipboard().setText(field.toPlainText()),"primary"))
        archive = button("Export repair ZIP…", lambda: (dialog.accept(),self.make_repair_zip(warnings)))
        archive.setEnabled(any(warning_location(w)[1] is not None for w in warnings))
        actions.addWidget(archive)
        layout.addLayout(actions)
        layout.addWidget(button("Done",dialog.accept,"quiet"))
        dialog.exec()

    def reveal_edit(self,number,index):
        self.page_menu.setCurrentIndex(number-1)
        if index is None or not 0 <= index < len(self.edits()):
            return
        self.edit_list.setCurrentRow(index)
        self.zoom.setCurrentText("100%")
        cleanup = self.layer.currentIndex()==1
        left,top,width,height = region_box(self.edits()[index],cleanup) or self.edits()[index]["box"]
        self.scroll.ensureVisible(round((left+width/2)*self.canvas.width()/1000),
                                  round((top+height/2)*self.canvas.height()/1000),
                                  self.scroll.viewport().width()//2,self.scroll.viewport().height()//2)

    def make_repair_zip(self,warnings):
        path,_ = QFileDialog.getSaveFileName(self,"Save targeted repair ZIP",
                                             self.suggest("repair",self.export_name("Repair","zip")),"ZIP (*.zip)")
        if not path:
            return
        project = self.project
        ticket = uuid4().hex
        def finished(targets):
            tickets = {**project.get("repair_tickets",{}),ticket:targets}
            if self.update_project(repair_tickets=tickets):
                self.remember("repair",path)
                QGuiApplication.clipboard().setText(REPAIR_PROMPT)
                self.statusBar().showMessage("Repair ZIP saved and its fix-only prompt copied")
        self.worker("Packing flagged regions…",lambda:export_repairs(self.library,project,path,ticket,warnings),finished)

    def import_targeted_repair(self):
        dialog = ResponseDialog(self,lambda raw:parse_repairs(raw,self.project),repair=True)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            plans,_ = dialog.result
            if plans and self.change_plans({**self.project["plans"],**plans}):
                self.statusBar().showMessage(f"Applied targeted repairs on {len(plans)} page(s)")

    def edit_series_preferences(self):
        old = self.library.series_preferences(self.project)
        value, accepted = QInputDialog.getMultiLineText(
            self,"Series translation preferences",
            "Name order, honorifics, dialogue register, profanity, sound effects or other consistent choices",old)
        if accepted:
            try:
                if len(value)>4000:
                    raise ValueError("Keep the series preferences under 4,000 characters.")
                self.library.set_series_preferences(self.project,value.strip())
                self.statusBar().showMessage("Preferences saved for future AI handoffs")
            except (OSError,ValueError) as error:
                message(self,error)

    def open_transcript(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Chapter transcript")
        dialog.resize(740,595)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText("Search source and translated text")
        layout.addWidget(search)
        lines = QListWidget()
        layout.addWidget(lines,1)
        detail = QPlainTextEdit()
        detail.setReadOnly(True)
        detail.setMaximumHeight(150)
        layout.addWidget(detail)
        entries = [(int(page),index,edit) for page in sorted(self.project["plans"],key=int)
                   for index,edit in enumerate(self.project["plans"][page]) if edit["text"] or edit["source"]]
        def fill(query):
            lines.clear()
            detail.clear()
            for number,index,edit in entries:
                if query.casefold() not in (edit["text"]+" "+edit["source"]).casefold():
                    continue
                sample = " ".join((edit["text"] or edit["source"]).split())
                item = QListWidgetItem(f"Page {number} · {sample[:120]}")
                item.setData(Qt.ItemDataRole.UserRole,(number,index))
                item.setData(Qt.ItemDataRole.UserRole+1,
                             ("Source\n"+edit["source"]+"\n\n" if edit["source"] else "")+edit["text"])
                lines.addItem(item)
            if lines.count():
                lines.setCurrentRow(0)
        def jump(item):
            if item:
                number,index = item.data(Qt.ItemDataRole.UserRole)
                dialog.accept()
                self.reveal_edit(number,index)
        lines.currentItemChanged.connect(lambda item,_old: detail.setPlainText(item.data(Qt.ItemDataRole.UserRole+1) if item else ""))
        lines.itemDoubleClicked.connect(jump)
        search.textChanged.connect(fill)
        tools = QHBoxLayout()
        tools.addWidget(button("Go to lettering",lambda:jump(lines.currentItem()),"primary"))
        tools.addWidget(button("Replace in translations…",lambda: self.replace_transcript(dialog,search.text())))
        layout.addLayout(tools)
        layout.addWidget(button("Done",dialog.accept,"quiet"))
        fill("")
        search.setFocus()
        dialog.exec()

    def replace_transcript(self,dialog,query):
        find, accepted = QInputDialog.getText(dialog,"Find exact wording","Find",text=query)
        if not accepted or not find:
            return
        replacement, accepted = QInputDialog.getText(dialog,"Replace in translations","Replace with")
        if not accepted:
            return
        count = 0
        plans = {}
        finished = set(self.project.get("lettered_pages",[]))
        for page, edits in self.project["plans"].items():
            plans[page] = []
            for edit in edits:
                editable = "sprite" not in edit and bool(edit.get("over_finished")) == (page in finished)
                hits = edit["text"].count(find) if editable else 0
                count += hits
                new = edit["text"].replace(find,replacement) if hits else edit["text"]
                if len(new) > (220 if edit.get("translator_note") else 4000):
                    message(dialog,"The replacement makes a line too long.")
                    return
                plans[page].append({**edit,"text":new} if hits else edit)
        if not count:
            message(dialog,"No exact matches in editable translations.")
            return
        if QMessageBox.question(dialog,"Replace wording",f"Replace {count} occurrence(s) in this chapter?",
                                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if self.change_plans(plans):
            dialog.accept()
            self.statusBar().showMessage(f"Replaced {count} occurrence(s). Undo restores them.")

    def remember(self, purpose, filename):
        self.settings.setValue("folders/"+purpose,str(Path(filename).absolute().parent))

    def suggest(self, purpose, name=""):
        directory = self.settings.value("folders/"+purpose,"")
        return str(Path(directory)/name) if directory or name else ""

    def export_name(self, description, extension):
        title = self.project["series"]+" - "+self.project["title"]
        return filename(title) + f" - {description} - {uuid4().hex[:10]}.{extension}"

    def make_archive(self):
        complete = len(self.project["plans"]) == len(self.project["pages"])
        dialog = QDialog(self)
        dialog.setWindowTitle("Export comic archive")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        pages = combo(("Translated","Original") if complete else ("Original",))
        kind = combo(ARCHIVES)
        fmt = combo(FORMATS.keys())
        kind.setCurrentText(self.settings.value("archive","CBZ"))
        fmt.setCurrentText(self.settings.value("image","JPEG"))
        form.addRow("Pages",pages)
        form.addRow("Archive",kind)
        form.addRow("Image format",fmt)
        layout.addLayout(form)
        if not complete:
            layout.addWidget(label("Translated export unlocks when every page is prepared.","muted",True))
        layout.addWidget(button("Choose location…",dialog.accept,"primary"))
        layout.addWidget(button("Cancel",dialog.reject))
        if not dialog.exec():
            return
        container, encoding = kind.currentText(),fmt.currentText()
        translated = pages.currentText()=="Translated"
        ext = container.lower()
        suggested = self.export_name(pages.currentText()+" - "+encoding,ext)
        path,_ = QFileDialog.getSaveFileName(self,"Save comic archive",self.suggest("archive",suggested),f"{container} (*.{ext})")
        if path:
            self.remember("archive",path)
            self.settings.setValue("archive",container)
            self.settings.setValue("image",encoding)
            project=self.project
            self.worker("Writing comic archive…",lambda:export_archive(self.library,project,path,container,encoding,translated),
                        lambda _: self.statusBar().showMessage(f"Comic saved · {Path(path).name}"))

    def make_translated_zip(self):
        suggested = self.export_name("Translated", "zip")
        path, _ = QFileDialog.getSaveFileName(self,"Save translated ZIP",self.suggest("archive",suggested),"ZIP (*.zip)")
        if path:
            self.remember("archive",path)
            project = self.project
            self.worker("Writing translated ZIP…",
                        lambda:export_archive(self.library,project,path,"ZIP","JPEG",True),
                        lambda _: self.statusBar().showMessage(f"ZIP saved · {Path(path).name}"))

    def make_pdf(self, translated):
        name, _ = QFileDialog.getSaveFileName(self, "Save chapter PDF",
                                              self.suggest("pdf",filename(self.project["title"]) + (" - translated" if translated else " - source") + ".pdf"),
                                              "PDF files (*.pdf)")
        if name:
            self.remember("pdf",name)
            project = self.project
            self.worker("Rendering chapter PDF…", lambda: export_pdf(self.library, project, name, translated),
                        lambda _: self.statusBar().showMessage(f"PDF saved · {Path(name).name}"))

    def guide(self, sheet=None):
        project = self.project or {}
        if sheet is None:
            sheet = project.get("last_sheet", False)
        dialog = QDialog(self)
        dialog.setWindowTitle("AI handoff guide")
        dialog.resize(500, 300)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(label("Translate with your AI", "title"))
        for title, detail in (
            ("Upload the ZIP", "Attach the handoff ZIP and send its prompt."),
            ("Send the prompt", "Copy the prompt below or use PROMPT.txt inside the ZIP. Ask the AI to return the complete translation.json."),
            ("Bring the JSON back", "Open Import AI response to validate the batch. Check each page and approve any new glossary entries."),
        ):
            layout.addWidget(label(title, "section"))
            layout.addWidget(label(detail, "muted", True))
        if sheet:
            layout.addWidget(label("Request a finished PNG sheet plus JSON. Select both in Import AI response.", "status",True))
        tools = QHBoxLayout()
        done = label(name="muted")
        latest = Path(project.get("last_zip",""))

        def clipboard():
            prompt = PROMPT + EXTRA + (SHEET if sheet else "")
            if latest.is_file():
                try:
                    with ZipFile(latest) as archive, archive.open("PROMPT.txt") as entry:
                        prompt = entry.read(100_000).decode("utf-8")
                except (BadZipFile, OSError, KeyError, UnicodeError) as error:
                    message(dialog, f"Unable to read the saved prompt. {error}")
                    return
            QGuiApplication.clipboard().setText(prompt)
            done.setText("Prompt copied")

        tools.addWidget(button("Copy prompt", clipboard, "primary"))
        if latest.is_file():
            def copy_zip():
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(latest))])
                QGuiApplication.clipboard().setMimeData(mime)
                done.setText("ZIP copied")
            tools.addWidget(button("Copy ZIP file",copy_zip))
            layout.addWidget(label(latest.name,"muted",True))
        tools.addWidget(done, 1)
        tools.addWidget(button("Done", dialog.accept))
        layout.addLayout(tools)
        dialog.exec()

    def review_glossary(self):
        dialog = GlossaryDialog(self, self.project, self.library.glossary(self.project))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            terms, proposals = dialog.result
            try:
                self.library.set_glossary(self.project, terms)
            except OSError as error:
                message(self, error)
                return
            if self.change_plans(self.project["plans"],proposals):
                self.statusBar().showMessage(f"Series glossary saved · {len(terms)} approved entries")

    def choose_font(self):
        from PySide6.QtGui import QFont

        dialog = QFontDialog(QFont(self.project["font"]), self)
        dialog.setOption(QFontDialog.FontDialogOption.DontUseNativeDialog)
        dialog.setWindowTitle("Chapter lettering font")
        if dialog.exec() and self.update_project(font=dialog.selectedFont().family(),font_selected=True):
            self.page_cache.clear()
            self.show_page(self.edit_list.currentRow())

    def update_project(self, **changes):
        updated = {**self.project, **changes}
        try:
            self.library.persist(updated)
        except (ValueError, OSError) as error:
            message(self, error)
            return False
        self.projects[self.chapter_list.currentRow()] = updated
        self.project = updated
        self.update_status()
        return True

    def change_plans(self, plans, proposals=None, selected=-1, **metadata):
        old_terms = self.project["proposals"]
        proposals = old_terms if proposals is None else proposals
        frame = history_frame(self.project["plans"],plans,old_terms,proposals)
        artwork = {key:self.project.get(key,default) for key,default in (("clean_pages",{}),("lettered_pages",[]))
                   if key in metadata and metadata[key] != self.project.get(key,default)}
        if artwork:
            frame["artwork"] = artwork
        recorded = bool(frame["pages"] or "proposals" in frame or artwork)
        undo = [*self.undo_history,frame][-30:] if recorded else self.undo_history
        redo = [] if recorded else self.redo_history
        changes = {**metadata,"plans":plans,"proposals":proposals,"history":{"undo":undo,"redo":redo}}
        if self.update_project(**changes):
            self.undo_history,self.redo_history = undo,redo
            self.redo_button.setEnabled(bool(redo))
            self.undo_button.setEnabled(bool(undo))
            self.page_cache.clear()
            self.show_page(selected)
            return True
        return False

    def undo(self):
        self.step_history(self.undo_history,self.redo_history,"Undid the last edit")

    def redo(self):
        self.step_history(self.redo_history,self.undo_history,"Redid the last edit")

    def step_history(self,source,target,message_text):
        if source and not self.job:
            old_plans,old_terms = self.project["plans"],self.project["proposals"]
            plans,proposals = apply_history(source[-1],old_plans,old_terms)
            reverse = history_frame(old_plans,plans,old_terms,proposals)
            artwork = source[-1].get("artwork",{})
            if artwork:
                reverse["artwork"] = {key:self.project.get(key,{ } if key=="clean_pages" else []) for key in artwork}
            restore,save = source[:-1],[*target,reverse][-30:]
            undo,redo = (restore,save) if source is self.undo_history else (save,restore)
            if self.update_project(plans=plans, proposals=proposals,history={"undo":undo,"redo":redo},**artwork):
                self.undo_history,self.redo_history = undo,redo
                self.undo_button.setEnabled(bool(self.undo_history))
                self.redo_button.setEnabled(bool(self.redo_history))
                self.page_cache.clear()
                self.cancel_tool()
                self.show_page()
                self.statusBar().showMessage(message_text)

    def select_page(self, index):
        if index < 0 or not self.project:
            return
        self.page = index + 1
        self.settings.setValue("page/"+self.project["id"],self.page)
        self.cancel_tool()
        self.scroll.verticalScrollBar().setValue(0)
        self.show_page()

    def navigate(self, offset):
        if self.project and not self.job:
            self.page_menu.setCurrentIndex(max(0, min(self.page_menu.count() - 1, self.page - 1 + offset)))

    def edits(self):
        return self.project["plans"].get(str(self.page), [])

    def show_page(self, selected=-1):
        if self.project is None:
            return
        # The view mode signal carries its own index; preserve the active region.
        if self.sender() is self.mode:
            selected = self.edit_list.currentRow()
        key = (self.page, self.mode.currentIndex())
        source = self.library.original(self.project, self.page)
        cleaned = self.library.cleaned_page(self.project, self.page)
        has_tickets = bool(self.project.get("page_tickets"))
        self.return_page.setEnabled(has_tickets)
        self.paste_page.setEnabled(has_tickets)
        has_text = any(edit["text"].strip() for edit in self.edits())
        self.copy_ai_action.setEnabled(bool(self.project.get("ai_text",{}).get(str(self.page))) or has_text)
        for action in (self.copy_lettering,self.save_lettering,self.copy_brief):
            action.setEnabled(has_text)
        lettered = bool(cleaned and str(self.page) in self.project.get("lettered_pages",[]))
        self.restore_page.setEnabled(cleaned is not None)
        if key[1] in (0,2) and cleaned and not (key[1] == 2 and lettered):
            source = cleaned
        try:
            if key not in self.page_cache:
                if key[1] != 1 and self.edits():
                    image, warnings = render_page(source, self.edits(), self.project["font"],
                                                  cleanup_only=key[1] == 2,
                                                  precleaned=source == cleaned,
                                                  lettered=lettered and key[1] == 0,
                                                  skip_cleanup=key[1] == 3)
                else:
                    reader = QImageReader(str(source))
                    image, warnings = reader.read(), []
                    if image.isNull():
                        raise ValueError(reader.errorString())
                if len(self.page_cache) >= 3:
                    del self.page_cache[next(iter(self.page_cache))]
                self.page_cache[key] = QPixmap.fromImage(image), warnings
            pixmap, warnings = self.page_cache[key]
        except (ValueError, OSError) as error:
            message(self, error)
            return
        self.canvas.pixmap = pixmap
        self.canvas.row_count = self.row_count()
        self.resize_canvas()
        self.warning.setVisible(bool(warnings))
        self.warning.setText((warnings[0] if warnings else "") + (f" (+{len(warnings)-1})" if len(warnings)>1 else ""))
        self.warning.setToolTip("\n".join(warnings))
        self.previous.setEnabled(self.page > 1)
        self.next.setEnabled(self.page < self.page_menu.count())
        self.refresh_edits(selected)

    def row_count(self):
        return rows(self.project["pages"][self.page - 1])

    def refresh_edits(self, selected):
        with QSignalBlocker(self.edit_list):
            self.edit_list.clear()
            for index, edit in enumerate(self.edits(), 1):
                snippet = " ".join(edit["text"].split()) or (
                    {"solid":"Paint brush","inpaint":"Inpaint brush","blur":"Blur brush"}.get(edit["mode"],"Cleanup brush")
                    if edit.get("brush") else "Cleanup only")
                item = QListWidgetItem(f"{index:02d}   {snippet[:36]}{'…' if len(snippet) > 36 else ''}")
                item.setToolTip(snippet)
                self.edit_list.addItem(item)
            self.edit_list.setCurrentRow(selected if 0 <= selected < self.edit_list.count() else
                                         (0 if self.edit_list.count() else -1))
        self.highlight(self.edit_list.currentRow())
        self.blank.setVisible(str(self.page) not in self.project["plans"])
        if self.canvas.tool:
            return
        if str(self.page) not in self.project["plans"]:
            self.edit_help.setText("Awaiting AI response. Add a region to letter this page manually.")
            self.add_edit.setText("+ Region")
            self.add_edit.setToolTip("Draw a new lettering region")
        else:
            count = self.edit_list.count()
            if str(self.page) in self.project.get("lettered_pages",[]):
                self.edit_help.setText("Returned lettering is part of the image. Use the brush and Add region to make corrections on top.")
                return
            self.edit_help.setText((f"{count} lettering region" + ("s" if count != 1 else ""))
                                   if count else "This page is marked as having no edits.")

    def highlight(self, index):
        self.canvas.selected = index
        cleanup = self.layer.currentIndex() == 1
        self.canvas.resize_boxes = not cleanup
        self.canvas.hit_regions = [region_box(edit,cleanup) if self.is_editable(i) else None
                                   for i,edit in enumerate(self.edits())]
        self.canvas.rectangles = self.canvas.hit_regions if self.grid.isChecked() else [
            region if i == index else None for i,region in enumerate(self.canvas.hit_regions)]
        self.canvas.update()
        editable = self.is_editable(index)
        self.manual_cleanup.setEnabled(editable and index >= 0 and bool(self.edits()[index]["text"]))
        self.trim_brush_action.setEnabled(editable and bool(self.edits()[index].get("brush")))
        for control in (self.adjust, self.details, self.erase, self.seed, self.remove, self.repair, self.place_caption):
            control.setEnabled(index >= 0 and editable)
        self.remove.setEnabled(editable and bool(self.canvas.hit_regions[index]))
        self.remove.setToolTip("Remove cleanup for this region" if cleanup else "Remove text for this region")
        if 0 <= index < len(self.edits()):
            edit = self.edits()[index]
            if edit.get("brush"):
                for control in (self.adjust,self.erase,self.seed,self.repair,self.place_caption):
                    control.setEnabled(False)
                self.remove.setEnabled(editable and cleanup)
            self.quick_editor.setEnabled(editable and "sprite" not in edit and "brush" not in edit)
            self.quick_text.setPlainText(edit["text"])
            self.quick_bold.setChecked(edit.get("bold", edit["style"] == "emphasis"))
            self.quick_italic.setChecked(edit.get("italic", edit["style"] == "whisper"))
            self.quick_outline.setChecked(edit.get("outline", "none") != "none")
            note = edit["note"]
            source = edit["source"]
            self.notes.setText(("\n".join(part for part in (source, note) if part))[:420])
        else:
            self.quick_editor.setEnabled(False)
            self.quick_text.clear()
            for button in (self.quick_bold,self.quick_italic,self.quick_outline):
                button.setChecked(False)
            self.notes.clear()

    def apply_quick_edit(self):
        from PySide6.QtGui import QColor

        index = self.edit_list.currentRow()
        if index < 0:
            return
        edits = self.edits().copy()
        edit = edits[index]
        if "sprite" in edit:
            return
        outline = edit.get("outline","none")
        if self.quick_outline.isChecked() and outline == "none":
            outline = "#211A29" if QColor(edit["ink"]).lightness() > 155 else "#FFFFFF"
        if not self.quick_outline.isChecked():
            outline = "none"
        try:
            edits[index] = checked_edit({**edit, "text":self.quick_text.toPlainText(),
                                         "bold":self.quick_bold.isChecked(), "italic":self.quick_italic.isChecked(),
                                         "outline":outline},self.row_count())
        except ValueError as error:
            message(self,error)
            return
        self.set_edits(edits,index)

    def toggle_guides(self):
        self.canvas.show_grid = self.grid.isChecked()
        self.highlight(self.edit_list.currentRow())

    def change_editing_layer(self, *_):
        if self.project is None:
            return
        self.cancel_tool()
        self.highlight(self.edit_list.currentRow())
        self.statusBar().showMessage("Drag a cleanup region to move it" if self.layer.currentIndex() == 1
                                     else "Drag a text region to move it")

    def drag_region(self,index,dx,dy):
        if not self.is_editable(index):
            return
        edits = self.edits().copy()
        moved = move_region(edits[index],self.layer.currentIndex() == 1,dx,dy)
        if moved != edits[index]:
            edits[index] = moved
            self.set_edits(edits,index)

    def resize_text_region(self,index,region):
        if self.layer.currentIndex() != 0 or not self.is_editable(index):
            return
        edits = self.edits().copy()
        edited = {**edits[index],"box":region}
        if edited["mode"] != "overlay":
            edited.setdefault("erase",edits[index]["box"])
        edits[index] = edited
        self.set_edits(edits,index)

    def cancel_drawing(self):
        if self.canvas.tool or self.canvas.drag_index >= 0:
            self.cancel_tool()
            self.refresh_edits(self.edit_list.currentRow())

    def cancel_tool(self):
        if self.canvas.tool:
            self.statusBar().clearMessage()
        self.canvas.tool = ""
        self.canvas.anchor = self.canvas.current = None
        self.canvas.brush_points = []
        self.canvas.drag_index = -1
        self.canvas.drag_start = self.canvas.drag_position = None
        self.canvas.resize_anchor = None
        self.canvas.resize_fixed = None
        self.canvas.unsetCursor()
        self.cancel_edit.hide()
        self.canvas.update()

    def start_tool(self, tool):
        if self.canvas.tool == tool:
            self.cancel_tool()
            self.refresh_edits(self.edit_list.currentRow())
            return
        self.canvas.tool = tool
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        hints = {"add": "Drag to draw a lettering box.",
                 "note": "Draw a small box in empty space for a translator note.",
                 "brush": "Paint over the area to touch up. Each stroke can be undone.",
                 "box": "Drag to relocate the selected line.",
                 "erase": "Drag around the source lettering or entire balloon.",
                 "caption": "Drag a small box beside the source in an open part of the artwork.",
                 "seed": "Click a clear area inside the balloon, away from the ink."}
        self.cancel_edit.show()
        self.edit_help.setText(hints[tool] + " Esc cancels.")
        self.statusBar().showMessage(hints[tool] + " Esc cancels.")
        self.canvas.update()

    def change_brush_width(self):
        width, accepted = QInputDialog.getInt(self,"Brush width","Width in thousandths of the shorter page edge",
                                               self.settings.value("brush_width",18,type=int),2,100)
        if accepted:
            self.settings.setValue("brush_width",width)
            self.canvas.brush_width = width

    def start_brush(self, mode):
        self.layer.setCurrentIndex(1)
        if self.canvas.tool == "brush":
            self.cancel_tool()
        self.brush_mode = mode
        self.canvas.brush_width = self.settings.value("brush_width",18,type=int)
        self.start_tool("brush")

    def use_manual_cleanup(self):
        index = self.edit_list.currentRow()
        if index < 0:
            return
        edits = copy.deepcopy(self.edits())
        edits[index]["mode"] = "overlay"
        for key in ("erase","polygon","seed","fill"):
            edits[index].pop(key,None)
        if self.set_edits(edits,index):
            self.statusBar().showMessage("Automatic cleanup is off for this line. Use the cleanup brush to retouch it.")

    def paint_cleanup(self, points):
        self.cancel_tool()
        width = self.canvas.brush_width
        if self.brush_mode == "trim":
            index = self.edit_list.currentRow()
            if not self.is_editable(index) or not self.edits()[index].get("brush"):
                return
            edits = self.edits().copy()
            old = edits[index]
            try:
                edits[index] = checked_edit({**old,"cuts":[*old.get("cuts",[]),
                                                           {"points":points,"width":width}]},self.row_count())
            except ValueError as error:
                message(self,error)
                return
            if self.set_edits(edits,index):
                self.start_tool("brush")
            return
        xs, ys = zip(*points)
        left, top = max(0,min(xs)-width), max(0,min(ys)-width)
        right, bottom = min(1000,max(xs)+width+1), min(1000,max(ys)+width+1)
        entry = checked_edit({"box":[left,top,right-left,bottom-top],
                              "mode":self.brush_mode,"brush":{"points":points,"width":width},
                              "cleanup_on_replacement":True,
                              "over_finished":str(self.page) in self.project.get("lettered_pages",[])},self.row_count())
        edits = [*self.edits(),entry]
        if self.set_edits(edits,len(edits)-1):
            self.start_tool("brush")

    def draw_box(self, region):
        tool = self.canvas.tool
        self.cancel_tool()
        edits = copy.deepcopy(self.edits())
        index = self.edit_list.currentRow()
        if tool in ("add", "note"):
            draft = {"box":region,"mode":"overlay","cleanup_on_replacement":True,
                     "over_finished":str(self.page) in self.project.get("lettered_pages",[])}
            if tool == "note":
                draft.update(mode="overlay",translator_note=True,text="TN: ")
            entry = checked_edit(draft,self.row_count())
            dialog = LetterDialog(self, entry, self.row_count())
            if dialog.exec() == QDialog.DialogCode.Accepted:
                edits.append(dialog.result)
                self.set_edits(edits, len(edits) - 1)
            else:
                self.refresh_edits(index)
        elif index >= 0:
            if tool == "caption":
                edit = edits[index]
                for field in ("erase","seed","polygon","crop","key","sprite","fill"):
                    edit.pop(field,None)
                edit.update(box=region,mode="overlay",annotation=True,size="small",scale=100,rotation=0,skew=0,
                            ink="#211A29",outline="#F9F7F2",stroke=4)
                self.set_edits(edits,index)
                return
            if tool == "box" and edits[index]["mode"] != "overlay":
                edits[index].setdefault("erase",edits[index]["box"])
            edits[index][tool] = region
            if tool == "erase":
                edits[index].pop("polygon", None)
                edits[index].pop("annotation", None)
                edits[index].pop("translator_note", None)
                edits[index]["cleanup_on_replacement"] = True
                if edits[index]["mode"] == "overlay":
                    edits[index]["mode"] = "solid"
            self.set_edits(edits, index)

    def pick_seed(self, point):
        index = self.edit_list.currentRow()
        self.cancel_tool()
        if index >= 0:
            edits = copy.deepcopy(self.edits())
            edits[index]["seed"] = point
            edits[index]["mode"] = "bubble"
            edits[index].pop("annotation",None)
            edits[index].pop("translator_note",None)
            edits[index]["cleanup_on_replacement"] = True
            self.set_edits(edits, index)

    def edit_details(self, *_):
        index = self.edit_list.currentRow()
        if self.is_editable(index):
            edits = self.edits().copy()
            dialog = LetterDialog(self, edits[index], self.row_count())
            if dialog.exec() == QDialog.DialogCode.Accepted:
                edits[index] = dialog.result
                self.set_edits(edits, index)

    def is_editable(self,index):
        if index < 0 or index >= len(self.edits()):
            return False
        finished = str(self.page) in self.project.get("lettered_pages",[])
        return finished == bool(self.edits()[index].get("over_finished"))

    def remove_edit(self):
        index = self.edit_list.currentRow()
        if not self.is_editable(index):
            return
        edits = copy.deepcopy(self.edits())
        edit = edits[index]
        cleanup = self.layer.currentIndex() == 1
        if region_box(edit, cleanup) is None:
            return
        if cleanup and region_box(edit,False):
            edit["mode"] = "overlay"
            for key in ("erase","polygon","seed","fill","brush"):
                edit.pop(key,None)
        elif not cleanup and region_box(edit,True):
            edit.setdefault("erase",edit["box"])
            edit["text"] = ""
            for key in ("crop","key","sprite"):
                edit.pop(key,None)
        else:
            edits.pop(index)
        self.set_edits(edits, min(index,len(edits)-1))

    def repair_region(self):
        from PIL import Image
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QIcon
        from .art import detect
        from .render import pixel_box
        index = self.edit_list.currentRow()
        if index < 0:
            return
        source = self.library.original(self.project,self.page)
        with Image.open(source) as original:
            targets = detect(original,self.page)
        dialog = QDialog(self)
        dialog.resize(520,510)
        dialog.setWindowTitle("Repair lettering")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Match this line to the original balloon", "section",True))
        edit = self.edits()[index]
        layout.addWidget(label((edit["source"] or edit["text"])[:300],"muted",True))
        choices = QListWidget()
        choices.setIconSize(QSize(300,130))
        pixmap = QPixmap(str(source))
        for key,target in targets.items():
            x,y,r,b = pixel_box(target["erase"],pixmap.width(),pixmap.height())
            preview = pixmap.copy(x,y,r-x,b-y).scaled(300,130,Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation)
            choices.addItem(QListWidgetItem(QIcon(preview),key))
        layout.addWidget(choices,1)
        layout.addWidget(label("If the transcript belongs elsewhere, cancel and redraw the erase and text boxes, or request a fresh handoff.","muted",True))
        apply = button("Use selected balloon",dialog.accept,"primary")
        apply.setEnabled(False)
        choices.currentRowChanged.connect(lambda row: apply.setEnabled(row >= 0))
        layout.addWidget(apply)
        layout.addWidget(button("Cancel",dialog.reject))
        if dialog.exec() == QDialog.DialogCode.Accepted and choices.currentItem():
            edits = copy.deepcopy(self.edits())
            target = targets[choices.currentItem().text()]
            edits[index].update(target)
            edits[index].pop("annotation", None)
            edits[index].pop("translator_note", None)
            edits[index]["cleanup_on_replacement"] = True
            if "sprite" in edits[index]:
                edits[index]["box"] = target["erase"]
            for field in ("polygon","fill"):
                edits[index].pop(field,None)
            self.set_edits(edits,index)

    def mark_blank(self):
        if str(self.page) not in self.project["plans"]:
            self.set_edits([], -1)

    def set_edits(self, edits, selected):
        return self.change_plans({**self.project["plans"], str(self.page): edits}, selected=selected)
