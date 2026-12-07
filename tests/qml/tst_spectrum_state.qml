// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    Component {
        id: factory
        Shell.SpectrumState { command: ["fixture-spectrum", "--audio-spectrum"] }
    }
    QtObject { id: first }
    QtObject { id: second }
    QtObject { id: third }
    SignalSpy { id: frames; signalName: "levelsChanged" }
    TestCase {
        name: "SharedSpectrum"
        when: windowShown
        function test_shared_worker_and_last_viewer() {
            const state = createTemporaryObject(factory, root);
            verify(state !== null);
            const process = findChild(state, "islandSpectrum");
            verify(process !== null);
            compare(process.running, false);
            state.watch(first, true);
            compare(process.running, true);
            state.watch(first, true);
            state.watch(second, true);
            state.watch(third, true);
            compare(state.viewers.length, 3);
            frames.target = state;
            frames.clear();
            process.stdout.read('{"bars":[2,0.8,0.6,0.4,0.2,-1]}');
            compare(state.levels, [1,0.8,0.6,0.4,0.2,0]);
            compare(frames.count, 1);
            process.stdout.read('{"bars":[1,0.8,0.6,0.4,0.2,0]}');
            process.stdout.read('{"bars":[1,2]}');
            process.stdout.read('{"bars":[1,0,0,0,0,null]}');
            process.stdout.read('invalid');
            compare(frames.count, 1);
            state.watch(first, false);
            state.watch(second, false);
            compare(process.running, true);
            state.watch(third, false);
            compare(process.running, false);
            compare(state.levels, []);
            process.stdout.read('{"bars":[1,1,1,1,1,1]}');
            compare(state.levels, []);
            state.watch(first, true);
            compare(process.running, true);
            process.stdout.read('{"bars":[1,1,1,1,1,1]}');
            process.exited(1, 0);
            compare(state.levels, []);
        }
    }
}
