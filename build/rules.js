/* ===== MZRules r179 · 阶段四：规则补算桥（不弹窗、不抢焦点） =====
   C# 宿主每 60 秒发 RM|CHECK；这里重算待办、刷新侧栏角标、写 reminders 日志。
   规则判定仍在 MZTodos；本文件只做宿主桥与提醒记录。 */
(function(){
  window.MZRules = window.MZRules || {};
  var API = window.MZRules;

  function host(){ return (window.chrome && window.chrome.webview) ? window.chrome.webview : null; }
  function send(msg){ try { var h = host(); if(h) h.postMessage(msg); } catch(e){} }

  /* r180：唯一口径在 MZTodos.summary。这里只做委托，不再自己遍历一套，
     保证侧栏角标与资产页待办条、倒卖 alert 三处数字一致。 */
  function summary(){
    try{ if(window.MZTodos && MZTodos.summary) return MZTodos.summary(); }catch(e){}
    return { count:0, relist:0, repricing:0, register:0 };
  }
  API.summary = summary;

  /* 侧栏「藏宝阁倒卖」小角标：沿用现有红/金配色，不改布局 */
  function badge(){
    var btn = document.querySelector('#tabs button[data-t="daomai"]');
    if(!btn) return;
    var old = btn.querySelector('.td-badge');
    if(old && old.parentNode) old.parentNode.removeChild(old);
    var s = summary();
    if(s.count <= 0) return;
    var b = document.createElement('span');
    b.className = 'td-badge';
    b.textContent = String(s.count);
    b.title = '该上号 ' + s.count + '：重挂 ' + s.relist + ' · 改价 ' + s.repricing + ' · 寄售 ' + s.register;
    btn.appendChild(b);
  }
  API.badge = badge;

  /* 只在状态真的变化时记一条，避免 60 秒一条把日志刷爆 */
  function logChange(s, added){
    if(!s.count && !added) return;
    var sig = [s.relist, s.repricing, s.register].join('/');
    var meta = {};
    try{ meta = MZ3.read('meta', {}) || {}; }catch(e){}
    if(meta.ruleSig === sig && !added) return;
    try{
      MZ3.patch('meta', function(m){
        m = m || {}; m.ruleSig = sig; m.ruleSigAt = Date.now(); return m;
      });
    }catch(e){}
    var detail = '重挂' + s.relist + ' 改价' + s.repricing + ' 登记' + s.register;
    try{
      if(window.MZIDB && MZIDB.put){
        MZIDB.put('reminders', {
          at: Date.now(), type: 'rules', sig: sig, count: s.count,
          added: added || 0, detail: detail
        }).catch(function(){});
      }
    }catch(e){}
    send('RM|LOG|' + detail + '|' + s.count + '|' + (added || 0));
  }

  function check(reason){
    var added = 0;
    try{
      if(window.MZTodos && MZTodos.generate) added = MZTodos.generate() || 0;
    }catch(e){}
    var s = summary();
    badge();
    /* r180：定时补算后同步倒卖页 alert，三处口径实时一致 */
    try{ if(window.MZCBG && MZCBG.renderAlert) MZCBG.renderAlert(); }catch(e){}
    logChange(s, added);
    send('RM|ACK|' + (reason || 'manual') + '|' + s.count);
    return s;
  }
  API.check = check;

  var h = host();
  if(h){
    h.addEventListener('message', function(ev){
      var d = ev && ev.data;
      if(typeof d === 'string' && d.indexOf('RM|CHECK') === 0) check('host');
    });
  }

  function boot(){ badge(); }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function(){ setTimeout(boot, 60); });
  else setTimeout(boot, 60);
})();
