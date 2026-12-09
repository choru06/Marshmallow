"""Qt font catalog adapter; never installs, removes or opens font files."""
import sqlite3
from PySide6.QtCore import Property, Signal, Slot
from PySide6.QtGui import QFontDatabase, QRawFont
from .host import AppHost
from .font_catalog import Favorites, FontSearchIndex, catalog, data_path, valid_name


class FontsHost(AppHost):
    fontsChanged = Signal()
    favoritesChanged = Signal()

    def __init__(self, *args, fonts_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._families = []
        self._search = FontSearchIndex(self._families)
        self._writing = {}
        self._limited = False
        self._store = None
        self._favorites = set()
        self._status = ''
        try:
            self._store = Favorites(fonts_path if fonts_path is not None else data_path())
            self._favorites = self._store.names()
        except (OSError, ValueError, sqlite3.Error):
            if self._store is not None:
                self._store.close()
                self._store = None
            self._status = '즐겨찾기 저장소를 열 수 없습니다. 글꼴 탐색은 가능합니다.'
        self.refreshFonts()

    @Property('QVariantList', notify=fontsChanged)
    def fontFamilies(self):
        return self._families

    @Property(bool, notify=fontsChanged)
    def fontsLimited(self):
        return self._limited

    @Property(bool, notify=favoritesChanged)
    def favoritesAvailable(self):
        return self._store is not None

    @Property(str, notify=favoritesChanged)
    def fontStatus(self):
        return self._status

    @Slot()
    def refreshFonts(self):
        self._families, self._limited = catalog(
            name for name in QFontDatabase.families() if not QFontDatabase.isPrivateFamily(name))
        self._search = FontSearchIndex(self._families)
        self._writing.clear()
        self.fontsChanged.emit()
        self.refreshFontFavorites()

    @Slot()
    def refreshFontFavorites(self):
        if self._store is None:
            return
        before = self._favorites, self._status
        try:
            self._favorites = self._store.names()
            self._status = ''
        except (OSError, ValueError, sqlite3.Error):
            self._status = '즐겨찾기를 다시 읽지 못했습니다.'
        # A window gaining focus is not a catalog change. Avoid rebuilding
        # the QML list (and its focused delegate) when nothing changed.
        if before != (self._favorites, self._status):
            self.favoritesChanged.emit()

    @Slot(str, bool, result='QVariantList')
    def filterFonts(self, query, only_favorites):
        try:
            return self._search.filter(self._favorites, query, only_favorites)
        except ValueError:
            return []

    @Slot(str, bool, str, result='QVariantList')
    def filterFontsByScript(self, query, only_favorites, script):
        rows = self.filterFonts(query, only_favorites)
        systems = {'korean': QFontDatabase.WritingSystem.Korean,
                   'latin': QFontDatabase.WritingSystem.Latin,
                   'japanese': QFontDatabase.WritingSystem.Japanese,
                   'simplified': QFontDatabase.WritingSystem.SimplifiedChinese,
                   'traditional': QFontDatabase.WritingSystem.TraditionalChinese}
        if script == 'all':
            return rows
        target = systems.get(script)
        if target is None:
            return []
        result = []
        for row in rows:
            family = row['family']
            if family not in self._writing:
                self._writing[family] = set(QFontDatabase.writingSystems(family))
            if target in self._writing[family]:
                result.append(row)
        return result

    @Slot(str, str, str, result='QVariantMap')
    def fontCoverage(self, family, style, sample):
        if family not in self._families or style not in self.fontStyles(family) or len(sample) > 512:
            return {'available': False}
        raw = QRawFont.fromFont(QFontDatabase.font(family, style, 24))
        if not raw.isValid():
            return {'available': False}
        characters = tuple(dict.fromkeys(c for c in sample if c.isprintable() and not c.isspace()))
        missing = [c for c in characters if not raw.supportsCharacter(ord(c))]
        return {'available': True, 'total': len(characters), 'missing': len(missing),
                'examples': ''.join(missing[:24]), 'resolved': raw.familyName()}

    @Slot(str, result='QVariantList')
    def fontStyles(self, family):
        if family not in self._families:
            return []
        return list(dict.fromkeys(s for s in QFontDatabase.styles(family) if valid_name(s)))[:128]

    @Slot(str, bool, result=bool)
    def setFontFavorite(self, family, enabled):
        if self._store is None or family not in self._families:
            return False
        try:
            self._store.set(family, enabled)
            self.refreshFontFavorites()
            return True
        except (OSError, ValueError, sqlite3.Error):
            self._status = '즐겨찾기를 저장하지 못했습니다. 최대 512개까지 저장할 수 있습니다.'
            self.favoritesChanged.emit()
            return False

    def close_store(self):
        if self._store is not None:
            self._store.close()
            self._store = None
