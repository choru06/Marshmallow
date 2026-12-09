# Shell startup integrity — runtime inventory and Qt parser

Current main `a71d92b0f9588771014f91f1316386182dcb86b1`. CI #1398 job 147989453413 failed in Qt 6.10 with RecordingState.qml reserved token at `function validPath(path, native)` (old head line 99); ECMAScript/V8 tests were insufficient to catch QML's reserved identifier. Rename only the argument to nativeBackend; preserve tri-state dispatch, validation regex and call sites. Add native/portal and malformed path coverage to both QML and JS.

CI job 147989453084 reported 11 missing mandatory runtime files. Exact untruncated Git tree of current main compared against both start.sh lists: all 11 registered, only the three intentionally optional update recovery files remain outside inventory. No dangling listed paths. Five new tool pairs grouped as tools in doctor, HabitProgress in shell. No exception or relaxation to test_doctor. Regression explicitly removes a tool and habit module from a fake installation and checks both report groups.

Verification: current Git tree 371 runtime files, 400 required paths (including external assets); existing/new JS lifecycle bodies V8 6/6, 83 assertions. Full Qt parser regression and doctor Python CI pending. No native compositor actions executed. No direct main edit. The prior #1403 also registers HabitProgress.js; merge that single shared inventory addition only once.
