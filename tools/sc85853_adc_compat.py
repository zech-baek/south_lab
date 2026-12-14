"""Attach ADC properties to existing addressed IC instances without reconnecting."""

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


def _status_adc(self):
    from tabulate import tabulate
    rows = []
    for name, (field, scale, unit) in ADC_TABLE.items():
        raw = self.read(field)
        rows.append([name + '_adc', raw, raw * scale, unit])
    print(f'{self.name} @ 0x{self.address:02X}')
    print(tabulate(rows, headers=['ADC', 'Raw', 'Value', 'Unit']))


def enable_adc_properties(*instances):
    """Patch actual instance classes, including stale Jupyter class definitions.

    Does not read/write registers or replace instances/bridge handles.
    """
    for cls in {type(instance) for instance in instances}:
        if not callable(getattr(cls, 'read', None)):
            raise TypeError('Expected addressed IC with read(field) support')
        for name, (field, scale, unit) in ADC_TABLE.items():
            setattr(cls, name + '_adc', property(
                lambda self, field=field, scale=scale: self.read(field) * scale,
                doc=f'{field} converted to {unit}; no ADC trigger.'))
        cls.status_adc = property(_status_adc)
    print('ADC properties ready for existing ic1/ic2 (no hardware changes)')
