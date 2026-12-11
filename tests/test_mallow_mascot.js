const test = require('node:test');
const assert = require('node:assert/strict');
const { tintPixel } = require('../mallow_agent/MascotTint.js');

test('theme colors change neutral ribbon pixels without changing their alpha', () => {
    const p = tintPixel(120, 118, 122, 200, 0.2, 0.62, [55, 145, 100]);
    assert.ok(p[1] > p[0]);
    assert.equal(p[3], 200);
});

test('skin, hair and pixels outside accessories stay unchanged', () => {
    for (const args of [[240, 190, 170, 255, 0.2, 0.62], [245, 242, 240, 255, 0.2, 0.62],
                        [120, 118, 122, 255, 0.5, 0.35]]) {
        assert.deepEqual(tintPixel(...args, [55, 145, 100]), args.slice(0, 4));
    }
});
