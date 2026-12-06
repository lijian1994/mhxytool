# -*- coding: utf-8 -*-
"""体活收益测算 v2（三药 3.3W + 体力额外 50~100W + 师门 100W/50min）
口径：
  rec = floor(cap*1%) + floor(lv*2%) + 2        # 每 5 分钟恢复量
  perH = rec*12                                   # 每小时恢复
  每天实际可拿 = min(perH*24, cap*N)              # N = 每天清空次数（上限硬约束）
  活力净 = 炼药次数 * (rate*p3 + (1-rate)*pjc - brewCost)
  体力   = 卖店(0.3万/40点) + 额外(50~100万，5号合计)
  点卡   = 0.6 元/号·小时
"""
from math import floor

GOLD, FEE = 0.1422, 0.05          # 金价（万两/元）、藏宝阁手续费
NET = GOLD * (1 - FEE)            # 到手 元/万两
P3, PJC = 3.3, 0.15               # 三药 / 金创 万两
RATE = 0.505                      # 实测成功率
BREW_COST = 0.45                  # 炼药一次成本 万两
PT_YUAN = 0.6                     # 点卡 元/号·小时
SHOP_PAY = 0.3                    # 卖店 万两/40点
CHARS, ONLINE_H = 5, 24
EXTRA_PHYS = (50, 100)            # 体力比卖店多赚（5号合计，万两/天）
SHIMEN = 100                      # 师门（5号合计，万两/天），50 分钟

def rec(lv, cap):
    return floor(cap * 0.01) + floor(lv * 0.02) + 2

def day(lv, cap, N, extra):
    r = rec(lv, cap); perh = r * 12
    got = min(perh * 24, cap * N)          # 每号每天实际拿到
    nb = got / 40                          # 炼药次数
    vit = nb * (RATE * P3 + (1 - RATE) * PJC - BREW_COST)
    shop = got / 40 * SHOP_PAY
    gross = (vit + shop) * CHARS + extra + SHIMEN   # 万两/天
    pt_wan = CHARS * ONLINE_H * PT_YUAN / NET
    net_wan = gross - pt_wan
    return dict(rec=r, perh=perh, got=got, nb=nb, vit=vit, shop=shop,
                vit5=vit * CHARS, shop5=shop * CHARS, gross=gross,
                pt_wan=pt_wan, net_wan=net_wan, net_yuan=net_wan * NET)

def breakeven_gold(lv, cap, N, extra_mid):
    """日净=0 时的金价：gross(g) * net - 点卡元 = 0，gross 里只有万两部分不随金价变"""
    r = rec(lv, cap); perh = r * 12
    got = min(perh * 24, cap * N); nb = got / 40
    vit = nb * (RATE * P3 + (1 - RATE) * PJC - BREW_COST)
    shop = got / 40 * SHOP_PAY
    fixed_wan = (vit + shop) * CHARS + extra_mid + SHIMEN
    pt_yuan = CHARS * ONLINE_H * PT_YUAN
    net = pt_yuan / fixed_wan
    return net / (1 - FEE)

print("金价 %.4f  到手 %.5f 元/万两" % (GOLD, NET))
print("三药 %.2f  金创 %.2f  成功率 %.1f%%  炼药成本 %.2f/次" % (P3, PJC, RATE*100, BREW_COST))
print()
for lv, cap in ((100, 700), (129, 900)):
    r = rec(lv, cap)
    print("=== %d级 / 上限%d ===  每5min +%d，每小时 +%d" % (lv, cap, r, r*12))
    print(" N   每天拿到  炼药次数  活力净(5号)  体力卖店(5号)  点卡(万两)   日净(万两)   日净(元)")
    for N in (1, 2, 3, 4, 5):
        d = day(lv, cap, N, sum(EXTRA_PHYS)/2)
        print(" %d   %7.0f   %8.2f   %10.1f   %12.1f   %10.0f   %+10.1f   %+8.1f"
              % (N, d['got'], d['nb'], d['vit5'], d['shop5'], d['pt_wan'], d['net_wan'], d['net_yuan']))
    print()

print("=== 体力额外取 50 / 100 的日净区间（元/天，5号24h）===")
print(" N     100级/700            129级/900")
for N in (1, 2, 3, 4, 5):
    a = [day(100, 700, N, e)['net_yuan'] for e in EXTRA_PHYS]
    b = [day(129, 900, N, e)['net_yuan'] for e in EXTRA_PHYS]
    print(" %d    %+7.1f ~ %+7.1f      %+7.1f ~ %+7.1f" % (N, a[0], a[1], b[0], b[1]))

print()
print("=== 保本金价 / 亏20元金价（体力额外取中值75）===")
for N in (2, 3, 4):
    for lv, cap in ((100, 700), (129, 900)):
        be = breakeven_gold(lv, cap, N, 75)
        d = day(lv, cap, N, 75)
        gross_wan = d['gross']
        g20 = (CHARS*ONLINE_H*PT_YUAN - 20) / gross_wan / (1-FEE)
        print(" N=%d  %d级: 保本金价 %.4f   亏20元金价 %.4f" % (N, lv, be, g20))

print()
print("=== 升级 129 的增益（元/天，5号24h，额外取中值75）===")
for N in (1, 2, 3, 4, 5):
    a = day(100, 700, N, 75)['net_yuan']; b = day(129, 900, N, 75)['net_yuan']
    print(" N=%d  100级 %+6.1f → 129级 %+6.1f   差 %+5.1f 元/天  (%+.0f 元/月)" % (N, a, b, b-a, (b-a)*30))

print()
print("=== 每清空一次体活的边际值（万两/号）===")
for lv, cap in ((100, 700), (129, 900)):
    r = rec(lv, cap)
    per = cap / 40 * (RATE*P3 + (1-RATE)*PJC - BREW_COST) + cap/40*SHOP_PAY
    print(" %d级: 清空一次 %d 点 → %.1f 万两/号（约 %.2f 元）" % (lv, cap, per, per*NET))

print()
print("=== 只算体活本身（不含体力额外、不含师门）===")
for lv, cap in ((100, 700), (129, 900)):
    r = rec(lv, cap); h = r * 12
    per_h_wan = h/40*(RATE*P3+(1-RATE)*PJC-BREW_COST) + h/40*SHOP_PAY
    print(" %d级: 每号每小时净 %.3f 万两 = %.3f 元（点卡 0.60 元 → 边际 %+.3f 元/号时）"
          % (lv, per_h_wan, per_h_wan*NET, per_h_wan*NET - PT_YUAN))
    be_only = (CHARS*ONLINE_H*PT_YUAN) / (per_h_wan*CHARS*ONLINE_H) / (1-FEE)
    print("      满产纯体活保本金价 %.4f" % be_only)

print()
print("=== 在线时长优化：N 固定时，挂多久最划算（100级/700，额外75，师门100）===")
for N in (2, 3):
    for H in (8, 12, 16, 20, 24):
        r = rec(100, 700); perh = r*12
        got = min(perh*H, 700*N)
        nb = got/40
        vit = nb*(RATE*P3+(1-RATE)*PJC-BREW_COST); shop = got/40*SHOP_PAY
        gross = (vit+shop)*5 + 75 + 100
        net_yuan = gross*NET - 5*H*PT_YUAN
        print("  N=%d 在线%2dh: 拿到%5.0f点  日净 %+7.1f 元" % (N, H, got, net_yuan))

