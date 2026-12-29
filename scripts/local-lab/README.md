# 本地版云端试验交接

仅在独立空目录测试。不要对着正式用户目录启动。第二阶段已将 Connect 启动行为改为保留并停用旧链接，详见 [第二阶段验证](PHASE2.md)。这个分支不修改 Mac SSH、设备控制或真实 NAS，也不安装 KC hooks。不要把合成工作流放进日常使用的 T3。

## 复现

基线为 pingdotgg/t3code 的 `4eb6a8dfdcb51d822a316248cafd76ab3ecdfb12`。使用 Node 官方 v26.15.1 压缩包，按同目录 SHASUMS256.txt 校验。Linux x64 tar.xz 为 `382e7f8a496c242fcfa2063d23d7904cb5b0629a6cb059e26548f047511e41ae`，Darwin arm64 tar.gz 清单为 `61736b6519adcc3142aba5a7cffe0763cd750f96b58a27ea4c95f109d9fe6515`。后者未安装验证。使用 pnpm 12.26.0、仓库 Vite+ 1.12.0、Python 3.12.14、Git 2.56.1、PyYAML 6.0.3。KC 需独立干净 checkout，固定 v1.4.7 的 `d79386923d6ada7de9c1deb3a5ae93e5a688bd59`。不要在真实 vault 上试验。

从独立源码副本根目录执行，先在独立环境配置上述 Node、pnpm 和 Python，KC 路径按实际修改。测试会创建临时目录、临时 Git 仓库和 loopback 监听。Mac 另用空 APFS 目录作为 TMPDIR，确认目录无空格并选用未占用端口。

```bash
set -eu
export HOME="$(mktemp -d)" T3CODE_DEV_SEED=0 CI=1
export T3CODE_HOME="$HOME/empty"
export ELECTRON_SKIP_BINARY_DOWNLOAD=1
KC=/workspace/kc
test "$(git -C "$KC" rev-parse HEAD)" = d79386923d6ada7de9c1deb3a5ae93e5a688bd59
pnpm install --frozen-lockfile
export PATH="$PWD/node_modules/.bin:$PATH"
vp --version
node scripts/dev-runner.ts dev:server --no-seed --dry-run
vp test run apps/server/src/policy/managedLimits.test.ts apps/server/src/policy/ManagedPolicy.test.ts apps/server/src/cli/config.test.ts scripts/dev-runner.test.ts apps/desktop/src/backend/DesktopServerExposure.test.ts
python3 -B scripts/local-lab/benchmark.py "$KC"
python3 -B scripts/local-lab/mirror_test.py
python3 -B scripts/local-lab/replay.py "$KC" 13775
```

## 设计和验收边界

- 服务端及 Electron 共用 managed policy，保留更严格的本机策略和 provider 参数。拒绝远程客户端、T3 Connect、链接环境、预览隧道、webhook 任务及遥测。命中已有 Tailscale Serve 转发时拒绝启动，不删除路由。dev runner 禁止共享和自动 seed。显式 LAN 配置可能在参数解析时仍显示通配地址，最终由监听前策略拒绝。系统级转发、手动启动独立代理、第三方 provider 的网络行为不在控制范围内。上游部分命令帮助仍描述远程功能。
- 本机验证前保留原安装和数据，单独使用测试应用标识及空目录。验收打包、签名、升级隔离、provider 登录、Electron 设置、IPC、连接撤销、所有 relay 后台路径及实际监听。不要把该分支直接作为正式桌面版安装。自建版已关闭更新策略，仍需验证最终安装包不会被原版更新程序覆盖。
- WorkflowEngine、WorkflowStore、workflowAgent 已提供持久命名步骤、等待事件、幂等键、队列、超时和 worktree。示例无定时或外部触发。每次只运行一个任务，两个独立检查并行，两个成功才启动汇总。每次 agent 尝试上限两分钟，沿用 T3 断轮一次自动重试，不额外循环或使用结构化纠错。失败停止，人工检查后再以新键启动。不会自动合并、提交或写知识。恢复范围为已存步骤和显式输入，无法恢复模型内部状态。合成事务写入强杀恢复见第二阶段。任意外部副作用和长期 worktree 清理尚未验收。
- Git Markdown 是唯一知识源。合成 Reviewer 生成十张卡，另有 raw 陷阱。两组按同一提交和固定日期筛选，十二个预先声明的检索断言见 CASES。KC 在空临时目录里只看到筛选后的 wiki，显式指定 vault，禁止 raw 和路径回退。Replay 只接收 alpha 的合成检索结果，beta 仅用于隔离测试。注入样本预先隔离，未证明能识别所有恶意文本。关键词和元数据格式仅支持试验子集。Replay 返回录制输出，不能用于模型质量、真实用量或节省估计。
- 审核写入、签名校验、严格 OKF 校验和 KC 编译见第二阶段。正式部署仍需隔离审核者权限和私钥。禁止把历史对话、凭据、自动采集内容或云同步目录当作输入。
- mirror_test 只用临时目录的设备号、inode 和目录描述符模拟目标，写入带提交的审核快照，验证 SHA-256、掉线、错误目录、纠错和回退。无真实 NAS 支持。正式部署应在每次写入前核验挂载来源、卷身份及只在目标卷存在的标记，使用原子发布，断连只读本地最后校验版本。SQLite、工作树、服务状态和密钥留本机。NAS 只放审核镜像、冷资产和加密备份，恢复演练及双 5GbE 测试另行进行。
