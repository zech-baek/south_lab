"""Build the standalone Figure 9 practice notebook; no hardware access."""
import json
from pathlib import Path
from textwrap import dedent

cells = []


def cell(kind, source):
    item = dict(cell_type=kind, metadata={}, source=dedent(source).strip() + "\n")
    if kind == "code":
        item.update(execution_count=None, outputs=[])
    cells.append(item)


cell("markdown", """
# SC85853 dual config — Figure 9 연습
CP2112 **1개**, 독립 주소의 EVB **2대**, PMID 병렬 구성.
사용자가 Figure 9 전력 배선 및 주소 설정을 완료한 조건입니다.
기본값은 **DRY_RUN=True**: 가상 레지스터로 연습하며 USB/전원 장비에 접근하지 않습니다.
실물은 새 커널에서 기존 제어 노트북을 종료한 뒤 실행하세요.

## 문서 기준
- SC85853_datasheet_v0.0.14_en_20260804_for_Samsung.pdf: p.8 Fig.9
  “two SC85853 operation in parallel with PMID”; p.11 SYNC(J4) 연결;
  p.37–38 §9.2.6 ADC SYNC; p.47 ID; p.80 CTRL3; p.99 ADC_CTRL.
- SC85853_EVM.pdf p.1: P1 SCL/SDA/GND, SYNC_M 테스트포인트(J4).
- SCL/SDA/GND는 공통 버스, SYNC는 두 보드 사이에 연결합니다.
  전력 배선 완료와 별도로 SYNC 연결 여부를 확인하세요.
- **문서 불일치:** p.37–38은 SYNC_EN=1에서 ROLE/DUAL_CONFIG가 유효하다고
  설명하지만 p.80은 SYNC_EN=0으로 표기합니다. 이 예제는 기능 설명 p.37–38을
  기준으로 합니다. 실물에서 SYNC 파형/ADC 동작으로 검증해야 합니다.
- 현재 Main/Sub 모두 **DUAL_CONFIG=0 (ADC 동기화 OFF)**으로 설정합니다. CP_EN 동시 시작이나 스위칭
  위상 동기화를 보장하지 않습니다. I²C 명령은 순차 전송됩니다.
- MODE는 이 데이터시트 기준 0=4:1, 1=3:1, 2=2:1, 3=1:1입니다.
  기존 surge 노트북의 MODE/파일명 조합을 복사하지 않습니다.

공통 project/cache 코드를 사용하지 않고, 한 bridge에 보드별 주소를 직접 전달합니다.
보호 해제, 전원 인가, 외부 FET/QB 설정은 자동 적용하지 않습니다.
""")
cell("code", """
from pathlib import Path
from threading import RLock
from time import sleep
import yaml

DRY_RUN = True
MASTER_ADDR = 0x6E  # 실제 Main 보드의 7-bit 주소에 맞추세요.
SLAVE_ADDR = 0x6F   # 실제 Sub 보드의 7-bit 주소에 맞추세요.
MODE = 0           # 4:1. CP_EN=0인 상태에서만 변경합니다.
if MASTER_ADDR == SLAVE_ADDR or any(a not in (0x6E, 0x6F) for a in (MASTER_ADDR, SLAVE_ADDR)):
    raise ValueError('서로 다른 0x6E/0x6F 주소가 필요합니다.')
ROOT = Path.cwd()
REGMAP = yaml.safe_load((ROOT / 'project/sc85853/sc85853_1p0_reg.yaml').read_text(encoding='utf-8'))
""")
cell("code", """
class MockBridge:
    def __init__(self):
        self.regs = {a: {0x00: 0x17} for a in (MASTER_ADDR, SLAVE_ADDR)}
        self.writes = []
    def i2c_read(self, addr, reg):
        return self.regs[addr].get(reg, 0)
    def i2c_write(self, addr, reg, value):
        self.writes.append((addr, reg, value))
        self.regs[addr][reg] = value
    def close(self):
        pass

class EVB:
    # 같은 bridge의 read-modify-write를 하나의 lock으로 보호
    def __init__(self, bridge, address, name, lock):
        self.bridge, self.address, self.name, self.lock = bridge, address, name, lock
    def read_byte(self, reg):
        with self.lock:
            value = self.bridge.i2c_read(self.address, reg)
            if type(value) is not int or not 0 <= value <= 255:
                raise IOError(f'{self.name} 0x{self.address:02X}/0x{reg:02X}: read failed: {value!r}')
            return value
    def read(self, field):
        spec = REGMAP[field]
        with self.lock:
            value = 0
            for i in range(1, 1 + sum(k.startswith('address') for k in spec)):
                width = spec[f'msb{i}'] - spec[f'lsb{i}'] + 1
                value |= ((self.read_byte(spec[f'address{i}']) >> spec[f'lsb{i}']) & ((1 << width)-1)) << spec[f'bitl{i}']
            return value
    def write(self, field, value):
        spec = REGMAP[field]
        if spec['rw'] != 'RW' or 'address2' in spec:
            raise ValueError(f'{field}: 이 연습 도구는 단일-byte RW 필드만 씁니다.')
        width = spec['msb1'] - spec['lsb1'] + 1
        if type(value) is not int or not 0 <= value < (1 << width):
            raise ValueError(f'{field}: invalid value {value!r}')
        with self.lock:
            reg, shift = spec['address1'], spec['lsb1']
            old = self.read_byte(reg)
            if reg == 0x1E:
                old &= ~0x40  # REG_RST를 read-modify-write로 재전송하지 않음
            mask = ((1 << width)-1) << shift
            self.bridge.i2c_write(self.address, reg, (old & ~mask) | (value << shift))
            actual = self.read(field)
            if actual != value:
                raise IOError(f'{self.name} {field}: wrote {value}, read {actual}')

if 'bridge' in globals() and bridge is not None:
    raise RuntimeError('기존 연결이 있습니다. 마지막 close 셀 실행 후 재연결하세요.')
if DRY_RUN:
    bridge = MockBridge()
else:
    import hid
    devices = [d for d in hid.enumerate()
               if 'CP2112' in (d.get('product_string') or '')
               and 'Silicon Laboratories' in (d.get('manufacturer_string') or '')]
    if len(devices) != 1:
        raise RuntimeError(f'CP2112 정확히 1개 필요: 현재 {len(devices)}개')
    from interface.i2c_bridge.cp2112 import cp2112
    bridge = cp2112(retry=1, logging=False, led=False)
lock = RLock()
master = EVB(bridge, MASTER_ADDR, 'Main', lock)
slave = EVB(bridge, SLAVE_ADDR, 'Sub', lock)
boards = (master, slave)
print('MOCK — 실물 측정 아님' if DRY_RUN else 'LIVE — CP2112 연결')
""")
cell("markdown", """
## 1. 두 주소 확인 — IC 레지스터 읽기만 수행
ID와 현재 설정을 확인합니다. 서로 다른 주소의 응답은 물리적 Main/Sub 배선을
자동 식별하지 않으므로 위 주소 매핑은 실제 보드와 일치해야 합니다.
""")
cell("code", """
def identify():
    for board in boards:
        raw = board.read_byte(0x00)
        if raw & 0x0F != 7:
            raise RuntimeError(f'{board.name}: SC85853 ID 불일치: 0x{raw:02X}')
        print(f'{board.name}: addr=0x{board.address:02X}, ID=0x{raw:02X}, version={raw >> 4}')

def snapshot():
    fields = ('CP_EN', 'MODE', 'SYNC_EN', 'SYNC_ROLE', 'DUAL_CONFIG',
              'ADC_EN', 'ADC_RATE', 'CP_SWITCHING_STAT')
    return {b.name: {f: b.read(f) for f in fields} for b in boards}

identify()
print(snapshot())
""")
cell("markdown", """
## 2. 설정 함수 — 아직 호출하지 않음
두 CP가 OFF인지 검사하고 ADC를 정지한 뒤 Sub/Main 역할, 공통 MODE,
one-shot ADC(ADC_RATE=1, ADC_EN=1)를 설정합니다. 새 변환은 ADC_EN 재트리거가 필요합니다. Sub를 먼저 준비하는 것은 이 예제의 소프트웨어 순서이며,
데이터시트에서 명시한 CP 기동 순서는 아닙니다. 기존 보호/FET 설정은 유지합니다.
오류 시 두 보드 모두 CP_EN=0을 시도하고 실패 주소를 보고합니다.
""")
cell("code", """
def stop_both():
    errors = []
    for board in boards:
        try:
            board.write('CP_EN', 0)
        except Exception as exc:
            errors.append(f'{board.name}: {exc}')
    if errors:
        raise IOError('CP OFF 미확인; 외부 전원을 확인하세요: ' + '; '.join(errors))

def configure_dual(mode=MODE):
    if mode not in (0, 1, 2, 3):
        raise ValueError('이 예제는 forward MODE 0..3만 지원합니다.')
    identify()
    if any(b.read('CP_EN') for b in boards):
        raise RuntimeError('먼저 stop_both()로 두 CP를 정지하세요.')
    try:
        for b in boards:
            b.write('ADC_EN', 0)
            # SYNC_EN=0으로 바뀔 때 강제 출력이 생기지 않도록 Hi-Z부터 설정
            b.write('SYNC_OUT', 0)
            b.write('SYNC_EN', 0)
        for b, role in ((slave, 0), (master, 1)):
            for field, value in (('MODE', mode), ('SYNC_ROLE', role),
                                 ('DUAL_CONFIG', 0), ('ADC_RATE', 1),
                                 ('ADC_FREEZE', 0), ('SYNC_EN', 1)):
                b.write(field, value)
        for b in (slave, master):
            b.write('ADC_EN', 1)
        for b, role in ((master, 1), (slave, 0)):
            for field, expected in {'CP_EN': 0, 'MODE': mode, 'SYNC_ROLE': role,
                                    'DUAL_CONFIG': 0, 'SYNC_EN': 1,
                                    'ADC_EN': 1, 'ADC_RATE': 1}.items():
                if b.read(field) != expected:
                    raise IOError(f'{b.name}: final verification failed: {field}')
    except Exception as cause:
        try:
            stop_both()
        except Exception as cleanup:
            raise RuntimeError(f'{cause}; cleanup: {cleanup}') from cause
        raise
    return snapshot()
""")
cell("code", """
# 실물 설정 시 이 값을 True로 변경 후 이 셀만 실행하세요. CP_EN은 켜지지 않습니다.
APPLY_CONFIG = False
if DRY_RUN or APPLY_CONFIG:
    print(configure_dual())
else:
    print('읽기 단계 완료. 설정 쓰기는 APPLY_CONFIG=True일 때 실행됩니다.')
""")
cell("markdown", """
## 3. Main / Sub VIN, VOUT, IIN 읽기
아래 셀을 실행할 때마다 두 보드의 VIN/VOUT(V), IIN(A)을 표로 표시합니다.
`read_measurements(master)` 또는 `read_measurements(slave)`로 개별 보드도 읽을 수 있습니다.
변환 계수는 프로젝트 ADC_TABLE 기준 VIN=6.25mV, VOUT=1.25mV, IIN=1.875mA/LSB입니다.
실물에서는 ADC_EN=1 및 해당 ADC 채널 활성화가 필요합니다. 이 셀은 설정을 쓰지 않습니다.
ADC 레지스터 읽기는 순차적입니다. 동일 변환 프레임의 원자적 스냅샷을 보장하지 않습니다.
가상 버스는 ADC 변환/스위칭을 시뮬레이션하지 않습니다.
현재 ADC 동기화는 OFF입니다. 두 보드의 ADC 값은 각각 읽습니다.
""")
cell("code", """
def read_measurements(board):
    if not DRY_RUN:
        if board.read('ADC_EN') != 1 or board.read('ADC_FREEZE') != 0:
            raise RuntimeError(f'{board.name}: ADC_EN=1, ADC_FREEZE=0 설정을 확인하세요.')
        for field in ('VIN_ADC_DIS', 'VOUT_ADC_DIS', 'IIN_ADC_DIS'):
            if board.read(field):
                raise RuntimeError(f'{board.name}: {field}=0 설정이 필요합니다.')
    return {
        'VIN_V': board.read('VIN_ADC') * 0.00625,
        'VOUT_V': board.read('VOUT_ADC') * 0.00125,
        'IIN_A': board.read('IIN_ADC') * 0.001875,
    }

def read_dual_measurements():
    readings = {b.name: read_measurements(b) for b in boards}
    print('MOCK — 실물 측정 아님' if DRY_RUN else 'LIVE — ADC 읽기')
    print(f"{'Board':<8} {'Addr':<8} {'VIN (V)':>12} {'VOUT (V)':>12} {'IIN (A)':>12}")
    for b in boards:
        v = readings[b.name]
        print(f"{b.name:<8} {b.address:#04x}     {v['VIN_V']:12.5f} {v['VOUT_V']:12.5f} {v['IIN_A']:12.6f}")
    return readings

measurements = read_dual_measurements()
# main_values = read_measurements(master)
# sub_values = read_measurements(slave)
""")
cell("markdown", """
## 4. 전력 동작은 별도 셀에서 수동 실행
Figure 9의 공통 PMID 조건에 맞춘 입력 경로, QB/FET 상태, 전원/부하 및 보호 임계값을
준비한 뒤 실행하는 보조 함수입니다. 이 노트북은 자동 전원 시퀀스를 제공하지 않습니다.
보호를 일괄 해제하던 기존 debug_init()은 적용하지 않습니다.
CP_EN은 두 주소에 순차 전송되며 실제 스위칭 여부는 CP_SWITCHING_STAT/파형으로 확인합니다.
""")
cell("code", """
def start_both(*, power_path_ready=False):
    if not power_path_ready:
        raise RuntimeError('실제 입력 경로/전원/부하/보호값 준비 후 power_path_ready=True로 호출하세요.')
    identify()
    state = snapshot()
    if state['Main']['MODE'] != state['Sub']['MODE'] or state['Main']['MODE'] not in range(4):
        raise RuntimeError('두 보드의 forward MODE가 같아야 합니다.')
    for name, role in (('Main', 1), ('Sub', 0)):
        for field, expected in {'CP_EN': 0, 'SYNC_ROLE': role, 'SYNC_EN': 1,
                                'DUAL_CONFIG': 0, 'ADC_RATE': 1, 'ADC_EN': 1}.items():
            if state[name][field] != expected:
                raise RuntimeError(f'{name}: {field} 설정을 확인하세요.')
    try:
        for b in (slave, master):
            b.write('CP_EN', 1)
        sleep(0.1)
        result = snapshot()
        if any(not result[b.name]['CP_EN'] or not result[b.name]['CP_SWITCHING_STAT'] for b in boards):
            raise RuntimeError('두 보드 스위칭 미확인. STAT/전원 조건을 확인하세요.')
        return result
    except Exception as cause:
        try:
            stop_both()
        except Exception as cleanup:
            raise RuntimeError(f'{cause}; cleanup: {cleanup}') from cause
        raise

# start_both(power_path_ready=True)  # 실물 조건 준비 후 명시적으로 실행
# stop_both()                       # 두 보드 CP 정지
""")
cell("markdown", """
## 5. 종료
CP OFF 확인 후 USB 연결을 닫습니다. 전원 장비 출력은 별도로 종료하세요.
CP OFF 실패 시 연결을 유지해 재시도할 수 있게 합니다.
""")
cell("code", """
def close_dual():
    global bridge
    if bridge is not None:
        stop_both()
        bridge.close()
        bridge = None

# close_dual()
""")

if __name__ == '__main__':
    notebook = dict(cells=cells, metadata={
        'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'},
        'language_info': {'name': 'python'}}, nbformat=4, nbformat_minor=4)
    dest = Path(__file__).resolve().parents[1] / 'sc85853 dual config.ipynb'
    dest.write_text(json.dumps(notebook, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(dest)
