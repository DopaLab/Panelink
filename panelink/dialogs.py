from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFormLayout, QHeaderView, QHBoxLayout, QLineEdit, QPlainTextEdit,
    QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .handshake import QUALITY, KINDS, MODES, SIZES, STYLES, PartialResponseError, checked_edit, checked_terms, term_key
from .widgets import button, combo, label, message


def actions(layout, dialog, title, callback):
    row = QHBoxLayout()
    row.addStretch()
    row.addWidget(button("Cancel", dialog.reject, "quiet"))
    row.addWidget(button(title, callback, "primary"))
    layout.addLayout(row)


class BatchDialog(QDialog):
    def __init__(self, parent, count, current):
        super().__init__(parent)
        self.setWindowTitle("Choose handoff pages")
        self.resize(400, 200)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Export an AI handoff", "section"))
        layout.addWidget(label("For better visual context, start with a batch of 6 pages. You can import batches in any order.", "muted", True))
        form = QFormLayout()
        self.first, self.last = QSpinBox(), QSpinBox()
        self.first.setRange(1, count)
        self.last.setRange(1, count)
        self.first.setValue(current)
        self.last.setValue(min(count, current + 5))
        self.first.valueChanged.connect(self.last.setMinimum)
        self.last.setMinimum(current)
        form.addRow("First page", self.first)
        form.addRow("Last page", self.last)
        self.quality = combo(QUALITY.keys())
        self.quality.setCurrentText("Compact")
        self.workflow = combo(("Editable lettering", "Finished bubble sheet"))
        form.addRow("AI image quality", self.quality)
        form.addRow("Workflow", self.workflow)
        layout.addLayout(form)
        layout.addWidget(label("Only the AI references are resized. The original page resolution is used for export.", "muted", True))
        actions(layout, self, "Choose ZIP location", self.accept)


class ResponseDialog(QDialog):
    def __init__(self, parent, check, repair=False):
        super().__init__(parent)
        self.check = check
        self.setWindowTitle("Import targeted repair" if repair else "Import AI response")
        self.resize(670, 490)
        layout = QVBoxLayout(self)
        layout.addWidget(label(self.windowTitle(), "title"))
        layout.addWidget(label("Open or paste the AI’s fix-only JSON." if repair else
                               "Open translation.json or paste the AI’s complete JSON response.", "muted", True))
        tools = QHBoxLayout()
        tools.addWidget(button("Paste from clipboard", self.paste, "primary"))
        tools.addWidget(button("Open JSON…", self.open_file))
        tools.addStretch()
        layout.addLayout(tools)
        self.sheet = QLineEdit()
        self.sheet.setPlaceholderText("Optional finished bubble sheet PNG")
        if not repair:
            sheet_row = QHBoxLayout()
            sheet_row.addWidget(self.sheet,1)
            sheet_row.addWidget(button("Choose sheet…",self.open_sheet))
            layout.addLayout(sheet_row)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText('{"repair_id": "…", "fixes": […]}' if repair else
                                      '{"version": 1, "chapter_id": "…", "handoff_id": "…", "pages": […]}')
        layout.addWidget(self.input, 1)
        clipboard = QGuiApplication.clipboard().text()
        route = '"fixes"' if repair else '"pages"'
        if len(clipboard) <= 8_000_000 and clipboard.lstrip().startswith(("{",chr(96)*3)) and route in clipboard:
            self.input.setPlainText(clipboard)
        self.input.setFocus()
        self.error = QPlainTextEdit()
        self.error.setReadOnly(True)
        self.error.setMaximumHeight(110)
        self.error.setAccessibleName("Import problems")
        self.error.hide()
        layout.addWidget(self.error)
        recovery = QHBoxLayout()
        self.copy_errors = button("Copy problems", lambda: QGuiApplication.clipboard().setText(self.error.toPlainText()))
        self.accept_valid = button("Import valid pages", self.accept)
        for action in (self.copy_errors,self.accept_valid):
            action.hide()
            recovery.addWidget(action)
        layout.addLayout(recovery)
        self.input.textChanged.connect(self.clear_validation)
        self.sheet.textChanged.connect(self.clear_validation)
        actions(layout, self, "Validate response", self.validate)

    def open_sheet(self):
        path, _ = QFileDialog.getOpenFileName(self, "Finished bubble sheet", self.parent().suggest("sheet"), filter="PNG (*.png)")
        if path:
            self.parent().remember("sheet",path)
            self.sheet.setText(path)

    def open_file(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open AI response", self.parent().suggest("response"), filter="JSON files (*.json *.txt)")
        if not name:
            return
        self.parent().remember("response",name)
        path = Path(name)
        try:
            if path.stat().st_size > 8_000_000:
                raise ValueError("Response is too large. Use a smaller handoff.")
            self.input.setPlainText(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            message(self, error)

    def paste(self):
        self.input.setPlainText(QGuiApplication.clipboard().text())

    def clear_validation(self):
        self.error.hide()
        self.copy_errors.hide()
        self.accept_valid.hide()

    def validate(self):
        self.clear_validation()
        problems = []
        try:
            plans, terms = self.check(self.input.toPlainText())
        except PartialResponseError as error:
            plans, terms = error.plans, error.terms
            problems.append(str(error))
        except ValueError as error:
            plans, terms = {}, []
            problems.append(str(error))

        from .art import cut_sheet
        studio = self.parent()
        validated = {}
        for number, edits in plans.items():
            try:
                cut_sheet(self.sheet.text().strip(),{number:edits},studio.library.folder(studio.project))
                validated[number] = edits
            except (ValueError, OSError) as error:
                problems.append(f"Page {number}. {error}")
        self.result = (validated, terms)
        self.problems = problems
        if problems:
            self.error.setPlainText("\n".join(problems))
            self.error.show()
            self.copy_errors.show()
            if validated:
                self.accept_valid.setText(f"Import {len(validated)} valid page(s)")
                self.accept_valid.show()
            return
        if validated:
            self.accept()


class LetterDialog(QDialog):
    def __init__(self, parent, edit, row_count):
        super().__init__(parent)
        self.setWindowTitle("Edit lettering")
        self.row_count = row_count
        self.edit = deepcopy(edit)
        self.resize(605, 540)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Edit lettering", "title"))
        form = QFormLayout()
        self.text = QPlainTextEdit(edit["text"])
        self.text.setFixedHeight(75)
        self.source = QPlainTextEdit(edit["source"])
        self.source.setFixedHeight(55)
        self.note = QPlainTextEdit(edit["note"])
        self.note.setFixedHeight(55)
        self.mode = combo(MODES)
        self.mode.setToolTip("Overlay preserves artwork. Blur softens a tightly selected region.")
        self.style = combo(STYLES)
        self.size = combo(SIZES)
        self.direction = combo(("auto", "ltr", "rtl"))
        self.ink = QLineEdit(edit["ink"])
        self.fill = QLineEdit(edit.get("fill", ""))
        self.fill.setPlaceholderText("Sample the background")
        self.rotation = QSpinBox()
        self.rotation.setRange(-180, 180)
        self.rotation.setSuffix("°")
        self.rotation.setValue(edit["rotation"])
        for key in ("mode", "style", "size", "direction"):
            getattr(self, key).setCurrentText(edit[key])
        for title, widget in (("Translation", self.text), ("Source transcript", self.source),
                              ("Translator note", self.note), ("Cleanup", self.mode), ("Lettering style", self.style),
                              ("Relative size", self.size), ("Text direction", self.direction),
                              ("Ink color", self.ink), ("Fill color", self.fill), ("Rotation", self.rotation)):
            if widget in (self.ink,self.fill):
                row = QHBoxLayout()
                row.addWidget(widget)
                row.addWidget(button("Pick…",lambda checked=False,field=widget:self.pick_color(field)))
                form.addRow(title,row)
            else:
                form.addRow(title, widget)
        self.font = combo(("chapter","Comic Neue","Ames","sans","serif"))
        self.font.setCurrentText(edit.get("font","chapter"))
        self.align = combo(("center","left","right"))
        current_align = edit.get("align", "center")
        speech = not edit.get("annotation") and (
            edit.get("dialogue") or edit["mode"] == "bubble" and edit["style"] in ("dialogue", "whisper")
        )
        if speech and not edit.get("manual_alignment"):
            current_align = "center"
        self.align.setCurrentText(current_align)
        self.align.activated.connect(lambda: self.edit.update(manual_alignment=True))
        self.scale = QSpinBox()
        self.scale.setRange(25,400)
        self.scale.setValue(edit.get("scale",100))
        self.scale.setSuffix("%")
        self.outline = QLineEdit(edit.get("outline","none"))
        style_row = QHBoxLayout()
        for field in (self.font,self.align,self.scale):
            style_row.addWidget(field)
        form.addRow("Font / align / size",style_row)
        self.stroke = QSpinBox()
        self.stroke.setRange(1, 20)
        self.stroke.setSuffix("%")
        self.stroke.setValue(edit.get("stroke", 8))
        outline_row = QHBoxLayout()
        outline_row.addWidget(self.outline)
        outline_row.addWidget(button("Pick…", lambda: self.pick_color(self.outline)))
        outline_row.addWidget(self.stroke)
        form.addRow("Outline / weight", outline_row)
        self.blur = QSpinBox()
        self.blur.setRange(1, 25)
        self.blur.setValue(edit.get("blur", 8))
        blur_label = label("Blur strength")
        form.addRow(blur_label, self.blur)
        self.feather = QSpinBox()
        self.feather.setRange(0,30)
        self.feather.setValue(edit.get("feather",0))
        self.feather.setToolTip("Edge blend in thousandths of the shorter page edge. Zero keeps the mask hard.")
        form.addRow("Feather cleanup edges",self.feather)
        def show_blur(mode):
            blur_label.setVisible(mode == "blur")
            self.blur.setVisible(mode == "blur")
        self.mode.currentTextChanged.connect(show_blur)
        show_blur(edit["mode"])
        from PySide6.QtWidgets import QCheckBox
        effects = QHBoxLayout()
        self.bold = QCheckBox("Bold")
        self.italic = QCheckBox("Italic")
        self.bold.setChecked(edit.get("bold",edit["style"]=="emphasis"))
        self.italic.setChecked(edit.get("italic",edit["style"]=="whisper"))
        self.style.currentTextChanged.connect(lambda value: self.bold.setChecked(value=="emphasis"))
        self.style.currentTextChanged.connect(lambda value: self.italic.setChecked(value=="whisper"))
        self.skew = QSpinBox()
        self.skew.setRange(-40,40)
        self.skew.setValue(edit.get("skew",0))
        self.skew.setSuffix("°")
        self.stretch = QSpinBox()
        self.stretch.setRange(50,200)
        self.stretch.setValue(edit.get("stretch",100))
        self.stretch.setSuffix("%")
        for control in (self.bold,self.italic,self.skew,self.stretch):
            effects.addWidget(control)
        form.addRow("Style / tilt / width",effects)
        metrics = QHBoxLayout()
        self.typography = {}
        for key, title, low, high, default in (("tracking","Letter spacing",-8,40,0),
                                              ("leading","Line height",90,180,104),
                                              ("padding","Box padding",0,30,8)):
            field = QSpinBox()
            field.setRange(low,high)
            field.setValue(edit.get(key,default))
            field.setSuffix("%")
            field.setToolTip(title)
            field.setAccessibleName(title)
            metrics.addWidget(field)
            self.typography[key] = field
        form.addRow("Tracking / line height / padding",metrics)
        self.underline = QCheckBox("Underline")
        self.underline.setChecked(edit.get("underline",False))
        form.addRow(self.underline)
        self.expand = QCheckBox("Follow clipped strokes on flat backgrounds")
        self.expand.setChecked(edit.get("expand",True))
        form.addRow("Solid cleanup",self.expand)
        self.clean_replacement = QCheckBox("Apply cleanup over a returned page")
        self.clean_replacement.setChecked(edit.get("cleanup_on_replacement", False))
        form.addRow(self.clean_replacement)
        if "sprite" in edit:
            self.use_sheet = QCheckBox("Use sheet artwork instead of editable lettering")
            self.use_sheet.setChecked(True)
            form.addRow(self.use_sheet)
        fields = QWidget()
        fields.setLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(fields)
        layout.addWidget(scroll, 1)
        actions(layout, self, "Save edit", self.confirm)

    def pick_color(self,field):
        from PySide6.QtWidgets import QColorDialog
        from PySide6.QtGui import QColor
        initial = QColor(field.text())
        color = QColorDialog.getColor(initial if initial.isValid() else QColor("white"),self,"Lettering color")
        if color.isValid():
            field.setText(color.name().upper())

    def confirm(self):
        for key in ("text", "source", "note"):
            self.edit[key] = getattr(self, key).toPlainText()
        for key in ("mode", "style", "size", "direction"):
            self.edit[key] = getattr(self, key).currentText()
        self.edit.update(ink=self.ink.text().strip(), fill=self.fill.text().strip(), rotation=self.rotation.value())
        try:
            self.edit.update(bold=self.bold.isChecked(),italic=self.italic.isChecked(),skew=self.skew.value(),
                             stretch=self.stretch.value(),expand=self.expand.isChecked(),font=self.font.currentText(),align=self.align.currentText(),
                             scale=self.scale.value(),outline=self.outline.text().strip() or "none")
            self.edit.update(stroke=self.stroke.value(), blur=self.blur.value(),
                             feather=self.feather.value(),
                             cleanup_on_replacement=self.clean_replacement.isChecked(),
                             underline=self.underline.isChecked(),
                             **{key:field.value() for key,field in self.typography.items()})
            if self.edit["mode"] == "overlay":
                for field in ("erase","polygon","seed"):
                    self.edit.pop(field,None)
            else:
                self.edit.pop("annotation", None)
                self.edit.pop("translator_note", None)
            self.result = checked_edit(self.edit, self.row_count)
            if "sprite" in self.edit:
                if self.use_sheet.isChecked():
                    self.result["sprite"] = self.edit["sprite"]
                else:
                    self.result.pop("crop",None)
                    self.result.pop("key",None)
        except (ValueError, OSError) as error:
            message(self, error)
            return
        self.accept()


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    widget.verticalHeader().setVisible(False)
    return widget


class GlossaryDialog(QDialog):
    FIELDS = ("kind", "original", "translated", "note")

    def __init__(self, parent, project, terms):
        super().__init__(parent)
        self.resize(870, 500)
        self.setWindowTitle("Series glossary")
        layout = QVBoxLayout(self)
        layout.addWidget(label("Series glossary", "title"))
        layout.addWidget(label(f'{project["series"]}  ·  {project["target"]}', "muted"))
        tabs = QTabWidget()
        approved, self.approved_layout = self.tab()
        review, review_layout = self.tab()
        self.approved = table(("Kind", "Source / topic", "Approved wording", "Note"))
        for term in terms:
            self.add_row(term)
        self.approved_layout.addWidget(self.approved)
        approved_tools = QHBoxLayout()
        approved_tools.addWidget(button("Add entry", lambda: self.add_row({})))
        approved_tools.addWidget(button("Remove selected", self.remove_selected))
        approved_tools.addStretch()
        self.approved_layout.addLayout(approved_tools)
        self.proposals = deepcopy(project["proposals"])
        self.review = table(("Kind", "Source / topic", "Proposed wording", "Current wording", "Note"))
        self.review.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.review.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        review_layout.addWidget(label("Select a proposal to approve or dismiss. Review any wording it would replace.", "muted", True))
        review_layout.addWidget(self.review)
        review_tools = QHBoxLayout()
        review_tools.addWidget(button("Approve selected", self.approve))
        review_tools.addWidget(button("Dismiss selected", self.dismiss))
        review_tools.addStretch()
        review_layout.addLayout(review_tools)
        tabs.addTab(approved, "Approved glossary")
        tabs.addTab(review, f"Proposals ({len(self.proposals)})")
        if self.proposals:
            tabs.setCurrentIndex(1)
        self.tabs = tabs
        self.refresh_review()
        layout.addWidget(tabs, 1)
        actions(layout, self, "Save glossary", self.confirm)

    @staticmethod
    def tab():
        from PySide6.QtWidgets import QWidget

        widget = QWidget()
        return widget, QVBoxLayout(widget)

    def add_row(self, term):
        row = self.approved.rowCount()
        self.approved.insertRow(row)
        kind = combo(KINDS)
        kind.setCurrentText(term.get("kind", "Term"))
        self.approved.setCellWidget(row, 0, kind)
        for column, field in enumerate(self.FIELDS[1:], 1):
            self.approved.setItem(row, column, QTableWidgetItem(term.get(field, "")))

    def remove_selected(self):
        for row in sorted({item.row() for item in self.approved.selectedIndexes()}, reverse=True):
            self.approved.removeRow(row)
        self.refresh_review()

    def approved_values(self):
        return [{"kind": self.approved.cellWidget(row, 0).currentText(),
                 **{field: self.approved.item(row, column).text().strip()
                    for column, field in enumerate(self.FIELDS[1:], 1)}}
                for row in range(self.approved.rowCount())]

    def refresh_review(self):
        approved = {term_key(term): term for term in self.approved_values()}
        self.review.setRowCount(len(self.proposals))
        for index, term in enumerate(self.proposals):
            values = (term["kind"], term["original"], term["translated"],
                      approved.get(term_key(term), {}).get("translated", "—"), term["note"])
            for column, value in enumerate(values):
                self.review.setItem(index, column, QTableWidgetItem(value))
        self.tabs.setTabText(1, f"Proposals ({len(self.proposals)})")

    def approve(self):
        chosen = sorted({item.row() for item in self.review.selectedIndexes()})
        if not chosen:
            return
        proposals = [self.proposals[row] for row in chosen]
        if len({term_key(term) for term in proposals}) != len(proposals):
            message(self, "Choose one proposed wording for each entry.")
            return
        values = self.approved_values()
        for term in proposals:
            for row in reversed(range(len(values))):
                if term_key(values[row]) == term_key(term):
                    self.approved.removeRow(row)
                    values.pop(row)
            self.add_row(term)
        self.dismiss()

    def dismiss(self):
        for row in sorted({item.row() for item in self.review.selectedIndexes()}, reverse=True):
            self.proposals.pop(row)
        self.refresh_review()

    def confirm(self):
        try:
            self.result = checked_terms(self.approved_values()), self.proposals
        except (ValueError, OSError) as error:
            message(self, error)
            return
        self.accept()
