/* ===== MZIDB r170 · 阶段一数据层地基（UI 零改动）=====
   真相源仍是 localStorage（同步 MZ3.read/write 全靠它，一行不动）。
   IndexedDB 做三件事：① 全量镜像（域 + 旧键）② 启动对账 ③ cbgListings/todos 空表待阶段二。
   任何 IDB 失败都静默降级，绝不影响页面功能。 */
(function(){
  var DB = 'mz3db', VER = 1;
  window.MZIDB = window.MZIDB || {};
  var API = window.MZIDB;
  var db = null, openPromise = null, booted = false;
  API.auditResult = null;
  API.DB = DB; API.VER = VER;

  var STORES = ['domains','legacy','cbgListings','todos','reminders','meta'];

  function openDB(){
    if(db) return Promise.resolve(db);
    if(openPromise) return openPromise;
    openPromise = new Promise(function(resolve, reject){
      try{
        if(!window.indexedDB){ reject(new Error('no indexedDB')); return; }
        var req = indexedDB.open(DB, VER);
        req.onupgradeneeded = function(e){
          var d = e.target.result;
          STORES.forEach(function(name){
            if(d.objectStoreNames.contains(name)) return;
            var opt = { keyPath: 'id' };
            if(name === 'domains') opt = { keyPath: 'name' };
            else if(name === 'legacy' || name === 'meta') opt = { keyPath: 'key' };
            else if(name === 'reminders') opt = { autoIncrement: true };
            var st = d.createObjectStore(name, opt);
            if(name === 'cbgListings'){
              st.createIndex('by_char','charId',{unique:false});
              st.createIndex('by_expire','expireAt',{unique:false});
              st.createIndex('by_status','status',{unique:false});
            } else if(name === 'todos'){
              st.createIndex('by_status','status',{unique:false});
              st.createIndex('by_due','dueAt',{unique:false});
              st.createIndex('by_type','type',{unique:false});
            } else if(name === 'reminders'){
              st.createIndex('by_time','at',{unique:false});
              st.createIndex('by_type','type',{unique:false});
            }
          });
        };
        req.onsuccess = function(){ db = req.result; resolve(db); };
        req.onerror = function(){ reject(req.error || new Error('open failed')); };
        req.onblocked = function(){ reject(new Error('blocked')); };
      }catch(e){ reject(e); }
    });
    return openPromise;
  }
  API.openDB = openDB;

  function tx(store, mode, fn){
    return openDB().then(function(d){
      return new Promise(function(resolve, reject){
        var t;
        try{ t = d.transaction(store, mode); }
        catch(e){ reject(e); return; }
        var s = t.objectStore(store);
        var out;
        try{ out = fn(s); }catch(e){ try{t.abort();}catch(_){}; reject(e); return; }
        t.oncomplete = function(){ resolve(out && out.result !== undefined ? out.result : out); };
        t.onerror = function(){ reject(t.error || new Error('tx failed')); };
        t.onabort = function(){ reject(t.error || new Error('tx aborted')); };
      });
    });
  }
  API.tx = tx;

  function put(store, obj){ return tx(store, 'readwrite', function(s){ return s.put(obj); }); }
  function getAll(store){ return tx(store, 'readonly', function(s){ return s.getAll(); }); }
  function clear(store){ return tx(store, 'readwrite', function(s){ return s.clear(); }); }
  API.put = put; API.getAll = getAll; API.clear = clear;

  /* 扫 localStorage 全量：mz3:{d} 且结构 {v,at,data} → 域；其余键（含旧键/迁移 flag）→ legacy */
  function scanLocal(){
    var domains = [], legacy = [];
    try{
      for(var i=0;i<localStorage.length;i++){
        var k = localStorage.key(i), raw = localStorage.getItem(k);
        var parsed = null;
        try{ parsed = JSON.parse(raw); }catch(e){}
        /* 注意：数组自带 Array.prototype.at 函数，不能当时间戳塞进 IDB（不可克隆）。
           只认数字类型的 at，其余一律 0。 */
        var pat = (parsed && typeof parsed === 'object' && !Array.isArray(parsed)
                   && typeof parsed.at === 'number') ? parsed.at : 0;
        if(k.indexOf('mz3:') === 0 && parsed && typeof parsed === 'object' && !Array.isArray(parsed)
           && 'v' in parsed && 'data' in parsed){
          domains.push({ name: k.slice(4), data: parsed.data, at: pat });
        } else {
          legacy.push({ key: k, raw: raw, at: pat });
        }
      }
    }catch(e){}
    return { domains: domains, legacy: legacy };
  }
  API.scanLocal = scanLocal;

  function jeq(a,b){
    try{ return JSON.stringify(a) === JSON.stringify(b); }catch(e){ return a === b; }
  }

  /* 全量镜像 + 对账：写 IDB 后读回逐条比对，结果挂 API.auditResult 并写 meta */
  function flushAll(){
    var snap = scanLocal();
    return openDB().then(function(){
      return clear('domains').then(function(){ return clear('legacy'); });
    }).then(function(){
      var jobs = [];
      snap.domains.forEach(function(x){ jobs.push(put('domains', x)); });
      snap.legacy.forEach(function(x){ jobs.push(put('legacy', x)); });
      return Promise.all(jobs);
    }).then(function(){
      return Promise.all([ getAll('domains'), getAll('legacy') ]);
    }).then(function(pair){
      var idbD = {}, idbL = {};
      (pair[0]||[]).forEach(function(x){ idbD[x.name] = x.data; });
      (pair[1]||[]).forEach(function(x){ idbL[x.key] = x.raw; });
      var diffs = [];
      snap.domains.forEach(function(x){
        if(!(x.name in idbD) || !jeq(idbD[x.name], x.data)) diffs.push('domain:'+x.name);
      });
      snap.legacy.forEach(function(x){
        if(!(x.key in idbL) || !jeq(idbL[x.key], x.raw)) diffs.push('legacy:'+x.key);
      });
      var result = {
        ok: diffs.length === 0, diffs: diffs,
        domainCount: snap.domains.length, legacyCount: snap.legacy.length,
        idbDomainCount: (pair[0]||[]).length, idbLegacyCount: (pair[1]||[]).length,
        at: Date.now()
      };
      API.auditResult = result;
      put('meta', { key:'audit', value:result, at:Date.now() }).catch(function(){});
      put('meta', { key:'schema', value:'mz3db_v1', at:Date.now() }).catch(function(){});
      return result;
    }).catch(function(e){
      var result = { ok:false, error:String(e && e.message || e), at:Date.now() };
      API.auditResult = result;
      return result;
    });
  }
  API.flushAll = flushAll;
  API.audit = flushAll;

  /* MZ3.write 同步写 localStorage 后，异步镜像单个域；失败静默 */
  if(window.MZ3 && typeof window.MZ3.write === 'function'){
    var _write = window.MZ3.write;
    window.MZ3.write = function(d, data){
      var ok = _write.apply(this, arguments);
      if(ok){
        try{
          var raw = localStorage.getItem('mz3:'+d);
          var parsed = null; try{ parsed = JSON.parse(raw); }catch(e){}
          if(parsed && 'v' in parsed && 'data' in parsed){
            put('domains', { name:d, data:parsed.data, at:parsed.at || Date.now() }).catch(function(){});
          }
        }catch(e){}
      }
      return ok;
    };
    window.MZ3.__idbWrapped = true;
  }

  /* P0-1 旧键写入收口（r176）：所有绕过 MZ3 的旧键统一走这个入口。
     存储字节与原来逐字一致（同样 JSON.stringify(value)），只是多一次 IDB 镜像 + 计数。
     回退开关：mz3:meta.legacyV2 = '0' 时退化为裸 setItem，不改任何行为。 */
  var LEGACY_FLAG = 'mz3:meta.legacyV2';
  API.legacyWrites = 0;
  function legacyEnabled(){
    try{ return localStorage.getItem(LEGACY_FLAG) !== '0'; }catch(e){ return true; }
  }
  function legacyWrite(key, value){
    var raw;
    try{ raw = JSON.stringify(value); }catch(e){ return false; }
    /* 关开关：走原始路径，保证可回退 */
    if(!legacyEnabled()){
      try{ localStorage.setItem(key, raw); return true; }catch(e){ return false; }
    }
    try{ localStorage.setItem(key, raw); }catch(e){ return false; }
    API.legacyWrites++;
    /* 异步镜像单个 legacy 键（失败静默，不影响同步 UI） */
    try{
      var parsed = null; try{ parsed = JSON.parse(raw); }catch(e){}
      var at = (parsed && typeof parsed === 'object' && !Array.isArray(parsed)
                && typeof parsed.at === 'number') ? parsed.at : 0;
      put('legacy', { key:key, raw:raw, at:at }).catch(function(){});
    }catch(e){}
    return true;
  }
  API.legacyWrite = legacyWrite;
  if(window.MZ3) window.MZ3.legacyWrite = legacyWrite;

  /* 补全死代码 exportAll：导出 localStorage 真实全量（域 + 旧键），为阶段二统一备份铺路。
     注意：账本页「导出 JSON」走的是 exportJson()，与此无关，那块保持原样。 */
  if(window.MZ3){
    window.MZ3.exportAll = function(){
      var snap = scanLocal(), out = { schema: 4, at: Date.now(), domains:{}, legacy:{} };
      snap.domains.forEach(function(x){ out.domains[x.name] = x.data; });
      snap.legacy.forEach(function(x){ out.legacy[x.key] = x.raw; });
      return JSON.stringify(out);
    };
    window.MZ3.importAll = function(json){
      var o = JSON.parse(json);
      if(!o || !o.domains) throw new Error('不是 mz3 备份文件');
      Object.keys(o.domains).forEach(function(d){
        localStorage.setItem('mz3:'+d, JSON.stringify({v:3, at:Date.now(), data:o.domains[d]}));
      });
      if(o.legacy) Object.keys(o.legacy).forEach(function(k){ localStorage.setItem(k, o.legacy[k]); });
      flushAll().catch(function(){});
      return true;
    };
  }

  /* 启动：页面加载后镜像一次。DB 未就绪也不阻塞 UI。 */
  function boot(){
    if(booted) return; booted = true;
    flushAll().catch(function(){});
  }
  API.boot = boot;
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else setTimeout(boot, 0);
})();
