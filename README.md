# shiyuanSkill

面向小学、初中、高中学生与家长的个人 AI 学习助理 Skill。

核心只有一条主线：**带着学习者把一道错题或难题从头想明白，做完留下记录，下次直接接着补。** 前三步不给答案、不代写，先引导思考再讲卡住的那一步；如果是家长陪孩子写作业，默认直接给家长一屏辅导手卡，照着说就能面对面带完，不用把家长当成中间传话筒。

---

## 一、能做什么

直接用自然语言开口就行，不用背命令：

| 学习场景 | 怎么说 | 会得到什么 |
| --- | --- | --- |
| 日常作业核对 | 拍一页写完的作业发给 AI | 先逐题核对、标出字迹不清的地方，再挑 1 到 2 道值得弄懂的题进辅导 |
| 错题与难题辅导（学生用） | 「这道题错了 / 不会」 | 五步一问一答引导，前三步不给答案，第四步只讲卡住的那一步，第五步出同类变式题验收 |
| 家长陪孩子辅导 | 「我替孩子问，这道题怎么教他」 | 一屏辅导手卡：先讲清孩子卡在哪、给家长避坑提醒，再给 3 步完整口语引导、卡住救场和 1 道验收题 |
| 课前预习 / 学新课 | 「明天要学这一节」+ 拍课本 | 一页能脱离课本直接读懂的预习卡或学课讲义，支持浏览器勾选填答和 A4 双面打印 |
| 巩固练习 / 单元摸底 | 「练几道」「测一下第三单元」 | 有错题记录时按薄弱点出变式卷；没有记录时自动出 5 道摸底题定位卡点 |
| 记忆抽背 / 默写 | 「背单词」「默写古诗」「抽背历史」 | 遮盖快抽、易混对比、错项循环复测，并可生成对折自测听写单 |
| 阅读理解与作文 | 「这篇阅读没答全」「帮我看看作文」 | 拆审题、找文本依据、抓最小改动，不替孩子代写 |
| 试卷分析与学习规划 | 发一张考完的试卷，或说「安排下周复习」 | 拆解错因、沉淀考前个人避坑卡，按考试倒计时排出可执行周计划 |
| 课本与学习材料准备 | 「帮我找七年级上册数学课本」或发课本照片 / PDF | 优先归档你手上的课本照片或 PDF；没有时自动尝试获取对应人教版电子课本或给出官方获取路径 |

---

## 二、仓库结构

仓库只保留运行所需的 Skill 文件，安装时一次带齐，日常使用无感切换：

```text
skills/
├── shiyuanskill/                     主 Skill（单包自包含，核心学习助理）
│   ├── SKILL.md                      总入口：双模式自适应、家长一屏手卡、小初高策略、情绪止损、学科路由
│   ├── references/                   按任务按需读取，不一次性占满上下文
│   │   ├── case-schema.md            学情档案、七类错因与考前自查清单规范
│   │   ├── page-spec.md              9 类学习卡片排版与交互规范
│   │   ├── homework.md               日常作业拍照核对
│   │   ├── preview.md                课前预习卡
│   │   ├── learn.md                  学课讲义
│   │   ├── tutor.md                  错难点五步辅导 + 家长一屏手卡 + 止损规则
│   │   ├── drill.md                  巩固练习卷 + 无记录 5 道摸底自测
│   │   ├── exam.md                   试卷分析报告 + 考前避坑卡回写
│   │   ├── plan.md                   学习规划打卡表
│   │   ├── memory-recall.md          英语词句、古诗文、政史地生记忆提取引擎
│   │   └── reading-writing.md        语文、英语阅读与写作、文科材料题引擎
│   └── scripts/                      可选本地增强脚本（无 Python 环境时自动降级，不影响主流程）
│       ├── render.py                 把 Markdown 渲染成交互式白底网页与 A4 打印 PDF（内置离线公式排版）
│       └── pdfshot.py                跨平台课本 PDF 截图（自动探测 pymupdf / pdftoppm / macOS Quartz）
└── study-material/                   配套取材能力（本地课本照片/PDF 归档 + 人教社电子教材备选获取）
    ├── SKILL.md                      取材流程与质量核查规则
    ├── references/sources.md         覆盖边界、已知限制与版权说明
    └── scripts/textbook.py           基于开源项目 FreePEP 的薄封装脚本（首次按需拉取到本机缓存）
```

---

## 三、双模式自动适配（跨智能体平台）

| 运行环境 | 学习记录怎么存 | 学习卡片怎么交 |
| --- | --- | --- |
| **本地文件模式**（WorkBuddy、Claude Code、Codex、Cursor、Antigravity 等支持读写本地文件的平台） | 自动在本地学习区建档并持续更新（路径记在 `~/.shiyuanskill/config.json`） | 保存 `.md`，有 Python 时自动渲染成可勾选、可存进度、可一键复制结果发给 AI、可导出 PDF 打印的 `.html` |
| **纯对话通用模式**（豆包、元宝、扣子、ChatGPT、Claude 网页或手机端等无本地权限的平台） | 不要求建文件夹，对话末尾自动生成「学情存档块」，下次粘贴即可续接 | 直接在对话里输出结构清晰的 Markdown 学习卡片 |

---

## 四、怎么安装使用

### 方式一：一键命令安装（支持 `skills` CLI 的平台）

如果你使用的是 Claude Code、Codex、Cursor、WorkBuddy 等支持开源 Skill 生态的工具，直接在终端运行：

```bash
npx skills add shiyuanecho/shiyuanskill
```

### 方式二：下载仓库或压缩包，导入本地智能体

1. 下载本仓库，取出 `skills/` 下的 `shiyuanskill/`（如需配套教材获取能力，可一并放入 `study-material/`）。
2. 复制到你所用智能体的 Skill 目录，例如：
   - 通用 Agents：`~/.agents/skills/`
   - Claude Code：`~/.claude/skills/`
   - WorkBuddy：`~/.workbuddy/skills/`
   - Codex：`~/.codex/skills/`
3. 也可以在本地仓库目录里用软链接入，后续拉取更新自动生效：
   ```bash
   ln -sfn "$PWD/skills/shiyuanskill" ~/.agents/skills/shiyuanskill
   ln -sfn "$PWD/skills/study-material" ~/.agents/skills/study-material
   ```

### 方式三：网页端 / 手机端纯对话平台（豆包、元宝、扣子、ChatGPT、Claude 等）

不需要安装命令行工具，也不需要配置 Python：

1. 在平台里新建一个专属智能体（或新建项目 / 对话）。
2. 把 `skills/shiyuanskill/SKILL.md` 的正文放进系统提示词（指令区）。
3. 把 `skills/shiyuanskill/references/` 里的文档上传到该智能体的知识库（如果平台不支持上传文件，直接用 `SKILL.md` 也能跑通核心流程）。
4. 每次聊完，复制 AI 末尾给出的「学情存档块」存到备忘录；下次继续学习时先粘贴发给它。

---

## 五、本地学习区目录（仅本地文件模式使用）

在支持本地读写的平台上，AI 会自动帮你维护以下三层目录（默认位置可自定义）：

```text
学习区/
├── 原件/        课本、试卷、错题照片、讲题原话（只读不改）
├── 档案/        学生信息、知识点掌握情况、错题台账、课时进度、考前自查清单
└── 产出/        预习卡、学课讲义、错题简报、巩固练习卷、试卷分析、规划打卡表、避坑卡、听写单、复习卡
```

详细档案字段见 [`skills/shiyuanskill/references/case-schema.md`](skills/shiyuanskill/references/case-schema.md)。

---

## 六、致谢与来源说明

- `skills/study-material/` 中的人教社电子教材备选获取能力，底层调用开源项目 **[FreePEP](https://github.com/siknet/FreePEP)**（原作者：**[siknet](https://github.com/siknet)**，MIT 协议）。本仓库未直接搬运其源码，仅保留薄封装脚本并在首次使用时按需拉取至本机缓存目录（依赖 `playwright`、`Pillow`、`cryptography` 与 `playwright install chromium`）。
- 教材版权归人民教育出版社及相应版权方所有。该能力仅作个人学习时的备选工具，请优先使用纸质课本、学校电子版或国家中小学智慧教育平台，下载内容仅供个人自用，不传播、不销售。
