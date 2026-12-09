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


test('name draft validates UTF-8 bytes and backend whitespace without normalizing spelling',()=>{
    for(const [value,bytes,error] of [
        ['a'.repeat(255),255,''],['a'.repeat(256),256,'too-long'],
        ['한'.repeat(85),255,''],['한'.repeat(86),258,'too-long'],
        ['😀'.repeat(63)+'abc',255,''],['😀'.repeat(64),256,'too-long'],
        ['é',2,''],['e\u0301',3,''],['\ufeffa',4,''],['a\ufeff',4,''],
        ['a\u00a0b',4,''],['',0,'invalid'],['.',1,'invalid'],['..',2,'invalid'],
        [' a',2,'invalid'],['a\u00a0',3,'invalid'],['a\u3000',4,'invalid'],
        ['a/b',3,'invalid'],['a\u202eb',5,'invalid'],['a\u0000b',3,'invalid']
    ]) assert.deepEqual({...context.nameDraft(value)},{bytes,error},value.slice(0,10));
    for(const value of [null,42,{},'\ud800','\udc00']) assert.equal(context.nameDraft(value).error,'invalid');
});
test('rename selection retains compound suffixes and UTF-16 stem positions',()=>{
    for(const [name,kind,suffix] of [
        ['😀model.BLEND','file','.BLEND'],['archive.tar.GZ','file','.tar.GZ'],
        ['archive.tar.bz2','file','.tar.bz2'],['archive.tar.xz','file','.tar.xz'],
        ['archive.tar.zst','file','.tar.zst'],['.profile','file',''],['..hidden','file',''],
        ['.config.json','file','.json'],['file.','file',''],['folder.blend','directory',''],
        ['scene.blend1','file','.blend1'],['.tar.gz','file','.gz']
    ]){
        assert.equal(context.renameSuffix(name,kind),suffix);
        assert.equal(context.renameSelectionEnd(name,kind),name.length-suffix.length);
    }
});
