# 5. 成果生成

关系树的内容与语义标记见[关系树任务](../copy/tree.md#关系树)，显示要求见本页[展示标准](#展示标准)。生成器将围栏标签保存为 `data-tree-label`，将语义标记转为 `data-tree-role`。无脚本及打印时保留全部树的内容。

## 1. 准备、运行与交接

- 本步stage_id为generate。
- 输入为已通过预检及公开R复核的唯一正式脚本、当前raw、已通过[内容审核](03-copy.md#文案内容审核)的文案和变更影响；只读所选数据库差异说明中与本次生成有关的接口和支持范围。
- 保持已经裁决的定义，不在生成时重新研究或改写文案。

- 先按下方“文案读取与展示”接入输入、确认数据库参数。
- 新库首次接入或修改公共生成接口时，先在过程目录用覆盖实际时期、身份和结果类型的小样本及定稿文案，调用同一个公共生成器，确认笔记、当前模式的定义展示、图表和QA都能完整产出，再运行全量。
- 样本不替换正式raw或成果，不另写业务算法；已有适用的完整生成证据时沿用，不要求每个普通主题重复。
- 小样本只验证生成衔接，全量结果仍按第6步验证。

在Skill根目录运行：

```powershell
./scripts/run_r_definition.ps1 -WorkDir $Formal -Script $RFile -LogPrefix $LogPrefix -ProcessDir $Process -Config $Config -Database $Database
```

- 从头运行同一正式脚本，不另建第二份脚本或手改产物。
- 检查退出码和唯一当前日志。runner 默认覆盖当前日志；确需保留旧日志作对照时才传 `-ArchiveDir`。
- 公共生成器为每个最终变量生成定义内容；生成前比较实际文案输入，生成后自动提取实际展示的摘要、问卷、Criteria、小book和参考说明核对文字一致性，不另做一轮人工全文比对。
- 文本不一致不交付，需改字先回文案。
- 来源卡由正式来源关系生成。
- 文字一致不代表定义正确；计算、数据及整套产物的完整性由下一步结果验证负责。

- 通过后将当前产物和日志交[结果验证](06-results.md)。
- 失败只返回出错的输入、代码或生成部分，不重做无关探索下载。
- 下列接口、安装定位和样式用于接入或排查相应问题，不作为额外执行阶段。

- 正式目录保留本次下载包及原始 CSV、定稿文案、唯一正式 R、分析数据和分析字典两份表格、QA、按展示模式生成的HTML、完整笔记和唯一成功日志；过程记录放过程目录。
- 不另生成 README、重复报告或定义表中转文件。
- 正式 runner 默认限时 30 分钟，失败或超时后先查明原因，不自动重跑。

## 文案读取与展示

- 第3步规定了可选的“定义依据”及“题组 → 时期”问卷结构。
- 使用这些结构前，确认文案读取器保留定义依据的全部内容，生成器为每个题组分别生成时期标签，问卷检查按题组和时期定位证据。
- 旧的全局时期结构通过回归不证明新结构可用；不得把成分名称当作时期、静默丢弃定义依据，或为了适配旧程序把文稿改回整篇合并时期。
- 同一时期的题号在多个题组重复时，在对应questionnaire_evidence中用questionnaire_module填写文案题组名称；无歧义的旧记录可省略。
- 不能由检查器猜选其中一组。

后台调用 `copy <- read_definition_copy(analysis_vars)`，将 `display_policy = copy$display_policy` 传给 `render_definition_bundle()`；所有主题均生成完整 Criteria。
将 `criteria`、`criteria_intro`、`summary_entry`、`summary_insight_items`、`reference_lines`、`summary_selection`、`definition_basis` 传给现有生成器。
`definition_data$Criteria`、定义 HTML 和笔记使用同一份文案；不能另写正文或覆盖 `copy$summary_selection`。

| 输入情况 | 处理 |
| --- | --- |
| 新文案 | 从首个变量直接开始，`criteria_intro` 为空，不生成定义表前的共同说明；该参数仅兼容旧稿 |
| 没有参考资料 | `reference_lines` 为空，不生成空标题 |
| 新主题，或本次修改问卷展示 | 按第3步选定题组，写入文案，删除 R 中重复的问卷文字 |
| 不需要展示问卷 | `summary_selection` 为空，不生成空问卷块 |
| 旧主题只改其他内容，问卷未变 | 允许沿用既有 R 问卷 |
| 采用官方代码本 text 或已核实题意 | 按问卷规则逐题展示；查证原因保留在内部来源记录，不输出固定前缀或过程说明 |

问卷中的“各个时期的变量名：”行由读取器作为独立备注保留在题干后、选项前，使用公共小字号说明样式；不拼进题干，不由主题手写 HTML 或 CSS。

内容与输入格式见[文案写作](03-copy.md)，示例见[reader-copy](../../../templates/reader-copy.md)。

笔记不生成原始变量数量引导句或 dbCodeBook 来源目录导航（包括平铺路径和目录树）。来源核实仍按来源与下载规则执行。

## 数据库适配边界

- NHIS常规年度个人文件使用 `database="NHIS"`、明确 `dataset_id` 和 `cycle_order`。保留字符型ID、Wave_id、Survey_year；实际支持范围及FY/CY处理见[NHIS接口](../../databases/nhis/profile.md)。

- NHANES III主调查个人文件使用 `database="NHANESIII"` 及显式cycle_order；按已确认方案选择整体调查范围或两个抽样阶段。保留SEQN、原下载时期列和公开R中明确的YEAR；不将横断面抽样阶段当作随访波次。文件及范围见[NHANES III接口](../../databases/nhanesiii/profile.md)。

- NHANES普通来源使用 `database="NHANES"` 和显式 `cycle_order`；保留 `SEQN`、`YEAR` 的实际身份值，普通读取默认使用 `read.csv()`，确有保真或匹配需要时按实际问题指定类型。接口及适用范围见[NHANES流程](../../databases/nhanes/workflow.md)。

- MHAS已接入的个人文件使用 `database="MHAS"` 及已核实的 `cycle_order`。逐文件保留原名及字符身份；适用文件和组合边界见[MHAS流程](../../databases/mhas/workflow.md)。

- ELSA调用公共render_definition_bundle并设置database="ELSA"、cycle_order为已核实时期顺序，新输入保留ID/idauniq/Wave_id；旧Wave成果按[ELSA身份约定](../../databases/elsa/profile.md#1-基本身份)兼容读取。
- Full HRS用database="HRS"及本轮核实年份，保留字符型HHID/PN和year；不在主题复制渲染器。
- 顺序取自证据，不从非缺失行反推；概览和文件前缀随参数生成。

- SHARE、KLoSA与KNHANES的生成接口须显式指定database及cycle_order，身份与文件层级按[SHARE流程](../../databases/share/workflow.md)、[KLoSA流程](../../databases/klosa/workflow.md)、[KNHANES流程](../../databases/knhanes/workflow.md)执行。
- KLoSA还须显式传入与来源方案相同的language。
- 程序可运行不代表所有来源或主题已验收。

- CHNS同样须显式指定database及cycle_order；静态来源已由网站并入主表时直接使用；仍为独立文件时，生成前在公开R工作对象中接入，生成器只检查个人—年身份并投影WAVE为本地年份。
- 分文件完整检查与适用边界见[CHNS接口](../../databases/chns/profile.md)。

## 生成参数示例

下面仅示范参数，不替代完整业务定义及正式生成调用：

```r
# 名称逐项对应 analysis_vars；含义与分组取自本主题已核对的定义。
summary_meanings <- c(defined_a = "第一项定义变量的具体含义", defined_b = "第二项定义变量的具体含义")
summary_groups <- c(defined_a = "研究概念一", defined_b = "研究概念二")
# 按需传给 render_definition_bundle：
# summary_meanings = summary_meanings, summary_groups = summary_groups,
# display_policy = copy$display_policy,
# summary_selection = copy$summary_selection,
# definition_basis = copy$definition_basis,
# hist_mode = "linear"（默认）或有依据的 "zero_plus_log"
# hist_binwidth：仅在正式业务分组宽度已明确时传入；
# 未明确时省略，使用自动分箱。宽度已确定为1时才传入1；
# 不同变量使用不同宽度时，传按变量命名的向量。
```

- CHARLS 八个年份（2011、2013、2015、2018、2020、2021、2022、2023）是当前共同覆盖契约，不能依据本主题恰好出现的年份缩减。
- Full HRS 的年份覆盖由本轮实际选择的 Tracker、Core 与跨波次文件共同确定；地理等文件落后于 Tracker 时按结构性缺失处理，不把 RAND Wave 契约套到原始库。
- 升级新波次时先核实正式来源，再同步 renderer 契约与对应测试，运行完整回归后发布。各库文件族、产品路线及时期边界见对应数据库说明；本次验证只证明实际覆盖的范围。

## 正式输出与图表

### 周期展示

- `cycle_order` 表示本主题采用的数据时期，用于数据校验和事实统计。
- 周期小网格及组分表使用[完整展示周期](../../display-periods.json)。没有数据的周期保留空格，不新增样本或补值。
- 原数据含清单之外的已核实专项时期时，一并显示该时期。SHARE常规网格不固定加入生命史Wave 3；本主题确含Wave 3时保留它。
- 已有成品仅补空周期时，在 Skill 根目录使用 `& $Python scripts/definition_display.py periods --input <笔记或HTML> --database <数据库>`；沿用已有单元格和计数，不重算变量或重建工作簿。

### 数据表

最终分析数据表默认每人每期一行的长表。个人键和时期使用本数据库实际身份，不输出跨期宽表；同一人同一期不能重复。KNHANES 按当期受访者和调查期保存，不能据此把不同期受访者视为同一人。原始下载文件仍按实际结构原样保存。

已获用户确认保留家庭年度单位的 CHARLS 主题是显式例外：真实 `definition_search_record.json` 声明 `"analysis_unit": "household_period"` 与 `"identity_keys": ["householdid", "year"]`；其余主题省略声明或用 `"analysis_unit": "person_period"`，继续按个人期验收。家庭键在读取时均保留为字符（包括 year），非空且组合唯一，分析数据保留原始家庭年度键序列及全部行。个人 id 不是家庭键，可以不存在或缺失；若保留答卷人 id，仍须保留其原始字符串。不得为通过验收自动展开、去重、补行或修复身份值。正式 R 的后台 `render_definition_bundle` 调用必须显式填写 `analysis_unit = "household_period"` 和 `identity_keys = c("householdid", "year")`，与真实来源记录声明一致。来源检查器核对两者；正式 R 在 RStudio 独立运行时直接使用这两个参数，不依赖 runner 或本机过程目录。runner 额外将同一已校验记录绑定给渲染器做运行时对照。检查器通过现有 `--process-dir` 读取同一声明，分析数据与字典检查照常执行。


| 文件 | 内容 |
| --- | --- |
| `analysis_db_<主题>.xlsx` | 本次分析记录的身份、时期及最终结果；结果顺序与 `analysis_vars` 一致 |
| `analysis_codebook_<主题>.xlsx` | 最终结果的字典；变量及顺序与 `analysis_vars` 一致，不含身份或时期的字典行 |

正式只导出上表两份分析文件，不再写出 `db_<主题>.xlsx` 和 `codebook_<主题>.xlsx`。计算、来源映射及渲染所需的 `db_data`、`codebook` 仍可作为内存对象使用；原始下载数据和来源字典保留。分析字典的 Label 按已确认名称和单位生成，来源追溯使用 mapping 和原始来源字典；旧方案缺少名称或单位时将结果标签列为未核对，不从变量名或树的其他 meta 猜填。

默认使用上表格式。数据行数超过Excel单表容量，且已确认采用CSV时，在来源方案中记录 `data_table_format="csv"`。分析数据写为 `analysis_db_<主题>.csv`；分析字典仍使用Excel。CSV使用UTF-8、保留表头、不写行号，缺失写为空单元格。两份分析文件仍核对列、行序、数值、来源和身份，不以CSV格式省略验证。

已确定为定义结果的变量均须交付，包括参与综合结果计算的成分变量。仅用于计算过程的临时辅助变量留在工作对象，不默认加入交付表。

按方案筛选样本后，分析数据与相应结果展示使用同一批记录；不得为配合渲染增造记录、年份或结果。

- `### 1-提取变量` 必须包含非空、可直接粘贴到网站批量输入框的 `网站完整原始变量身份=下载别名` 列表和一个 `Go to 提取变量` 按钮；左右两侧来源、括号保留和逐项格式按 [来源关系](02-download.md#先按出现位置区分三种变量关系) 执行。
- 组分概览和组分详情只展示计算成分变量与最终定义变量，不展示原始变量。组分是已计算的缺陷条目、判定条件等，不把来源字段直接当作组分；没有计算成分时只展示定义变量。来源仍保留在原始下载、工作对象和来源映射中。
- 两处共用一个分组参数 `component_groups`：命名向量的名称是展示变量，值是最终组名。最终定义变量使用方案中已确认的 `display_group` 或业务组名，沿用原语言；计算成分使用对应组名加“·Components”。只有最终定义变量时直接沿用已确认分组，不为生成另拟一套名称。生成器不另加外层标题，也不再叠加 Source/Defined 分组。
- 例如，`summary_groups` 已按方案保存本次全部展示结果的分组、且没有额外计算成分时，直接写 `component_groups <- summary_groups`。有计算成分时，从对应结果的已确认组名生成成分组名；成分须在计算数据与字典中存在，不因展示需要新增分析输出。
- 最终结果的概览 easylabel 和详情标签默认取 `analysis_codebook` 中对应结果的 `Label`；来源与结果同名时不回退为原始来源标签，原始来源字典 `Label` 保持不变。`component_card_labels` 仍可显式覆盖已确认需要保留的旧卡片说明，逐项采用已核实文字，不改统计、分析字典、摘要或 Criteria 定义。新稿无需为获得正确结果标签重复传入该参数。
- `summary_groups` 仅服务摘要事实核对，不控制概览或详情分组。`component_groups` 须显式提供，生成器不猜模块名。旧的原始变量分组映射须改为本接口后再生成。
- 同一分类的成分组紧接在定义组前，例如“肺部疾病·Components”后紧接“肺部疾病”。生成器按同名配对，最终结果的相对顺序按 `analysis_vars`。多个定义共用的成分在同组展示一次。内部工作对象和字典用于生成时，最终结果也按 `analysis_vars`。
- 程序核对展示变量、单层分组、两处归属及顺序；组分的业务含义由来源方案核实。所有主题均生成 Criteria；原始变量不进入组分概览和详情。
- detail 片段自行提供 `## 定义的组分概览` 和 `## 定义的组分详情`；笔记拼装器不得再额外添加“定义的组分详情”。
- 最终笔记各保留一个标题，不能形成“详情 → 概览 → 详情”的重复结构。
- 周期热图文字始终使用深色。周期不超过 6 个时单行显示；超过 6 个时按原顺序分两行，两行仍溢出才使用横向滑动与箭头。
- 连续变量默认自动选择自然刻度，使柱数约为 12–16 根；横轴显示分组起点，完整区间留在悬停提示中。
- 非负金额正值跨度很大、线性图会挤压主要分布时，直接使用 `hist_mode = "zero_plus_log"`：`0` 单独展示，正值按对数分档。
- 存在负值、`0` 含义特殊或口径不明确时才需裁决。
- 只有正式业务分组宽度已经明确时才设置 `hist_binwidth`；不同变量需要不同宽度时使用命名向量。


- 保持完整生成调用；两份分析表格写入在唯一 `# 输出` 前，后台QA和渲染在后，写法见[字典模板](../../../templates/public-r-dictionary.R)。
- 两份分析文件沿用上表的前缀和顺序。经确认的CSV分支只改变分析数据表的扩展名。
- 生成器对公开代码以空编号标题结束发出警告。

- 定义笔记公开R不显示raw获取提示；`# raw_data.csv从网站dbcodebook.cn对应笔记，go to提取变量获得`只由公众号SVG/富文本工具注入。
- 宣传材料不作定义措辞底稿；定义事实变化后，由独立宣传任务评估更新。
- 用户材料不显示工具、版本史、验收或过程证据。

## 安装定位与独立运行

已有成果的更新接口见下方“已有成果的生成接口”；首次生成继续执行本页前面的完整生成入口。

- 主题 R 无论通过正式 runner 运行，还是在 RStudio 中直接全选运行，都必须继续生成完整笔记。
- 正式 runner 会把当前 Skill 根目录写入环境变量 `DBCODEBOOK_DEFINITION_SKILL_ROOT`；直接全选时，R 自动从当前 `CODEX_HOME` 或用户目录下的 `.codex/skills/dbcodebook-definition` 查找已经安装的 Skill。
- 不按成果目录层级寻找 `_工具`，也不写死作者电脑路径：

```r
skill_root <- Sys.getenv("DBCODEBOOK_DEFINITION_SKILL_ROOT")
if (!nzchar(skill_root)) {
  codex_home <- Sys.getenv("CODEX_HOME")
  if (!nzchar(codex_home)) {
    user_home <- Sys.getenv("USERPROFILE")
    if (!nzchar(user_home)) user_home <- path.expand("~")
    codex_home <- file.path(user_home, ".codex")
  }
  skill_root <- file.path(codex_home, "skills", "dbcodebook-definition")
}
helper_files <- file.path(
  skill_root,
  "scripts",
  c("summary_fact_helpers.R", "render_definition_bundle.R")
)
if (!all(file.exists(helper_files))) {
  stop("未找到 dbcodebook-definition Skill。请先安装该 Skill。")
}
eval(parse(
  file = helper_files[1],
  encoding = "UTF-8"
))
eval(parse(
  file = helper_files[2],
  encoding = "UTF-8"
))
```

- 这一段属于正式输出机制，不放进公开 R。
- 既有主题在下次实质修改或重新生成时改用该入口；在完成迁移前，不提前删除仍被旧主题引用的兼容文件。
- 正式检查必须拒绝只能由 runner 运行、无法在 RStudio 中全选生成完整笔记的脚本。

## 展示标准

- 定义表详情中的长变量名和完整来源说明允许各自换行；来源块使用整行可用宽度，不被不收缩的名称挤成单字符竖列。保留完整身份、别名和点击行为，不截断来源文字；这项布局修复不改变统计或文案。

公共组件负责下列样式，主题只提供文案和语义标记，不复制CSS。文案输入格式见[文案写作](03-copy.md)，本节只规定生成样式。

笔记最终主题色由网站渲染。本地生成使用配置色或默认色；颜色缺失或无效时回退默认色，保留完整布局样式，不停止生成。

| 内容 | 展示要求 |
| --- | --- |
| 摘要标记 | 保留中文双引号；只有引号内概念和数字使用主题色 |
| 摘要核对 | 不染整句、连接词或标点；按实际名称和标记核对，不用固定高亮数验收 |
| 问卷题组名称 | 一个题组也显示话题标签；用普通文本容器，继承正文字号，字重正常，不用 h1–h6 或标题样式 |
| 问卷题组标记 | 保留 `data-questionnaire-module-title`、模块分组及各自时期标签；网站称其为 questionnaire-topic，如握力、视力 |
| 文案三级题组标题 | 用于结构解析，不代表生成后使用标题外观；文章标题和题目标题不受此要求影响 |
| 内部题目分组 | 按文案保留上游／原始问题及实际模块名称 |
| 共用选项 | 按文案保留整组适用说明；后续题目仅展示带跳转的选项，不复制第一题的跳转 |
| 跳转位置 | 各题跳转在本题下，整组检查点在组末；不移至首题或设计说明 |
| 时期正文 | 统一为正文 0.92em |
| 问卷设计段落 | 首段顶格，后续自然段首行缩进 |
| 设计说明中的问题 | 引号内核心问题用主题色，引号及其他文字用普通色 |
| 分组标题 | 主题色、加粗 |
| 题目标题 | 原问卷变量名题号加粗，不用行内代码样式 |
| 原题正文 | 标题和问题顶格；中文题干不加引号；题目标题、题干、填写及访员说明继承正文颜色 |
| 选项 | 逐行缩进；独立 0.8em、#888888 |
| 条件和跳转 | 逐行缩进；独立 0.72em、正文深色；题干后进入条件用全角括号 |
| 同行选项与跳转 | 为同级元素，不嵌套相乘字号；外层只负责换行和缩进 |
| 间距 | 时期首个分组标题无额外上间距；后续题组及相邻问题留轻量间距 |
| Criteria | 结构和缩进由公共 helper 生成，最终主题色由网站渲染 |
| Criteria 内表格 | 将 Markdown 表头、分隔行和数据行解析为真实表格；保留单元格顺序、原文和 inline code。来源对应表按相同输入和单位纵向合并连续的输入单元格，周期和原始变量逐行保留；文案仍填写完整对应行。文字核对按展开后的完整单元格关系比较，不能只比较拼接后的文字 |
| Criteria 浅底背景 | 仅多条判定共同依赖的跨期组成、适用对象或解释前提使用 `criteria_context()`；普通含义、清单、赋值及公式不加底色 |
| 小book 正文 | 外层 14px；不在子段重复缩放 |
| 小book 首句 | 数据库主题色，不加粗；解释用正文色 |
| 小book 编号和缩进 | 根据分段或已有编号识别条目，按顺序统一生成 1.、2.；单条也编号。已有编号不重复显示，普通续行仍属原条目。编号与正文分列，续行与正文起点对齐。文案格式见第3步 |
| 其它内容 | 沿用 dbCodeBook 普通样式 |
| 目录 | 完整目录用目录标记 |
| 数字 | 数字与量词使用不可断开容器，百分号紧贴数字 |
| 关系树 | 共用读取器将 `tree` 缩进列表转换为树线，将 period 和 meta 转换为带括号的 meta；无单位说明不生成。既有 `text` 图原样保留。R 沿用同一结果，网站按本页[关系树显示](#关系树显示)处理颜色与字号 |
| 问卷大标题 | 有问卷展示内容时输出二级“问卷”，与“定义依据”同级；无问卷时连同标题省略 |

问卷沿用 `summary_questionnaire_line()`。

语义标记按下表使用，不另命名：

| 内容 | 现有标记 |
| --- | --- |
| 设计说明中的问题 | `.summary-period-question[data-summary-period-question="true"]` |
| 原题 | `.summary-question[data-summary-question="true"]` |
| 进入条件 | `.summary-question-condition[data-summary-question-condition="true"]`，或结构化题块的 `[data-summary-question-detail-role="instruction"][data-summary-question-position="before"]` |
| 选项 | `[data-summary-question-option="true"]`，或 `[data-summary-question-detail-role="option"]` |
| 选项后跳转 | `[data-summary-question-instruction="true"]` |

- 结构化题块使用 `.summary-questionnaire-line`。
- 变量代码由成对反引号转换，不手写code标签。

### 关系树显示

网站负责以下显示。根节点为第一级，第一层分支为第二级。

| 对象 | 颜色 | 大小或行距 |
| --- | --- | --- |
| 普通文字 | 前两级正文色；第三级起辅助灰 | 前两级基准字号；第三级起为基准的 0.85 倍 |
| 最终变量名称 | 各层均为数据库主题色，优先于深层变浅 | 随所在行正文字号 |
| meta | 各层均为辅助灰 | 所在行正文字号的 0.85 倍 |
| 树线 | 各层均为正文色 | 第二级主干为基准字号；第三级及更深的分支和延续竖线为基准的 0.85 倍 |
| 文字中的箭头 | 各层均为正文色 | 随所在行正文字号 |
| 行距 | — | 前两级基准行距；第三级起为基准的 0.85 倍 |

- 更深层不逐层累乘字号或行距，也不继续变浅。
- 外围主干按自身层级显示，不随所在行缩小。缩进和连接位置保持不变。
- 网站须核对实际行高，避免树线或 meta 撑大行距。
- 标签复用问卷的左侧时期标签，不用顶部话题标签。树内保留标题和必要说明。
- 未修改的旧树没有标签或语义标记时，仍可按原样显示；不将此兼容方式作为新稿模板。

### 时期分组与全文保留

`.raw-source-structure` 包含完整来源说明；按真实调查顺序建立 `.raw-source-period`，`data-label` 保存读者可见时期名，`.raw-source-period-label` 使用普通文本容器而非Markdown或HTML标题。

前端负责标签页及展开收起；主题不写按钮、隐藏逻辑、高度、边框或网站样式。无脚本、复制、打印和导出时，所有时期名与全文仍须存在。正文不靠删减来适应折叠。

- 摘要整节总述首段顶格，后续自然段由展示端缩进；问卷设计与小book按上表的专门规则。
- 参考资料位于定义展示之后、材料之前。
- 定义表覆盖全部分析变量，顺序与已确认的最终变量清单一致；analysis_vars、analysis_db和analysis_codebook沿用同一顺序。不再生成摘要五列表。


## 已有成果的生成接口

仅在修改既有成果时读取本节。具体文章、修改项和保留内容来自本次任务；文案仍按第3步，计算按第4步，验收范围按[公共验收](../validation.md#验收范围与沿用结论)。

仅需更新显示且已有专用公共接口能在限定写入范围内完成时，使用该接口。其他修改更新原有文案、方案或正式 R，使用本页的 `run_r_definition.ps1` 生成当前成果。两种方式均按实际影响检查，沿用未变输入的有效结论；不为修改另建整套主题副本。

来源、变量范围、公式或补值条件改变时返回对应阶段。用户限定局部范围时，不扩大研究或修改范围；材料保留按[执行材料](../write-boundaries.md#执行材料)。

确需前后对照时，只保留本次需要的材料。修改后按实际影响完成检查、重新绑定当前成果，并按[成品交接](07-review.md)取得发布许可。旧局部验收记录由交付检查器只读核对，不再启动另一套返修流程；当前验收仍引用的证据保留。

生成和受影响检查完成后，继续已授权的网站同步。
