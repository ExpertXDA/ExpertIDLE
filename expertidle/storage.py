"""Lossless text loading, conflict-aware atomic writes, and local settings."""
from __future__ import annotations
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import tokenize
from dataclasses import dataclass
from .qtui.presets import DEFAULT_THEME, DEFAULT_ANIMATION_PRESET
from .profile_json import JsonLimits, decode_json
from .profile_storage import ProfileDirectory

MAX_FILE_BYTES = 2 * 1024 * 1024
SETTINGS_JSON_LIMITS = JsonLimits(max_bytes=4 * 1024 * 1024, max_depth=24,
                                  max_nodes=100000, max_string_bytes=1024 * 1024)

class FileChangedError(OSError):
    """The on-disk file has changed since it was last read."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    """Replace the resolved target atomically, without truncating it first."""
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    old_mode = path.stat().st_mode if path.exists() else None
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if old_mode is not None:
            os.chmod(temporary, old_mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@dataclass
class TextFile:
    path: Path | None = None
    encoding: str = "utf-8"
    newline: str = "\n"
    fingerprint: str | None = None

    @classmethod
    def load(cls, path: Path) -> tuple[TextFile, str]:
        path = path.expanduser().resolve()
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("В этой версии открываются текстовые файлы размером до 2 МиБ.")
        raw = path.read_bytes()
        if b"\x00" in raw:
            raise ValueError("Это двоичный файл. Он не будет открыт как текст.")
        if path.suffix.lower() in {".py", ".pyw"}:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        else:
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        decoded = raw.decode(encoding)
        # Do not silently normalize files containing a mixture of newline types.
        crlf = decoded.count("\r\n")
        bare_lf = decoded.count("\n") - crlf
        bare_cr = decoded.count("\r") - crlf
        if sum(bool(n) for n in (crlf, bare_lf, bare_cr)) > 1:
            raise ValueError("В файле смешаны окончания строк CRLF/LF/CR. Сначала нормализуй их в другом редакторе: ExpertIDLE не станет менять их молча.")
        newline = "\r\n" if crlf else ("\r" if bare_cr else "\n")
        text = decoded.replace("\r\n", "\n").replace("\r", "\n")
        return cls(path, encoding, newline, digest(raw)), text

    def changed_on_disk(self) -> bool:
        if self.path is None or self.fingerprint is None:
            return False
        try:
            return digest(self.path.read_bytes()) != self.fingerprint
        except FileNotFoundError:
            return True

    def save(self, text: str, path: Path | None = None, *, force: bool = False) -> None:
        target = (path or self.path)
        if target is None:
            raise ValueError("Не выбрано имя файла.")
        target = target.expanduser().resolve()
        if target == self.path and not force and self.changed_on_disk():
            raise FileChangedError("Файл изменён или удалён другой программой.")
        raw = text.replace("\n", self.newline).encode(self.encoding)
        # A changed PEP 263 cookie must agree with the bytes we are about to save.
        if target.suffix.lower() in {".py", ".pyw"}:
            detected, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
            if raw.decode(detected).replace("\r\n", "\n").replace("\r", "\n") != text:
                raise UnicodeError("Объявленная кодировка не совпадает с кодировкой файла.")
        atomic_write(target, raw)
        self.path, self.fingerprint = target, digest(raw)


def config_directory() -> Path:
    override = os.environ.get("EXPERTIDLE_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "ExpertIDLE"
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "expertidle"


DEFAULTS = {"console_squeeze": True, "theme": DEFAULT_THEME, "accent": "cyan", "font_size": 13,
            "animation_preset": DEFAULT_ANIMATION_PRESET, "first_run_complete": False,
            "visual_schema": 1, "custom_themes": {}, "animation_effects": {}, "motion_intensity": 65,
            "font_family": "", "indent_width":4, "project": "", "files": [], "active": "",
            "geometry": "1400x900", "interpreter": "", "wrap": False, "recent_projects": [],
            "reduced_motion": False, "brand_revision": 4, "motion_speed":1.0, "minimap":True, "minimap_layers":{},
            "guides":True, "focus_block":True, "smooth_scroll":True, "live_insights":True,
            "aurora_enabled":True, "palette_blur":True, "soft_shadows":True,
            "glass_enabled":True, "glass_density":0.82, "window_tint":76, "dialog_blur":24, "windows_backdrop":"auto", "tab_animations":True, "surface_animations":True, "interaction_animations":True, "motion_quality":"auto", "high_contrast":False, "git_gutter":True,
            "layout":"studio", "right_tab":"variables", "bottom_tab":"console",
            "right_width":310, "sidebar_width":230, "console_height":250,
            "breakpoints":{}, "watches":[], "pinned":[], "window_maximized":False, "qt_state":"", "qt_geometry":"", "qt_layouts":{}, "run_arguments":[], "exception_break":"uncaught",
            "trusted_test_projects":[], "test_runs":[], "test_favorites":{}}


class Settings:
    def __init__(self, directory: Path | None = None):
        self.profile = ProfileDirectory(directory or config_directory())
        self.directory = self.profile.path
        self.path = self.directory / "settings-0.3.json"
        self.data = copy.deepcopy(DEFAULTS)
        value = None
        name = self.path.name
        try:
            try:
                raw = self.profile.read_bytes(name, SETTINGS_JSON_LIMITS.max_bytes)
            except FileNotFoundError:
                name = "settings.json"
                raw = self.profile.read_bytes(name, SETTINGS_JSON_LIMITS.max_bytes)
            decoded = decode_json(raw, SETTINGS_JSON_LIMITS)
            if type(decoded) is not dict:
                raise ValueError('Settings JSON must be an object.')
            value = decoded
            for key, default in DEFAULTS.items():
                if key in value and isinstance(value[key], type(default)):
                    self.data[key] = value[key]
        except ValueError:
            try:
                self.profile.quarantine(name)
            except OSError:
                pass
        except OSError:
            pass
        # Upgrade only old configurations: preserve file/interpreter settings.
        if value is not None and ("brand_revision" not in value or self.data["brand_revision"] < 2):
            self.data["brand_revision"]=2  # Retain an explicit user theme and accent.
        if self.data["windows_backdrop"] not in ("auto", "acrylic", "mica", "off", "transparent"):self.data["windows_backdrop"]="off"
        self.data["glass_density"] = min(1.0, max(.65, self.data["glass_density"]))
        from .visual_settings import glass_controls
        self.data.update(glass_controls(self.data))
        self.data["font_size"] = min(28, max(10, self.data["font_size"]))
        self.data["files"] = [x for x in self.data["files"] if isinstance(x, str)][:30]
        self.data['trusted_test_projects']=[x for x in self.data['trusted_test_projects'] if isinstance(x,str) and 0<len(x)<=4096][:32]
        self.data['test_runs']=[x for x in self.data['test_runs'] if isinstance(x,dict)][:12]
        self.data['test_favorites']={str(key):[x for x in value if isinstance(x,str)][:1000] for key,value in list(self.data['test_favorites'].items())[:32] if isinstance(key,str) and isinstance(value,list)}
        layer_keys={'code','diagnostics','search','breakpoints','debug','git','bookmarks','trace'}
        self.data['minimap_layers']={key:value for key,value in self.data['minimap_layers'].items() if key in layer_keys and type(value) is bool}
        from .recent_projects import normalize
        self.data['recent_projects']=normalize(self.data['recent_projects'],legacy=self.data['project'])
        # Existing profiles must not receive a first-run wizard on an update.
        if value is not None and 'visual_schema' not in value:
            self.data['first_run_complete']=True
        from .visual_settings import validate_tokens,validate_effects,theme_names
        accepted={}
        for name,tokens in list(self.data['custom_themes'].items())[:40]:
            try:
                if not isinstance(name,str) or not 1<=len(name)<=80 or name in theme_names():continue
                accepted[name]=validate_tokens(tokens)
            except (ValueError,TypeError):continue
        self.data['custom_themes']=accepted
        if self.data['theme'] not in theme_names(accepted):self.data['theme']='Expert Night'
        try:self.data['animation_effects']=validate_effects(self.data['animation_effects'])
        except (ValueError,TypeError):self.data['animation_effects']={}
        self.data['motion_intensity']=min(100,max(0,self.data['motion_intensity']))


    def save(self) -> None:
        self.profile.atomic_write(
            "settings-0.3.json",
            json.dumps(self.data, ensure_ascii=False, indent=2).encode("utf-8"),
        )
