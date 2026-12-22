# NHANES 执行差异

沿用公共阶段规则，不新增独立执行流程。

1. 从[数据库差异](profile.md)确认来源类型及身份列。开发者入口使用已绑定当前网站的本地字典。
2. 批量选择写成 `RIAGENDR (常规(唯一SEQN))=sex`。固定网页入口核对来源类型、变量和别名。
3. 下载恢复入口使用 `--database nhanes`。按[文件契约](profile.md)核对每个来源文件的默认列、来源字典与原行；普通表检查个人—周期唯一性，明细允许一人一期多行。
4. 公共生成器使用 `database="NHANES"`，显式传入已核实的 `cycle_order`。仅在渲染副本中把 `YEAR` 投影为 `year`；交付表保留原身份列。
5. `SEQN`、`YEAR` 是默认记录身份和时期，不列入定义变量的来源映射及原始变量总数；连接、分组和分期判断仍按方案正常使用，分析数据保留身份列。
6. 按公共结果检查与网站同步规则交付。旧文章更新保留原文章编号。

选择明细时使用完整身份，例如 `PADLEVEL (PAQIAF)=PADLEVEL`、`RXDUSE (RXQ_RX)=RXDUSE`、`DR1IFDCD (DR1IFF)=food_code1`。同一份已定清单可以同时包含普通来源和明细来源，下载包按来源类型分文件。食物码虽可由网站默认附带，实际参与定义时仍按[食物明细契约](profile.md#食物明细)显式登记业务来源；不套用SEQN/YEAR不计来源的规则。

公开R分别读取每个实际源文件。普通主表的 `SEQN`、`YEAR` 默认按 `read.csv()` 读取；确有类型保真或连接匹配需要时，按实际问题指定身份列类型。PAQIAF/RXQ_RX读取时将 `SEQN` 和实际存在的 `YEAR` 保留为字符；`DOC_FILE`、`RowIndex` 可以按字符保留。DRXIFF、DR1IFF、DR2IFF分别直接读取各自原始CSV，默认按`read.csv()`读取，避免主表小数文本与明细整数文本的SEQN失配；确需字符身份时，在工作对象中统一连接键表示。食物码默认读为数值时按原码匹配，不把克数等业务列作为身份列强制字符读取。药物文件身份列与普通主表一样按实际需要处理。不修改原始CSV。明细缺 `YEAR` 时，在公开计算区列出已核实的 `DOC_FILE`→周期映射，派生到工作对象，先检查未识别文件名和周期冲突，再汇总。

按已定方案汇总明细，检查汇总后 `SEQN`、`YEAR` 唯一，再连接工作对象；不直接将原始明细连接到主表。完整成果检查的文件清单须包含本包全部明细CSV。

明细汇总后以宽表连接主表时，在工作对象中保留实际参与计算的汇总列；正式导出的分析数据只含身份和最终结果。在来源记录的 `source_summaries` 中逐列记录 `variable`、`source_variables` 和 `method`，内部字典的 `processed_vars` 追溯到对应原始明细字段。原始明细CSV保持完整，来源计数和最终结果映射仍使用原始来源。结果检查核对分析数据、分析字典和已登记来源；未导出的中间汇总列及其数值，由R复核和独立结果核对验证，不为检查另导出完整表。

`YEAR` 保留完整范围，如 `2017-2018` 与 `2017-2020`，不能转换为单个年份或合并两个重叠周期。摘要及图表均使用原周期标签。

药物分类专用入口不沿用普通来源的选择或字典契约。创建变量后，使用 `nhanes_export_contract.build_medicine_download_action` 生成动作，交给既有 `playwright_session_action.py --mode download` 执行。动作核对页面上的变量名、分类方式对应列表和所选分类；服务器拒绝导出时结束本次接收，不继续空等。

用 `validate_medicine_package` 检查独立药物ZIP及其 `raw_drug.csv`、`raw_drug_detail.txt`。该CSV按 `SEQN` 连接，不要求 `YEAR`；连接前确认 `SEQN` 唯一，连接后确认主表没有扩行。保留原包和分类说明，不把药物字段加入普通来源的提取清单。来源记录用 `medicine_export` 保存创建规格、实际参与计算的 `used_fields` 和连接键。内部字典和来源映射保留这些药物来源；生成器通过 `medicine_codebook` 接收独立分类说明，生成药物专用提取入口。普通提取清单仍只含普通来源。完整检查核对药物原包、原文件字节和实际使用列；数值匹配仍按主题方案验证。

受限数据及上述契约以外的来源未接入。其他设备的网页来源探索仍需实际验证。

使用[食品描述与配方参照表](profile.md#食品描述与配方参照表)时，按实际所选来源分别用 `read.csv()` 读取原文件。用网站完整字段名选择，分析中使用对应别名。先区分来源版本与同码配方，核实成分行和重量单位，再关联食品明细。配方表不按 SEQN 连接。

食品参照表分别直接读取`raw_data_MPED_FOOD.csv`、`raw_data_CNPP_FRUIT.csv`或`raw_data_CNPP_ADDENDUM.csv`。按版本及食品键匹配，无 SEQN。FPED 食物明细直接读取`raw_data_FPED_DR1IFF.csv`或`raw_data_FPED_DR2IFF.csv`，同日按人、周期和食物行号连接，核对食品码。原始文件和版本保留，汇总后再接入个人表。

FPED个人日总量分别直接读取`raw_data_FPED_DR1TOT.csv`、`raw_data_FPED_DR2TOT.csv`，默认按`read.csv()`读取，确有类型保真或匹配需要时指定身份列类型；不要机械要求SEQN字符读取而制造普通表小数文本与FPED整数文本的失配。`DOC_FILE`、`SOURCE_VERSION`可按字符保留。先通过[FPED文件契约](profile.md#fped个人日总量)检查来源版本及唯一性，再按人期键一对一接入，不经过明细汇总。完整成果范围须列出两张实际使用的原始CSV，原包与原行保持不变。

## 食品判定页结果

按[原生下载接口](profile.md#食品判定页下载)保存两文件和原包，来源记录声明 `food_export`。公开 R 读取 `dt <- read.csv("raw_food.csv")` 和 `food_definitions <- readLines("food_definitions.txt", encoding = "UTF-8")`，依[食品读取模板](../../../templates/nhanes-food-read.R)从定义名称与固定输出后缀构建工作字典 `name_z`，按本篇来源清单选取工作字典行。历史四文件包继续读取原 `raw_food_codebook.csv`；历史 JSON 两文件包仍用 `jsonlite::fromJSON()` 读取定义。R 继续完成已确定的派生计算。

生成器传 `food_expression_file = "food_definitions.txt"`，材料区呈现实际使用定义的食品选择结构式和食品判定页入口，不生成普通变量提取按钮。此参数只改变来源材料呈现，不决定食品分类或输出计算。正式数据仍按 `SEQN`、`YEAR` 唯一，完整验收使用原生食品包。
