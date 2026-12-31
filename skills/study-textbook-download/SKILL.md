---
name: study-textbook-download
description: 从双开源 GitHub 教材镜像库（国家中小学智慧教育平台整理的 PDF）按地区、学段（小学/初中/高中/五·四学制）、年级、科目、版本直链下载整本电子课本，优先 2022 新课标修订版并自动拼接分卷 PDF，支持校验与断点续传，并可轻解析目录生成课本课次骨架。用户说“下载课本 / 下电子课本 / 下载某年级某科教材 / 下载高中课本 / 把课本下到学习区”时优先走这条稳定直链。用户手上已有照片/PDF 要归档查缺页时走 study-material。
metadata:
  study-handoff: |
    - 用户说“下载课本 / 下课本 / 电子课本下载 / 下载高中教材” → 先按地区、年级、科目列清单或确认范围，直接运行本 Skill 的下载脚本
    - 用户已有纸质书照片、本地 PDF、扫描件 → 转交 study-material 做归档与质量清单，不用重复下载
    - 下完课本要出现在学习助理首页/原件里 → 默认放进 <学习区>/原件/课本/教材库，按需轻解析目录写入 档案/课本结构
    - 交付物 → 可核对的 PDF 绝对路径清单 + 新下/跳过/失败数量；不编造不存在的版本
---

# study-textbook-download：全国小初高电子课本批量下载

你负责**又快又稳地把全国各地区、小初高（含五·四学制）的整本 PDF 课本按需下到本地**。

底层采用**双源合并**策略，零第三方依赖（仅 Python 标准库）：
1. **第一源（优先）**：[NBrangerF/China-Textbook-New](https://github.com/NBrangerF/China-Textbook-New)（一至九年级 239 册，其中 189 册为 2022 课标修订版，带精确 SHA-256 校验）；
2. **第二源（全覆盖扩展）**：[TapXWorld/ChinaTextbook](https://github.com/TapXWorld/ChinaTextbook)（已内置离线索引 `references/tapx_catalog.json`，共 **2,027 册**），完整补齐：
   - **高中全九科**（语文、数学、英语、物理、化学、生物学、历史、地理、思想政治，以及信息技术/通用技术/体音美，含必修与选择性必修）；
   - **全国 31 省市区地方版本**（北师大、苏教/苏科、沪教/沪科技/沪外教、浙教/浙科、外研社、译林、鲁教/鲁科、青岛、冀教/冀少、湘教/湘少、粤教/粤人、西师大/西南大学、华东师大、北京版、闽教、陕旅、科普、川教、教科、中图、晋教、商务星图、济南版、重庆大学版、人教 A/B 版等）；
   - **五·四学制**（上海、山东与黑龙江部分地市）与**小学一年级起点英语**；
   - 超 50 MB 的多卷分割文件（`.pdf.1`、`.pdf.2`...）下载后自动在本地按顺序无损拼接为完整 PDF 并校验文件头。

全国 31 省市区主流版本对照见 `references/regional-editions.md`（机器表 `references/regional_editions.json`）；背景事实、镜像策略与目录轻解析方法见 `references/source-and-toc.md`。

## 安装与路径约定（重要）

- **这个 Skill 是发给用户、下载到用户各自电脑使用的，不绑定某一台电脑的目录或软链接。**
- 本体放在 `shiyuanskill` 包的 `skills/study-textbook-download/` 里；用户安装到自己的智能体时复制或软链接到对应智能体的 skills 目录即可。
- 脚本和文档内**严禁写死本机绝对路径**：`<SKILL_DIR>` 用运行时本 `SKILL.md` 所在目录；下载目的地必须通过 `--study` 或 `--out` 传入。

## 和 study-material 怎么分工

| 用户情况 | 用哪个 |
| --- | --- |
| 「帮我下载三年级课本」「下高一浙江版语数英物化」「下江苏初二数物英」 | **本 Skill（优先）**，双源直链整本下载 + 校验 |
| 「我把课本拍下来了 / 这里有个 PDF 帮我理一下」——已有文件要归档查缺页 | 走 `study-material`（本地导入 + 质量检查） |
| 极少数区县自编或刚改版未收录的个别册次 | 如实列出未收录项，请用户自己上传 PDF 或拍照，绝不虚报或乱下错版 |

## 标准流程

`<SKILL_DIR>` 指本 `SKILL.md` 所在目录，`<学习区>` 指学习者的学习区目录。

### 第一步：先列清单确认范围（明确小单可直接下载）

支持按 `--region`（省或主要城市）自动推荐当地主流版本，也可直接用 `--edition` 指定全局或分科版本：

```bash
# 例 1：小学指定年级册次（自动包含统编语文 + 人教数学 + 人教 PEP 英语）
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --grade 三年级上册 --subjects 语文,数学,英语 --edition 人教版 --list

# 例 2：按地区自动匹配（江苏南京 -> 统编语文 + 苏教数学 + 译林英语）
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --grade 三年级上册 --subjects 语文,数学,英语 --region 南京 --list

# 例 3：高中按年级 + 地区（浙江高一 -> 统编语文 + 人教A数学 + 人教英物 + 苏教化学）
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --stage 高中 --grade 高一 --subjects 语文,数学,英语,物理,化学 --region 浙江 --list

# 例 4：五·四学制（山东青岛初一 / 七年级上册）
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --grade 七年级上册 --subjects 数学,英语,地理 --region 青岛 --system 五四 --list

# 例 5：分科精确指定版本
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --stage 高中 --grade 高一 --subjects 语文,数学,英语 \
  --edition "数学:人教B版,英语:北师大版" --list
```

规则：
- 若用户给了省/市但未给具体版本，先用 `--region` 列出当地默认版本清单并提醒一句「同省不同学校可能有差异，核对一下封面版本对不对」；用户一次说清了明确范围（如「高一人教 A 版数学必修第一册」），可直接下载。
- **全国统编三科自动保留**：传 `--edition 人教版` 同时选了 `语文,数学` 时，脚本会自动保留语文的 `统编版`，不会把语文误过滤掉。
- 默认存放位置：`--study "<学习区>"` 存到 `<学习区>/原件/课本/教材库/<学段>/<科目>/<版本>/原文件名.pdf`，工作台会自动识别对应学科与年级册次。

### 第二步：下载并核对

去掉 `--list`，加上 `--json` 执行下载：

```bash
python3 "<SKILL_DIR>/scripts/download_textbooks.py" \
  --study "<学习区>" --grade 初二上册 --subjects 语文,数学,英语,物理 --region 江苏 --json
```

常用参数一览：
- `--stage`：`小学` / `初中` / `高中`（可省略，会自动从 `--grade` 推断）。
- `--grade`：支持数字 `1..12` 或中文 `一年级..九年级`、`初一..初三`、`高一..高三`，也支持直接带册次如 `二年级上册`。高中按 `--grade 高一` 默认匹配必修第一/二册（含语文必修上/下），`--grade 高二` 匹配选择性必修；想看高中某科全部册次只传 `--stage 高中` 即可。
- `--volume`：册次筛选，如 `上册`、`下册`、`全一册`、`必修`、`必修第一册`、`选择性必修`。
- `--subjects`：科目逗号分隔，支持简称（`生物` 自动匹配 `生物学`，`政治`/`道法` 自动匹配 `道德与法治` 与 `思想政治`）。
- `--region`：省/直辖市/主要地级市名称（见 `references/regional-editions.md`）。
- `--edition`：全局版本关键词或分科格式 `数学:北师大版,英语:外研社版`。
- `--system`：`六三` / `五四` / `all`（默认 `六三`，上海/山东/黑龙江传 `--region` 时自动切五四，若在山东/黑龙江读六三制则加 `--system 六三`）。
- `--source`：`auto`（默认，双源合并优先 2022 课标新版）/ `new` / `tapx`。

脚本行为：
- 多镜像容灾：`gh-proxy.com` → `fastly.jsdelivr.net` → 官方 `raw.githubusercontent.com` / `releases`。
- 断点续传：已存在且校验有效的 PDF 自动跳过，重跑无副作用。
- 分卷自动拼合：`TapXWorld` 超过 50 MB 的分卷（`.pdf.1`、`.pdf.2`...）下载后自动按序拼接并做 `%PDF-` 文件头校验，失败不留残缺文件。

### 第三步：报告真实结果

按 JSON 如实报告：**新下 X 本、跳过 Y 本、失败 Z 本**，列出成功 PDF 的路径（按科目归类），失败或未收录项写出具体原因与替代办法（请用户上传 PDF 或拍照走 `study-material`）。**绝不把失败或未收录的书说成下好了。**

### 第四步（按需）：轻解析目录进课次列表

需要工作台首页显示每节课课次列表时，先检查 `shiyuanskill/assets/textbook-outlines/` 里是否已有对应的内置已核对课本骨架；若没有，再按 `references/source-and-toc.md` 的轻解析方法从刚下载的 PDF 目录页抽取单元、课时与页码写入 `<学习区>/档案/课本结构/<科目>-<年级><册>-<版本>.md`（只读真实目录页，绝不编造课时或页码）。
