"""Moteur de traitement d'images (Pillow) : décrire, transformer, encoder.

Le module ne dépend pas de Qt : l'interface graphique et la ligne de commande
l'utilisent tel quel.  Les transformations sont appliquées dans cet ordre :
recadrage, rotation, miroir, redimensionnement.
"""

from __future__ import annotations

import io
import math
import os
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from importlib.util import find_spec

from PIL import Image, ImageOps, PngImagePlugin, UnidentifiedImageError

from ..cancellation import Cancelled, is_cancelled
from ..paths import same_path
from ..space import SpaceError, cleanup_temporary, ensure_space
from ..wakelock import keep_awake
from . import formats

# HEIC/HEIF et RAW sont des dépendances facultatives, et l'import de rawpy
# est coûteux : on ne les charge qu'au premier fichier concerné.
pillow_heif = None
_heif_spec = None
_heif_registered = None
rawpy = None
_rawpy_loaded = None


def heif_available():
    """Vrai si pillow-heif est installé (sans l'importer)."""
    global _heif_spec
    if _heif_spec is None:
        try:
            _heif_spec = find_spec("pillow_heif") is not None
        except (ImportError, ValueError):
            _heif_spec = False
    return _heif_spec


def _ensure_heif():
    """Importe et enregistre pillow-heif à la première utilisation."""
    global pillow_heif, _heif_registered
    if _heif_registered is None:
        if not heif_available():
            _heif_registered = False
        else:
            try:
                import pillow_heif as module

                module.register_heif_opener()
                pillow_heif = module
                _heif_registered = True
            except Exception:  # noqa: BLE001 - dépendance facultative
                _heif_registered = False
    return _heif_registered


def raw_available():
    """Vrai si rawpy est utilisable (import paresseux, mis en cache)."""
    global rawpy, _rawpy_loaded
    if _rawpy_loaded is None:
        try:
            import rawpy as module

            rawpy = module
            _rawpy_loaded = True
        except Exception:  # noqa: BLE001 - dépendance facultative
            _rawpy_loaded = False
    return _rawpy_loaded

#: Limite de sécurité pour les aperçus (bords les plus longs).
PREVIEW_MAX_SIDE = 1600

#: Limite de sécurité pour une image produite (environ 480 Mio en RVB).
MAX_OUTPUT_PIXELS = 120_000_000
#: Limite de sécurité pour le décodage d'une source (environ 600 Mio en RVB).
MAX_SOURCE_PIXELS = 200_000_000
# Aligne la protection Pillow sur notre garde-fou (avertissement dès 200 Mpx,
# erreur seulement au-delà du double).
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS


class ImageError(Exception):
    """Erreur de traitement d'image (message destiné à l'utilisateur)."""


@dataclass
class ImageSettings:
    """Réglages de sortie d'une image."""

    crop: tuple | None = None        # (x, y, largeur, hauteur) en pixels source
    width: int | None = None         # largeur cible (None : conserver)
    height: int | None = None        # hauteur cible (None : conserver)
    angle: float = 0.0               # rotation horaire, en degrés
    flip_h: bool = False
    flip_v: bool = False
    quality: int = 85                # 1-100 pour les formats compressés
    keep_metadata: bool = True       # EXIF, XMP, DPI (ICC toujours conservé)
    strip_gps: bool = False          # retire la localisation GPS

    def key(self):
        """Empreinte utilisable pour comparer deux jeux de réglages."""
        return (self.crop, self.width, self.height, round(self.angle, 2),
                self.flip_h, self.flip_v, self.quality,
                self.keep_metadata, self.strip_gps)


@dataclass
class ImageInfo:
    """Ce que l'on sait d'une image avant traitement."""

    path: str
    width: int
    height: int
    mode: str
    format_name: str
    size: int
    has_alpha: bool = False
    frames: int = 1
    orientation: int = 1
    details: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def title(self):
        return os.path.basename(self.path)

    @property
    def kind_label(self):
        return "Image"

    @property
    def dimensions(self):
        return "%d × %d px" % (self.width, self.height)

    @property
    def size_label(self):
        return human_size(self.size)


def is_image(path):
    """Vrai si l'extension est une image gérée."""
    return formats.is_supported(os.fspath(path) if path else "")


def is_raw(path):
    """Vrai si l'extension correspond à un fichier RAW d'appareil photo."""
    return os.path.splitext(os.fspath(path))[1].lower() in formats.RAW_SUFFIXES


def output_supported(key):
    """Vrai si Pillow sait réellement encoder ce format."""
    if key == "heic":
        return heif_available()
    try:
        from PIL import features
    except ImportError:  # pragma: no cover - Pillow est une dépendance dure
        return False
    if key == "avif":
        return bool(features.check("avif"))
    if key == "webp":
        return bool(features.check("webp"))
    return True


def human_size(size):
    """Taille lisible façon française (« 2,4 Mio »)."""
    size = float(size)
    if size < 1024:
        return "%d o" % round(size)
    for unit in ("Kio", "Mio", "Gio"):
        size /= 1024.0
        if size < 1024 or unit == "Gio":
            text = "%.1f" % size if size < 100 else "%.0f" % size
            return "%s %s" % (text.replace(".", ","), unit)
    return ("%.1f Gio" % size).replace(".", ",")


_MODE_LABELS = {
    "1": "noir et blanc",
    "L": "niveaux de gris",
    "LA": "gris + transparence",
    "P": "palette",
    "PA": "palette + transparence",
    "RGB": "RVB",
    "RGBA": "RVB + transparence",
    "CMYK": "CMJN",
    "YCbCr": "YCbCr",
    "I": "entier 32 bits",
    "I;16": "gris 16 bits",
    "F": "flottant 32 bits",
}


def _mode_label(mode):
    return _MODE_LABELS.get(mode, mode)


def _has_alpha(image):
    return image.mode in ("RGBA", "LA", "PA") or (
        image.mode in ("P", "L", "RGB") and "transparency" in image.info)


#: Budget approximatif du cache d'images décodées (pixels source cumulés).
CACHE_MAX_PIXELS = 64_000_000
#: Nombre maximal d'images conservées dans le cache.
CACHE_MAX_ENTRIES = 8


class _DecodedCache:
    """Cache LRU d'images décodées, sûr entre les fils de travail.

    Une même image est souvent lue plusieurs fois (aperçu, estimation,
    conversion) ; la garder évite de redécoder les pixels.  Le budget est
    volontairement modeste pour ne pas concurrencer les conversions.
    """

    def __init__(self):
        self._items = OrderedDict()
        self._pixels = 0
        self._lock = threading.Lock()
        self._key_locks = {}
        self._hits = 0
        self._misses = 0

    @staticmethod
    def key(path):
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)

    def lock_for(self, path):
        """Verrou par fichier : un seul décodage simultané de la même image."""
        with self._lock:
            return self._key_locks.setdefault(os.path.abspath(path),
                                              threading.Lock())

    def get(self, key):
        with self._lock:
            loaded = self._items.get(key)
            if loaded is None:
                self._misses += 1
                return None
            self._items.move_to_end(key)
            self._hits += 1
            return loaded

    def put(self, key, loaded):
        pixels = loaded.image.width * loaded.image.height
        if pixels > CACHE_MAX_PIXELS:
            return
        with self._lock:
            if key in self._items:
                self._pixels -= (self._items[key].image.width
                                 * self._items[key].image.height)
                del self._items[key]
            self._items[key] = loaded
            self._pixels += pixels
            while (len(self._items) > CACHE_MAX_ENTRIES
                   or self._pixels > CACHE_MAX_PIXELS):
                _, evicted = self._items.popitem(last=False)
                self._pixels -= evicted.image.width * evicted.image.height

    def clear(self):
        with self._lock:
            self._items.clear()
            self._pixels = 0
            self._key_locks.clear()
            self._hits = self._misses = 0

    def stats(self):
        with self._lock:
            return {"entries": len(self._items), "pixels": self._pixels,
                    "hits": self._hits, "misses": self._misses}


_cache = _DecodedCache()


def clear_cache():
    """Vide le cache d'images décodées (tests, fermeture de l'application)."""
    _cache.clear()


def cache_stats():
    return _cache.stats()


def describe(path):
    """Analyse rapide d'une image (sans décoder les pixels)."""
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise ImageError("fichier introuvable : %s" % path)
    if is_raw(path):
        return _describe_raw(path)
    if os.path.splitext(path)[1].lower() in (".heic", ".heif") \
            and not _ensure_heif():
        raise ImageError("HEIC/HEIF non pris en charge : la bibliothèque "
                         "pillow-heif est absente.")
    try:
        with Image.open(path) as image:
            format_name = formats.label_for_pillow(image.format)
            orientation = 1
            try:
                orientation = int(image.getexif().get(0x0112, 1) or 1)
            except Exception:  # noqa: BLE001 - EXIF illisible : tant pis
                orientation = 1
            width, height = image.size
            if orientation in (5, 6, 7, 8):
                width, height = height, width
            mode = image.mode
            alpha = _has_alpha(image)
            frames = int(getattr(image, "n_frames", 1) or 1)
            dpi = image.info.get("dpi")
            icc = bool(image.info.get("icc_profile"))
    except UnidentifiedImageError as error:
        extension = os.path.splitext(path)[1].lower()
        if extension in (".heic", ".heif") and not _ensure_heif():
            raise ImageError("HEIC/HEIF non pris en charge : la bibliothèque "
                             "pillow-heif est absente.") from error
        raise ImageError("format d'image non reconnu : %s"
                         % os.path.basename(path)) from error
    except Image.DecompressionBombError as error:
        raise ImageError("image trop grande : elle dépasse la limite de "
                         "sécurité de décodage.") from error
    except OSError as error:
        raise ImageError("impossible de lire l'image : %s" % error) from error

    size = os.path.getsize(path)
    details = [
        "%s · %d × %d px · %s" % (format_name, width, height, human_size(size)),
        "Mode %s%s" % (_mode_label(mode),
                       " · profil ICC inclus" if icc else ""),
    ]
    if dpi:
        try:
            details.append("Résolution %d × %d ppp" % (round(dpi[0]),
                                                      round(dpi[1])))
        except (TypeError, ValueError, IndexError):
            pass
    if orientation != 1:
        details.append("Orientation EXIF %d appliquée à l'ouverture" % orientation)

    warnings = []
    if frames > 1:
        warnings.append("%d images animées : seule la première sera conservée"
                        % frames)
    if mode in ("I", "I;16", "F"):
        warnings.append("image %s : ramenée à 8 bits par canal"
                        % _mode_label(mode))
    extension = os.path.splitext(path)[1].lower()
    if extension and extension not in formats.INPUT_SUFFIXES:
        warnings.append("extension %s inhabituelle pour une image" % extension)
    if alpha and not formats.is_supported(path):
        warnings.append("transparence détectée")

    return ImageInfo(
        path=path, width=width, height=height, mode=mode,
        format_name=format_name, size=size, has_alpha=alpha,
        frames=frames, orientation=orientation, details=details,
        warnings=warnings)


def _describe_raw(path):
    if not raw_available():
        raise ImageError("décodage RAW indisponible : la bibliothèque rawpy "
                         "est absente.")
    try:
        with rawpy.imread(path) as raw:
            sizes = raw.sizes
            width, height, flip = sizes.width, sizes.height, sizes.flip
    except Exception as error:  # noqa: BLE001 - erreur LibRaw
        raise ImageError("impossible de lire ce fichier RAW : %s" % error) from error
    if flip in (5, 6):
        width, height = height, width
    size = os.path.getsize(path)
    details = [
        "RAW · %d × %d px · %s" % (width, height, human_size(size)),
        "Décodage LibRaw · balance des blancs de l'appareil",
    ]
    warnings = ["fichier RAW : les réglages de l'appareil sont appliqués au "
                "décodage (les effets de l'appareil ne sont pas modifiables)"]
    return ImageInfo(path=path, width=width, height=height, mode="RGB",
                     format_name="RAW", size=size, has_alpha=False,
                     frames=1, orientation=1, details=details,
                     warnings=warnings)


@dataclass
class LoadedImage:
    """Image décodée prête à être transformée."""

    image: Image.Image
    icc_profile: bytes | None = None
    exif: bytes | None = None
    xmp: bytes | None = None
    dpi: tuple | None = None
    frames: int = 1
    warnings: list = field(default_factory=list)


def _copy_loaded(loaded):
    """Copie légère, en isolant la liste d'avertissements du cache."""
    return LoadedImage(image=loaded.image, icc_profile=loaded.icc_profile,
                       exif=loaded.exif, xmp=loaded.xmp, dpi=loaded.dpi,
                       frames=loaded.frames,
                       warnings=list(loaded.warnings))


def _xmp_from(image, exif):
    xmp = image.info.get("xmp")
    if xmp:
        return xmp
    if not exif:
        return None
    try:
        parsed = Image.Exif()
        parsed.load(exif)
        value = parsed.get(700)
    except Exception:  # noqa: BLE001 - EXIF exotique : tant pis
        return None
    return value if isinstance(value, bytes) else None


def _load_raw(path):
    if not raw_available():
        raise ImageError("décodage RAW indisponible : la bibliothèque rawpy "
                         "est absente.")
    try:
        with rawpy.imread(path) as raw:
            width, height = raw.sizes.width, raw.sizes.height
            if width * height > MAX_SOURCE_PIXELS:
                raise ImageError(
                    "image RAW trop grande : %d × %d px (limite %.0f Mpx)."
                    % (width, height, MAX_SOURCE_PIXELS / 1_000_000))
            pixels = raw.postprocess(use_camera_wb=True, output_bps=8,
                                     no_auto_bright=False)
    except Exception as error:  # noqa: BLE001 - erreur LibRaw
        raise ImageError("décodage RAW impossible : %s" % error) from error
    image = Image.fromarray(pixels)
    if image.mode != "RGB":
        image = image.convert("RGB")
    return LoadedImage(
        image=image, icc_profile=None, frames=1,
        warnings=["fichier RAW décodé par LibRaw (réglages de l'appareil)"])


def load(path, use_cache=True):
    """Décode l'image, applique l'orientation EXIF et normalise le mode.

    Avec ``use_cache`` (par défaut), le résultat est conservé en mémoire pour
    les lectures suivantes de la même version du fichier.  L'image renvoyée
    doit être considérée comme en lecture seule.
    """
    path = os.fspath(path)
    if not use_cache:
        return _load_uncached(path)
    key = _cache.key(path)
    if key is None:
        return _load_uncached(path)
    cached = _cache.get(key)
    if cached is not None:
        return _copy_loaded(cached)
    # Le verrou évite que plusieurs fils décodent la même image en parallèle.
    with _cache.lock_for(path):
        cached = _cache.get(key)
        if cached is not None:
            return _copy_loaded(cached)
        loaded = _load_uncached(path)
        _cache.put(key, loaded)
        return _copy_loaded(loaded)


def _load_uncached(path):
    """Décodage réel, sans passer par le cache."""
    if is_raw(path):
        return _load_raw(path)
    if os.path.splitext(path)[1].lower() in (".heic", ".heif") \
            and not _ensure_heif():
        raise ImageError("HEIC/HEIF non pris en charge : la bibliothèque "
                         "pillow-heif est absente.")
    try:
        source = Image.open(path)
    except UnidentifiedImageError as error:
        extension = os.path.splitext(path)[1].lower()
        if extension in (".heic", ".heif") and not _ensure_heif():
            raise ImageError("HEIC/HEIF non pris en charge : la bibliothèque "
                             "pillow-heif est absente.") from error
        raise ImageError("format d'image non reconnu : %s"
                         % os.path.basename(path)) from error
    except Image.DecompressionBombError as error:
        raise ImageError("image trop grande : elle dépasse la limite de "
                         "sécurité de décodage.") from error
    except OSError as error:
        raise ImageError("impossible d'ouvrir l'image : %s" % error) from error

    warnings = []
    if source.width * source.height > MAX_SOURCE_PIXELS:
        source.close()
        raise ImageError(
            "image source trop grande : %d × %d px (limite %.0f Mpx)."
            % (source.width, source.height,
               MAX_SOURCE_PIXELS / 1_000_000))
    try:
        source.load()
        frames = int(getattr(source, "n_frames", 1) or 1)
        icc = source.info.get("icc_profile")
        dpi = source.info.get("dpi")
        image = ImageOps.exif_transpose(source)
        if image is source:
            image = source.copy()
        exif = image.info.get("exif")
        xmp = _xmp_from(image, exif)
        if dpi is None:
            dpi = image.info.get("dpi")
    except OSError as error:
        raise ImageError("impossible de décoder l'image : %s" % error) from error
    finally:
        source.close()

    if frames > 1:
        warnings.append("%d images animées : seule la première est conservée"
                        % frames)

    if image.mode in ("P", "PA"):
        image = image.convert("RGBA" if _has_alpha(image) else "RGB")
    elif image.mode in ("I", "I;16", "I;16B", "F"):
        image = image.convert("L")
        warnings.append("image de plus de 8 bits ramenée à 8 bits")
    elif image.mode in ("1", "LA"):
        image = image.convert("RGBA" if image.mode == "LA" else "RGB")

    return LoadedImage(image=image, icc_profile=icc, exif=exif,
                       xmp=xmp, dpi=dpi, frames=frames,
                       warnings=warnings)


def _background_tuple(color):
    color = (color or "#FFFFFF").lstrip("#")
    if len(color) == 3:
        color = "".join(part * 2 for part in color)
    try:
        return tuple(int(color[index:index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def _clamp_crop(image, crop):
    x, y, width, height = (int(round(value)) for value in crop)
    x = max(0, min(x, image.width - 1))
    y = max(0, min(y, image.height - 1))
    width = max(1, min(width, image.width - x))
    height = max(1, min(height, image.height - y))
    return x, y, width, height


def apply_transform(image, settings):
    """Applique recadrage, rotation, miroir puis redimensionnement."""
    result = image

    if settings.crop:
        x, y, width, height = _clamp_crop(result, settings.crop)
        if (x, y, width, height) != (0, 0, result.width, result.height):
            result = result.crop((x, y, x + width, y + height))

    angle = float(settings.angle or 0.0) % 360.0
    if angle:
        steps = round(angle / 90.0)
        if abs(angle - steps * 90.0) < 0.01:
            steps %= 4
            transforms = {
                1: Image.Transpose.ROTATE_270,   # 90° horaire
                2: Image.Transpose.ROTATE_180,
                3: Image.Transpose.ROTATE_90,    # 270° horaire
            }
            if steps:
                result = result.transpose(transforms[steps])
        else:
            radians = math.radians(angle)
            cos, sin = abs(math.cos(radians)), abs(math.sin(radians))
            rotated_w = result.width * cos + result.height * sin
            rotated_h = result.width * sin + result.height * cos
            if rotated_w * rotated_h > MAX_OUTPUT_PIXELS:
                raise ImageError(
                    "rotation trop grande : %.0f Mpx après rotation "
                    "(limite %.0f Mpx)."
                    % (rotated_w * rotated_h / 1_000_000,
                       MAX_OUTPUT_PIXELS / 1_000_000))
            if _has_alpha(result):
                fill = (0, 0, 0, 0)
            else:
                fill = _background_tuple(getattr(settings, "background",
                                                 "#FFFFFF"))
            result = result.rotate(-angle, resample=Image.Resampling.BICUBIC,
                                   expand=True, fillcolor=fill)

    if settings.flip_h:
        result = ImageOps.mirror(result)
    if settings.flip_v:
        result = ImageOps.flip(result)

    width = int(settings.width) if settings.width else None
    height = int(settings.height) if settings.height else None
    if width or height:
        if width and height:
            target = (max(1, width), max(1, height))
        elif width:
            target = (max(1, width),
                      max(1, round(result.height * width / result.width)))
        else:
            target = (max(1, round(result.width * height / result.height)),
                      max(1, height))
        if target != result.size:
            if target[0] * target[1] > MAX_OUTPUT_PIXELS:
                raise ImageError(
                    "redimensionnement trop grand : %d × %d px (limite "
                    "%.0f Mpx)." % (target[0], target[1],
                                   MAX_OUTPUT_PIXELS / 1_000_000))
            result = result.resize(target, Image.Resampling.LANCZOS)

    if result.width * result.height > MAX_OUTPUT_PIXELS:
        raise ImageError(
            "image de sortie trop grande : %d × %d px (limite %.0f Mpx)."
            % (result.width, result.height, MAX_OUTPUT_PIXELS / 1_000_000))
    return result


def _prepare_for_format(image, image_format, background="#FFFFFF"):
    """Adapte le mode au format cible (transparence, CMJN, etc.)."""
    alpha = _has_alpha(image)
    if alpha and image_format.supports_alpha:
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        return image
    if alpha:
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        base = Image.new("RGBA", image.size,
                         _background_tuple(background) + (255,))
        return Image.alpha_composite(base, image).convert("RGB")
    if image.mode in ("L", "RGB"):
        return image
    return image.convert("RGB")


#: Formats Pillow qui acceptent un bloc EXIF en écriture.
EXIF_FORMATS = ("jpeg", "png", "webp", "avif", "heic", "tiff")
#: Formats qui acceptent un paquet XMP séparé (PNG utilise un chunk iTXt).
XMP_FORMATS = ("jpeg", "webp", "avif")


def _exif_has_gps(exif):
    if not exif:
        return False
    try:
        parsed = Image.Exif()
        parsed.load(exif)
        return 0x8825 in parsed
    except Exception:  # noqa: BLE001 - EXIF exotique
        return False


def _xmp_has_gps(xmp):
    if not xmp:
        return False
    if isinstance(xmp, str):
        xmp = xmp.encode("utf-8", "ignore")
    upper = bytes(xmp).upper()
    markers = (b"GPS", b"GEOLOCATION", b"IPTC4XMPCORE:LOCATION",
               b"XMP:LOCATION", b"PHOTOSHOP:CITY", b"PHOTOSHOP:COUNTRY",
               b"PHOTOSHOP:STATEPROVINCE")
    return any(marker in upper for marker in markers)


def prepare_metadata(loaded, settings):
    """EXIF/XMP à écrire, et avertissements éventuels.

    L'orientation a déjà été appliquée à l'image : le tag EXIF correspondant
    est retiré pour éviter une double rotation.  ``strip_gps`` supprime l'IFD
    GPS et, si nécessaire, le paquet XMP qui contient encore une localisation.
    """
    if not getattr(settings, "keep_metadata", True):
        return None, None, []
    warnings = []
    exif = loaded.exif
    xmp = loaded.xmp
    strip_gps = bool(getattr(settings, "strip_gps", False))
    parsed = Image.Exif()
    try:
        if exif:
            parsed.load(exif)
        parsed.pop(0x0112, None)  # orientation déjà appliquée
        gps_removed = False
        if strip_gps and 0x8825 in parsed:
            parsed.pop(0x8825, None)
            gps_removed = True
        embedded = parsed.get(700)
        if isinstance(embedded, bytes):
            if strip_gps and _xmp_has_gps(embedded):
                xmp = None
                gps_removed = True
            elif xmp is None:
                xmp = embedded
        # Le XMP est transporté séparément (paramètre xmp, chunk PNG iTXt ou
        # tag EXIF 700 selon le format) : on évite de le dupliquer ici.
        parsed.pop(700, None)
        if gps_removed:
            warnings.append("position GPS retirée des métadonnées")
        if xmp:
            if isinstance(xmp, str):
                xmp = xmp.encode("utf-8")
            if strip_gps and _xmp_has_gps(xmp):
                xmp = None
                warnings.append("paquet XMP contenant une position GPS retiré")
        exif = parsed.tobytes() if parsed else None
    except Exception:  # noqa: BLE001 - EXIF exotique : ne pas bloquer
        warnings.append("métadonnées EXIF illisibles : elles ne sont pas "
                        "conservées")
        exif = None
        xmp = None
    return exif, xmp, warnings


def encode(image, format_key, quality=85, icc_profile=None,
           background="#FFFFFF", exif=None, xmp=None, dpi=None):
    """Encode l'image en mémoire et retourne les octets du fichier."""
    image_format = formats.get_format(format_key)
    if image_format.key == "heic" and not _ensure_heif():
        raise ImageError("encodage HEIC impossible : la bibliothèque "
                         "pillow-heif est absente.")
    prepared = _prepare_for_format(image, image_format, background)
    buffer = io.BytesIO()
    if (xmp and image_format.key in EXIF_FORMATS
            and image_format.key not in XMP_FORMATS):
        # TIFF/HEIC : pas de paquet XMP séparé, on le loge dans l'EXIF 700.
        try:
            parsed = Image.Exif()
            if exif:
                parsed.load(exif)
            parsed[700] = xmp
            exif = parsed.tobytes()
        except Exception:  # noqa: BLE001 - mieux vaut écrire l'image
            pass
    params = {}
    if image_format.key == "jpeg":
        params.update(quality=max(1, min(100, int(quality))), optimize=True,
                      progressive=True)
    elif image_format.key == "webp":
        params.update(quality=max(1, min(100, int(quality))), method=4)
    elif image_format.key == "heic":
        params.update(quality=max(1, min(100, int(quality))))
    elif image_format.key == "avif":
        params.update(quality=max(1, min(100, int(quality))))
    elif image_format.key == "png":
        params.update(optimize=True)
    elif image_format.key == "tiff":
        params.update(compression="tiff_deflate")
        # Pillow/Pillow-SIMD échoue en TIFF compressé quand l'IFD GPS est
        # présent (offset LONG8 invalide). On privilégie les métadonnées.
        if _exif_has_gps(exif):
            params.pop("compression", None)
    if icc_profile and image_format.key in ("jpeg", "png", "webp", "avif",
                                            "heic"):
        params["icc_profile"] = icc_profile
    if exif and image_format.key in EXIF_FORMATS:
        params["exif"] = exif
    if xmp and image_format.key in XMP_FORMATS:
        params["xmp"] = xmp
    if xmp and image_format.key == "png":
        info = PngImagePlugin.PngInfo()
        text = xmp.decode("utf-8", "replace") if isinstance(xmp, bytes) else xmp
        info.add_itxt("XML:com.adobe.xmp", text)
        params["pnginfo"] = info
    if dpi and image_format.key in ("jpeg", "png", "tiff"):
        try:
            params["dpi"] = (round(float(dpi[0])), round(float(dpi[1])))
        except (TypeError, ValueError, IndexError):
            pass
    try:
        prepared.save(buffer, format=image_format.pillow_format, **params)
    except (OSError, ValueError, RuntimeError) as error:
        raise ImageError("encodage %s impossible : %s"
                         % (image_format.label, error)) from error
    return buffer.getvalue()


def render(path, settings, format_key, quality=None, icc_profile=None,
           use_cache=True):
    """Décode, transforme et encode ; renvoie ``(octets, largeur, hauteur)``."""
    loaded = load(path, use_cache=use_cache)
    image = apply_transform(loaded.image, settings)
    exif, xmp, metadata_warnings = prepare_metadata(loaded, settings)
    data = encode(image, format_key,
                  quality if quality is not None else settings.quality,
                  icc_profile=loaded.icc_profile or icc_profile,
                  exif=exif, xmp=xmp,
                  dpi=loaded.dpi if settings.keep_metadata else None)
    return (data, image.width, image.height,
            list(loaded.warnings) + metadata_warnings)


#: Formats dont l'aperçu est encodé tel quel (Qt sait les relire).
PREVIEW_ENCODED_FORMATS = ("jpeg", "webp", "png")


def preview(path, settings, max_side=PREVIEW_MAX_SIDE, format_key=None,
            use_cache=True):
    """Aperçu graphique de la transformation.

    L'aperçu est encodé dans le format cible (JPEG, WebP ou PNG) afin de
    montrer les artefacts de compression quand la qualité baisse ; pour les
    autres formats, un PNG sans perte est utilisé.  ``format_key`` sert aussi
    à simuler l'aplatissement de la transparence.  Retourne ``(octets,
    largeur, hauteur, avertissements)``.
    """
    loaded = load(path, use_cache=use_cache)
    image = apply_transform(loaded.image, settings)
    output_width, output_height = image.size
    if max(image.size) > max_side:
        image = image.copy()
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    if format_key:
        image = _prepare_for_format(image, formats.get_format(format_key))
        if format_key in PREVIEW_ENCODED_FORMATS:
            try:
                data = encode(image, format_key, settings.quality)
                return data, output_width, output_height, loaded.warnings
            except ImageError:
                pass
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue(), output_width, output_height, loaded.warnings


def _png_bytes(image, max_side):
    output_width, output_height = image.size
    if max(image.size) > max_side:
        image = image.copy()
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue(), output_width, output_height


def _raw_embedded_thumbnail(path):
    """Vignette JPEG/bitmap déjà présente dans un RAW (rapide)."""
    if not raw_available():
        return None
    try:
        with rawpy.imread(path) as raw:
            thumb = raw.extract_thumb()
    except Exception:  # noqa: BLE001 - certains RAW n'ont pas de vignette
        return None
    try:
        if thumb.format == rawpy.ThumbFormat.JPEG:
            with Image.open(io.BytesIO(thumb.data)) as opened:
                opened.load()
                image = opened.copy()
            image = ImageOps.exif_transpose(image)
        elif thumb.format == rawpy.ThumbFormat.BITMAP:
            image = Image.fromarray(thumb.data)
        else:
            return None
    except Exception:  # noqa: BLE001 - vignette illisible : repli plein format
        return None
    if image.mode in ("P", "PA"):
        image = image.convert("RGBA" if _has_alpha(image) else "RGB")
    elif image.mode not in ("RGB", "RGBA", "L"):
        image = image.convert("RGB")
    return image


def source_preview(path, max_side=PREVIEW_MAX_SIDE, use_cache=True):
    """Aperçu de l'image d'origine, sans transformation ni compression.

    Pour un RAW, la vignette embarquée est utilisée quand elle existe : c'est
    beaucoup plus rapide qu'un décodage complet.  Retourne ``(octets PNG,
    largeur, hauteur, avertissements)``.
    """
    if is_raw(path):
        image = _raw_embedded_thumbnail(path)
        # Une vignette minuscule (vieil appareil) donnerait un aperçu inutile
        # pour le recadrage : dans ce cas seulement, décoder le RAW en entier.
        minimum = min(800, max_side)
        if image is not None and max(image.size) >= minimum:
            data, width, height = _png_bytes(image, max_side)
            return data, width, height, []
    loaded = load(path, use_cache=use_cache)
    data, width, height = _png_bytes(loaded.image, max_side)
    return data, width, height, loaded.warnings


def estimate(path, settings, format_key, use_cache=True):
    """Poids estimé du fichier final, sans écrire sur le disque."""
    data, width, height, _warnings = render(path, settings, format_key,
                                            use_cache=use_cache)
    return len(data), width, height


@keep_awake
def convert(source, dest, format_key, settings, progress=None, cancel=None,
            use_cache=True):
    """Convertit ``source`` vers ``dest`` et retourne un compte rendu."""
    source = os.fspath(source)
    dest = os.fspath(dest)
    if not os.path.isfile(source):
        raise ImageError("fichier introuvable : %s" % source)
    if same_path(source, dest):
        raise ImageError("le fichier de sortie ne peut pas être la source")
    if is_cancelled(cancel):
        raise Cancelled()
    directory = os.path.dirname(os.path.abspath(dest))
    if directory and not os.path.isdir(directory):
        raise ImageError("dossier de sortie introuvable : %s" % directory)

    image_format = formats.get_format(format_key)
    started = time.time()
    source_size = os.path.getsize(source)
    _report(progress, 0.05, "lecture de l'image…")
    loaded = load(source, use_cache=use_cache)
    if is_cancelled(cancel):
        raise Cancelled()
    _report(progress, 0.3, "application des transformations…")
    image = apply_transform(loaded.image, settings)
    if is_cancelled(cancel):
        raise Cancelled()
    _report(progress, 0.6, "encodage %s…" % image_format.label)
    exif, xmp, metadata_warnings = prepare_metadata(loaded, settings)
    data = encode(image, format_key, settings.quality,
                  icc_profile=loaded.icc_profile,
                  exif=exif, xmp=xmp,
                  dpi=loaded.dpi if settings.keep_metadata else None)
    if is_cancelled(cancel):
        raise Cancelled()
    _report(progress, 0.92, "écriture du fichier…")
    try:
        ensure_space(directory or ".", len(data), "l'image")
    except SpaceError as error:
        raise ImageError(str(error)) from error
    cleanup_temporary(directory or ".")

    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(
            dir=directory or ".", prefix=".convertia-",
            suffix=image_format.extension)
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(temporary, 0o666 & ~_umask())
        os.replace(temporary, dest)
        temporary = None
    except OSError as error:
        raise ImageError("écriture impossible : %s" % error) from error
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

    _report(progress, 1.0, "terminé")
    size = len(data)
    saved = source_size - size
    return {
        "path": dest,
        "format": image_format,
        "size": size,
        "source_size": source_size,
        "source_width": loaded.image.width,
        "source_height": loaded.image.height,
        "width": image.width,
        "height": image.height,
        "delta": saved,
        "ratio": (size / source_size) if source_size else None,
        "elapsed": time.time() - started,
        "warnings": list(loaded.warnings) + metadata_warnings,
    }


def delta_label(before, after):
    """Écart de poids lisible : « −75 % », « +3,2 % » ou « ≈ 0 % »."""
    if not before or after is None:
        return "—"
    ratio = after / before
    change = abs(1.0 - ratio) * 100.0
    if change < 0.5:
        return "≈ 0 %"
    sign = "−" if ratio <= 1 else "+"
    if change < 10:
        return ("%s%.1f %%" % (sign, change)).replace(".", ",")
    return "%s%d %%" % (sign, round(change))


def default_output_path(source, format_key, directory=None):
    """Nom de sortie proposé, sans écraser la source."""
    image_format = formats.get_format(format_key)
    base, extension = os.path.splitext(os.path.basename(source))
    directory = directory or os.path.dirname(os.path.abspath(source))
    candidate = os.path.join(directory, base + image_format.extension)
    if same_path(candidate, source):
        candidate = os.path.join(directory, base + "-converti"
                                 + image_format.extension)
    return candidate


def _umask():
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _report(progress, fraction, message):
    if progress:
        progress(max(0.0, min(1.0, fraction)), message)
