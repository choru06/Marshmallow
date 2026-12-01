#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Update the offline guide's token snapshot after changing the shared theme."""
import json
from pathlib import Path
import re

source = Path(__file__).resolve().parent
guide = source.parent / 'docs/스타일-가이드.html'
values = {name: json.loads((source / f'{name}.json').read_text()) for name in ('design', 'palettes', 'dark-palettes')}
tag = '<script type="application/json" id="tokens">'
data = json.dumps(values, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
updated, count = re.subn(re.escape(tag) + r'.*?</script>', lambda _: tag + data + '</script>',
                         guide.read_text(), flags=re.DOTALL)
if count != 1:
    raise ValueError('스타일 가이드의 토큰 구역을 확인해 주세요.')
guide.write_text(updated)
