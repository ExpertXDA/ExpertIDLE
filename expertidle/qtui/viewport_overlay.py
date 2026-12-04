"""Input-transparent decoration anchored to viewport, not scrollable content.

QWidget.scroll() also moves child widgets. A viewport-owned accent must remain
at (0, 0), or its correct row rectangle is painted at a second scroll offset.
"""
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QWidget


class ViewportOverlay(QWidget):
    def moveEvent(self, event):
        super().moveEvent(event)
        if self.pos() != QPoint(0, 0):
            # A single corrective move; the nested event is at zero and stops.
            # No timer, native handle, raster copy or input interception.
            self.move(0, 0)
