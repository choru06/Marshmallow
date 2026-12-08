"""Selection and one-shot preview state for the offline snapshot interface."""
from datetime import datetime
import os
from pathlib import Path
import re

from settings_snapshots import GROUPS, NAME, Store

BITS = {1: 'appearance', 2: 'accessibility', 4: 'graphics'}
FIELD_LABELS = {
    'flavour': '테마 팔레트', 'appearanceMode': '밝기 모드',
    'nightStartHour': '야간 시작 시간', 'nightEndHour': '야간 종료 시간',
    'fontChoice': '글꼴', 'textScale': '글자 배율', 'highContrast': '고대비',
    'reduceTransparency': '투명도 줄이기', 'animationsEnabled': '애니메이션',
    'reducedMotion': '움직임 줄이기', 'fades': '페이드',
    'graphicsQuality': '그래픽 품질', 'graphicsOnBattery': '배터리 그래픽 정책',
}


def config_path():
    value = Path(os.environ.get('XDG_CONFIG_HOME', ''))
    return value if value.is_absolute() else Path.home() / '.config'


def execute(config, runtime, session, action, *args):
    if action not in ('list', 'create', 'preview', 'restore'):
        raise ValueError('invalid snapshot action')
    if action != 'list' and not session.can_retry():
        raise ValueError('session is not available for offline recovery')
    store = Store(config, runtime)
    try:
        if action == 'list':
            return store.list()
        if action == 'create':
            return store.create()
        if action == 'preview':
            return store.preview(*args)
        return store.restore(*args)
    finally:
        store.close()


class Selection:
    def __init__(self):
        self.rows = []
        self.index = -1
        self.mask = 0
        self.invalidate()

    def invalidate(self):
        self.preview_labels = None
        self._approved = None

    def set_rows(self, rows):
        self.rows = []
        self.index = -1
        self.mask = 0
        self.invalidate()
        for row in rows:
            name = row['id']
            if not NAME.fullmatch(name):
                raise ValueError('invalid snapshot ID')
            try:
                date = datetime.fromtimestamp(row['mtime']).strftime('%Y-%m-%d %H:%M:%S')
            except (ValueError, OSError, OverflowError):
                date = '시간 미확인'
            eligible = row['fileEligible'] is True
            label = f'{date} · {name[5:13]}' + ('' if eligible else ' · 사용 불가')
            self.rows.append({'id': name, 'label': label, 'eligible': eligible})

    def select(self, index):
        if type(index) is not int or not 0 <= index < len(self.rows):
            index = -1
        self.index = index
        self.invalidate()

    @property
    def selected_label(self):
        """Display only the authoritative selection, never an implicitly chosen row."""
        if 0 <= self.index < len(self.rows):
            return self.rows[self.index]['label']
        return ''

    def group(self, bit, checked):
        if bit not in BITS:
            return
        self.mask = self.mask | bit if checked else self.mask & ~bit
        self.invalidate()

    def request(self):
        if not 0 <= self.index < len(self.rows) or not self.rows[self.index]['eligible'] or not self.mask:
            return None
        return self.rows[self.index]['id'], tuple(group for bit, group in BITS.items() if self.mask & bit)

    def accept(self, request, plan):
        self.invalidate()
        if request is None or request != self.request():
            return False
        allowed = {field for group in request[1] for field in GROUPS[group]}
        changed = plan['changed']
        token = plan['token']
        if (not isinstance(changed, list) or any(key not in allowed for key in changed)
                or len(changed) != len(set(changed)) or not re.fullmatch(r'[0-9a-f]{64}', token)):
            raise ValueError('invalid preview')
        self.preview_labels = [FIELD_LABELS[key] for key in changed]
        if changed:
            self._approved = (*request, token)
        return True

    @property
    def applicable(self):
        return self._approved is not None and self._approved[:2] == self.request()

    def take(self, confirmed):
        if confirmed is not True or not self.applicable:
            return None
        approved = self._approved
        self.invalidate()
        return approved
