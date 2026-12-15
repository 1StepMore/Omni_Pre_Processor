import os
import threading
from pathlib import Path
from typing import Any

from opp.config.constants import DEFAULT_CONFIG_NAME
from opp.logger import logger

#: Top-level keys that identify a YAML file as an OPP config. A file that
#: carries none of them is not an OPP config (same identity notion as
#: ``opp doctor``, #203). ``opp_config.yaml`` (legacy) carries ``html``.
OPP_CONFIG_IDENTITY_KEYS: frozenset[str] = frozenset({"html", "ocr"})


class OPPConfigError(Exception):
    """A config file could not be used (OPP#206).

    ``code`` is the stable CLI error code: ``OPP_CONFIG_NOT_FOUND`` when the
    path does not exist, ``OPP_CONFIG_INVALID`` when it cannot be parsed or
    is not an OPP config. Explicitly requested configs must either be used
    or fail loudly - never silently fall back to the default config.
    """

    def __init__(self, message: str, code: str = "OPP_CONFIG_INVALID") -> None:
        super().__init__(message)
        self.code = code


def validate_config_file(config_path: Path) -> dict[str, Any]:
    """Load and validate an explicitly requested config file.

    Raises :class:`OPPConfigError` with ``OPP_CONFIG_NOT_FOUND`` when the
    path does not exist and ``OPP_CONFIG_INVALID`` when the YAML cannot be
    parsed or is not an OPP config (non-mapping / no OPP identity key).
    """
    config_path = Path(config_path)
    if not config_path.exists():
        raise OPPConfigError(
            f"config file not found: {config_path}",
            code="OPP_CONFIG_NOT_FOUND",
        )
    try:
        import yaml

        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except Exception as exc:  # any unreadable YAML is invalid
        raise OPPConfigError(
            f"cannot parse config {config_path}: {type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(data, dict) or not data:
        raise OPPConfigError(
            f"config {config_path} must be a non-empty YAML mapping, "
            f"got {type(data).__name__}"
        )
    if not (set(data) & OPP_CONFIG_IDENTITY_KEYS):
        raise OPPConfigError(
            f"config {config_path} is missing required key(s): "
            f"at least one of {', '.join(sorted(OPP_CONFIG_IDENTITY_KEYS))}"
        )
    return data


class OPPConfig:
    _instance: "OPPConfig | None" = None
    _lock = threading.Lock()

    def __init__(self, config_path: Path | None = None):
        # OPP#206: remember whether the path was explicit. An explicit path
        # must be used or fail; only a discovered path may fall back.
        self._explicit_path = config_path is not None
        self.config_path = config_path or self._find_config()
        self._config: dict[str, Any] = {}
        self._load()

    @classmethod
    def get_instance(cls) -> "OPPConfig":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls):
        with cls._lock:
            cls._instance = None

    def _find_config(self) -> Path:
        """Locate the OPP config, with 4-tier fallback.

        Tier 1: $OPP_CONFIG_PATH (explicit env override)
        Tier 2: config/default.yaml (or .yml) at CWD or repo root
        Tier 3: opp_config.yaml at CWD or repo root (deprecated, warns)
        Tier 4: the default.yaml shipped inside the package (wheel installs)

        Raises FileNotFoundError if no candidate exists.
        """
        import warnings

        # Tier 1: explicit env override
        env_path = os.environ.get("OPP_CONFIG_PATH")
        if env_path:
            candidate = Path(env_path)
            if candidate.exists():
                return candidate

        # Tier 2: bundled config/default.yaml
        # Walk up from __file__ to find repo root (handles editable installs
        # where __file__ is at src/opp/config/__init__.py and config/ sits at
        # the project root, one level above src/).
        candidates = [Path.cwd()]
        _f = Path(__file__).resolve().parent  # start from config/ dir
        for _ in range(5):  # max 5 levels up
            candidates.append(_f)
            _f = _f.parent
        seen = set()
        for base in candidates:
            base_s = str(base.resolve())
            if base_s in seen:
                continue
            seen.add(base_s)
            for rel in [DEFAULT_CONFIG_NAME, "config/default.yml"]:
                candidate = base / rel
                if candidate.exists():
                    return candidate

        # Tier 3: legacy opp_config.yaml (back-compat with deprecation warning)
        seen = set()
        for base in candidates:
            base_s = str(base.resolve())
            if base_s in seen:
                continue
            seen.add(base_s)
            candidate = base / "opp_config.yaml"
            if candidate.exists():
                warnings.warn(
                    f"opp_config.yaml is deprecated; migrate to {DEFAULT_CONFIG_NAME}",
                    DeprecationWarning,
                    stacklevel=2,
                )
                return candidate

        # Tier 4 (lowest priority): the default config shipped inside the
        # package itself. A wheel has no repo root, so the walk above cannot
        # see the repo-level config/ directory; hatch force-includes a copy at
        # opp/config/default.yaml (OPP#200). Everything a user provides -
        # $OPP_CONFIG_PATH, CWD/repo config/default.yaml, legacy
        # opp_config.yaml - still wins over this built-in copy.
        packaged = Path(__file__).resolve().parent / "default.yaml"
        if packaged.exists():
            return packaged

        raise FileNotFoundError(
            "No OPP config found. Set OPP_CONFIG_PATH or place "
            f"{DEFAULT_CONFIG_NAME} in repo root or CWD."
        )

    def _load(self):
        if self._explicit_path:
            # OPP#206: an explicitly requested config is never replaced by
            # the default one. validate_config_file raises OPPConfigError
            # (NOT_FOUND / INVALID) instead of silently degrading.
            self._config = validate_config_file(self.config_path)
            return

        if not self.config_path.exists():
            self._config = self._default_config()
            return

        try:
            import yaml
            with open(self.config_path, "r", encoding="utf-8") as f:
                self._config = yaml.safe_load(f) or {}
        except Exception as e:  # noqa: BLE001 - warn and fall back to defaults
            logger.warning(f"Failed to load config from {self.config_path}: {e}")
            self._config = self._default_config()

    def _default_config(self) -> dict[str, Any]:
        return {
            "pdf": "simple",
            "html": "simple",
        }

    def get_extractor_mode(self, fmt: str) -> str:
        return self._config.get(fmt, "simple")


def load_config(config_path: Path | None = None) -> OPPConfig:
    """Load config and make it the process-wide instance.

    Storing the instance matters for ``--config``: ``get_config()`` (used by
    extractors) must see the SAME file the CLI was given instead of
    re-discovering a default and silently ignoring the explicit path
    (OPP#206).
    """
    config = OPPConfig(config_path)
    with OPPConfig._lock:
        OPPConfig._instance = config
    return config


def get_config() -> OPPConfig:
    return OPPConfig.get_instance()


def is_table_paragraph_units_enabled() -> bool:
    """Return True if per-paragraph table units are enabled.

    Reads the ``OPP_TABLE_PARAGRAPH_UNITS`` environment variable at CALL
    time (never cached at import time) so tests can monkeypatch it. Truthy
    values are exactly ``1``, ``true``, ``yes`` and ``on``, compared
    case-insensitively after stripping surrounding whitespace. Unset, empty,
    or unrecognized values are OFF (the default), which preserves the legacy
    whole-cell ``table_{t}_r{r}_c{c}`` behavior byte-for-byte.
    """
    val = os.environ.get("OPP_TABLE_PARAGRAPH_UNITS", "").strip().lower()
    return val in ("1", "true", "yes", "on")
