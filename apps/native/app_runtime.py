"""Check optional dependencies only when the corresponding app is selected."""
from importlib import import_module
from .app_catalog import APPS

OPTIONAL_MODULES = {app.id: app.optional for app in APPS if app.optional}
OPTIONAL_PACKAGES = {app.id: app.packages for app in APPS if app.optional}


def require_app_runtime(app_name):
    for module in OPTIONAL_MODULES.get(app_name, ()):
        try:
            import_module(module)
        except (ImportError, OSError) as error:
            raise ImportError(f'{app_name}: {module} (python -m pip install {OPTIONAL_PACKAGES[app_name]})') from error
