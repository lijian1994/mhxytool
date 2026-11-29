/* ===== MZTodos r171 · 阶段二：你的待办卡片（与 agent 的任务进度页完全隔离） =====
   真相源：mz3:mytodos（同步）；镜像 IndexedDB todos store。
   生成规则：到期重挂 / 卖不动改价 / 登记到期 / 可提现 / 点数不足。
   不弹窗、不抢焦点：只在账号资产页顶部横条显示条数，点开看卡片。 */
(function(){
  var key = 'mytodos';
  window.MZTodos = window.MZTodos || {};
  var API = window.MZTodos;
  function def(){ return { items:[], seq:1 }; }
  function D(){
    var d = MZ3.read(key, null);
    if(!d || typeof d !== 'object' || !Array.isArray(d.items)) d = def();
    return d;
  }
  function save(d){ MZ3.write(key, d); mirror(d); return true; }
  function mirror(d){
    try{
      if(!window.MZIDB || !MZIDB.getAll || !MZIDB.put || !MZIDB.tx) return;
      MZIDB.getAll('todos').then(function(rows){
        var keep = {}, jobs = [];
        (d.items||[]).forEach(function(t){ keep[t.id]=1; jobs.push(MZIDB.put('todos', t)); });
        (rows||[]).forEach(function(old){ if(!keep[old.id]) jobs.push(MZIDB.tx('todos','readwrite',function(s){ s.delete(old.id); })); });
        return Promise.all(jobs);
      }).catch(function(){});
    }catch(e){}
  }
  API.D = D; API.save = save;

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]; }); }
  function n2(x){ x = Number(x)||0; return (Math.round(x*100)/100).toFixed(2); }

  /* ---------- 生成：同一 refType+refId+type 只留一条未完结 ---------- */
  function generate(){
    if(!window.MZCBG) return 0;
    var d = D(), rules = MZCBG.rules();
    var openMap = {};
    d.items.forEach(function(t){
      if(t.status === 'open' || t.status === 'doing') openMap[t.type+'|'+t.refType+'|'+t.refId] = 1;
    });
    var added = 0, changed = false;
    function push(type, refType, refId, title, dueAt, accountId){
      var k = type+'|'+refType+'|'+refId;
      if(openMap[k]) return;
      openMap[k] = 1;
      d.items.push({ id:'td'+Date.now()+Math.floor(Math.random()*1000),
        type:type, title:title, refType:refType, refId:refId,
        dueAt:dueAt || '', accountId:accountId || '',
        status:'open', created:Date.now(), updated:Date.now(), doneAt:0, snoozeUntil:0 });
      added++;
    }

    /* 在售：到期重挂 / 卖不动改价 / 角色登记到期 */
    MZCBG.list().forEach(function(l){
      var info = MZCBG.info(l, rules), st = MZCBG.stateOf(l);
      var name = MZCBG.accName(l.accountId || '') + (l.name ? '-' + l.name : '');
      var left = MZCBG.daysTo(info.expireAt);
      var since = MZCBG.daysSince(l.listedAt);
      if(st === 'registered'){
        var rd = MZCBG.daysTo(info.registerDeadline);
        if(rd !== null && rd <= 14) push('register','listing',l.id,
          name+' 登记考察期满，30天内要寄售上架', info.registerDeadline, l.accountId);
        return;
      }
      if(st === 'sold') return;
      if(st === 'expired' || (left !== null && left <= rules.expireWarn))
        push('relist','listing',l.id, name+' 上架到期，该上号重新挂', info.expireAt, l.accountId);
      /* 已到期只提醒重挂，不再叠加改价（避免同一件两条待办重复打扰） */
      else if(since !== null && since >= rules.repriceDays)
        push('repricing','listing',l.id, name+' 挂了 '+since+' 天没卖，该上号改价', '', l.accountId);
    });

    /* r173：提现/充点不再做待办——账号资产页的「审核中/可提现/点数」列已直接可见 */

    /* 清理历史遗留的 withdraw/point 待办（未完结的移除，避免旧卡片残留） */
    var before = d.items.length;
    d.items = d.items.filter(function(t){ return t.type !== 'withdraw' && t.type !== 'point'; });
    if(d.items.length !== before) changed = true;

    if(added > 0 || changed) save(d);
    render();
    return added;
  }
  API.generate = generate;

  /* ---------- 查询 / 操作 ---------- */
  /* r173：待办只保留该上号三类（到期重挂/卖不动改价/登记寄售），每类独立成卡。 */
  function activeItems(){
    var now = Date.now();
    return D().items.filter(function(t){
      if(t.status !== 'open' && t.status !== 'doing') return false;
      if(t.snoozeUntil && now < t.snoozeUntil) return false;
      return true;
    });
  }
  function count(){ return activeItems().length; }
  API.count = count;
  /* r180：唯一「该上号」口径。侧栏角标 / 倒卖 alert / 资产页待办条都读这里，
     避免三处各算一套、数字对不上。分类只取该上号三类。 */
  function summary(){
    var s = { count:0, relist:0, repricing:0, register:0 };
    activeItems().forEach(function(t){ if(s[t.type] !== undefined) s[t.type]++; });
    s.count = s.relist + s.repricing + s.register;
    return s;
  }
  API.summary = summary;
  function summaryText(){
    var s = summary();
    return '该上号 ' + s.count + '：重挂 ' + s.relist + ' · 改价 ' + s.repricing + ' · 寄售 ' + s.register;
  }
  API.summaryText = summaryText;
  function byAccount(accountId){
    return D().items.filter(function(t){
      return (t.status === 'open' || t.status === 'doing') && t.accountId === accountId;
    });
  }
  API.byAccount = byAccount;
  function act(id, status){
    var d = D(), now = Date.now();
    d.items.forEach(function(t){
      if(t.id !== id) return;
      t.status = status; t.updated = now;
      if(status === 'done') t.doneAt = now;
      if(status === 'snoozed') t.snoozeUntil = now + (t.snoozeUntil && t.snoozeUntil > now ? 7 : 1) * 86400000;
    });
    save(d); render(); return true;
  }
  API.act = act;
  function clearDone(){
    var d = D(); d.items = d.items.filter(function(t){ return t.status !== 'done'; });
    save(d); render();
  }
  API.clearDone = clearDone;

  /* ---------- 卡片渲染：账号资产页顶部 ---------- */
  /* r173：三类各自独立成卡，不再把不同分类挤在一张卡里 */
  var CATS = [
    { type:'relist',    label:'到期重挂', hint:'上架到期，上号重新挂' },
    { type:'repricing', label:'卖不动改价', hint:'挂满阈值没成交，上号调价' },
    { type:'register',  label:'登记寄售', hint:'角色登记满，30天内上号寄售' }
  ];
  function render(){
    var bar = document.getElementById('as_todo_bar');
    if(!bar) return;
    var n = count();
    var d = D();
    var open = d.items.filter(function(t){ return t.status === 'open' || t.status === 'doing'; })
      .sort(function(a,b){ return String(a.dueAt||'9999').localeCompare(String(b.dueAt||'9999')); });
    var head = '<div class="td-head" id="td_head">'
      + '<b class="'+(n>0?'hot':'')+'">'+(n>0 ? '⚠ '+summaryText() : '✓ 暂无该上号事项')+'</b>'
      + '<span class="hint">点这里展开 · 提现/审核/点数看下方账号列表 · 不弹窗不打扰游戏</span>'
      + '<span class="sp"></span>'
      + (open.length ? '<button data-td="toggle">展开</button>' : '')
      + '</div>';
    function itemHtml(t){
      var snoozed = t.snoozeUntil && Date.now() < t.snoozeUntil;
      return '<div class="td-item '+(snoozed?'snoozed':'')+'">'
        + '<div class="td-item-body"><b>'+esc(t.title)+'</b>'
        + (t.dueAt ? '<div class="sub">期限 '+esc(t.dueAt)+'</div>' : '')
        + (snoozed ? '<div class="sub">已稍后，'+esc(new Date(t.snoozeUntil).toLocaleDateString('zh-CN'))+' 后再提醒</div>' : '')
        + '</div>'
        + '<div class="td-op">'
        + '<button data-td="go" data-id="'+t.id+'" data-ref="'+t.refType+'" data-refid="'+esc(t.refId)+'">去看</button>'
        + '<button data-td="snooze" data-id="'+t.id+'">稍后</button>'
        + '<button data-td="done" data-id="'+t.id+'">完成</button>'
        + '</div></div>';
    }
    var cats = CATS.map(function(c){
      var list = open.filter(function(t){ return t.type === c.type; });
      if(!list.length) return '';
      return '<div class="td-cat '+c.type+'">'
        + '<div class="td-cat-hd"><b>'+c.label+'</b><span class="cnt">'+list.length+'</span>'
        + '<span class="hint">'+c.hint+'</span></div>'
        + '<div class="td-cat-body">'+list.map(itemHtml).join('')+'</div>'
        + '</div>';
    }).join('');
    var unknown = open.filter(function(t){
      return !CATS.some(function(c){ return c.type === t.type; });
    });
    if(unknown.length){
      cats += '<div class="td-cat other"><div class="td-cat-hd"><b>其他</b><span class="cnt">'+unknown.length+'</span></div>'
        + '<div class="td-cat-body">'+unknown.map(itemHtml).join('')+'</div></div>';
    }
    var cards = '<div class="td-cards" id="td_cards" style="display:none">'
      + (open.length ? cats : '<div class="td-empty">没有待办。登记在售、上架到期或卖不动时会自动出现在这里。</div>')
      + '<div class="td-foot"><button data-td="clearDone">清除已完成</button><button data-td="regen">重新检查</button></div>'
      + '</div>';
    bar.innerHTML = head + cards;
    /* r179：卡片刷新后同步侧栏角标，避免完成/稍后后数字滞后 */
    try{ if(window.MZRules && MZRules.badge) MZRules.badge(); }catch(e){}
    /* r180：同步倒卖页 alert，保证三处数字实时一致 */
    try{ if(window.MZCBG && MZCBG.renderAlert) MZCBG.renderAlert(); }catch(e){}
  }
  API.render = render;

  function bind(){
    var bar = document.getElementById('as_todo_bar');
    if(!bar || bar.__bound) return;
    bar.__bound = true;
    bar.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-td]') : null;
      if(!b){
        if(e.target && e.target.closest && e.target.closest('#td_head')){
          var c = document.getElementById('td_cards');
          if(c) c.style.display = c.style.display === 'none' ? '' : 'none';
        }
        return;
      }
      var op = b.getAttribute('data-td'), id = b.getAttribute('data-id');
      if(op === 'toggle'){
        var box = document.getElementById('td_cards');
        if(box) box.style.display = box.style.display === 'none' ? '' : 'none';
      } else if(op === 'done') act(id, 'done');
      else if(op === 'snooze') act(id, 'snoozed');
      else if(op === 'go'){
        var rt = b.getAttribute('data-ref'), rid = b.getAttribute('data-refid');
        if(rt === 'listing' && window.MZCBG) window.MZCBG.openForm(rid);
        else if(window.showTab) window.showTab('assets');
      }
      else if(op === 'clearDone') clearDone();
      else if(op === 'regen'){ generate(); render(); }
    });
  }
  function init(){ bind(); generate(); render(); }
  API.init = init;
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function(){ setTimeout(init, 30); });
  else setTimeout(init, 30);
})();
