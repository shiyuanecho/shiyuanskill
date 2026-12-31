# shiyuanSkill

面向小学、初中、高中学习者的个人 AI 学习助理 Skill。

核心只有一条主线：**带着你一步步把一道错题或难题自己想明白，做完留下记录和自查规矩，下次直接接着巩固。** 前三步不给答案、不代写，先一步一问带着思考，再只讲没弄懂的那一步，最后配同类题检验。

---

## 一、怎么安装（最简单的办法）

### 如果你用的是本地 AI 助手（WorkBuddy、Claude Code、Codex、Cursor 等）

不需要懂命令，直接把下面这段话**复制粘贴发给你的 AI 助手**，它自己会帮你装好：

```text
请帮我安装 shiyuanSkill 学习助理（仓库地址：https://github.com/shiyuanecho/shiyuanskill）。
请按下面顺序帮我装好：
1. 优先运行 npx skills add shiyuanecho/shiyuanskill 安装；
2. 如果 npx 跑不通或连不上 GitHub，请改用 git clone 克隆仓库（官方地址 https://github.com/shiyuanecho/shiyuanskill.git ，连不上可试国内镜像 https://gitclone.com/github.com/shiyuanecho/shiyuanskill.git 或 https://kkgithub.com/shiyuanecho/shiyuanskill.git），把里面 skills/ 下的 shiyuanskill、study-material、study-textbook-download、study-question-bank、study-worksheet、study-tool-builder、shiyuanskill-update 七个文件夹装到你的 Skill 目录；
3. 装好后帮我检查本地有没有建「学习区」文件夹（~/.shiyuanskill/config.json）；如果还没建，先问我 4 件事（怎么称呼我/昵称、现在几年级上册还是下册、主要学哪几科、所在省市或课本版本），确认后一步帮我建好桌面「学习区」（或我指定的位置）并按需下载对应的电子课本和练习题库，建好后再问我要不要顺手打开本地学习工作台。
```

装好后**新开一次对话**，像平时说话一样发作业、错题或课本照片就能直接用。

### 如果你用的是网页端或手机端 AI（豆包、元宝、扣子、ChatGPT、Claude 等）

1. 在平台里新建一个智能体（或助手 / 项目）；
2. 打开本仓库的 `skills/shiyuanskill/SKILL.md`，把正文复制粘贴到智能体的「指令 / 系统提示词」里；
3. 如果平台支持上传知识库文件，把 `skills/shiyuanskill/references/` 里的 14 个文档传进去（不支持上传也没关系，`SKILL.md` 已内置学情全面诊断、五步辅导、作业核对、阶段复盘自检和存档块完整骨架，单贴也能稳跑核心流程）；
4. 每次学完复制 AI 末尾的「学情存档块」存进备忘录，下次继续学之前粘贴发给它就行。

### 以后怎么更新

- 本地 AI 助手：直接对 AI 说一句 **「帮我更新一下 shiyuanskill」** 就行。它会自动检查新版（连不上 GitHub 时自动尝试国内镜像），**绝不会动你的错题记录和学习档案**。
- 网页端 / 手机端：把新版 `SKILL.md` 重新粘贴替换进去即可，备忘录里的「学情存档块」不用动。

---

## 二、装好后能做什么

直接用自然语言开口就行，不用记命令：

| 学习场景 | 怎么说 | 会得到什么 |
| --- | --- | --- |
| 学情全面诊断（首位入口） | 「帮我全面诊断一下现在的数学情况」「查清哪些会了哪些没会」 | 有记录直接汇总、有旧卷直接拆、没材料先出 5 道格式统一的体检题（附复制填空模板与「确定会/不确定」标记），输出一张总表看清全部对错的零重复诊断报告，本地默认生成白底 HTML |
| 日常作业核对 | 拍一页写完的作业发给 AI | 先逐题核对、标出字迹不清的地方，再挑 1 到 2 道值得弄懂的题进辅导 |
| 错题与难题辅导 | 「这道题错了 / 不会」 | 五步一问一答互动，前三步不给答案，第四步只讲没弄懂的那一步，第五步出同类变式题验收 |
| 阶段复盘自检 | 「帮我做一次阶段复盘」「看看我今天/这周学得怎么样」 | 1 分钟 4 行客观实况卡：实际做了几道题、哪块已经独立做对、哪项还没完全掌握、接下来优先练哪 1 件事（只讲客观事实） |
| 课前预习 / 学新课 | 「明天要学这一节」+ 拍课本 | 建区时可按年级自动从独立课包库 `shiyuanecho/shiyuan-lessons` 拉取预制轻量 `.md` 源稿并在本地渲染成纯白底预习卡与新课讲义（未覆盖课次按课本即时生成），支持浏览器勾选填答和 A4 双面打印 |
| 巩固练习 / 单元摸底 | 「练几道」「测一下第三单元」 | 有错题记录时按薄弱点出变式卷；没有记录时自动出 5 道摸底题定位薄弱点 |
| 记忆抽背 / 默写 | 「背单词」「默写古诗」「抽背历史」 | 遮盖快抽、易混对比、错项循环复测，并可生成带语音朗读与自测核对的对折听写单 |
| 阅读理解与作文 | 「这篇阅读没答全」「帮我看看作文」 | 拆审题、找文本依据、抓最小改动，不替你代写 |
| 试卷分析与短周期打卡规划 | 发一张考完的试卷，或说「考前这 5 天怎么冲刺」 | 拆解错因、沉淀考前个人避坑卡，按 1 周跟学、考前 3–14 天冲刺或寒暑假短期排出带防崩预案的打卡表 |
| 精确几何与交互动态演示 | 出题讲题涉及精确比例/角度图形，或需要动态演示函数调参、动点行程、动态电路、立体几何截面 | 静态图按数值公式精确算坐标转 2 倍白底 PNG；动态机理一键生成零依赖离线交互 SVG 演示页（支持滑块调参、先猜后看、步骤联动） |
| 全国小初高课本与首启建区 | 「我上高一，在浙江，学语数英物化」「帮我下载江苏初二数物英课本」 | 首启一键按年级与学科建好学习区并按需下载当期电子课本，覆盖小学、初中（含五·四学制）、高中全九科及全国 31 省市区主流版本（优先 2022 课标新版，分卷 PDF 自动无损拼合） |
| 开源题库下载与按知识点抽题 | 「帮我下载小学数学题库」「按面积知识点抽 5 道题」 | 从开源结构化题库按学段/学科下载校验存进「学习区/原件/题库/」（覆盖小初高 33 包 22,461 题，含高考真题、竞赛题、应用题与分科知识点题），支持本地按年级/册次/知识点秒级抽题做练习、摸底或变式母题 |
| 字词默写与描红字帖（工具类） | 拍课本词语表、写字表或英语单词表，说「做成可打印练习单 / 默写单 / 描红字帖」 | 一键生成 A4 竖版语文字词练习单（田字格+多音字+组词）、英语四线三格默写单（带免费美音朗读与自动听写）或带笔顺的同步生字描红字帖，支持 HTML 打印与 PDF 导出 |
| 学习工具开发（带案例库） | 「我想做一个口算计时器 / 错题闪卡 / 专属学习工具」或「把这个开源项目收进案例库」 | 先从自研 + GitHub 开源案例库匹配最接近的交互思路，快速做出纯白底单文件 HTML 1.0 并自动存进「学习区/工具/」，刷新工作台即可直接打开使用 |
| 本地可视化学习工作台 | 「帮我打开学习工作台」 | 自动按五步学习闭环启动本机 8888 网页工作台（零依赖，程序与学习区完全分离），左侧目录直接预览全部诊断报告、学案、错题简报、原件与工具项目；支持 Mac/Windows 双击启动，随 `shiyuanskill` 一键更新 |

---

## 三、双模式自动适配

| 运行环境 | 学习记录怎么存 | 学习卡片怎么交 |
| --- | --- | --- |
| **本地文件模式**（WorkBuddy、Claude Code、Codex、Cursor、Antigravity 等） | 自动在本地学习区按需建夹（不预先铺空目录），外层附 1 份大白话 `学习近况总览.md`，单题必存 `.md` 供总复习调取，支持多档案分开建档 | 学案卡片保存 `.md` 并自动渲染成可勾选、可存进度、可一键回传 AI 批改、可导出 PDF 打印的 `.html`（单题错题简报按需渲染网页，平时不弹窗打扰） |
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

再把 `skills/` 下的 `shiyuanskill`、`study-material`、`study-textbook-download`、`study-question-bank`、`study-worksheet`、`study-tool-builder`、`shiyuanskill-update` 放到你所用智能体的 Skill 目录（如 `~/.agents/skills/`、`~/.workbuddy/skills/`、`~/.claude/skills/`、`~/.codex/skills/`）。

---

## 五、仓库结构

```text
skills/
├── shiyuanskill/                     主 Skill（单包自包含，核心学习助理）
│   ├── SKILL.md                      总入口：双模式自适应、小初高学段策略、情绪止损、学科路由
│   ├── version.json                  当前版本号与更新说明
│   ├── assets/textbook-outlines/     内置已核对课本结构大纲库（按需随首启自动复制到学习区）
│   ├── references/                   14 份分场景流程与规范（含首位学情全面诊断、精确绘图与交互 SVG 动态演示），按需加载
│   ├── scripts/                      本地可选增强脚本（bootstrap_study.py 首启建区、fetch_lesson_pack.py 预制课包拉取、render.py 网页与 PDF 渲染、interactive_demo.py 交互动画、math_figure.py 精确绘图、record_session.py 自动落档等）
│   └── workbench/                    本地 8888 可视化学习工作台（零依赖，程序与学习区分离）
├── study-material/                   配套取材工具（课本照片/PDF 归档 + 人教社电子教材备选获取）
├── study-textbook-download/          全国小初高电子课本批量下载（双源合并 2,027+ 册、全国 31 省版本对照、高中九科、五·四学制、分卷自动拼合）
├── study-question-bank/              开源题库下载与抽题（小初高 33 包 22,461 题 + SHA-256 校验 + 本地按知识点检索）
├── study-worksheet/                  配套打印工具（词语表/单词表/写字表 → A4 练习单、四线三格默写单、描红字帖）
├── study-tool-builder/               学习工具开发（自研 + 开源案例库 → 纯白底单文件离线 HTML 1.0）
└── shiyuanskill-update/              安全更新助手（自动适配安装方式 + 国内镜像兜底 + 失败自动回滚）
```

---

## 六、致谢与来源说明

- `skills/study-material/` 中的人教社电子教材备选获取能力，底层调用开源项目 **[FreePEP](https://github.com/siknet/FreePEP)**（原作者：**[siknet](https://github.com/siknet)**，MIT 协议）。本仓库未直接搬运其源码，仅保留薄封装脚本并在首次使用时按需拉取至本机缓存目录（依赖 `playwright`、`Pillow`、`cryptography` 与 `playwright install chromium`）。
- `skills/study-textbook-download/` 的双源教材镜像来自 GitHub 开源整理库 **[China-Textbook-New](https://github.com/NBrangerF/China-Textbook-New)** 与 **[TapXWorld/ChinaTextbook](https://github.com/TapXWorld/ChinaTextbook)**；仓库内仅存放轻量目录索引，不打包、不二次托管任何 PDF 原件。
- `skills/study-question-bank/` 的开源题库来源为 **[margrop/wrong-notebook-question-bank](https://github.com/margrop/wrong-notebook-question-bank)**（工具与索引遵循 MIT 协议；各题库数据沿用原来源许可：`gaokao` Apache-2.0、`tal-scq5k` MIT、`cmath` CC-BY-4.0、`taxonomy` 与 `ai-math-thinking` CC-BY-NC-4.0 非商业许可，仅限个人学习自用）。
- 教材版权归人民教育出版社及相应版权方所有。该能力仅作个人学习时的备选工具，请优先使用纸质课本、学校电子版或国家中小学智慧教育平台，下载内容仅供个人自用，不传播、不销售。
