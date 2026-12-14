"""Create and mock-check the address-specific surge practice notebook."""
import json
import runpy
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[1]
source = json.loads((ROOT / 'start - sc85853 surge test.ipynb').read_text(encoding='utf-8'))
template = runpy.run_path(str(ROOT / 'tools/build_sc85853_dual_notebook.py'))['cells']
cells = []


def add(kind, text):
    c = dict(cell_type=kind, metadata={}, source=dedent(text).strip() + '\n')
    if kind == 'code':
        c.update(outputs=[], execution_count=None)
    cells.append(c)


add('markdown', '''
# SC85853 surge test v0.1 — ic1 / ic2 개별 제어
기존 `start - sc85853 surge test.ipynb`의 `debug_init()`을 재사용한 예제입니다.
CP2112 하나 / ic1=0x6E / ic2=0x6F. 각 객체의 레지스터 접근에 주소가 고정됩니다.
기본 `DRY_RUN=True`는 가상 장치입니다. 실물 테스트는 기존 노트북의 USB 연결을
종료하고 새 커널에서 `DRY_RUN=False`로 바꾼 뒤 순서대로 실행하세요.
전원/부하/배선은 준비된 조건으로 가정하며 전원 장비를 자동 제어하지 않습니다.
**기존 debug_init의 OVP/OCP 등 보호 해제 설정을 그대로 적용합니다.**
실물에서 CP 시작 예시를 실행하려면 `RUN_CP_EXAMPLES=True`로 설정하세요.
이 예제는 스위칭 파형/전류 분담까지 검증하지 않습니다.
''')
add('code', '''
from pathlib import Path
from threading import RLock
from time import sleep as delay
import yaml

DRY_RUN = True
RUN_CP_EXAMPLES = False
MASTER_ADDR, SLAVE_ADDR = 0x6E, 0x6F
REGMAP = yaml.safe_load(Path('project/sc85853/sc85853_1p0_reg.yaml').read_text(encoding='utf-8'))
''')
# Embed the existing independently addressed reader/writer, without executing its connection cell.
classes = template[2]['source'].split("if 'bridge' in globals()")[0]
classes = '\n'.join(line for line in classes.splitlines()
                    if 'if reg == 0x1E:' not in line and 'old &= ~0x40' not in line)
add('code', classes + '''
class AddressedIC(EVB):
    ADC_TABLE = {
        'iin': ('IIN_ADC', 0.001875, 'A'),
        'vin': ('VIN_ADC', 0.00625, 'V'),
        'vb_out': ('VB_OUT_ADC', 0.00625, 'V'),
        'vusb': ('VUSB_ADC', 0.00625, 'V'),
        'vext': ('VEXT_ADC', 0.00625, 'V'),
        'vout': ('VOUT_ADC', 0.00125, 'V'),
        'vbat': ('VBAT_ADC', 0.00125, 'V'),
        'c1p': ('C1P_ADC', 0.00625, 'V'),
        'ntc': ('NTC_ADC', 0.01465, '%'),
        'tdie': ('TDIE_ADC', 0.5, 'C'),
    }

    @property
    def status_adc(self):
        """현재 ADC 결과를 단위 변환하여 표시. ADC 설정은 변경하지 않습니다."""
        from tabulate import tabulate
        rows = []
        for name, (field, scale, unit) in self.ADC_TABLE.items():
            raw = self.read(field)
            rows.append([name + '_adc', raw, raw * scale, unit])
        print(f'{self.name} @ 0x{self.address:02X}')
        print(tabulate(rows, headers=['ADC', 'Raw', 'Value', 'Unit']))

    @property
    def status(self):
        """기존 project.status와 같은 INT/STAT 범위를 이 보드 주소로 읽습니다."""
        from tabulate import tabulate
        status_map = yaml.safe_load(Path('project/sc85853/sc85853_1p0_status.yaml').read_text(encoding='utf-8'))
        rows = []
        for reg in (*range(0x01, 0x0C), *range(0x14, 0x1E)):
            value = self.read_byte(reg)
            labels = status_map[reg]
            rows.append([f'0x{reg:02X}', labels[0], f'0x{value:02X}',
                         ', '.join(str(labels[8-bit]) for bit in range(7, -1, -1)
                                   if value & (1 << bit)) or '-'])
        print(f'{self.name} @ 0x{self.address:02X}')
        print(tabulate(rows, headers=['Addr', 'Register', 'Value', 'Set bits']))

    def __getattr__(self, field):
        if field.endswith('_adc') and field[:-4] in self.ADC_TABLE:
            register, scale, unit = self.ADC_TABLE[field[:-4]]
            return self.read(register) * scale
        if field in REGMAP:
            return self.read(field)
        raise AttributeError(field)

    def __setattr__(self, field, value):
        if field in REGMAP:
            self.write(field, value)
        elif field in ('bridge', 'address', 'name', 'lock'):
            object.__setattr__(self, field, value)
        else:
            raise AttributeError(f'Unknown attribute/register: {field}')
''')
add('code', '''
if 'bridge' in globals() and bridge is not None:
    raise RuntimeError('기존 연결을 close_all()로 닫은 뒤 재실행하세요.')
if DRY_RUN:
    bridge = MockBridge()
else:
    import hid
    devices = [d for d in hid.enumerate()
               if 'CP2112' in (d.get('product_string') or '')
               and 'Silicon Laboratories' in (d.get('manufacturer_string') or '')]
    if len(devices) != 1:
        raise RuntimeError(f'CP2112 1개가 필요합니다. 현재 {len(devices)}개')
    from interface.i2c_bridge.cp2112 import cp2112
    bridge = cp2112(retry=1, logging=False, led=False)
lock = RLock()
ic1 = AddressedIC(bridge, 0x6E, 'ic1', lock)
ic2 = AddressedIC(bridge, 0x6F, 'ic2', lock)
print('MOCK — 실물 아님' if DRY_RUN else 'LIVE — 실물 연결')
for ic in (ic1, ic2):
    if ic.DEVICE_ID != 7:
        raise RuntimeError(f'{ic.name}: SC85853 ID 불일치')
    print(ic.name, hex(ic.address), 'ID:', ic.DEVICE_ID, 'CP_EN:', ic.CP_EN)
''')
debug = next(''.join(c['source']) for c in source['cells']
             if 'def debug_init():' in ''.join(c['source']))
debug = debug.replace('def debug_init():', 'def debug_init(ic):')
debug = debug.rsplit('\ndebug_init()', 1)[0]
debug = debug.replace('    ic.QB1_CTRL1 = 1', '    # ic.QB1_CTRL1 = 1  # 1p0 맵에 없음: 기존 코드에서도 실제 레지스터 쓰기 아님')
add('code', debug)
add('code', '''
def stop_all():
    errors = []
    for target in (ic1, ic2):
        try:
            target.CP_EN = 0
        except Exception as exc:
            errors.append(f'{target.name}: {exc}')
    if errors:
        raise IOError('CP OFF 실패: ' + '; '.join(errors))

def close_all():
    global bridge
    if bridge is not None:
        stop_all()
        bridge.close()
        bridge = None
''')
add('markdown', '''
## ic1 초기화 → 시작
실물에서 실행 시 `RUN_CP_EXAMPLES=True`가 필요합니다.
MODE/전압은 이 셀에서 변경하지 않습니다. 기존 설정과 실제 전원 조건을 맞추세요.
''')
for name in ('ic1', 'ic2'):
    if name == 'ic2':
        add('markdown', '## ic2 초기화 → 시작 (ic1과 별도 주소)')
    add('code', f'''
if DRY_RUN or RUN_CP_EXAMPLES:
    try:
        {name}.CP_EN = 0
        debug_init({name})
        {name}.CP_EN = 1
        print('{name} CP_EN:', {name}.CP_EN)
    except Exception:
        stop_all()
        raise
else:
    print('{name}: 시작 셀 미실행 — RUN_CP_EXAMPLES=False')
''')
add('markdown', '''
## 각 보드 상태 확인
CP_EN=1은 명령 상태입니다. 실제 스위칭은 CP_SWITCHING_STAT와 오실로스코프로 확인하세요.
가상 장치의 CP_SWITCHING_STAT는 0입니다.
''')
add('code', '''
for ic in (ic1, ic2):
    print(ic.name, hex(ic.address), 'CP_EN=', ic.CP_EN,
          'CP_SWITCHING_STAT=', ic.CP_SWITCHING_STAT)
''')
add('markdown', '## 개별 정지 — 필요할 때 해당 셀 실행')
add('code', 'ic1.CP_EN = 0\nprint("ic1 OFF; ic2 CP_EN:", ic2.CP_EN)')
add('code', 'ic2.CP_EN = 0\nprint("ic2 OFF; ic1 CP_EN:", ic1.CP_EN)')
add('markdown', '## 종료 — 두 CP를 정지하고 공유 USB 연결을 한 번만 닫습니다.')
add('code', '# close_all()')

dest = ROOT / 'start - sc85853 surge test_v0.1.ipynb'
nb = dict(cells=cells, metadata=source['metadata'], nbformat=4, nbformat_minor=4)
dest.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

# Execute the default mock path only. No equipment imports or live bridge construction.
ns = {}
for c in cells:
    if c['cell_type'] == 'code':
        exec(compile(c['source'], str(dest), 'exec'), ns)
a, b = ns['ic1'], ns['ic2']
a.CP_EN = 1
assert b.CP_EN == 0 and a.CP_EN == 1
b.CP_EN = 1
a.CP_EN = 0
assert b.CP_EN == 1 and a.CP_EN == 0
for board in (a, b):
    for field, value in [('IIN_OCP', 100), ('VUSB_OVP_DIS', 1), ('QB1_CTRL2', 1)]:
        assert getattr(board, field) == value
ns['close_all']()
print('PASS: original debug_init, independent address writes/readback, individual CP control')
print(dest)
