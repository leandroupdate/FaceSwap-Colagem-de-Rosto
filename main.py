import os
import sys
import json
import time
import uuid
import shutil
import tempfile
import subprocess
import re
from pathlib import Path

import requests
from PIL import Image, ImageOps

from PySide6.QtCore import Qt, QThread, Signal, QSize, QPointF, QRectF, QSettings, QTimer
from PySide6.QtGui import QPixmap, QImage, QPainter, QPen, QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QFileDialog,
    QListWidget, QListWidgetItem, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QSlider, QCheckBox, QProgressBar, QMessageBox, QSplitter,
    QSizePolicy, QFrame, QTextEdit, QDialog, QSpinBox, QTabWidget, QComboBox, QLineEdit, QScrollArea
)

from workflow_converter import WorkflowConverter


DEFAULT_COMFY_DIR = r"E:\ComfyUI\ComfyUI"
COMFY_DIR = DEFAULT_COMFY_DIR
COMFY_PYTHON = r"E:\ComfyUI\python_embeded\python.exe"
COMFY_URL = "http://127.0.0.1:8188"
APP_NAME = "Face Swap - Colagem de Rosto"
IMAGE_FILTER = "Imagens (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.heic *.heif)"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def resolve_comfy_installation(folder):
    root = Path(folder).expanduser()
    if not (root / "main.py").is_file() and (root / "ComfyUI" / "main.py").is_file():
        root = root / "ComfyUI"
    if not (root / "main.py").is_file():
        raise ValueError("Selecione a pasta do ComfyUI que contém main.py.")
    for base in (root, root.parent):
        for relative in ("python_embeded/python.exe", "python_embedded/python.exe", "venv/Scripts/python.exe", ".venv/Scripts/python.exe"):
            candidate = base / relative
            if candidate.is_file():
                return str(root.resolve()), str(candidate.resolve())
    raise ValueError("Python do ComfyUI não encontrado. Verifique a instalação portátil ou o ambiente virtual.")

def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def convert_heic_to_png(path, destination=None):
    path = os.path.abspath(path)
    if Path(path).suffix.lower() not in (".heic", ".heif"):
        return path
    if not os.path.isfile(COMFY_PYTHON):
        raise RuntimeError("O Python do ComfyUI não foi encontrado para converter HEIC.")
    if destination is None:
        fd, destination = tempfile.mkstemp(prefix="faceswap_heic_", suffix=".png")
        os.close(fd)
    script = (
        "import sys; from pillow_heif import register_heif_opener; "
        "register_heif_opener(); from PIL import Image, ImageOps; "
        "im=Image.open(sys.argv[1]); im=ImageOps.exif_transpose(im); "
        "im.convert('RGB').save(sys.argv[2], format='PNG')"
    )
    result = subprocess.run(
        [COMFY_PYTHON, "-c", script, path, destination],
        cwd=COMFY_DIR, capture_output=True, text=True,
        creationflags=CREATE_NO_WINDOW, timeout=180
    )
    if result.returncode != 0 or not os.path.isfile(destination):
        raise RuntimeError("Falha ao converter HEIC: " + (result.stderr or result.stdout)[-1500:])
    return destination


class MaskCanvas(QWidget):
    """Editor de máscara por retângulo."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(520, 390)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.pixmap = QPixmap()
        self.image_path = None
        self.mask = QImage()
        self.selection_rect = QRectF()
        self.start_point = None
        self.dragging = False
        self.drag_mode = None
        self.drag_offset = QPointF()
        self.image_rect = QRectF()

    def set_image(self, path, mask_path=None):
        pix = QPixmap(path)
        if pix.isNull():
            raise RuntimeError("Não foi possível abrir a imagem selecionada.")
        self.pixmap = pix
        self.image_path = path
        self.mask = QImage(pix.width(), pix.height(), QImage.Format_Grayscale8)
        self.mask.fill(0)
        self.selection_rect = QRectF()
        if mask_path and os.path.isfile(mask_path):
            saved = QImage(mask_path).convertToFormat(QImage.Format_Grayscale8)
            if not saved.isNull():
                if saved.size() != self.mask.size():
                    saved = saved.scaled(self.mask.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                self.mask = saved
                self._find_mask_bounds()
        self.update()

    def _find_mask_bounds(self):
        fd, temp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            self.mask.save(temp, "PNG")
            with Image.open(temp) as im:
                bbox = im.getbbox()
            if bbox:
                self.selection_rect = QRectF(bbox[0], bbox[1], bbox[2]-bbox[0], bbox[3]-bbox[1])
        finally:
            try: os.remove(temp)
            except OSError: pass

    def clear_image(self):
        self.pixmap = QPixmap()
        self.image_path = None
        self.mask = QImage()
        self.selection_rect = QRectF()
        self.update()

    def clear_mask(self):
        if not self.mask.isNull():
            self.mask.fill(0)
            self.selection_rect = QRectF()
            self.update()

    def has_selection(self):
        return not self.mask.isNull() and not self.selection_rect.isEmpty()

    def save_mask(self, destination):
        if self.mask.isNull():
            raise RuntimeError("Nenhuma imagem está carregada no editor.")
        self.mask.save(destination, "PNG")

    def save_masked_reference(self, destination):
        if not self.has_selection() or not self.image_path:
            raise RuntimeError("Marque um retângulo na imagem antes de salvar a máscara.")
        fd, mask_path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            self.mask.save(mask_path, "PNG")
            with Image.open(self.image_path) as source:
                image = ImageOps.exif_transpose(source).convert("RGBA")
            with Image.open(mask_path) as mask_source:
                mask = mask_source.convert("L")
            if mask.size != image.size:
                mask = mask.resize(image.size, Image.Resampling.NEAREST)
            image.putalpha(ImageOps.invert(mask))
            image.save(destination, "PNG")
        finally:
            try: os.remove(mask_path)
            except OSError: pass

    def _target_rect(self):
        if self.pixmap.isNull():
            return QRectF()
        available = QSize(max(1, self.width()-24), max(1, self.height()-24))
        scaled = self.pixmap.size().scaled(available, Qt.KeepAspectRatio)
        return QRectF((self.width()-scaled.width())/2, (self.height()-scaled.height())/2,
                      scaled.width(), scaled.height())

    def _image_point(self, point):
        rect = self._target_rect()
        if rect.isEmpty() or not rect.contains(point):
            return None
        return QPointF((point.x()-rect.left())/rect.width()*self.pixmap.width(),
                       (point.y()-rect.top())/rect.height()*self.pixmap.height())

    def _widget_rect(self):
        if self.selection_rect.isEmpty():
            return QRectF()
        target = self._target_rect()
        sx = target.width()/self.pixmap.width()
        sy = target.height()/self.pixmap.height()
        return QRectF(target.left()+self.selection_rect.left()*sx,
                      target.top()+self.selection_rect.top()*sy,
                      self.selection_rect.width()*sx, self.selection_rect.height()*sy)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self.pixmap.isNull():
            point = self._image_point(event.position())
            if point is not None:
                self.dragging = True
                if not self.selection_rect.isEmpty() and self.selection_rect.contains(point):
                    # Clique dentro do retângulo existente: move a seleção inteira.
                    self.drag_mode = "move"
                    self.drag_offset = point - self.selection_rect.topLeft()
                else:
                    # Clique fora: inicia um novo retângulo.
                    self.drag_mode = "draw"
                    self.start_point = point
                    self.selection_rect = QRectF(point, point)
                    self.mask.fill(0)
                self.update()
        elif event.button() == Qt.RightButton:
            self.clear_mask()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.dragging and self.drag_mode:
            point = self._image_point(event.position())
            if point is not None:
                if self.drag_mode == "move":
                    width = self.selection_rect.width()
                    height = self.selection_rect.height()
                    left = max(0.0, min(self.pixmap.width() - width, point.x() - self.drag_offset.x()))
                    top = max(0.0, min(self.pixmap.height() - height, point.y() - self.drag_offset.y()))
                    self.selection_rect = QRectF(left, top, width, height)
                elif self.start_point is not None:
                    self.selection_rect = QRectF(self.start_point, point).normalized()
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.dragging:
            if self.drag_mode == "draw":
                rect = self.selection_rect.normalized()
                if rect.width() < 3 or rect.height() < 3:
                    self.clear_mask()
                else:
                    self.selection_rect = rect
                    self.mask.fill(0)
                    painter = QPainter(self.mask)
                    painter.fillRect(rect, QColor(255, 255, 255))
                    painter.end()
            elif self.drag_mode == "move" and not self.selection_rect.isEmpty():
                # Regrava a máscara na nova posição do retângulo.
                self.mask.fill(0)
                painter = QPainter(self.mask)
                painter.fillRect(self.selection_rect, QColor(255, 255, 255))
                painter.end()
            self.dragging = False
            self.drag_mode = None
            self.start_point = None
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111821"))
        if self.pixmap.isNull():
            painter.setPen(QColor("#9ba8b8"))
            painter.setFont(QFont("Segoe UI", 12))
            painter.drawText(self.rect(), Qt.AlignCenter, "Selecione uma foto de referência")
            return
        self.image_rect = self._target_rect()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawPixmap(self.image_rect, self.pixmap, QRectF(self.pixmap.rect()))
        rect = self._widget_rect()
        if not rect.isEmpty():
            painter.fillRect(rect, QColor(255, 55, 65, 55))
            painter.setPen(QPen(QColor("#ff5964"), 2, Qt.DashLine))
            painter.drawRect(rect)
        painter.setPen(QPen(QColor("#455364"), 1))
        painter.drawRect(self.image_rect)


class ClickablePreview(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class InteractivePreviewCanvas(QWidget):
    def __init__(self, result_pixmap, crop_image=None, parent=None):
        super().__init__(parent)
        self.result_pixmap = result_pixmap
        self.crop_pixmap = QPixmap.fromImage(crop_image) if crop_image is not None and not crop_image.isNull() else QPixmap()
        self.main_zoom = 1.0
        self.main_offset = QPointF(0, 0)
        self.crop_zoom = 1.0
        self.crop_offset = QPointF(0, 0)
        self.drag_target = None
        self.last_mouse = QPointF()
        self.crop_rect = QRectF()
        self.setMinimumSize(600, 420)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet("background: #101720;")

    def _main_rect(self):
        area = self.rect().adjusted(12, 12, -12, -12)
        fitted = self.result_pixmap.size().scaled(area.size(), Qt.KeepAspectRatio)
        w = fitted.width() * self.main_zoom
        h = fitted.height() * self.main_zoom
        return QRectF((self.width() - w) / 2 + self.main_offset.x(),
                      (self.height() - h) / 2 + self.main_offset.y(), w, h)

    def _crop_rect(self):
        if self.crop_pixmap.isNull():
            return QRectF()
        max_w = max(180, min(360, self.width() * 0.36))
        max_h = max(150, min(300, self.height() * 0.36))
        fitted = self.crop_pixmap.size().scaled(
            QSize(int(max_w), int(max_h)), Qt.KeepAspectRatio)
        w, h = fitted.width() * self.crop_zoom, fitted.height() * self.crop_zoom
        return QRectF(14 + self.crop_offset.x(), 14 + self.crop_offset.y(), w, h)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#101720"))
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        target = self._main_rect()
        painter.drawPixmap(target, self.result_pixmap, QRectF(self.result_pixmap.rect()))
        if not self.crop_pixmap.isNull():
            self.crop_rect = self._crop_rect()
            frame = self.crop_rect.adjusted(-6, -6, 6, 30)
            painter.fillRect(frame, QColor(0, 0, 0, 220))
            painter.drawPixmap(self.crop_rect, self.crop_pixmap, QRectF(self.crop_pixmap.rect()))
            painter.setPen(QPen(QColor("#e8edf4"), 2))
            painter.drawRect(self.crop_rect)
            painter.setPen(QColor("white"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(QRectF(frame.left(), self.crop_rect.bottom() + 5,
                                    frame.width(), 20), Qt.AlignCenter, "ROSTO ORIGINAL — arraste / roda")
        painter.setPen(QColor("#d5dfeb"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(12, self.height() - 10,
                         "Roda do mouse: zoom | Arraste: mover imagem | No recorte: zoom e mover separadamente | Duplo clique: redefinir")

    def wheelEvent(self, event):
        pos = event.position()
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15

        # Atualiza o retângulo antes de decidir qual imagem está sob o cursor.
        self.crop_rect = self._crop_rect()
        if not self.crop_pixmap.isNull() and self.crop_rect.contains(pos):
            old_rect = self.crop_rect
            old_zoom = self.crop_zoom
            new_zoom = max(0.45, min(5.0, old_zoom * factor))
            if new_zoom != old_zoom:
                rel_x = (pos.x() - old_rect.left()) / max(1.0, old_rect.width())
                rel_y = (pos.y() - old_rect.top()) / max(1.0, old_rect.height())
                new_w = old_rect.width() * (new_zoom / old_zoom)
                new_h = old_rect.height() * (new_zoom / old_zoom)
                self.crop_zoom = new_zoom
                self.crop_offset = QPointF(
                    pos.x() - rel_x * new_w - 14,
                    pos.y() - rel_y * new_h - 14
                )
        else:
            old_rect = self._main_rect()
            old_zoom = self.main_zoom
            new_zoom = max(0.5, min(8.0, old_zoom * factor))
            if new_zoom != old_zoom:
                rel_x = (pos.x() - old_rect.left()) / max(1.0, old_rect.width())
                rel_y = (pos.y() - old_rect.top()) / max(1.0, old_rect.height())
                new_w = old_rect.width() * (new_zoom / old_zoom)
                new_h = old_rect.height() * (new_zoom / old_zoom)
                self.main_zoom = new_zoom
                self.main_offset = QPointF(
                    pos.x() - rel_x * new_w - (self.width() - new_w) / 2,
                    pos.y() - rel_y * new_h - (self.height() - new_h) / 2
                )
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_target = "crop" if self.crop_rect.contains(event.position()) else "main"
            self.last_mouse = event.position()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_target:
            delta = event.position() - self.last_mouse
            if self.drag_target == "crop":
                self.crop_offset += delta
            else:
                self.main_offset += delta
            self.last_mouse = event.position()
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_target = None
            self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.main_zoom = 1.0
        self.main_offset = QPointF(0, 0)
        self.crop_zoom = 1.0
        self.crop_offset = QPointF(0, 0)
        self.update()
        super().mouseDoubleClickEvent(event)


class ImagePreviewDialog(QDialog):
    def __init__(self, result_pixmap, crop_image=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pré-visualização — zoom e comparação do rosto")
        self.setMinimumSize(900, 650)
        layout = QVBoxLayout(self)
        self.viewer = InteractivePreviewCanvas(result_pixmap, crop_image, self)
        layout.addWidget(self.viewer)


class ComfyWorker(QThread):
    progress = Signal(str)
    photo_progress = Signal(int, int, int, str)
    photo_started = Signal(int, float)
    photo_completed = Signal(int, str, str, QImage, str)
    completed = Signal(list)
    failed = Signal(str)

    def __init__(self, base_path, masked_reference, source_paths, output_dir,
                 use_crop, reintegrate, positive_prompt, temp_dir,
                 total_megapixels=2, face_megapixels=1,
                 lora_name=None, upscale_enabled=True, parent=None):
        super().__init__(parent)
        self.base_path = base_path
        self.masked_reference = masked_reference
        self.source_paths = source_paths
        self.output_dir = output_dir
        self.use_crop = use_crop
        self.reintegrate = reintegrate
        self.positive_prompt = positive_prompt
        self.temp_dir = temp_dir
        self.total_megapixels = int(total_megapixels)
        self.face_megapixels = int(face_megapixels)
        self.lora_name = lora_name or None
        self.upscale_enabled = bool(upscale_enabled)
        self.uploaded_files = set()
        self.preview_files = set()
        self.replace_target = None

    def _server_ready(self):
        try:
            requests.get(COMFY_URL + "/system_stats", timeout=3).raise_for_status()
            return True
        except Exception:
            return False

    def _ensure_comfyui(self):
        if self._server_ready():
            return
        if not os.path.isfile(COMFY_PYTHON) or not os.path.isfile(os.path.join(COMFY_DIR, "main.py")):
            raise RuntimeError("Configure uma instalação válida do ComfyUI na aba Config.")
        log_path = os.path.join(COMFY_DIR, "user", "faceswap_app_comfyui.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a", encoding="utf-8", errors="replace") as log_file:
            args = [COMFY_PYTHON, "-s", "main.py", "--listen", "127.0.0.1", "--port", "8188"]
            if Path(COMFY_PYTHON).parent.name in ("python_embeded", "python_embedded"):
                args.append("--windows-standalone-build")
            subprocess.Popen(
                args,
                cwd=COMFY_DIR, stdin=subprocess.DEVNULL, stdout=log_file,
                stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW,
                close_fds=True
            )
        self.progress.emit("Iniciando o ComfyUI em segundo plano...")
        deadline = time.time() + 300
        while time.time() < deadline:
            if self._server_ready():
                return
            time.sleep(2)
        raise RuntimeError(f"O ComfyUI não respondeu na porta 8188. Verifique o log em {log_path}.")

    def _upload(self, path, label):
        safe_name = f"faceswap_{label}_{uuid.uuid4().hex[:10]}{Path(path).suffix.lower()}"
        with open(path, "rb") as handle:
            response = requests.post(
                COMFY_URL + "/upload/image",
                data={"type": "input", "overwrite": "true"},
                files={"image": (safe_name, handle, "application/octet-stream")},
                timeout=180
            )
        if not response.ok:
            raise RuntimeError(f"Falha ao enviar imagem ao ComfyUI: {response.status_code} {response.text[:1000]}")
        data = response.json()
        name = data.get("name") or safe_name
        subfolder = data.get("subfolder") or ""
        relative = f"{subfolder}/{name}" if subfolder else name
        self.uploaded_files.add(relative)
        return relative

    def _submit_and_wait(self, prompt, progress_callback=None):
        body = {"prompt": prompt, "client_id": str(uuid.uuid4())}
        response = requests.post(COMFY_URL + "/prompt", json=body, timeout=60)
        if not response.ok:
            raise RuntimeError("O ComfyUI recusou o workflow:\n" + response.text[:5000])
        result = response.json()
        prompt_id = result.get("prompt_id")
        if not prompt_id:
            raise RuntimeError("O ComfyUI não retornou o identificador da execução.")
        deadline = time.time() + 3600
        started_wait = time.time()
        last_percent = 20
        while time.time() < deadline:
            time.sleep(2)
            # Progresso estimado da execução atual; a conclusão real vem do ComfyUI.
            estimated = min(90, 20 + int((time.time() - started_wait) / 8))
            if estimated > last_percent:
                last_percent = estimated
                if progress_callback:
                    progress_callback(last_percent, "Processando imagem no ComfyUI...")
            history_response = requests.get(COMFY_URL + f"/history/{prompt_id}", timeout=30)
            if history_response.ok:
                history = history_response.json()
                entry = history.get(prompt_id)
                if entry:
                    status = entry.get("status") or {}
                    if status.get("status_str") in ("error", "failed"):
                        details = status.get("messages") or entry.get("messages") or []
                        raise RuntimeError("Erro durante o processamento: " + str(details)[-3500:])
                    if status.get("completed") or status.get("status_str") == "success":
                        return entry
        raise TimeoutError("O processamento ultrapassou 60 minutos.")

    def _download_node_preview(self, history_entry, node_id, destination):
        images = (history_entry.get("outputs") or {}).get(str(node_id), {}).get("images") or []
        if not images:
            return None
        image_info = images[0]
        if image_info.get("type") == "temp":
            self.preview_files.add((image_info.get("subfolder", ""), image_info.get("filename", "")))
        response = requests.get(
            COMFY_URL + "/view",
            params={
                "filename": image_info.get("filename", ""),
                "subfolder": image_info.get("subfolder", ""),
                "type": image_info.get("type", "temp"),
            },
            timeout=90,
        )
        response.raise_for_status()
        with open(destination, "wb") as handle:
            handle.write(response.content)
        return destination

    def _cleanup_owned_file(self, kind, relative):
        # Never delete arbitrary paths or files belonging to another application.
        try:
            base = (Path(COMFY_DIR) / kind).resolve()
            path = (base / relative).resolve()
            if not path.is_relative_to(base) or not path.is_file():
                return
            if kind == "input" and not path.name.startswith("faceswap_"):
                return
            path.unlink()
        except OSError as exc:
            self.progress.emit(f"Aviso de limpeza: {exc}")

    def _cleanup_previews(self):
        for folder, name in self.preview_files:
            if name:
                self._cleanup_owned_file("temp", os.path.join(folder, name))
        self.preview_files.clear()

    def _latest_output(self, started, output_dir):
        candidates = []
        for path in Path(output_dir).glob("*"):
            try:
                if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"):
                    if path.stat().st_mtime >= started - 2:
                        candidates.append(path)
            except OSError:
                pass
        if not candidates:
            return None
        return str(max(candidates, key=lambda p: p.stat().st_mtime))

    def _save_as_original_jpeg(self, output_path, source_path, output_dir=None):
        # Usa o nome-base da imagem original e força a saída para JPEG.
        output_dir = output_dir or self.output_dir
        os.makedirs(output_dir, exist_ok=True)
        target = self.replace_target or os.path.join(output_dir, Path(source_path).stem + ".jpg")
        output_dir = os.path.dirname(target)
        os.makedirs(output_dir, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix="faceswap_jpeg_", suffix=".jpg", dir=output_dir
        )
        os.close(fd)
        try:
            with Image.open(output_path) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.save(
                    temporary, format="JPEG", quality=100,
                    subsampling=0, optimize=True
                )
            os.replace(temporary, target)
        finally:
            try:
                if os.path.exists(temporary):
                    os.remove(temporary)
            except OSError:
                pass

        if os.path.normcase(os.path.abspath(output_path)) != os.path.normcase(os.path.abspath(target)):
            try:
                os.remove(output_path)
            except OSError:
                pass
        return target

    def run(self):
        outputs = []
        try:
            self._ensure_comfyui()
            os.makedirs(self.output_dir, exist_ok=True)
            workflow_path = resource_path("Face Swap Colagem Rosto v15.json")
            with open(workflow_path, "r", encoding="utf-8") as handle:
                workflow = json.load(handle)

            if not self.upscale_enabled:
                subgraph_id = "d45e6e8f-ff41-4b84-ab1c-ea62295e099a"
                subgraph = next(
                    (sg for sg in workflow.get("definitions", {}).get("subgraphs", [])
                     if sg.get("id") == subgraph_id),
                    None
                )
                if subgraph is None:
                    raise RuntimeError("Não encontrei o subworkflow que contém o upscale.")
                upscale_node = next(
                    (node for node in subgraph.get("nodes", []) if node.get("id") == 265),
                    None
                )
                if upscale_node is None:
                    raise RuntimeError("Não encontrei o nó de upscale do workflow.")
                # O modo 4 ignora o nó e encaminha a imagem original.
                upscale_node["mode"] = 4

            if not getattr(self, "paste_original_face", True):
                disable_original_face_paste(workflow)

            object_info = requests.get(COMFY_URL + "/object_info", timeout=90).json()
            reference_cache = {}
            for index, job in enumerate(self.source_paths, 1):
                photo_started = time.perf_counter()
                self.photo_started.emit(index, photo_started)
                def elapsed_text():
                    seconds = int(time.perf_counter() - photo_started)
                    minutes, secs = divmod(seconds, 60)
                    hours, minutes = divmod(minutes, 60)
                    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
                reference_mask_path = None
                if isinstance(job, (tuple, list)):
                    reference_path, source_path, output_group = job[:3]
                    if len(job) >= 4:
                        reference_mask_path = job[3]
                else:
                    reference_path, source_path, output_group = self.base_path, job, ""
                total = len(self.source_paths)
                job_output_dir = os.path.join(self.output_dir, output_group) if output_group else self.output_dir
                os.makedirs(job_output_dir, exist_ok=True)
                job_use_crop = self.use_crop and (
                    bool(reference_mask_path and os.path.isfile(reference_mask_path))
                    or (not reference_mask_path and self.masked_reference and os.path.isfile(self.masked_reference))
                )
                if job_use_crop and reference_mask_path and os.path.isfile(reference_mask_path):
                    reference_for_mask = reference_path
                    if Path(reference_for_mask).suffix.lower() in (".heic", ".heif"):
                        reference_for_mask = convert_heic_to_png(
                            reference_for_mask, os.path.join(self.temp_dir, f"referencia_base_{len(reference_cache)}.png")
                        )
                    base_upload_path = os.path.join(self.temp_dir, f"referencia_mascarada_{len(reference_cache)}.png")
                    with Image.open(reference_for_mask) as source_image:
                        masked_image = ImageOps.exif_transpose(source_image).convert("RGBA")
                    with Image.open(reference_mask_path) as mask_image:
                        mask_image = mask_image.convert("L")
                    if mask_image.size != masked_image.size:
                        mask_image = mask_image.resize(masked_image.size, Image.Resampling.NEAREST)
                    masked_image.putalpha(ImageOps.invert(mask_image))
                    masked_image.save(base_upload_path, "PNG")
                elif job_use_crop and self.masked_reference and os.path.isfile(self.masked_reference):
                    base_upload_path = self.masked_reference
                else:
                    base_upload_path = reference_path
                if base_upload_path not in reference_cache:
                    upload_reference = base_upload_path
                    if Path(upload_reference).suffix.lower() in (".heic", ".heif"):
                        upload_reference = convert_heic_to_png(
                            upload_reference, os.path.join(self.temp_dir, f"referencia_{len(reference_cache)}.png")
                        )
                    reference_cache[base_upload_path] = self._upload(upload_reference, f"referencia{len(reference_cache)}")
                base_name = reference_cache[base_upload_path]
                self.photo_progress.emit(index, total, 0, f"Preparando foto {index} de {total}: {Path(source_path).name} | Tempo: {elapsed_text()}")
                self.progress.emit(f"Foto {index} de {total} — preparando: {Path(source_path).name} | Tempo: {elapsed_text()}")
                upload_source = source_path
                if Path(upload_source).suffix.lower() in (".heic", ".heif"):
                    upload_source = convert_heic_to_png(
                        upload_source,
                        os.path.join(self.temp_dir, f"rosto_{index}.png")
                    )
                source_name = self._upload(upload_source, f"rosto{index}")

                # Each execution writes into a private staging folder, never the final folder.
                staging = os.path.join(self.temp_dir, f"result_{index}")
                os.makedirs(staging, exist_ok=True)
                overrides = {
                    ("root", 266): {"image": base_name},
                    ("root", 269): {"image": source_name},
                    ("root", 273): {"text": self.positive_prompt},
                    ("root", 314): {"output_path": staging},
                }
                switches = {
                    ("root", 323): 0 if job_use_crop else 1,
                    ("root", 324): 0 if job_use_crop else 1,
                }
                megapixel_overrides = {
                    ("root/273", 241): {"resize_type.megapixels": self.total_megapixels},
                    ("root/273", 242): {"resize_type.megapixels": self.face_megapixels},
                }
                overrides.update(megapixel_overrides)
                converter = WorkflowConverter(
                    workflow, object_info,
                    widget_overrides=overrides,
                    switch_choices=switches
                )
                api_prompt = converter.build()
                validate_full_photo_output(api_prompt, job_use_crop)

                model=getattr(self,"diffusion_model",DEFAULT_DIFFUSION_MODEL)
                configure_klein_prompt(api_prompt,model,COMFY_DIR)
                if self.lora_name:
                    if "LoraLoader" not in object_info:
                        raise RuntimeError("O ComfyUI não disponibilizou o nó padrão LoraLoader.")
                    model_api_id = converter._expanded.get(("root/273", 254))
                    clip_api_id = converter._expanded.get(("root/273", 260))
                    if not model_api_id or not clip_api_id:
                        raise RuntimeError("Não foi possível localizar as conexões de modelo/CLIP para aplicar a LoRA.")
                    lora_api_id = "faceswap_optional_lora"
                    model_ref = [model_api_id, 0]
                    clip_ref = [clip_api_id, 0]
                    api_prompt[lora_api_id] = {
                        "class_type": "LoraLoader",
                        "inputs": {
                            "model": model_ref,
                            "clip": clip_ref,
                            "lora_name": self.lora_name,
                            "strength_model": 1.0,
                            "strength_clip": 1.0,
                        },
                    }
                    # Redireciona os consumidores do modelo e do CLIP pela LoRA.
                    for api_node_id, api_node in api_prompt.items():
                        if api_node_id == lora_api_id:
                            continue
                        for input_name, input_value in list(api_node.get("inputs", {}).items()):
                            if input_value == model_ref:
                                api_node["inputs"][input_name] = [lora_api_id, 0]
                            elif input_value == clip_ref:
                                api_node["inputs"][input_name] = [lora_api_id, 1]

                # Captura a imagem da foto-fonte já recortada pelo nó 285 para comparação.
                crop_api_node = converter._expanded.get(("root", 285))
                if crop_api_node:
                    api_prompt["faceswap_crop_preview"] = {
                        "class_type": "PreviewImage",
                        "inputs": {"images": [crop_api_node, 0]},
                    }
                import secrets
                for node in api_prompt.values():
                    for key in ("seed", "noise_seed"):
                        if isinstance(node.get("inputs", {}).get(key), int):
                            node["inputs"][key] = secrets.randbits(48)
                started = time.time()
                self.photo_progress.emit(index, total, 20, f"Enviado ao ComfyUI. Iniciando processamento... | Tempo: {elapsed_text()}")
                self.progress.emit(f"Foto {index} de {total} — processando: {Path(source_path).name} | Tempo: {elapsed_text()}")
                history_entry = self._submit_and_wait(
                    api_prompt,
                    lambda percent, message: self.photo_progress.emit(index, total, percent, f"{message} | Tempo: {elapsed_text()}")
                )
                crop_preview_path = os.path.join(self.temp_dir, f"recorte_preview_{index}.png")
                crop_preview_image = QImage()
                try:
                    if self._download_node_preview(history_entry, "faceswap_crop_preview", crop_preview_path):
                        crop_preview_image = QImage(crop_preview_path)
                except Exception as preview_error:
                    self.progress.emit(f"Aviso: não foi possível carregar o recorte de comparação: {preview_error}")
                output = self._latest_output(started, staging)
                if not output:
                    raise RuntimeError(
                        "O ComfyUI terminou, mas não encontrei a imagem salva em:\n" + self.output_dir
                    )
                output = self._save_as_original_jpeg(output, source_path, job_output_dir)
                outputs.append(output)
                self._cleanup_owned_file("input", source_name)
                self.uploaded_files.discard(source_name)
                self._cleanup_previews()
                shutil.rmtree(staging, ignore_errors=True)
                duration = elapsed_text()
                self.photo_progress.emit(index, total, 100, f"Concluída: {Path(output).name} | Tempo desta foto: {duration}")
                self.photo_completed.emit(index - 1, source_path, output, crop_preview_image, duration)
                self.progress.emit(f"Foto {index} de {total} concluída: {Path(output).name} | Tempo: {duration}")

            self.completed.emit(outputs)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            try:
                for relative in self.uploaded_files:
                    self._cleanup_owned_file("input", relative)
                self._cleanup_previews()
                shutil.rmtree(self.temp_dir, ignore_errors=True)
            except Exception:
                pass


import re
from pathlib import Path
DEFAULT_DIFFUSION_MODEL = "flux-2-klein-4b-fp8.safetensors"

def normalize_comfy_dir(comfy_dir):
    root = Path(str(comfy_dir).strip().strip('"')).expanduser()
    if not (root / "main.py").is_file() and (root / "ComfyUI" / "main.py").is_file():
        root = root / "ComfyUI"
    return root.resolve()

def klein_variant(name):
    import re
    name = Path(name).name.lower()
    if "klein" not in name:
        return None
    match = re.search(r"(?<![0-9])(4|9)b(?![a-z0-9])", name)
    return match.group(1) if match else None

def available_klein_models(comfy_dir):
    root = normalize_comfy_dir(comfy_dir) / "models"
    found = set()
    for sub in ("diffusion_models", "unet"):
        folder = root / sub
        if folder.is_dir():
            for file in folder.rglob("*"):
                if file.is_file() and file.suffix.lower() in (".safetensors", ".ckpt", ".pt", ".pth") and klein_variant(file.name):
                    found.add(file.relative_to(folder).as_posix())
    return sorted(found, key=str.casefold)

def klein_encoder(comfy_dir, model):
    if klein_variant(model) != "4":
        return "qwen_3_8b_fp8mixed.safetensors"
    root = normalize_comfy_dir(comfy_dir) / "models"
    names = ("qwen_3_4b.safetensors", "qwen3_4b_fp8_scaled.safetensors")
    for name in names:
        if any((root / folder / name).is_file() for folder in ("text_encoders", "clip")):
            return name
    raise ValueError("Modelo Klein 4B selecionado, mas o text encoder Qwen3 4B não foi encontrado.")

def configure_klein_prompt(prompt,model,comfy_dir):
    variant=klein_variant(model)
    if not variant:
        raise ValueError("Selecione Klein 4B ou 9B.")
    encoder=klein_encoder(comfy_dir,model)
    root=normalize_comfy_dir(comfy_dir)/"models"
    if not any((root/folder/encoder).is_file() for folder in ("text_encoders","clip")):
        raise ValueError("Text Encoder ausente: "+encoder)
    unets=clips=0
    for node in prompt.values():
        inputs=node.get("inputs",{})
        if node.get("class_type")=="UNETLoader" and klein_variant(inputs.get("unet_name","")):
            inputs["unet_name"]=model
            unets+=1
        if node.get("class_type") in ("CLIPLoader","CLIPLoaderGGUF") and inputs.get("type")=="flux2":
            # Native loader understands mixed-precision safetensors.
            node["class_type"]="CLIPLoader"
            inputs["clip_name"]=encoder
            inputs["device"]="default"
            clips+=1
    if not unets or not clips:
        raise ValueError("Workflow sem carregador FLUX ou Text Encoder reconhecido.")
    return prompt

def disable_original_face_paste(workflow):
    sg = next(g for g in workflow["definitions"]["subgraphs"]
              if g["id"] == "d45e6e8f-ff41-4b84-ab1c-ea62295e099a")
    # Route generated image (with optional upscale) to both final output and comparison.
    for link_id in (440, 463):
        link = next(l for l in sg["links"] if l["id"] == link_id)
        if link["origin_id"] != 303:
            raise RuntimeError("Unexpected face composition graph")
        link["origin_id"] = 265
        link["origin_slot"] = 0

def validate_full_photo_output(prompt, use_crop):
    if not use_crop:
        return
    saves=[n for n in prompt.values() if n.get("class_type")=="Image Save"]
    if not saves or any(prompt.get(n["inputs"]["images"][0],{}).get("class_type")!="Bounded Image Blend" for n in saves):
        raise RuntimeError("A sa?da com m?scara precisa ser reintegrada na foto inteira.")

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("app.png")))
        self.setMinimumSize(1120, 760)
        self.resize(1320, 860)
        self.base_original_path = None
        self.base_preview_path = None
        self.reference_folder = None
        self.reference_paths = []
        self.source_root = None
        self.folder_batch_mode = False
        self.worker = None
        self.processing_started_at = None
        self.settings = QSettings("FaceSwapApp", "FaceSwapColagemRosto")
        global COMFY_DIR, COMFY_PYTHON
        self.comfy_dir = str(self.settings.value("comfy_dir", DEFAULT_COMFY_DIR))
        try:
            COMFY_DIR, COMFY_PYTHON = resolve_comfy_installation(self.comfy_dir)
            self.comfy_dir = COMFY_DIR
        except ValueError:
            COMFY_DIR = self.comfy_dir
            COMFY_PYTHON = ""
        self.output_dir = self.settings.value(
            "last_output_dir", os.path.join(COMFY_DIR, "output", "FaceSwapApp")
        )
        if not os.path.isdir(self.output_dir):
            self.output_dir = os.path.join(COMFY_DIR, "output", "FaceSwapApp")
        self.last_outputs = []
        self.active_items = []
        self.pending_reprocess = []
        self.batch_busy = False
        self.batch_error = False
        self.batch_count = 0
        self.batch_reprocessed = 0
        self.batch_started = None
        self.reprocess_mode = False
        self.reference_temp = tempfile.TemporaryDirectory(prefix="faceswap_reference_")
        self.current_preview_source = None
        self.current_preview_output = None
        self.current_preview_crop = QImage()
        self._build_ui()
        self.live_photo = None
        self.live_timer = QTimer(self)
        self.live_timer.setInterval(200)
        self.live_timer.timeout.connect(self.refresh_live_elapsed)
        self.diffusion_model.currentTextChanged.connect(self.on_klein_changed)
        self._load_default_prompt()
        self._set_status("Pronto. Selecione a foto de referência e os rostos.")

    def _build_ui(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #18212c; color: #e8edf4; font-family: Segoe UI; font-size: 10pt; }
            QGroupBox { border: 1px solid #344354; border-radius: 9px; margin-top: 12px; padding: 12px; font-weight: 600; }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #dbe7f5; }
            QPushButton { background: #2b3b4d; border: 1px solid #40556b; border-radius: 7px; padding: 8px 12px; }
            QPushButton:hover { background: #3a5068; }
            QPushButton:disabled { color: #8290a0; background: #202b37; }
            QPushButton#primary { background: #246b9c; border-color: #368bc4; font-weight: 700; padding: 11px 18px; }
            QPushButton#primary:hover { background: #2b7fb7; }
            QListWidget, QLineEdit, QTextEdit { background: #101720; border: 1px solid #344354; border-radius: 6px; padding: 6px; selection-background-color: #246b9c; }
            QCheckBox { spacing: 8px; }
            QSlider::groove:horizontal { height: 6px; background: #354454; border-radius: 3px; }
            QSlider::handle:horizontal { background: #54a9df; width: 15px; margin: -5px 0; border-radius: 7px; }
            QProgressBar { background: #101720; border: 1px solid #344354; border-radius: 5px; height: 12px; text-align: center; }
            QProgressBar::chunk { background: #2d8ac2; border-radius: 4px; }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("FACE SWAP")
        title.setStyleSheet("font-size: 23pt; font-weight: 800; letter-spacing: 2px; color: #f4f7fb;")
        subtitle = QLabel("Colagem de rosto com seleção manual da cabeça e processamento pelo ComfyUI")
        subtitle.setStyleSheet("color: #aab8c8; font-size: 10pt;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch()
        self.connection_label = QLabel("ComfyUI: conexão sob demanda")
        self.connection_label.setStyleSheet("color: #9eb0c2; padding: 8px;")
        header.addWidget(self.connection_label)
        self.edit_references_button = QPushButton("Editar Referências")
        self.edit_references_button.clicked.connect(self.open_reference_editor)
        header.addWidget(self.edit_references_button)

        self.rostos_button = QPushButton("Rostos")
        self.rostos_button.setCheckable(True)
        self.rostos_button.setChecked(True)
        self.rostos_button.clicked.connect(lambda: self.show_side_tab(0))
        header.addWidget(self.rostos_button)

        self.config_button = QPushButton("Config.")
        self.config_button.setCheckable(True)
        self.config_button.clicked.connect(lambda: self.show_side_tab(1))
        header.addWidget(self.config_button)
        self.diffusion_model=QComboBox()
        self.diffusion_model.addItems(available_klein_models(COMFY_DIR))
        self.diffusion_model.setMinimumWidth(200)
        self.diffusion_model.setToolTip("Selecione FLUX.2 Klein 4B ou 9B")
        self.diffusion_model.setCurrentText(str(self.settings.value("diffusion_model",DEFAULT_DIFFUSION_MODEL)))
        header.addWidget(QLabel("Modelo FLUX:"))
        header.addWidget(self.diffusion_model)
        root.addLayout(header)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(10)

        reference_group = QGroupBox("1. Foto de referência")
        reference_layout = QVBoxLayout(reference_group)
        reference_buttons = QHBoxLayout()
        self.base_button = QPushButton("Selecionar foto")
        self.base_button.clicked.connect(self.select_base)
        self.base_folder_button = QPushButton("Selecionar pasta")
        self.base_folder_button.clicked.connect(self.select_reference_folder)
        self.clear_mask_button = QPushButton("Limpar retângulo")
        self.clear_mask_button.clicked.connect(self.canvas_clear)
        reference_buttons.addWidget(self.base_button)
        reference_buttons.addWidget(self.base_folder_button)
        reference_layout.addLayout(reference_buttons)

        reference_content = QHBoxLayout()
        reference_content.setSpacing(10)

        reference_sidebar = QWidget()
        reference_sidebar.setMinimumWidth(190)
        reference_sidebar.setMaximumWidth(245)
        reference_sidebar_layout = QVBoxLayout(reference_sidebar)
        reference_sidebar_layout.setContentsMargins(0, 0, 0, 0)
        reference_sidebar_layout.setSpacing(6)
        reference_sidebar_title = QLabel("REFERÊNCIAS")
        reference_sidebar_title.setStyleSheet("color: #aab8c8; font-size: 9pt; font-weight: 700;")
        reference_sidebar_layout.addWidget(reference_sidebar_title)
        self.reference_list = QListWidget()
        self.reference_list.setMinimumWidth(180)
        self.reference_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.reference_list.setUniformItemSizes(True)
        self.reference_list.currentItemChanged.connect(self.load_selected_reference_for_mask)
        reference_sidebar_layout.addWidget(self.reference_list, 1)
        reference_content.addWidget(reference_sidebar, 0)

        self.canvas = MaskCanvas()
        self.canvas.setMinimumSize(420, 390)
        reference_content.addWidget(self.canvas, 1)
        reference_layout.addLayout(reference_content, 1)
        mask_actions = QHBoxLayout()
        self.save_ref_mask_button = QPushButton("Salvar máscara desta referência")
        self.save_ref_mask_button.clicked.connect(self.save_selected_reference_mask)
        self.save_ref_mask_button.setEnabled(False)
        mask_actions.addWidget(self.save_ref_mask_button)
        mask_actions.addWidget(self.clear_mask_button)
        reference_layout.addLayout(mask_actions)
        self.create_ref_folders_button = QPushButton("Criar pastas das referências")
        self.create_ref_folders_button.setToolTip("Cria, dentro da própria pasta de referências, uma subpasta com o nome de cada imagem.")
        self.create_ref_folders_button.setEnabled(False)
        self.create_ref_folders_button.clicked.connect(self.create_reference_folders)
        reference_layout.addWidget(self.create_ref_folders_button)
        hint = QLabel("Máscara opcional: arraste o mouse para marcar um retângulo na cabeça/rosto. Em uma pasta, selecione a referência na lista e salve sua máscara; ela ficará ao lado da imagem. Sem máscara, a foto inteira será usada. Botão direito limpa a seleção.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #aab8c8; font-size: 9pt;")
        reference_layout.addWidget(hint)
        # O editor de referências fica oculto na janela principal e abre sob demanda.
        self.reference_group = reference_group

        source_group = QGroupBox("Rostos para aplicar")
        source_layout = QVBoxLayout(source_group)
        source_buttons = QHBoxLayout()
        self.add_sources_button = QPushButton("Adicionar fotos")
        self.add_sources_button.clicked.connect(self.add_sources)
        self.add_folder_button = QPushButton("Selecionar pasta")
        self.add_folder_button.clicked.connect(self.add_source_folder)
        self.remove_source_button = QPushButton("Remover")
        self.remove_source_button.clicked.connect(self.remove_source)
        self.clear_sources_button = QPushButton("Limpar")
        self.clear_sources_button.clicked.connect(self.clear_sources)
        source_buttons.addWidget(self.add_sources_button)
        source_buttons.addWidget(self.add_folder_button)
        source_buttons.addWidget(self.remove_source_button)
        source_buttons.addWidget(self.clear_sources_button)
        source_layout.addLayout(source_buttons)
        self.source_list = QListWidget()
        self.source_list.setMinimumHeight(105)
        source_layout.addWidget(self.source_list)
        self.source_list.currentItemChanged.connect(self.select_result)

        options_group = QGroupBox("Opções do workflow")
        options_layout = QVBoxLayout(options_group)
        self.paste_face_check = QCheckBox("Colar rosto original")
        self.paste_face_check.setChecked(self.settings.value("paste_original_face", True, type=bool))
        self.paste_face_check.setToolTip("Desmarque para manter o rosto gerado pela IA, sem colagem do rosto original.")
        self.paste_face_check.toggled.connect(
            lambda checked: self.settings.setValue("paste_original_face", checked))
        mp_row = QHBoxLayout()
        mp_row.addWidget(QLabel("Redimensionamento total (MP)"))
        self.total_mp_spin = QSpinBox()
        self.total_mp_spin.setRange(1, 16)
        self.total_mp_spin.setValue(2)
        self.total_mp_spin.setSuffix(" MP")
        mp_row.addWidget(self.total_mp_spin)
        mp_row.addSpacing(12)
        mp_row.addWidget(QLabel("Rosto (MP)"))
        self.face_mp_spin = QSpinBox()
        self.face_mp_spin.setRange(1, 16)
        self.face_mp_spin.setValue(1)
        self.face_mp_spin.setSuffix(" MP")
        mp_row.addWidget(self.face_mp_spin)
        options_layout.addLayout(mp_row)

        self.upscale_check = QCheckBox("Ativar upscale 2x")
        self.upscale_check.setChecked(
            self.settings.value("upscale_enabled", True, type=bool)
        )
        self.upscale_check.setToolTip("Ativa ou ignora a etapa de aumento de resolução 2x do workflow.")
        self.upscale_check.toggled.connect(
            lambda checked: self.settings.setValue("upscale_enabled", checked)
        )
        options_layout.addWidget(self.paste_face_check)
        options_layout.addWidget(self.upscale_check)

        lora_group = QGroupBox("LoRA (opcional)")
        lora_layout = QVBoxLayout(lora_group)
        self.lora_combo = QComboBox()
        self.lora_combo.setMinimumWidth(250)
        self.refresh_loras(self.settings.value("lora_name", ""))
        self.lora_combo.currentIndexChanged.connect(
            lambda _index: self.settings.setValue("lora_name", self.lora_combo.currentData() or "")
        )
        lora_layout.addWidget(self.lora_combo)
        lora_hint = QLabel("Arquivos encontrados em ComfyUI/models/loras. Escolha uma LoRA compatível com o modelo FLUX.2 Klein 4B usado neste workflow.")
        lora_hint.setWordWrap(True)
        lora_hint.setStyleSheet("color: #aab8c8; font-size: 9pt;")
        lora_layout.addWidget(lora_hint)

        settings_panel = QWidget()
        settings_layout = QVBoxLayout(settings_panel)
        settings_layout.setContentsMargins(4, 4, 4, 4)
        settings_layout.addWidget(options_group)
        settings_layout.addWidget(lora_group)
        comfy_group = QGroupBox("Pasta do ComfyUI")
        comfy_layout = QHBoxLayout(comfy_group)
        self.comfy_path_edit = QLineEdit(self.comfy_dir)
        self.comfy_path_edit.setReadOnly(True)
        self.comfy_path_edit.setToolTip(self.comfy_dir)
        self.comfy_browse = QPushButton("Selecionar...")
        self.comfy_browse.clicked.connect(self.select_comfy_dir)
        comfy_layout.addWidget(self.comfy_path_edit, 1)
        comfy_layout.addWidget(self.comfy_browse)
        settings_layout.addWidget(comfy_group)

        output_group = QGroupBox("Pasta de saída")
        output_layout = QHBoxLayout(output_group)
        self.output_label = QLabel(self.output_dir)
        self.output_label.setWordWrap(True)
        self.output_label.setStyleSheet("color: #aab8c8;")
        self.output_button = QPushButton("Alterar")
        self.output_button.clicked.connect(self.select_output_dir)
        output_layout.addWidget(self.output_label, 1)
        output_layout.addWidget(self.output_button)
        settings_layout.addWidget(output_group)

        prompt_group = QGroupBox("Prompt positivo")
        prompt_layout = QVBoxLayout(prompt_group)
        self.defaults_btn=QPushButton("Restaurar padrões")
        self.defaults_btn.clicked.connect(self.restore_defaults)
        options_layout.addWidget(self.defaults_btn)
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setMinimumHeight(230)
        self.prompt_edit.setMaximumHeight(320)
        prompt_layout.addWidget(self.prompt_edit)
        settings_layout.addWidget(prompt_group)
        settings_layout.addStretch(1)

        self.side_tabs = QTabWidget()
        self.side_tabs.addTab(source_group, "Rostos")
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setWidget(settings_panel)
        self.side_tabs.addTab(settings_scroll, "Config.")
        self.side_tabs.tabBar().hide()
        self.side_tabs.setMinimumWidth(330)
        left_layout.addWidget(self.side_tabs, 1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        preview_group = QGroupBox("Pré-visualização do resultado")
        preview_layout = QVBoxLayout(preview_group)
        self.preview = ClickablePreview("Cada resultado aparecerá aqui assim que sua foto terminar. O recorte ficará no canto superior esquerdo. Clique para ampliar.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(380, 420)
        self.preview.setStyleSheet("background: #101720; border: 1px solid #344354; border-radius: 8px; color: #8fa0b2;")
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.clicked.connect(self.open_preview_fullscreen)
        preview_layout.addWidget(self.preview, 1)
        self.open_output_button = QPushButton("Abrir pasta de saída")
        self.open_output_button.clicked.connect(self.open_output_dir)
        preview_layout.addWidget(self.open_output_button)
        self.reprocess_button = QPushButton("Reprocessar esta foto")
        self.reprocess_button.setEnabled(False)
        self.reprocess_button.clicked.connect(self.reprocess_selected)
        preview_layout.addWidget(self.reprocess_button)
        right_layout.addWidget(preview_group, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([740, 520])

        footer = QGridLayout()
        footer.setColumnStretch(0, 1)
        footer.setColumnStretch(2, 1)

        self.status_label = QLabel("Pronto")
        self.status_label.setStyleSheet("color: #aab8c8;")
        footer.addWidget(self.status_label, 0, 0, Qt.AlignVCenter | Qt.AlignLeft)

        self.credits_label = QLabel(
            '© 2026 <b>Criado por</b> <a style="color: #69b7e8; font-weight: 600; text-decoration: none;" href="https://www.instagram.com/leandro.update/">leandro.update</a>'
        )
        self.credits_label.setAlignment(Qt.AlignCenter)
        self.credits_label.setOpenExternalLinks(True)
        self.credits_label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.credits_label.setStyleSheet(
            "QLabel { color: #aab8c8; } "
            "QLabel a { color: #69b7e8; text-decoration: none; font-weight: 600; } "
            "QLabel a:hover { color: #9bd6ff; text-decoration: underline; }"
        )
        footer.addWidget(self.credits_label, 0, 1, Qt.AlignCenter)

        footer_actions = QWidget()
        footer_actions_layout = QHBoxLayout(footer_actions)
        footer_actions_layout.setContentsMargins(0, 0, 0, 0)
        footer_actions_layout.setSpacing(10)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("Foto atual: %p%")
        self.progress.setFixedWidth(220)
        footer_actions_layout.addWidget(self.progress)

        self.run_button = QPushButton("PROCESSAR")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.start_processing)
        self.run_button.setMinimumWidth(170)
        footer_actions_layout.addWidget(self.run_button)
        footer.addWidget(footer_actions, 0, 2, Qt.AlignVCenter | Qt.AlignRight)
        root.addLayout(footer)

    def show_side_tab(self, index):
        self.side_tabs.setCurrentIndex(index)
        self.rostos_button.setChecked(index == 0)
        self.config_button.setChecked(index == 1)

    def restore_defaults(self):
        if getattr(self,"worker",None) and self.worker.isRunning(): return
        if QMessageBox.question(self,"Restaurar padrões","Restaurar os parâmetros de geração? Fotos, pastas e prompt serão preservados.") != QMessageBox.StandardButton.Yes: return
        self.total_mp_spin.setValue(2)
        self.face_mp_spin.setValue(1)
        self.paste_face_check.setChecked(True)
        self.upscale_check.setChecked(True)
        self.lora_combo.setCurrentIndex(0)
        self.diffusion_model.setCurrentText(DEFAULT_DIFFUSION_MODEL)
        self.settings.sync()

    def refresh_klein_models(self):
        wanted=self.diffusion_model.currentText() or DEFAULT_DIFFUSION_MODEL
        self.diffusion_model.clear()
        self.diffusion_model.addItems(available_klein_models(COMFY_DIR))
        self.diffusion_model.setCurrentText(wanted)

    def on_klein_changed(self,model):
        if model: self.settings.setValue("diffusion_model",model)
        self.lora_combo.setCurrentIndex(0)

    def _load_default_prompt(self):
        try:
            with open(resource_path("Face Swap Colagem Rosto v15.json"), "r", encoding="utf-8") as handle:
                workflow = json.load(handle)
            node = next(n for n in workflow["nodes"] if n.get("id") == 273)
            self.prompt_edit.setPlainText(node["widgets_values"][0])
        except Exception:
            self.prompt_edit.setPlainText(
                "Perform one precise face replacement. Preserve the target photo, identity, "
                "lighting, expression, background and all other people."
            )

    def _set_status(self, message):
        self.status_label.setText(message)
        if getattr(self, "live_photo", None) and " | Tempo:" in message:
            self.live_status = message.split(" | Tempo:", 1)[0]
            self.refresh_live_elapsed()

    def start_live_elapsed(self, index, started):
        self.live_photo = (index, started)
        self.live_percent = 0
        self.live_status = f"Foto {index} - preparando"
        self.live_timer.start()
        self.refresh_live_elapsed()

    def stop_live_elapsed(self):
        self.live_timer.stop()
        self.live_photo = None

    def refresh_live_elapsed(self):
        if not self.live_photo:
            return
        index, started = self.live_photo
        seconds = max(0, int(time.perf_counter() - started))
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        duration = f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
        self.status_label.setText(f"{self.live_status} | Tempo: {duration}")
        if 0 < index <= len(self.active_items):
            item = self.active_items[index - 1]
            data = item.data(Qt.UserRole)
            source = data[1] if isinstance(data, (tuple, list)) else data
            item.setText(f"{Path(source).name} - {self.live_percent}% - {duration}")

    def mask_file_for_reference(self, reference_path):
        folder = os.path.join(self.reference_folder or os.path.dirname(reference_path), "Mascaras")
        return os.path.join(folder, Path(reference_path).stem + ".png")

    def open_reference_editor(self):
        if getattr(self, "reference_dialog", None) is not None:
            self.reference_dialog.exec()
            return
        dialog = QDialog(self)
        self.reference_dialog = dialog
        dialog.setWindowTitle("Editar Referências e Máscaras")
        dialog.setMinimumSize(1050, 720)
        layout = QVBoxLayout(dialog)
        top = QHBoxLayout()
        top.addWidget(self.base_button)
        top.addWidget(self.base_folder_button)
        top.addStretch(1)
        layout.addLayout(top)
        body = QHBoxLayout()
        sidebar = QVBoxLayout()
        sidebar.addWidget(QLabel("REFERÊNCIAS"))
        self.reference_list.setMinimumWidth(230)
        self.reference_list.setMaximumWidth(300)
        sidebar.addWidget(self.reference_list, 1)
        body.addLayout(sidebar)
        self.canvas.setMinimumSize(650, 500)
        body.addWidget(self.canvas, 1)
        layout.addLayout(body, 1)
        actions = QHBoxLayout()
        actions.addWidget(self.save_ref_mask_button)
        actions.addWidget(self.clear_mask_button)
        actions.addWidget(self.create_ref_folders_button)
        layout.addLayout(actions)
        hint = QLabel("Arraste sobre a cabeça/rosto para marcar a área. Salve a máscara; os arquivos serão guardados na pasta Mascaras.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        dialog.exec()

    def select_base(self):
        start_dir = self.settings.value("last_reference_dir", "")
        path, _ = QFileDialog.getOpenFileName(self, "Selecionar foto de referência", start_dir, IMAGE_FILTER)
        if not path:
            return
        self.source_list.clear()
        try:
            preview_path = convert_heic_to_png(path, os.path.join(self.reference_temp.name, uuid.uuid4().hex + ".png"))
            self.reference_folder = None
            self.reference_list.clear()
            self.reference_paths = [path]
            item = QListWidgetItem(Path(path).name)
            item.setData(Qt.UserRole, path)
            self.reference_list.addItem(item)
            self.reference_list.setCurrentRow(0)
            self.base_original_path = path
            self.base_preview_path = preview_path
            self.settings.setValue("last_reference_dir", os.path.dirname(path))
            self.folder_batch_mode = False
            self.base_folder_button.setEnabled(True)
            self.create_ref_folders_button.setEnabled(False)
            self._set_status("Foto de referência carregada. A máscara é opcional.")
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao abrir imagem", str(exc))

    def select_reference_folder(self):
        start_dir = self.settings.value("last_reference_dir", "")
        folder = QFileDialog.getExistingDirectory(self, "Selecionar pasta de referências", start_dir)
        if not folder:
            return
        refs = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif")]
        if not refs:
            QMessageBox.warning(self, "Pasta de referências", "Não encontrei imagens diretamente dentro dessa pasta.")
            return
        self.reference_folder = folder
        self.settings.setValue("last_reference_dir", folder)
        self.reference_paths = [str(p) for p in sorted(refs, key=lambda p: p.name.casefold())]
        self.reference_list.clear()
        for ref_path in self.reference_paths:
            item = QListWidgetItem(Path(ref_path).name)
            item.setData(Qt.UserRole, ref_path)
            self.reference_list.addItem(item)
        self.folder_batch_mode = True
        self.source_root = None
        self.source_list.clear()
        self.base_original_path = folder
        self.base_preview_path = None
        self.canvas.clear_image()
        self.save_ref_mask_button.setEnabled(True)
        if self.reference_list.count():
            self.reference_list.setCurrentRow(0)
        self.create_ref_folders_button.setEnabled(True)
        self._set_status(f"Pasta de referências selecionada: {len(refs)} imagem(ns). Clique em 'Criar pastas das referências' para gerar as subpastas aqui mesmo.")

    def load_selected_reference_for_mask(self, current, previous=None):
        if current is None:
            return
        path = current.data(Qt.UserRole)
        try:
            preview_path = convert_heic_to_png(path, os.path.join(self.reference_temp.name, uuid.uuid4().hex + ".png"))
            mask_path = self.mask_file_for_reference(path)
            legacy_mask_path = path + ".faceswap_mask.png"
            if not os.path.isfile(mask_path) and os.path.isfile(legacy_mask_path):
                mask_path = legacy_mask_path
            self.canvas.set_image(preview_path, mask_path if os.path.isfile(mask_path) else None)
            self.save_ref_mask_button.setEnabled(True)
            self._set_status(f"Editando máscara de: {Path(path).name}. Arraste para marcar a área que será mantida.")
        except Exception as exc:
            QMessageBox.critical(self, "Máscara da referência", str(exc))

    def save_selected_reference_mask(self):
        item = self.reference_list.currentItem()
        if item is None:
            QMessageBox.information(self, "Máscara", "Selecione uma referência na lista.")
            return
        path = item.data(Qt.UserRole)
        mask_path = self.mask_file_for_reference(path)
        legacy_mask_path = path + ".faceswap_mask.png"
        try:
            if self.canvas.has_selection():
                os.makedirs(os.path.dirname(mask_path), exist_ok=True)
                self.canvas.save_mask(mask_path)
                if os.path.isfile(legacy_mask_path):
                    os.remove(legacy_mask_path)
                self._set_status(f"Máscara salva para {Path(path).name}.")
                QMessageBox.information(self, "Máscara salva", f"A máscara foi salva na pasta Mascaras:\n{mask_path}")
            else:
                if os.path.isfile(mask_path):
                    os.remove(mask_path)
                if os.path.isfile(legacy_mask_path):
                    os.remove(legacy_mask_path)
                self._set_status(f"Máscara removida de {Path(path).name}; será usada a imagem inteira.")
                QMessageBox.information(self, "Máscara removida", "Esta referência será processada sem máscara.")
        except Exception as exc:
            QMessageBox.critical(self, "Máscara", str(exc))

    def create_reference_folders(self):
        if not self.reference_folder or not os.path.isdir(self.reference_folder):
            QMessageBox.warning(self, "Referências", "Selecione primeiro a pasta de referências.")
            return
        image_exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif")
        refs = [p for p in Path(self.reference_folder).iterdir()
                if p.is_file() and p.suffix.lower() in image_exts]
        invalid_chars = '<>:\"/\\|?*'
        created = 0
        existing = 0
        names_seen = set()
        for reference in refs:
            folder_name = reference.stem.rstrip(" .")
            for char in invalid_chars:
                folder_name = folder_name.replace(char, "_")
            if not folder_name or folder_name.casefold() in names_seen:
                continue
            names_seen.add(folder_name.casefold())
            target = os.path.join(self.reference_folder, folder_name)
            if os.path.isdir(target):
                existing += 1
            else:
                os.makedirs(target, exist_ok=True)
                created += 1
        QMessageBox.information(
            self, "Pastas das referências",
            f"Pastas criadas: {created}" + chr(10) + f"Pastas que já existiam: {existing}" + chr(10) + chr(10) + f"Local: {self.reference_folder}"
        )
        self._set_status(f"Pastas das referências prontas: {created} criada(s), {existing} já existiam.")

    def canvas_clear(self):
        self.canvas.clear_mask()
        self._set_status("Seleção manual limpa.")

    def add_sources(self):
        if self.folder_batch_mode or not self.base_preview_path:
            QMessageBox.warning(self, "Foto de referência", "Para adicionar fotos individualmente, selecione primeiro uma foto de referência individual.")
            return
        start_dir = self.settings.value("last_source_dir", "")
        paths, _ = QFileDialog.getOpenFileNames(self, "Selecionar rostos", start_dir, IMAGE_FILTER)
        if paths:
            self.settings.setValue("last_source_dir", os.path.dirname(paths[0]))
        existing = {self.source_list.item(i).data(Qt.UserRole) for i in range(self.source_list.count())}
        for path in paths:
            if path not in existing:
                item = QListWidgetItem(Path(path).name)
                item.setData(Qt.UserRole, path)
                self.source_list.addItem(item)
        self._set_status(f"{self.source_list.count()} foto(s) na fila.")

    def add_source_folder(self):
        if not self.reference_folder:
            QMessageBox.warning(self, "Referências", "Selecione primeiro a pasta de referências.")
            return
        start_dir = self.settings.value("last_source_dir", "")
        folder = QFileDialog.getExistingDirectory(self, "Selecionar pasta principal dos rostos", start_dir)
        if not folder:
            return
        self.settings.setValue("last_source_dir", folder)
        image_exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif")
        reference_map = {}
        for ref in Path(self.reference_folder).iterdir():
            if ref.is_file() and ref.suffix.lower() in image_exts:
                reference_map.setdefault(ref.stem.casefold(), []).append(str(ref))
        jobs = []
        missing = []
        for person_folder in sorted(Path(folder).iterdir(), key=lambda p: p.name.casefold()):
            if not person_folder.is_dir():
                continue
            matches = reference_map.get(person_folder.name.casefold(), [])
            if not matches:
                missing.append(person_folder.name)
                continue
            if len(matches) > 1:
                QMessageBox.warning(self, "Referência duplicada", f"Há mais de uma referência com o nome '{person_folder.name}'. Deixe apenas uma imagem com esse nome na pasta de referências.")
                return
            reference_path = matches[0]
            mask_path = self.mask_file_for_reference(reference_path)
            legacy_mask_path = reference_path + ".faceswap_mask.png"
            if not os.path.isfile(mask_path) and os.path.isfile(legacy_mask_path):
                mask_path = legacy_mask_path
            for source in sorted(person_folder.rglob("*"), key=lambda p: str(p).casefold()):
                if source.is_file() and source.suffix.lower() in image_exts:
                    jobs.append((reference_path, str(source), person_folder.name, mask_path))
        if not self.diffusion_model.currentText():
            QMessageBox.warning(self,"Modelo","Selecione a pasta correta do ComfyUI e um modelo FLUX.")
            return
        if not jobs:
            details = "Não encontrei fotos nas subpastas com referências correspondentes."
            if missing:
                details += "\nSem referência para: " + ", ".join(missing[:15])
            QMessageBox.warning(self, "Pasta de rostos", details)
            return
        self.source_root = folder
        self.settings.setValue("last_source_dir", folder)
        self.folder_batch_mode = True
        self.base_original_path = self.reference_folder
        existing = {self.source_list.item(i).data(Qt.UserRole) for i in range(self.source_list.count())}
        added = 0
        for reference_path, source_path, group_name, mask_path in jobs:
            job = (reference_path, source_path, group_name, mask_path)
            if job not in existing:
                item = QListWidgetItem(f"{group_name}  |  {Path(source_path).name}  ←  {Path(reference_path).name}")
                item.setData(Qt.UserRole, job)
                self.source_list.addItem(item)
                existing.add(job)
                added += 1
        message = f"{added} foto(s) adicionada(s), associadas automaticamente pelo nome das pastas."
        if missing:
            message += " Pastas sem referência ignoradas: " + ", ".join(missing[:10])
        self._set_status(message)

    def remove_source(self):
        row = self.source_list.currentRow()
        if row >= 0:
            self.source_list.takeItem(row)

    def clear_sources(self):
        self.source_list.clear()

    def refresh_loras(self, preferred=None):
        selected = preferred if preferred is not None else self.lora_combo.currentData()
        base = Path(COMFY_DIR) / "models" / "loras"
        names = sorted((str(x.relative_to(base)).replace(os.sep, "/") for x in base.rglob("*") if x.is_file() and x.suffix.lower() in (".safetensors", ".pt", ".ckpt")), key=str.casefold) if base.is_dir() else []
        self.lora_combo.blockSignals(True)
        self.lora_combo.clear()
        self.lora_combo.addItem("Nenhuma LoRA", "")
        for name in names:
            self.lora_combo.addItem(name, name)
        idx = self.lora_combo.findData(selected or "")
        self.lora_combo.setCurrentIndex(max(0, idx))
        self.lora_combo.blockSignals(False)
        self.settings.setValue("lora_name", self.lora_combo.currentData() or "")

    def select_comfy_dir(self):
        global COMFY_DIR, COMFY_PYTHON
        if self.worker and self.worker.isRunning():
            QMessageBox.warning(self, "ComfyUI", "Finalize o processamento antes de mudar a pasta.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Selecionar pasta do ComfyUI", self.comfy_dir)
        if not folder:
            return
        try:
            root, python = resolve_comfy_installation(folder)
        except ValueError as exc:
            QMessageBox.warning(self, "ComfyUI", str(exc))
            return
        COMFY_DIR, COMFY_PYTHON = root, python
        self.comfy_dir = root
        self.settings.setValue("comfy_dir", root)
        self.settings.sync()
        self.comfy_path_edit.setText(root)
        self.comfy_path_edit.setToolTip(root)
        self.refresh_loras()
        self.refresh_klein_models()
        self._set_status("Pasta do ComfyUI atualizada. Se outro servidor estiver aberto na porta 8188, feche-o antes de processar.")

    def select_output_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Selecionar pasta de saída", self.output_dir)
        if path:
            self.output_dir = path
            self.settings.setValue("last_output_dir", path)
            self.output_label.setText(path)

    def open_output_dir(self):
        os.makedirs(self.output_dir, exist_ok=True)
        try:
            os.startfile(self.output_dir)
        except Exception as exc:
            QMessageBox.warning(self, "Pasta de saída", str(exc))

    def select_result(self, item=None, previous=None):
        if not hasattr(self, "reprocess_button"):
            return
        output = item.data(Qt.UserRole + 1) if item else None
        valid = bool(output and os.path.isfile(output))
        busy = bool(self.worker and self.worker.isRunning())
        self.update_reprocess_button()
        if valid:
            crop = QImage()
            payload = item.data(Qt.UserRole + 2)
            if payload:
                crop.loadFromData(payload, "PNG")
            self.show_preview(output, crop_image=crop)
        else:
            self.current_preview_output = None
            self.current_preview_crop = QImage()
            self.preview.clear()
            self.preview.setText("Esta foto ainda não possui resultado.")

    def update_reprocess_button(self):
        item = self.source_list.currentItem()
        output = item.data(Qt.UserRole + 1) if item else None
        valid = bool(output and os.path.isfile(output))
        queued = item is not None and any(x is item for x in self.pending_reprocess)
        active = self.batch_busy and self.reprocess_mode and any(x is item for x in self.active_items)
        self.reprocess_button.setText("Remover da fila" if queued else ("Reprocessar no final" if self.batch_busy else "Reprocessar esta foto"))
        self.reprocess_button.setEnabled(valid and not active)

    def reprocess_selected(self):
        item = self.source_list.currentItem()
        if item is None or not item.data(Qt.UserRole + 1):
            return
        if self.batch_busy:
            if self.reprocess_mode and any(x is item for x in self.active_items):
                return
            if any(x is item for x in self.pending_reprocess):
                self.pending_reprocess = [x for x in self.pending_reprocess if x is not item]
                item.setText(item.data(Qt.UserRole + 3) or item.text())
            else:
                item.setData(Qt.UserRole + 3, item.text())
                self.pending_reprocess.append(item)
                data = item.data(Qt.UserRole)
                source = data[1] if isinstance(data, (tuple, list)) else data
                item.setText(f"↻ {Path(source).name} — reprocessar no final")
            self.update_reprocess_button()
            return
        self.start_processing(reprocess=True)

    def set_queue_busy(self, busy):
        self.batch_busy = busy
        for widget in (self.add_sources_button, self.add_folder_button,
                       self.remove_source_button, self.clear_sources_button,
                       self.edit_references_button, self.base_folder_button,
                       self.output_button, self.comfy_browse, self.run_button,
                       self.base_button):
            widget.setEnabled(not busy)
        self.update_reprocess_button()

    def start_processing(self, checked=False, reprocess=False, queued_item=None):
        if self.worker and self.worker.isRunning():
            return
        if queued_item is None and self.batch_busy:
            return
        if self.folder_batch_mode:
            if not self.reference_folder or not os.path.isdir(self.reference_folder):
                QMessageBox.warning(self, "Referências", "Selecione a pasta de referências.")
                return
        elif not self.base_original_path or not self.base_preview_path:
            QMessageBox.warning(self, "Foto de referência", "Selecione a foto de referência primeiro.")
            return
        self.reprocess_mode = reprocess
        self.active_items = [queued_item if queued_item is not None else self.source_list.currentItem()] if reprocess else [self.source_list.item(i) for i in range(self.source_list.count())]
        jobs = []
        for item in self.active_items:
            if item is None:
                continue
            value = item.data(Qt.UserRole)
            if isinstance(value, (tuple, list)) and len(value) >= 3:
                jobs.append(tuple(value))
            else:
                jobs.append((self.base_preview_path, value, ""))
        if not jobs:
            QMessageBox.warning(self, "Rostos", "Adicione fotos ou selecione a pasta principal dos rostos.")
            return

        # O recorte manual só é aplicado no modo de referência única.
        if self.folder_batch_mode:
            any_reference_mask = any(len(job) >= 4 and job[3] and os.path.isfile(job[3]) for job in jobs)
            use_crop = any_reference_mask
        else:
            use_crop = self.canvas.has_selection()
        if not use_crop:
            self._set_status("Nenhuma máscara salva/selecionada: será usada a foto inteira como referência.")

        temp_dir = tempfile.mkdtemp(prefix="faceswap_app_")
        masked_path = os.path.join(temp_dir, "referencia_mascarada.png")
        try:
            if use_crop and not self.folder_batch_mode:
                self.canvas.save_masked_reference(masked_path)
            base_for_worker = self.base_preview_path
            self.worker = ComfyWorker(
                base_for_worker, masked_path, jobs, self.output_dir,
                use_crop, True,
                self.prompt_edit.toPlainText().strip(), temp_dir,
                self.total_mp_spin.value(), self.face_mp_spin.value(),
                self.lora_combo.currentData() or None,
                self.upscale_check.isChecked(), self
            )
            self.worker.paste_original_face = self.paste_face_check.isChecked()
            self.worker.diffusion_model=self.diffusion_model.currentText() or DEFAULT_DIFFUSION_MODEL
            if reprocess:
                self.worker.replace_target = self.active_items[0].data(Qt.UserRole + 1)
            self.set_queue_busy(True)
            self.worker.progress.connect(self._set_status)
            self.worker.photo_started.connect(self.start_live_elapsed)
            self.worker.photo_progress.connect(self.update_photo_progress)
            self.worker.photo_completed.connect(self.photo_processing_completed)
            self.worker.completed.connect(self.processing_completed)
            self.worker.failed.connect(self.processing_failed)
            self.worker.finished.connect(self.advance_reprocess_queue)
            self.run_button.setEnabled(False)
            self.base_button.setEnabled(False)
            self.add_sources_button.setEnabled(False)
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
            self.progress.setFormat("Foto atual: %p%")
            self.settings.setValue("last_output_dir", self.output_dir)
            self.connection_label.setText("ComfyUI: conectando...")
            self.processing_started_at = time.perf_counter()
            if queued_item is None:
                self.batch_error = False
                self.batch_count = 0
                self.batch_reprocessed = 0
                self.batch_started = self.processing_started_at
            self.worker.start()
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            self.batch_error = True
            self.clear_pending_reprocess()
            self.set_queue_busy(False)
            QMessageBox.critical(self, "Erro", str(exc))

    def update_photo_progress(self, index, total, percent, message):
        self.live_percent = percent
        if percent >= 100:
            self.stop_live_elapsed()
        self.progress.setRange(0, 100)
        self.progress.setValue(max(0, min(100, percent)))
        self.progress.setFormat(f"Foto {index}/{total}: %p%")
        self._set_status(message)
        if 0 < index <= len(self.active_items):
            item = self.active_items[index - 1]
            data = item.data(Qt.UserRole)
            source_path = data[1] if isinstance(data, (tuple, list)) else data
            timer_text = message.split("Tempo:", 1)[1].strip() if "Tempo:" in message else "calculando..."
            item.setText(f"⏳ {Path(source_path).name} — {percent}% — {timer_text}")

    def photo_processing_completed(self, index, source_path, output_path, crop_image, duration):
        self.stop_live_elapsed()
        if 0 <= index < len(self.active_items):
            item = self.active_items[index]
            label = f"✓ {Path(source_path).name} — {duration}"
            item.setData(Qt.UserRole + 3, label)
            item.setText(label if not any(x is item for x in self.pending_reprocess) else f"↻ {Path(source_path).name} — reprocessar no final")
            item.setData(Qt.UserRole + 1, output_path)
            from PySide6.QtCore import QByteArray, QBuffer, QIODevice
            payload = QByteArray()
            if not crop_image.isNull():
                bounded = crop_image.scaled(1024, 1024, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                buffer = QBuffer(payload)
                buffer.open(QIODevice.WriteOnly)
                bounded.save(buffer, "PNG")
                buffer.close()
            item.setData(Qt.UserRole + 2, payload)
            if self.source_list.currentItem() is None:
                self.source_list.setCurrentItem(item)
            if self.source_list.currentItem() == item:
                self.show_preview(output_path, crop_image=crop_image)
        if output_path not in self.last_outputs:
            self.last_outputs.append(output_path)
        self.update_reprocess_button()
        self._set_status(f"Foto {index + 1} finalizada: {Path(output_path).name} | Tempo: {duration}")

    def processing_completed(self, paths):
        self.last_outputs = list(dict.fromkeys(self.last_outputs + paths))
        if self.reprocess_mode:
            self.batch_reprocessed += len(paths)
        else:
            self.batch_count += len(paths)

    def clear_pending_reprocess(self):
        for item in self.pending_reprocess:
            label = item.data(Qt.UserRole + 3)
            if label:
                item.setText(label)
        self.pending_reprocess.clear()

    def advance_reprocess_queue(self):
        self.stop_live_elapsed()
        # QThread.finished occurs after worker cleanup, not merely after the result signal.
        if self.batch_error:
            self.clear_pending_reprocess()
            self.active_items = []
            self.set_queue_busy(False)
            return
        if self.pending_reprocess:
            item = self.pending_reprocess.pop(0)
            self._set_status(f"Reprocessando foto marcada. Restantes: {len(self.pending_reprocess)}")
            self.start_processing(reprocess=True, queued_item=item)
            return
        elapsed = int(time.perf_counter() - self.batch_started) if self.batch_started else 0
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        duration = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        self.progress.setValue(100)
        self.progress.setFormat("Todas as fotos concluídas")
        self.connection_label.setText("ComfyUI: conectado")
        self.active_items = []
        self.set_queue_busy(False)
        self._set_status(f"Concluído: {self.batch_count} fotos, {self.batch_reprocessed} reprocessadas. Tempo total: {duration}.")
        self.processing_started_at = None

    def processing_failed(self, message):
        self.stop_live_elapsed()
        self.batch_error = True
        for item in self.active_items:
            if item.data(Qt.UserRole + 1) and item.data(Qt.UserRole + 3):
                item.setText(item.data(Qt.UserRole + 3))
        self.progress.setValue(0)
        self.progress.setFormat("Processamento interrompido")
        self.connection_label.setText("ComfyUI: verificar conexão")
        self._set_status("O processamento encontrou um erro. Os resultados anteriores foram preservados.")
        QMessageBox.critical(self, "Erro no processamento", message)

    def show_preview(self, path, source_path=None, crop_image=None):
        self.current_preview_output = path
        if crop_image is not None:
            self.current_preview_crop = crop_image
        result = QPixmap(path)
        if result.isNull():
            self.preview.setText(f"Resultado salvo em:\n{path}")
            return

        size = self.preview.size()
        if size.width() < 20 or size.height() < 20:
            return
        canvas = QPixmap(size)
        canvas.fill(QColor("#101720"))
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        fitted = result.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = (size.width() - fitted.width()) // 2
        y = (size.height() - fitted.height()) // 2
        painter.drawPixmap(x, y, fitted)

        # Miniatura da imagem intermediária recortada pelo workflow.
        if not self.current_preview_crop.isNull():
            cropped = QPixmap.fromImage(self.current_preview_crop)
            thumb_w = max(130, min(230, size.width() // 3))
            thumb_h = max(110, min(210, size.height() // 3))
            thumb = cropped.scaled(thumb_w, thumb_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.fillRect(8, 8, thumb.width() + 12, thumb.height() + 34, QColor(0, 0, 0, 205))
            painter.drawPixmap(14, 14, thumb)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.drawText(14, 14 + thumb.height() + 19, "RECORTE")
            painter.setPen(QPen(QColor("#e8edf4"), 2))
            painter.drawRect(13, 13, thumb.width() + 1, thumb.height() + 1)
        painter.end()
        self.preview.setPixmap(canvas)

    def open_preview_fullscreen(self):
        if not self.current_preview_output or not os.path.isfile(self.current_preview_output):
            return
        result = QPixmap(self.current_preview_output)
        if result.isNull():
            return
        dialog = ImagePreviewDialog(result, self.current_preview_crop, self)
        dialog.showMaximized()
        dialog.exec()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self._set_status("Aguarde a conclusão da foto atual antes de fechar.")
            event.ignore()
            return
        self.reference_temp.cleanup()
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.current_preview_output:
            self.show_preview(self.current_preview_output, crop_image=self.current_preview_crop)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource_path("app.png")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
