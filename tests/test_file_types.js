const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../apps/native/qml/FileTypes.js'), 'utf8')
    .replace(/^\.pragma library\s*/, ''), context);
const marker = context.typeMarker;

test('recognizes common project formats independent of extension case', () => {
    for (const [name, expected] of [
        ['캐릭터.BLEND', '3D'], ['mesh.obj', '3D'], ['surface.mtl', '3D'],
        ['model.fbx', '3D'], ['scene.glTF', '3D'], ['scene.glb', '3D'],
        ['scene.usda', '3D'], ['scene.usdz', '3D'], ['asset.usdc', '3D'],
        ['texture.EXR', 'IMG'], ['texture.png', 'IMG'], ['design.psd', 'IMG'],
        ['notes.md', 'TXT'], ['source.py', 'TXT'], ['report.pdf', 'PDF'],
        ['project.tar.gz', 'ZIP'], ['project.7z', 'ZIP'], ['clip.mp4', 'VID'],
        ['sound.flac', 'AUD'], ['report.docx', 'DOC'], ['sheet.xlsx', 'DOC'],
    ]) assert.equal(marker(name, 'file'), expected, name);
});

test('does not infer a regular file type from directories, links or ambiguous names', () => {
    for (const name of ['.blend', 'file.', 'file', 'file.obj.exe', 'unknown.xyz', '', null])
        assert.equal(marker(name, 'file'), '');
    assert.equal(marker('folder.blend', 'directory'), '');
    assert.equal(marker('texture.png', 'link'), '↗');
    assert.equal(marker('pipe.txt', 'other'), '?');
    assert.equal(marker('file.pdf', undefined), '');
});
