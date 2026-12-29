# 第二阶段 · 本机版验证

本阶段从 `01f3b24367ca47d85f0702bd0c1638829d295c24` 开始。沿用第一阶段的源码和工具链，未改锁文件。以下测量仅来自 Debian 13 x86_64 云端源码和合成目录。没有使用个人记忆、付费模型、真实 NAS、登录会话或 Mac 系统设置。未发布。

## 复现入口

使用 README 中固定的 Node、pnpm、Vite+ 和 KC。已安装依赖的工作区无需重新安装。另需带 `ssh-keygen -Y` 的 OpenSSH，仅使用临时文件离线签名，不需要 ssh-agent、SSH 服务或网络权限。测试会生成一次性密钥，不使用个人密钥。以下命令从仓库根目录在专用测试 shell 执行，端口须空闲。Mac 另选空 APFS 目录并验证权限。

```bash
set -eu
export HOME="$(mktemp -d)"
export TMPDIR="$HOME/tmp"
mkdir -m 700 "$TMPDIR"
export CI=1 T3CODE_DEV_SEED=0 T3CODE_HOME="$HOME/empty"
export PATH="$PWD/node_modules/.bin:$PATH"
KC=/workspace/kc
LAB=scripts/local-lab
test "$(git -C "$KC" rev-parse HEAD)" = d79386923d6ada7de9c1deb3a5ae93e5a688bd59
python3 -B "$LAB/approved_test.py" "$KC"
python3 -B "$LAB/crash_test.py" 13783
python3 -B "$LAB/cli_test.py"
python3 -B "$LAB/replay.py" "$KC" 13782 --signed
python3 -B "$LAB/replay.py" "$KC" 13784
vp test run apps/server/src/cloud/CloudLink.test.ts apps/server/src/policy/ManagedPolicy.test.ts apps/server/src/binCli.test.ts apps/server/src/provider/CodexCliAuth.test.ts apps/server/src/provider/CodexChatGptAuth.test.ts apps/server/src/auth/EnvironmentAuthPolicy.test.ts apps/desktop/src/ipc/DesktopIpc.test.ts apps/desktop/src/backend/DesktopBackendConfiguration.test.ts apps/desktop/src/updates/DesktopUpdates.test.ts
vp test run apps/desktop/src/backend/DesktopServerExposure.test.ts apps/server/src/cli/config.test.ts scripts/dev-runner.test.ts apps/desktop/src/backend/DesktopBackendConfiguration.test.ts
vp run check $(git diff --name-only 01f3b243 HEAD -- apps packages scripts/dev-runner.ts)
```

云端默认 /tmp 属于 nobody。Codex 令牌代理按设计拒绝在此建立私有 IPC，最初有三项失败。切到本用户专有的 0700 目录后，37 项 CodexChatGptAuth 测试通过。未改 provider 身份验证逻辑。

## 审核和知识读取

独立 Git 裸仓库存每个项目的 OKF Markdown 和审核签名。可信启动方固定项目、仓库、公钥和 KC 检出路径。每个绑定唯一允许一把 Ed25519 公钥。授权对象含项目、父提交和完整文件路径到 SHA-256 的映射。发布先验签，再调用固定 KC 的 vault_lint --strict --strict-drift、vault_graph --json 及 vault_query，成功后使用 git update-ref 的旧值比较原子推进 reviewed 分支。并发提交只能有一个获胜。纠错与回退都需基于当前父提交重新审核，不强制回拨。读取校验指定提交仍为活动版本、Git 对象完整性、签名、日期和规范化重建结果。编译图仅存在于内存，临时目录只含批准的项目。禁用 raw，无 vault 环境继承、共享模式目录、自动 hooks 或同步。

审核命令只离线工作。受信任的操作者准备独立绑定 JSON，字段为 repo、project、key、kc。仓库应为空裸库或本工具的审核库，路径使用绝对规范路径，公钥只含算法与 Base64 两列。提案为完整快照，含 project、parent 和 cards，初次 parent 是 40 个零。每张卡含 name、kind、value、source 和 expires。source 是审核人核对过的原文 SHA-256，工具检查格式和签名，不自行取得原文。仅开放整数端口、保留天数和版本号三种结构化事实，拒绝自由文本、额外指令、重复字段、路径穿越和到期内容。此限制避免把自由文本直接送入模型，未覆盖通用自然语言知识抽取。

```bash
python3 -BEs scripts/local-lab/review.py binding.json proposal.json > approval.json
# 人工核对标准错误中完整 Markdown 与来源，独立审核方签署 approval.json 原始字节，命名空间 t3-okf。
python3 -BEs scripts/local-lab/review.py binding.json proposal.json --signature approval.json.sig
```

签名以 UTC 日期为准，跨日需重审。读取绑定另需固定 revision 与 query。示例见 replay.py 的 signed_fixture。正式配置应由独立权限主体保管绑定和私钥，Agent 对仓库、受信任代码和绑定只读。本阶段未配置 Mac 账户或 ACL。对同一操作系统账号任意改写可信程序或替换绑定的风险，单靠签名无法隔离。旧 wiki.py 只用于普通 Git 与 KC 的基准对照。

## 恢复和停止边界

crash-probe 在独立 SQLite 中先提交带 run.id 唯一键的结果，再故意停在 T3 尚未记录步骤完成的位置。测试仅对自己启动的 T3 PID 发送 SIGKILL，重启后等待原工作流自动继续，再重复相同任务键。下表各列为数据库实测计数。

| 时点 | 已执行检查点 | 目标端尝试 | 生效结果 | 完成标记 |
|---|---:|---:|---:|---:|
| 强杀前 | 1 | 1 | 1 | 0 |
| 重启和重复提交后 | 1 | 2 | 1 | 1 |
| 独立持续失败任务 | 1 | 2 | 0 | 0 |

失败对照在两次后停止，禁用定时续跑。恢复保证限定到有事务、唯一键和持久预算的合成目标。非幂等外部工具需单独的目标端确认和人工对账。没有恢复模型隐含状态，也没有强杀真实模型进程。Replay 工作流仅在隔离目录启用，两个并行检查成功后才汇总。签名模式拒绝调用者传入证据，读取检查点会保存已批准的显式输入。执行中途撤销或过期不自动删除已记录的输入，长任务应停止并重新审核。

## 入口和验收范围

- 9 个测试文件 122 项通过，另一个 4 文件组 53 项通过，包含重复文件，不相加。18 个应用及共享代码文件通过格式、类型和 lint 检查。六组审核测试包括真实离线审核命令、篡改拒绝、并发冲突、项目隔离、纠错与重新签名回退。
- 原生 CLI 拦截远程设置、配对、后台服务替换、更新、T3 自带 SSH 助手和远程环境管理。Electron 的模拟 IPC 测试拒绝开启网络、Serve、端口转发、预览隧道及 T3 SSH 连接，同时允许本机预览和关闭操作。不会改动系统 SSH。旧链接保持停用，服务不发布活动、不启动 webhook 唤醒。外部开发渲染器在处理令牌前被拒绝。桌面及服务端策略关闭更新和 nightly，防止换回上游运行时。原版独立安装的更新程序不受此分支管理。
- 本阶段只验证源码、模拟 IPC、真实 Linux CLI、Replay 和签名合成数据。未验收实际 Electron 窗口、外部浏览器 OAuth、Mac 钥匙串、应用签名、公证、安装、升级覆盖和 launchd。下一阶段先分离应用标识与数据目录，再用独立测试账号复核冷启动、更新和回环监听。操作系统转发与第三方程序独立于 T3。真实 NAS、加密备份与双 5GbE 仍需另行验证。

## 对照口径

工作流测试以 T3 的 server-runtime.json 已原子发布、PID 与子进程一致、地址为指定的 127.0.0.1 端口、无 Connect 隧道及工作流已注册为就绪条件。仅检查 Listening 日志曾导致 CLI 发现不到服务，因此已替换。重复相同键必须返回同一运行记录，且只新增三个工作树。普通 Git 与 KC 两组各验证同一批 12 条检索预期，同一合成项目和 Replay 模型。第三组单独验证签名快照，向签名模式提交伪造证据须在建工作树之前停止。录制响应无法评估实际模型推理质量、成本或节省。

审核工具只支持本版本声明的结构化卡片语法，调用固定 KC 提供的完整 strict 与 strict-drift 审计及图 JSON 编译，没有抓取对话、使用外部模型编写文章或开启图服务器。对真实用户数据启用前，仍需独立评估自然语言输入、来源证据、授权撤销和持久记录留存策略。
