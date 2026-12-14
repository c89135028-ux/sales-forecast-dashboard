# -*- coding: utf-8 -*-
"""【月度复盘数据】板块的数据构建器。

数据源：日明细数据 (22).xlsx —— 月表，覆盖 2026-01 ~ 2026-11 共 11 个完整月，
站点 Amazon.com.mx.new / Amazon.com.br.new，业务组 拉美家具桌椅组 / 拉美收纳宠户组。

顶部「站点」「业务组」两个胶囊筛选器联动（站点 ∈ 全部/MX/BR，业务组 ∈ 全部/家具组/收纳组），
下方表格按筛选后的范围逐月展示 6 个指标。为此预计算 **站点 × 业务组 的 9 种组合**。

6 个指标（口径与主看板 build_data_month.py 完全一致）：
    w70      70%-130%预测权重      = 该范围内「加权达成落在[70%,130%]的 SKU 预测量」 ÷ 该范围加权预测
    wRate    加权达成              = 订单销量 ÷ 销售预测(加权)
    wRateOos 加权达成(断货清洗)    = 订单销量 ÷ 断货清洗-销售预测
    mRate    最新版达成            = 订单销量 ÷ 销售预测(最新版)
    mRateOos 最新版达成(断货清洗)  = 订单销量 ÷ 断货清洗-销售预测(最新版)
    dms      实际DMS               = 订单销量 ÷ 当月自然天数

- 70%-130% 预测量以「SKU 行」为单位判区间（该行 订单销量/销售预测(加权) ∈ [70%,130%]），
  先判后按范围汇总（与主看板 f1q 同口径）。
- 每个组合附带：
    total  跨月整体（Σ分子 ÷ Σ分母；dms = Σ订单 ÷ Σ当月天数）
    mom    最新月环比（达成率/权重类 = 百分点差；dms = 环比增长率）

用法：python build_review.py
"""
import calendar
import json
import math
import os
import numpy as np
import pandas as pd

SRC = r'E:/ziel浏览器下载/日明细数据 (22).xlsx'
OUT = r'E:/WorkBuddy/2026-09-20-13-53-33/build/review.json'

TIME_COL = '年月'
SITE_NAME = {
    'Amazon.com.mx.new': '墨西哥站 (MX)',
    'Amazon.com.br.new': '巴西站 (BR)',
}

PCT_KEYS = ('w70', 'wRate', 'wRateOos', 'mRate', 'mRateOos')

METRICS = [
    {'key': 'w70',      'label': '70%-130%预测权重',        'fmt': 'pct'},
    {'key': 'wRate',    'label': '加权达成',                 'fmt': 'pct'},
    {'key': 'wRateOos', 'label': '加权达成(断货清洗)',       'fmt': 'pct'},
    {'key': 'mRate',    'label': '最新版达成',               'fmt': 'pct'},
    {'key': 'mRateOos', 'label': '最新版达成(断货清洗)',     'fmt': 'pct'},
    {'key': 'dms',      'label': '实际DMS',                  'fmt': 'num'},
]


def _r(x, nd=4):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(float(x), nd)


def rate_of(a, b):
    if b is None or b <= 0:
        return None
    return _r(a / b)


def month_days(iso):
    y, m = map(int, iso.split('-'))
    return calendar.monthrange(y, m)[1]


def main():
    d = pd.read_excel(SRC, sheet_name=0)
    d = d[d[TIME_COL].astype(str) != '合计'].copy()
    d[TIME_COL] = pd.to_datetime(d[TIME_COL]).dt.strftime('%Y-%m')
    for c in ('最早SKU', '预测SKU', '业务组', 'BU', '产品组', '三级分类',
              '业务负责人', '预测站点', '国家Listing'):
        if c in d.columns:
            d[c] = d[c].astype(str).str.strip()
    for c in ('销售预测(加权)', '订单销量', '断货清洗-销售预测', '销售预测(M-1)',
              '断货清洗-销售预测(M-1)', '销售预测(最新版)', '断货清洗-销售预测(最新版)'):
        d[c] = pd.to_numeric(d[c], errors='coerce').fillna(0.0)
    for c in ('业务组', '预测站点', 'BU', '产品组', '三级分类', '业务负责人'):
        if c in d.columns:
            d[c] = d[c].fillna('（未标注）').astype(str).str.strip()
    BU_GROUP = {
        '衣物收纳BU': '拉美收纳宠户组',
        '宠物用品BU': '拉美收纳宠户组',
        '户外休闲BU': '拉美收纳宠户组',
        '厨卫&寝具BU': '拉美家具桌椅组',
        '家具BU': '拉美家具桌椅组',
        '装饰&桌椅BU': '拉美家具桌椅组',
    }
    _blank = d['业务组'].isin(['', '（未标注）', 'nan', 'None', 'NaN'])
    if _blank.any():
        _fill = d.loc[_blank, 'BU'].map(BU_GROUP)
        d.loc[_blank, '业务组'] = d.loc[_blank, '业务组'].where(_fill.isna(), _fill)
        print(f'业务组兜底：空值 {int(_blank.sum())} 行 → 按 BU 归属补齐 {int(_fill.notna().sum())} 行')

    # 70%-130% 加权预测量：SKU 行级别判区间（口径同 build_data_month.py 的 f1q）
    f1 = d['销售预测(加权)']
    sku_rate = np.where(f1 > 0, d['订单销量'] / f1, np.nan)
    d['_f1q'] = np.where((sku_rate >= 0.7) & (sku_rate <= 1.3), f1, 0.0)
    d['_days'] = d[TIME_COL].map(month_days)

    months = sorted(d[TIME_COL].unique())
    total_days = sum(month_days(m) for m in months)
    periods = []
    for m in months:
        y, mo = map(int, m.split('-'))
        periods.append({'iso': m, 'label': f'{y}年{mo}月', 'days': month_days(m)})

    def agg(sub, days=None):
        a = float(sub['订单销量'].sum())
        f1s = float(sub['销售预测(加权)'].sum())
        f2s = float(sub['断货清洗-销售预测'].sum())
        f4s = float(sub['销售预测(最新版)'].sum())
        f5s = float(sub['断货清洗-销售预测(最新版)'].sum())
        f1q = float(sub['_f1q'].sum())
        if days is None:
            days = int(sub['_days'].iloc[0]) if len(sub) else 0
        return {
            'w70': rate_of(f1q, f1s),
            'wRate': rate_of(a, f1s),
            'wRateOos': rate_of(a, f2s),
            'mRate': rate_of(a, f4s),
            'mRateOos': rate_of(a, f5s),
            'dms': _r(a / days) if days > 0 else None,
        }

    def mom(last, prev):
        out = {}
        for k in PCT_KEYS:
            out[k] = _r(last[k] - prev[k]) if (last[k] is not None and prev[k] is not None) else None
        ld, pd_ = last['dms'], prev['dms']
        out['dms'] = _r((ld - pd_) / pd_) if (ld is not None and pd_ not in (None, 0)) else None
        return out

    def combo(site, group):
        sub = d
        if site != 'all':
            sub = sub[sub['预测站点'] == site]
        if group != 'all':
            sub = sub[sub['业务组'] == group]
        row = {m: agg(sub[sub[TIME_COL] == m]) for m in months}
        row['total'] = agg(sub, days=total_days)
        row['mom'] = mom(row[months[-1]], row[months[-2]])
        return row

    sites = sorted(d['预测站点'].unique(), key=lambda s: (0 if '.mx' in str(s) else 1, str(s)))
    groups = sorted(d['业务组'].unique())

    combos = {}
    for site in ['all'] + sites:
        for group in ['all'] + groups:
            combos[f'{site}|{group}'] = combo(site, group)

    payload = {
        'builtAt': pd.Timestamp.now().strftime('%Y-%m-%d %H:%M'),
        'src': os.path.basename(SRC),
        'unit': '月',
        'periods': periods,
        'metrics': METRICS,
        'lastIso': months[-1],
        'prevIso': months[-2],
        'sites': [{'code': s, 'label': SITE_NAME.get(s, s)} for s in sites],
        'groups': groups,
        'combos': combos,
    }

    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))

    print('月份:', months, '合计天数:', total_days)
    print('站点:', sites)
    print('业务组:', groups)
    print('组合数:', len(combos))
    print('json bytes:', len(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')))
    print()

    def pct(x):
        return f'{x*100:.1f}%' if x is not None else '—'

    def dms(x):
        return f'{x:,.0f}' if x is not None else '—'

    # 抽样核对：几个组合的合计行
    for key in [f'all|all', f'{sites[0]}|all', f'all|{groups[1]}', f'{sites[0]}|{groups[1]}']:
        t = combos[key]['total']
        print(f'{key}: 合计 w70={pct(t["w70"])} wRate={pct(t["wRate"])} wRateOos={pct(t["wRateOos"])} '
              f'mRate={pct(t["mRate"])} mRateOos={pct(t["mRateOos"])} dms={dms(t["dms"])}')


if __name__ == '__main__':
    main()
