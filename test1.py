#!/usr/bin/env python3
"""
PyQt5 Video Compressor

Features:
- Desktop GUI with PyQt5
- Add files or a folder (skips already "-compressed.mp4" files)
- Parallel compress using QThreadPool + QRunnable
- Per-file progress bars and overall progress
- Preset selection, CRF and threads control
- Choose output directory, option to overwrite or skip existing
- Logging window
- Cancel individual tasks or cancel all

Requirements:
- Python 3.8+
- PyQt5 (`pip install PyQt5`)
- ffmpeg & ffprobe installed and on PATH

Save this file and run: python PyQt5_Video_Compressor.py
"""

import os
import sys
import subprocess
import re
import threading
from functools import partial
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets

# Regex to parse ffmpeg time=HH:MM:SS.msec
TIME_PATTERN = re.compile(r'time=(\d+):(\d+):(\d+)\.(\d+)')

# --- Worker signals ---
class WorkerSignals(QtCore.QObject):
    progress = QtCore.pyqtSignal(int)  # percent
    finished = QtCore.pyqtSignal(bool, str)  # success, output_path_or_error
    log = QtCore.pyqtSignal(str)
    started = QtCore.pyqtSignal()


# --- Worker runnable for QThreadPool ---
class FFmpegWorker(QtCore.QRunnable):
    def __init__(self, input_path: str, output_path: str, preset: str, crf: int, overwrite: bool, stop_event: threading.Event):
        super().__init__()
        self.input_path = input_path
        self.output_path = output_path
        self.preset = preset
        self.crf = crf
        self.overwrite = overwrite
        self.stop_event = stop_event
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    def run(self):
        self.signals.started.emit()
        self.signals.log.emit(f"Boshlanmoqda: {self.input_path}")

        # 1) get duration via ffprobe
        duration = self._get_duration(self.input_path)
        if duration is None or duration <= 0:
            self.signals.log.emit("ffprobe: duration topilmadi yoki 0")
            self.signals.finished.emit(False, "duration_error")
            return

        # 2) prepare ffmpeg command
        if os.path.exists(self.output_path):
            if self.overwrite:
                try:
                    os.remove(self.output_path)
                except Exception as e:
                    self.signals.log.emit(f"Output o'chirish xatosi: {e}")
                    self.signals.finished.emit(False, str(e))
                    return
            else:
                self.signals.log.emit("Output mavjud, o'tkazib yuborilmoqda (overwrite=o'chirilgan).")
                self.signals.finished.emit(True, self.output_path)
                return

        cmd = [
            "ffmpeg",
            "-y" if self.overwrite else "-n",
            "-i", self.input_path,
            "-c:v", "libx264",
            "-crf", str(self.crf),
            "-preset", self.preset,
            "-c:a", "copy",
            "-threads", "0",
            self.output_path,
        ]

        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, universal_newlines=True)
        except FileNotFoundError:
            self.signals.log.emit("ffmpeg topilmadi. PATH ga o'rnating.")
            self.signals.finished.emit(False, "ffmpeg_not_found")
            return
        except Exception as e:
            self.signals.log.emit(f"ffmpeg ishga tushirish xatosi: {e}")
            self.signals.finished.emit(False, str(e))
            return

        last_percent = -1
        try:
            # Read stderr line by line
            for raw in proc.stderr:
                if self.stop_event.is_set():
                    # request termination
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    self.signals.log.emit("Bekor qilindi.")
                    self.signals.finished.emit(False, "cancelled")
                    return

                line = raw.strip()
                # emit limited logs for diagnostics
                if line:
                    # forward only some lines to avoid UI flood
                    if any(k in line.lower() for k in ("frame=", "speed=", "time=")):
                        self.signals.log.emit(line)

                m = TIME_PATTERN.search(line)
                if m:
                    h, mm, s, ms = m.groups()
                    frac = int(ms) / (10 ** len(ms))
                    current_time = int(h) * 3600 + int(mm) * 60 + int(s) + frac
                    pct = int((current_time / duration) * 100) if duration > 0 else 0
                    pct = max(0, min(pct, 99))
                    if pct != last_percent:
                        last_percent = pct
                        self.signals.progress.emit(pct)

            proc.wait()
        except Exception as e:
            self.signals.log.emit(f"Xatolik: {e}")
            try:
                proc.kill()
            except Exception:
                pass
            self.signals.finished.emit(False, str(e))
            return

        # process finished — check returncode and existence
        if proc.returncode == 0 and os.path.exists(self.output_path):
            self.signals.progress.emit(100)
            self.signals.log.emit(f"Tugatildi: {self.output_path}")
            self.signals.finished.emit(True, self.output_path)
        else:
            msg = f"ffmpeg return code: {proc.returncode}"
            self.signals.log.emit(msg)
            self.signals.finished.emit(False, msg)

    def _get_duration(self, path: str):
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", path
        ]
        try:
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
            out = r.stdout.strip()
            if not out:
                return None
            return float(out)
        except Exception:
            return None


# --- GUI: per-file widget ---
class FileRowWidget(QtWidgets.QWidget):
    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.basename = os.path.basename(path)

        self.label = QtWidgets.QLabel(self.basename)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setValue(0)
        self.status = QtWidgets.QLabel("")

        layout = QtWidgets.QHBoxLayout()
        layout.addWidget(self.label, 3)
        layout.addWidget(self.progress_bar, 3)
        layout.addWidget(self.status, 1)
        self.setLayout(layout)

    def set_progress(self, p: int):
        self.progress_bar.setValue(p)
        self.status.setText(f"{p}%")

    def set_finished(self, ok: bool, note: str = ""):
        self.progress_bar.setValue(100 if ok else 0)
        self.status.setText("Ok" if ok else "Xato")


# --- Main Window ---
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Video Compressor — PyQt5")
        self.resize(900, 600)

        self.threadpool = QtCore.QThreadPool.globalInstance()
        self.threadpool.setMaxThreadCount(max(2, os.cpu_count() or 2))

        self.work_items = {}  # input_path -> {widget, future-like fields}
        self.cancel_events = {}  # input_path -> threading.Event

        # Central layout
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        v = QtWidgets.QVBoxLayout(central)

        # Top controls
        controls = QtWidgets.QHBoxLayout()
        self.add_files_btn = QtWidgets.QPushButton("Fayl qo'shish")
        self.add_folder_btn = QtWidgets.QPushButton("Papka qo'shish")
        self.remove_btn = QtWidgets.QPushButton("Tanlanganni o'chirish")
        controls.addWidget(self.add_files_btn)
        controls.addWidget(self.add_folder_btn)
        controls.addWidget(self.remove_btn)

        v.addLayout(controls)

        # Options row
        opts = QtWidgets.QHBoxLayout()
        self.preset_combo = QtWidgets.QComboBox()
        presets = [
            "ultrafast", "superfast", "veryfast", "faster", "fast",
            "medium", "slow", "slower", "veryslow"
        ]
        self.preset_combo.addItems(presets)
        self.preset_combo.setCurrentText("fast")

        self.crf_spin = QtWidgets.QSpinBox()
        self.crf_spin.setRange(18, 30)
        self.crf_spin.setValue(23)
        self.threads_spin = QtWidgets.QSpinBox()
        self.threads_spin.setRange(1, max(1, os.cpu_count() or 2))
        self.threads_spin.setValue(max(1, (os.cpu_count() or 2) - 1))

        self.output_btn = QtWidgets.QPushButton("Output papka tanlash")
        self.output_label = QtWidgets.QLabel("(default = fayl papkasi)")

        self.overwrite_chk = QtWidgets.QCheckBox("Existing fayllarni ustiga yozish")

        opts.addWidget(QtWidgets.QLabel("Preset:"))
        opts.addWidget(self.preset_combo)
        opts.addWidget(QtWidgets.QLabel("CRF:"))
        opts.addWidget(self.crf_spin)
        opts.addWidget(QtWidgets.QLabel("Threads:"))
        opts.addWidget(self.threads_spin)
        opts.addWidget(self.overwrite_chk)
        opts.addWidget(self.output_btn)
        opts.addWidget(self.output_label, 1)

        v.addLayout(opts)

        # File list area
        self.file_list = QtWidgets.QListWidget()
        v.addWidget(self.file_list, 3)

        # Start / Cancel
        actions = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton("Start")
        self.cancel_btn = QtWidgets.QPushButton("Cancel All")
        actions.addWidget(self.start_btn)
        actions.addWidget(self.cancel_btn)
        v.addLayout(actions)

        # Log
        self.log_text = QtWidgets.QTextEdit()
        self.log_text.setReadOnly(True)
        v.addWidget(self.log_text, 2)

        # Connections
        self.add_files_btn.clicked.connect(self.on_add_files)
        self.add_folder_btn.clicked.connect(self.on_add_folder)
        self.remove_btn.clicked.connect(self.on_remove_selected)
        self.output_btn.clicked.connect(self.on_choose_output)
        self.start_btn.clicked.connect(self.on_start)
        self.cancel_btn.clicked.connect(self.on_cancel_all)

        self.file_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)

        # default output folder
        self.output_dir = None

    # ----------------- UI actions -----------------
    def log(self, text: str):
        self.log_text.append(text)

    def on_add_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "MP4 fayllarni tanlang", os.path.expanduser("~"), "Video files (*.mp4)")
        self._add_paths(paths)

    def on_add_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Papka tanlang", os.path.expanduser("~"))
        if folder:
            paths = self._scan_folder(folder)
            self._add_paths(paths)

    def _scan_folder(self, folder: str):
        out = []
        for entry in os.listdir(folder):
            p = os.path.join(folder, entry)
            if os.path.isfile(p) and p.lower().endswith('.mp4') and not p.lower().endswith('-compressed.mp4'):
                out.append(os.path.abspath(p))
        return sorted(out)

    def _add_paths(self, paths):
        for p in paths:
            if not p:
                continue
            p = os.path.abspath(p)
            if p in self.work_items:
                continue
            if not os.path.exists(p):
                continue
            if p.lower().endswith('-compressed.mp4'):
                self.log(f"O'tkazib yuborildi (allaqachon compressed): {p}")
                continue

            item = QtWidgets.QListWidgetItem(self.file_list)
            widget = FileRowWidget(p)
            item.setSizeHint(widget.sizeHint())
            self.file_list.addItem(item)
            self.file_list.setItemWidget(item, widget)

            self.work_items[p] = {
                'item': item,
                'widget': widget,
                'status': 'queued',
                'output': None,
            }

            self.log(f"Qo'shildi: {p}")

    def on_remove_selected(self):
        for it in self.file_list.selectedItems():
            row = self.file_list.row(it)
            item = self.file_list.takeItem(row)
            # find path key
            widget = self.file_list.itemWidget(it)
            # widget may be None after removal; instead search work_items
            # reliable approach: search work_items by matching item pointer
            to_remove = None
            for k, v in list(self.work_items.items()):
                if v['item'] is it:
                    to_remove = k
                    break
            if to_remove:
                # try to cancel running job if present
                ev = self.cancel_events.get(to_remove)
                if ev:
                    ev.set()
                del self.work_items[to_remove]
                if to_remove in self.cancel_events:
                    del self.cancel_events[to_remove]
                self.log(f"O'chirildi: {to_remove}")

    def on_choose_output(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Output papka", os.path.expanduser("~"))
        if d:
            self.output_dir = os.path.abspath(d)
            self.output_label.setText(self.output_dir)

    def on_start(self):
        if not self.work_items:
            self.log("Hech narsa qo'shilmagan")
            return

        preset = self.preset_combo.currentText()
        crf = self.crf_spin.value()
        overwrite = self.overwrite_chk.isChecked()
        # threads setting will be passed to ffmpeg via -threads on cmd, but we keep QThreadPool as limit too
        max_threads = self.threads_spin.value()

        # set QThreadPool concurrency
        self.threadpool.setMaxThreadCount(max(1, max_threads))

        # submit tasks
        for inp, meta in list(self.work_items.items()):
            if meta['status'] in ('running', 'done'):
                continue

            out_dir = self.output_dir if self.output_dir else os.path.dirname(inp)
            name_root = os.path.splitext(os.path.basename(inp))[0]
            out_name = f"{name_root}-compressed.mp4"
            out_path = os.path.join(out_dir, out_name)

            stop_event = threading.Event()
            worker = FFmpegWorker(inp, out_path, preset, crf, overwrite, stop_event)

            # connect signals
            widget: FileRowWidget = meta['widget']
            worker.signals.progress.connect(widget.set_progress)
            worker.signals.log.connect(self.log)
            worker.signals.started.connect(partial(self._on_worker_started, inp))
            worker.signals.finished.connect(partial(self._on_worker_finished, inp))

            self.cancel_events[inp] = stop_event
            meta['status'] = 'running'
            meta['output'] = out_path

            self.threadpool.start(worker)
            self.log(f"Task yuborildi: {inp} -> {out_path}")

    def _on_worker_started(self, inp):
        w = self.work_items.get(inp)
        if w:
            w['status'] = 'running'
            self.log(f"Ish boshlandi: {inp}")

    def _on_worker_finished(self, inp, ok: bool, info: str):
        w = self.work_items.get(inp)
        if not w:
            return
        widget: FileRowWidget = w['widget']
        widget.set_finished(ok)
        w['status'] = 'done' if ok else 'error'
        w['output'] = info if ok else None
        # cleanup cancel event
        if inp in self.cancel_events:
            del self.cancel_events[inp]

        if ok:
            self.log(f"✅ {inp} -> {info}")
        else:
            self.log(f"❌ {inp} xatolik: {info}")

    def on_cancel_all(self):
        for inp, ev in list(self.cancel_events.items()):
            ev.set()
        self.log("Barcha ishlar bekor qilindi (so'rov yuborildi)")


# --- Entrypoint ---
def check_ffmpeg_tools():
    for name in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([name, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
        except Exception:
            return False, name
    return True, None


def main():
    ok, missing = check_ffmpeg_tools()
    if not ok:
        msg = f"{missing} topilmadi. Iltimos ffmpeg/ffprobe o'rnating va PATH ga qo'shing."
        QtWidgets.QMessageBox.critical(None, "ffmpeg topilmadi", msg)
        print(msg)
        # Continue anyway; GUI will show error when trying

    app = QtWidgets.QApplication(sys.argv)
    mw = MainWindow()
    mw.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
