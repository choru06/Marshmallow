"""Deliver completed worker futures on the owning Qt thread, without polling."""
from weakref import ref, WeakMethod

from PySide6.QtCore import QObject, Signal, Slot, Qt


class FutureDelivery(QObject):
    """One in-flight lane; invalidate queued notifications before teardown."""
    _ready = Signal(object)

    def __init__(self, parent, finish):
        super().__init__(parent)
        self._finish = WeakMethod(finish)
        self._future = None
        self._closed = False
        # Even Future.add_done_callback's inline (already finished) case
        # must not re-enter the host while it publishes its busy state.
        self._ready.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def watch(self, future):
        if self._closed or future is None:
            return
        self._future = future
        delivery_ref = ref(self)

        def ready(done):
            delivery = delivery_ref()
            if delivery is not None:
                try:
                    delivery._ready.emit(done)
                except RuntimeError:
                    # The QObject may have been deleted during teardown.
                    pass

        future.add_done_callback(ready)

    @Slot(object)
    def _deliver(self, future):
        if self._closed or future is not self._future:
            return
        self._future = None
        finish = self._finish()
        if finish is not None:
            finish()

    def close(self):
        self._closed = True
        self._future = None
