# -*- coding: utf-8 -*-
"""一键全量真实数据验证：克隆整盘 WebView2 profile -> HTTPS 真实 origin 加载 -> 跑探针。
   页面读到的是用户 100% 真实数据（30 个键 / 10 角色 / 5 页 / 台账轮次 / 金价），
   不解析 leveldb、不造数。绝不修改真实目录（只 cp 只读克隆）。
   克隆源：优先 qa_profile/EBWebView（工程内常驻副本，工具箱开着也不受影响），
   没有这份副本才回退到 F 盘真实目录。

用法: python build\\qa_realprofile_run.py [探针js，默认 qa_realprofile_probe.js]
"""
import os, shutil, subprocess, sys

# 仓库根 = 本脚本的上一级目录（别写死盘符，迁移过两次了）
WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
# 克隆源优先级：qa_profile 常驻副本（工具箱开着也能用，不受文件占用影响）> F 盘真实目录
LOCAL = os.path.join(WS, "qa_profile", "EBWebView")
REAL = r"F:\Desktop\梦幻西游工具\MzToolbox\data\EBWebView"
SRC = LOCAL if os.path.isdir(LOCAL) else REAL
CLONE = os.path.join(WS, "shots", "realclone", "EBWebView")
probe = sys.argv[1] if len(sys.argv) > 1 else "qa_realprofile_probe.js"
result = os.path.join(WS, "shots", "qa_realprofile_result.json")


def run(args):
    r = subprocess.run(args, cwd=WS, capture_output=True, text=True)
    if r.returncode != 0:
        print("STEP FAILED:", " ".join(args)); print(r.stdout[-1500:]); print(r.stderr[-1500:])
        raise SystemExit(1)
    return r.stdout


print("[1/3] 只读克隆 profile：%s" % ("qa_profile 常驻副本" if SRC == LOCAL else "F 盘真实目录"))
if os.path.isdir(CLONE):
    shutil.rmtree(CLONE, ignore_errors=True)
os.makedirs(os.path.dirname(CLONE), exist_ok=True)
shutil.copytree(SRC, CLONE)
for lock in (os.path.join(CLONE, "LOCK"), os.path.join(CLONE, "Default", "LOCK")):
    try: os.remove(lock)
    except OSError: pass
size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(CLONE) for f in fs)
print("  克隆完成 %.1f MB" % (size / 1048576.0))

print("[2/3] HTTPS 真实 origin 加载页面并跑探针 ...")
run([PY, "build/qa_realprofile_eval.py", probe, result])

print("[3/3] 结果 ...")
import json
d = json.load(open(result, encoding="utf-8"))
print("PASS %d  FAIL %d" % (len(d.get("pass", [])), len(d.get("fail", []))))
for x in d.get("fail", []): print("  FAIL:", x)
k = d.get("key", {})
print("origin=%s  键数=%s  角色=%s  页=%s" %
      (k.get("origin"), k.get("count"), k.get("assets"),
       len(k.get("syDetail", []))))
