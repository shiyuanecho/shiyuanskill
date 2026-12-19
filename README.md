# shiyuanSkill

面向小学、初中、高中学生与家长的个人 AI 学习助理 Skill。

核心只有一条主线：**带着学习者把一道错题或难题从头想明白，做完留下记录，下次直接接着补。** 前三步不给答案、不代写，先引导思考再讲卡住的那一步；如果是家长陪孩子写作业，默认直接给家长一屏辅导手卡，照着说就能面对面带完，不用把家长当成中间传话筒。

---

## 一、怎么安装（最简单的办法）

### 如果你用的是本地 AI 助手（WorkBuddy、Claude Code、Codex、Cursor 等）

不需要懂命令，直接把下面这段话**复制粘贴发给你的 AI 助手**，它自己会帮你装好：

```text
请帮我安装 shiyuanSkill 学习助理（仓库地址：https://github.com/shiyuanecho/shiyuanskill）。
请按下面顺序帮我装好：
1. 优先运行 npx skills add shiyuanecho/shiyuanskill 安装；
2. 如果 npx 跑不通或连不上 GitHub，请改用 git clone 克隆仓库（官方地址 https://github.com/shiyuanecho/shiyuanskill.git ，连不上可试国内镜像 https://gitclone.com/github.com/shiyuanecho/shiyuanskill.git 或 https://kkgithub.com/shiyuanecho/shiyuanskill.git），把里面 skills/ 下的 shiyuanskill、study-material、shiyuanskill-update 三个文件夹装到你的 Skill 目录；
3. 装好后告诉我一声，我直接开始用。
```

装好后**新开一次对话**，像平时说话一样发作业、错题或课本照片就能直接用。

### 如果你用的是网页端或手机端 AI（豆包、元宝、扣子、ChatGPT、Claude 等）

1. 在平台里新建一个智能体（或助手 / 项目）；
2. 打开本仓库的 `skills/shiyuanskill/SKILL.md`，把正文复制粘贴到智能体的「指令 / 系统提示词」里；
3. 如果平台支持上传知识库文件，把 `skills/shiyuanskill/references/` 里的 11 个文档传进去（不支持上传也没关系，`SKILL.md` 已内置五步辅导、家长手卡、作业核对和存档块完整骨架，单贴也能稳跑核心流程）；
4. 每次学完复制 AI 末尾的「学情存档块」存进备忘录，下次继续学之前粘贴发给它就行。

### 以后怎么更新

- 本地 AI 助手：直接对 AI 说一句 **「帮我更新一下 shiyuanskill」** 就行。它会自动检查新版（连不上 GitHub 时自动尝试国内镜像），**绝不会动孩子的错题记录和学习档案**。
- 网页端 / 手机端：把新版 `SKILL.md` 重新粘贴替换进去即可，备忘录里的「学情存档块」不用动。

---

## 二、装好后能做什么

直接用自然语言开口就行，不用记命令：

| 学习场景 | 怎么说 | 会得到什么 |
| --- | --- | --- |
| 日常作业核对 | 拍一页写完的作业发给 AI | 先逐题核对、标出字迹不清的地方，再挑 1 到 2 道值得弄懂的题进辅导 |
| 错题与难题辅导（学生用） | 「这道题错了 / 不会」 | 五步一问一答引导，前三步不给答案，第四步只讲卡住的那一步，第五步出同类变式题验收 |
| 家长陪孩子辅导 | 「我替孩子问，这道题怎么教他」 | 一屏辅导手卡：写清孩子卡在哪、给家长托底的原题底牌、避坑提醒，再给 3 步完整口语引导、卡住救场和 1 道验收题 |
| 家长 1 分钟学情查岗 | 「我是家长，看看他今天/这周学得怎么样」 | 4 行客观实话卡：实际做了几道题、哪块独立掌握（供具体表扬）、哪项待周末复测、家长只需配合的 1 件 5 分钟小事（不挑起家庭争吵） |
| 课前预习 / 学新课 | 「明天要学这一节」+ 拍课本 | 一页能脱离课本直接读懂的预习卡或学课讲义，支持浏览器勾选填答和 A4 双面打印 |
| 巩固练习 / 单元摸底 | 「练几道」「测一下第三单元」 | 有错题记录时按薄弱点出变式卷；没有记录时自动出 5 道摸底题定位卡点 |
| 记忆抽背 / 默写 | 「背单词」「默写古诗」「抽背历史」 | 遮盖快抽、易混对比、错项循环复测，并可生成对折自测听写单 |
| 阅读理解与作文 | 「这篇阅读没答全」「帮我看看作文」 | 拆审题、找文本依据、抓最小改动，不替孩子代写 |
| 试卷分析与短周期打卡规划 | 发一张考完的试卷，或说「考前这 5 天怎么冲刺」 | 拆解错因、沉淀考前个人避坑卡，按 1 周跟学、考前 3–14 天冲刺或寒暑假短期排出带防崩预案的打卡表 |
| 课本与学习材料准备 | 「帮我找七年级上册数学课本」或发课本照片 / PDF | 优先归档你手上的课本照片或 PDF；没有时自动尝试获取对应人教版电子课本或给出官方获取路径 |

---

## 三、双模式自动适配

| 运行环境 | 学习记录怎么存 | 学习卡片怎么交 |
| --- | --- | --- |
| **本地文件模式**（WorkBuddy、Claude Code、Codex、Cursor、Antigravity 等） | 自动在本地学习区按需建夹（不预先铺空目录），外层附 1 份大白话 `学习近况总览.md`，单题必存 `.md` 供总复习调取，支持多孩家庭分开建档 | 学案卡片保存 `.md` 并自动渲染成可勾选、可存进度、可一键回传 AI 批改、可导出 PDF 打印的 `.html`（单题错题简报按需渲染网页，平时不弹窗打扰） |
| **纯对话通用模式**（豆包、元宝、扣子、ChatGPT、Claude 网页或手机端等） | 不要求建文件夹，对话末尾自动生成「学情存档块」，下次粘贴即可续接 | 直接在对话里输出结构清晰的 Markdown 学习卡片 |

---

## 四、给习惯手动操作的用户（可选）

如果你习惯自己敲命令安装，也可以直接运行：

```bash
# 一键安装
npx skills add shiyuanecho/shiyuanskill
```

或者手动克隆（国内连不上 GitHub 时，可把地址里的 `github.com/` 换成 `gitclone.com/github.com/` 或 `kkgithub.com/`）：

```bash
git clone https://github.com/shiyuanecho/shiyuanskill.git
```

再把 `skills/` 下的 `shiyuanskill`、`study-material`、`shiyuanskill-update` 放到你所用智能体的 Skill 目录（如 `~/.agents/skills/`、`~/.workbuddy/skills/`、`~/.claude/skills/`、`~/.codex/skills/`）。

---

## 五、仓库结构

```text
skills/
├── shiyuanskill/                     主 Skill（单包自包含，核心学习助理）
│   ├── SKILL.md                      总入口：双模式自适应、家长一屏手卡、小初高策略、情绪止损、学科路由
│   ├── version.json                  当前版本号与更新说明
│   ├── references/                   11 份分场景流程与规范，按需加载
│   └── scripts/                      本地可选增强脚本（render.py 网页与 PDF 渲染、pdfshot.py 课本截图）
├── study-material/                   配套取材能力（课本照片/PDF 归档 + 人教社电子教材备选获取）
└── shiyuanskill-update/              安全更新助手（自动适配安装方式 + 国内镜像兜底 + 失败自动回滚）
```

---

## 六、致谢与来源说明

- `skills/study-material/` 中的人教社电子教材备选获取能力，底层调用开源项目 **[FreePEP](https://github.com/siknet/FreePEP)**（原作者：**[siknet](https://github.com/siknet)**，MIT 协议）。本仓库未直接搬运其源码，仅保留薄封装脚本并在首次使用时按需拉取至本机缓存目录（依赖 `playwright`、`Pillow`、`cryptography` 与 `playwright install chromium`）。
- 教材版权归人民教育出版社及相应版权方所有。该能力仅作个人学习时的备选工具，请优先使用纸质课本、学校电子版或国家中小学智慧教育平台，下载内容仅供个人自用，不传播、不销售。
