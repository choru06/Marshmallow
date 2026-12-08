"""Check optional dependencies only when the corresponding app is selected."""
from importlib import import_module

OPTIONAL_MODULES = {
    'pdf': ('pypdfium2', 'PIL.Image'),
    'video': ('PySide6.QtMultimedia',),
    'music': ('PySide6.QtMultimedia', 'mutagen', 'PIL.Image'),
    'reference': ('PIL.Image',),
}
OPTIONAL_PACKAGES = {
    'pdf': 'pypdfium2==5.8.0 Pillow==12.3.0',
    'video': 'PySide6-Addons==6.12.1',
    'music': 'PySide6-Addons==6.12.1 mutagen==1.47.0 Pillow==12.3.0',
    'reference': 'Pillow==12.3.0',
}


def require_app_runtime(app_name):
    for module in OPTIONAL_MODULES.get(app_name, ()):
        try:
            import_module(module)
        except (ImportError, OSError) as error:
            raise ImportError(f'{app_name}: {module} (python -m pip install {OPTIONAL_PACKAGES[app_name]})') from error
