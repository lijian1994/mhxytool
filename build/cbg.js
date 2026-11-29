/* ===== MZCBG r171 · 阶段二：藏宝阁倒卖总览面板 =====
   真相源：localStorage 域 mz3:cbg（同步 UI 渲染）；镜像到 IndexedDB 专用 store cbgListings。
   规则按用户实操：角色 登记14天→30天寄售→上架14天；装备宠公示96h；礼盒材料6h；全类型上架14天自动下架。
   费率：信息费=额×5%封顶1000(角色最低60)；跨服买方8%+150(300~2000)。零联网。 */
(function(){
  var key = 'cbg';
  window.MZCBG = window.MZCBG || {};
  var API = window.MZCBG;

  var KINDS = {
    char:     { label:'角色',      pub:0  },
    equip:    { label:'装备',      pub:96 },
    pet:      { label:'召唤兽',    pub:96 },
    gift:     { label:'礼盒/礼币', pub:6  },
    material: { label:'材料',      pub:6  },
    coin:     { label:'游戏币',    pub:0  }
  };
  API.KINDS = KINDS;

  function defRules(){ return { repriceDays:7, expireWarn:3, pointMin:500, feeRate:0.05, feeCap:1000, charMin:60, crossRate:0.08, crossAdd:150 }; }
  function def(){ return { listings:[], seq:1, rules:defRules() }; }
  function D(){
    var d = MZ3.read(key, null);
    if(!d || typeof d !== 'object' || !Array.isArray(d.listings)) d = def();
    if(!d.rules) d.rules = defRules();
    var r = defRules();
    Object.keys(r).forEach(function(k){ if(d.rules[k] === undefined) d.rules[k] = r[k]; });
    return d;
  }
  function save(d){
    MZ3.write(key, d);
    mirror(d);
    return true;
  }
  API.D = D; API.save = save;
  API.rules = function(){ return D().rules; };
  API.setRules = function(patch){
    var d = D();
    Object.keys(patch || {}).forEach(function(k){ if(patch[k] !== undefined && !isNaN(Number(patch[k]))) d.rules[k] = Number(patch[k]); });
    save(d);
    if(window.MZTodos && MZTodos.generate) MZTodos.generate();
    render();
    return d.rules;
  };

  /* 镜像到 IndexedDB 专用 store（失败静默，不影响同步 UI） */
  function mirror(d){
    try{
      if(!window.MZIDB || !MZIDB.getAll || !MZIDB.put || !MZIDB.tx) return;
      MZIDB.getAll('cbgListings').then(function(rows){
        var keep = {}, jobs = [];
        (d.listings || []).forEach(function(l){ keep[l.id] = 1; jobs.push(MZIDB.put('cbgListings', l)); });
        (rows || []).forEach(function(old){ if(!keep[old.id]) jobs.push(MZIDB.tx('cbgListings','readwrite',function(s){ s.delete(old.id); })); });
        return Promise.all(jobs);
      }).catch(function(){});
    }catch(e){}
  }
  API.mirror = mirror;

  /* ---------- 日期工具 ---------- */
  function ymd(ms){ var d = new Date(ms); return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2); }
  function parseYmd(s){ var m = String(s||'').match(/^(\d{4})-(\d{1,2})-(\d{1,2})/); return m ? new Date(+m[1], +m[2]-1, +m[3]).getTime() : 0; }
  function addDays(s, n){ var t = parseYmd(s); return t ? ymd(t + n*86400000) : ''; }
  function today(){ return ymd(Date.now()); }
  function daysTo(s){ var t = parseYmd(s); return t ? Math.ceil((t - new Date().getTime()) / 86400000) : null; }
  function daysSince(s){ var t = parseYmd(s); return t ? Math.floor((new Date().getTime() - t) / 86400000) : null; }
  API.ymd = ymd; API.today = today; API.addDays = addDays; API.daysTo = daysTo; API.daysSince = daysSince;

  /* ---------- 单据计算 ---------- */
  function info(l, rules){
    rules = rules || D().rules;
    var k = KINDS[l.kind] || KINDS.material;
    var price = Number(l.listPrice) || 0, cost = Number(l.cost) || 0;
    var fee = Math.min(price * (rules.feeRate), rules.feeCap);
    if(l.kind === 'char' && fee < rules.charMin) fee = rules.charMin;
    var cross = Math.max(300, Math.min(price * rules.crossRate + rules.crossAdd, 2000));
    var pubH = (l.publicHours !== undefined && l.publicHours !== '') ? Number(l.publicHours) : k.pub;
    var days = Number(l.listedDays) || 14;
    return {
      kindLabel: k.label, pub: pubH, fee: fee, cross: cross,
      net: price - fee - cost,
      publicEnd: (pubH > 0 && l.listedAt) ? addDays(l.listedAt, Math.ceil(pubH/24)) : '',
      expireAt: l.listedAt ? addDays(l.listedAt, days) : '',
      registerDeadline: (l.kind === 'char' && l.registerAt) ? addDays(l.registerAt, 44) : ''
    };
  }
  API.info = info;

  function stateOf(l){
    if(l.soldAt) return 'sold';
    if(l.status === 'registered') return 'registered';
    var i = info(l), left = daysTo(i.expireAt);
    return (left !== null && left < 0) ? 'expired' : 'listed';
  }
  API.stateOf = stateOf;

  /* ---------- CRUD ---------- */
  function add(rec){
    var d = D();
    rec = rec || {};
    var kind = KINDS[rec.kind] ? rec.kind : 'material';
    var item = {
      id: 'cbg' + Date.now() + Math.floor(Math.random()*1000),
      charId: rec.charId || '', accountId: rec.accountId || '', serverId: rec.serverId || '',
      kind: kind, name: String(rec.name || '').slice(0, 40),
      publicHours: (rec.publicHours !== undefined && rec.publicHours !== '') ? Number(rec.publicHours) : KINDS[kind].pub,
      listedAt: rec.listedAt || today(), listedDays: Number(rec.listedDays) || 14,
      registerAt: rec.registerAt || '',
      targetPrice: Number(rec.targetPrice) || 0,
      listPrice: Number(rec.listPrice) || 0, cost: Number(rec.cost) || 0,
      status: rec.status || 'listed', soldAt: '', note: String(rec.note || '').slice(0, 80)
    };
    d.listings.push(item); save(d);
    if(window.MZTodos && MZTodos.generate) MZTodos.generate();
    render(); return item;
  }
  function update(id, patch){
    var d = D(), found = null;
    d.listings.forEach(function(l){ if(l.id === id){ Object.keys(patch||{}).forEach(function(k){ l[k] = patch[k]; }); found = l; } });
    if(found) save(d);
    if(window.MZTodos && MZTodos.generate) MZTodos.generate();
    render(); return found;
  }
  function del(id){
    var d = D(); d.listings = d.listings.filter(function(l){ return l.id !== id; }); save(d);
    if(window.MZTodos && MZTodos.generate) MZTodos.generate();
    render();
  }
  API.add = add; API.update = update; API.del = del;
  API.get = function(id){ return D().listings.filter(function(l){ return l.id === id; })[0] || null; };
  API.list = function(){ return D().listings.slice(); };

  /* ---------- 资产基础数据（共用 servers/accounts/chars） ---------- */
  function assets(){ try{ return (window.__assets && window.__assets.D) ? window.__assets.D() : (MZ3.read('assets') || {}); }catch(e){ return MZ3.read('assets') || {}; } }
  function accName(id){ var a = (assets().accounts||[]).filter(function(x){ return x.id === id; })[0]; return a ? a.name : '未绑账号'; }
  function charName(id){ var c = (assets().chars||[]).filter(function(x){ return x.id === id; })[0]; return c ? c.name : ''; }
  function accOfChar(cid){ var c = (assets().chars||[]).filter(function(x){ return x.id === cid; })[0]; return c ? c.accountId : ''; }
  function charOf(id){ return (assets().chars||[]).filter(function(x){ return x.id === id; })[0] || null; }
  /* r191：挂单区服优先用登记时显式存的 serverId；老数据没存才回退角色反查。
     这样从哪张区服卡登记就归哪个区，不会被跨区角色串到别的卡。 */
  function serverOfListing(l){
    var sid = l && l.serverId;
    if(!sid){ var c = l && l.charId ? charOf(l.charId) : null; sid = c ? c.serverId : ''; }
    if(!sid) return { id:'__none__', name:'未分区服' };
    var sv = (assets().servers||[]).filter(function(x){ return x.id === sid; })[0];
    return { id:sid, name: sv ? sv.name : '未知区服' };
  }
  function collapsed(){ try{ return (MZ3.read('ui') || {}).cbgCollapsed || {}; }catch(e){ return {}; } }
  function setCollapsed(id, on){
    var u = {}; try{ u = MZ3.read('ui') || {}; }catch(e){}
    u.cbgCollapsed = u.cbgCollapsed || {};
    if(on) u.cbgCollapsed[id] = 1; else delete u.cbgCollapsed[id];
    try{ MZ3.write('ui', u); }catch(e){}
  }
  API.accName = accName; API.charName = charName; API.serverOfListing = serverOfListing;
  API.resolveRef = function(rec){
    if(rec.charId){ return { accountId: rec.accountId || accOfChar(rec.charId), charName: charName(rec.charId) }; }
    return { accountId: rec.accountId || '', charName: '' };
  };

  /* ---------- 账号维度汇总 ---------- */
  function summary(){
    var d = D(), s = { total:0, listed:0, expiring:0, expired:0, repricing:0, registered:0, sold:0, gross:0, net:0, accounts:{} };
    var warn = d.rules.expireWarn, rp = d.rules.repriceDays;
    d.listings.forEach(function(l){
      var st = stateOf(l), i = info(l, d.rules), left = daysTo(i.expireAt), since = daysSince(l.listedAt);
      s.total++; s.gross += Number(l.listPrice)||0; s.net += i.net;
      if(st === 'registered') s.registered++;
      else if(st === 'sold') s.sold++;
      else if(st === 'expired') s.expired++;
      else {
        s.listed++;
        if(left !== null && left <= warn) s.expiring++;
        if(since !== null && since >= rp) s.repricing++;
      }
      var a = l.accountId || accOfChar(l.charId) || '未绑';
      var o = s.accounts[a] || (s.accounts[a] = { listed:0, expiring:0, repricing:0, net:0 });
      if(st === 'listed'){ o.listed++; if(left !== null && left <= warn) o.expiring++; if(since !== null && since >= rp) o.repricing++; }
      o.net += i.net;
    });
    return s;
  }
  API.summary = summary;

  /* ---------- 面板渲染 ---------- */
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]; }); }
  function n2(x){ x = Number(x)||0; return (Math.round(x*100)/100).toFixed(2); }
  function badge(l, rules){
    var st = stateOf(l), i = info(l, rules), left = daysTo(i.expireAt), since = daysSince(l.listedAt);
    if(st === 'registered'){
      var rd = daysTo(i.registerDeadline);
      return '<span class="cbg-badge reg">登记中' + (rd !== null ? ' · 剩 '+rd+'天寄售' : '') + '</span>';
    }
    if(st === 'sold') return '<span class="cbg-badge done">已成交</span>';
    if(st === 'expired') return '<span class="cbg-badge hot">已到期·该重挂</span>';
    if(left !== null && left <= rules.expireWarn) return '<span class="cbg-badge hot">剩 ' + Math.max(0,left) + ' 天·该上号</span>';
    if(since !== null && since >= rules.repriceDays) return '<span class="cbg-badge warn">挂了 '+since+' 天·该改价</span>';
    return '<span class="cbg-badge ok">在售 · 剩 ' + (left===null?'—':left) + ' 天</span>';
  }

  /* r180：alert 与侧栏角标、资产页待办条统一读 MZTodos 唯一口径。
     不再用 MZCBG.summary() 自算一套（那套含"登记中"，且已完成的也算）。 */
  function todoSummary(){
    try{ if(window.MZTodos && MZTodos.summary) return MZTodos.summary(); }catch(e){}
    return { count:0, relist:0, repricing:0, register:0 };
  }
  function todoText(){
    try{ if(window.MZTodos && MZTodos.summaryText) return MZTodos.summaryText(); }catch(e){}
    return '该上号 0：重挂 0 · 改价 0 · 寄售 0';
  }
  /* r180：alert 单独渲染，MZTodos 待办变化后可由外部主动刷新，
     避免"角标=1、alert=暂无"的口径滞后。 */
  function renderAlert(){
    var alert = document.getElementById('cbg_alert');
    if(!alert) return;
    var ts = todoSummary();
    if(ts.count > 0){
      alert.className = 'cbg-alert on';
      alert.innerHTML = '<b>⚠ ' + todoText() + '</b>'
        + '<span class="sp"></span>'
        + '<button class="btn gray" data-op="gotodo" style="padding:3px 9px;font-size:11.5px">看明细</button>';
    }else{
      alert.className = 'cbg-alert'; alert.innerHTML = '<b>✓ 暂无该上号事项</b>';
    }
  }
  API.renderAlert = renderAlert;

  function render(){
    var body = document.getElementById('cbg_body');
    if(!body) return;
    var d = D(), rules = d.rules, s = summary();
    var sumEl = document.getElementById('cbg_sum');
    /* r180 补全：总览条按方案承诺改为「在售 N · 该上号 N · 净利合计 ¥X」，
       该上号取唯一口径，净利合计仍是本来的账面净利。 */
    if(sumEl) sumEl.textContent = '在售 ' + s.listed + ' · 该上号 ' + todoSummary().count + ' · 净利合计 ¥' + n2(s.net);
    renderAlert();

    var list = d.listings.slice();
    var ad = assets();
    /* r191-fix：区服→角色骨架来自资产（区服展示角色），无挂单也常显；挂单只是挂在角色下的数据。
       账号不参与分组，只作角色卡上的信息显示。 */
    var bySrv = {};
    /* 先铺骨架：全部区服 + 每区服下全部角色（哪怕还没挂单） */
    (ad.servers || []).forEach(function(sv){
      bySrv[sv.id] = { id:sv.id, name:sv.name, rows:[], charMap:{} };
    });
    (ad.chars || []).forEach(function(c){
      var sid = c.serverId || '__none__';
      var g = bySrv[sid] || (bySrv[sid] = { id:sid, name:sid === '__none__' ? '未分区服' : (srvName(sid) || '未知区服'), rows:[], charMap:{} });
      g.charMap[c.id] = { obj:c, rows:[] };
    });
    /* 再把挂单挂到角色下；无角色挂单归 '__none__' 虚拟角色卡 */
    list.forEach(function(l){
      var sv = serverOfListing(l);
      var g = bySrv[sv.id] || (bySrv[sv.id] = { id:sv.id, name:sv.name, rows:[], charMap:{} });
      g.rows.push(l);
      var cid = l.charId || '__none__';
      var cg = g.charMap[cid] || (g.charMap[cid] = { obj:(cid === '__none__' ? null : charOf(cid)), rows:[] });
      cg.rows.push(l);
    });
    /* 区服顺序：按 assets.servers 原序，未分区服放最后 */
    var srvOrder = (ad.servers||[]).map(function(x){ return x.id; });
    var groups = Object.keys(bySrv).sort(function(a,b){
      if(a === '__none__') return 1;
      if(b === '__none__') return -1;
      var ia = srvOrder.indexOf(a), ib = srvOrder.indexOf(b);
      if(ia !== ib) return (ia<0?999:ia) - (ib<0?999:ib);
      return String(bySrv[a].name).localeCompare(String(bySrv[b].name), 'zh');
    }).map(function(k){ return bySrv[k]; });

    var collapsedMap = collapsed();
    var html = groups.map(function(g){
      var gListed=0, gNet=0, gTodo=0;
      g.rows.forEach(function(l){
        var st = stateOf(l), i = info(l, rules);
        gNet += i.net;
        if(st === 'listed'){
          gListed++;
          var left = daysTo(i.expireAt), since = daysSince(l.listedAt);
          if((left!==null && left<=rules.expireWarn) || (since!==null && since>=rules.repriceDays)) gTodo++;
        } else if(st === 'registered') gTodo++;
      });
      var keySrv = 'srv:' + g.id;
      var off = collapsedMap[keySrv] ? ' collapsed' : '';
      /* r191-fix：区内按角色聚合。角色来自资产骨架（含无挂单角色），挂单挂在角色下；
         账号只作信息显示不参与分组。 */
      var byChar = {};
      Object.keys(g.charMap).forEach(function(cid){ byChar[cid] = g.charMap[cid].rows; });
      var charIds = Object.keys(byChar).sort(function(a,b){
        if(a === '__none__') return 1;
        if(b === '__none__') return -1;
        return String(charName(a)).localeCompare(String(charName(b)), 'zh');
      });
      var accHtml = charIds.map(function(cid){
        var rows = byChar[cid];
        var cObj = g.charMap[cid].obj;
        var accObj = cObj ? (ad.accounts||[]).filter(function(x){ return x.id === cObj.accountId; })[0] : null;
        var charLabel = cObj ? cObj.name : '未绑角色';
        var net = rows.reduce(function(s2,l){ return s2 + info(l, rules).net; }, 0);
        /* r180：常显四列（物品/状态/净利/操作），成本/信息费/角色/期限收进「▾ 明细」，
           数据一条不丢，只是默认折起，让"该不该上号、赚了多少"一眼可见。 */
        var tbl = rows.length ? '<table class="cbg-tab"><thead><tr>'
          + '<th>物品</th><th>状态</th><th class="r">净利</th><th style="width:96px">操作</th></tr></thead><tbody>'
          + rows.map(function(l){
              var i = info(l, rules);
              var det = '<div class="cbg-det">挂牌 ¥'+n2(l.listPrice)+' · 成本 ¥'+n2(l.cost)+' · 信息费 ¥'+n2(i.fee)
                + ' · 账号 '+esc(accObj ? accObj.name : '—');
              if(l.kind === 'char' && l.registerAt) det += '<br>登记 '+esc(l.registerAt)+' · 寄售死线 '+esc(i.registerDeadline);
              if(i.publicEnd) det += '<br>公示 '+l.publicHours+'h → '+esc(i.publicEnd);
              if(l.note) det += '<br>'+esc(l.note);
              det += '</div>';
              return '<tr>'
                + '<td><b>' + esc(i.kindLabel) + '</b> <span class="nm">' + esc(l.name || '—') + '</span>'
                  + '<details class="cbg-detbox"><summary>▾ 明细</summary>'+det+'</details>'
                + '</td>'
                + '<td>'+badge(l, rules)+'</td>'
                + '<td class="r '+(i.net>=0?'gain':'loss')+'">'+(i.net>=0?'+':'')+'¥'+n2(i.net)+'</td>'
                + '<td><div class="op">'
                + (l.soldAt ? '' : '<button data-op="sold" data-id="'+l.id+'">成交</button>')
                + '<button data-op="edit" data-id="'+l.id+'">改</button>'
                + '<button class="del" data-op="del" data-id="'+l.id+'">删</button>'
                + '</div></td></tr>';
            }).join('') + '</tbody></table>'
          : '<div class="cbg-empty">这个角色还没有在售登记。</div>';
        var head = '<div class="cbg-acc-hd"><b>'+esc(charLabel)+'</b>'
          + '<span class="meta">' + (accObj ? '账号 '+esc(accObj.name) : '未绑账号')
          + ' · 在售 '+rows.length+' · 净利 <span class="'+(net>=0?'gain':'loss')+'">¥'+n2(net)+'</span></span>'
          + '<span class="sp"></span>'
          + (cObj ? '<button data-op="quick" data-char="'+cid+'">+ 登记在售</button>' : '')
          + '</div>';
        return '<div class="cbg-acc">' + head + tbl + '</div>';
      }).join('');
      if(!accHtml) accHtml = '<div class="cbg-empty">这个区服还没有角色。去「账号资产」在该区服下建角色。</div>';

      /* 区服卡头：区服名 / 在售数 / 净利 / 该上号；整卡可折叠 */
      var srvHead = '<div class="cbg-srv-hd" data-toggle="'+keySrv+'">'
        + '<span class="caret">▾</span><b>'+esc(g.name)+'</b>'
        + '<span class="meta">在售 '+gListed+' · 净利 <span class="'+(gNet>=0?'gain':'loss')+'">¥'+n2(gNet)+'</span>'
        + (gTodo>0 ? ' · <span class="hot">该上号 '+gTodo+'</span>' : '')+'</span>'
        + '</div>';
      return '<div class="cbg-srv'+off+'" data-srv="'+g.id+'">' + srvHead
        + '<div class="cbg-srv-body">' + accHtml + '</div></div>';
    }).join('');

    body.innerHTML = html || '<div class="cbg-empty">还没有区服和角色。先去「账号资产」建区服、再建角色，然后点角色卡的「+ 登记在售」或右上「+ 快速登记」。</div>';
  }
  API.render = render;

  /* ---------- 表单弹窗 ---------- */
  function srvName(id){ var sv = (assets().servers||[]).filter(function(x){ return x.id === id; })[0]; return sv ? sv.name : ''; }
  function charOptions(sel){
    /* r190：登记主体是角色。下拉列出全部角色，按区服+账号标注，选中即推导账号和区服。 */
    var cs = (assets().chars || []).slice().sort(function(a,b){
      var sa = srvName(a.serverId), sb = srvName(b.serverId);
      if(sa !== sb) return sa.localeCompare(sb, 'zh');
      return String(a.name).localeCompare(String(b.name), 'zh');
    });
    return '<option value="">— 选角色 —</option>' + cs.map(function(c){
      return '<option value="'+esc(c.id)+'"'+(c.id===sel?' selected':'')+'>'+esc(c.name)
        + '（'+esc(srvName(c.serverId) || c.serverId || '未分区服')+' / '+esc(accName(c.accountId))+'）</option>';
    }).join('');
  }
  function openForm(id, presetChar){
    var l = id ? get(id) : null;
    /* r190：挂单登记在角色下。从角色卡进来锁角色；顶部快速登记选角色。
       账号和区服都由角色推导，弹窗里不给选，避免业务口径混乱。 */
    var lockChar = presetChar || (l ? l.charId : '') || '';
    var initC = lockChar ? charOf(lockChar) : null;
    var charField = lockChar
      ? '<div class="f"><label>角色</label><span class="cbg-lock-acc">'+esc(charName(lockChar))+'</span>'
        + '<input type="hidden" id="cf_char" value="'+esc(lockChar)+'"><span class="hint">已锁定：登记在该角色下，账号和区服自动带出</span></div>'
      : '<div class="f"><label>角色</label><select id="cf_char">'+charOptions(l?l.charId:'')+'</select><span class="hint">先选角色，账号和区服自动带出</span></div>';
    var html = '<div class="cbg-form">'
      + charField
      + '<div class="f"><label>账号</label><span id="cf_acc_show" class="cbg-lock-acc">'+(initC?esc(accName(initC.accountId)):'—')+'</span>'
        + '<input type="hidden" id="cf_acc" value="'+esc(initC?initC.accountId:'')+'"><span class="hint">由角色自动带出，不可改</span></div>'
      + '<div class="f"><label>区服</label><span id="cf_srv_show" class="cbg-lock-acc">'+(initC?esc(srvName(initC.serverId)):'—')+'</span>'
        + '<input type="hidden" id="cf_srv" value="'+esc(initC?initC.serverId:'')+'"><span class="hint">由角色自动带出，不可改</span></div>'
      + '<div class="f"><label>类型</label><select id="cf_kind">'+Object.keys(KINDS).map(function(k){
          return '<option value="'+k+'"'+((l&&l.kind===k)||(!l&&k==='equip')?' selected':'')+'>'+KINDS[k].label+'</option>'; }).join('')+'</select>'
      + '<label style="width:auto;margin-left:8px">公示(h)</label><input id="cf_pub" type="number" min="0" step="1" style="width:72px" value="'+(l?l.publicHours:96)+'"><span class="hint">装备宠96/材料6/角色币0</span></div>'
      + '<div class="f"><label>名称</label><input id="cf_name" placeholder="例：龙卷风套 / 染色角色" value="'+esc(l?l.name:'')+'"></div>'
      + '<div class="f"><label>上架日</label><input id="cf_listed" type="date" value="'+(l?l.listedAt:today())+'">'
      + '<label style="width:auto;margin-left:8px">天数</label><input id="cf_days" type="number" min="1" step="1" style="width:64px" value="'+(l?l.listedDays:14)+'"><span class="hint">14天自动下架</span></div>'
      + '<div class="f" id="cf_reg_row"><label>登记日</label><input id="cf_reg" type="date" value="'+esc(l?l.registerAt:'')+'"><span class="hint">仅角色：登记+14天考察，30天内寄售</span></div>'
      + '<div class="f"><label>目标价</label><input id="cf_target" type="number" min="0" step="0.01" value="'+(l?l.targetPrice:'')+'">'
      + '<label style="width:auto;margin-left:8px">挂牌价</label><input id="cf_price" type="number" min="0" step="0.01" value="'+(l?l.listPrice:'')+'">'
      + '<label style="width:auto;margin-left:8px">成本</label><input id="cf_cost" type="number" min="0" step="0.01" value="'+(l?l.cost:'')+'"></div>'
      + '<div class="f"><label>备注</label><input id="cf_note" value="'+esc(l?l.note:'')+'" placeholder="选填"></div>'
      + '</div>';
    askModal(l?'改在售登记':'快速登记在售', html, function(){
      var kind = document.getElementById('cf_kind').value;
      var rec = {
        accountId: document.getElementById('cf_acc').value,
        charId: document.getElementById('cf_char').value,
        serverId: document.getElementById('cf_srv').value,
        kind: kind, name: document.getElementById('cf_name').value.trim(),
        publicHours: document.getElementById('cf_pub').value,
        listedAt: document.getElementById('cf_listed').value || today(),
        listedDays: document.getElementById('cf_days').value,
        registerAt: kind === 'char' ? document.getElementById('cf_reg').value : '',
        targetPrice: document.getElementById('cf_target').value,
        listPrice: document.getElementById('cf_price').value,
        cost: document.getElementById('cf_cost').value,
        note: document.getElementById('cf_note').value.trim()
      };
      if(!rec.charId){ modalMsg('请先选角色'); return false; }
      if(!(Number(rec.listPrice) > 0)){ modalMsg('挂牌价要大于 0'); return false; }
      if(l) update(l.id, rec); else add(rec);
      return true;
    });
    var kEl = document.getElementById('cf_kind');
    if(kEl) kEl.addEventListener('change', function(){
      var pub = document.getElementById('cf_pub'); if(pub) pub.value = KINDS[kEl.value].pub;
      var row = document.getElementById('cf_reg_row'); if(row) row.style.display = kEl.value==='char' ? '' : 'none';
    });
    if(kEl) kEl.dispatchEvent(new Event('change'));
    var chEl = document.getElementById('cf_char');
    /* r190：选角色即带出账号+区服（隐藏字段+可见文本同步）。从角色卡进来已锁定，无需联动。 */
    function syncChar(){
      var c = chEl && chEl.value ? charOf(chEl.value) : null;
      var a = document.getElementById('cf_acc'), sf = document.getElementById('cf_srv');
      var as = document.getElementById('cf_acc_show'), ss = document.getElementById('cf_srv_show');
      if(a) a.value = c ? (c.accountId||'') : '';
      if(sf) sf.value = c ? (c.serverId||'') : '';
      if(as) as.textContent = c ? accName(c.accountId) : '—';
      if(ss) ss.textContent = c ? (srvName(c.serverId)||c.serverId||'—') : '—';
    }
    if(chEl && !lockChar) chEl.addEventListener('change', syncChar);
    syncChar();
  }
  API.openForm = openForm;

  function openBatch(){
    var html = '<div class="cbg-form">'
      + '<div class="cbg-note">每行一件，用竖线或 Tab 分隔：<br><b>账号|角色名|类型|名称|上架日|天数|挂牌价|成本</b><br>'
      + '类型可写：角色/装备/召唤兽/礼盒/材料/游戏币。上架日留空=今天，天数留空=14。直接从 Excel 复制粘贴即可。</div>'
      + '<textarea id="cf_batch" rows="9" placeholder="示例：\n老王|龙卷风|装备|龙卷风套|2026-11-20|14|500|420\n老王||游戏币|梦幻币|2026-11-25|14|300|0"></textarea>'
      + '<div class="cbg-note" id="cf_batch_preview"></div></div>';
    askModal('批量粘贴登记', html, function(){
      var txt = document.getElementById('cf_batch').value || '';
      var lines = txt.split(/\r?\n/).map(function(x){ return x.trim(); }).filter(Boolean);
      var ok = 0, bad = [];
      var alias = { '角色':'char','装备':'equip','召唤兽':'pet','宠':'pet','礼盒':'gift','材料':'material','游戏币':'coin','币':'coin' };
      lines.forEach(function(line, idx){
        var p = line.split(/[|\t]/).map(function(x){ return x.trim(); });
        if(p.length < 4){ bad.push((idx+1)+':列数不足'); return; }
        var kind = alias[p[2]] || (KINDS[p[2]] ? p[2] : 'material');
        var ch = (assets().chars||[]).filter(function(c){ return c.name === p[1]; })[0];
        /* r190：角色为准，账号和区服从角色推导；角色找不到才用第一列账号兜底 */
        var ac = ch ? (assets().accounts||[]).filter(function(a){ return a.id === ch.accountId; })[0]
                    : (assets().accounts||[]).filter(function(a){ return a.name === p[0]; })[0];
        var price = Number(p[6]) || 0;
        if(!(price > 0)){ bad.push((idx+1)+':挂牌价无效'); return; }
        add({ accountId: ac?ac.id:'', charId: ch?ch.id:'', serverId: ch?(ch.serverId||''):'', kind: kind, name: p[3],
              listedAt: /^\d{4}-\d{1,2}-\d{1,2}/.test(p[4]||'') ? p[4] : today(),
              listedDays: Number(p[5]) || 14, listPrice: price, cost: Number(p[7]) || 0,
              note: '批量粘贴' });
        ok++;
      });
      if(ok) modalMsg('已登记 '+ok+' 件' + (bad.length ? '；'+bad.length+' 行跳过：'+bad.slice(0,3).join('，') : ''));
      return ok > 0;
    });
  }
  API.openBatch = openBatch;

  function openRules(){
    var r = D().rules;
    var html = '<div class="cbg-form">'
      + '<div class="cbg-note">阈值你自己改，改完不写源码。改价/到期预警只影响待办和面板颜色，不改记账金额。</div>'
      + '<div class="f"><label>卖不动天数</label><input id="rr_reprice" type="number" min="1" value="'+r.repriceDays+'"><span class="hint">挂满几天没卖 → 该改价，默认7</span></div>'
      + '<div class="f"><label>到期预警</label><input id="rr_warn" type="number" min="0" value="'+r.expireWarn+'"><span class="hint">剩几天提醒重挂，默认3</span></div>'
      + '<div class="f"><label>点数阈值</label><input id="rr_point" type="number" min="0" value="'+r.pointMin+'"><span class="hint">低于此值提醒充点，默认500</span></div>'
      + '<div class="f"><label>信息费率</label><input id="rr_fee" type="number" min="0" step="0.001" value="'+r.feeRate+'"><span class="hint">默认0.05</span></div>'
      + '<div class="f"><label>费率封顶</label><input id="rr_cap" type="number" min="0" value="'+r.feeCap+'"><span class="hint">默认1000</span></div>'
      + '</div>';
    askModal('规则设置', html, function(){
      API.setRules({
        repriceDays: document.getElementById('rr_reprice').value,
        expireWarn: document.getElementById('rr_warn').value,
        pointMin: document.getElementById('rr_point').value,
        feeRate: document.getElementById('rr_fee').value,
        feeCap: document.getElementById('rr_cap').value
      });
      return true;
    });
  }
  API.openRules = openRules;

  /* ---------- 轻量弹窗（沿用 about 页 askConfirm 风格，自建避免耦合） ---------- */
  function modalHost(){
    var host = document.getElementById('cbg_modal');
    if(!host){
      host = document.createElement('div');
      host.id = 'cbg_modal'; host.className = 'cpm-mask';
      host.innerHTML = '<div class="cpm-box"><h3 id="cbg_mt"></h3><div id="cbg_mf"></div>'
        + '<div class="cbg-msg" id="cbg_mm"></div>'
        + '<div class="cbg-btns"><button class="btn" id="cbg_mok">确定</button><button class="btn gray" id="cbg_mno">取消</button></div></div>';
      document.body.appendChild(host);
    }
    return host;
  }
  function askModal(title, html, onOk){
    var host = modalHost();
    document.getElementById('cbg_mt').textContent = title;
    document.getElementById('cbg_mf').innerHTML = html;
    document.getElementById('cbg_mm').textContent = '';
    host.classList.add('on');
    var ok = document.getElementById('cbg_mok'), no = document.getElementById('cbg_mno');
    var yes = function(){ if(onOk() !== false){ host.classList.remove('on'); } };
    var cancel = function(){ host.classList.remove('on'); };
    ok.onclick = yes; no.onclick = cancel;
  }
  function modalMsg(t){ var m = document.getElementById('cbg_mm'); if(m) m.textContent = t; }
  API.modalMsg = modalMsg;

  /* ---------- 初始化 ---------- */
  function bind(){
    var add = document.getElementById('cbg_add'); if(add) add.addEventListener('click', function(){ openForm(); });
    var batch = document.getElementById('cbg_batch'); if(batch) batch.addEventListener('click', openBatch);
    var rules = document.getElementById('cbg_rules'); if(rules) rules.addEventListener('click', openRules);
    /* r180：alert「看明细」→ 跳资产页并展开待办卡片，消除跨页断层 */
    var alertEl = document.getElementById('cbg_alert');
    if(alertEl) alertEl.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('button[data-op="gotodo"]') : null;
      if(!b) return;
      if(window.showTab) showTab('assets');
      setTimeout(function(){
        var cards = document.getElementById('td_cards');
        if(cards) cards.style.display = '';
      }, 30);
    });
    var body = document.getElementById('cbg_body');
    if(body) body.addEventListener('click', function(e){
      /* r191：区服卡折叠（点卡头切换，不影响卡内按钮） */
      var hd = e.target && e.target.closest ? e.target.closest('.cbg-srv-hd') : null;
      if(hd && !(e.target.closest('button'))){
        var card = hd.parentNode, key = hd.getAttribute('data-toggle');
        var on = card.classList.toggle('collapsed');
        setCollapsed(key, on);
        return;
      }
      var b = e.target && e.target.closest ? e.target.closest('button[data-op]') : null;
      if(!b) return;
      var op = b.getAttribute('data-op'), id = b.getAttribute('data-id');
      if(op === 'edit') openForm(id);
      else if(op === 'del') askModal('删除在售登记', '<div class="cbg-note">确定删掉这条？删了不影响账单里已记的成交。</div>', function(){ del(id); return true; });
      else if(op === 'sold') askModal('标记成交', '<div class="cbg-note">标成已成交后不再提醒改价/重挂。账单里的收入仍按你填的实际金额记，这里只改面板状态。</div>', function(){ update(id, { soldAt: today()+'T12:00', status:'sold' }); return true; });
      else if(op === 'quick') openForm(null, b.getAttribute('data-char'));
    });
  }
  function init(){ bind(); render(); mirror(D()); }
  API.init = init;
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else setTimeout(init, 0);
})();
