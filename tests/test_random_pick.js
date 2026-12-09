// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/RandomPick.js'), 'utf8');
const pick = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({MAX_PICK, MAX_ITEMS, MAX_RANGE, randomIndex, shuffle, parseInteger, parseItems,'
    + ' pickNumbers, pickItems, shuffleItems, rollDice, flipCoins, groupItems, prepareItems})');

// Arrays made inside the vm context have another Array prototype.
const plain = value => JSON.parse(JSON.stringify(value));
// A deterministic source: returns the given values in order, then repeats.
const sequence = values => { let i = 0; return () => values[i++ % values.length]; };
const word = n => n / 2 ** 32;

test('randomIndex maps 32-bit words and rejects the biased tail', () => {
    // 2^32 % 3 === 1, so the very last word is outside the even zone.
    const third = Math.floor(2 ** 32 / 3);
    const last = word(2 ** 32 - 1);
    assert.equal(pick.randomIndex(3, sequence([last, word(third)])), 1);
    assert.equal(pick.randomIndex(3, sequence([word(0)])), 0);
    assert.equal(pick.randomIndex(3, sequence([word(3 * third - 1)])), 2);
    assert.equal(pick.randomIndex(1, sequence([0.999])), 0);
    // A source that never leaves the rejected tail fails instead of looping.
    assert.equal(pick.randomIndex(3, () => last), -1);
    // Out-of-range output from a broken source is not trusted.
    assert.equal(pick.randomIndex(3, () => 1), -1);
    assert.equal(pick.randomIndex(3, () => NaN), -1);
    assert.equal(pick.randomIndex(0, () => 0), -1);
});

test('randomIndex gives every result an equally sized block of words', () => {
    for (const n of [2, 3, 6, 7, 100, 1999999999]) {
        const bucket = Math.floor(2 ** 32 / n);
        for (const r of [0, 1, n - 1]) {
            assert.equal(pick.randomIndex(n, () => word(r * bucket)), r, `${n}: start of ${r}`);
            assert.equal(pick.randomIndex(n, () => word((r + 1) * bucket - 1)), r, `${n}: end of ${r}`);
        }
        // Words past n equal blocks are the remainder; they are redrawn.
        if (n * bucket < 2 ** 32) assert.equal(pick.randomIndex(n, () => word(n * bucket)), -1);
    }
});

test('shuffle is Fisher-Yates and does not mutate the input', () => {
    const input = ['a', 'b', 'c', 'd'];
    // Always picking index 0 rotates every element into the last slot in turn.
    assert.deepEqual(plain(pick.shuffle(input, () => 0)), ['b', 'c', 'd', 'a']);
    assert.deepEqual(input, ['a', 'b', 'c', 'd']);
    // Always picking the last allowed index leaves the order intact.
    assert.deepEqual(plain(pick.shuffle(input, () => 0.99999)), ['a', 'b', 'c', 'd']);
    // Every one of the 3! orders is reachable exactly once from the 6 index pairs.
    const seen = new Set();
    for (const a of [0, 1, 2]) for (const b of [0, 1]) {
        const r = sequence([word(Math.floor(2 ** 32 / 3) * a + 1), word(2 ** 31 * b + 1)]);
        seen.add(pick.shuffle(['x', 'y', 'z'], r).join(''));
    }
    assert.equal(seen.size, 6);
});

test('parseInteger accepts plain integers only', () => {
    assert.equal(pick.parseInteger(' 42 '), 42);
    assert.equal(pick.parseInteger('-7'), -7);
    assert.equal(pick.parseInteger('−7'), -7);
    assert.equal(pick.parseInteger('+3'), 3);
    assert.equal(pick.parseInteger('1,000'), 1000);
    for (const bad of ['', ' ', '1.5', '1e3', 'abc', '--1', '0x10', '1 2'])
        assert.equal(pick.parseInteger(bad), null, bad);
});

test('pickNumbers draws inclusive unique values without bias tricks', () => {
    const all = pick.pickNumbers('1', '5', '5', false, () => 0);
    assert.equal(all.ok, true);
    assert.deepEqual(plain(all.values).sort(), [1, 2, 3, 4, 5]);
    const one = pick.pickNumbers('10', '20', '1', true, () => 0.99999);
    assert.deepEqual(plain(one.values), [20]);
    assert.equal(one.text, '20');
    const negative = pick.pickNumbers('-3', '-1', '1', true, () => 0);
    assert.deepEqual(plain(negative.values), [-3]);
    // Reversed bounds are read as the same range.
    assert.deepEqual(plain(pick.pickNumbers('5', '1', '1', true, () => 0).values), [1]);
    // A huge range stays exact at both ends.
    const huge = pick.pickNumbers('-999999999', '999999999', '1', true, () => 0);
    assert.deepEqual(plain(huge.values), [-999999999]);
});

test('pickNumbers with repeats may return the same value many times', () => {
    const result = pick.pickNumbers('1', '3', '5', true, () => 0);
    assert.equal(result.ok, true);
    assert.deepEqual(plain(result.values), [1, 1, 1, 1, 1]);
    assert.equal(result.text, '1, 1, 1, 1, 1');
});

test('pickNumbers explains every invalid request', () => {
    const rng = () => 0;
    assert.match(pick.pickNumbers('', '5', '1', false, rng).error, /최솟값/);
    assert.match(pick.pickNumbers('1', 'x', '1', false, rng).error, /최댓값/);
    assert.match(pick.pickNumbers('1', '5', '0', false, rng).error, /개수/);
    assert.match(pick.pickNumbers('1', '5', String(pick.MAX_PICK + 1), true, rng).error, /최대 100개/);
    const tooMany = pick.pickNumbers('1', '3', '4', false, rng);
    assert.equal(tooMany.ok, false);
    assert.match(tooMany.error, /3개.*중복 허용/);
    assert.match(pick.pickNumbers('1', '9999999999', '1', false, rng).error, /범위/);
    assert.match(pick.pickNumbers('1', '5', '1', false, () => 1).error, /다시/);
});

test('parseItems splits on lines and commas and drops blank entries', () => {
    const parsed = pick.parseItems(' 철수 , 영희\n\n  \n민수、지아，하늘\r\n, ,');
    assert.deepEqual(plain(parsed.items), ['철수', '영희', '민수', '지아', '하늘']);
    assert.equal(parsed.truncated, false);
    const many = pick.parseItems(Array.from({length: pick.MAX_ITEMS + 5}, (_, i) => 'n' + i).join('\n'));
    assert.equal(many.items.length, pick.MAX_ITEMS);
    assert.equal(many.truncated, true);
    assert.deepEqual(plain(pick.parseItems('').items), []);
});

test('parseItems preserves the nonempty item limit and truncation notice', () => {
    const entries = Array.from({length: pick.MAX_ITEMS}, (_, i) => '항목 ' + (i % 17));
    const prefix = entries.join('， \r\n、');
    const blanks = ', \t\n\u3000、\ufeff';
    assert.deepEqual(plain(pick.parseItems(prefix + blanks)), {items: entries, truncated: false});
    const longer = prefix + blanks + ', 추가, 무시';
    assert.deepEqual(plain(pick.parseItems(longer)), {items: entries, truncated: true});
    for (const draw of [text => pick.pickItems(text, '10', () => 0.25),
                       text => pick.shuffleItems(text, () => 0.25)]) {
        const original = draw(prefix);
        const truncated = draw(longer);
        assert.equal(original.ok,true);
        assert.equal(truncated.ok,false);
        assert.deepEqual(plain(truncated.values),[]);
        assert.equal(truncated.text,'');
        assert.match(truncated.error,/전체 명단.*500개/);
    }
});

test('parseItems stops processing discarded entries once truncation is known', () => {
    const input = Array.from({length: 10000}, (_, i) => 'item ' + i).join(',');
    const context = vm.createContext({input});
    vm.runInContext(source.replace(/^\.pragma library\s*$/m, ''), context);
    const calls = vm.runInContext(`
        let calls = 0;
        const trim = String.prototype.trim;
        String.prototype.trim = function() { calls++; return trim.call(this); };
        parseItems(input);
        calls;
    `, context);
    assert.equal(calls, pick.MAX_ITEMS + 1);
});

test('pickItems draws distinct entries and enforces the count', () => {
    const result = pick.pickItems('가, 나, 다, 라', '2', () => 0);
    assert.equal(result.ok, true);
    // Partial Fisher-Yates from the front: index 0 each time.
    assert.deepEqual(plain(result.values), ['가', '나']);
    assert.equal(result.text, '가, 나');
    assert.match(result.detail, /4개 중 2개/);
    const last = pick.pickItems('가, 나, 다', '1', () => 0.99999);
    assert.deepEqual(plain(last.values), ['다']);
    assert.match(pick.pickItems(' , \n', '1', () => 0).error, /항목/);
    assert.match(pick.pickItems('가, 나', '3', () => 0).error, /2개/);
    assert.match(pick.pickItems('가, 나', 'x', () => 0).error, /개수/);
});

test('shuffleItems numbers every entry in the new order', () => {
    const result = pick.shuffleItems('a\nb\nc', () => 0);
    assert.equal(result.ok, true);
    assert.deepEqual(plain(result.values), ['b', 'c', 'a']);
    assert.equal(result.text, '1. b\n2. c\n3. a');
    assert.match(pick.shuffleItems('', () => 0).error, /항목/);
    const one = pick.shuffleItems('only', () => 0);
    assert.equal(one.text, '1. only');
});

test('rollDice sums dice and validates sides and count', () => {
    const result = pick.rollDice('3', 6, sequence([0, 0.5, 0.99999]));
    assert.equal(result.ok, true);
    assert.deepEqual(plain(result.values), [1, 4, 6]);
    assert.equal(result.text, '1, 4, 6');
    assert.match(result.detail, /합계 11/);
    assert.equal(pick.rollDice('1', 20, () => 0.99999).text, '20');
    assert.match(pick.rollDice('0', 6, () => 0).error, /개수/);
    assert.match(pick.rollDice('1', 7, () => 0).error, /면/);
});

test('flipCoins reports each side and the tally', () => {
    const result = pick.flipCoins('4', sequence([0, 0.7, 0.2, 0.9]));
    assert.equal(result.ok, true);
    assert.deepEqual(plain(result.values), ['앞면', '뒷면', '앞면', '뒷면']);
    assert.match(result.detail, /앞면 2 · 뒷면 2/);
    assert.equal(pick.flipCoins('1', () => 0).text, '앞면');
    assert.match(pick.flipCoins('101', () => 0).error, /최대 100개/);
});

test('a unique draw over the whole range is a permutation with a real source', () => {
    for (let round = 0; round < 20; round++) {
        const result = pick.pickNumbers('1', '100', '100', false, Math.random);
        assert.deepEqual(plain(result.values).sort((a, b) => a - b), Array.from({length: 100}, (_, i) => i + 1));
        const sample = pick.pickNumbers('-999999999', '999999999', '100', false, Math.random);
        assert.equal(new Set(sample.values).size, 100);
    }
});

test('duplicate policy preserves default ticket behavior but allows exact deduplication', () => {
    const raw = 'a,a,A, a ,b';
    assert.deepEqual(plain(pick.prepareItems(raw,false).items), ['a','a','A','a','b']);
    assert.deepEqual(plain(pick.prepareItems(raw,true).items), ['a','A','b']);
    assert.equal(pick.prepareItems(raw,true).duplicates,2);
    assert.deepEqual(plain(pick.pickItems(raw,'3',()=>0,true).values),['a','A','b']);
    assert.equal(pick.pickItems(raw,'4',()=>0,true).ok,false);
    assert.deepEqual(plain(pick.shuffleItems(raw,()=>0,true).values).sort(),['A','a','b']);
});
test('grouping assigns each unique entry once with sizes differing by at most one', () => {
    const result = pick.groupItems('a,b,c,d,e','2',()=>0,false);
    assert.equal(result.ok,true);
    assert.deepEqual(plain(result.groups),[['b','c','d'],['e','a']]);
    assert.deepEqual(plain(result.values).sort(),['a','b','c','d','e']);
    assert.match(result.text,/1팀 \(3명\)/);
    assert.match(result.text,/2팀 \(2명\)/);
    const duplicate=pick.groupItems('a,a,b,c','2',()=>0,false);
    assert.equal(duplicate.ok,false);
    assert.match(duplicate.error,/중복/);
    assert.equal(pick.groupItems('a,a,b,c','2',()=>0,true).ok,true);
});
test('grouping fails closed for impossible counts, truncated input and broken randomness', () => {
    for (const count of ['0','1','4','2.5','x']) assert.equal(pick.groupItems('a,b,c',count,()=>0,false).ok,false);
    const tooMany=Array.from({length:501},(_,i)=>'p'+i).join(',');
    assert.equal(pick.groupItems(tooMany,'2',()=>0,true).ok,false);
    assert.equal(pick.groupItems('a,b,c','2',()=>1,false).ok,false);
    for (let n=2;n<=50;n++) for(let k=2;k<=n;k++) {
        const r=pick.groupItems(Array.from({length:n},(_,i)=>'p'+i).join(','),String(k),()=>0,false);
        assert.equal(r.ok,true);
        assert.equal(r.groups.length,k);
        assert.equal(new Set(r.groups.flat()).size,n);
        const sizes=r.groups.map(g=>g.length);
        assert.ok(Math.max(...sizes)-Math.min(...sizes)<=1);
    }
});


test('all roster actions reject excess before consulting randomness, even with deduplication',()=>{
    const roster=Array.from({length:501},(_,i)=>'entry '+i).join('\n');
    const duplicates='same,'.repeat(500)+'last';
    let draws=0;
    const rng=()=>{draws++;return 0;};
    for(const input of [roster,duplicates]) for(const dedup of [false,true]){
        for(const action of [()=>pick.pickItems(input,'1',rng,dedup),
            ()=>pick.shuffleItems(input,rng,dedup),()=>pick.groupItems(input,'2',rng,dedup)]){
            const result=action();
            assert.equal(result.ok,false);
            assert.match(result.error,/전체 명단.*500개/);
            assert.deepEqual(plain(result.values),[]);
            assert.equal(result.text,'');
        }
    }
    assert.equal(draws,0);
    const exact=Array.from({length:500},(_,i)=>'entry '+i).join('\n')+', \t\n';
    const last=pick.pickItems(exact,'1',()=>0.999999);
    assert.deepEqual(plain(last.values),['entry 499']);
    const order=pick.shuffleItems(exact,()=>0);
    assert.equal(new Set(order.values).size,500);
    const groups=pick.groupItems(exact,'100',()=>0);
    assert.equal(groups.ok,true);
    assert.equal(groups.groups.length,100);
    assert.equal(new Set(groups.groups.flat()).size,500);
});
