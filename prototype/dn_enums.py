import sys, dnfile
p = sys.argv[1]
f = dnfile.dnPE(p)
const = {}
for row in (f.net.mdtables.Constant.rows if f.net.mdtables.Constant else []):
    const[id(row.Parent.row)] = row.Value
for r in f.net.mdtables.TypeDef.rows:
    ext = r.Extends
    if ext is None or str(getattr(ext.row, 'TypeName', '')) != 'Enum':
        continue
    vals = []
    for fl in r.FieldList:
        v = const.get(id(fl.row))
        if v is not None:
            raw = v.value
            b = bytes(raw) if not isinstance(raw, (bytes, bytearray)) else raw
            if 0 < len(b) <= 8:
                vals.append('%s=%d' % (str(fl.row.Name), int.from_bytes(b, 'little', signed=True)))
            else:
                vals.append('%s=0x%s' % (str(fl.row.Name), b.hex()))
    if vals:
        print('%s.%s: %s' % (str(r.TypeNamespace), str(r.TypeName), ', '.join(vals)))
