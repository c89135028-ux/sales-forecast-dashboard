# -*- coding: utf-8 -*-
"""把各粒度的 data*.json 合并成单文件看板用的 data_all.json。

结构：{"builtAt": "...", "modes": [ {…周报数据…, "key":"week", "name":"周"}, {…月报数据…, "key":"month", "name":"月"} ]}
模板只认 DB.modes，每个 mode 的字段与单期数据完全一致 —— 加「季报」只需在下面加一条。

用法：python merge_data.py
"""
import json
import pathlib
import pandas as pd

BUILD = pathlib.Path(__file__).resolve().parent
OUT = BUILD / 'data_all.json'

# (key, 芯片显示名, 数据文件) —— 顺序即芯片顺序，第一条是默认粒度
MODES = [
    ('week',  '周', 'data.json'),
    ('month', '月', 'data_month.json'),
]


def main():
    modes = []
    for key, name, fn in MODES:
        p = BUILD / fn
        if not p.exists():
            print('跳过（缺少）:', fn)
            continue
        d = json.loads(p.read_text(encoding='utf-8'))
        d['key'] = key
        d['name'] = name
        modes.append(d)
        print(f'{key:5s} ← {fn:20s} 周期 {len(d["periods"])} 个｜明细 {len(d["recs"])} 条｜单位 {d["unit"]}')

    # 巴西淘汰清单：列 = 最早SKU / 状态（淘汰 | 保留），模板在 BR 站点时据此分出「淘汰 / 正常 / 全量」。
    # 用户 2026-12-01：以「SKU淘汰清单-1126.xlsx」的**最早SKU 状态**为准更新；**保留=正常**。
    # 所以只有状态为「淘汰」的进 elimSkus；「保留」的即正常，无需另外登记。
    ELIM_PATH = pathlib.Path(r'E:/不重要文件/SKU淘汰清单-1126.xlsx')
    ELIM_STATUS_COL = '状态更新1126确认'      # 新版清单的状态列名（旧版无此列 = 全部按淘汰）
    elimSkus = []
    if ELIM_PATH.exists():
        elim_df = pd.read_excel(ELIM_PATH)
        sku_col = '最早SKU'
        if sku_col not in elim_df.columns:
            sku_col = elim_df.columns[0]
        skus = elim_df[sku_col].astype(str).str.strip()
        if ELIM_STATUS_COL in elim_df.columns:
            st = elim_df[ELIM_STATUS_COL].astype(str).str.strip()
            keep = skus[st == '淘汰']
            n_all, n_keep = len(skus), len(keep)
            print(f'巴西淘汰清单: {ELIM_PATH.name} → 总计 {n_all} 个最早SKU，'
                  f'其中「淘汰」{n_keep} 个、「保留(=正常)」{n_all - n_keep} 个')
        else:
            keep = skus
            print(f'巴西淘汰清单: {ELIM_PATH.name} → {len(skus)} 个最早SKU（无状态列，全部按淘汰）')
        elimSkus = sorted(set(v for v in keep.tolist() if v and v.lower() != 'nan'))
        print(f'  elimSkus（淘汰）= {len(elimSkus)} 个')
    else:
        print('巴西淘汰清单缺失，跳过:', ELIM_PATH)

    # 库存三列（FBA总可销售展示库存 / 7DMS / 可售天数），只有 MX 口径，由 build_inventory.py 生成
    INV_PATH = BUILD / 'inventory.json'
    inv = {}
    if INV_PATH.exists():
        inv = json.loads(INV_PATH.read_text(encoding='utf-8'))
        print(f"库存数据: 三级分类 {len(inv.get('cat', {}))} 项｜Listing {len(inv.get('listing', {}))} 项"
              f"｜{inv.get('tag') or '-'} / {inv.get('asOf') or '-'}")
    else:
        print('库存数据缺失，跳过:', INV_PATH)

    # 月度复盘数据（站点×业务组 9 种组合 × 每月 6 指标），由 build_review.py 生成
    REVIEW_PATH = BUILD / 'review.json'
    review = {}
    if REVIEW_PATH.exists():
        review = json.loads(REVIEW_PATH.read_text(encoding='utf-8'))
        print(f"月度复盘: {len(review.get('periods', []))} 个月｜站点 {len(review.get('sites', []))}｜"
              f"业务组 {len(review.get('groups', []))}｜组合 {len(review.get('combos', {}))}")
    else:
        print('月度复盘数据缺失，跳过:', REVIEW_PATH)

    payload = {
        'builtAt': pd.Timestamp.now().strftime('%Y-%m-%d %H:%M'),
        'modes': modes,
        'elimSkus': elimSkus,
        'inv': inv,
        'review': review,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print('written:', OUT, OUT.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
