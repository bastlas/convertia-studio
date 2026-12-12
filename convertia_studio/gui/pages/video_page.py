"""Page « Vidéo » : découpe, recadrage, compression et conversion."""

from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox,
                               QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QSizePolicy, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

from ... import batch
from ...paths import same_path
from ...image import engine as image_engine
from ...video import engine, formats
from ...profiles import ProfileStore
from .. import theme, widgets
from ..confirm_dialog import ConfirmDialog
from ..gpu_benchmark import BenchmarkDialog
from ..grab_frame_dialog import GrabFrameDialog
from ..profile_bar import ProfileBar
from ..track_dialog import TrackDialog
from ..worker import (HardwareProbeWorker, VideoBenchmarkWorker,
                      VideoConvertWorker, VideoDescribeWorker,
                      VideoEstimateWorker, VideoThumbWorker)

FILE_FILTER = (
    "Vidéos (*.mp4 *.m4v *.mkv *.webm *.mov *.avi *.wmv *.flv *.mpg *.mpeg "
    "*.ts *.m2ts *.3gp *.ogv);;Tous les fichiers (*)"
)

SIZE_PRESETS = (
    ("Originale", None),
    ("HD", (1280, 720)),
    ("Full HD", (1920, 1080)),
    ("2K", (2560, 1440)),
    ("Ultra HD", (3840, 2160)),
    ("8K", (7680, 4320)),
    ("Portrait", (1080, 1920)),
    ("Carré", (1080, 1080)),
)
CUSTOM_SIZE = "custom"

ANGLES = (("Aucune", 0), ("90° horaire", 90), ("180°", 180),
          ("90° antihoraire", 270))

SPEEDS = (("0,5×", 0.5), ("1×", 1.0), ("1,5×", 1.5), ("2×", 2.0))

FPS_CHOICES = (("Originale", None), ("24", 24), ("25", 25), ("30", 30),
               ("50", 50), ("60", 60))


class VideoSourceCard(QFrame):
    """Carte affichant la vidéo chargée."""

    changeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.glyph = widgets.GlyphWidget("video", theme.COLORS["magenta"], 24)
        top.addWidget(self.glyph, 0, Qt.AlignmentFlag.AlignVCenter)
        text_column = QVBoxLayout()
        text_column.setSpacing(1)
        self.title = QLabel("—")
        self.title.setObjectName("H2")
        self.path = QLabel("")
        self.path.setObjectName("Mono")
        text_column.addWidget(self.title)
        text_column.addWidget(self.path)
        top.addLayout(text_column, 1)
        self.kind_pill = widgets.Pill("VIDÉO", theme.COLORS["magenta"])
        top.addWidget(self.kind_pill, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        self.details = QLabel("")
        self.details.setObjectName("Faint")
        self.details.setWordWrap(True)
        self.details.setSizePolicy(QSizePolicy.Policy.Preferred,
                                   QSizePolicy.Policy.Maximum)
        layout.addWidget(self.details)

        bottom = QHBoxLayout()
        self.change = widgets.small_ghost("Changer de vidéo", "folder")
        self.change.clicked.connect(self.changeRequested)
        bottom.addWidget(self.change)
        self.meta = QLabel("")
        self.meta.setObjectName("Faint")
        bottom.addWidget(self.meta, 1, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(bottom)

    def set_source(self, info):
        self.title.setText(info.title)
        self.path.setText(widgets.elide(info.path, 66))
        self.details.setText("\n".join(info.details[:3]))
        self.setToolTip("\n".join(info.details))
        self.meta.setText("%s · %s · %s" % (info.dimensions,
                                            info.duration_label,
                                            info.size_label))

    def clear(self):
        self.title.setText("—")
        self.path.setText("")
        self.details.setText("")
        self.meta.setText("")


class VideoPage(QWidget):
    """Page principale : préparer et convertir une vidéo."""

    statusMessage = Signal(str)
    folderDropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._info = None
        self._pending_path = None
        self._format_key = "mp4"
        self._busy = False
        self._estimate = None
        self._last_auto_output = ""
        self._loading = False
        self._last_target = (0, 0)
        self._shutting_down = False

        self._describe_worker = None
        self._convert_worker = None
        self._thumb_worker = None
        self._thumb_pending = False
        self._thumb_token = 0
        self._estimate_worker = None
        self._estimate_pending = False
        self._estimate_token = 0
        self._encoders_checked = False
        self._playing = False
        self._gpu_encoders = ()
        self._gpu_worker = None
        self._gpu_requested = False
        self._benchmark_worker = None
        self._benchmarking = False
        self._audio_tracks = None
        self._subtitle_tracks = ()
        self._active_profile = None
        self._qsettings = QSettings()

        self.setAcceptDrops(True)
        self._build()

        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.setInterval(260)
        self._thumb_timer.timeout.connect(self._start_thumbnail)

        self._play_timer = QTimer(self)
        self._play_timer.setInterval(500)
        self._play_timer.timeout.connect(self._play_tick)

        self._estimate_timer = QTimer(self)
        self._estimate_timer.setSingleShot(True)
        self._estimate_timer.setInterval(850)
        self._estimate_timer.timeout.connect(self._start_estimate)

        self._set_note("Déposez une vidéo pour commencer.")
        self._refresh_controls()

    # -- construction ---------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 18)
        root.setSpacing(16)
        root.addLayout(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(self._build_left(), 6)
        body.addWidget(self._build_right(), 4)
        root.addLayout(body, 1)

    def _build_header(self):
        header = QHBoxLayout()
        header.setSpacing(14)
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel("Vidéo")
        title.setObjectName("H1")
        subtitle = QLabel("Découper, recadrer, compresser et convertir vos "
                          "vidéos — avec aperçu, vignette et poids estimé.")
        subtitle.setObjectName("Muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        header.addWidget(widgets.Pill("FFMPEG", theme.COLORS["green"]), 0,
                         Qt.AlignmentFlag.AlignTop)
        return header

    def _build_left(self):
        column = QVBoxLayout()
        column.setSpacing(12)

        self.source_stack = QStackedWidget()
        self.drop_zone = widgets.DropZone(
            glyph="video", title="Déposez une vidéo ici",
            subtitle="MP4, MKV, WebM, MOV, AVI… — ou cliquez pour parcourir")
        self.drop_zone.clicked.connect(self.browse)
        self.drop_zone.fileDropped.connect(self.load_source)
        self.drop_zone.folderDropped.connect(self.folderDropped.emit)
        self.source_card = VideoSourceCard()
        self.source_card.changeRequested.connect(self.browse)
        self.source_stack.addWidget(self.drop_zone)
        self.source_stack.addWidget(self.source_card)
        column.addWidget(self.source_stack, 0)

        preview_card = widgets.Card(padding=14, spacing=8)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(widgets.SectionLabel("Aperçu"))
        self.preview_time = QLabel("—")
        self.preview_time.setObjectName("Faint")
        head.addWidget(self.preview_time)
        head.addStretch(1)
        self.grab_button = widgets.small_ghost("Extraire l'image", "image")
        self.grab_button.setToolTip("Enregistrer l'image affichée en PNG")
        self.grab_button.clicked.connect(self._grab_frame)
        head.addWidget(self.grab_button)
        preview_card.add_layout(head)

        self.preview = widgets.PreviewPane()
        self.preview.setMinimumHeight(120)
        self.preview.set_empty("Déposez une vidéo pour voir une image.")
        preview_card.body().addWidget(self.preview, 1)

        transport = QHBoxLayout()
        transport.setSpacing(6)
        self.play_button = widgets.small_ghost("Lire", "video")
        self.play_button.setCheckable(True)
        self.play_button.setToolTip("Lire ou arrêter l'aperçu")
        self.play_button.toggled.connect(self._toggle_playback)
        transport.addWidget(self.play_button)
        self.back5_button = widgets.small_ghost("−5 s")
        self.back5_button.clicked.connect(lambda: self._seek_relative(-5))
        transport.addWidget(self.back5_button)
        self.back1_button = widgets.small_ghost("−1 s")
        self.back1_button.clicked.connect(lambda: self._seek_relative(-1))
        transport.addWidget(self.back1_button)
        self.forward1_button = widgets.small_ghost("+1 s")
        self.forward1_button.clicked.connect(lambda: self._seek_relative(1))
        transport.addWidget(self.forward1_button)
        self.forward5_button = widgets.small_ghost("+5 s")
        self.forward5_button.clicked.connect(lambda: self._seek_relative(5))
        transport.addWidget(self.forward5_button)
        transport.addStretch(1)
        preview_card.add_layout(transport)

        scrub = QHBoxLayout()
        scrub.setSpacing(8)
        self.scrub_slider = QSlider(Qt.Orientation.Horizontal)
        self.scrub_slider.setRange(0, 999)
        self.scrub_slider.setValue(0)
        self.scrub_slider.valueChanged.connect(self._scrub_changed)
        scrub.addWidget(self.scrub_slider, 1)
        self.scrub_time = QLabel("—")
        self.scrub_time.setObjectName("Mono")
        self.scrub_time.setMinimumWidth(92)
        self.scrub_time.setAlignment(Qt.AlignmentFlag.AlignRight |
                                     Qt.AlignmentFlag.AlignVCenter)
        scrub.addWidget(self.scrub_time)
        preview_card.add_layout(scrub)

        trim = QHBoxLayout()
        trim.setSpacing(6)
        caption = QLabel("DÉCOUPE")
        caption.setObjectName("SectionLabel")
        caption.setFixedWidth(58)
        trim.addWidget(caption)
        self.start_spin = self._time_spin()
        self.end_spin = self._time_spin()
        self.start_spin.valueChanged.connect(self._trim_changed)
        self.end_spin.valueChanged.connect(self._trim_changed)
        trim.addWidget(self.start_spin, 1)
        arrow = QLabel("→")
        arrow.setObjectName("Faint")
        trim.addWidget(arrow)
        trim.addWidget(self.end_spin, 1)
        self.start_here = widgets.small_ghost("Début ici")
        self.start_here.setToolTip("Utiliser la position de l'aperçu comme début")
        self.start_here.clicked.connect(lambda: self._set_trim_edge("start"))
        trim.addWidget(self.start_here)
        self.end_here = widgets.small_ghost("Fin ici")
        self.end_here.setToolTip("Utiliser la position de l'aperçu comme fin")
        self.end_here.clicked.connect(lambda: self._set_trim_edge("end"))
        trim.addWidget(self.end_here)
        preview_card.add_layout(trim)
        column.addWidget(preview_card, 1)

        column.addWidget(widgets.SectionLabel("Format de sortie"))
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._format_group = QButtonGroup(self)
        self._format_group.setExclusive(True)
        self._format_cards = {}
        for index, video_format in enumerate(formats.FORMATS):
            card = widgets.FormatCard(video_format)
            card.setMinimumHeight(76)
            card.setMaximumHeight(76)
            card.setChecked(video_format.key == self._format_key)
            card.clicked.connect(
                lambda _checked=False, key=video_format.key: self.set_format(key))
            self._format_group.addButton(card)
            self._format_cards[video_format.key] = card
            grid.addWidget(card, index // 3, index % 3)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        column.addWidget(grid_host, 0)

        self.format_hint = QLabel("")
        self.format_hint.setObjectName("Faint")
        self.format_hint.setWordWrap(True)
        column.addWidget(self.format_hint)
        self._update_format_hint()
        return column

    def _time_spin(self):
        spin = QDoubleSpinBox()
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setRange(0.0, 359999.0)
        spin.setSuffix(" s")
        spin.setKeyboardTracking(False)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.setFixedWidth(92)
        return spin

    def _build_right(self):
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)

        settings = widgets.Card(padding=12, spacing=6)
        settings.body().addWidget(widgets.SectionLabel("Encodage"))
        self.profile_bar = ProfileBar(
            "video", ProfileStore(), self.export_profile, self.apply_profile)
        settings.add(self.profile_bar)

        self.crf_slider = QSlider(Qt.Orientation.Horizontal)
        self.crf_slider.setValue(23)
        self.crf_slider.valueChanged.connect(self._crf_changed)
        self.crf_value = QLabel("CRF 23")
        self.crf_value.setObjectName("Mono")
        self.crf_value.setMinimumWidth(72)
        self.crf_value.setAlignment(Qt.AlignmentFlag.AlignRight |
                                    Qt.AlignmentFlag.AlignVCenter)
        self.crf_slider.setToolTip("Plus le CRF est bas, meilleure est la "
                                   "qualité et plus le fichier est lourd.")
        settings.add_layout(self._row("Qualité", self.crf_slider,
                                      self.crf_value))

        self.speed_combo = QComboBox()
        for key, (label, _preset, _cpu) in engine.SPEED_PRESETS.items():
            self.speed_combo.addItem(label, key)
        self.speed_combo.setCurrentIndex(
            max(0, self.speed_combo.findData("balanced")))
        self.speed_combo.currentIndexChanged.connect(self._speed_changed)
        settings.add_layout(self._row("Vitesse", self.speed_combo))

        self.size_combo = QComboBox()
        for label, value in SIZE_PRESETS:
            self.size_combo.addItem(label, value)
        self.size_combo.addItem("Personnalisé…", CUSTOM_SIZE)
        self.size_combo.setMinimumContentsLength(6)
        self.size_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.size_combo.setMinimumWidth(108)
        self.size_combo.setToolTip(
            "Cadre de sortie : l'image est ajustée avec des bandes noires, "
            "ou rognée si « Remplir » est coché.")
        self.size_combo.currentIndexChanged.connect(self._size_mode_changed)
        self.size_result = QLabel("—")
        self.size_result.setObjectName("Mono")
        self.size_result.setMinimumWidth(86)
        self.size_result.setAlignment(Qt.AlignmentFlag.AlignRight |
                                      Qt.AlignmentFlag.AlignVCenter)
        settings.add_layout(self._row("Taille :", self.size_combo,
                                      self.size_result))

        self.width_spin = self._dimension_spin()
        self.height_spin = self._dimension_spin()
        self.width_spin.valueChanged.connect(self._width_changed)
        self.height_spin.valueChanged.connect(self._height_changed)
        self.lock_ratio = QCheckBox("Lier")
        self.lock_ratio.setChecked(True)
        cross = QLabel("×")
        cross.setObjectName("Faint")
        custom_layout = QHBoxLayout()
        custom_layout.setContentsMargins(12, 0, 0, 0)
        custom_layout.setSpacing(6)
        custom_layout.addWidget(self.width_spin, 1)
        custom_layout.addWidget(cross, 0)
        custom_layout.addWidget(self.height_spin, 1)
        custom_layout.addWidget(self.lock_ratio, 0)
        self.custom_dims = QWidget()
        self.custom_dims.setLayout(custom_layout)
        self.custom_dims.setVisible(False)
        settings.add(self.custom_dims)

        self.fill_check = QCheckBox("Remplir le cadre (rogner les bords)")
        self.fill_check.setToolTip(
            "Décoché : image entière avec des bandes noires. Coché : "
            "l'image remplit le cadre et les bords sont rognés.")
        self.fill_check.setVisible(False)
        self.fill_check.stateChanged.connect(self._settings_changed)
        settings.add(self.fill_check)

        self.fps_combo = QComboBox()
        for label, value in FPS_CHOICES:
            self.fps_combo.addItem(label, value)
        self.fps_combo.currentIndexChanged.connect(self._settings_changed)
        settings.add_layout(self._row("Images/s", self.fps_combo))

        self.angle_combo = QComboBox()
        for label, value in ANGLES:
            self.angle_combo.addItem(label, value)
        self.angle_combo.currentIndexChanged.connect(self._rotation_changed)
        self.speed_factor_combo = QComboBox()
        for label, value in SPEEDS:
            self.speed_factor_combo.addItem(label, value)
        self.speed_factor_combo.currentIndexChanged.connect(self._speed_factor_changed)
        settings.add_layout(self._row("Rotation", self.angle_combo,
                                      self.speed_factor_combo))

        self.audio_combo = QComboBox()
        self.audio_combo.currentIndexChanged.connect(self._settings_changed)
        settings.add_layout(self._row("Audio", self.audio_combo))

        self.track_button = widgets.small_ghost(
            "Pistes audio / sous-titres…", "audio")
        self.track_button.setToolTip(
            "Choisir les pistes audio et les sous-titres à conserver.")
        self.track_button.clicked.connect(self._choose_tracks)
        settings.add(self.track_button)
        self.track_summary = QLabel("")
        self.track_summary.setObjectName("Faint")
        self.track_summary.setWordWrap(True)
        settings.add(self.track_summary)

        self.gpu_combo = QComboBox()
        self.gpu_combo.addItem("Processeur (CPU)", "off")
        self.gpu_combo.addItem("Détection…", None)
        self.gpu_combo.model().item(1).setEnabled(False)
        self.gpu_combo.setEnabled(False)
        self.gpu_combo.setToolTip(
            "Encodeur H.265 matériel. La détection teste réellement chaque "
            "backend ; en cas d'échec, le processeur prend le relais.")
        self.gpu_combo.currentIndexChanged.connect(self._gpu_changed)
        settings.add_layout(self._row("Accél.", self.gpu_combo))
        self.gpu_note = QLabel("")
        self.gpu_note.setObjectName("Faint")
        self.gpu_note.setWordWrap(True)
        self.gpu_note.setVisible(False)
        settings.add(self.gpu_note)
        self.benchmark_button = widgets.small_ghost("Benchmark CPU/GPU",
                                                    "spark")
        self.benchmark_button.setToolTip(
            "Encode un court extrait avec le processeur et chaque encodeur "
            "matériel détecté, puis compare temps et poids.")
        self.benchmark_button.clicked.connect(self._run_benchmark)
        settings.add(self.benchmark_button)

        self.copy_check = QCheckBox("Copie rapide — sans réencodage")
        self.copy_check.setToolTip(
            "Copie les flux vidéo et audio tels quels dans le nouveau "
            "conteneur : conversion quasi instantanée et qualité intacte. "
            "Nécessite un codec compatible avec le format choisi ; les "
            "réglages de qualité, taille, cadence, rotation et vitesse sont "
            "alors ignorés.")
        self.copy_check.stateChanged.connect(self._copy_changed)
        settings.add(self.copy_check)
        self.copy_note = QLabel("")
        self.copy_note.setObjectName("Faint")
        self.copy_note.setWordWrap(True)
        self.copy_note.setVisible(False)
        settings.add(self.copy_note)
        self.metadata_check = QCheckBox(
            "Conserver les métadonnées et les chapitres")
        self.metadata_check.setChecked(True)
        self.metadata_check.setToolTip(
            "Recopie les tags du conteneur (titre, date, appareil…) et les "
            "chapitres. La copie de flux les conserve aussi.")
        self.metadata_check.stateChanged.connect(self._settings_changed)
        settings.add(self.metadata_check)
        column.addWidget(settings)

        output = widgets.Card(padding=12, spacing=6)
        output.body().addWidget(widgets.SectionLabel("Sortie et conversion"))
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("chemin du fichier à créer")
        self.output_edit.textChanged.connect(lambda _text: self._refresh_controls())
        output.add(self.output_edit)

        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        self.browse_output = widgets.small_ghost("Choisir…", "folder")
        self.browse_output.clicked.connect(self._browse_output)
        output_row.addWidget(self.browse_output)
        self.open_output = widgets.small_ghost("Ouvrir", "folder")
        self.open_output.setToolTip("Ouvrir le dossier de sortie")
        self.open_output.clicked.connect(self._open_output_folder)
        output_row.addWidget(self.open_output)
        output_row.addStretch(1)
        self.delta_pill = widgets.Pill("—", theme.COLORS["text_faint"])
        output_row.addWidget(self.delta_pill)
        output.add_layout(output_row)

        self.compare_bars = widgets.CompareBars()
        self.compare_bars.setToolTip(
            "Estimation affinée par un court encodage après chaque réglage.")
        output.add(self.compare_bars)

        self.convert_button = widgets.NeonButton("Convertir la vidéo",
                                                 icon_kind="spark")
        self.convert_button.clicked.connect(self.start_conversion)
        output.add(self.convert_button)
        self.cancel_button = widgets.small_ghost("Annuler")
        self.cancel_button.clicked.connect(self._cancel_conversion)
        self.cancel_button.setVisible(False)
        output.add(self.cancel_button)
        self.progress = widgets.GradientProgress()
        output.add(self.progress)
        self.status = QLabel("En attente d'une vidéo")
        self.status.setObjectName("Faint")
        self.status.setWordWrap(True)
        output.add(self.status)
        self.note = QLabel("")
        self.note.setObjectName("Faint")
        self.note.setWordWrap(True)
        self.note.setMaximumHeight(26)
        output.add(self.note)
        column.addWidget(output)

        column.addStretch(1)
        return widgets.scroll_column(content)

    def _dimension_spin(self):
        spin = QDoubleSpinBox()
        spin.setDecimals(0)
        spin.setSingleStep(2)
        spin.setRange(16, 16384)
        spin.setKeyboardTracking(False)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Fixed)
        spin.setMinimumWidth(56)
        return spin

    def _row(self, caption, *items):
        row = QHBoxLayout()
        row.setSpacing(6)
        label = QLabel(caption.upper())
        label.setObjectName("SectionLabel")
        label.setFixedWidth(70)
        row.addWidget(label)
        for item in items:
            if isinstance(item, (QComboBox, QSlider, QDoubleSpinBox)):
                if isinstance(item, QComboBox):
                    item.setSizePolicy(QSizePolicy.Policy.Ignored,
                                       QSizePolicy.Policy.Fixed)
                    item.setMinimumWidth(88)
                row.addWidget(item, 1)
            else:
                row.addWidget(item, 0)
        return row

    # -- état -----------------------------------------------------------
    def _size_mode(self):
        data = self.size_combo.currentData()
        if data == CUSTOM_SIZE:
            return "custom"
        if data is None:
            return "original"
        return "preset"

    def _base_output_size(self):
        if not self._info:
            return 1920, 1080
        width, height = self._info.width, self._info.height
        if int(self.angle_combo.currentData() or 0) % 180 == 90:
            width, height = height, width
        return width, height

    def _frame_size(self):
        """Cadre demandé (None, None si taille d'origine)."""
        mode = self._size_mode()
        if mode == "original":
            return None, None
        if mode == "preset":
            return self.size_combo.currentData()
        return (int(self.width_spin.value()), int(self.height_spin.value()))

    def batch_template(self):
        """Encodage actuel, sans découpe ni redimensionnement de l'aperçu."""
        data = self.audio_combo.currentData()
        audio_mode, audio_bitrate = data or ("auto", None)
        video_format = formats.get_format(self._format_key)
        settings = engine.VideoSettings(
            crf=self.crf_slider.value(),
            speed=self.speed_combo.currentData() or "balanced",
            audio_mode=audio_mode, audio_bitrate=audio_bitrate,
            audio_tracks=self._audio_tracks,
            subtitle_tracks=self._subtitle_tracks,
            gpu=(self.gpu_combo.currentData() or "off")
            if engine.hardware_codec(self._format_key) else "off",
            metadata=self.metadata_check.isChecked())
        audio_label = self.audio_combo.currentText()
        if not audio_label:
            codec = "Opus" if video_format.audio_codec == "libopus" else "AAC"
            audio_label = "%s %s kb/s" % (
                codec, str(video_format.default_audio_bitrate).rstrip("k"))
        summary = "Page Vidéo · CRF %d · %s · %s" % (
            settings.crf, self.speed_combo.currentText(), audio_label)
        if self.copy_check.isChecked():
            summary += " · copie rapide réservée au fichier seul"
        elif settings.gpu != "off":
            summary += " · " + self.gpu_combo.currentText()
        if not settings.metadata:
            summary += " · sans métadonnées"
        if self._info is not None:
            audio = len(self._selected_audio())
            subs = len(self._subtitle_tracks)
            if audio != 1 or subs:
                summary += " · %d audio / %d sous-titres" % (audio, subs)
        return batch.BatchTemplate("video", self._format_key, summary, settings)

    def export_profile(self):
        data = self.audio_combo.currentData() or ("auto", None)
        return {
            "format": self._format_key,
            "crf": self.crf_slider.value(),
            "speed": self.speed_combo.currentData() or "balanced",
            "size_index": self.size_combo.currentIndex(),
            "fill": self.fill_check.isChecked(),
            "fps_index": self.fps_combo.currentIndex(),
            "angle_index": self.angle_combo.currentIndex(),
            "speed_factor_index": self.speed_factor_combo.currentIndex(),
            "audio_mode": data[0],
            "audio_bitrate": data[1],
            "metadata": self.metadata_check.isChecked(),
        }

    def apply_profile(self, profile):
        if profile is None:
            self._active_profile = None
            return
        if not isinstance(profile, dict):
            return
        self._active_profile = dict(profile)
        key = profile.get("format")
        if key in formats.FORMAT_KEYS and engine.format_supported(key):
            self.set_format(key)
        controls = (self.crf_slider, self.speed_combo, self.size_combo,
                    self.fill_check, self.fps_combo, self.angle_combo,
                    self.speed_factor_combo, self.audio_combo,
                    self.metadata_check)
        for control in controls:
            control.blockSignals(True)
        crf = profile.get("crf")
        if isinstance(crf, int):
            self.crf_slider.setValue(max(self.crf_slider.minimum(),
                                         min(self.crf_slider.maximum(), crf)))
        speed = self.speed_combo.findData(profile.get("speed"))
        if speed >= 0:
            self.speed_combo.setCurrentIndex(speed)
        size = profile.get("size_index")
        if (isinstance(size, int) and 0 <= size < self.size_combo.count()
                and self.size_combo.itemData(size) != CUSTOM_SIZE):
            self.size_combo.setCurrentIndex(size)
        self.fill_check.setChecked(bool(profile.get("fill", False)))
        for combo, field in ((self.fps_combo, "fps_index"),
                             (self.angle_combo, "angle_index"),
                             (self.speed_factor_combo,
                              "speed_factor_index")):
            index = profile.get(field)
            if isinstance(index, int) and 0 <= index < combo.count():
                combo.setCurrentIndex(index)
        mode = profile.get("audio_mode") or "auto"
        bitrate = profile.get("audio_bitrate")
        index = self._audio_index(mode, bitrate)
        if index < 0 and mode == "copy":
            index = self._audio_index("auto", bitrate)
        if index >= 0:
            self.audio_combo.setCurrentIndex(index)
        self.metadata_check.setChecked(bool(profile.get("metadata", True)))
        for control in controls:
            control.blockSignals(False)
        self._update_quality_label()
        self._size_mode_changed()
        self._refresh_controls()
        self._settings_changed()

    def _settings(self):
        width, height = self._frame_size()
        audio_mode, audio_bitrate = self.audio_combo.currentData() or (
            "auto", None)
        end = None
        if self._info and self._info.duration:
            value = float(self.end_spin.value())
            if value < self._info.duration - 0.05:
                end = value
        return engine.VideoSettings(
            crf=self.crf_slider.value(),
            speed=self.speed_combo.currentData() or "balanced",
            width=width, height=height, fill=self.fill_check.isChecked(),
            fps=self.fps_combo.currentData(),
            rotation=int(self.angle_combo.currentData() or 0),
            speed_factor=float(self.speed_factor_combo.currentData() or 1.0),
            start=float(self.start_spin.value()),
            end=end,
            audio_mode=audio_mode, audio_bitrate=audio_bitrate,
            copy=self.copy_check.isChecked(),
            audio_tracks=self._audio_tracks,
            subtitle_tracks=self._subtitle_tracks,
            gpu=(self.gpu_combo.currentData() or "off")
            if engine.hardware_codec(self._format_key) else "off",
            metadata=self.metadata_check.isChecked())

    def _update_size_result(self):
        if not self._info:
            self.size_result.setText("—")
            return
        width, height = engine.target_size(self._info, self._settings())
        self.size_result.setText("%d×%d px" % (width, height))
        self._last_target = (width, height)

    def _sync_dims(self):
        width, height = self._base_output_size()
        self._loading = True
        self.width_spin.setValue(width)
        self.height_spin.setValue(height)
        self._loading = False
        self._update_size_result()

    def _size_mode_changed(self, _index=None):
        mode = self._size_mode()
        custom = mode == "custom"
        self.custom_dims.setVisible(custom)
        self.fill_check.setVisible(mode != "original")
        if custom:
            width, height = self._last_target or self._base_output_size()
            self._loading = True
            self.width_spin.setValue(width)
            self.height_spin.setValue(height)
            self._loading = False
        self._update_size_result()
        self._refresh_controls()
        self._settings_changed()

    def _width_changed(self, value):
        if self._loading or not self._info:
            return
        if self.lock_ratio.isChecked():
            width, height = self._base_output_size()
            self._loading = True
            self.height_spin.setValue(max(2, round(value * height / width)))
            self._loading = False
        self._update_size_result()
        self._settings_changed()

    def _height_changed(self, value):
        if self._loading or not self._info:
            return
        if self.lock_ratio.isChecked():
            width, height = self._base_output_size()
            self._loading = True
            self.width_spin.setValue(max(2, round(value * width / height)))
            self._loading = False
        self._update_size_result()
        self._settings_changed()

    def _rotation_changed(self, _index=None):
        self._update_size_result()
        self._settings_changed()

    def _speed_changed(self, _index=None):
        self._refresh_audio_combo()
        self._settings_changed()

    def _speed_factor_changed(self, _index=None):
        self._refresh_audio_combo()
        self._settings_changed()

    def _crf_changed(self, _value):
        self._update_quality_label()
        self._settings_changed()

    def _copy_possible(self):
        if not self._info:
            return False
        return engine.copy_available(
            self._info, self._format_key, engine.VideoSettings(copy=True))

    def _copy_changed(self, _state=None):
        if self._loading:
            return
        if self.copy_check.isChecked():
            if not self._copy_possible():
                self._loading = True
                self.copy_check.setChecked(False)
                self._loading = False
                self._settings_changed()
                return
            # Les transformations ne s'appliquent pas à une copie de flux :
            # on revient aux réglages neutres pour éviter toute ambiguïté.
            widgets_to_reset = (self.size_combo, self.fps_combo,
                                self.angle_combo, self.speed_factor_combo,
                                self.fill_check)
            self._loading = True
            for widget in widgets_to_reset:
                widget.blockSignals(True)
            self.size_combo.setCurrentIndex(0)
            self.fps_combo.setCurrentIndex(0)
            self.angle_combo.setCurrentIndex(0)
            self.speed_factor_combo.setCurrentIndex(
                max(0, self.speed_factor_combo.findData(1.0)))
            self.fill_check.setChecked(False)
            for widget in widgets_to_reset:
                widget.blockSignals(False)
            self._loading = False
            self._size_mode_changed()
        self._refresh_audio_combo()
        self._update_size_result()
        self._refresh_controls()
        self._settings_changed()

    def _update_copy_controls(self):
        active = self.copy_check.isChecked()
        self.copy_note.setVisible(active)
        if not active:
            return
        video_format = formats.get_format(self._format_key)
        tracks = self._selected_audio()
        copy_ok = engine.audio_tracks_copy_supported(
            self._info, video_format,
            engine.VideoSettings(audio_tracks=self._audio_tracks)) \
            if self._info else False
        if tracks and not copy_ok:
            message = ("Les pistes audio (%s) ne sont pas acceptées par %s : "
                       "elles seront supprimées."
                       % (", ".join((track.codec or "?").upper()
                                    for track in tracks),
                          video_format.label))
        else:
            message = ("Flux copiés sans réencodage : qualité intacte et "
                       "conversion quasi instantanée. La découpe est alignée "
                       "sur les images clés.")
        self.copy_note.setText(message)

    def _start_gpu_probe(self):
        if self._gpu_requested or self._shutting_down:
            return
        self._gpu_requested = True
        worker = HardwareProbeWorker(self)
        worker.done.connect(self._gpu_ready)
        worker.failed.connect(self._gpu_failed)
        self._gpu_worker = worker
        worker.start()

    def _gpu_ready(self, encoders):
        self._gpu_encoders = tuple(encoders or ())
        current = self.gpu_combo.currentData()
        self.gpu_combo.blockSignals(True)
        self.gpu_combo.clear()
        self.gpu_combo.addItem("Processeur (CPU)", "off")
        if self._gpu_encoders:
            self.gpu_combo.addItem("Automatique (GPU)", "auto")
            for encoder in self._gpu_encoders:
                codecs = " / ".join(engine.hardware_codec_label(codec)
                                    for codec in encoder.codecs)
                self.gpu_combo.addItem("%s · %s" % (encoder.label, codecs),
                                       encoder.key)
        else:
            self.gpu_combo.addItem("Aucun GPU H.265 détecté", None)
            self.gpu_combo.model().item(self.gpu_combo.count() - 1).setEnabled(
                False)
        index = self.gpu_combo.findData(current)
        self.gpu_combo.setCurrentIndex(max(0, index))
        self.gpu_combo.blockSignals(False)
        self._update_quality_label()
        self._refresh_controls()
        if self._info:
            self._settings_changed()

    def _gpu_failed(self, message):
        self._gpu_encoders = ()
        self.gpu_combo.blockSignals(True)
        self.gpu_combo.clear()
        self.gpu_combo.addItem("Processeur (CPU)", "off")
        index = self.gpu_combo.count()
        self.gpu_combo.addItem("Détection impossible", None)
        self.gpu_combo.model().item(index).setEnabled(False)
        self.gpu_combo.blockSignals(False)
        self.gpu_combo.setToolTip(message)
        self._refresh_controls()

    def _gpu_codec(self):
        return engine.hardware_codec(self._format_key)

    def _gpu_candidates(self):
        codec = self._gpu_codec()
        if not codec:
            return ()
        return tuple(encoder for encoder in self._gpu_encoders
                     if encoder.supports(codec))

    def _selected_gpu(self):
        data = self.gpu_combo.currentData() or "off"
        if data == "off":
            return None
        candidates = self._gpu_candidates()
        if data == "auto":
            return candidates[0] if candidates else None
        return next((encoder for encoder in candidates
                     if encoder.key == data), None)

    def _quality_value(self):
        encoder = self._selected_gpu()
        codec = self._gpu_codec()
        if encoder is None or codec is None:
            return None
        return engine.hardware_quality(self.crf_slider.value(), encoder.key,
                                       codec)

    def _update_quality_label(self):
        quality = self._quality_value()
        if quality is None:
            self.crf_value.setText("CRF %d" % self.crf_slider.value())
            self.crf_value.setToolTip(
                "Plus le CRF est bas, meilleure est la qualité.")
        else:
            self.crf_value.setText("QP %d" % quality)
            self.crf_value.setToolTip(
                "Qualité matérielle (QP) : le curseur est ajusté pour se "
                "rapprocher du débit du processeur.")

    def _gpu_changed(self, _index=None):
        self._update_quality_label()
        self._update_gpu_note()
        self._refresh_controls()
        self._settings_changed()

    def _update_gpu_note(self):
        available = (self._info is not None
                     and self._gpu_codec() is not None
                     and not self.copy_check.isChecked()
                     and bool(self._gpu_candidates()))
        encoder = self._selected_gpu()
        if not available or encoder is None:
            self.gpu_note.setVisible(False)
            return
        self.gpu_note.setVisible(True)
        self.gpu_note.setText(
            "%s matériel : %s. Repli automatique sur le processeur en cas "
            "d'échec." % (engine.hardware_codec_label(self._gpu_codec()),
                          encoder.label))

    def _selected_audio(self):
        if self._info is None:
            return []
        return engine.selected_audio_tracks(
            self._info, engine.VideoSettings(audio_tracks=self._audio_tracks))

    def _update_track_summary(self):
        if self._info is None:
            self.track_summary.setText("")
            return
        audio = self._selected_audio()
        parts = ["%d piste%s audio"
                 % (len(audio), "s" if len(audio) > 1 else "")]
        if self._subtitle_tracks:
            parts.append("%d sous-titre%s"
                         % (len(self._subtitle_tracks),
                            "s" if len(self._subtitle_tracks) > 1 else ""))
        else:
            parts.append("aucun sous-titre")
        warnings = engine.subtitle_plan(
            self._info, self._format_key, self._settings())[2]
        if warnings:
            parts.append(warnings[0])
        self.track_summary.setText(" · ".join(parts))

    def _choose_tracks(self):
        if self._info is None:
            return
        dialog = TrackDialog(self._info, self._audio_tracks,
                             self._subtitle_tracks, self._format_key,
                             parent=self)
        if dialog.exec():
            self._audio_tracks, self._subtitle_tracks = dialog.selections()
            self._update_track_summary()
            self._refresh_audio_combo()
            self._refresh_controls()
            self._settings_changed()

    def _settings_changed(self, *_args):
        if not self._info or self._busy:
            return
        info = self._info
        self._estimate_token += 1
        if not info.duration:
            self._estimate_timer.stop()
            self._estimate = None
            self._update_compare()
            return
        settings = self._settings()
        self._estimate = engine.estimate_size(info, self._format_key, settings)
        self._update_compare()
        if self._shutting_down or settings.copy:
            self._estimate_timer.stop()
        else:
            self._estimate_timer.start()

    def _start_estimate(self):
        if (not self._info or self._busy or self._shutting_down
                or not self._info.duration):
            return
        if (self._estimate_worker is not None
                and self._estimate_worker.isRunning()):
            self._estimate_pending = True
            return
        self._estimate_token += 1
        token = self._estimate_token
        worker = VideoEstimateWorker(
            self._info, self._format_key, self._settings(), token, parent=self)
        worker.done.connect(self._estimate_ready)
        worker.failed.connect(self._estimate_failed)
        worker.finished.connect(
            lambda worker=worker: self._estimate_finished(worker))
        self._estimate_worker = worker
        worker.start()

    def _estimate_ready(self, token, size):
        if token != self._estimate_token:
            return
        self._estimate = size
        self._update_compare()

    def _estimate_finished(self, worker):
        if worker is not self._estimate_worker:
            return
        if self._estimate_pending and not self._shutting_down:
            self._estimate_pending = False
            self._start_estimate()

    def _estimate_failed(self, token, _message):
        # L'estimation heuristique reste affichée : l'échec est sans gravité.
        if token == self._estimate_token:
            self._estimate_pending = False

    def _set_note(self, text, tint=None):
        self.note.setText(text)
        self.note.setToolTip(text)
        self.note.setStyleSheet("color: %s;"
                                % (tint or theme.COLORS["text_faint"]))

    def _refresh_controls(self):
        busy = self._busy
        locked = busy or self._benchmarking
        has_source = self._info is not None
        copy_checked = self.copy_check.isChecked()
        transforms = has_source and not locked and not copy_checked
        custom = transforms and self._size_mode() == "custom"
        for spin in (self.width_spin, self.height_spin):
            spin.setEnabled(custom)
        self.lock_ratio.setEnabled(custom)
        for widget in (self.size_combo, self.speed_combo, self.fps_combo,
                       self.angle_combo, self.speed_factor_combo):
            widget.setEnabled(transforms)
        self.crf_slider.setEnabled(transforms)
        self.fill_check.setEnabled(transforms)
        self.copy_check.setEnabled(has_source and not locked
                                   and self._copy_possible())
        self.metadata_check.setEnabled(not locked)
        self.audio_combo.setEnabled(has_source and not locked
                                    and bool(self._selected_audio()))
        self.track_button.setEnabled(has_source and not locked)
        self._update_track_summary()
        gpu_available = (has_source and not locked and not copy_checked
                         and self._gpu_codec() is not None
                         and bool(self._gpu_candidates()))
        self.gpu_combo.setEnabled(gpu_available)
        self.benchmark_button.setEnabled(gpu_available)
        self.benchmark_button.setText(
            "Benchmark…" if self._benchmarking else "Benchmark CPU/GPU")
        self._update_gpu_note()
        self._update_copy_controls()
        self.browse_output.setEnabled(not locked)
        self.output_edit.setEnabled(not locked)
        has_duration = has_source and bool(self._info.duration)
        self.start_spin.setEnabled(has_duration and not locked)
        self.end_spin.setEnabled(has_duration and not locked)
        self.scrub_slider.setEnabled(has_duration and not locked)
        for control in (self.play_button, self.back5_button,
                        self.back1_button, self.forward1_button,
                        self.forward5_button):
            control.setEnabled(has_duration and not locked)
        self.grab_button.setEnabled(has_source and not locked)
        self.start_here.setEnabled(has_duration and not locked)
        self.end_here.setEnabled(has_duration and not locked)
        for card in self._format_cards.values():
            supported = (not self._encoders_checked
                         or engine.format_supported(card.format.key))
            card.setEnabled(not locked and supported)
        self.convert_button.setEnabled(
            not locked and has_source
            and bool(self.output_edit.text().strip()))
        self.convert_button.setText(
            "Benchmark…" if self._benchmarking else
            ("Conversion…" if busy else "Convertir la vidéo"))
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(busy)

    def _check_encoders(self):
        """Vérifie une seule fois les encodeurs disponibles dans ffmpeg.

        Le test lance ffmpeg : on le diffère jusqu'à l'affichage de la page
        pour ne pas ralentir le démarrage sur les pages Audio et Image.
        """
        if self._encoders_checked:
            return
        self._encoders_checked = True
        for card in self._format_cards.values():
            if not engine.format_supported(card.format.key):
                card.setToolTip("%s n'est pas disponible dans le ffmpeg "
                                "installé." % card.format.label)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._encoders_checked:
            self._check_encoders()
            self._start_gpu_probe()
            self._refresh_controls()

    def _update_format_hint(self):
        video_format = formats.get_format(self._format_key)
        self.format_hint.setText("%s — %s" % (video_format.label,
                                              video_format.description))

    def set_format(self, key):
        if key == self._format_key:
            return
        new_format = formats.get_format(key)
        current = self.output_edit.text().strip()
        if current:
            was_auto = current == self._last_auto_output
            base, _extension = os.path.splitext(current)
            changed = base + new_format.extension
            if changed != current:
                self.output_edit.setText(changed)
                if was_auto:
                    self._last_auto_output = changed
        self._format_key = key
        card = self._format_cards.get(key)
        if card is not None and not card.isChecked():
            card.setChecked(True)
        video_format = formats.get_format(key)
        self.crf_slider.blockSignals(True)
        self.crf_slider.setRange(video_format.crf_min, video_format.crf_max)
        self.crf_slider.blockSignals(False)
        self._update_quality_label()
        self._update_format_hint()
        if self.copy_check.isChecked() and not self._copy_possible():
            self._loading = True
            self.copy_check.setChecked(False)
            self._loading = False
        self._refresh_audio_combo()
        self._sync_auto_output()
        self._update_size_result()
        self._refresh_controls()
        if self._info:
            self._settings_changed()

    def _refresh_audio_combo(self):
        video_format = formats.get_format(self._format_key)
        previous = self.audio_combo.currentData()
        previous_bitrate = previous[1] if previous else None
        speed_factor = float(self.speed_factor_combo.currentData() or 1.0)
        self.audio_combo.blockSignals(True)
        self.audio_combo.clear()
        tracks = self._selected_audio()
        if not tracks:
            self.audio_combo.addItem("Aucune piste audio", ("none", None))
            self.audio_combo.blockSignals(False)
            return
        copy_ok = (self._info is not None
                   and engine.audio_tracks_copy_supported(
                       self._info, video_format,
                       engine.VideoSettings(audio_tracks=self._audio_tracks)))
        copy_label = ("Copier les pistes source" if len(tracks) > 1
                      else "Copier la piste source")
        copy_mode = self.copy_check.isChecked()
        if copy_mode:
            if copy_ok:
                self.audio_combo.addItem(copy_label, ("copy", None))
            self.audio_combo.addItem("Sans audio", ("none", None))
        else:
            codec = ("Opus" if video_format.audio_codec == "libopus"
                     else "AAC")
            for bitrate in video_format.audio_bitrates:
                self.audio_combo.addItem("%s %s kb/s" % (codec, bitrate[:-1]),
                                         ("auto", bitrate))
            if copy_ok and abs(speed_factor - 1.0) < 1e-6:
                self.audio_combo.addItem(copy_label, ("copy", None))
            self.audio_combo.addItem("Sans audio", ("none", None))
        target = video_format.default_audio_bitrate
        index = -1
        if previous and previous[0] == "copy":
            index = self._audio_index("copy")
        if index < 0 and previous and previous[0] == "none":
            index = self._audio_index("none")
        if copy_mode and index < 0:
            index = self._audio_index("copy")
        if index < 0 and previous_bitrate:
            index = self._audio_index("auto", previous_bitrate)
        if index < 0:
            index = self._audio_index("auto", target)
        if index < 0:
            index = 0
        self.audio_combo.setCurrentIndex(max(0, index))
        self.audio_combo.blockSignals(False)

    def _audio_index(self, mode, bitrate=None):
        """Index d'une entrée audio (les tuples ne marchent pas avec findData)."""
        for index in range(self.audio_combo.count()):
            data = self.audio_combo.itemData(index)
            if not data or data[0] != mode:
                continue
            if bitrate is None or data[1] == bitrate:
                return index
        return -1

    def _sync_auto_output(self):
        if not self._info:
            return
        suggested = engine.default_output_path(self._info.path,
                                               self._format_key)
        current = self.output_edit.text().strip()
        if not current or current == self._last_auto_output:
            self._last_auto_output = suggested
            self.output_edit.setText(suggested)

    # -- chargement ------------------------------------------------------
    def load_source(self, path):
        if self._busy:
            return
        self._stop_playback()
        self._check_encoders()
        self._start_gpu_probe()
        path = os.fspath(path)
        if not formats.is_supported_input(path):
            self._set_note("Extension non vidéo : %s"
                           % widgets.elide(os.path.basename(path), 40),
                           theme.COLORS["amber"])
            return
        self._pending_path = os.path.abspath(path)
        self._estimate_timer.stop()
        self._estimate_token += 1
        if self._estimate_worker is not None \
                and self._estimate_worker.isRunning():
            self._estimate_worker.cancel()
        if self._describe_worker is not None:
            try:
                self._describe_worker.done.disconnect()
                self._describe_worker.failed.disconnect()
            except (RuntimeError, TypeError):
                pass
        self._set_note("Analyse de la vidéo…")
        self.status.setText("Analyse du fichier…")
        self.progress.set_indeterminate(True)
        self._describe_worker = VideoDescribeWorker(path, self)
        self._describe_worker.done.connect(self._source_ready)
        self._describe_worker.failed.connect(self._source_failed)
        self._describe_worker.start()

    def _source_ready(self, info):
        if self._pending_path and os.path.abspath(info.path) != self._pending_path:
            return
        self.progress.set_indeterminate(False)
        self.progress.set_value(0)
        self._info = info
        self._audio_tracks = None
        self._subtitle_tracks = ()
        self._active_profile = None
        self._loading = True
        self.copy_check.setChecked(False)
        self._loading = False
        self.source_card.set_source(info)
        self.source_stack.setCurrentWidget(self.source_card)

        duration = info.duration or 0.0
        self._loading = True
        self.start_spin.setRange(0.0, max(0.0, duration))
        self.end_spin.setRange(0.0, max(0.0, duration))
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(duration)
        self._loading = False
        self.scrub_slider.blockSignals(True)
        self.scrub_slider.setRange(0, 999)
        self.scrub_slider.setValue(100 if duration else 0)
        self.scrub_slider.blockSignals(False)

        self.angle_combo.blockSignals(True)
        self.angle_combo.setCurrentIndex(0)
        self.angle_combo.blockSignals(False)
        self.speed_factor_combo.blockSignals(True)
        self.speed_factor_combo.setCurrentIndex(1)
        self.speed_factor_combo.blockSignals(False)
        self.fps_combo.blockSignals(True)
        self.fps_combo.setCurrentIndex(0)
        self.fps_combo.blockSignals(False)
        self.size_combo.blockSignals(True)
        self.size_combo.setCurrentIndex(0)
        self.size_combo.blockSignals(False)
        self.custom_dims.setVisible(False)
        self.fill_check.setVisible(False)
        self._sync_dims()

        guessed = formats.guess_format(info.path)
        if not guessed or not engine.format_supported(guessed):
            guessed = next((key for key in formats.FORMAT_KEYS
                            if engine.format_supported(key)), "mp4")
        self._format_key = ""
        self.set_format(guessed)
        if self._active_profile:
            self.apply_profile(self._active_profile)

        self._last_auto_output = ""
        self._sync_auto_output()
        self._update_scene_labels()
        self._preview_start()
        if not info.duration:
            self._estimate = None
            self.delta_pill.setText("durée inconnue")
            self.delta_pill.set_tint(theme.COLORS["text_faint"])
            self.compare_bars.set_sizes(info.size, None, approximate=True)

        warnings = list(info.warnings)
        self._set_note(" ; ".join(warnings) if warnings else
                       "Prêt : choisissez le format puis convertissez.",
                       theme.COLORS["amber"] if warnings else None)
        self.status.setText("Prêt à convertir")
        self.statusMessage.emit("Vidéo chargée")
        self._refresh_controls()
        self._settings_changed()

    def _source_failed(self, message):
        self.progress.set_indeterminate(False)
        self._info = None
        self.source_stack.setCurrentWidget(self.drop_zone)
        self.status.setText("Impossible de lire cette vidéo")
        self._set_note(message, theme.COLORS["red"])
        self.preview.set_empty("Déposez une vidéo pour voir une image.")
        self.preview_time.setText("—")
        self._refresh_controls()

    def browse(self):
        path, _selected = QFileDialog.getOpenFileName(
            self, "Choisir une vidéo", "", FILE_FILTER)
        if path:
            self.load_source(path)

    def _open_output_folder(self):
        if not widgets.open_folder(self.output_edit.text().strip()):
            self._set_note("Dossier de sortie introuvable.",
                           theme.COLORS["amber"])

    def _browse_output(self):
        video_format = formats.get_format(self._format_key)
        suggested = self.output_edit.text().strip() or (
            engine.default_output_path(self._info.path, self._format_key)
            if self._info else "")
        if not self.output_edit.text().strip():
            saved = self._qsettings.value("paths/video_output", "")
            if saved and os.path.isdir(saved):
                suggested = os.path.join(saved,
                                         os.path.basename(suggested)
                                         or "sortie" + video_format.extension)
        path, _selected = QFileDialog.getSaveFileName(
            self, "Fichier de sortie", suggested,
            "%s (*%s);;Tous les fichiers (*)" % (video_format.label,
                                                 video_format.extension))
        if path:
            self.output_edit.setText(path)
            self._last_auto_output = path
            self._qsettings.setValue("paths/video_output",
                                     os.path.dirname(path))

    # -- aperçu -----------------------------------------------------------
    def _position(self):
        if not self._info or not self._info.duration:
            return 0.0
        return self._info.duration * self.scrub_slider.value() / 1000.0

    def _update_scene_labels(self):
        duration = self._info.duration if self._info else None
        position = self._position()
        self.scrub_time.setText("%s / %s" % (engine.timecode(position),
                                             engine.timecode(duration)))
        self.preview_time.setText(engine.timecode(position))

    def _preview_start(self):
        self._update_scene_labels()
        self._thumb_timer.start()

    def _scrub_changed(self, _value):
        self._update_scene_labels()
        if self._info:
            self._thumb_timer.start()

    def _seek_relative(self, seconds):
        if not self._info or not self._info.duration:
            return
        position = max(0.0, min(self._info.duration,
                                self._position() + seconds))
        value = round(position / self._info.duration * 1000)
        self.scrub_slider.setValue(max(0, min(1000, value)))

    def _toggle_playback(self, playing):
        if playing:
            if (not self._info or not self._info.duration
                    or self._busy or self._shutting_down):
                self.play_button.blockSignals(True)
                self.play_button.setChecked(False)
                self.play_button.blockSignals(False)
                return
            if self._position() >= self._info.duration - 0.05:
                self.scrub_slider.setValue(0)
            self._playing = True
            self.play_button.setText("Arrêter")
            self._play_timer.start()
        else:
            self._playing = False
            self._play_timer.stop()
            self.play_button.setText("Lire")

    def _stop_playback(self):
        if self.play_button.isChecked():
            self.play_button.setChecked(False)
        else:
            self._playing = False
            self._play_timer.stop()

    def _play_tick(self):
        if (not self._playing or not self._info
                or not self._info.duration or self._busy):
            self._stop_playback()
            return
        position = self._position() + 0.5
        if position >= self._info.duration:
            self.scrub_slider.setValue(1000)
            self._stop_playback()
            return
        value = round(position / self._info.duration * 1000)
        self.scrub_slider.blockSignals(True)
        self.scrub_slider.setValue(max(0, min(1000, value)))
        self.scrub_slider.blockSignals(False)
        self._update_scene_labels()
        self._thumb_timer.stop()
        self._start_thumbnail()

    def _start_thumbnail(self):
        if not self._info or self._busy or self._shutting_down:
            return
        if self._thumb_worker is not None and self._thumb_worker.isRunning():
            self._thumb_pending = True
            return
        self._thumb_token += 1
        token = self._thumb_token
        worker = VideoThumbWorker(self._info.path, self._position(), token,
                                  parent=self)
        worker.done.connect(self._thumb_ready)
        worker.failed.connect(self._thumb_failed)
        worker.finished.connect(
            lambda worker=worker: self._thumb_finished(worker))
        self._thumb_worker = worker
        worker.start()

    def _thumb_ready(self, token, data, seconds):
        if token != self._thumb_token:
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(data):
            self.preview.set_pixmap(
                pixmap, "APERÇU · %s" % engine.timecode(seconds))
            self.preview_time.setText(engine.timecode(seconds))

    def _thumb_finished(self, worker):
        if worker is not self._thumb_worker:
            return
        if self._thumb_pending:
            self._thumb_pending = False
            self._start_thumbnail()

    def _thumb_failed(self, token, message):
        if token == self._thumb_token:
            self._set_note("Aperçu impossible : %s" % message,
                           theme.COLORS["amber"])

    def _trim_changed(self, _value):
        if self._loading or not self._info:
            return
        if self.start_spin.value() >= self.end_spin.value():
            self._loading = True
            if self.sender() is self.start_spin:
                self.end_spin.setValue(min(self._info.duration or 0.0,
                                           self.start_spin.value() + 0.1))
            else:
                self.start_spin.setValue(max(0.0,
                                             self.end_spin.value() - 0.1))
            self._loading = False
        self._settings_changed()

    def _set_trim_edge(self, edge):
        if not self._info:
            return
        position = round(self._position(), 1)
        self._loading = True
        if edge == "start":
            self.start_spin.setValue(max(0.0, min(
                position, self.end_spin.value() - 0.1)))
        else:
            self.end_spin.setValue(min(self._info.duration or position,
                                       max(position,
                                           self.start_spin.value() + 0.1)))
        self._loading = False
        self._settings_changed()

    def _grab_frame(self):
        if not self._info:
            return
        base = os.path.splitext(os.path.basename(self._info.path))[0]
        suggested = os.path.join(os.path.dirname(os.path.abspath(
            self._info.path)), "%s-%s.png" % (base,
                                              engine.timecode(
                                                  self._position()).replace(
                                                      ":", "-")))
        dialog = GrabFrameDialog(suggested, self)
        if not dialog.exec():
            return
        path = dialog.destination()
        try:
            engine.grab_frame(self._info.path, self._position(), path)
        except engine.VideoError as error:
            self._set_note(str(error), theme.COLORS["red"])
            return
        self._set_note("Image enregistrée : %s" % widgets.elide(path, 44),
                       theme.COLORS["green"])

    # -- benchmark -------------------------------------------------------
    def _run_benchmark(self):
        if (self._busy or self._benchmarking or not self._info
                or self._gpu_codec() is None or not self._gpu_candidates()):
            return
        self._benchmarking = True
        self.status.setText("Benchmark CPU / GPU…")
        self._set_note("Comparaison des encodeurs sur un court extrait…",
                       theme.COLORS["amber"])
        worker = VideoBenchmarkWorker(
            self._info, self._format_key, self._settings(), parent=self)
        worker.progress.connect(self._benchmark_progress)
        worker.done.connect(self._benchmark_done)
        worker.failed.connect(self._benchmark_failed)
        worker.finished.connect(
            lambda worker=worker: self._benchmark_finished(worker))
        self._benchmark_worker = worker
        self._refresh_controls()
        worker.start()

    def _benchmark_progress(self, message):
        self.status.setText(message)

    def _benchmark_done(self, results):
        self._benchmarking = False
        self.status.setText("Benchmark terminé")
        if results:
            BenchmarkDialog(results, self).exec()

    def _benchmark_failed(self, message):
        self.status.setText("Benchmark impossible")
        self._set_note(message, theme.COLORS["red"])

    def _benchmark_finished(self, worker):
        if worker is self._benchmark_worker:
            self._benchmark_worker = None
        self._benchmarking = False
        self._audio_tracks = None
        self._subtitle_tracks = ()
        self._active_profile = None
        self._refresh_controls()

    # -- comparaison et conversion ----------------------------------------
    def _update_compare(self):
        if not self._info:
            return
        before = self._info.size
        after = self._estimate
        if not self._info.duration and not self._estimate:
            self.compare_bars.set_sizes(before, None, approximate=True)
            self.delta_pill.setText("—")
            self.delta_pill.set_tint(theme.COLORS["text_faint"])
            return
        self.compare_bars.set_sizes(before, after, approximate=True)
        if after and before:
            self.delta_pill.setText(image_engine.delta_label(before, after))
            self.delta_pill.set_tint(theme.COLORS["green"] if after <= before
                                     else theme.COLORS["red"])
        else:
            self.delta_pill.setText("—")
            self.delta_pill.set_tint(theme.COLORS["text_faint"])

    def start_conversion(self):
        if self._busy or self._benchmarking or not self._info:
            return
        destination = self.output_edit.text().strip()
        if not destination:
            self._set_note("Choisissez d'abord un fichier de sortie.",
                           theme.COLORS["amber"])
            return
        if same_path(destination, self._info.path):
            self._set_note("Le fichier de sortie ne peut pas être la source.",
                           theme.COLORS["red"])
            return
        self._stop_playback()
        video_format = formats.get_format(self._format_key)
        warnings = list(engine.subtitle_plan(
            self._info, self._format_key, self._settings())[2])
        if os.path.exists(destination):
            warnings.append("%s existe déjà : il sera remplacé."
                            % os.path.basename(destination))
        extension = os.path.splitext(destination)[1].lower()
        if extension and extension != video_format.extension:
            warnings.append("extension %s inattendue : le fichier contiendra "
                            "du %s." % (extension, video_format.label))
        settings = self._settings()
        width, height = engine.target_size(self._info, settings)
        rows = [
            ("Source", self._info.path),
            ("Sortie", destination),
            ("Format", video_format.label),
            ("Mode", "copie de flux" if settings.copy else "réencodage"),
            ("Qualité", self.crf_value.text()
             if not settings.copy else "copie"),
            ("Vitesse", self.speed_combo.currentText()),
            ("Dimensions", "%d × %d px" % (width, height)),
            ("Images/s", self.fps_combo.currentText()),
            ("Rotation", self.angle_combo.currentText()),
            ("Vitesse lecture", self.speed_factor_combo.currentText()),
            ("Audio", self.audio_combo.currentText()),
            ("Pistes", self.track_summary.text() or "aucune"),
            ("Accélération", self.gpu_combo.currentText()),
            ("Métadonnées", "conservées" if settings.metadata
             else "supprimées"),
        ]
        note = " ; ".join(warnings) if warnings else None
        if not ConfirmDialog("Conversion vidéo", rows, note, self).exec():
            return
        self._busy = True
        self._thumb_timer.stop()
        self._estimate_timer.stop()
        self._estimate_token += 1
        if self._estimate_worker is not None \
                and self._estimate_worker.isRunning():
            self._estimate_worker.cancel()
        self.progress.set_indeterminate(not bool(self._info.duration))
        self.progress.set_value(0)
        self._refresh_controls()
        self.status.setText("Conversion en cours…")
        self._convert_worker = VideoConvertWorker(
            self._info.path, destination, self._format_key, self._settings(),
            self)
        self._convert_worker.progress.connect(self._on_progress)
        self._convert_worker.done.connect(self._on_finished)
        self._convert_worker.failed.connect(self._on_failed)
        self._convert_worker.cancelled.connect(self._on_cancelled)
        self._convert_worker.start()
        action = "Copie des flux" if self.copy_check.isChecked() else "Encodage"
        gpu = self._settings().gpu
        if gpu not in ("off", "auto"):
            action += " matériel"
        self._set_note("%s %s…%s"
                       % (action, video_format.label,
                          " · " + " · ".join(warnings) if warnings else ""),
                       theme.COLORS["amber"] if warnings else None)

    def _on_progress(self, fraction, message):
        self.progress.set_value(fraction)
        self.status.setText(message)

    def _on_finished(self, result):
        self._busy = False
        self.progress.set_indeterminate(False)
        self.progress.set_value(1.0)
        self._estimate = result["size"]
        self._update_compare()
        duration_label = (engine.format_duration(result["duration"])
                          if result["duration"] else "durée inconnue")
        if result["copy"]:
            mode = " (copie)"
        elif result.get("hardware"):
            mode = " · " + result["hardware_label"]
        elif result.get("hardware_fallback"):
            mode = " · repli CPU"
        else:
            mode = ""
        self.status.setText("Terminé — %s%s · %d × %d px · %s · %s"
                            % (result["format"].label, mode,
                               result["width"], result["height"],
                               duration_label,
                               widgets.human_size(result["size"])))
        delta = image_engine.delta_label(result["source_size"],
                                         result["size"])
        if result.get("hardware_fallback"):
            self._set_note(
                "Fichier écrit : %s (%s) — accélération matérielle "
                "indisponible, repli sur le processeur."
                % (os.path.basename(result["path"]), delta),
                theme.COLORS["amber"])
        else:
            self._set_note("Fichier écrit : %s (%s)"
                           % (os.path.basename(result["path"]), delta),
                           theme.COLORS["green"])
        self._qsettings.setValue("paths/video_output",
                                 os.path.dirname(os.path.abspath(result["path"])))
        self.statusMessage.emit("Conversion terminée")
        QApplication.alert(self.window(), 2500)
        self._refresh_controls()

    def _on_failed(self, message):
        self._busy = False
        self.progress.set_indeterminate(False)
        self.progress.set_value(0)
        self.status.setText("Échec de la conversion")
        self._set_note(message, theme.COLORS["red"])
        self.statusMessage.emit("Échec de la conversion")
        self._refresh_controls()

    def _cancel_conversion(self):
        if self._convert_worker is not None and self._busy:
            self._convert_worker.cancel()
            self.cancel_button.setEnabled(False)
            self.status.setText("Annulation…")

    def _on_cancelled(self):
        self._busy = False
        self.progress.set_indeterminate(False)
        self.progress.set_value(0)
        self.status.setText("Conversion annulée")
        self._set_note("Conversion annulée par l'utilisateur.",
                       theme.COLORS["amber"])
        self.statusMessage.emit("Conversion annulée")
        self._refresh_controls()

    # -- fermeture ------------------------------------------------------
    def shutdown(self):
        """Annule la conversion, arrête les timers et attend les workers."""
        self._shutting_down = True
        if self._convert_worker is not None and self._convert_worker.isRunning():
            self._convert_worker.cancel()
        if (self._estimate_worker is not None
                and self._estimate_worker.isRunning()):
            self._estimate_worker.cancel()
        if (self._benchmark_worker is not None
                and self._benchmark_worker.isRunning()):
            self._benchmark_worker.cancel()
        self._stop_playback()
        self._thumb_timer.stop()
        self._estimate_timer.stop()
        self._benchmarking = False
        for worker in (self._describe_worker, self._thumb_worker,
                       self._estimate_worker, self._gpu_worker,
                       self._benchmark_worker, self._convert_worker):
            if worker is not None and worker.isRunning():
                worker.wait()

    # -- glisser-déposer ---------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                if os.path.isdir(path):
                    self.folderDropped.emit(path)
                else:
                    self.load_source(path)
                break
        event.acceptProposedAction()
