# NHANES 数据库差异

- 网站入口为 `/home/`，不与 NHANES III、Harmonized 或 KNHANES 混用。
- 来源身份为 `Variable` 与 `数据源类型`。选择接口支持“常规(唯一SEQN)”、`PAQIAF` 活动明细、`RXQ_RX` 处方明细、`DRXIFF`、`DR1IFF`、`DR2IFF` 食物明细、`FPED_DR1TOT`、`FPED_DR2TOT` 个人日总量，以及下表列出的 FPED 明细和 MPED、CNPP、TSF、FNDDS 参照表。同名变量不能跨数据源类型替换。
- 普通来源导出 `raw_data.csv` 和 `raw_codebook.csv`。默认列 `SEQN`、`YEAR` 不作为业务变量重复选择。
- 在公开 R 中保留 `SEQN`、`YEAR`，按[执行差异](workflow.md)处理各来源的读取类型。最终长表按这两列检查唯一性；同一 SEQN 在不同周期不自动合并。
- `YEAR` 保留原周期字符串，例如 `2017-2018`。重叠周期仍分别保留；是否选用或排除某个周期由已确定的主题方案决定。
- 字典用 `Variable`、`File type`、`newname` 对应原变量、文件层级及下载别名。普通来源的 `File type` 为 `uniqID`。

| 来源类型 | 数据文件 | 默认列与记录单位 |
| --- | --- | --- |
| 常规(唯一SEQN) | `raw_data.csv` | `SEQN`、`YEAR`；每人每期唯一 |
| PAQIAF | `raw_data_PAQIAF.csv` | `RowIndex`、`DOC_FILE`、`SEQN`，源中存在时另有 `YEAR`；每条报告活动一行 |
| FPED_DR1TOT / FPED_DR2TOT | `raw_data_FPED_DR1TOT.csv` / `raw_data_FPED_DR2TOT.csv` | `RowIndex`、`DOC_FILE`、`SOURCE_VERSION`、`YEAR`、`SEQN`；各自每人每期一行，字典为 `uniqID` |
| RXQ_RX | `raw_data_RXQ_RX.csv` | `RowIndex`、`DOC_FILE`、`SEQN`，源中存在时另有 `YEAR`；每条处方访谈记录一行 |
| DRXIFF | `raw_data_DRXIFF.csv` | `RowIndex`、`DOC_FILE`、`SEQN`，源中存在时另有 `YEAR`；每条食物记录一行 |
| DR1IFF / DR2IFF | `raw_data_DR1IFF.csv` / `raw_data_DR2IFF.csv` | `RowIndex`、`DOC_FILE`、`SEQN`，源中存在时另有 `YEAR`，随后为对应日的 `DR1ILINE`、`DR1IFDCD` 或 `DR2ILINE`、`DR2IFDCD`；每条食物记录一行 |

- 明细的字典 `Variable` 保留 `变量 (数据源类型)`，`File type` 为 `reID`。记录身份及导出元数据不重复选择；食物码和食物行号按下方[食物明细](#食物明细)区分业务来源与默认附带列。
- `DOC_FILE` 保留来源文件；`RowIndex` 仅标识本次导出中的原行，不能作为跨文件连接键。
- 明细未提供 `YEAR` 时，在工作对象中按已核实的发布文件映射周期；不改原始CSV，不从 `SEQN` 猜周期。`PAQIAF(.xpt)`、`PAQIAF_B/C/D(.xpt)`分别对应1999–2000、2001–2002、2003–2004、2005–2006；`RXQ_RX(.xpt)`、`RXQ_RX_B`至`RXQ_RX_J(.xpt)`按对应发布周期映射，`P_RXQ_RX(.xpt)`对应2017–2020。程序集中保存同一映射，未知文件名或 `YEAR` 与已核实文件周期冲突时停止核对。
- 明细原行全部保留。同人多行、相同活动、相同药物或相同食物记录不能据此自动去重。
- 先按已确认方案将明细汇总至 `SEQN`、`YEAR` 唯一，再连接个人—周期主表。核对汇总键、未匹配记录及连接前后主表行数。
- 明细无记录不等于否定回答。按本主题已核实的前置题和缺失方案判断，不默认补0。
- 药物分类专用页面 `/home/medicine/` 与 `RXQ_RX` 原始明细不是同一来源。专用导出须另核实匹配项、匹配列、记录单位与周期，不能当作普通来源直接连接。
- 受限数据、无个人编号的药物字典及其余来源类型未接入。

## 食物明细

三类食物明细保持各自完整来源身份，不与FPED食物明细或FNDDS食物库混用。`DRXIFF(.xpt)`、`DRXIFF_B(.xpt)`分别对应1999–2000、2001–2002；`DR1IFF_C`至`DR1IFF_J`及`DR2IFF_C`至`DR2IFF_J`分别对应2003–2004至2017–2018的两年周期；`P_DR1IFF`、`P_DR2IFF`对应2017–2020，`DR1IFF_L`、`DR2IFF_L`对应2021–2023，均接受`.xpt`后缀。程序按已核实映射检查DOC_FILE和实际存在的YEAR，未知文件或周期冲突拒绝。网站导出的完整原行和周期保留，主题时期在公开R工作对象中筛选。

DR1IFF/DR2IFF的食物码和行号由网站默认附带，但不是SEQN/YEAR这类记录身份元数据。实际用于定义、食品码匹配或来源追溯的食物码及行号仍须显式选择，写入来源记录、字典和来源计数。网站将已选默认键按其别名改名并保留在默认列位置，契约按来源字典核对，不重复追加。DRXIFF不默认附带食物码，实际使用的`DRDIFDCD`须显式选择。未用于定义的默认附带字段不计入业务来源。

食物明细先按主题方案汇总，再检查SEQN+YEAR唯一并接入个人主表；不以RowIndex跨文件连接，不因缺少食物行而自动补0。食品描述和配方按下文参照表核对。该明细接口不含 DRXFCD。

## 食品参照表与 FPED 食物明细

按来源分别导出 `raw_data_<来源>.csv`，默认前三列为 `RowIndex`、`DOC_FILE`、`SOURCE_VERSION`。食品码、修改码及行号用于计算或匹配时要显式选择，别名在原位置核验。

| 来源 | 记录与键 |
| --- | --- |
| MPED_FOOD | noID，分版本按 FOODCODE、MODCODE 匹配。1999–2000 使用 equiv9400，2001–2002 使用 equiv0102，2003–2004 使用 equiv0304 |
| CNPP_FRUIT | noID，1999–2000 和 2001–2002 只用 FOODCODE，MODCODE 为空。2003–2004 使用双键 |
| CNPP_ADDENDUM | noID，2.0B 为版本号，按 FOODCODE、MODCODE 取值，不是受访者调查年 |
| FPED_DR1IFF / FPED_DR2IFF | reID，依次附带 YEAR、SEQN、当日行号、食品码和修改码。核对与当日总量相同的版本及调查周期映射，SEQN、YEAR、当日行号联合唯一 |

## 食品描述与配方参照表

以下七张表为 noID。文件名为 `raw_data_<来源>.csv`，首列依次为 RowIndex、DOC_FILE、SOURCE_VERSION。主键只在同一来源版本内唯一。网站默认附带的关联码保留原位置，选中时按字典别名核对。

| 来源 | 发布版本 | 版本内主键 |
| --- | --- | --- |
| TSF_Rechead | 1994–1998 | Survey Code、Start Date |
| TSF_Recing | 1994–1998 | Survey Code、Start Date、End Date、Ingredient Sequence Number |
| FNDDS_MainFoodDesc | 2001–2002 至 2021–2023 | Food_code |
| FNDDS_SRLinks | 2001–2002 至 2013–2014 | Food_code、Seq_num |
| FNDDS_MoistNFatAdjust | 2001–2002 至 2013–2014 | Food_code |
| FNDDS_FNDDSIngred | 2015–2016 至 2021–2023 | Food_code、Seq_num |
| FNDDS_MoistAdjust | 2015–2016 至 2021–2023 | Food_code |

TSF 字段名保留内部空格，例如 `Gram Weight (TSF_Recing)=recipe_g`。适用于 1999–2000 年的 TSF 仍保留历史版本和起止日期。FNDDS 2017–2018、2019–2020 为两个发布版本，不能将 2017–2020 合并调查的同一食品记录连接到两份配方后重复累计。食品版本、调查周期的对应与冲突处理在主题方案中核实。

## FPED个人日总量

两表保持各自完整来源身份；`SOURCE_VERSION`是版本元数据，与`DOC_FILE`及`YEAR`核对，不作为业务别名。当前导出契约核实两表网站全部已接入发布版本：2005–2006、2007–2008、2009–2010、2011–2012、2013–2014、2015–2016、2017–2018、2017–March2020及2021–2023。2017–March2020的`SOURCE_VERSION`为`2017-March2020`，`YEAR`为`2017-2020`，通过已登记映射核对，不要求字符串相等。网站按来源导出的完整可用周期全部保留，主题时期在公开R筛选，不裁剪原始包以通过检查。其他未登记发布版本仍需核实。此接口不接受FPED食物明细、食物库、MPED或FNDDS。

先核对每张日表的`SEQN`、`YEAR`唯一，再按这两列与同周期个人主表一对一连接，核对未匹配记录及主表行数；不得用RowIndex、跨版本文档名连接，也不把个人日总量当食物明细再次汇总。具体日回顾筛选、营养算法和时期选择由主题方案决定。

## 食品判定页下载

`/home/food-selection/` 导出网站按食品码清单计算的人期结果，区别于原始食物明细。原包保留 `raw_food.csv` 和 `food_definitions.txt`，归档名为 `bookapp_food_download.zip`。TXT 用“定义名称：”“变量名：”、年份标题及每行一个“食品编码  食品名称”呈现；调查周期与来源版本不同时，在年份标题后注明“（来源版本：…）”。非默认回顾日、输出指标及历史合并期确认用中文单独说明。不改名成普通下载的 CSV，也不改写其中内容。

来源记录的 `food_export` 使用 `schema_version: 1`、`archive: "bookapp_food_download.zip"` 和 `used_fields`（本篇实际使用的输出列）。下载包可包含其它已保存定义；保留完整包，来源清单只登记本篇使用列。验收核对两文件原文、结构式中的食品码×版本×周期、派生字典与结果列、人期唯一性及取值；不替代食品分类依据与计算复核。来源检查的字典路径传 `food_definitions.txt`。历史 JSON 两文件包及四文件包仍按原包验收，不删改旧包。

食品身份由来源版本与编码确定，名称用于阅读，网站还原时重新核对字典。2019–2020 食品版本默认对应2017–2020调查期；明确指定的2017–2018版本可用于该合并调查期，不能直接把版本名当调查年。TXT 中每个年份标题只适用于其下列出的食品；旧 JSON 的 `overrides` 仍按其指定版本和编码还原。
