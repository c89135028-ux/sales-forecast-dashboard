# -*- coding: utf-8 -*-
"""独立核对：从源 xlsx 直读库存三列，与 build/inventory.json 逐项比对。

为什么需要它：`test_dashboard.js` 的「库存取值」用例是拿**页面 vs inventory.json**
比对 —— 两者同源，一旦 `build_inventory.py` 读错源表列，页面与 json 会「一致地错」，
测试照样全绿（2026-12-10 晾衣架事故就是这样漏过的）。
本脚本改为**从 xlsx 独立重算**（列位置按表头文字定位，不依赖脚本里的硬编码），
与 json 逐项比对，能真正拦住「读错列 / 读错行 / 漏 BU」这类源表侧错误。

用法：python build/verify_inventory.py
"""
import json
import pathlib
import sys

import openpyxl

BUILD = pathlib.Path(__file__).resolve().parent
ROOT = BUILD.parent
INV_JSON = BUILD / 'inventory.json'

SRC = pathlib.Path(r'E:/ziel浏览器下载/MX&BR冲坑周跟进-W48.xlsx')
HEADER_ROW = 4
COUNTRIES = ('MX', 'BR')
STOCK_HEADS = ('总可销售展示库存', '7DMS', '可售天数')


def num(v):
    """与 build_inventory.to_num 同规则。"""
    if v is None or v == '':
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(',', '')
    if s in ('∞', 'Infinity', '#DIV/0!', '#VALUE!', '-'):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def locate(ws, name):
    for c in range(1, ws.max_column + 1):
        v = ws.cell(HEADER_ROW, c).value
        if v is not None and str(v).strip() == name:
            return c
    raise RuntimeError(f'表头未找到列：{name}')


def locate_stock(ws):
    row = [ws.cell(HEADER_ROW, c).value for c in range(1, ws.max_column + 1)]
    t = [str(v).strip() if v is not None else '' for v in row]
    for i in range(len(t) - 2):
        if (t[i], t[i + 1], t[i + 2]) == STOCK_HEADS:
            return i + 1, i + 2, i + 3
    raise RuntimeError(f'表头未找到库存三列 {STOCK_HEADS}')


def finish(s_, d_):
    days = round(s_ / d_, 4) if d_ > 0 else ('∞' if s_ > 0 else 0)
    return [round(s_, 4), round(d_, 4), days]


def main():
    wb = openpyxl.load_workbook(SRC, read_only=True, data_only=True)
    inv = json.loads(INV_JSON.read_text(encoding='utf-8'))

    if inv.get('src') != SRC.name:
        print(f'⚠ inventory.json 的 src={inv.get("src")} 与脚本 SRC={SRC.name} 不一致')

    bad_total, checked_total = 0, 0
    for kind, sheet, keyname in (('cat', '5.三级分类', '三级分类'),
                                 ('listing', '6.Listing', '国家listing')):
        ws = wb[sheet]
        ck = locate(ws, keyname)
        cs, cd, cy = locate_stock(ws)
        cbu = locate(ws, 'BU') if kind == 'cat' else None
        print(f'[{sheet}] key={keyname}(列{ck}) 库存={cs}/{cd}/{cy}'
              + (f' BU列={cbu}' if cbu else ''))

        for country in COUNTRIES:
            agg, agg_bu = {}, {}
            for r in ws.iter_rows(min_row=HEADER_ROW + 1, max_row=ws.max_row, values_only=True):
                if len(r) < cy:
                    continue
                if str(r[0] or '').strip().upper() != country:
                    continue
                k = str(r[ck - 1] or '').strip()
                if not k:
                    continue
                s_, d_ = num(r[cs - 1]), num(r[cd - 1])
                a = agg.setdefault(k, [0.0, 0.0])
                a[0] += (s_ or 0); a[1] += (d_ or 0)
                if cbu:
                    kb = k + '\u0001' + str(r[cbu - 1] or '').strip()
                    b = agg_bu.setdefault(kb, [0.0, 0.0])
                    b[0] += (s_ or 0); b[1] += (d_ or 0)

            ind = {k: finish(v[0], v[1]) for k, v in agg.items()}
            j = inv[kind][country]
            diff = [k for k in set(ind) | set(j) if ind.get(k) != j.get(k)]
            checked_total += len(ind)
            bad_total += len(diff)
            print(f'   {kind}/{country}: 独立{len(ind)} vs json{len(j)} → 不一致 {len(diff)}'
                  + ('  OK' if not diff else '  ✕'))
            for k in diff[:5]:
                print(f'      {k!r} 独立={ind.get(k)} json={j.get(k)}')

            if cbu:
                indb = {k: finish(v[0], v[1]) for k, v in agg_bu.items()}
                jb = inv['catBu'][country]
                db = [k for k in set(indb) | set(jb) if indb.get(k) != jb.get(k)]
                checked_total += len(indb)
                bad_total += len(db)
                print(f'   catBu/{country}: 独立{len(indb)} vs json{len(jb)} → 不一致 {len(db)}'
                      + ('  OK' if not db else '  ✕'))
                for k in db[:5]:
                    print(f'      {k!r} 独立={indb.get(k)} json={jb.get(k)}')

    print()
    print(f'共核对 {checked_total} 项，不一致 {bad_total} 项 → '
          + ('ALL CHECKS PASSED' if bad_total == 0 else '✕ 有差异'))
    return 0 if bad_total == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
