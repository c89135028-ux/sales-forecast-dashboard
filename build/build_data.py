# -*- coding: utf-8 -*-
"""【周报】把多个源表**滚动合并**成看板所需的紧凑 JSON。

口径：看板是**滚动窗口** —— 历史周期要一直留着，新数据往后追加，**不是整批覆盖**。
所以 `SRCS` 是一个列表，按顺序读入并纵向拼接；同一个「周首日」以靠后的源为准（用于修订某周时覆盖）。
本题不需要覆盖（各源周期互不重叠），但保留该规则以便某周被重出时直接覆盖。

当前：
  - `(21)` 历史 4 周：2026-08-23 / 08-30 / 09-06 / 09-13
  - `(24)` 最新 2 周：2026-09-20 / 09-27
  → 合并后 6 周（两份表列集合完全一致，17 列，可直接拼接）。

⚠️ 这些源表是历史数据的**唯一来源**，构建时要读它们，请勿删除。
   下一批新数据到手时，把新表**追加**到 `SRCS` 末尾即可（不要替换旧条目）。

维度口径说明：各源表自带业务组/产品组/业务负责人/国家Listing/最早SKU，不做跨期回填；
listing 只用 (国家, 最早SKU) 查对应表补**源表为空**的行（源表已有值即使与对应表不同也以源表为准）。
"""
import json
import math
import os
import numpy as np
import pandas as pd

# 滚动合并：按顺序读入并拼接，同一个「周首日」以靠后的源为准（新数据往后追加，不替换旧的）
SRCS = [
    r'D:/Thinkpad/下载/日明细数据 (21).xlsx',   # 历史 4 周：08-23 / 08-30 / 09-06 / 09-13
    r'D:/Thinkpad/下载/日明细数据 (24).xlsx',   # 2 周：09-20 / 09-27
    r'D:/Thinkpad/下载/日明细数据 (34).xlsx',   # 1 周：10-04（17列齐全，免回填）
    r'D:/Thinkpad/下载/日明细数据 (36).xlsx',   # 1 周：10-11（17列齐全，免回填）
    r'D:/Thinkpad/下载/日明细数据 (38).xlsx',   # 1 周：10-18（17列齐全，免回填）
    r'C:/Users/Thinkpad/Downloads/日明细数据 (1).xlsx',   # 1 周：10-25（17列齐全，免回填）
    r'E:/ziel浏览器下载/日明细数据 (1).xlsx',   # 1 周：11-01（17列齐全，免回填）
    r'E:/ziel浏览器下载/日明细数据 (7).xlsx',   # 1 周：11-08（2026-11-08 ~ 11-14，17列齐全）
    r'E:/ziel浏览器下载/日明细数据 (9).xlsx',   # 1 周：11-15（2026-11-15 ~ 11-21，17列齐全）
    r'E:/ziel浏览器下载/日明细数据 (11).xlsx',  # 4 周：11-01 / 11-08 / 11-15 / 11-22（整期重出；11-22 为新增周）
    r'E:/ziel浏览器下载/日明细数据 (17).xlsx',  # 1 周：11-29（2026.11.29~12.05，新增周，2026-12-08）
    r'E:/ziel浏览器下载/日明细数据 (24).xlsx',  # 1 周：12-06（2026.12.06~12.12，新增周，2026-12-14）
    r'E:/ziel浏览器下载/日明细数据 (27).xlsx',  # 4 周：11-29 / 12-06 / 12-13 / 12-20（整期重出；12-13 / 12-20 为新增周，2026-12-22）
]
# 维度口径以「最新源」为准：BU / 三级分类 / 产品组 / 业务组 / 业务负责人
# 用户 11-17：这五项基础信息「以我给你的表为准，表里都是最新最准确的」。
# 注意属性可能**按站点不同**（实测 32 个 SKU 的负责人是巴西=蓝晓琳 / 墨西哥=吴珍妮），
# 所以映射键必须是 (最早SKU, 预测站点)，只按 SKU 会把两个负责人合并成一个。
LATEST_ATTR_SRC = [
    r'E:/ziel浏览器下载/日明细数据 (28).xlsx',  # 2026-12 月表（12.1-12.20 部分月，最新修订，2026-12-22）
    # 注：不再并列 (23)+(24)——(28) 已完全覆盖二者全部 SKU（0 缺失，还多 36 键），
    # 且负责人已更新（家具BU 陈晓龙→吴珍妮、装饰&桌椅BU 高闽琪→何欣欣 等 48 键），
    # 并列会让「apply_latest_attrs 的众数取负责人」与「verify_data 的后覆盖」逻辑分叉。
    # 五项信息以 (28) 最新月表为准，与月报构建器保持一致。
]
LATEST_ATTR_COLS = ['BU', '三级分类', '产品组', '业务组', '业务负责人']
# 业务组 ↔ BU 归属表（用户 2026-11-10 给定）——**仅作兜底**：源表业务组为空时才用；
# 用户 11-17 明确「表里写的为准」，故不再覆盖源表已有的业务组。
BU_GROUP = {
    '衣物收纳BU': '拉美收纳宠户组',
    '宠物用品BU': '拉美收纳宠户组',
    '户外休闲BU': '拉美收纳宠户组',
    '厨卫&寝具BU': '拉美家具桌椅组',
    '家具BU':     '拉美家具桌椅组',
    '装饰&桌椅BU': '拉美家具桌椅组',
}
TIME_COL = '周首日'
# 用户 2026-12-22：12-20 周仅 1 天数据（部分周，订单已超整周预测），从周报删除，最新周为 12-13。
EXCLUDE_WEEKS = {'2026-12-20'}
# 兜底：仅当源表缺「业务组 / 产品组 / 业务负责人」列时才启用，按 最早SKU 从上一期明细回填
ATTR_SRC = r'D:/Thinkpad/下载/日明细数据 (24).xlsx'   # (33) 缺产品组时用最近的含列周表回填
ATTR_COLS = ['业务组', '产品组', '业务负责人']
# listing 对应表：列 = 国家 / 最早SKU / 最新国家Listing，用于回填源表中空白的 listing
LISTING_MAP = r'E:/不重要文件/国家listing对应表.xlsx'
OUT = r'E:/WorkBuddy/2026-09-20-13-53-33/build/data.json'

# 站点 → 对应表里的国家取值（同一 SKU 在巴西 / 墨西哥的 listing 编码不同，必须双键关联）
SITE2NAT = {
    'Amazon.com.br.new': '巴西',
    'Amazon.com.mx.new': '墨西哥',
}
_NAN_WORDS = ['', 'nan', 'None', 'NaN', 'NaT']

SITE_NAME = {
    'Amazon.com.mx.new': '墨西哥站 (MX)',
    'Amazon.com.br.new': '巴西站 (BR)',
}

METRICS = [
    '销售预测(加权)',            # 加权口径预测
    '断货清洗-销售预测',
    '销售预测(M-1)',
    '销售预测(最新版)',
    '断货清洗-销售预测(最新版)',
]


def r2(x):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return 0.0
    return round(float(x), 2)


def read_source(path):
    """读一个源表：剔除末行「合计」，把周首日规范成 'YYYY-MM-DD'。"""
    d = pd.read_excel(path, sheet_name=0)
    d = d[d[TIME_COL].astype(str) != '合计'].copy()
    d[TIME_COL] = pd.to_datetime(d[TIME_COL]).dt.strftime('%Y-%m-%d')
    return d


def merge_sources(paths):
    """滚动合并多个源；同一个「周首日」只保留**最后一个**提供它的源的全部行。

    ⚠️ 不能写成 `drop_duplicates(subset=[TIME_COL])` —— 那会把每周只留一行。
    这里先按「后源优先」算出每个周期的归属源，再整周取该源的数据。
    """
    frames = [read_source(p) for p in paths]
    owner = {}
    for i, d in enumerate(frames):
        for w in d[TIME_COL].unique():
            owner[w] = i                      # 后出现的源覆盖先出现的
    parts = []
    for i, d in enumerate(frames):
        sel = d[d[TIME_COL].map(owner) == i]
        if len(sel):
            ws = sorted(sel[TIME_COL].unique())
            print(f'源 {os.path.basename(paths[i])} → 贡献 {len(ws)} 周：{", ".join(ws)}（{len(sel)} 行）')
            parts.append(sel)
        else:
            print(f'源 {os.path.basename(paths[i])} → 全部周期都被后面的源覆盖，忽略')
    return pd.concat(parts, ignore_index=True)


def apply_latest_attrs(df):
    """按最新源重建「(最早SKU, 预测站点) → BU/三级分类/产品组/业务组/业务负责人」映射，覆盖**所有周期**。

    用户 11-17：这五项基础信息一律以源表为准，表里就是最新最准确的；一个三级分类若分属两个
    BU / 产品组 / 业务组 / 负责人，也照表里写的来（不做人为归一、不强行合并）。

    键必须是 (最早SKU, 预测站点)：实测最新表里有 32 个 SKU 的负责人按站点不同
    （巴西=蓝晓琳 / 墨西哥=吴珍妮），只按 SKU 会取众数把两个人合成一个，各自数字就错位了。
    站点维度上仍查不到的，退回 SKU 级映射兜底。
    """
    paths = [p for p in LATEST_ATTR_SRC if os.path.exists(p)]
    if not paths:
        print('维度口径（最新源）：未找到基准文件，跳过')
        return df
    frames = []
    for p in paths:
        d = pd.read_excel(p, sheet_name=0)
        d = d[d.iloc[:, 0].astype(str) != '合计']
        frames.append(d)
    attr = pd.concat(frames, ignore_index=True)
    attr['最早SKU'] = attr['最早SKU'].astype(str).str.strip()
    if '预测站点' in attr.columns:
        attr['预测站点'] = attr['预测站点'].astype(str).str.strip()
    has_site = '预测站点' in attr.columns and '预测站点' in df.columns
    df_site = df['预测站点'].astype(str).str.strip() if has_site else None

    for c in LATEST_ATTR_COLS:
        if c not in attr.columns or c not in df.columns:
            continue
        sub = attr[['最早SKU', '预测站点', c]].dropna() if has_site else attr[['最早SKU', c]].dropna()
        sub = sub[sub[c].astype(str).str.strip() != '']
        if not len(sub):
            continue
        n_pair = 0
        if has_site:
            # 1) (最早SKU, 预测站点) 精确映射；同键多值取出现次数最多的
            cnt = sub.groupby(['最早SKU', '预测站点', c]).size().reset_index(name='n')
            cnt = cnt.sort_values(['最早SKU', '预测站点', 'n'],
                                  ascending=[True, True, False]).drop_duplicates(['最早SKU', '预测站点'])
            pair = dict(zip(zip(cnt['最早SKU'], cnt['预测站点']), cnt[c]))
            newv = pd.Series([pair.get((s, t)) for s, t in zip(df['最早SKU'], df_site)],
                             index=df.index, dtype=object)
            n_pair = int(newv.notna().sum())
        else:
            newv = pd.Series([None] * len(df), index=df.index, dtype=object)
        # 2) 站点级没查到的，退回 SKU 级兜底 —— 但**只对「全站点同值」的 SKU 生效**：
        #    若该 SKU 在表里按站点就有两个取值（如 BR=蓝晓琳 / MX=吴珍妮），
        #    拿另一个站点的人来兜底等于又把两个站点合并了，宁可保留源表原值。
        miss = newv.isna()
        n_sku = 0
        if miss.any():
            nun = sub.groupby('最早SKU')[c].nunique()
            single = set(nun[nun == 1].index)
            cnt2 = sub.groupby(['最早SKU', c]).size().reset_index(name='n')
            cnt2 = cnt2[cnt2['最早SKU'].isin(single)]
            cnt2 = cnt2.sort_values(['最早SKU', 'n'], ascending=[True, False]).drop_duplicates('最早SKU')
            mp2 = dict(zip(cnt2['最早SKU'], cnt2[c]))
            fill = df.loc[miss, '最早SKU'].map(mp2)
            n_sku = int(fill.notna().sum())
            newv.loc[miss] = fill
        mask = newv.notna()
        old = df[c].astype(str).str.strip()
        changed = int((mask & (old != newv.astype(str).str.strip())).sum())
        df.loc[mask, c] = newv[mask]
        print(f'维度口径（最新源）：{c} 覆盖 {int(mask.sum())} 行'
              f'（(SKU,站点) 命中 {n_pair} / SKU 兜底 {n_sku}），其中与原值不同 {changed} 行')
    return df


def apply_bu_group(df):
    """业务组兜底：**只补空值**，不覆盖源表已有的业务组。

    用户 11-17：「表里都是最新最准确的，以表为准」——所以源表写了什么就是什么，
    即使某个 BU 的行写成别的业务组（历史上 6~9% 串组）也不再强行归位。
    仅当源表该格为空 / 「（未标注）」时，才按 BU_GROUP 兜底，避免出现空业务组。
    """
    if 'BU' not in df.columns or '业务组' not in df.columns:
        return df
    bu = df['BU'].astype(str).str.strip()
    cur = df['业务组'].astype(str).str.strip()
    blank = cur.isin(['', '（未标注）', 'nan', 'None', 'NaN'])
    if not blank.any():
        print('业务组归类：源表业务组均已填写，按源表原值（不覆盖）')
        return df
    newv = bu.map(BU_GROUP)
    unknown = sorted(set(bu[blank & newv.isna()].unique()))
    if unknown:
        print(f'业务组归类：未登记的 BU {unknown} → 保持源表原值（请补充到 BU_GROUP）')
    mask = blank & newv.notna()
    df.loc[mask, '业务组'] = newv[mask]
    print(f'业务组归类：源表空白 {int(blank.sum())} 行，按归属表兜底 {int(mask.sum())} 行')
    return df


def unify_attr_history(df, time_col):
    """最新表里**已经没有这个 SKU**（停产 / 换型号）时，用它最后一次出现周期的归属统一全部历史。

    用户 11-17：历史归属与最新不一致就改成最新的。停产 SKU 在最新表里查不到，
    最新可得的信息就是「它最后一次出现时表里怎么写的」——按这个统一，
    保证一个 SKU（同一站点）从头到尾只有一个 BU/三级分类/产品组/业务组/负责人，不会被拆成两行。
    """
    key = ['最早SKU', '预测站点']
    if not set(key).issubset(df.columns) or time_col not in df.columns:
        return df
    for c in LATEST_ATTR_COLS:
        if c not in df.columns:
            continue
        s = df[[*key, time_col, c]].copy()
        s[c] = s[c].astype(str).str.strip()
        var = s.groupby(key)[c].transform('nunique')
        n_var = int((var > 1).sum())
        if not n_var:
            print(f'历史归属统一：{c} 无跨期冲突')
            continue
        last = s.sort_values(time_col).drop_duplicates(key, keep='last').set_index(key)[c]
        mi = pd.MultiIndex.from_arrays([df['最早SKU'], df['预测站点']])
        newv = pd.Series(last.reindex(mi).values, index=df.index)
        mask = newv.notna()
        changed = int((mask & (df[c].astype(str).str.strip() != newv)).sum())
        df.loc[mask, c] = newv[mask]
        print(f'历史归属统一：{c} {n_var} 行曾跨期不一致 → 按最后出现周期统一，改写 {changed} 行')
    return df


# 停产 SKU 负责人归属的查找键（用户 11-24：只给「站点 + 三级分类」）
ORPHAN_OWN_KEY = ['三级分类', 'BU', '预测站点']


def reassign_orphan_owner(df):
    """停产 SKU（最新表里已没有）的负责人：按 (三级分类, BU, 预测站点) 归属到最新负责人。

    用户 11-24：「全周期还残留 李灌蒿 / 蓝晓琳 …… 按照站点和三级分类，归属到最新负责人」——
    这批 SKU 新旧表都查不到（早已停产），保留历史值不合理，改为按它所属的
    **三级分类 + 站点** 去最新表里找当前负责人。

    ⚠️ 键必须带 BU：单用 (三级分类, 站点) 有 6 组跨 BU 冲突（本期跨 BU 的
    边桌 / 床头柜 / 斗柜 / 玄关桌 / 简易衣柜），带上 BU 后每组唯一（实测 0 冲突）。

    取值规则：该键下最新表 Σ销售预测(加权) 最大的负责人（与模板「负责人=最近一期Σ加权预测最大者」同口径）。
    最新表里连该 (分类, BU, 站点) 都没有的组合，保留原值（无更权威信息可依）。
    """
    paths = [p for p in LATEST_ATTR_SRC if os.path.exists(p)]
    if not paths:
        print('停产 SKU 负责人归属：未找到最新基准文件，跳过')
        return df
    need = [*ORPHAN_OWN_KEY, '最早SKU', '业务负责人']
    if not set(need).issubset(df.columns):
        return df

    frames = []
    for p in paths:
        d = pd.read_excel(p, sheet_name=0)
        d = d[d.iloc[:, 0].astype(str) != '合计']
        frames.append(d)
    attr = pd.concat(frames, ignore_index=True)
    for c in [*ORPHAN_OWN_KEY, '最早SKU', '业务负责人']:
        attr[c] = attr[c].astype(str).str.strip()
    attr = attr[(attr['三级分类'] != '') & (attr['BU'] != '') & (attr['业务负责人'] != '')]
    if not len(attr):
        return df
    wcol = '销售预测(加权)'
    attr['_w'] = (pd.to_numeric(attr[wcol], errors='coerce').fillna(0.0)
                  if wcol in attr.columns else 0.0)

    # 最新表里「还在」的 (最早SKU, 预测站点)——它们已由 apply_latest_attrs 归好，不动
    known = set(zip(attr['最早SKU'], attr['预测站点']))

    # 每个 (三级分类, BU, 站点) 取 Σ加权预测最大的负责人
    g = attr.groupby([*ORPHAN_OWN_KEY, '业务负责人'])['_w'].sum().reset_index(name='w')
    g = g.sort_values([*ORPHAN_OWN_KEY, 'w', '业务负责人'],
                      ascending=[True, True, True, False, True])
    top = g.drop_duplicates(ORPHAN_OWN_KEY)
    mp = dict(zip(zip(top['三级分类'], top['BU'], top['预测站点']), top['业务负责人']))

    is_orphan = pd.Series([k not in known for k in zip(df['最早SKU'], df['预测站点'])],
                          index=df.index)
    if not is_orphan.any():
        print('停产 SKU 负责人归属：无停产 SKU，跳过')
        return df
    newv = pd.Series([mp.get((str(a).strip(), str(b).strip(), str(c).strip()))
                      for a, b, c in zip(df['三级分类'], df['BU'], df['预测站点'])],
                     index=df.index)
    mask = is_orphan & newv.notna()
    old = df['业务负责人'].astype(str).str.strip()
    changed = int((mask & (old != newv.astype(str).str.strip())).sum())
    df.loc[mask, '业务负责人'] = newv[mask]
    n_miss = int((is_orphan & newv.isna()).sum())
    print(f'停产 SKU 负责人归属：停产 {int(is_orphan.sum())} 行 → 按'
          f'({"/".join(ORPHAN_OWN_KEY)}) 归属 {int(mask.sum())} 行（改写 {changed} 行）；'
          f'最新表也查不到、保留原值 {n_miss} 行')
    return df


def main():
    df = merge_sources(SRCS)
    # 用户 2026-12-22：删除 12-20 部分周（仅 1 天数据），最新周为 12-13。
    if EXCLUDE_WEEKS:
        _n0 = len(df)
        df = df[~df[TIME_COL].isin(EXCLUDE_WEEKS)].copy()
        print(f'排除周 {sorted(EXCLUDE_WEEKS)}：{_n0} 行 → {len(df)} 行')
    for c in ('最早SKU', '预测SKU'):
        if c in df.columns:
            df[c] = df[c].astype(str).str.strip()

    # ⚠️ pandas 3 起 astype(str) 不再把 NaN 变成 'nan'（NaN 会保留），
    # 源表尾部偶发的空行（无 SKU 无维度）会残留 NaN，后面 sorted(unique()) 会因 float/str 混排报错。
    # 这类行没有 SKU 身份，直接剔除（verify_data.py 用同一规则）。
    _n_nosku = int(df['最早SKU'].isna().sum() + df['预测SKU'].isna().sum())
    if _n_nosku:
        print(f'剔除无 SKU 的空行：最早SKU/预测SKU 空值 {_n_nosku} 处')
        df = df[df['最早SKU'].notna() & df['预测SKU'].notna()].copy()

    # —— 统一维度口径（最新源优先）：三级分类 / 产品组 / 业务负责人 ——
    df = apply_latest_attrs(df)
    # —— 业务组 ⊂ BU 的父子关系校正（防源表把某 BU 的行写成别的业务组）——
    df = apply_bu_group(df)
    # —— 停产品 SKU（最新表里已没有）：按最后出现周期的归属统一历史，保证一个 SKU 一个归属 ——
    df = unify_attr_history(df, TIME_COL)
    # —— 停产 SKU 的负责人：按 (三级分类, BU, 预测站点) 归属到最新负责人（用户 11-24）——
    df = reassign_orphan_owner(df)

    # —— 补全源表缺失的维度列：按 最早SKU 从上期明细回填；实在没有的归「（未标注）」 ——
    # 检查方式：(a) 列完全不存在；(b) 列存在但有 NaN（新源缺该列但旧源有，concat 后值为 NaN）
    _miss_cols = [c for c in ATTR_COLS if c not in df.columns]
    _nan_cols  = [c for c in ATTR_COLS if c in df.columns and df[c].isna().any()]
    if _miss_cols or _nan_cols:
        if not os.path.exists(ATTR_SRC):
            raise SystemExit(f'源表缺少 {_miss_cols or _nan_cols}，且找不到属性来源表：{ATTR_SRC}')
        attr = pd.read_excel(ATTR_SRC, sheet_name=0)
        attr = attr[attr['周首日'].astype(str) != '合计'].copy()
        attr['最早SKU'] = attr['最早SKU'].astype(str).str.strip()
        attr = attr.drop_duplicates('最早SKU')
        for c in (_miss_cols + _nan_cols):
            mp = dict(zip(attr['最早SKU'], attr[c]))
            # 只填 NaN 值，已有的值保留
            nan_mask = df[c].isna()
            df.loc[nan_mask, c] = df.loc[nan_mask, '最早SKU'].map(mp)
            got = int(nan_mask.sum() - df[c].isna().sum())
            df[c] = df[c].fillna('（未标注）').astype(str).str.strip()
            print(f'维度补全：{c} ← 按 最早SKU 回填 NaN 行 {got}/{nan_mask.sum()} 行')

    # 源表可能整列不含 listing（(19) 起），此时整列交给对应表回填
    if '国家Listing' not in df.columns:
        df['国家Listing'] = np.nan
        print('维度补全：源表无「国家Listing」列 → 全部按 (国家, 最早SKU) 查对应表回填')

    # 关键维度缺失的行直接丢弃（仅总计行会出现）
    dims_order = ['业务组', 'BU', '产品组', '三级分类', '业务负责人']
    # 高基数明细维度：允许空值，空值归入「（未标注）」而不是丢弃，保证各维度合计守恒
    dims_extra = ['国家Listing', 'SKU']
    df = df.dropna(subset=['周首日', '预测站点'] + dims_order)
    df['国家Listing'] = df['国家Listing'].astype(str).str.strip()
    _lst = df['国家Listing']
    _bad = _lst.isna() | _lst.isin(_NAN_WORDS)

    # —— 回填空缺 listing：按 (国家, 最早SKU) 双键查对应表；只补空值，源表已有的值一律不动 ——
    n_blank = int(_bad.sum())
    n_fill = 0
    if os.path.exists(LISTING_MAP):
        lm = pd.read_excel(LISTING_MAP, sheet_name=0)
        lm.columns = ['国家', '最早SKU', '最新国家Listing']
        for c in lm.columns:
            lm[c] = lm[c].astype(str).str.strip()
        lm = lm.drop_duplicates(['国家', '最早SKU'])          # 双键唯一，避免一对多放大行数
        lmap = {r['国家'] + '\x1f' + r['最早SKU']: r['最新国家Listing'] for _, r in lm.iterrows()}
        _key = df['预测站点'].map(SITE2NAT).astype(str).str.strip() + '\x1f' + df['最早SKU'].astype(str).str.strip()
        _fill = _key.map(lmap)
        df['国家Listing'] = _lst.mask(_bad, _fill)
        n_fill = int((_bad & _fill.notna()).sum())
        _lst = df['国家Listing']
        _bad = _lst.isna() | _lst.isin(_NAN_WORDS)
        print(f'listing 回填：空值 {n_blank} 行，对应表补齐 {n_fill} 行，仍缺 {int(_bad.sum())} 行')
    else:
        print('listing 回填：未找到对应表，跳过（', LISTING_MAP, '）')

    df['国家Listing'] = _lst.mask(_bad, '（未标注）')
    # SKU 维度 = 「最早SKU|预测SKU」组合串（预测SKU 唯一确定其最早SKU；仅 47 个最早SKU 对应 2 个预测SKU）
    df['SKU'] = (df['最早SKU'].astype(str).str.strip() + '|' + df['预测SKU'].astype(str).str.strip())

    # 周首日已在 read_source 里规范成 'YYYY-MM-DD'
    weeks = sorted(df['周首日'].unique())
    # 站点顺序：墨西哥站在前、巴西站在后（与看板展示顺序一致）
    sites = sorted(df['预测站点'].unique(), key=lambda s: (0 if '.mx' in str(s) else 1, str(s)))

    dims = {}
    for c in dims_order + dims_extra:
        vals = [v for v in sorted(df[c].unique())]
        dims[c] = vals

    # 数值列：空值按 0 处理
    num_cols = METRICS + ['订单销量']
    for c in num_cols:
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0.0)

    # 加权版 70%-130% 的预测量：以 SKU（一行=一个预测SKU）为单位，
    # 该 SKU 加权达成率 = 订单销量 / 销售预测(加权)，落在 [70%,130%] 的 SKU 计入其销售预测(加权)
    f1 = df['销售预测(加权)']
    sku_rate = np.where(f1 > 0, df['订单销量'] / f1, np.nan)
    df['f1q'] = np.where((sku_rate >= 0.7) & (sku_rate <= 1.3), f1, 0.0)
    print('加权70-130% SKU 行数:', int(((sku_rate >= 0.7) & (sku_rate <= 1.3)).sum()), '/', len(df))

    # 最新版 70%-130% 的预测量：该 SKU M版达成率 = 订单销量 / 销售预测(最新版)，落在 [70%,130%] 的 SKU 计入其预测(最新版)
    f4 = df['销售预测(最新版)']
    m_rate = np.where(f4 > 0, df['订单销量'] / f4, np.nan)
    df['f4q'] = np.where((m_rate >= 0.7) & (m_rate <= 1.3), f4, 0.0)
    print('最新版70-130% SKU 行数:', int(((m_rate >= 0.7) & (m_rate <= 1.3)).sum()), '/', len(df))

    key = ['周首日', '预测站点'] + dims_order + dims_extra

    w_idx = {v: i for i, v in enumerate(weeks)}
    s_idx = {v: i for i, v in enumerate(sites)}
    d_idx = {c: {v: i for i, v in enumerate(dims[c])} for c in dims_order + dims_extra}

    # 为精确去重，给每个 预测SKU 分配全局编号
    skus = sorted(df['预测SKU'].astype(str).unique())
    sku_idx = {s: i for i, s in enumerate(skus)}

    recs = []
    for (w, s, g_, b_, p_, c_, o_, l_, k_), sub in df.groupby(key, dropna=False):
        ids = sorted({sku_idx[str(v)] for v in sub['预测SKU']})
        recs.append([
            w_idx[w], s_idx[s],
            d_idx['业务组'][g_], d_idx['BU'][b_], d_idx['产品组'][p_],
            d_idx['三级分类'][c_], d_idx['业务负责人'][o_],
            r2(sub['订单销量'].sum()),
            r2(sub['销售预测(加权)'].sum()),
            r2(sub['断货清洗-销售预测'].sum()),
            r2(sub['销售预测(M-1)'].sum()),
            r2(sub['销售预测(最新版)'].sum()),
            r2(sub['断货清洗-销售预测(最新版)'].sum()),
            ids,
            int(sub['最早SKU'].nunique()),
            int(len(sub)),
            r2(sub['f1q'].sum()),
            r2(sub['f4q'].sum()),
            d_idx['国家Listing'][l_],
            d_idx['SKU'][k_],
        ])

    # 周期标签（周：首日 ~ 第 7 天）
    week_meta = []
    for w in weeks:
        d = pd.Timestamp(w)
        end = d + pd.Timedelta(days=6)
        week_meta.append({
            'date': w,
            'end': end.strftime('%Y-%m-%d'),
            'label': f"{d.month}.{d.day}~{end.month}.{end.day}",
            'iso': f"W{int(d.isocalendar().week)}",
            'short': f"{d.month}/{d.day}",
        })

    payload = {
        'source': ' + '.join(os.path.basename(p) for p in SRCS),
        'filter': f'日期 {weeks[0]} ~ {weeks[-1]}（{len(weeks)} 周）｜ 站点 ' + ' / '.join(sites),
        'builtAt': pd.Timestamp.now().strftime('%Y-%m-%d %H:%M'),
        'unit': '周',            # 周期单位：模板所有「周/月」文案与趋势窗口都跟它走
        'unitName': '周报',
        'trendWin': 4,           # 趋势图默认展示最近几个周期
        'periods': week_meta,
        'sites': [{'code': s, 'name': SITE_NAME.get(s, s)} for s in sites],
        'dims': dims,
        'skuN': len(skus),
        'recs': recs,
    }

    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))

    print('weeks:', weeks)
    print('sites:', sites)
    print('recs:', len(recs))
    for c in dims_order + dims_extra:
        print(' ', c, len(dims[c]))
    print('total 订单销量:', round(sum(r[7] for r in recs), 1))
    print('json bytes:', len(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')))


if __name__ == '__main__':
    main()
