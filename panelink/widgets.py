from pathlib import Path
import re

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
    QPushButton, QVBoxLayout, QWidget,
)

ASSETS = Path(__file__).parent / "assets"
IMAGES = "Page images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif);;All files (*)"
ORDER = ("Manga · right to left", "Comics · left to right", "Webtoon · top to bottom")


def label(text="", name=None, wrap=False):
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    if name:
        widget.setObjectName(name)
    return widget


def button(text, action=None, kind=None):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        widget.setObjectName(kind)
    if action:
        widget.clicked.connect(action)
    return widget


def combo(items):
    widget = QComboBox()
    widget.addItems(items)
    return widget


def card(name="card", margins=(17, 16, 17, 16)):
    widget = QWidget()
    widget.setObjectName(name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(9)
    return widget, layout


def message(parent, text):
    dialog = QMessageBox(QMessageBox.Icon.Warning, "Panelink", str(text), parent=parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.exec()


def natural(source):
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"([0-9]+)", source.name)]


class ChapterDialog(QDialog):
    def __init__(self, parent, projects, files=()):
        super().__init__(parent)
        self.setWindowTitle("New chapter")
        self.resize(610, 550)
        self.sources = []
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23, 22, 23, 22)
        layout.addWidget(label("Create a chapter", "title"))
        layout.addWidget(label("Open a raw PDF or arrange a set of images in reading order.", "muted", True))
        form = QFormLayout()
        self.series = combo(sorted({project["series"] for project in projects}, key=str.casefold))
        self.series.setEditable(True)
        self.series.setCurrentIndex(-1)
        self.series.lineEdit().setPlaceholderText("Series name")
        self.series.lineEdit().setMaxLength(120)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Chapter name")
        self.title.setMaxLength(120)
        self.source = combo(("Detect from pages", "Japanese", "Korean", "Simplified Chinese", "Traditional Chinese"))
        self.target = combo(("English", "Arabic", "French", "Spanish", "Portuguese", "Japanese", "Korean", "Chinese"))
        for field in (self.source, self.target):
            field.setEditable(True)
            field.lineEdit().setMaxLength(80)
        self.order = combo(ORDER)
        self.brief = QLineEdit()
        self.brief.setMaxLength(500)
        self.brief.setPlaceholderText("Optional. Honorifics, SFX, register, or audience")
        for name, field in (("Series", self.series), ("Chapter", self.title), ("Source language", self.source),
                            ("Translate to", self.target), ("Reading order", self.order), ("Lettering brief", self.brief)):
            form.addRow(name, field)
        layout.addLayout(form)
        self.files = QListWidget()
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        layout.addWidget(self.files, 1)
        tools = QHBoxLayout()
        tools.addWidget(button("Open PDF…", self.choose_pdf))
        tools.addWidget(button("Add images…", self.choose_images))
        tools.addWidget(button("Sort by name", self.sort))
        tools.addWidget(button("Remove", self.remove))
        layout.addLayout(tools)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject, "quiet"))
        actions.addWidget(button("Create chapter", self.confirm, "primary"))
        layout.addLayout(actions)
        self.add_files(files)

    def choose_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open raw chapter", self.parent().suggest("source"), filter="PDF files (*.pdf)")
        if path:
            self.parent().remember("source",path)
            self.add_files([path])

    def choose_images(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add page images", self.parent().suggest("images"), filter=IMAGES)
        if paths:
            self.parent().remember("images",paths[0])
            self.add_files(paths)

    def paths(self):
        return [Path(self.files.item(i).text()) for i in range(self.files.count())]

    def add_files(self, paths):
        paths = [Path(path) for path in paths if Path(path).is_file()]
        if not paths:
            return
        if any(path.suffix.lower() == ".pdf" for path in paths):
            if len(paths) != 1:
                message(self, "Choose one PDF, or a set of images.")
                return
            self.files.clear()
        elif self.files.count() == 1 and self.paths()[0].suffix.lower() == ".pdf":
            self.files.clear()
        existing = set(self.paths())
        for path in paths:
            if path not in existing:
                self.files.addItem(str(path))
                existing.add(path)
        if not self.title.text() and len(paths) == 1:
            self.title.setText(paths[0].stem)

    def sort(self):
        paths = sorted(self.paths(), key=natural)
        self.files.clear()
        self.files.addItems(map(str, paths))

    def remove(self):
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add_files(url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile())
        event.acceptProposedAction()

    def confirm(self):
        self.sources = self.paths()
        self.details = {
            "series": self.series.currentText().strip(),
            "title": self.title.text().strip(),
            "source": self.source.currentText().strip(),
            "target": self.target.currentText().strip(),
            "order": self.order.currentText(),
            "brief": self.brief.text().strip(),
            "font": "Comic Neue",
        }
        if not all(self.details[key] for key in ("series", "title", "source", "target")) or not self.sources:
            message(self, "Enter a series and chapter name, choose languages, and add the source pages.")
            return
        self.accept()


class PageCanvas(QWidget):
    drawn = Signal(list)
    picked = Signal(list)
    region_selected = Signal(int)
    brushed = Signal(list)
    region_opened = Signal()
    region_moved = Signal(int, int, int)
    region_resized = Signal(int, list)

    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        self.pixmap = QPixmap()
        self.rectangles = []
        self.hit_regions = []
        self.selected = -1
        self.tool = ""
        self.anchor = None
        self.current = None
        self.brush_points = []
        self.brush_width = 18
        self.drag_index = -1
        self.drag_start = self.drag_position = None
        self.resize_boxes = True
        self.resize_anchor = None
        self.resize_fixed = None
        self.show_grid = False
        self.row_count = 1
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def screen_rect(self, region):
        x,y,w,h = region
        return QRect(x*self.width()//1000,y*self.height()//1000,
                     max(1,w*self.width()//1000),max(1,h*self.height()//1000))

    def set_page(self, pixmap, display_width):
        self.pixmap = pixmap
        if pixmap.isNull():
            self.setFixedSize(200, 150)
        else:
            self.setFixedSize(display_width, max(1, round(display_width * pixmap.height() / pixmap.width())))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.pixmap.isNull():
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(self.rect(), self.pixmap)
        if self.show_grid:
            self.draw_grid(painter)
        for index, rectangle in enumerate(self.rectangles):
            if rectangle is None:
                continue
            target = self.screen_rect(rectangle)
            if index == self.drag_index and self.drag_position is not None:
                if self.resize_anchor is not None:
                    target = QRect(self.resize_anchor, self.drag_position).normalized()
                else:
                    target.translate(self.drag_position-self.drag_start)
            painter.setPen(QPen(QColor("#7037a4" if index == self.selected else "#a482be"), 2))
            painter.drawRect(target.adjusted(0, 0, -1, -1))
            if index == self.selected:
                painter.fillRect(target.x(), target.y(), 23, 19, QColor("#7037a4"))
                painter.setPen(QColor("white"))
                painter.drawText(target.x() + 3, target.y() + 14, str(index + 1))
                if self.resize_boxes and not self.tool:
                    for corner in (target.topLeft(),target.topRight(),target.bottomLeft(),target.bottomRight()):
                        painter.fillRect(corner.x()-3,corner.y()-3,7,7,QColor("#7037a4"))
        if self.brush_points:
            path = QPainterPath()
            path.moveTo(self.brush_points[0])
            for point in self.brush_points[1:]:
                path.lineTo(point)
            diameter = max(2, round(min(self.width(),self.height())*self.brush_width/1000))
            pen = QPen(QColor(124,62,179,105),diameter)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if len(self.brush_points) == 1:
                painter.drawPoint(self.brush_points[0])
            else:
                painter.drawPath(path)
        elif self.anchor is not None and self.current is not None:
            painter.setPen(QPen(QColor("#7636a7"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(QRect(self.anchor, self.current).normalized())

    def draw_grid(self, painter):
        from .handshake import COLUMNS

        color = QColor("#8244af")
        for index in range(COLUMNS):
            x = round(index * self.width() / COLUMNS)
            painter.setPen(QPen(QColor(130, 68, 175, 110), 1))
            painter.drawLine(x, 0, x, self.height())
            painter.setPen(color)
            painter.drawText(x + 2, 13, chr(65 + index))
        for index in range(self.row_count):
            y = round(index * self.height() / self.row_count)
            painter.setPen(QPen(QColor(130, 68, 175, 110), 1))
            painter.drawLine(0, y, self.width(), y)
            painter.setPen(color)
            painter.drawText(2, y + 13, str(index + 1))

    def normalized(self, point):
        return [min(1000, max(0, round(point.x() * 1000 / self.width()))),
                min(1000, max(0, round(point.y() * 1000 / self.height())))]

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        if self.tool:
            self.anchor = event.position().toPoint()
            self.current = QPoint(self.anchor)
            if self.tool == "brush":
                self.brush_points = [self.anchor]
            self.update()
        else:
            pressed = event.position().toPoint()
            selection = self.selected
            if self.resize_boxes and 0 <= selection < len(self.hit_regions) and self.hit_regions[selection]:
                rect = self.screen_rect(self.hit_regions[selection])
                x,y,w,h = self.hit_regions[selection]
                for handle, opposite, fixed in ((rect.topLeft(),rect.bottomRight(),[x+w,y+h]),
                                                (rect.topRight(),rect.bottomLeft(),[x,y+h]),
                                                (rect.bottomLeft(),rect.topRight(),[x+w,y]),
                                                (rect.bottomRight(),rect.topLeft(),[x,y])):
                    if (pressed-handle).manhattanLength() <= 11:
                        self.drag_index,self.drag_start,self.resize_anchor = selection,pressed,opposite
                        self.resize_fixed = fixed
                        return
            x, y = self.normalized(pressed)
            hits = [(rect[2]*rect[3],index) for index,rect in enumerate(self.hit_regions)
                    if rect and rect[0] <= x <= rect[0]+rect[2] and rect[1] <= y <= rect[1]+rect[3]]
            if hits:
                self.drag_index = min(hits)[1]
                self.drag_start = event.position().toPoint()
                self.region_selected.emit(self.drag_index)

    def mouseDoubleClickEvent(self,event):
        if not self.tool and event.button() == Qt.MouseButton.LeftButton:
            x, y = self.normalized(event.position().toPoint())
            if any(rect and rect[0] <= x <= rect[0]+rect[2] and rect[1] <= y <= rect[1]+rect[3]
                   for rect in self.hit_regions):
                self.mousePressEvent(event)
                self.drag_index = -1
                self.drag_start = self.drag_position = None
                self.resize_anchor = None
                self.resize_fixed = None
                self.region_opened.emit()

    def mouseMoveEvent(self, event):
        if self.drag_index >= 0 and event.buttons() & Qt.MouseButton.LeftButton:
            self.drag_position = event.position().toPoint()
            self.update()
            return
        if self.anchor is not None and self.tool != "seed":
            self.current = event.position().toPoint()
            if self.tool == "brush" and len(self.brush_points) < 1499:
                if (self.current-self.brush_points[-1]).manhattanLength() >= 2:
                    self.brush_points.append(self.current)
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag_index >= 0:
            index, start = self.drag_index, self.drag_start
            fixed = self.resize_fixed
            self.drag_index = -1
            self.drag_start = self.drag_position = None
            self.resize_anchor = None
            self.resize_fixed = None
            delta = event.position().toPoint()-start
            if delta.manhattanLength() >= 5:
                if fixed is not None:
                    left,top = fixed
                    right,bottom = self.normalized(event.position().toPoint())
                    if abs(right-left)>=6 and abs(bottom-top)>=6:
                        self.region_resized.emit(index,[min(left,right),min(top,bottom),abs(right-left),abs(bottom-top)])
                else:
                    self.region_moved.emit(index,round(1000*delta.x()/self.width()),round(1000*delta.y()/self.height()))
            self.update()
            return
        if self.anchor is None:
            return
        target = event.position().toPoint()
        if self.tool == "brush":
            points = [self.normalized(point) for point in self.brush_points]
            points.append(self.normalized(target))
            self.brush_points = []
            self.brushed.emit(points)
        elif self.tool == "seed":
            self.picked.emit(self.normalized(target))
        else:
            x0, y0 = self.normalized(self.anchor)
            x1, y1 = self.normalized(target)
            if abs(x1 - x0) >= 3 and abs(y1 - y0) >= 3:
                self.drawn.emit([min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)])
        self.anchor = self.current = None
        self.update()

    def keyPressEvent(self,event):
        arrows = {Qt.Key.Key_Left:(-1,0),Qt.Key.Key_Right:(1,0),
                  Qt.Key.Key_Up:(0,-1),Qt.Key.Key_Down:(0,1)}
        if not self.tool and self.selected >= 0 and event.key() in arrows:
            dx,dy = arrows[event.key()]
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 2
            self.region_moved.emit(self.selected,dx*step,dy*step)
            event.accept()
            return
        super().keyPressEvent(event)
