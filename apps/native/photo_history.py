"""Bounded undo/redo of immutable photo edit recipes, not image buffers."""


class EditHistory:
    def __init__(self, initial, limit=64):
        if limit < 1:
            raise ValueError('invalid history limit')
        self.limit = limit
        self.reset(initial)

    def reset(self, initial):
        self._past = []
        self._future = []
        self.current = initial

    @property
    def can_undo(self):
        return bool(self._past)

    @property
    def can_redo(self):
        return bool(self._future)

    def push(self, recipe):
        if recipe == self.current:
            return False
        self._past.append(self.current)
        if len(self._past) > self.limit:
            del self._past[0]
        self._future.clear()
        self.current = recipe
        return True

    def undo(self):
        if self.can_undo:
            self._future.append(self.current)
            self.current = self._past.pop()
        return self.current

    def redo(self):
        if self.can_redo:
            self._past.append(self.current)
            self.current = self._future.pop()
        return self.current
