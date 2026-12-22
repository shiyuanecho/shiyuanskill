---
name: shiyuanskill-update
description: |
  shiyuanSkill 更新助手。用户说「更新 shiyuanskill」「升级 shiyuanskill」「把学习助理更新到最新版」「检查 shiyuanskill 更新」「学习助理有没有新版」或输入 /shiyuanskill-update 时使用。只更新 shiyuanecho/shiyuanskill 仓库内的 Skill 文件，绝不修改学习者的学习区档案与错题记录，也不动用户安装的其他 Skill。
  Check for updates or update shiyuanskill safely from GitHub (with automatic domestic mirror fallback) or from a local shiyuanskill.zip package.
---

# shiyuanskill-update：更新 shiyuanSkill

负责检查和更新 `shiyuanecho/shiyuanskill`（包含 `shiyuanskill`、`study-material`、`shiyuanskill-update`），全程自动适配安装方式和网络环境。

---

## 一、先判断运行环境

### 情况 A：纯对话网页端 / 手机端（豆包、元宝、扣子、ChatGPT 等，无本地命令执行权限）

不要尝试运行脚本，直接用大白话回复用户：

1. 告诉用户当前用的是网页端或手机端，无法自动覆盖更新；
2. 告知当前版本（读取本包里的版本说明）和最新仓库地址：`https://github.com/shiyuanecho/shiyuanskill`（如果国内打不开 GitHub，可尝试镜像地址 `https://kkgithub.com/shiyuanecho/shiyuanskill` 或向分享人获取最新 `shiyuanskill.zip`）；
3. 给出 3 步手动更新方法：
   - 打开最新版里的 `shiyuanskill/SKILL.md`，复制正文替换智能体的指令区；
   - 如果平台配了知识库，把最新版 `shiyuanskill/references/` 里的文档重新上传覆盖；
   - 提醒用户：备忘录里存的「学情存档块」完全不用动，更新后直接继续用。

### 情况 B：本地智能体（WorkBuddy、Claude Code、Codex、Cursor、Antigravity 等，支持本地命令）

按用户意图直接执行，**不要做多余的二次文字确认**（如果宿主软件弹出命令授权框，由用户直接点允许）：

1. **用户只问「有没有新版 / 当前是什么版本 / 更新了什么」**：只执行检查，不动文件：
   ```bash
   python3 "<本 SKILL.md 目录>/scripts/update.py" check
   ```
   把当前版本、线上最新版本和更新说明用大白话告诉用户；如果有新版，问一句要不要现在帮他更新。

2. **用户明确要求「更新 / 升级」**：直接执行更新：
   ```bash
   python3 "<本 SKILL.md 目录>/scripts/update.py" apply
   ```
   脚本会自动按顺序处理：
   - 如果是 Git 克隆安装的仓库且本地没有未提交改动：自动用 `git pull` 拉最新（官方连不上时自动换国内镜像）；
   - 如果是命令安装或解压压缩包安装的：自动从官方 GitHub 下载最新包，连不上时自动轮询国内镜像（`ghfast.top`、`kkgithub.com`、`gitclone.com`），校验完整后再安全替换；失败会自动还原旧版。

3. **用户发来一个本地新的 `shiyuanskill.zip` 让帮忙升级**：
   ```bash
   python3 "<本 SKILL.md 目录>/scripts/update.py" apply --from-zip "<压缩包绝对路径>"
   ```

---

## 二、回复规范（只说大白话，不贴终端报错日志）

- **已经是最新版**：
  > 你的 shiyuanskill 已经是最新版（v{版本}），暂时不用更新。

- **更新成功**：
  > shiyuanskill 已经更新完成（v{旧版本} → v{新版本}）。本次更新内容：{简短说明}。学习者的学习区文件、错题本和配置都原封不动，没有被修改。你新开一次对话就能直接用上新版本。

- **更新失败（网络不通 / 本地有未提交改动 / 权限不足）**：
  > 这次没能更新成功：{用一句大白话说明原因}。放心，你原来的旧版本和学习者的学习记录都没有受任何影响。{给一句下一步做法，例如：如果网络暂时打不开 GitHub，可以稍后再试，或者拿到最新的 shiyuanskill.zip 后直接发给我，我帮你本地替换。}

不要把整段终端堆栈直接甩给用户，除非用户主动要求查看详细日志。

---

## 三、严格边界

- 只更新 `shiyuanskill`、`study-material`、`shiyuanskill-update` 这三个目录，**绝不更新或删除用户安装的其他 Skill**。
- **绝不触碰** `~/.shiyuanskill/config.json`、用户的 `{学习区}/` 目录、`~/.cache/study-skill/` 缓存目录。
- **绝不使用**全局 `npx skills update`（避免误更新用户的其他 Skill）。
- 不创建后台定时任务、开机自启或自动静默更新钩子。
