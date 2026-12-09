// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/AudioDeviceLogic.js'), 'utf8');
const logic = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({deviceCandidates, hardwareDevices, playbackStreams, isVirtual, deviceLabel, deviceKind, kindText,'
    + ' kindSymbol, streamLabel, streamDisplayLabel, streamDisplayLabels, streamIconKeys, percent, liveNode, adjustableNode, microphoneTestSerial, microphoneTestLevel, filterStreams})');

// Arrays made inside the vm context have another Array prototype.
const plain = value => JSON.parse(JSON.stringify(value));
const node = (id, fields = {}) => Object.assign({id, name: '', description: '', nickname: '', isSink: true,
    isStream: false, ready: true, properties: {}, audio: {volume: 0.5, muted: false}}, fields);

test('only real devices are listed, before and after binding', () => {
    const nodes = [
        node(1, {name: 'alsa_output.pci.analog-stereo'}),
        node(2, {name: 'alsa_output.pci.analog-stereo', properties: {'media.class': 'Audio/Sink', 'device.api': 'alsa'}}),
        node(3, {name: 'null', properties: {'media.class': 'Audio/Sink', 'factory.name': 'support.null-audio-sink'}}),
        node(4, {name: 'alsa_output.pci.analog-stereo.monitor', isSink: false}),
        node(5, {name: 'filter', properties: {'media.class': 'Audio/Sink', 'device.api': 'alsa', 'node.virtual': 'true'}}),
        node(6, {name: 'src', isSink: false, properties: {'media.class': 'Audio/Source/Virtual'}}),
        node(7, {name: 'duplex', properties: {'media.class': 'Audio/Duplex', 'device.api': 'alsa'}}),
        node(8, {name: 'stream', isStream: true}),
        node(9, {name: 'video', audio: null}),
        node(0, {name: 'bad id'}),
        null,
    ];
    assert.deepEqual(plain(logic.hardwareDevices(nodes, true).map(n => n.id)), [1, 2]);
    assert.deepEqual(plain(logic.hardwareDevices(nodes, false).map(n => n.id)), []);
    assert.deepEqual(plain(logic.deviceCandidates(nodes).map(n => n.id)), [1, 2, 3, 4, 5, 6, 7]);
    assert.deepEqual(plain(logic.hardwareDevices(null, true)), []);
});

test('playback streams exclude capture and monitor streams', () => {
    const nodes = [
        node(1, {isStream: true, isSink: false}),
        node(2, {isStream: true, isSink: false, properties: {'media.class': 'Stream/Output/Audio'}}),
        node(3, {isStream: true, isSink: true, properties: {'media.class': 'Stream/Input/Audio'}}),
        node(4, {isStream: true, isSink: false, properties: {'media.class': 'Stream/Output/Audio', 'stream.monitor': true}}),
        node(5, {isStream: true, isSink: false, audio: null}),
    ];
    assert.deepEqual(plain(logic.playbackStreams(nodes).map(n => n.id)), [1, 2]);
});

test('device kinds come from bound properties or the node name', () => {
    assert.equal(logic.deviceKind(node(1, {name: 'bluez_output.AA.1'}), true), 'bluetooth');
    assert.equal(logic.deviceKind(node(1, {properties: {'device.bus': 'bluetooth'}}), false), 'bluetooth');
    assert.equal(logic.deviceKind(node(1, {name: 'alsa_output.pci.hdmi-stereo'}), true), 'display');
    assert.equal(logic.deviceKind(node(1, {name: 'alsa_input.pci.hdmi-stereo', isSink: false}), false), 'microphone');
    assert.equal(logic.deviceKind(node(1, {properties: {'device.form-factor': 'headphone'}}), true), 'headphones');
    assert.equal(logic.deviceKind(node(1, {description: 'USB 헤드셋'}), false), 'headphones');
    assert.equal(logic.deviceKind(node(1, {name: 'alsa_output.pci.analog-stereo'}), true), 'speaker');
    assert.equal(logic.kindText('headphones', true), '헤드폰');
    assert.equal(logic.kindText('headphones', false), '헤드셋');
    assert.equal(logic.kindSymbol('headphones', true), 'speaker');
    assert.equal(logic.kindSymbol('display', true), 'display');
});

test('labels prefer readable names and never come out empty', () => {
    assert.equal(logic.deviceLabel(node(1, {description: '  내장   스피커 ', name: 'alsa'})), '내장 스피커');
    assert.equal(logic.deviceLabel(node(1, {nickname: 'HDA', name: 'alsa'})), 'HDA');
    assert.equal(logic.deviceLabel(node(7)), '장치 7');
    const stream = node(3, {name: 'Firefox-raw', properties: {'application.name': 'Firefox', 'media.name': '노래'}});
    assert.equal(logic.streamLabel(stream), 'Firefox');
    assert.equal(logic.streamLabel(node(3)), '알 수 없는 앱');
});

test('icon keys are desktop identities, most specific first', () => {
    const stream = node(3, {properties: {'pipewire.access.portal.app_id': 'org.mozilla.firefox',
        'application.icon-name': 'firefox', 'application.process.binary': '/usr/bin/firefox', 'application.name': 'Firefox'}});
    assert.deepEqual(plain(logic.streamIconKeys(stream)), ['org.mozilla.firefox', 'firefox']);
    assert.deepEqual(plain(logic.streamIconKeys(node(3, {properties: {'application.id': 'org.gnome.Music.desktop'}}))), ['org.gnome.music']);
});

test('a level is read only from a bound node', () => {
    assert.equal(logic.percent(node(1, {audio: {volume: 0.456}})), 46);
    assert.equal(logic.percent(node(1, {ready: false})), -1);
    assert.equal(logic.percent(node(1, {audio: {volume: NaN}})), -1);
    assert.equal(logic.percent(node(1, {audio: null})), -1);
    assert.equal(logic.percent(null), -1);
});


test('a live device is identified by object identity, never by its recycled numeric id', () => {
    const original = node(7);
    const replacement = node(7);
    assert.equal(logic.liveNode([replacement], original), false);
    assert.equal(logic.liveNode([replacement], replacement), true);
    assert.equal(logic.liveNode([null], null), false);
    assert.equal(logic.liveNode(null, original), false);
});

test('volume and mute are restricted to the live default microphone or playback stream', () => {
    const mic = node(1, {isSink:false});
    const virtualMic = node(2, {isSink:false, properties:{'media.class':'Audio/Source/Virtual'}});
    const stream = node(3, {isStream:true, isSink:false});
    const capture = node(4, {isStream:true, isSink:true});
    const output = node(5);
    const unbound = node(6, {isStream:true, isSink:false, ready:false});
    const monitor = node(7, {isStream:true, isSink:false, properties:{'stream.monitor':true}});
    const nodes = [mic, virtualMic, stream, capture, output, unbound, monitor];
    for (const allowed of [mic, stream])
        assert.equal(logic.adjustableNode(true,nodes,mic,allowed),true);
    assert.equal(logic.adjustableNode(true,nodes,virtualMic,virtualMic),true);
    for (const denied of [virtualMic,capture,output,unbound,monitor,node(3,{isStream:true,isSink:false}),null])
        assert.equal(logic.adjustableNode(true,nodes,mic,denied),false);
    assert.equal(logic.adjustableNode(false,nodes,mic,mic),false);
    assert.equal(logic.adjustableNode(true,[stream],mic,mic),false);
});

test('same-name playback streams display their distinct media labels, not just the app name', () => {
    const stream = (id, title, app = 'Firefox') => node(id, {isStream:true,isSink:false,
        properties:{'application.name':app,'media.name':title}});
    const music = stream(60,'Music'), video = stream(61,'Video'), other = stream(62,'Movie','mpv');
    const list = [music,video,other];
    assert.equal(logic.streamDisplayLabel(music,list),'Music · Firefox');
    assert.equal(logic.streamDisplayLabel(video,list),'Video · Firefox');
    assert.equal(logic.streamDisplayLabel(other,list),'mpv');
    assert.equal(logic.streamDisplayLabel(music,[music]),'Firefox');
    assert.equal(logic.streamDisplayLabel(music,[video,music,other]),'Music · Firefox');
});

test('ambiguous or unsafe media labels fall back to a distinct live stream ID', () => {
    const stream = (id, title) => node(id,{isStream:true,isSink:false,
        properties:{'application.name':'Firefox','media.name':title}});
    const first = stream(60,'Video'), duplicate = stream(61,' video '),
        absent = stream(62,''), sameApp = stream(63,'Firefox'),
        unsafe = stream(64,'bad\u202etitle'), long = stream(65,'a'.repeat(161));
    const list = [first,duplicate,absent,sameApp,unsafe,long];
    for (const value of list)
        assert.equal(logic.streamDisplayLabel(value,list),'스트림 '+value.id+' · Firefox');
    const clean = stream(66,'  Live   Radio  ');
    assert.equal(logic.streamDisplayLabel(clean,list.concat(clean)),'Live Radio · Firefox');
});


test("microphone test only accepts a live unmuted hardware source with exact serial", () => {
    const node={id:42,ready:true,isSink:false,isStream:false,name:"alsa_input.usb",
        audio:{muted:false,volume:0.5},properties:{"device.api":"alsa","media.class":"Audio/Source","object.serial":"18446744073709551615"}};
    const serial=(source, nodes=[source], pending=null, ready=true)=>logic.microphoneTestSerial(ready,nodes,source,pending);
    assert.equal(serial(node),"18446744073709551615");
    assert.equal(serial({...node,properties:{...node.properties,"object.serial":42}}),"42");
    for (const raw of ["0","auto","01","18446744073709551616",1.5,Number.MAX_SAFE_INTEGER+1,undefined])
        assert.equal(serial({...node,properties:{...node.properties,"object.serial":raw}}),"");
    assert.equal(serial({...node,audio:{muted:true}}),"");
    assert.equal(serial({...node,isSink:true}),"");
    assert.equal(serial({...node,name:"alsa_output.test.monitor"}),"");
    assert.equal(serial({...node,ready:false}),"");
    assert.equal(serial(node,[{...node}]),"");
    assert.equal(serial(node,[node],{}),"");
    assert.equal(serial(node,[node],null,false),"");
    for (const peak of [0,25,100]) assert.equal(logic.microphoneTestLevel({event:"level",peak}),peak);
    for (const peak of [-1,101,1.5,"50",null]) assert.equal(logic.microphoneTestLevel({event:"level",peak}),null);
    assert.equal(logic.microphoneTestLevel({event:"end",peak:50}),null);
});

test('unknown and malformed volume never presents as silence', () => {
    for (const value of [null, undefined, false, true, '', '0', '0.5', [], {}, NaN, Infinity, -Infinity, -0.1, Number.MAX_VALUE, 21474836.48])
        assert.equal(logic.percent(node(1, {audio: {volume: value}})), -1, String(value));
});

test('real zero and amplified audio retain their values', () => {
    for (const [volume, expected] of [[0,0],[0.456,46],[1,100],[1.5,150],[21474836.47,2147483647]])
        assert.equal(logic.percent(node(1, {audio: {volume}})), expected);
    assert.equal(logic.percent(node(1, {ready:false, audio:{volume:0.5}})), -1);
    assert.equal(logic.percent(node(1, {audio:null})), -1);
});

test('app volume search matches app and safe media names while preserving node identity and order', () => {
    const a=node(1,{properties:{'application.name':'Firefox','media.name':'회의 PDF'}}),
        b=node(2,{properties:{'application.name':'Firefox','media.name':'음악'}}),
        c=node(3,{name:'ＭＰＶ',properties:{'media.name':'회의 영상'}});
    const rows=[a,b,c];
    assert.deepEqual(Array.from(logic.filterStreams(rows,' ＦＩＲＥＦＯＸ ')),[a,b]);
    assert.equal(logic.filterStreams(rows,'firefox PDF')[0],a);
    assert.deepEqual(Array.from(logic.filterStreams(rows,'회의')),[a,c]);
    assert.deepEqual(Array.from(logic.filterStreams(rows,'mpv 영상')),[c]);
    assert.deepEqual(Array.from(logic.filterStreams(rows,'  ')),rows);
    assert.deepEqual(Array.from(logic.filterStreams(rows,'unknown')),[]);
    assert.deepEqual(Array.from(logic.filterStreams(null,'x')),[]);
});
test('app volume search never interprets unsafe media metadata or merges recycled ids', () => {
    const a=node(7,{name:'player',properties:{'media.name':'unsafe\u202e title'}}),
        b=node(7,{name:'other',properties:{'media.name':'safe title'}}),
        c=node(8,{name:'player',properties:{'media.name':'x'.repeat(161)}});
    assert.deepEqual(Array.from(logic.filterStreams([a,b,c],'unsafe')),[]);
    assert.deepEqual(Array.from(logic.filterStreams([a,b,c],'xxx')),[]);
    assert.deepEqual(Array.from(logic.filterStreams([a,b,c],'player')),[a,c]);
    assert.equal(logic.filterStreams([a,b,c],'safe title')[0],b);
});


test('batch labels match individual labels and retain object identity', () => {
    const stream = (id, app, title) => node(id, {isStream:true,isSink:false,
        properties:{'application.name':app,'media.name':title}});
    const a = stream(7, 'Ｆirefox', '  노래  '), b = stream(7, 'firefox', 'Video'),
        c = stream(8, 'Firefox', ' video '), d = stream(9, 'Firefox', 'Firefox'),
        e = stream(10, 'Firefox', 'bad\u202etitle'), f = stream(11, 'mpv', '노래');
    const list = [a,b,c,d,e,f,a];
    const labels = logic.streamDisplayLabels(list);
    for (const value of list) assert.equal(labels.get(value), logic.streamDisplayLabel(value,list));
    assert.equal(labels.get(a), '노래 · Ｆirefox');
    assert.equal(labels.get(b), '스트림 7 · firefox');
    assert.equal(labels.get(f), 'mpv');
    assert.equal(logic.streamDisplayLabels([a,a]).get(a), 'Ｆirefox');
    b.properties = {'application.name':'mpv','media.name':'Video'};
    const changed = logic.streamDisplayLabels(list);
    for (const value of list) assert.equal(changed.get(value), logic.streamDisplayLabel(value,list));
    assert.equal(changed.get(b),'Video · mpv');
    assert.equal(labels.get(b),'스트림 7 · firefox');
});

test('batch reads stream metadata only a bounded number of times', () => {
    let reads = 0;
    const list = Array.from({length:200}, (_,id) => ({id,get properties() {
        reads++;
        return {'application.name':'Firefox','media.name':'Track '+id};
    }}));
    const labels = logic.streamDisplayLabels(list);
    assert.equal(labels.size,list.length);
    assert.equal(labels.get(list[199]),'Track 199 · Firefox');
    assert.ok(reads <= 3*list.length, 'metadata reads: '+reads);
});

test("microphone diagnostics require a uniquely observed serial in the entire inventory",()=>{
    const source=node(81,{isSink:false,properties:{"device.api":"alsa","media.class":"Audio/Source","object.serial":"42"}});
    const alias=node(82,{ready:false,isSink:true,properties:{"object.serial":42}});
    const unrelated=node(83,{properties:{"object.serial":"43"}});
    assert.equal(logic.microphoneTestSerial(true,[source,unrelated],source,null),"42");
    for (const nodes of [[source,alias],[alias,source],[source,source]])
        assert.equal(logic.microphoneTestSerial(true,nodes,source,null),"");
    const partial={...source,properties:{"device.api":"alsa","object.serial":"42"}};
    assert.equal(logic.microphoneTestSerial(true,[partial],partial,null),"");
    const wrongClass={...source,properties:{...source.properties,"media.class":"Audio/Sink"}};
    assert.equal(logic.microphoneTestSerial(true,[wrongClass],wrongClass,null),"");
});


test("unsafe or empty audio labels fall back to the first readable candidate", () => {
    for (const bad of ["  ", "bad\u202eApp", "bad\nApp", "bad\u0000App", "bad\u2066App", "x".repeat(161), {}, 42]) {
        const stream = node(17, {description:"  Player   2 ", properties:{"application.name":bad}});
        assert.equal(logic.streamLabel(stream),"Player 2");
        const device = node(18,{description:bad,nickname:" USB   DAC ",name:"alsa"});
        assert.equal(logic.deviceLabel(device),"USB DAC");
    }
    assert.equal(logic.streamLabel(node(7,{description:"",name:"\u202e",properties:{"application.name":"\u0000"}})),"알 수 없는 앱");
    assert.equal(logic.deviceLabel(node(9,{description:"\t",nickname:"",properties:{"node.nick":"\u202e","device.description":"Headset"}})),"Headset");
    assert.equal(logic.streamLabel(node(1,{properties:{"application.name":"한글 👩‍💻"}})),"한글 👩‍💻");
});
test("mixer search and disambiguation use the same sanitized display names", () => {
    const a=node(7,{description:"Player",properties:{"application.name":"bad\u202e","media.name":"Music"}});
    const b=node(8,{properties:{"application.name":"  Player  ","media.name":"Video"}});
    const c=node(9,{description:"Other",properties:{"application.name":"x".repeat(161)}});
    const list=[a,b,c];
    const labels=logic.streamDisplayLabels(list);
    assert.equal(labels.get(a),"Music · Player");
    assert.equal(labels.get(b),"Video · Player");
    assert.equal(labels.get(c),"Other");
    for(const n of list) assert.equal(labels.get(n),logic.streamDisplayLabel(n,list));
    assert.deepEqual(Array.from(logic.filterStreams(list,"Player")),[a,b]);
    assert.deepEqual(Array.from(logic.filterStreams(list,"bad")),[]);
    assert.deepEqual(Array.from(logic.filterStreams(list,"xxx")),[]);
    assert.deepEqual(Array.from(logic.filterStreams(list,"player music")),[a]);
});
