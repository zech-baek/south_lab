"""Execute only the notebook's default mock path and exercise fault handling."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
nb = json.loads((root / 'sc85853 dual config.ipynb').read_text(encoding='utf-8'))
ns = {}
for i, cell in enumerate(nb['cells']):
    if cell['cell_type'] == 'code':
        exec(compile(cell['source'], f'cell_{i}', 'exec'), ns)
assert ns['DRY_RUN'] is True
m, s, bridge = ns['master'], ns['slave'], ns['bridge']
assert m.read('SYNC_ROLE') == 1 and s.read('SYNC_ROLE') == 0
assert m.read('CP_EN') == s.read('CP_EN') == 0
assert {w[0] for w in bridge.writes} == {0x6E, 0x6F}
# Preserve unrelated CTRL3 protection/pulldown bits while changing sync fields.
bridge.regs[m.address][0x21] |= 3
ns['configure_dual'](2)
assert m.read_byte(0x21) & 3 == 3
assert m.read('MODE') == s.read('MODE') == 2
# CP_EN alone must not be reported as successful switching.
try:
    ns['start_both'](power_path_ready=True)
except RuntimeError:
    pass
else:
    raise AssertionError('Mock switching status is OFF: start should fail')
assert m.read('CP_EN') == s.read('CP_EN') == 0
# A missing board must stop configuration before any writes.
read = bridge.i2c_read
bridge.i2c_read = lambda addr, reg: None if addr == s.address else read(addr, reg)
count = len(bridge.writes)
try:
    ns['configure_dual']()
except IOError:
    pass
else:
    raise AssertionError('Missing board was accepted')
assert len(bridge.writes) == count
# Stop attempts both addresses even if the first address cannot be read.
bridge.i2c_read = lambda addr, reg: None if addr == m.address else read(addr, reg)
bridge.regs[s.address][0x1E] |= 0x80
try:
    ns['stop_both']()
except IOError:
    pass
else:
    raise AssertionError('Stop failure was hidden')
assert bridge.regs[s.address][0x1E] & 0x80 == 0
bridge.i2c_read = read
# Silently dropped writes must be caught by readback.
write = bridge.i2c_write
bridge.i2c_write = lambda *args: None
try:
    m.write('MODE', 1)
except IOError:
    pass
else:
    raise AssertionError('Dropped write was accepted')
bridge.i2c_write = write
ns['close_dual']()
assert ns['bridge'] is None
print('PASS: default mock execution, address isolation, preserved bits, readback, missing device, stop-both cleanup')
