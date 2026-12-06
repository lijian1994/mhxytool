# -*- coding: utf-8 -*-
"""帮派技能「中药医理」(炼药) 起始等级→100 的帮贡调度测算。保留复用，改顶部常量即可重跑。
可用环境变量覆盖起点：BG_START=30 python _bg_calc.py（默认 0→100）。

数据全部来自工具箱自带官方接口表 data/official.json → life['206']，
口径与页面「辅助技能 / 帮派技能消耗」calcLife() 一致：
  消耗帮贡     = bg[到]-bg[从]（bg 是累计消耗，每级增量 = 等级）
  需要的总帮贡 = 消耗 + 5*目标等级 - 目标等级（最后一级的帮贡门槛，不扣但必须持有）
"""
import json, io, os, bisect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIFE = json.load(io.open(os.path.join(ROOT, 'data', 'official.json'), encoding='utf-8'))['life']['206']
BG = LIFE['bg']
START = int(os.environ.get('BG_START', '0'))   # 起始技能等级（已有等级），0 = 从零开始
TARGET = 100
# 本段口径：消耗 = bg[n]-bg[START]；门槛 5*n 是绝对门槛，与起点无关
# THRESH[n] = 累计获得帮贡达到多少，才够边刷边点到 n 级
THRESH = [(BG[n] - BG[START]) + 5 * n - n for n in range(TARGET + 1)]

CHARS = 5
NEED = THRESH[TARGET]          # 每号本段累计需获得帮贡（页面「需要的总帮贡」口径）
BANDIT = 100                   # 强盗：每号每天固定入账
BANDIT_COST = 2                # 元 / 号 / 天
TASK = 200                     # 可自由分配任务：每天总量
TASK_COST = 4                  # 元 / 天
STOP_WHEN_DONE = True          # 学满的号停刷强盗，省 2 元/天
MAXDAY = 500


def level_of(c):
    """本段累计获得帮贡 -> 边刷边点能点到的最高技能等级（查官方 bg 表）"""
    n = min(TARGET, max(START, bisect.bisect_right(THRESH, c + 1e-9) - 1))
    return n


def simulate(name, alloc, do_bandit=True, do_task=True):
    cum = [0] * CHARS
    done = [0] * CHARS
    cost = 0.0
    bought = 0.0                 # 实际买下的帮贡总量（含买多没用上的）
    series = []
    for d in range(1, MAXDAY + 1):
        if all(done):
            break
        if do_bandit:
            for i in range(CHARS):
                if STOP_WHEN_DONE and done[i]:   # 满级即停刷，不再花 2 元
                    continue
                cum[i] += BANDIT
                bought += BANDIT
                cost += BANDIT_COST
        if do_task:
            shares = alloc(d, cum, done)
            if sum(shares) > TASK + 1e-6:
                raise ValueError(name + ' over alloc')
            bought += TASK                        # 整包买下，没分出去的算买多
            cost += TASK_COST
            for i, v in enumerate(shares):
                if not done[i]:
                    cum[i] += v
        series.append(sum(level_of(c) for c in cum))
        for i in range(CHARS):
            if not done[i] and cum[i] >= NEED:
                done[i] = d
    ok = all(done)
    return dict(name=name, days=(max(done) if ok else None),
                first=(min(x for x in done if x) if ok else None),
                avg=(sum(done) / CHARS if ok else None),
                done=list(done), cost=cost, bought=bought,
                overflow=bought - NEED * CHARS, series=series)


def even(_d, _c, done):
    alive = sum(1 for x in done if not x) or 1
    return [0 if done[i] else TASK / alive for i in range(CHARS)]


def gap(_d, cum, done):
    """按剩余缺口比例分配：谁落后谁多拿"""
    out = [0] * CHARS
    alive = [i for i in range(CHARS) if not done[i]]
    need = [max(0, NEED - cum[i]) for i in alive]
    tot = sum(need)
    if not alive or tot <= 0:
        return out
    for i, n in zip(alive, need):
        out[i] = TASK * n / tot
    return out


def focus1_then_even(_d, _c, done):
    if not done[0]:
        return [TASK, 0, 0, 0, 0]
    return even(_d, _c, done)


def focus1_always(_d, _c, done):
    return [TASK, 0, 0, 0, 0]


def relay(_d, _c, done):
    out = [0] * CHARS
    for i in range(CHARS):
        if not done[i]:
            out[i] = TASK
            break
    return out


def focus_k(k):
    """前 k 天全给 1 号，之后按缺口均分"""
    def f(d, cum, done):
        if d <= k and not done[0]:
            return [TASK, 0, 0, 0, 0]
        return gap(d, cum, done)
    return f


print('=' * 78)
print('数据源：工具箱 data/official.json → life["206"] %s（官方接口）' % LIFE['name'])
print('  %d→%d 消耗帮贡      = bg[%d]-bg[%d] = %d 点' %
      (START, TARGET, TARGET, START, BG[TARGET] - BG[START]))
print('  页面「需要的总帮贡」 = 消耗 + 5*100 - 100 = %d 点（含 400 点门槛沉淀）' % NEED)
print('  同一张表本段另需：累计经验 %d，累计金钱 %d' %
      (LIFE['exp'][TARGET] - LIFE['exp'][START], LIFE['cash'][TARGET] - LIFE['cash'][START]))
print('  每号每日：强盗 100 点 / 2 元（固定按号） + 可分配任务 200 点 / 4 元（整包）')
print('  每帮贡成本：强盗 %.3f 元，任务 %.3f 元 —— 完全相同' %
      (BANDIT_COST / BANDIT, TASK_COST / TASK))
print('  总需求 %d 点 / 每日 700 点 => 理论下限 %.2f 天' %
      (NEED * CHARS, NEED * CHARS / (BANDIT * CHARS + TASK)))
print('=' * 78)

runs = [
    simulate('A 平均分配（每号40/天）', even),
    simulate('B 按缺口补齐', gap),
    simulate('C 先集中1号，满后转其余4号', focus1_then_even),
    simulate('D 永远只给1号', focus1_always),
    simulate('E 流水集中（满了换下一个）', relay),
    simulate('F 只做强盗（不做任务）', even, do_task=False),
    simulate('G 只做任务（不做强盗）', even, do_bandit=False),
]
base = runs[0]
H = base['days']                       # 固定比较窗口 = 最短全满天数
win = lambda r: sum(r['series'][:H])

IDEAL = NEED * CHARS * (BANDIT_COST / BANDIT)   # 固定成本：需要的总帮贡 × 单价
print()
print('固定成本 = %d 点 × %.3f 元 = %.1f 元（与策略、天数、分配方式全无关）' %
      (NEED * CHARS, BANDIT_COST / BANDIT, IDEAL))
print('  满级即停刷；差异只来自「按整天整包买、最后买多了」，不是策略成本')
print()
print('%-30s %5s %5s %8s %10s %10s %12s' %
      ('策略', '首满', '全满', '均达标', '整天账单', '买多帮贡', '前%d天等级·天' % H))
print('-' * 90)
for r in runs:
    print('%-30s %5s %5s %7.1f天 %9.0f元 %9.0f点 %12d' %
          (r['name'], r['first'], r['days'], r['avg'], r['cost'], r['overflow'], win(r)))
print('-' * 90)
print('校验「账单 − %.1f = 买多帮贡 × %.3f」：%s' %
      (IDEAL, BANDIT_COST / BANDIT,
       all(abs((r['cost'] - IDEAL) - r['overflow'] * (BANDIT_COST / BANDIT)) < 1e-6
           for r in runs)))
print('各策略 5 号达标日：')
for r in runs:
    print('  %-30s %s' % (r['name'], ' / '.join(str(x) for x in r['done'])))

print()
print('=== 前 k 天全给 1 号，之后按缺口均分（首满 vs 全满 的权衡）===')
print('%5s %6s %6s %9s %11s %14s' %
      ('k', '1号满', '全满', '均达标', '买多帮贡', '前%d天等级·天' % H))
print('-' * 64)
scan = []
for k in range(0, 26):
    r = simulate('k=%d' % k, focus_k(k))
    scan.append((k, r))
for k, r in scan:
    if k in (0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 19, 20, 22, 25):
        print('%5d %6s %6s %8.1f天 %10.0f点 %14d' %
              (k, r['first'], r['days'], r['avg'], r['overflow'], win(r)))

best_avg = min(scan, key=lambda x: x[1]['avg'])
best_win = max(scan, key=lambda x: win(x[1]))
print('  平均达标最快：k=%d（%.1f 天）' % (best_avg[0], best_avg[1]['avg']))
print('  前 %d 天产能最高：k=%d（%d 等级·天）' % (H, best_win[0], win(best_win[1])))

print()
print('=== 集中策略 C 为什么不划算（与钱无关）===')
c = runs[2]
dwin = win(c) - win(base)
print('  1号提前 %d 天到 100，其余 4 号各晚 %d 天；全满多 %d 天' %
      (base['days'] - c['first'], c['days'] - base['days'], c['days'] - base['days']))
print('  成本同为 %.1f 元；整天账单的差别只是「按整天整包买、最后买多了多少」' % IDEAL)
print('  1号停刷后每日总产出 700 → 600 点，剩余 4 号还差 %d 点，因此多拖 %d 天' %
      (4 * NEED - 4 * c['first'] * BANDIT, c['days'] - base['days']))
print('  固定看前 %d 天：累计技能等级·天 %+d（集中反而更低）' % (H, dwin))
print('  => 天数、早期产能两项都输，只剩「单号最早满」这一个收益')

per_day = BANDIT + TASK / CHARS
print()
print('=== A 策略「边刷边点」的等级进度（每号每天 %.0f 点）===' % per_day)
for d in (1, 3, 7, 14, 21, 28, 35, 39):
    c2 = per_day * d
    print('  第 %2d 天  累计 %5.0f 点  炼药等级 %3d 级' % (d, c2, level_of(c2)))
print('  攒够再点需一次持有 >= %d，之前技能一直停在 %d 级；边刷边点第 3 天已到 %d 级，' %
      (NEED, START, level_of(per_day * 3)))
print('  两者总天数/总花费完全相同 —— 边刷边点是白赚的。')
