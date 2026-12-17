# -*- coding: utf-8 -*-
"""无人值守交互自检：起本地 http 服务 + 无头 Edge，点真实控件并断言结果。

用法: python build\\selfcheck.py [html路径]
退出码 0 = 全过；1 = 有失败。
不弹窗、不留进程：独立 profile 在 shots\\preprof_selfcheck，跑完 kill 整棵树。
"""
import base64
import functools
import http.server
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from edge_guard import kill_stale, kill_tree

try:
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
except Exception:
    pass

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 迁移后以仓库根为准，不再读旧目录
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DIST = os.path.join(WS, "shots", "dist")
HTML = sys.argv[1] if len(sys.argv) > 1 else os.path.join(DIST, "梦幻西游实用工具箱-复刻版.html")
PROF = os.path.join(WS, "shots", "preprof_selfcheck")
PORT_WEB = 8799
PORT_CDP = 9295


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass


def start_web():
    handler = functools.partial(QuietHandler, directory=DIST)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT_WEB), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


class Cdp:
    def __init__(self):
        self.mid = 0
        self.s = socket.create_connection(("127.0.0.1", PORT_CDP), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(
            (f"GET /devtools/browser HTTP/1.1\r\nHost: 127.0.0.1:{PORT_CDP}\r\n"
             f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
             f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        b = b""
        while b"\r\n\r\n" not in b:
            b += self.s.recv(4096)

    def _rd(self, n):
        d = b""
        while len(d) < n:
            c = self.s.recv(n - len(d))
            if not c:
                raise EOFError
            d += c
        return d

    def send(self, method, params=None):
        self.mid += 1
        pay = json.dumps({"id": self.mid, "method": method, "params": params or {}}).encode()
        mask = os.urandom(4)
        h = bytes([0x81])
        ln = len(pay)
        if ln < 126:
            h += bytes([0x80 | ln])
        elif ln < 65536:
            h += bytes([0x80 | 126]) + struct.pack(">H", ln)
        else:
            h += bytes([0x80 | 127]) + struct.pack(">Q", ln)
        self.s.sendall(h + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(pay)))
        return self.mid

    def recv(self):
        pay = b""
        while True:
            h = self._rd(2)
            fin = h[0] & 0x80
            op = h[0] & 0x0f
            ln = h[1] & 0x7f
            if ln == 126:
                ln = struct.unpack(">H", self._rd(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._rd(8))[0]
            pay += self._rd(ln)
            if op == 9:
                continue
            if fin:
                break
        return json.loads(pay.decode())

    def wait(self, rid, timeout=25):
        end = time.time() + timeout
        while time.time() < end:
            m = self.recv()
            if m.get("id") == rid:
                return m
        return None


def page_ws_url():
    tg = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT_CDP}/json/list"))
    for t in tg:
        if t.get("type") == "page":
            return t["webSocketDebuggerUrl"]
    return None


class Tab:
    """连到页面 target 的 CDP 会话"""

    def __init__(self, ws_url):
        host, port = ws_url.split("//")[1].split("/")[0].split(":")
        path = "/" + ws_url.split("//")[1].split("/", 1)[1]
        self.s = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(
            (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
             f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
             f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        b = b""
        while b"\r\n\r\n" not in b:
            b += self.s.recv(4096)
        self.mid = 0

    send = Cdp.send
    _rd = Cdp._rd
    recv = Cdp.recv
    wait = Cdp.wait

    def ev(self, expr):
        rid = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        m = self.wait(rid)
        if not m:
            return {"__timeout": True}
        r = m.get("result", {})
        if r.get("exceptionDetails"):
            return {"__exception": r["exceptionDetails"].get("text")}
        return r.get("result", {}).get("value")


def js(path):
    return open(os.path.join(WS, "shots", path), encoding="utf-8").read()


def main():
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))
        print(("PASS  " if ok else "FAIL  ") + name + (("  :: " + str(detail)) if detail else ""))

    shutil.rmtree(PROF, ignore_errors=True)
    kill_stale(verbose=False)
    srv = start_web()
    proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                             "--noerrdialogs", "--disable-crash-reporter", "--disable-breakpad",
                             f"--remote-debugging-port={PORT_CDP}", f"--user-data-dir={PROF}",
                             "--window-size=1300,900", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(3.0)
        ws_url = page_ws_url()
        if not ws_url:
            raise SystemExit("拿不到页面 target")
        t = Tab(ws_url)
        t.send("Page.enable")
        t.send("Runtime.enable")
        t.send("Emulation.setDeviceMetricsOverride",
               {"width": 1300, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        url = f"http://127.0.0.1:{PORT_WEB}/" + urllib.parse.quote(os.path.basename(HTML))
        t.send("Page.navigate", {"url": url})
        time.sleep(3.5)

        # 0) 页面基础
        info = t.ev("""(function(){
          var on = document.querySelector('section.on');
          return { tabs: document.querySelectorAll('#tabs button').length,
                   secs: document.querySelectorAll('section').length,
                   first: on && on.id,
                   ver: (document.querySelector('.ver')||{}).textContent };
        })()""")
        check("页面加载：11 个页签 / 11 个 section", info and info.get("tabs") == 11 and info.get("secs") == 11, info)

        # 1) 体活 + 炼药：4+0、20 次、10 个三药
        #    旧版断言的「今日收支」统计块早已移除；改验本次成本/产值，两者都是当前页面真实字段。
        r = t.ev(r"""(function(){
          function set(id,v){var e=document.getElementById(id); if(!e) return;
            e.value=v; e.dispatchEvent(new Event('input',{bubbles:true})); e.dispatchEvent(new Event('change',{bubbles:true}));}
          var tabBtn = document.querySelector('#tabs button[data-t="shouyi"]');
          if(tabBtn) tabBtn.click();
          set('sy_lv',120); set('sy_cap',900); set('sy_p3',2.5); set('sy_pjc',0.2);
          var tab = document.querySelector('#al_method .al-tab[data-m="4+0"]');
          if(tab) tab.click();                 /* al_method 是 tab 容器，不是 select */
          set('al_n',20); set('al_n3',10); document.getElementById('al_add').click();
          function t(id){var e=document.getElementById(id); return e? e.textContent.replace(/\s+/g,' ').trim(): null;}
          return { cost: t('sy_cost_view'), al: t('al_now') };
        })()""")
        check("炼药 4+0：配方成本 0.60 万，20 次材料 12.00 万、产值 27.00 万",
              r and r.get("cost") == "0.60"
              and "材料成本 12.00 万" in (r.get("al") or "")
              and "产值 27.00 万" in (r.get("al") or ""), r)

        # 1b) 配方切换：成本视图与隐藏字段同步
        #     历史台账行价格是结算时冻结的，不再随页面单价回算；旧用例的「改单价重算表格」已不适用。
        r = t.ev(r"""(function(){
          function txt(){ var e=document.getElementById('sy_cost_view'); return e ? e.textContent.trim() : null; }
          function hid(){ var e=document.getElementById('sy_cost'); return e ? e.value : null; }
          function pick(m){ var b=document.querySelector('#al_method .al-tab[data-m="'+m+'"]'); if(b) b.click(); }
          pick('4+0'); var a = { v:txt(), h:hid() };
          pick('3+1'); var b = { v:txt(), h:hid() };
          pick('2+2'); var c = { v:txt(), h:hid() };
          return { a:a, b:b, c:c };
        })()""")
        check("配方切换：4+0=0.60 / 3+1=0.45 / 2+2=0.30，视图与隐藏字段同步",
              r and r["a"]["v"] == "0.60" and r["b"]["v"] == "0.45" and r["c"]["v"] == "0.30"
              and r["a"]["h"] == "0.60" and r["c"]["h"] == "0.30", r)

        # 1c) 本周合计跨月：起点在上个月时，上月最后几天也要算进来
        r = t.ev(r"""(function(){
          var months = {
            '2026-10': { days: { '2026-10-30': {n:10,n3:5,njc:5,cost:3,income:0},
                                '2026-10-31': {n:2,n3:1,njc:1,cost:0.6,income:0} } },
            '2026-11': { days: { '2026-11-01': {n:4,n3:2,njc:2,cost:1.2,income:0},
                                '2026-11-02': {n:3,n3:1,njc:2,cost:0.9,income:0} } }
          };
          var w = window.__alWeekSumOf(months, '2026-10-26', '2026-11-02');
          return { n: w.n, n3: w.n3, njc: w.njc,
                   cost: Math.round(w.cost * 100) / 100, days: w.days };
        })()""")
        check("② 本周合计跨月：上月 10/30~31 也并进来",
              r and r.get("n") == 19 and r.get("n3") == 9 and r.get("njc") == 10
              and r.get("cost") == 5.7 and r.get("days") == 4, r)

        # 2) 收支记账：卖币现在只登记上架，标记成交才计收入。
        #    旧用例用的 lg_zone / lg_char / lg_price / lg_in 等元素早不存在，按当前页面重写。
        t.ev(r"""(function(){
          MZ3.write('assets', {servers:[{id:'sv1',name:'上海1区'}],
            chars:[{id:'c1',name:'自检',serverId:'sv1',accountId:'acc1'}],
            accounts:[{id:'acc1',name:'测试账号'}]});
          return 1;
        })()""")
        t.send("Page.reload", {})
        time.sleep(3.0)
        r = t.ev(r"""(function(){
          function set(id,v){var e=document.getElementById(id); if(!e) return;
            e.value=v; e.dispatchEvent(new Event('input',{bubbles:true})); e.dispatchEvent(new Event('change',{bubbles:true}));}
          function t(id){var e=document.getElementById(id); return e? e.textContent.replace(/\s+/g,' ').trim(): null;}
          var tb=document.querySelector('#tabs button[data-t="ledger"]'); if(tb) tb.click();
          set('lg_type','coin'); document.getElementById('lg_type').dispatchEvent(new Event('change',{bubbles:true}));
          set('lg_wan',1000); set('lg_list_amount',78); set('lg_char_pick','c1');
          var net = t('lg_calc_net');
          document.getElementById('lg_add').click();
          return { net:net, cnt:t('lg_bill_sale_cnt'), row:t('lg_bill_sale'), gross:t('lg_b_gross') };
        })()""")
        check("记账：卖币 1000 万两上架 78 元 → 预览到手 74.10，账单出现 1 笔上架",
              r and r.get("net") == "74.10" and r.get("cnt") == "1 笔"
              and "1000 万两" in (r.get("row") or "") and "¥ 78.00" in (r.get("row") or ""), r)

        # 3) 任务板：新增 + 生成 prompt（面板可编辑、复制有提示）
        r = t.ev(r"""(function(){
          var t=function(id){var e=document.getElementById(id); return e? e.textContent: null;};
          document.getElementById('tk_title').value='自检任务';
          document.getElementById('tk_detail').value='来自 selfcheck.py';
          document.getElementById('tk_add').click();
          document.getElementById('tk_gen').click();
          var pe = document.getElementById('tk_prompt');
          var p = pe.value || '';
          var hasTitle = p.indexOf('自检任务')>=0;
          var hasRule = p.indexOf('先复述你的实施计划')>=0;
          var hasExeRule = p.indexOf('不要执行 make_exe.py --publish')>=0;
          pe.value = '手改后的 prompt 内容';
          document.getElementById('tk_copy').click();
          return new Promise(function(res){
            setTimeout(function(){
              var ts = document.getElementById('tk_toast');
              res({ stat: (t('tk_stat')||'').trim(), hasTitle: hasTitle, hasRule: hasRule,
                    hasExeRule: hasExeRule, tag: pe.tagName,
                    kept: pe.value === '手改后的 prompt 内容',
                    toastOn: !!(ts && ts.classList.contains('on')),
                    toastText: ts ? ts.textContent : '' });
            }, 500);
          });
        })()""")
        check("任务板：新增 + prompt 含规则", r and r.get("hasTitle") and r.get("hasRule") and r.get("hasExeRule"), r)
        check("prompt 面板可编辑 + 复制有提示（提示不覆盖原文本）",
              r and r.get("tag") == "TEXTAREA" and r.get("kept")
              and r.get("toastOn") and ("复制" in (r.get("toastText") or "")), r)

        # 3b) 浮窗计算器键位：清空/⌫ 在第一行，+ 与 = 对调
        r = t.ev(r"""(function(){
          var btn = document.getElementById('calcBtn'); if(btn) btn.click();
          var bs = document.querySelectorAll('#mzCalc .pad button');
          function k(i){ return bs[i] ? bs[i].getAttribute('data-k') : null; }
          function hit(kk){ var b=document.querySelector('#mzCalc .pad button[data-k="'+kk+'"]'); if(b) b.click(); }
          hit('C'); hit('1'); hit('2'); hit('+'); hit('3'); hit('=');
          var scr = document.getElementById('mzCalcScr').textContent;
          hit('C');
          if(btn) btn.click();
          return { first: k(0), second: k(1), b15: k(bs.length-2), b16: k(bs.length-1), scr: scr };
        })()""")
        check("计算器：清空/⌫ 置顶，+ 与 = 对调且仍能算 12+3=15",
              r and r.get("first") == "C" and r.get("second") == "B"
              and r.get("b15") == "=" and r.get("b16") == "+" and r.get("scr") == "15", r)

        # 4) 标注 → 任务：点元素、写一句、保存直接生成待办任务（不再存标注）
        #    旧目标 #shouyi .sy-big .k 已从页面移除，改用现存的 #al_now。
        r = t.ev(r"""(function(){
          var tabBtn = document.querySelector('#tabs button[data-t="shouyi"]');
          if(tabBtn) tabBtn.click();
          document.getElementById('annoBtn').click();
          var target = document.getElementById('al_now');
          if(!target) return { noTarget:true };
          target.dispatchEvent(new MouseEvent('click', {bubbles:true, clientX:400, clientY:300}));
          var opened = document.getElementById('annoPanel').classList.contains('on');
          document.getElementById('annoNote').value = '这里要改成显示万两';
          document.getElementById('annoSave').click();
          var tasks = (MZ3.read('tasks') || {tasks:[]}).tasks || [];
          var made = tasks.filter(function(t){ return t.title.indexOf('这里要改成显示万两') >= 0; })[0];
          var notes = ((MZ3.read('notes') || {items:[]}).items || []).filter(function(n){ return !n.converted; });
          document.getElementById('annoBtn').click();
          document.getElementById('tk_gen').click();
          var p = document.getElementById('tk_prompt').value || '';
          return { opened: opened, made: !!made, detail: made ? made.detail : '',
                   notes: notes.length,
                   inPrompt: p.indexOf('这里要改成显示万两') >= 0,
                   hasAnnoSection: p.indexOf('【页面标注】') >= 0,
                   hasBlock: !!document.getElementById('anno_list') };
        })()""")
        check("标注→任务：保存直接生成待办任务（带页面+选择器），不再存标注",
              r and r.get("opened") and r.get("made") and not r.get("hasAnnoSection")
              and not r.get("hasBlock") and r.get("notes") == 0
              and "shouyi" in (r.get("detail") or "") and "#al_now" in (r.get("detail") or "")
              and r.get("inPrompt"), r)

        # 4b) 任务板自动同步（__boardMerge）：合并 board.json 新任务
        r = t.ev(r"""(function(){
          var td = MZ3.read('tasks') || {tasks:[]};
          var before = (td.tasks||[]).length;
          var changed = window.__boardMerge({
            tasks: [{id:'t99', title:'同步进来的任务', detail:'来自 board.json', kind:'问题',
                     status:'done', created:1, updated:Date.now()}],
            seq: 100
          });
          var td2 = MZ3.read('tasks') || {tasks:[]};
          return { changed: !!changed, before: before, after: (td2.tasks||[]).length,
                   hasT99: (td2.tasks||[]).some(function(t){ return t.id === 't99'; }) };
        })()""")
        check("任务板自动同步：合并 board.json 新任务",
              r and r.get("changed") and r.get("hasT99") and r.get("after") == r.get("before") + 1, r)

        # 4c) 任务清单三组分开：各自限高、各自滚
        r = t.ev(r"""(function(){
          var tb = document.querySelector('#tabs button[data-t="task"]');
          if(tb) tb.click();
          var tasks = [];
          for(var i=0;i<8;i++) tasks.push({id:'t8'+i, title:'长列表测试 '+i, detail:'细节 '+i,
                                            kind:'问题', status:'done', created:i+1, updated:i+1});
          window.__boardMerge({tasks: tasks, seq: 200});
          var lists = document.querySelectorAll('#tk_list .tk-sec-list');
          var done = lists[lists.length - 1];
          var st = getComputedStyle(done);
          return { groups: document.querySelectorAll('#tk_list .tk-sec-h').length,
                   overflow: st.overflowY, maxH: st.maxHeight,
                   sh: done.scrollHeight, ch: done.clientHeight };
        })()""")
        check("任务清单：三组分开、已解决组限高可滚",
              r and r.get("groups") == 3 and r.get("overflow") == "auto"
              and r.get("maxH") not in (None, "none") and r.get("sh") > r.get("ch"), r)

        # 4) 页签记忆：点任务进度 → 重新加载 → 仍在任务进度
        t.ev("document.querySelector('#tabs button[data-t=\"task\"]').click()")
        time.sleep(1.0)
        t.send("Page.reload", {})
        time.sleep(3.0)
        r = t.ev("(function(){var s=document.querySelector('section.on'); return s && s.id;})()")
        check("页签记忆：重载后仍在「任务进度」", r == "task", r)

        # 5) 按方式统计：产值 = 17×2.5 + 23×0.25 − 18 = 30.25
        #    旧用例写 MZ3 老 alchemy 域 + bodywork 单价、断言冻结轮次表，都已不适用；
        #    现在炼药数据落在当前页 alchemy 域，按方式表按页面当前单价实时重算。
        r = t.ev(r"""(function(){
          var now = new Date();
          var mk = now.getFullYear() + '-' + ('0' + (now.getMonth() + 1)).slice(-2);
          var dk = mk + '-' + ('0' + now.getDate()).slice(-2);
          var months = {}; months[mk] = { days: {} };
          months[mk].days[dk] = { n:40, n3:17, njc:23, cost:18, income:0,
                                  methods:{'3+1':40}, byMethod:{'3+1':{n:40,n3:17}} };
          var p = SYPages.load().pages[0];
          p.alchemy = { months: months };
          SYPages.setActive(p.id);
          function set(id,v){ var e=document.getElementById(id); if(e){ e.value=v; e.dispatchEvent(new Event('input',{bubbles:true})); } }
          set('sy_p3',2.5); set('sy_pjc',0.25);
          var tb=document.querySelector('#tabs button[data-t="shouyi"]'); if(tb) tb.click();
          window.alRender();
          var e=document.getElementById('al_body_method');
          return { row: e ? e.textContent.replace(/\s+/g,' ').trim() : null };
        })()""")
        check("② 按方式统计：17×2.5 + 23×0.25 − 18 = 30.25",
              r and "30.25" in (r.get("row") or ""), r)

        # 7) 结算自动扣点：手动结算与定时关机共用的 commitPage 同步写点卡账，整点向上取整
        r = t.ev(r"""(function(){
          var d = MZ3.read('assets', {}) || {};
          d.accounts = [{id:'acc_test', name:'测试账号'}];
          d.chars = [{id:'char_test', name:'北俱小霸王1', accountId:'acc_test', serverId:'sv_test'}];
          MZ3.write('assets', d);
          MZ3.write('calibs', [{id:'c_test', accountId:'acc_test', at:'2020-01-01', points:1150}]);
          MZ3.write('topups', []);
          MZ3.write('sessions', []);
          var now = Date.now(), ms = Math.round(0.586 * 3600000);
          var dd = SYPages.load();
          dd.pages.forEach(function(pg){ pg.charTimers = []; });
          var p = dd.pages[0];
          p.charTimers = [{ id:'char_test', name:'北俱小霸王1', totalMs:ms,
                            start:null, end:now-1000, firstStart:now-ms-1000, locked:true, val:null }];
          SYPages.save();
          var before = MZPoints.balance('acc_test');
          var ret = window.MZTimerSettleOnShutdown();
          var ss = MZ3.read('sessions') || [];
          var auto = ss.filter(function(x){ return x && x.source === 'auto'; });
          var after = MZPoints.balance('acc_test');
          var ret2 = window.MZTimerSettleOnShutdown();
          var ss2 = MZ3.read('sessions') || [];
          return { before:before, ret:ret, after:after, n:auto.length,
                   roundId:auto[0] ? auto[0].roundId : '', hours:auto[0] ? auto[0].hours : 0,
                   at:auto[0] ? auto[0].at : '', ss2:ss2.length, ret2:ret2 };
        })()""")
        check("结算自动扣点：写 source=auto，0.586h×6 向上取整扣 4 点，重复结算不重扣",
              r and r.get("ret") == "ok" and r.get("n") == 1
              and r.get("before") == 1150 and r.get("after") == 1146
              and r.get("ss2") == 1 and r.get("ret2") == "none", r)

        # 8) 收支记账：选角色反向带出账号（重进页面让资产模块读到刚写的测试数据）
        t.send("Page.reload", {})
        time.sleep(3.0)
        r = t.ev(r"""(function(){
          var tb = document.querySelector('#tabs button[data-t="ledger"]');
          if(tb) tb.click();
          var sel = document.getElementById('lg_buy_char_pick');
          var acc = document.getElementById('lg_account_pick');
          if(!sel || !acc) return { missing:true };
          var o = document.createElement('option');
          o.value = 'char_test'; o.textContent = '北俱小霸王1';
          sel.appendChild(o);
          sel.value = 'char_test';
          sel.dispatchEvent(new Event('change', {bubbles:true}));
          return { acc:acc.value, sel:sel.value };
        })()""")
        check("收支记账：选角色自动带出所属账号",
              r and r.get("acc") == "acc_test" and r.get("sel") == "char_test", r)

        # 8) 双机同步：快照格式、方向锁、并集合并、tombstone 抑制复活
        r = t.ev(r"""(function(){
          var S = window.__mzSync; if(!S) return { loaded:false };
          var snap = S.snapshot();
          var base=[{id:'a',at:100,v:1},{id:'b',at:100,v:2}];
          var extra=[{id:'a',at:200,v:9},{id:'c',at:50,v:3}];
          var u = S.unionById(base,extra), m={};
          u.forEach(function(x){ m[x.id]=x; });
          var clean = S.applyTombstones([{id:'a',at:100},{id:'b',at:100}], {a:Date.now()});
          // 方向锁：伪造一份更旧的对方快照，必须被拒绝。
          // r232 后点卡/收支账里的角色也算活跃引用；先清掉本用例前面留下的墓碑，
          // 避免误触发「墓碑误标活跃角色」救援分支，把方向锁用例变成救援用例。
          MZ3.write('tombstones', {});
          var nowSnap = S.snapshot(), old = JSON.parse(JSON.stringify(nowSnap));
          old.lastWriteAt = nowSnap.lastWriteAt - 100000;
          old.domains.tombstones = {};
          S.applyPull(JSON.stringify(old));
          var statText = (document.getElementById('sync_stat')||{}).textContent || '';
          return {
            loaded:true,
            snapLast: typeof snap.lastWriteAt === 'number' && snap.lastWriteAt > 0,
            snapTomb: !!snap.domains.tombstones,
            newerWins: m['a'] && m['a'].v === 9,
            localKept: m['b'] && m['b'].v === 2,
            extraAdded: m['c'] && m['c'].v === 3,
            tombWorks: clean.length === 1 && clean[0].id === 'b',
            configRemote: S.mergeOne('global',{gold:{p:1}},{gold:{p:9}}).gold.p === 9,
            rejectOlder: statText.indexOf('已拒绝') >= 0
          };
        })()""")
        check("双机同步：模块加载 + 快照带 lastWriteAt/tombstones",
              r and r.get("loaded") and r.get("snapLast") and r.get("snapTomb"), r)
        check("双机同步合并：同 id 取新、本地独有保留、对方新增并入、tombstone 抑制复活",
              r and r.get("newerWins") and r.get("localKept") and r.get("extraAdded")
              and r.get("tombWorks") and r.get("configRemote"), r)
        check("双机同步防回档：本地比对方新时拉取被拒绝（代码层锁方向）",
              r and r.get("rejectOlder"), r)

        # 8b) 关机前强制落盘：flushNow 存在、能立即出快照并清掉 debounce（无宿主时返回 false 且不抛错）
        r = t.ev(r"""(function(){
          var S = window.__mzSync; if(!S) return { loaded:false };
          var hasFlush = typeof S.flushNow === 'function';
          var before = S.snapshot().lastWriteAt;
          var ok = false, threw = false;
          try{ ok = S.flushNow(); }catch(e){ threw = true; }
          var after = S.snapshot().lastWriteAt;
          return { loaded:true, hasFlush:hasFlush, threw:threw,
                   ok:ok, snapOk: typeof after === 'number' && after >= before };
        })()""")
        check("关机强制落盘：flushNow 可用且立即出快照不抛错",
              r and r.get("loaded") and r.get("hasFlush") and not r.get("threw")
              and r.get("snapOk"), r)

        # 8c) 路径容错：填文件夹/exe 自动定位 mz3-sync.json
        r = t.ev(r"""(function(){
          var S=window.__mzSync; if(!S||!S.normalizePath) return {loaded:false};
          var n=S.normalizePath;
          return { loaded:true,
            fromExe: n('\\\\192.168.1.5\\共享主机32G\\梦幻西游实用工具箱.exe'),
            fromDir: n('\\\\192.168.1.5\\共享主机32G'),
            fromDirSlash: n('\\\\192.168.1.5\\共享主机32G\\'),
            fromFull: n('\\\\192.168.1.5\\共享主机32G\\mz3-sync.json'),
            fromQuoted: n('"F:\\共享主机32G"') };
        })()""")
        expect = r and r.get("fromExe","").endswith("共享主机32G\\mz3-sync.json") \
                 and r.get("fromDir","").endswith("共享主机32G\\mz3-sync.json") \
                 and r.get("fromDirSlash","").endswith("共享主机32G\\mz3-sync.json") \
                 and r.get("fromFull","").endswith("共享主机32G\\mz3-sync.json") \
                 and r.get("fromQuoted","").endswith("共享主机32G\\mz3-sync.json")
        check("路径容错：填 exe 路径/文件夹/带引号均自动定位 mz3-sync.json", expect, r)

        # 8d) r218：拉取后数据不全 / UI 与标签排序被覆盖的回归
        r = t.ev(r"""(function(){
          var S=window.__mzSync; if(!S) return {loaded:false};
          var la={chars:[{id:'c1',name:'本地号',at:100},{id:'c2',name:'仅本地',at:100}],
                  accounts:[{id:'a1',at:100}],servers:[{id:'s1',at:100}],seq:3};
          var ra={chars:[{id:'c1',name:'对方号',at:200},{id:'c3',name:'仅对方',at:200}],
                  accounts:[{id:'a2',at:200}],servers:[{id:'s2',at:200}],seq:2};
          var ma=S.mergeOne('assets',la,ra), am={}; ma.chars.forEach(function(x){am[x.id]=x;});
          var ls={pages:[{id:'p0',sessions:[],ledger:[]},{id:'p1',sessions:[{id:'s1',at:1}],ledger:[]}],activeId:'p1'};
          var rs={pages:[{id:'p1',sessions:[{id:'s2',at:2}],ledger:[]},{id:'p2',sessions:[],ledger:[]}],
                  activeId:'p2',migrated:true};
          var ms=S.mergeOne('syPages',ls,rs), pm={}, sm={};
          ms.pages.forEach(function(p){pm[p.id]=p;});
          (pm.p1&&pm.p1.sessions||[]).forEach(function(x){sm[x.id]=1;});
          var ul={tabUsage:{ledger:9},lastTab:'shouyi'}, ur={tabUsage:{about:99},lastTab:'about'};
          var uk=S.mergeOne('ui',ul,ur);
          var key='__mzSyncLegacyTest';
          try{localStorage.setItem(key,'local-old');}catch(e){}
          S.applyLegacy({legacy:(function(){var o={};o[key]='remote-new';return o;})()},true);
          var freshLegacy=(localStorage.getItem(key)==='remote-new');
          try{localStorage.setItem(key,'local-newer');}catch(e){}
          S.applyLegacy({legacy:(function(){var o={};o[key]='remote-plain';return o;})()},false);
          var nonFreshKept=(localStorage.getItem(key)==='local-newer');
          try{localStorage.removeItem(key);}catch(e){}
          var tl=[{id:'t1',name:'本地',at:100}], tr=[{id:'t2',name:'对方',at:200}];
          var mt=S.mergeOne('types',tl,tr), tm={}; mt.forEach(function(x){tm[x.id]=1;});
          var rf='mz3:syncRepairR218';
          try{localStorage.removeItem(rf);}catch(e){}
          var fl={domains:{syPages:{pages:[{id:'p0',sessions:[],ledger:[]}]}}};
          var fr={domains:{syPages:{pages:[{id:'p1',sessions:[{id:'s9'}],ledger:[]}]}}};
          var rep1=S.needsRepair(fl,fr), rep2=S.needsRepair(fl,fr);
          try{localStorage.removeItem(rf);}catch(e){}
          return {loaded:true,
            assetRemoteWins:!!am['c1']&&am['c1'].name==='对方号',
            assetLocalKept:!!am['c2'], assetRemoteAdded:!!am['c3'], assetSeqMax:ma.seq===3,
            pageLocalKept:!!pm['p0'], pageRemoteAdded:!!pm['p2'],
            sessionMerged:!!sm['s1']&&!!sm['s2'],
            uiKept:uk===ul&&uk.tabUsage.ledger===9,
            freshLegacy:!!freshLegacy, nonFreshKept:!!nonFreshKept,
            typesMerged:!!tm['t1']&&!!tm['t2'], repairOnce:rep1===true&&rep2===false};
        })()""")
        check("同步 r218：assets/syPages/types 并集合并、ui 不覆盖、旧键首次整盘落地",
              r and r.get("loaded") and r.get("assetRemoteWins") and r.get("assetLocalKept")
              and r.get("assetRemoteAdded") and r.get("assetSeqMax") and r.get("pageLocalKept")
              and r.get("pageRemoteAdded") and r.get("sessionMerged") and r.get("uiKept")
              and r.get("freshLegacy") and r.get("nonFreshKept") and r.get("typesMerged")
              and r.get("repairOnce"), r)

        # 8e) r220：同一轮跨机各自结算 —— 随机 id 与稳定 id 按业务键并成一条，不出现两行
        r = t.ev(r"""(function(){
          var S=window.__mzSync; if(!S||!S.unionBiz||!S.bizKey) return {loaded:false};
          /* 本机旧版随机 id 的一条 + 对方新版稳定 id 的一条，起点与角色集合相同 */
          var locRow={id:'led_1712345678901_123',roundId:'sy_1000_1a2b',start:1000,end:2000,at:2000,
            segments:[{charId:'c2'},{charId:'c1'}],hours:2,netYuan:10};
          var remRow={id:'led_1000_k3f9z',roundId:'sy_1000_k3f9z',start:1000,end:9000,at:9000,
            segments:[{charId:'c1'},{charId:'c2'}],hours:3,netYuan:15};
          var rows=S.unionBiz([remRow],[locRow]);
          /* 不同一轮（起点不同）必须保留两条 */
          var other={id:'led_2000_zzz',start:2000,end:9999,at:9999,segments:[{charId:'c1'}]};
          var rows2=S.unionBiz([remRow,other],[locRow]);
          /* 点卡账：同一轮同一号各扣一次，取小时大的；不同号各自保留 */
          var locCard={id:'s_sy_1000_1a2b_c1',charId:'c1',at:'2026-12-06',hours:2,roundId:'sy_1000_1a2b',source:'auto'};
          var remCard={id:'s_sy_1000_k3f9z_c1',charId:'c1',at:'2026-12-06',hours:3,roundId:'sy_1000_k3f9z',source:'auto'};
          var remCard2={id:'s_sy_1000_k3f9z_c2',charId:'c2',at:'2026-12-06',hours:3,roundId:'sy_1000_k3f9z',source:'auto'};
          var mergedCard=S.mergeOne('sessions',[locCard],[remCard,remCard2]);
          var sameKey=S.bizKey(locRow)===S.bizKey(remRow);
          /* 经 syPages 合并走一遍 */
          var ls={pages:[{id:'p1',sessions:[],ledger:[locRow]}],activeId:'p1'};
          var rs={pages:[{id:'p1',sessions:[],ledger:[remRow]}],activeId:'p1',migrated:true};
          var msp=S.mergeOne('syPages',ls,rs);
          return {loaded:true, sameKey:sameKey,
            oneRow:rows.length===1, rowNewest:rows.length===1&&rows[0].end===9000,
            otherKept:rows2.length===2,
            cardOne:mergedCard.length===2,
            cardMax:mergedCard.filter(function(x){return x.charId==='c1';})[0].hours===3,
            ledgerOne:msp.pages[0].ledger.length===1,
            ledgerNewest:msp.pages[0].ledger.length===1&&msp.pages[0].ledger[0].end===9000};
        })()""")
        check("同步 r220：同一轮跨机随机/稳定 id 按业务键并成一条、取新取大、不同轮保留",
              r and r.get("loaded") and r.get("sameKey") and r.get("oneRow")
              and r.get("rowNewest") and r.get("otherKept") and r.get("cardOne")
              and r.get("cardMax") and r.get("ledgerOne") and r.get("ledgerNewest"), r)

        # 8f) r221：校准日 = 结算日不重复扣点；校准后新增消费照常扣；补录历史校准维持日期口径
        r = t.ev(r"""(function(){
          var P=window.MZPoints; if(!P||!P.balance) return {loaded:false};
          var NS='mz3:', pre={};
          ['calibs','topups','sessions','assets','syPages'].forEach(function(d){
            pre[d]=localStorage.getItem(NS+d);
          });
          function set(d,v){ localStorage.setItem(NS+d,JSON.stringify({v:3,at:Date.now(),data:v})); }
          var chars=[{id:'c1',accountId:'a1'},{id:'c2',accountId:'a2'}];
          set('assets',{chars:chars,accounts:[],servers:[],seq:1});
          function run(cs,ss,pages){
            set('calibs',cs); set('topups',[]); set('sessions',ss); set('syPages',pages||{pages:[]});
            return P.balance('a1');
          }
          var calibToday={id:'c1796606968832459',accountId:'a1',at:'2026-12-07',points:23};
          /* 昨晚 02:26 结算，at 也是 12-07：校准在前(09:29)，这笔不能扣 */
          var night={id:'s_sy_x_c1',charId:'c1',at:'2026-12-07',hours:16.785,roundId:'sy_x',source:'auto'};
          var pagesNight={pages:[{id:'p1',sessions:[{id:'sy_x',start:1000,end:1796540778926}],ledger:[]}]};
          var before=run([calibToday],[night],pagesNight);
          /* 校准之后新挂的一轮：end 晚于校准时刻，必须扣 ceil(2h*6)=12 */
          var after={id:'s_sy_y_c1',charId:'c1',at:'2026-12-07',hours:2,roundId:'sy_y',source:'auto'};
          var pagesAfter={pages:[{id:'p1',sessions:[{id:'sy_y',start:1,end:1796606969000}],ledger:[]}]};
          var afterVal=run([calibToday],[night,after],pagesAfter);
          /* 补录历史校准：校准 at=12-01 但写入时刻是今天，应退回日期口径照常扣 */
          var backfill={id:'c1796606968832459',accountId:'a1',at:'2026-12-01',points:50};
          var backVal=run([backfill],[night],pagesNight);
          Object.keys(pre).forEach(function(d){
            if(pre[d]===null) localStorage.removeItem(NS+d); else localStorage.setItem(NS+d,pre[d]);
          });
          return {loaded:true, before:before, after:afterVal, backfill:backVal};
        })()""")
        check("余额 r221：校准日=结算日不重复扣、校准后新消费照扣、补录历史维持日期口径",
              r and r.get("loaded") and r.get("before")==23
              and r.get("after")==11 and r.get("backfill")==50-101, r)

        # 8g) r222：方向锁用业务真实时间，界面/启动写入刷新 at 不误判本机更新
        r = t.ev(r"""(function(){
          try{
            var S=window.__mzSync; if(!S||!S.metaLast) return {loaded:false,why:'no api'};
            var now=Date.now();
            /* 本机：syPages.at 被启动刷到最新，但业务数据只到 9000 */
            var a={meta:{ui:now,_syncIds:now,global:now,syPages:now,assets:9000},
                   domains:{syPages:{pages:[{id:'p1',sessions:[{id:'s1',end:9000}],ledger:[],roundAlchemy:[]}]}}};
            /* 对方：syPages.at 更早，但业务数据到 20000（昨晚结算） */
            var b={meta:{ui:now-1,_syncIds:now-1,global:now-1,syPages:now-60000,assets:8000},
                   domains:{syPages:{pages:[{id:'p1',sessions:[{id:'s1',end:20000}],ledger:[],roundAlchemy:[]}]}}};
            var l=S.metaLast(a), rr=S.metaLast(b);
            return {loaded:true, local:l, remote:rr, allowPull:rr>l,
                    uiIgnored:S.bizDomainAt('ui',a,now)===0,
                    globalIgnored:S.bizDomainAt('global',a,now)===0,
                    syBiz:S.bizDomainAt('syPages',a,now)===9000};
          }catch(e){ return {loaded:false,err:String(e&&e.stack||e)}; }
        })()""")
        check("同步 r222：方向锁按业务真实时间，界面/启动刷新 at 不挡拉取",
              r and r.get("loaded") and r.get("allowPull") and r.get("uiIgnored")
              and r.get("globalIgnored") and r.get("syBiz"), r)

        # 8h) r223：墓碑误标活跃角色时，自愈清除 + 放行修复拉取 + assets 强制并集补回角色
        r = t.ev(r"""(function(){
          try{
            var S=window.__mzSync; if(!S||!S.activeRefIds||!S.needsRevive) return {loaded:false};
            var now=Date.now();
            /* 本机：角色只剩 c20；墓碑里却躺着活跃角色 c5（被 server.syCharId 引用） */
            var local={meta:{assets:now,syPages:now},domains:{
              assets:{chars:[{id:'c20'}],accounts:[],servers:[{id:'s1',syDaily:true,syCharId:'c5'}]},
              syPages:{pages:[{id:'p1',charId:'c5',sessions:[],ledger:[],roundAlchemy:[]}],activeId:'p1'},
              tombstones:{c5:now-1000}}};
            /* 对方：10 个角色，含被误删的 c5 */
            var remote={meta:{assets:now-5000,syPages:now-5000},domains:{
              assets:{chars:[{id:'c5'},{id:'c6'},{id:'c20'}],accounts:[],servers:[{id:'s1',syDaily:true,syCharId:'c5'}]},
              syPages:{pages:[{id:'p1',charId:'c5',sessions:[],ledger:[],roundAlchemy:[]}],activeId:'p1'},
              tombstones:{c5:now-1000}}};
            var active=S.activeRefIds(local);
            var flagged=!!active['c5'];                       /* c5 被活跃引用 */
            var revive=S.needsRevive(local,remote);           /* 应判残缺放行 */
            /* 模拟墓碑清理：活跃 id 从墓碑剔除 */
            var tombs=JSON.parse(JSON.stringify(remote.domains.tombstones||{}));
            Object.keys(tombs).forEach(function(id){ if(active[id]) delete tombs[id]; });
            var tombCleared=(!tombs['c5']);
            /* assets 强制并集：本机按时间戳较新，但修复拉取仍要补回 c5/c6 */
            var merged=S.mergeOne('assets',local.domains.assets,remote.domains.assets);
            var ids={}; (merged.chars||[]).forEach(function(c){ ids[c.id]=1; });
            return {loaded:true,flagged:flagged,revive:revive,tombCleared:tombCleared,
                    c5Back:!!ids['c5'],c6Back:!!ids['c6'],c20Kept:!!ids['c20']};
          }catch(e){ return {loaded:false,err:String(e&&e.stack||e)}; }
        })()""")
        check("同步 r223：墓碑误标活跃角色时自愈清除并强制并集补回角色",
              r and r.get("loaded") and r.get("flagged") and r.get("revive")
              and r.get("tombCleared") and r.get("c5Back") and r.get("c6Back") and r.get("c20Kept"), r)

        # 8i) r224：本机已写过 r223 一次性 flag（上次没救回角色），仍必须幂等放行修复
        r = t.ev(r"""(function(){
          try{
            var S=window.__mzSync; if(!S||!S.needsRevive||!S.tombstone) return {loaded:false};
            var now=Date.now();
            var sf=localStorage.getItem('mz3:syncRepairR223');
            var st=localStorage.getItem('mz3:tombstones');
            var si=localStorage.getItem('mz3:_syncIds');
            localStorage.setItem('mz3:syncRepairR223','1');   /* 旧版本写过的标记 */
            /* 本机：s1 的 5 个角色全丢，但挂机页 charTimers 仍引用 c5；对方角色+墓碑并存 */
            var local={meta:{assets:now,syPages:now},domains:{
              assets:{chars:[{id:'c20'}],accounts:[],servers:[{id:'s1',syCharId:'c5'}]},
              syPages:{pages:[{id:'p1',charId:'',charTimers:[{id:'c5'},{id:'c6'}],sessions:[],ledger:[]}],activeId:'p1'},
              tombstones:{}}};
            var remote={meta:{assets:now-5000,syPages:now-5000},domains:{
              assets:{chars:[{id:'c5'},{id:'c6'},{id:'c20'}],accounts:[],servers:[{id:'s1',syCharId:'c5'}]},
              syPages:{pages:[{id:'p1',charId:'c5',charTimers:[{id:'c5'},{id:'c6'}],sessions:[],ledger:[]}],activeId:'p1'},
              tombstones:{c5:now-1000,c6:now-1000}}};
            var revive=S.needsRevive(local,remote);   /* 必须为 true，flag 不该再挡 */
            var clean={domains:{
              assets:{chars:[{id:'c5'},{id:'c6'},{id:'c20'}],servers:[{id:'s1',syCharId:'c5'}]},
              syPages:{pages:[{id:'p1',charId:'c5',charTimers:[{id:'c5'},{id:'c6'}],sessions:[],ledger:[]}]},
              tombstones:{}}};
            var stable=!S.needsRevive(clean,clean);   /* 修好后条件自然消失 */
            /* 源头验证：活跃角色不能被 tombstone() 记墓碑 */
            localStorage.setItem('mz3:assets',JSON.stringify({v:3,at:now,data:local.domains.assets}));
            localStorage.setItem('mz3:syPages',JSON.stringify({v:3,at:now,data:local.domains.syPages}));
            localStorage.setItem('mz3:_syncIds',JSON.stringify({v:3,at:now,data:{}}));
            localStorage.setItem('mz3:tombstones',JSON.stringify({v:3,at:now,data:{}}));
            S.tombstone();
            var tm=JSON.parse(localStorage.getItem('mz3:tombstones')||'{}').data||{};
            var guarded=!tm['c5']&&!tm['c6'];
            if(sf===null) localStorage.removeItem('mz3:syncRepairR223'); else localStorage.setItem('mz3:syncRepairR223',sf);
            if(st===null) localStorage.removeItem('mz3:tombstones'); else localStorage.setItem('mz3:tombstones',st);
            if(si===null) localStorage.removeItem('mz3:_syncIds'); else localStorage.setItem('mz3:_syncIds',si);
            return {loaded:true,revive:revive,stable:stable,guarded:guarded,tombs:Object.keys(tm)};
          }catch(e){ return {loaded:false,err:String(e&&e.stack||e)}; }
        })()""")
        check("同步 r224：旧标记已消耗仍幂等放行，墓碑不再误标活跃角色",
              r and r.get("loaded") and r.get("revive") and r.get("stable") and r.get("guarded"), r)

        # 8j) r225：炼药记录跨机拉取被重复追加（无 id 无 start），按业务键去重只留一条
        r = t.ev(r"""(function(){
          try{
            var S=window.__mzSync; if(!S||!S.bizKey||!S.unionBiz) return {loaded:false};
            var t0=1796700000000;
            /* 本机：同一条炼药记录被拉取追加了 5 份（历史老记录没有 id） */
            var local=[{at:t0,n:19,n3:14,njc:5,cost:8.55,method:'3+1'},
                       {at:t0,n:19,n3:14,njc:5,cost:8.55,method:'3+1'},
                       {at:t0,n:19,n3:14,njc:5,cost:8.55,method:'3+1'}];
            /* 对方：同一条 + 另一条不同记录 */
            var remote=[{at:t0,n:19,n3:14,njc:5,cost:8.55,method:'3+1'},
                        {at:t0+60000,n:16,n3:8,njc:8,cost:7.2,method:'3+1'}];
            var keyOk=/^ra\|/.test(S.bizKey(local[0]));
            var merged=S.unionBiz(remote,local);
            var ids={}; merged.forEach(function(x){ ids[S.bizKey(x)]=1; });
            /* 新写入记录带稳定 id */
            var withId={at:t0+120000,n:12,n3:6,njc:6,cost:5.4,method:'3+1'};
            var idKey=S.bizKey(withId);
            return {loaded:true,keyOk:keyOk,count:merged.length,
                    oneCopy:Object.keys(ids).length===2,
                    allN:merged.reduce(function(s,x){return s+x.n;},0),
                    idKeyOk:!!idKey};
          }catch(e){ return {loaded:false,err:String(e&&e.stack||e)}; }
        })()""")
        check("同步 r225：炼药记录按业务键去重，拉取不再重复累加次数",
              r and r.get("loaded") and r.get("keyOk") and r.get("count")==2
              and r.get("oneCopy") and r.get("allN")==35 and r.get("idKeyOk"), r)

        # 8k) r226：归档区服从收支下拉框隐藏，数据不删，取消归档可恢复
        r = t.ev(r"""(function(){
          try{
            var A=window.__lgActive; if(!A||!A.activeServers) return {loaded:false};
            var d={servers:[{id:'s1',name:'在玩区'},{id:'s2',name:'卖掉区',archived:true}],
                   chars:[{id:'c1',name:'在玩角色',serverId:'s1',accountId:'a1'},
                          {id:'c2',name:'卖掉角色',serverId:'s2',accountId:'a2'}],
                   accounts:[{id:'a1',name:'在玩账号'},{id:'a2',name:'卖掉账号'},{id:'a3',name:'独立账号'}]};
            var sv=A.activeServers(d).map(function(x){return x.id;});
            var ch=A.activeChars(d).map(function(x){return x.id;});
            var ac=A.activeAccounts(d).map(function(x){return x.id;});
            /* 取消归档：数据还在，全部恢复 */
            var d2=JSON.parse(JSON.stringify(d)); d2.servers[1].archived=false;
            var sv2=A.activeServers(d2).length, ch2=A.activeChars(d2).length, ac2=A.activeAccounts(d2).length;
            return {loaded:true,sv:sv,ch:ch,ac:ac,
                    sv2:sv2,ch2:ch2,ac2:ac2,
                    kept:d.servers.length===2&&d.chars.length===2&&d.accounts.length===3};
          }catch(e){ return {loaded:false,err:String(e&&e.stack||e)}; }
        })()""")
        check("归档 r226：卖掉的区服与角色从下拉框隐藏，账号全部保留、数据不删、取消归档恢复",
              r and r.get("loaded") and r.get("sv")==['s1'] and r.get("ch")==['c1']
              and r.get("ac")==['a1','a2','a3'] and r.get("sv2")==2 and r.get("ch2")==2
              and r.get("ac2")==3 and r.get("kept"), r)

        # 8L) r227：使用状态是分段按钮（radio），不再是会被挤成竖条的原生 select
        _src = open(HTML, encoding="utf-8").read()
        _has_seg = 'class="seg2" id="f_archived"' in _src
        _has_radio = 'name="f_archived" value="0"' in _src and 'name="f_archived" value="1"' in _src
        _has_old_select = '<select id="f_archived">' in _src
        check("归档 r227：使用状态为分段按钮（非 select），选中态可见",
              _has_seg and _has_radio and not _has_old_select,
              {"seg": _has_seg, "radio": _has_radio, "oldSelect": _has_old_select})

        # 8M) r228：模拟加点账号下拉——括号是提示非绑定，选账号不改角色区服
        _src = open(HTML, encoding="utf-8").read()
        _has_label = '（现有角色：' in _src
        _has_tip = '账号不绑定区服' in _src and '可跨区建角色' in _src
        _save_uses_draft_srv = 'serverId: r.serverId, accountId: accId' in _src
        check("归档/账号 r228：账号下拉括号标注「现有角色」，明确不绑区服、选账号不改区服",
              _has_label and _has_tip and _save_uses_draft_srv,
              {"label": _has_label, "tip": _has_tip, "draftServerKept": _save_uses_draft_srv})

        # 8N) r230：区服下角色仍是一行一个（不插分组标题行），只按账号排序让同账号挨在一起
        _src = open(HTML, encoding="utf-8").read()
        _no_grp_row = 'class="acct-grp"' not in _src and 'accGroups' not in _src
        _acct_shown = "esc(acc ? acc.name : '未绑定')" in _src
        _bind_last = "gx === 0 && ax !== ay" in _src and "gx !== gy) return gx - gy" in _src
        check("资产 r230：区内角色一行一个（无标题行）+ 账号名可见 + 按账号排序未绑定排最后",
              _no_grp_row and _acct_shown and _bind_last,
              {"noGrpRow": _no_grp_row, "acctShown": _acct_shown, "bindLast": _bind_last})

        # 8O) r231：单号下线即时扣点（在线记录自带 atMs/segId），重复下线不双扣，关机收口不再重扣
        r = t.ev(r"""(function(){
          try{
            var d = MZ3.read('assets', {}) || {};
            d.accounts = [{id:'acc_a', name:'A'}];
            d.chars = [{id:'ch_a', name:'甲', accountId:'acc_a', serverId:'sv_a'}];
            MZ3.write('assets', d);
            MZ3.write('calibs', [{id:'c_a', accountId:'acc_a', at:'2020-01-01', points:1000}]);
            MZ3.write('topups', []); MZ3.write('sessions', []);
            var dd = SYPages.load();
            dd.pages.forEach(function(pg){ pg.charTimers = []; });
            if(!dd.pages.length) dd.pages.push(SYPages.blankPage({serverId:'sv_a'}));
            var p = dd.pages[0]; p.charTimers = []; SYPages.save();
            SYPages.setActive(p.id);
            var before = MZPoints.balance('acc_a');
            var ST = window.__syTimer;
            ST.startChar('ch_a');                    // 单号上线
            var pg = SYPages.active(), tt = (pg.charTimers||[]).filter(function(x){return x.id==='ch_a';})[0];
            tt.start = Date.now() - Math.round(0.5*3600000);  // 模拟已在线半小时
            SYPages.save();
            ST.endChar('ch_a');                      // 单号下线 → 立即扣点
            var ss = MZ3.read('sessions') || [];
            var auto = ss.filter(function(x){ return x && x.source==='auto'; });
            var after1 = MZPoints.balance('acc_a');
            ST.endChar('ch_a');                      // 重复下线：已不在计时，忽略，不双扣
            var ss2 = MZ3.read('sessions') || [];
            var after2 = MZPoints.balance('acc_a');
            return { before:before, after1:after1, after2:after2,
                     n:auto.length, n2:ss2.length,
                     hasAtMs: !!(auto[0] && Number(auto[0].atMs)>0),
                     hasSegId: !!(auto[0] && auto[0].segId) };
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        check("解耦 r231：单号下线即时扣点（自带 atMs/segId），重复收口不双扣",
              r and not r.get("err") and r.get("before") == 1000
              and r.get("after1") == 997 and r.get("after2") == 997
              and r.get("n") == 1 and r.get("n2") == 1
              and r.get("hasAtMs") and r.get("hasSegId"), r)

        # 8P) r231：记录在线表只记在线信息（8 列：角色/操作/状态/活力/体力/在线时长/消耗点卡/点卡价值）
        r = t.ev(r"""(function(){
          try{
            var tb=document.querySelector('#tabs button[data-t="shouyi"]'); if(tb)tb.click();
            var d=MZ3.read('assets',{})||{};
            d.servers=[{id:'sv_v',name:'测试区V',syDaily:true,syCharId:'cv'}];
            d.chars=[{id:'cv',name:'大号V',serverId:'sv_v',accountId:'av'}];
            d.accounts=[{id:'av',name:'AV'}];
            MZ3.write('assets',d); SYPages.syncFromAssets();
            window.__syTimer.renderChars();
            var head=document.querySelector('#shouyi .sy-chead');
            var cols=head?Array.prototype.map.call(head.children,function(x){return x.textContent.replace(/\s+/g,'');}):[];
            var row=document.querySelector('#shouyi .sy-crow');
            var cells=row?row.children.length:0;
            var hasMbar=!!document.querySelector('#shouyi .sy-mbar');
            var hasPt=!!document.querySelector('[data-char-pt="cv"]');
            var hasPtY=!!document.querySelector('[data-char-ptyuan="cv"]');
            var hasBrew=!!document.querySelector('[data-char-brw="cv"]');
            var align=[];
            if(head && row){
              for(var i=0;i<Math.min(head.children.length,row.children.length);i++){
                var a=head.children[i].getBoundingClientRect(), b=row.children[i].getBoundingClientRect();
                align.push({dx:Math.round(a.x-b.x),dw:Math.round(a.width-b.width)});
              }
            }
            var st=row?row.children[2].getBoundingClientRect():null;
            var du=row?row.children[3].getBoundingClientRect():null;
            var boxEl=document.querySelector('#shouyi .sy-cchars');
            var bcs=boxEl?getComputedStyle(boxEl):null;
            var rcs=row?getComputedStyle(row):null;
            return {cols:cols,n:cols.length,cells:cells,hasMbar:hasMbar,hasPt:hasPt,hasPtY:hasPtY,hasBrew:hasBrew,
                    align:align,statusW:st?Math.round(st.width):0,durW:du?Math.round(du.width):0,
                    boxBorder:bcs?bcs.borderTopWidth:'',rowRadius:rcs?rcs.borderRadius:''};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _cols = r.get("cols") if isinstance(r, dict) else None
        _align = r.get("align") if isinstance(r, dict) else None
        _ok = (r and not r.get("err") and r.get("n") == 8 and r.get("cells") == 8
               and not r.get("hasMbar") and r.get("hasPt") and r.get("hasPtY") and not r.get("hasBrew")
               and _cols and _cols[0] == "角色" and _cols[2] == "状态" and _cols[3] == "在线时长"
               and _align and len(_align) == 8 and all(abs(x["dx"]) <= 2 and abs(x["dw"]) <= 2 for x in _align)
               and 0 < r.get("statusW", 0) <= 80 and r.get("durW", 0) >= 90
               and r.get("boxBorder") == "1px" and r.get("rowRadius") == "0px")
        check("解耦 r235：记录在线是统一外框数据表，角色列固定、弹性空白给在线时长，8 列对齐",
              _ok, r)

        # 8Q) r231/r233：体活方式页签（6 个）+ 炼药按天统计 10 列（日期可见），净收益=产出-成本不扣点卡
        r = t.ev(r"""(function(){
          try{
            var tabs=document.querySelectorAll('#sy_act_tabs .al-tab');
            var names=Array.prototype.map.call(tabs,function(b){return b.textContent.trim();});
            // 造一天炼药数据：次数10 三药6 金创4 单价 三药2 / 金创0.5 成本 1.5
            var dd=SYPages.load(); var pg=SYPages.active();
            pg.alchemy=pg.alchemy||{months:{}};
            pg.alchemy.months={'2099-01':{days:{'2099-01-05':{n:10,n3:6,njc:4,cost:1.5,income:6*2+4*0.5,p3:2,pjc:0.5}}}};
            SYPages.save(); window.alRender();
            var body=document.getElementById('sy_alchemy_day_body');
            var row=body?body.querySelector('tr[title="2099-01-05"]'):null;
            var cells=row?Array.prototype.map.call(row.children,function(x){return x.textContent.trim();}):[];
            // 切到烹饪页签
            window.__syActivityTab('cooking');
            var alchHidden=document.getElementById('sy_act_alchemy').style.display==='none';
            var cookShown=document.getElementById('sy_act_cooking').style.display!=='none';
            window.__syActivityTab('alchemy');
            var legacy=!!document.getElementById('sy_legacy_detail');
            var led=!!document.getElementById('sy_ledger_tab');
            var mb=document.getElementById('al_body_method');
            var methodOutside=!!mb && !mb.closest('#sy_legacy_detail');
            var dayHead=document.querySelectorAll('#sy_alchemy_day_tab thead th').length;
            return {names:names,n:names.length,cells:cells,alchHidden:alchHidden,cookShown:cookShown,
                    legacy:legacy,led:led,methodOutside:methodOutside,dayHead:dayHead};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _cells = r.get("cells") if isinstance(r, dict) else []
        # 净收益 = income(14) - cost(1.5) = 12.50；总收益 14.00；成功率 60.00%
        _ok = (r and not r.get("err") and r.get("n") == 6
               and r.get("names") == ['炼药','烹饪','家具','卖符','三打','合宝石']
               and r.get("dayHead") == 10 and len(_cells) == 10
               and _cells[0] == '2099-01-05' and _cells[1] == '10' and _cells[4] == '60.00%'
               and _cells[8] == '14.00' and _cells[9] == '12.50'
               and r.get("alchHidden") and r.get("cookShown") and r.get("legacy") and r.get("led")
               and r.get("methodOutside"))
        check("解耦 r231/r233：体活 6 页签 + 按天统计 10 列（日期可见）+ 方式对比独立于老台账",
              _ok, r)

        # 8R) r231：常用查询「体活计算器」卡片，纯函数确定输出（等级109/养生50/健身50）
        r = t.ev(r"""(function(){
          try{
            var card=document.getElementById('tiHuoCalc');
            if(!card) return {err:'no card'};
            function set(id,v){var e=document.getElementById(id); if(!e) return; e.value=v;}
            set('th_lv',109); set('th_ys',50); set('th_js',50);
            var out=calcTiHuo();
            function txt(id){var e=document.getElementById(id); return e?e.textContent.trim():null;}
            var calcDetail=!!document.getElementById('sy_calc_detail');
            return {out:out, rec:txt('th_rec'), rech:txt('th_rech'), shopn:txt('th_shopn'),
                    shopv:txt('th_shopv'), fullhl:txt('th_fullhl'), fulltl:txt('th_fulltl'),
                    calcDetail:calcDetail, title:card.getAttribute('data-t')};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _o = r.get("out") if isinstance(r, dict) else None
        # 上限=50+109*5+50*4=795；单次=⌊7.95⌋+⌊2.18⌋+2=7+2+2=11；每小时=132；卖店=132/40=3.3；价值=0.99万
        _ok = (r and not r.get("err") and _o and _o.get("capHl") == 795 and _o.get("recHl") == 11
               and _o.get("rechHl") == 132 and abs(_o.get("shopN",0) - 3.3) < 0.001
               and abs(_o.get("shopV",0) - 0.99) < 0.001
               and r.get("rec") == '11.00 / 11.00 点' and r.get("shopv") == '0.99 万'
               and not r.get("calcDetail"))
        check("解耦 r231：常用查询体活计算器纯函数输出正确 + 旧计算过程块已删",
              _ok, r)

        # 8R2) r236：家具页——按1级/2级录入数量 × 区服物价单价算收益，不计算成本
        r = t.ev(r"""(function(){
          try{
            var a=MZ3.read('assets',{})||{};
            a.servers=[{id:'sv_f',name:'家具测试区',syDaily:true,syCharId:'cf',
                        priceBook:{'1级家具':2.5,'2级家具':4}}];
            a.chars=[{id:'cf',name:'家具号',serverId:'sv_f',accountId:'af'}];
            a.accounts=[{id:'af',name:'AF'}];
            MZ3.write('assets',a); SYPages.syncFromAssets();
            var pg=SYPages.active(); if(!pg){return {err:'no page'};}
            pg.serverId='sv_f'; SYPages.save();
            window.__fu.refreshInfo();
            var p1=window.__fu.price('1级家具'), p2=window.__fu.price('2级家具');
            // 录入：1级3个、2级2个 => 3*2.5 + 2*4 = 15.5
            document.getElementById('fu_n1').value='3';
            document.getElementById('fu_n2').value='2';
            window.__fu.add();
            var d=JSON.parse(MZ3.exportAll()).domains.syPages;
            var cur=d.pages.filter(function(x){return x.id===pg.id;})[0]||{};
            var fm=cur.furniture||{months:{}};
            var days={}; Object.keys(fm.months||{}).forEach(function(k){
              var dd=(fm.months[k]||{}).days||{}; Object.keys(dd).forEach(function(dk){days[dk]=dd[dk];});
            });
            var dk=Object.keys(days).sort().pop();
            var rec=days[dk]||{};
            var body=document.getElementById('sy_furniture_day_body');
            var cells=body&&body.querySelector('tr')?Array.prototype.map.call(body.querySelector('tr').children,function(x){return x.textContent.trim();}):[];
            var headN=document.querySelectorAll('#sy_furniture_day_tab thead th').length;
            // 校验：都填 0 不写入
            var before=(rec.n1||0)+(rec.n2||0);
            document.getElementById('fu_n1').value='0';
            document.getElementById('fu_n2').value='0';
            window.__fu.add();
            var d2=JSON.parse(MZ3.exportAll()).domains.syPages;
            var cur2=d2.pages.filter(function(x){return x.id===pg.id;})[0]||{};
            var fm2=cur2.furniture||{months:{}};
            var days2={}; Object.keys(fm2.months||{}).forEach(function(k){
              var dd=(fm2.months[k]||{}).days||{}; Object.keys(dd).forEach(function(dk){days2[dk]=dd[dk];});
            });
            var after=Object.keys(days2).reduce(function(s,k){return s+(days2[k].n1||0)+(days2[k].n2||0);},0);
            return {p1:p1,p2:p2,n1:rec.n1,n2:rec.n2,sp1:rec.p1,sp2:rec.p2,
                    cells:cells,headN:headN,before:before,after:after,dk:dk};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _cells = r.get("cells") if isinstance(r, dict) else []
        # 3*2.5 + 2*4 = 15.5 => 表格末列 15.50
        _ok = (r and not r.get("err")
               and r.get("p1") == 2.5 and r.get("p2") == 4
               and r.get("n1") == 3 and r.get("n2") == 2
               and r.get("sp1") == 2.5 and r.get("sp2") == 4
               and r.get("headN") == 6 and len(_cells) == 6
               and _cells[1] == '3' and _cells[2] == '2' and _cells[5] == '15.50'
               and r.get("before") == 5 and r.get("after") == 5)
        check("解耦 r236：家具页按数量×区服单价算收益（不计算成本）+ 全 0 拒绝写入",
              _ok, r)

        # 8R2) r238：资产页区服累计收益——成交net归集、点卡投入按充值topups归区（含跨区防呆）、净收益=到手-投入
        r = t.ev(r"""(function(){
          try{
            var a=MZ3.read('assets')||{};
            a.servers=[{id:'sv_a',name:'A区',archived:true},{id:'sv_b',name:'B区'}];
            a.chars=[{id:'ca',name:'A号',serverId:'sv_a',accountId:'aa'},
                     {id:'cb',name:'B号1',serverId:'sv_b',accountId:'ab'},
                     {id:'cb2',name:'B号2',serverId:'sv_b',accountId:'ab'},
                     {id:'cm',name:'跨区号A',serverId:'sv_a',accountId:'am'},
                     {id:'cm2',name:'跨区号B',serverId:'sv_b',accountId:'am'}];
            a.accounts=[{id:'aa',name:'AA'},{id:'ab',name:'AB'},{id:'am',name:'跨区账号'}];
            MZ3.write('assets',a);
            MZ3.write('ledger',{
              sales:[
                {id:'l1',serverId:'sv_a',charId:'ca',net:100,soldAt:'2026-12-01T10:00'},
                {id:'l2',serverId:'sv_a',charId:'ca',net:50,soldAt:'2026-12-02T10:00'},
                {id:'l3',serverId:'sv_a',charId:'ca',net:999,soldAt:'2026-12-03'},   // 未成交(无时分)不计
                {id:'l4',serverId:'sv_b',charId:'cb',net:30,soldAt:'2026-12-01T10:00'}
              ],withdrawals:[],misc:[]});
            MZ3.write('topups',[
              {id:'t1',accountId:'aa',amount:20},              // A账号单区 -> A区 ¥20
              {id:'t2',accountId:'ab',charId:'cb',amount:30},  // 带角色 -> B区 ¥30
              {id:'t3',accountId:'ab',charId:'cb2',amount:40}, // 带角色 -> B区 ¥40 (共70)
              {id:'t4',accountId:'am',amount:1000},            // 跨多区无charId -> 不瞎摊
              {id:'t5',accountId:'am',charId:'cm',amount:15}   // 跨区账号但带角色 -> A区 ¥15
            ]);
            var pa=window.__srvProfit(a,a.servers[0]);
            var pb=window.__srvProfit(a,a.servers[1]);
            var tab=document.querySelector('#tabs button[data-t="assets"]'); if(tab)tab.click();
            window.__assets.render();
            var contents=document.getElementById('as_body').innerHTML;
            return {pa:pa,pb:pb,
                    hasA:contents.indexOf('本区累计收益')>=0,
                    hasIncome:contents.indexOf('150.00')>=0,
                    hasInvest:contents.indexOf('35.00')>=0,   // 20 + 15
                    hasNet:contents.indexOf('115.00')>=0};    // 150 - 35
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _pa = r.get("pa") if isinstance(r, dict) else None
        _pb = r.get("pb") if isinstance(r, dict) else None
        _ok = (r and not r.get("err")
               and _pa and _pa.get("income") == 150 and _pa.get("cnt") == 2
               and _pa.get("invest") == 35 and _pa.get("topupCnt") == 2
               and _pa.get("skipped") == 1 and abs(_pa.get("net") - 115) < 1e-6
               and _pb and _pb.get("income") == 30 and _pb.get("invest") == 70
               and _pb.get("topupCnt") == 2 and abs(_pb.get("net") - (-40)) < 1e-6
               and r.get("hasA") and r.get("hasIncome") and r.get("hasInvest") and r.get("hasNet"))
        check("资产 r238：区服收益按成交net归集、点卡投入按充值归区(跨区账号不瞎摊)、净收益=到手-投入",
              _ok, r)

        # 8R3) r240：在线记录表——耗点 ceil(小时*6) 不留小数，小时向上取整保留 1 位
        r = t.ev(r"""(function(){
          try{
            var a=MZ3.read('assets')||{};
            a.servers=[{id:'sv_h',name:'H区'}];
            a.chars=[{id:'ch_h',name:'H号',serverId:'sv_h',accountId:'ah'}];
            a.accounts=[{id:'ah',name:'AH'}];
            MZ3.write('assets',a);
            MZ3.write('sessions',[
              {id:'s1',charId:'ch_h',at:'2026-12-17',hours:16.785},  // 耗点 ceil(100.71)=101；小时 16.8
              {id:'s2',charId:'ch_h',at:'2026-12-16',hours:2.2}      // 耗点 ceil(13.2)=14；小时 2.2
            ]);
            var tab=document.querySelector('#tabs button[data-t="assets"]'); if(tab)tab.click();
            window.__assets.render();
            var tb=document.querySelector('#assets div:nth-of-type(2) > div:nth-of-type(3) > table:nth-of-type(1) > tbody');
            if(!tb) return {err:'no tbody'};
            var rows=Array.prototype.map.call(tb.querySelectorAll('tr'),function(tr){
              return Array.prototype.map.call(tr.querySelectorAll('td'),function(td){return td.textContent.trim();});
            }).filter(function(x){return x.length===6;});
            return {rows:rows};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _rows = r.get("rows") if isinstance(r, dict) else []
        _r1 = next((x for x in _rows if x and x[0] == '2026-12-17'), None)
        _r2 = next((x for x in _rows if x and x[0] == '2026-12-16'), None)
        _ok = (r and not r.get("err") and _r1 and _r2
               and _r1[3] == '16.8' and _r1[4] == '101'
               and _r2[3] == '2.2' and _r2[4] == '14')
        check("资产 r240：在线记录耗点 ceil 不留小数、小时向上取整保留一位",
              _ok, r)

        # 8R4) r239：改点数自动生成对账差额留痕（不参与 balance）+ 账号在线时禁止改
        r = t.ev(r"""(function(){
          try{
            /* 构造账号 + 校准 1000 点，实际改成 800 点 => 差额 200 点=¥20 */
            var a=MZ3.read('assets')||{};
            a.accounts=[{id:'ac_z',name:'Z账号'}];
            a.chars=[{id:'cz',name:'Z号',serverId:'sv_z',accountId:'ac_z'}];
            MZ3.write('assets',a);
            MZ3.write('calibs',[{id:'cz_cal',accountId:'ac_z',at:'2020-01-01',points:1000}]);
            MZ3.write('topups',[]); MZ3.write('sessions',[]); MZ3.write('adjusts',[]);
            var cur=MZPoints.balance('ac_z');
            var ok1=MZPoints.addAdjust('ac_z','2026-12-17',cur,800,'抢绿通');
            var adjs=MZPoints.all('adjusts');
            var balAfter=MZPoints.balance('ac_z');  // 加差额后余额必须仍是 calib 的 1000，不受影响
            var okNeg=MZPoints.addAdjust('ac_z','2026-12-17',800,1000,'补录'); // 差额为负不记
            /* 在线拦截：让 cz 上线 */
            var dd=SYPages.load(); dd.pages.forEach(function(pg){pg.charTimers=[];});
            if(!dd.pages.length) dd.pages.push(SYPages.blankPage({serverId:'sv_z'}));
            var p=dd.pages[0]; p.charTimers=[]; SYPages.save(); SYPages.setActive(p.id);
            window.__syTimer.startChar('cz');
            var on=(SYPages.active().charTimers||[]).some(function(t){return t.id==='cz'&&t.start&&!t.end;});
            return {cur:cur,ok1:ok1,n:adjs.length,diff:adjs[0]&&adjs[0].diff,
                    yuan:adjs[0]&&adjs[0].yuan,note:adjs[0]&&adjs[0].note,
                    balAfter:balAfter,okNeg:okNeg,on:on};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _ok = (r and not r.get("err")
               and r.get("cur") == 1000 and r.get("ok1") is True
               and r.get("n") == 1 and r.get("diff") == 200 and r.get("yuan") == 20
               and r.get("note") == '抢绿通' and r.get("balAfter") == 1000
               and r.get("okNeg") is False and r.get("on") is True)
        check("资产 r239：对账差额留痕不参与余额、差额为负不记、账号在线可被判定禁止改",
              _ok, r)

        # 8R5) r241：归档区服单独进折叠面板，默认收起；活跃区服留在主面板
        r = t.ev(r"""(function(){
          try{
            var a=MZ3.read('assets')||{};
            a.servers=[{id:'sv_live',name:'活跃区'},{id:'sv_old',name:'归档区A',archived:true},
                       {id:'sv_old2',name:'归档区B',archived:true}];
            a.chars=[]; a.accounts=[];
            MZ3.write('assets',a);
            var tab=document.querySelector('#tabs button[data-t="assets"]'); if(tab)tab.click();
            window.__assets.render();
            var arch=document.querySelector('#as_body .as-sec[data-sec="archived"]');
            var main=document.querySelector('#as_body .as-sec[data-sec="servers"]');
            var archText=arch?arch.textContent:'';
            var mainText=main?main.textContent:'';
            return {hasArch:!!arch,archCollapsed:arch?arch.classList.contains('collapsed'):false,
                    archHasA:archText.indexOf('归档区A')>=0,archHasB:archText.indexOf('归档区B')>=0,
                    mainHasLive:mainText.indexOf('活跃区')>=0,
                    mainHasOld:mainText.indexOf('归档区A')>=0,
                    mainCount:main?main.querySelector('.cnt').textContent:''};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        _ok = (r and not r.get("err")
               and r.get("hasArch") is True and r.get("archCollapsed") is True
               and r.get("archHasA") and r.get("archHasB")
               and r.get("mainHasLive") and not r.get("mainHasOld")
               and r.get("mainCount") == '（1）')
        check("资产 r241：归档区服进独立折叠面板(默认收起)，活跃区服留主面板",
              _ok, r)

        # 8S) r232：点卡/收支账引用的老角色也算活跃，空机器首次拉取不被墓碑误删
        r = t.ev(r"""(function(){
          try{
            var snap={domains:{
              assets:{chars:[{id:'c_keep1',name:'点卡角色'},{id:'c_keep2',name:'收支角色'},{id:'c_del',name:'真删除'}]},
              sessions:[{id:'s1',charId:'c_keep1',hours:1}],
              ledger:{sales:[{id:'l1',charId:'c_keep2'}],withdrawals:[],misc:[]},
              tombstones:{c_keep1:1,c_keep2:1,c_del:1}
            }};
            var active=window.__mzSync.activeRefIds(snap);
            var tombs=JSON.parse(JSON.stringify(snap.domains.tombstones));
            Object.keys(active).forEach(function(id){ if(tombs[id]) delete tombs[id]; });
            var kept=window.__mzSync.applyTombstones(snap.domains.assets,tombs).chars
                       .map(function(x){return x.id;});
            return {active:Object.keys(active).sort(),kept:kept};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        check("同步 r232：点卡/收支账引用的角色不会被墓碑误删（真删除仍被过滤）",
              r and not r.get("err")
              and r.get("active") == ["c_keep1", "c_keep2"]
              and r.get("kept") == ["c_keep1", "c_keep2"], r)

        # 8T) r233：历史台账只在有旧轮次数据时显示折叠框；方式对比表始终独立可见
        r = t.ev(r"""(function(){
          try{
            var pg=SYPages.active(); if(!pg) return {err:'no active page'};
            var old=pg.ledger||[];
            pg.ledger=[]; SYPages.save(); window.alRender();
            var box=document.getElementById('sy_legacy_detail');
            var hidden=box.style.display==='none';
            var mb=document.getElementById('al_body_method');
            var methodAlways=!!mb && !mb.closest('#sy_legacy_detail');
            pg.ledger=[{id:'legacy_case',start:Date.now()-3600000,end:Date.now(),hours:1,
                        chars:1,n:1,n3:0,njc:1,rate:0}];
            SYPages.save(); window.alRender();
            var shown=box.style.display!=='none', collapsed=!box.open;
            pg.ledger=old; SYPages.save(); window.alRender();
            return {hidden:hidden,shown:shown,collapsed:collapsed,methodAlways:methodAlways};
          }catch(e){ return {err:String(e&&e.stack||e)}; }
        })()""")
        check("布局 r233：无台账不显示折叠框，有台账显示且默认收起；方式对比始终可见",
              r and not r.get("err") and r.get("hidden") and r.get("shown")
              and r.get("collapsed") and r.get("methodAlways"), r)

        # 6) 无 JS 异常
        errs = t.ev("(function(){ try{ return JSON.stringify(window.__errs||[]); }catch(e){ return '[]'; } })()")
        check("无 JS 运行异常", errs in (None, "[]"), errs)

    finally:
        try:
            kill_tree(proc.pid)
        except Exception:
            pass
        srv.shutdown()
        shutil.rmtree(PROF, ignore_errors=True)

    bad = [c for c in checks if not c[1]]
    print()
    print(f"共 {len(checks)} 项，通过 {len(checks) - len(bad)}，失败 {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
