"""Static type-library dumper for MTS COM components (read-only).

Run:  uv run --no-project --managed-python --with comtypes python prototype/tlb_dump.py <dll|exe> [name-filter]

Loads the embedded TLB resource via oleaut32!LoadTypeLibEx(REGKIND_NONE); no DLL code
is executed and nothing is written to the registry.
"""
from __future__ import annotations

import ctypes
import sys

import comtypes.typeinfo as ti
from comtypes import automation

VT = {0: "void", 1: "null", 2: "short", 3: "long", 4: "float", 5: "double", 6: "CY", 7: "DATE",
      8: "BSTR", 9: "IDispatch*", 10: "SCODE", 11: "VARIANT_BOOL", 12: "VARIANT", 13: "IUnknown*",
      14: "DECIMAL", 16: "char", 17: "byte", 18: "unsigned short", 19: "unsigned long",
      20: "__int64", 21: "unsigned __int64", 22: "int", 23: "unsigned int", 24: "void", 25: "HRESULT",
      26: "PTR", 27: "SAFEARRAY", 28: "CARRAY", 29: "USERDEFINED", 30: "LPSTR", 31: "LPWSTR",
      36: "RECORD", 37: "INT_PTR", 38: "UINT_PTR", 64: "FILETIME", 65: "BLOB", 66: "STREAM",
      67: "STORAGE", 68: "STREAMED_OBJECT", 69: "STORED_OBJECT", 70: "BLOB_OBJECT", 71: "CF",
      72: "CLIPSID", 73: "HRESULT", 74: "LPCOLESTR", 75: "POINTER"}
TYPE_KIND = {0: "enum", 1: "record", 2: "module", 3: "interface", 4: "dispatch", 5: "coclass",
             6: "alias", 7: "union"}
FUNC_KIND = {1: "static?", 2: "static", 3: "virtual", 4: "dispatch", 5: "purevirtual"}
INV_KIND = {1: "func", 2: "get", 4: "put", 8: "putref"}
PARAM_FLAGS = [(1, "in"), (2, "out"), (4, "lcid"), (8, "retval"), (16, "opt"), (32, "hasdefault")]


def tname(tinfo, tdesc, depth=0):
    vt = tdesc.vt
    if vt == 26 and depth < 6 and tdesc.lptdesc:
        return tname(tinfo, tdesc.lptdesc.contents, depth + 1) + "*"
    if vt == 27 and depth < 6 and tdesc.lptdesc:
        return "SAFEARRAY(" + tname(tinfo, tdesc.lptdesc.contents, depth + 1) + ")"
    if vt == 29:
        try:
            ref = tinfo.GetRefTypeInfo(tdesc.hreftype)
            return ref.GetDocumentation(-1)[0] or "USERDEFINED"
        except Exception:
            return "USERDEFINED"
    return VT.get(vt, "VT_%d" % vt)


def dump(path: str, flt: str | None) -> int:
    tlb = ti.LoadTypeLibEx(path)
    attr = tlb.GetLibAttr()
    print("Library: %s  version %d.%d  guid=%s  (%d types)  file=%s" % (
        tlb.GetDocumentation(-1)[0], attr.wMajorVerNum, attr.wMinorVerNum, attr.guid, tlb.GetTypeInfoCount(), path))
    for i in range(tlb.GetTypeInfoCount()):
        info = tlb.GetTypeInfo(i)
        ta = info.GetTypeAttr()
        kind = TYPE_KIND.get(ta.typekind, str(ta.typekind))
        name, doc, _, _ = info.GetDocumentation(-1)
        if flt and flt not in (name or "").lower():
            continue
        print("\n[%s] %s  guid=%s" % (kind, name, ta.guid))
        if doc:
            print("    doc: %s" % doc.replace("\n", " "))
        if kind == "coclass":
            for j in range(ta.cImplTypes):
                try:
                    ref = info.GetRefTypeInfo(info.GetRefTypeOfImplType(j))
                    print("    implements: %s  (flags=0x%x)" % (ref.GetDocumentation(-1)[0], info.GetImplTypeFlags(j)))
                except Exception as e:
                    print("    <impl %d: %s>" % (j, e))
            continue
        if kind == "enum":
            for j in range(ta.cVars):
                vd = info.GetVarDesc(j)
                vname = info.GetNames(vd.memid)[0]
                try:
                    var = ctypes.cast(vd._.lpvarValue, ctypes.POINTER(automation.VARIANT)).contents
                    val = var.value
                except Exception:
                    try:
                        val = vd._.oInst
                    except Exception:
                        val = None
                print("    %s = %s" % (vname, val if val is not None else "<n/a>"))
            continue
        if kind in ("dispatch", "interface"):
            rows = []
            for j in range(ta.cFuncs):
                fd = info.GetFuncDesc(j)
                names = info.GetNames(fd.memid)
                fname = names[0]
                params = []
                for p in range(fd.cParams):
                    ed = fd.lprgelemdescParam[p]
                    wpf = getattr(ed, "wParamFlags", None)
                    if wpf is None:
                        wpf = getattr(ed._, "wParamFlags", 0)
                    flags = " ".join(k for bit, k in PARAM_FLAGS if wpf & bit)
                    pn = names[p + 1] if p + 1 < len(names) else ""
                    params.append("%s %s%s" % (tname(info, ed.tdesc), ("[%s] " % flags) if flags else "", pn))
                ret = tname(info, fd.elemdescFunc.tdesc)
                inv = INV_KIND.get(fd.invkind, str(fd.invkind))
                rows.append("    %s %s(%s)  [memid=%d %s %s oVft=%d]" % (
                    ret, fname, ", ".join(params), fd.memid, inv, FUNC_KIND.get(fd.funckind, str(fd.funckind)), fd.oVft))
            for r in sorted(rows, key=lambda s: (("get_" in s.split("(")[0] or "put_" in s.split("(")[0] or "set_" in s.split("(")[0]), s)):
                print(r)
            continue
        if kind in ("record", "union", "module", "alias"):
            for j in range(ta.cVars):
                vd = info.GetVarDesc(j)
                print("    %s %s" % (tname(info, vd.elemdescVar.tdesc), info.GetNames(vd.memid)[0]))
    return 0


if __name__ == "__main__":
    sys.exit(dump(sys.argv[1], sys.argv[2].lower() if len(sys.argv) > 2 else None))
