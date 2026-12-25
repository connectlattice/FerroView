# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""The start screen. It imports nothing slow, so that it is there while the rest of the program loads"""
import time

from PySide6.QtCore import QElapsedTimer, QEventLoop, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSplashScreen

WIDTH, HEIGHT, LEAST_MS = 560, 300, 1800
GREEN, INK, GRAY = "#1B7F45", "#1E2329", "#5B6470"


def picture(name, version, icon, scale=1.0):
    pic = QPixmap(round(WIDTH * scale), round(HEIGHT * scale))
    pic.setDevicePixelRatio(scale)
    pic.fill(QColor("#FFFFFF"))
    p = QPainter(pic)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.fillRect(QRectF(0, 0, 12, HEIGHT), QColor(GREEN))
    p.drawPixmap(QRectF(48, 66, 120, 120), (logo := QIcon(str(icon)).pixmap(256, 256)), QRectF(logo.rect()))

    def write(text, y, pixels, color, bold=False):
        f = QFont(p.font())
        f.setPixelSize(pixels)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(200, y, WIDTH - 220, pixels * 1.5), Qt.AlignLeft | Qt.AlignVCenter, text)
    write(name, 56, 46, INK, True)
    write(f"Version {version}", 124, 22, GREEN, True)
    write("Analysis of ferroelectric measurements", 164, 15, GRAY)
    p.setPen(QPen(QColor("#D3D8DE"), 1))
    p.drawLine(48, 226, WIDTH - 32, 226)
    f = QFont(p.font())
    f.setPixelSize(16)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(INK))
    p.drawText(QRectF(48, 238, WIDTH - 80, 34), Qt.AlignLeft | Qt.AlignVCenter, "Built by Shahbaz Afzal")
    p.setPen(QPen(QColor("#B9C0C9"), 1))
    p.drawRect(QRectF(0.5, 0.5, WIDTH - 1, HEIGHT - 1))
    p.end()
    return pic


class StartScreen(QSplashScreen):
    """Stays for at least LEAST_MS, so that it can be read. A click closes it earlier"""
    def __init__(self, app, name, version, icon):
        super().__init__(picture(name, version, icon, app.primaryScreen().devicePixelRatio()))
        self.app, self.since, self.clicked = app, QElapsedTimer(), False
        self.since.start()
        self.show()
        for _ in range(3):                         # drawn before the slow part begins
            app.processEvents()
            time.sleep(0.01)

    def mousePressEvent(self, _):
        self.clicked = True

    def open(self, window):
        """Show the window when the start screen has been there long enough"""
        while not self.clicked and self.since.elapsed() < LEAST_MS:
            QTimer.singleShot(40, (loop := QEventLoop()).quit)
            loop.exec()
        window.show()
        self.finish(window)
