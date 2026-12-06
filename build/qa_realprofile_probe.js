(function(){
  var out={pass:[],fail:[],key:{}};
  function T(ok,msg){(ok?out.pass:out.fail).push(msg);}
  var keys=Object.keys(localStorage).filter(function(k){return k.indexOf('mz3:')===0||k.indexOf('mz.')===0;});
  out.key.origin=location.origin;
  out.key.keys=keys.slice().sort();
  out.key.count=keys.length;
  T(location.origin.indexOf('mztool.local')>=0,'页面跑在真实 origin: '+location.origin);
  T(keys.length>=8,'localStorage 读到真实数据键，实际 '+keys.length+' 个');

  // syPages 真实数据
  var raw=localStorage.getItem('mz3:syPages');
  var sp=null; try{sp=JSON.parse(raw);}catch(e){}
  var d=sp&&sp.data;
  T(!!(d&&d.pages),'mz3:syPages 有 pages');
  T(d&&d.pages&&d.pages.length===5,'真实 5 页，实际 '+(d&&d.pages?d.pages.length:'?'));
  var qx=d&&d.pages&&d.pages.filter(function(p){return (p.serverName||'').indexOf('秋霞红枫')>=0&&(p.ledger||[]).length;})[0];
  T(!!qx,'秋霞红枫有台账页');
  T(qx&&qx.ledger.length>=14,'秋霞红枫台账 ≥14 行，实际 '+(qx?qx.ledger.length:'?'));
  T(qx&&qx.sessions&&qx.sessions.length>=14,'秋霞红枫轮次 ≥14 段，实际 '+(qx?qx.sessions.length:'?'));

  // 金价
  var g=null; try{g=JSON.parse(localStorage.getItem('mz3:global')||'{}').data;}catch(e){}
  var gp=g&&g.gold&&g.gold.pricePerWan;
  out.key.gold=gp;
  T(Number(gp)>0.05&&Number(gp)<0.5,'真实金价在合理区间，实际 '+gp);

  // 资产角色
  var a=null; try{a=JSON.parse(localStorage.getItem('mz3:assets')||'{}').data;}catch(e){}
  out.key.assets=(a&&a.chars)?a.chars.length:('no-data:'+(localStorage.getItem('mz3:assets')||'').slice(0,20));
  T(!!(a&&a.chars&&a.chars.length),'mz3:assets 读到真实角色');

  out.key.syDetail=(d&&d.pages||[]).map(function(p){return {n:p.serverName,auto:!!p.auto,ledger:(p.ledger||[]).length,sessions:(p.sessions||[]).length};});
  return out;
})()
