/* ===== MZ 命名空间（架构改进·阶段四）=====
   唯一容器：所有跨模块共享的常量、状态、注册表都挂这里，
   避免裸全局 var 满天飞、避免同一常量散落多处各写一份。

   约束（架构评审定调）：
   - 单文件 exe、零依赖、不改 UI、不动 MZ3 数据真相源
   - 值全部沿用旧值，零行为变化
   - tabs 仍是容器不接线，等下次加页签再做 P0-2 注册表接线
*/
window.MZ = window.MZ || {};
(function(){
  /* 全局默认常量：唯一定义处。散落的 0.05 费率统一读这里。 */
  MZ.CONFIG = MZ.CONFIG || {
    DEFAULT_FEE: 0.05            /* 信息费默认费率（5%）。改这里=全局默认跟着变 */
  };

  /* 共享状态容器：答题模块的裸全局已收敛到这里（r175）。
     收的是可变运行时状态，不是数据真相源；刷新即重置，语义与原来的 let 完全一致。 */
  MZ.state = MZ.state || {
    /* 截图搜题 —— 在下方各 script 块首次执行时赋值，此处仅声明占位 */
  };

  /* 页签注册表（P0-2）：加一页只在这里登记一次。
     tabs: id -> {label, aliases:[...], onShow:[fn]} */
  MZ.tabs = MZ.tabs || {};
  MZ.tab = function(id, meta){
    var old = MZ.tabs[id] || { onShow: [] };
    var m = Object.assign({}, old, meta || {});
    if(!Array.isArray(m.onShow)) m.onShow = [];
    MZ.tabs[id] = m;
    return m;
  };
  /* onShow 钩子：showTab 切页后调用，替代散落的 showTab 二次包装。
     每个钩子 receiving (tabId)，自身判断是否 action；异常不影响切页。 */
  MZ.onShow = function(id, fn){
    if(typeof fn !== 'function') return;
    var m = MZ.tabs[id] || { onShow: [] };
    if(!Array.isArray(m.onShow)) m.onShow = [];
    m.onShow.push(fn);
    MZ.tabs[id] = m;
  };
  MZ.runTabHooks = function(id){
    var m = MZ.tabs[id];
    if(!m || !Array.isArray(m.onShow)) return;
    for(var i=0;i<m.onShow.length;i++){
      try{ m.onShow[i](id); }catch(e){}
    }
  };
  /* 页签别名：旧链接/已删页签重定向（如 gonglue→renwu、jzb→assets） */
  MZ.tabAlias = {};
  MZ.alias = function(from, to){ MZ.tabAlias[from] = to; };
  MZ.resolveTab = function(t){ return MZ.tabAlias[t] || t; };

  /* 页签清单唯一来源：JS 白名单 / 注册表 / C# 宿主自检都从这里取。 */
  MZ.TAB_IDS = ['daomai','shouyi','quiz','renwu','jiadian','baoshi','paoshang','ledger','assets','task','about'];
  MZ.TAB_SET = (function(){ var s={}; MZ.TAB_IDS.forEach(function(id){ s[id]=1; }); return s; })();
  MZ.alias('gonglue','renwu');
  MZ.alias('jzb','assets');

  /* 规则门面：统一读 cbg 规则域（mz3:cbg.rules）。
     cbg.js 加载后 MZCBG 可用；这里做懒解析，避免加载顺序耦合。
     旧调用点 MZCBG.rules() 原样保留，门面只是新增的统一入口，零行为变化。 */
  MZ.rules = MZ.rules || {
    get: function(){
      try{ if(window.MZCBG && MZCBG.rules) return MZCBG.rules(); }catch(e){}
      return null;
    },
    set: function(patch){
      try{ if(window.MZCBG && MZCBG.setRules) return MZCBG.setRules(patch); }catch(e){}
      return null;
    }
  };
})();
