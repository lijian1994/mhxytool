# 工作区规则（WorkBuddy 版）

> 本文件取代原 DeepSeek Harness（dsh）版规则。违规记录见 `F:\WorkBuddy\2026-11-24-18-33-44\.workbuddy\HANDOFF-重装恢复.md` 第 13 节。
> 每条规矩都对应一次真实事故，不是凭空加的。

## 项目位置（2026-11-30 迁移后）

- 源码仓库：`E:\git-work\mhxytool`（GitHub clone）。旧目录 `F:\Documents\deepseek-harness\default-workspace` **停用但保留**，不再使用。
- 另一个仓库：`E:\git-work\uiv4`（UIV4 设计器）。旧 `F:\Documents\deepseek-harness\uiv4` 停用但保留。
- 交付物与真实数据：`F:\Desktop\梦幻西游工具\`（exe、任务板.json、MzToolbox\data\EBWebView）——**未迁移、只读**。
- 交接文档：`F:\WorkBuddy\2026-11-24-18-33-44\.workbuddy\HANDOFF-重装恢复.md`；项目日志在同目录 `memory\`。
- 用户级长期规矩：`C:\Users\L20261129\.workbuddy\user-37f9b6f2-84df-4078-bec2-4563df304d0c-personal\MEMORY.md`。

## 先看再动

- 动手前先读代码、读文档、读实测状态。**不许没读代码就下判断、就附和用户**——用户明确要求"先看代码再说话"。
- 结论只写实测到的（文件、注册表、命令输出）；没查的不写，推测必须标注为推测，不能写成结论。
- 解释用大白话，先分清楚是什么性质（任务 / 规则 / 垃圾），别堆术语——用户反馈过"你说的我看不懂"。
- Git 提交和推送只在用户明确授权后做，不擅自 add/commit/push，不碰用户没授权的文件。

## 用户环境硬规矩

1. **不许弹窗**。用户在玩游戏，AI 不得擅自运行会弹窗或显示 GUI 的脚本 / exe（包括带界面的工具箱自检）。确实需要弹窗验证时，必须单独写一个脚本，事先取得用户明确授权才能运行。沙箱对 GUI/GPU 有隔离，从 agent 进程启动带界面的 exe 可能因 GPU 子进程崩溃卡死；用户手动双击正常。遇到这种现象优先判为沙箱限制，别反复折腾 GPU 参数。
2. **临时文件自己永久删除，不进回收站**。AI 自己产生的临时文件由 AI 自己清掉（`os.remove` / `shutil.rmtree` / `Remove-Item -Force`）。**绝不清空回收站、绝不碰回收站里任何文件**——里面可能有用户或别人删的东西。（2026-11-30 误清 F 盘回收站 384 项，其中 168 项未经来源核对，不可逆。）
3. **真实数据只读**。`F:\Desktop\梦幻西游工具\MzToolbox\data\EBWebView` 与 `任务板.json` 不删、不搬、不改、不拿来当测试场。需要测就只读克隆到 `shots\`。
4. **不碰用户的 Edge**。误杀过一次，详见下节。

## 无头浏览器（Edge / Chromium）铁律

任何需要无头浏览器的场合，五条一起做到：

1. **隔离配置**：`--user-data-dir` 必须指向本工作区 `shots\` 下的临时目录，绝不用默认配置目录（那是用户自己的浏览器数据）。
2. **必须收整棵树**：收尾用 `taskkill /PID <pid> /T /F`，或 `from edge_guard import kill_tree`。**禁止只写 `p.kill()`**——它只杀主进程，gpu/utility/renderer 子进程会变孤儿继续吃内存。
3. **不许弹窗**：启动加 `--noerrdialogs --disable-crash-reporter --disable-breakpad`，并在父进程调 `ctypes.windll.kernel32.SetErrorMode(0x0003)`，否则「msedge 已停止工作 / Error launching CrashSender.exe」会怼到用户桌面。
4. **收尾自查**：跑 `python build\edge_guard.py --check`（0 个才算干净）；长期不用的配置目录用 `--purge` 清掉。
5. **只按归属判定，不按进程名杀**（2026-11-29 误杀用户 Edge 事故）：清理无头浏览器**只允许**走 `build\edge_guard.py` 的 `is_own_profile()` / `kill_if_ours()` 判定，唯一标准是 `--user-data-dir` 解析后落在 `shots\` 内。**严禁 `Get-Process -Name msedge` 按名字批量杀、严禁 `taskkill /IM msedge.exe`**。脚本自己收尾，脚本外不做额外进程清理。改守卫时必须跑 `python build\edge_guard_selftest.py`（12 条反例，退出码 0 才算过）。

## 禁区：不碰工作区外的数据根

1. **探针只建在工作区**：任何「测能不能写」的临时文件 / 目录，只能建在 `shots\` 下，用完自己永久删除。禁止在 `C:\Users\...`、`%TEMP%`、桌面等工作区外建探针。
2. **删除必须写死完整路径**：禁止通配符配 `-Recurse`、禁止变量拼接后直接删、禁止 `$env:USERPROFILE\*` 这类；删之前先把解析后的绝对路径打印出来核对，批量删只允许逐条列出的完整路径。删前先问一句「用到它的进程还开着吗」。
3. **禁区（只读、不碰、不拿来测）**：`C:\Users\L20261129\.workbuddy\`（WorkBuddy 配置、记忆、身份文件）、`F:\WorkBuddy\`（交接文档与项目记忆）、`C:\Users\L20261129\AppData`。旧 `F:\Documents\deepseek-harness\` 保留不删。`D:\备份\工具箱` 已被误删、D 盘是空的，**别再去 D 盘找备份**。
4. 这些不是缓存，删了等于把工作环境删掉；要「重置」什么先问用户。

## 例外

- 用户明确说「现在就要」「紧急」时，按用户要求执行。
- 只读查询、极短回答不受上述工作量限制。
- 任何弹窗、进程批量操作、Git 推送、跨目录删除，都必须单独取得用户授权，不能因为「例外」自动放行。
