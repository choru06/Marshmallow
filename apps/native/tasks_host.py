"""Qt adapter for the independent task planner."""
from datetime import date, timedelta
import sqlite3
from PySide6.QtCore import QObject, Property, Slot
from .planning_backup_host import PlanningBackupHost
from .host import AppHost
from .task_store import TaskStore, data_path, valid_task_date


class TasksHost(AppHost):
    def __init__(self, *args, tasks_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        store_path = tasks_path if tasks_path is not None else data_path()
        try:
            self._store = TaskStore(store_path)
        except (OSError, ValueError, sqlite3.Error):
            pass
        self._backup = PlanningBackupHost('tasks', store_path if self._store is not None else None, self)

    @Property(QObject, constant=True)
    def planningBackup(self):
        return self._backup

    @Property(bool, constant=True)
    def tasksAvailable(self):
        return self._store is not None

    def _call(self, name, *args):
        if self._store is None:
            return {'ok': False, 'error': '할 일 저장소를 열 수 없습니다.'}
        try:
            return {'ok': True, 'value': getattr(self._store, name)(*args)}
        except (OSError, ValueError, sqlite3.Error, OverflowError) as error:
            messages = {'conflict': '다른 창에서 변경된 항목입니다. 닫고 새로고침하세요.',
                        'invalid-content': '제목, 프로젝트 및 설명 길이를 확인하세요.',
                        'invalid-checklist': '체크리스트는 - [ ] 또는 - [x] 형식으로 최대 32줄입니다.',
                        'task-limit': '할 일은 최대 2000개입니다.'}
            return {'ok': False, 'error': messages.get(str(error), '입력 내용과 저장소를 확인하세요.')}

    @staticmethod
    def _revision(value):
        if type(value) is float and value.is_integer() and 0 <= value <= 2**53 - 1:
            return int(value)
        return value

    @Slot(result=str)
    def taskToday(self):
        return date.today().isoformat()

    @Slot(str, result=bool)
    def validTaskDate(self, value):
        return valid_task_date(value)

    @Slot(str, str, str, result='QVariantMap')
    def taskView(self, mode, project, query):
        return self._call('view', self.taskToday(), mode, project, query)

    @Slot(str, 'QVariant', str, str, str, str, str, result='QVariantMap')
    def saveTask(self, task_id, revision, title, project, planned, details, checklist):
        return self._call('save', task_id, self._revision(revision), title, project, planned, details, checklist)

    @Slot(str, 'QVariant', bool, result='QVariantMap')
    def completeTask(self, task_id, revision, done):
        return self._call('set_done', task_id, self._revision(revision), done)

    @Slot(int, result=str)
    def taskDateOffset(self, days):
        return (date.today() + timedelta(days=days)).isoformat() if 0 <= days <= 365 else ''

    @Slot(str, str, str, result='QVariantMap')
    def quickAddTask(self, title, project, planned):
        return self._call('quick_add', title, project, planned)

    @Slot('QVariantList', str, result='QVariantMap')
    def rescheduleTasks(self, snapshots, planned):
        try:
            expected = [(row['id'], self._revision(row['revision'])) for row in snapshots]
        except (KeyError, TypeError):
            return {'ok': False, 'error': '선택한 항목을 확인하세요.'}
        return self._call('reschedule', expected, planned)

    @Slot(str, 'QVariant', int, result='QVariantMap')
    def toggleTaskItem(self, task_id, revision, index):
        return self._call('toggle_item', task_id, self._revision(revision), index)

    @Slot(str, 'QVariant', result='QVariantMap')
    def removeTask(self, task_id, revision):
        return self._call('remove', task_id, self._revision(revision))

    def close_store(self):
        self._backup.close()
        if self._store is not None:
            self._store.close()
            self._store = None
