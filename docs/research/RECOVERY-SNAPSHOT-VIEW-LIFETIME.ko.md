# Recovery snapshot view lifetime

Baseline main a71d92b0f9588771014f91f1316386182dcb86b1. Runtime recovery job 147993008590 in #1403 completed the preceding tests but reported `Connections ... onSnapshotChanged ... no signal of the target matches the name` in RecoverySnapshots.qml and then `chooser.count 0 != 1` in test_snapshot_chooser_label_tracks_selection_and_refresh. Earlier runs also reported exit 139. No native stack for the earlier crash; do not treat it as proven to have the same cause.

- Cache the lazy-created QObject subclass for the process lifetime instead of generating a new Qt metaobject with the same class name for each controller. Keep Qt imports lazy.
- Separate catalog notifications from selection/preview notifications. The QML ComboBox consumes a typed QStringList; controller remains sole owner of snapshot IDs, eligibility and approval token. A selection/checkbox/preview update no longer replaces the catalog model. Closing the catalog or changing the list closes the old popup; collapsing retires explicit checkbox approval and disables restore until reopened and checked again.
- Test teardown destroys the engine synchronously before releasing its Python controller; worker shutdown precedes destruction. Do not assume a timed event loop wait processes deferred deletes.
- Tests cover repeated type identity, separate list signal, explicit approval on reopen, existing selection/preview/restore. No diagnostic warning suppression, no forced test skip, no settings mutation outside fixtures.

References: Qt 6.12 ComboBox single-role models (https://doc.qt.io/qt-6/qml-qtquick-controls-combobox.html), QQmlApplicationEngine root ownership (https://doc.qt.io/qt-6/qqmlapplicationengine.html). Actual Qt CI pending; no claim that prior intermittent segmentation fault is solved.

Self-review: guard early QML initialization of the popup and reject an invalid catalog atomically (empty list + invalidated selection), rather than publishing partially parsed rows. Regression checks that an invalid refresh leaves no row or approval. No runtime result claimed before CI.
