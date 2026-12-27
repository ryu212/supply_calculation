"""Đọc log INA219 từ ESP32 qua UART và ghi ra file CSV.

Chạy:  python serial_logger.py
"""
import csv
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import serial
from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)
from serial.tools import list_ports

BAUD_RATES = ["9600", "57600", "115200", "230400", "460800", "921600"]
DEFAULT_BAUD = "115200"
CSV_HEADER = ["timestamp", "elapsed_s", "current_a", "power_w", "offset_a", "message"]
MAX_LOG_LINES = 5000

# Khớp với printf trong main/task/app_tasks.c
# Offset không bắt buộc, để vẫn đọc được firmware cũ chưa in giá trị này
MEASUREMENT = re.compile(
    r"Current\s*=\s*(-?\d+(?:\.\d+)?)\s*A\s+Power\s*=\s*(-?\d+(?:\.\d+)?)\s*W"
    r"(?:\s+Offset\s*=\s*(-?\d+(?:\.\d+)?)\s*A)?"
)
ANSI_COLOR = re.compile(r"\x1b\[[0-9;]*m")


def parse_measurement(line):
    """Trả về (dòng, công suất, offset) dạng chuỗi, hoặc None nếu là dòng log khác.

    Offset là "" nếu firmware không in giá trị này.
    """
    match = MEASUREMENT.search(line)
    return match.groups(default="") if match else None


class SerialReader(QThread):
    opened = pyqtSignal()
    line_received = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, port, baud, parent=None):
        super().__init__(parent)
        self.port = port
        self.baud = baud

    def run(self):
        try:
            link = serial.serial_for_url(self.port, do_not_open=True)
            link.baudrate = self.baud
            link.timeout = 0.2
            # Không kéo DTR/RTS, tránh giữ ESP32 ở trạng thái reset/bootloader
            link.dtr = False
            link.rts = False
            link.open()
        except (serial.SerialException, OSError, ValueError) as err:
            self.failed.emit(self._explain(err))
            return

        try:
            self.opened.emit()
            pending = b""
            while not self.isInterruptionRequested():
                pending += link.read(link.in_waiting or 1)
                *lines, pending = pending.split(b"\n")
                for raw in lines:
                    text = raw.decode("utf-8", errors="replace")
                    text = ANSI_COLOR.sub("", text).strip()
                    if text:
                        self.line_received.emit(text)
        except (serial.SerialException, OSError) as err:
            self.failed.emit(f"Mất kết nối với {self.port}.\n\n{err}")
        finally:
            link.close()

    def _explain(self, err):
        if "PermissionError" in str(err) or "Access is denied" in str(err):
            return (
                f"{self.port} đang được chương trình khác sử dụng.\n\n"
                "Hãy đóng idf.py monitor (Ctrl + ]) hoặc Serial Monitor "
                "trong VS Code rồi kết nối lại."
            )
        return f"Không mở được {self.port}.\n\n{err}"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.reader = None
        self.csv_file = None
        self.csv_writer = None
        self.log_start = 0.0
        self.row_count = 0

        self.setWindowTitle("INA219 Serial Logger")
        self.resize(820, 560)

        self.port_box = QComboBox()
        self.port_box.setMinimumWidth(320)
        self.refresh_button = QPushButton("Làm mới")
        self.baud_box = QComboBox()
        self.baud_box.addItems(BAUD_RATES)
        self.baud_box.setCurrentText(DEFAULT_BAUD)
        self.connect_button = QPushButton("Kết nối")

        self.value_label = QLabel()
        font = QFont()
        font.setPointSize(20)
        font.setBold(True)
        self.value_label.setFont(font)
        self.value_label.setAlignment(Qt.AlignCenter)
        self.offset_label = QLabel()
        self.offset_label.setAlignment(Qt.AlignCenter)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(MAX_LOG_LINES)
        self.log_view.setFont(QFont("Consolas", 10))

        self.record_button = QPushButton("Bắt đầu ghi CSV")
        self.clear_button = QPushButton("Xóa màn hình")
        self.record_label = QLabel("Chưa ghi")
        self.record_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        top = QHBoxLayout()
        top.addWidget(QLabel("Cổng:"))
        top.addWidget(self.port_box, 1)
        top.addWidget(self.refresh_button)
        top.addWidget(QLabel("Baud:"))
        top.addWidget(self.baud_box)
        top.addWidget(self.connect_button)

        bottom = QHBoxLayout()
        bottom.addWidget(self.record_button)
        bottom.addWidget(self.clear_button)
        bottom.addWidget(self.record_label, 1)

        layout = QVBoxLayout()
        layout.addLayout(top)
        layout.addWidget(self.value_label)
        layout.addWidget(self.offset_label)
        layout.addWidget(self.log_view, 1)
        layout.addLayout(bottom)
        root = QWidget()
        root.setLayout(layout)
        self.setCentralWidget(root)

        self.refresh_button.clicked.connect(self.refresh_ports)
        self.connect_button.clicked.connect(self.toggle_connection)
        self.record_button.clicked.connect(self.toggle_recording)
        self.clear_button.clicked.connect(self.log_view.clear)

        self.refresh_ports()
        self.show_disconnected()

    # ---------- Kết nối ----------
    def refresh_ports(self):
        previous = self.port_box.currentData()
        self.port_box.clear()
        # Cổng USB (board ESP32) lên trước, cổng Bluetooth xuống sau
        ports = sorted(list_ports.comports(), key=lambda p: (p.vid is None, p.device))
        for port in ports:
            self.port_box.addItem(f"{port.device} - {port.description}", port.device)
        index = self.port_box.findData(previous)
        if index >= 0:
            self.port_box.setCurrentIndex(index)
        if self.reader is None:
            self.connect_button.setEnabled(bool(ports))

    def toggle_connection(self):
        if self.reader is not None:
            self.disconnect_port()
        else:
            self.connect_port(self.port_box.currentData(), int(self.baud_box.currentText()))

    def connect_port(self, port, baud):
        self.reader = SerialReader(port, baud, self)
        self.reader.opened.connect(self.on_opened)
        self.reader.line_received.connect(self.on_line)
        self.reader.failed.connect(self.on_failed)
        self.set_port_controls(False)
        self.connect_button.setEnabled(False)
        self.connect_button.setText("Đang kết nối...")
        self.reader.start()

    def disconnect_port(self):
        reader, self.reader = self.reader, None
        if reader is not None:
            reader.requestInterruption()
            reader.wait()
            reader.deleteLater()
        self.stop_recording()
        self.show_disconnected()

    def show_disconnected(self):
        self.set_port_controls(True)
        self.connect_button.setText("Kết nối")
        self.connect_button.setEnabled(self.port_box.count() > 0)
        self.record_button.setEnabled(False)
        self.value_label.setText("--- A     --- W")
        self.offset_label.setText("Offset: --- A")
        self.statusBar().showMessage("Chưa kết nối")

    def set_port_controls(self, enabled):
        for widget in (self.port_box, self.refresh_button, self.baud_box):
            widget.setEnabled(enabled)

    def on_opened(self):
        if self.reader is None:
            return
        self.connect_button.setText("Ngắt kết nối")
        self.connect_button.setEnabled(True)
        self.record_button.setEnabled(True)
        self.statusBar().showMessage(f"Đã kết nối {self.reader.port} @ {self.reader.baud}")

    def on_failed(self, message):
        if self.reader is None:
            return
        self.disconnect_port()
        QMessageBox.warning(self, "Lỗi cổng serial", message)

    def on_line(self, line):
        if self.reader is None:
            return
        now = datetime.now()
        self.log_view.appendPlainText(f"[{now:%H:%M:%S}] {line}")
        values = parse_measurement(line)
        if values:
            current, power, offset = values
            self.value_label.setText(f"{current} A     {power} W")
            self.offset_label.setText(f"Offset: {offset or '---'} A")
        if self.csv_writer is not None:
            self.write_row(now, line, values)

    # ---------- Ghi CSV ----------
    def toggle_recording(self):
        if self.csv_writer is not None:
            self.stop_recording()
            return
        default = Path.home() / f"ina219_{datetime.now():%Y%m%d_%H%M%S}.csv"
        path, _ = QFileDialog.getSaveFileName(
            self, "Lưu file CSV", str(default), "CSV (*.csv)"
        )
        # Cổng có thể bị ngắt trong lúc hộp thoại đang mở
        if path and self.reader is not None:
            self.start_recording(path)

    def start_recording(self, path):
        try:
            # utf-8-sig để Excel hiển thị đúng tiếng Việt
            self.csv_file = open(path, "w", newline="", encoding="utf-8-sig")
            self.csv_writer = csv.writer(self.csv_file)
            self.csv_writer.writerow(CSV_HEADER)
            self.csv_file.flush()
        except OSError as err:
            self.stop_recording()
            QMessageBox.warning(self, "Không ghi được CSV", str(err))
            return
        self.log_start = time.monotonic()
        self.row_count = 0
        self.record_button.setText("Dừng ghi")
        self.record_label.setText(f"Đang ghi: {path}")

    def write_row(self, now, line, values):
        current, power, offset = values or ("", "", "")
        try:
            self.csv_writer.writerow([
                now.isoformat(sep=" ", timespec="milliseconds"),
                f"{time.monotonic() - self.log_start:.3f}",
                current,
                power,
                offset,
                "" if values else line,
            ])
            self.csv_file.flush()  # Không mất dữ liệu nếu app bị tắt đột ngột
        except OSError as err:
            self.stop_recording()
            QMessageBox.warning(self, "Lỗi ghi CSV", str(err))
            return
        self.row_count += 1
        self.record_label.setText(f"Đang ghi: {self.csv_file.name} ({self.row_count} dòng)")

    def stop_recording(self):
        csv_file, self.csv_file, self.csv_writer = self.csv_file, None, None
        if csv_file is None:
            return
        try:
            csv_file.close()
        except OSError:
            pass  # Lỗi ghi đã được báo ở write_row
        self.record_button.setText("Bắt đầu ghi CSV")
        self.record_label.setText(f"Đã lưu: {csv_file.name} ({self.row_count} dòng)")

    def closeEvent(self, event):
        self.disconnect_port()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
