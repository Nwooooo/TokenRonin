# TokenRonin ⚔️

> 砍冗余，不砍验证。Less noise. Full proof.

一个面向开发任务的省流 Skill：**少确认、少盲读、少过程输出，不减少验证。**

本项目的规则与工具为独立实现，没有复制第三方项目代码。设计参考见[参考与差异](#参考与差异)。

> **English summary** — TokenRonin is a lean-development skill for AI coding
> agents: fewer low-value confirmations, less blind file reading, less process
> noise, full verification kept. It ships an offline output compressor
> (`scripts/lean_output.py`) that preserves originals locally and returns
> compact, retrievable views. It does not intercept host history, model
> routing, or billing, and makes no fixed token-saving claims.

## 能做什么

- 只问会改变实现方向的问题，其他事实自行查证。
- 用搜索和局部读取代替无目的全仓扫描。
- 对超长命令输出保留错误、失败测试、堆栈及首尾上下文，完整原文存到本地。
- 可以按原始行号取回遗漏片段，或恢复完整原文。
- 对 JSON、日志、diff 使用不同视图；不确定时保守截断而非虚构摘要。
- 小文件、代码审查、完整 diff 和用户要求全文时建议绕过压缩。
- 长任务只保留目标、事实、决策、验证和下一步。
- 权限优化只建议只读、窄范围白名单，不自动修改配置。

## 不能做什么

纯 Skill **无法可靠接管**宿主的消息历史、每次工具输出、模型路由、缓存计费或思考 token。本版本不伪造这些能力，也不承诺固定的 token/费用节省比例。

`lean_output.py` 是显式调用的离线工具，不会自动拦截所有工具结果。若未来需要全局自动压缩，应另外实现宿主 hook、MCP 或代理，并做独立安全评测。

## 目录

```text
TokenRonin/
├── SKILL.md
├── README.md
├── LICENSE
├── scripts/
│   └── lean_output.py
├── references/
│   ├── compression.md
│   └── evals.md
└── tests/
    └── test_lean_output.py
```

## 安装

本项目是一个标准 Skill 目录。个人安装可复制到 `~/.claude/skills/token-ronin/`，项目安装可复制到项目根的 `.claude/skills/token-ronin/`。当前尚未替你安装或修改配置。

也可以用一键安装脚本（目标已存在时拒绝覆盖）：Windows 运行 `.\install.ps1`，macOS/Linux 运行 `./install.sh`。

Windows PowerShell（先检查同名目录是否已存在）：

```powershell
Test-Path "$HOME\.claude\skills\token-ronin"
```

返回 `False` 后，从本项目的父目录复制：

```powershell
Copy-Item -Recurse .\TokenRonin "$HOME\.claude\skills\token-ronin"
```

如果已经存在同名目录，先备份或选择其他安装名，不要直接覆盖。

## 使用

```text
/token-ronin 修复登录页校验错误，补充回归测试
```

也可以在请求中明确说“用省流方式完成这个修复”。运行结束后通常只需“修改、验证、注意”三部分，不必展示所有工具过程。

### 大命令输出

在任意项目目录调用已安装工具（`<SKILL_DIR>` 替换为 Skill 的实际目录）：

```powershell
python "<SKILL_DIR>\scripts\lean_output.py" run --root . -- python -m pytest
```

处理已有输出：

```powershell
python "<SKILL_DIR>\scripts\lean_output.py" compress --file .\test-output.log --query "TypeError" --root .
```

恢复完整原文：

```powershell
python "<SKILL_DIR>\scripts\lean_output.py" retrieve --id <artifact-id> --root .
```

按原始行号恢复局部：

```powershell
python "<SKILL_DIR>\scripts\lean_output.py" retrieve --id <artifact-id> --start 100 --end 180 --root .
```

`run` 透传命令退出码，标准错误不丢；输出过大时返回精简视图，原文默认保存在当前项目的 `.lean-dev/originals/`，不会自动上传或删除。

## 安全与隐私

- 原文可能包含密钥、个人信息或私有代码，应将 `.lean-dev/` 加入项目的 `.gitignore`。保留数量有上限：默认最多保留 50 个原文（最旧的先删），可用环境变量 `LEAN_DEV_MAX_ARTIFACTS` 调整，设为 `0` 关闭自动清理。
- 不压缩不等于可公开；工具不会联网，但宿主模型如何处理返回片段取决于你的模型配置。
- `run` 会执行你明确给出的命令，不会将其转换为安全命令；权限要求不变。
- 未提供自动权限修改。Claude Code 可使用官方 `/fewer-permission-prompts` 分析常用只读命令，仍须人工审核。

## 离线验证

```powershell
python -I -m unittest discover -s tests -v
```

只需 Python 3.10+ 标准库。测试覆盖文本保留、局部恢复、JSON、diff、退出码、文件安全和 Skill 基本结构；不会调用模型或联网。

当前结果：20 项通过，1 项跳过（当前 Windows 账户不支持符号链接，未实测该防护分支）。另完成了一次 1,502 行长日志的 CLI 演示：34,947 字节原文生成 405 字节视图，错误信息与退出码保留，原文局部恢复成功。这只说明该样例的字节变化，不代表 token、费用或其他项目的实际效果。

## 参考与差异

设计灵感：

- **Caveman**：结论先行、保护代码与否定词、过程少直播、保留原文。
- **Aider**：先索引/定位，再读必要代码；当前实现使用搜索而非 PageRank 代码地图。
- **OpenHands**：任务状态和原始信息分离、保护关键上下文；当前不接管宿主事件历史。
- **context-mode / Headroom**：按内容类型提供精简视图、原文可恢复；当前是显式 CLI，而非全局插件/代理。
- **Claude Code 权限优化**：精确只读白名单，不以“省流”为名放宽全部权限。

许可证为本项目 MIT；各参考项目有各自许可证，本项目没有复制其源码。
