"""Check optional dependencies only when the corresponding app is selected."""
from importlib import import_module

OPTIONAL_MODULES = {'pdf': ('pypdfium2', 'PIL.Image')}


def require_app_runtime(app_name):
    for module in OPTIONAL_MODULES.get(app_name, ()):
        try:
            import_module(module)
        except (ImportError, OSError) as error:
            raise ImportError(f'{app_name}: {module} (python -m pip install pypdfium2==5.8.0 Pillow==12.3.0)') from error
