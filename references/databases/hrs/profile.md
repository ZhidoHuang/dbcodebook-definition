# HRS 数据库 profile

版本日期：2026-09-26

- 适用范围：记录本 Skill 中 Full HRS 原始库的稳定身份、文件族、分析单位和时期边界。
- 本文件不替代真实 dbCodeBook 页面、官方代码本、`raw_codebook.csv` 或本轮主题裁决。

## 1. 路线与产品身份

| 项目 | 稳定规则 |
| --- | --- |
| 正式数据库 | Full HRS 原始库 |
| dbCodeBook 路径 | `/home/hrs/` |
| 页面数据库类型 | `RAW_HRS` |
| 常用文件族 | Tracker、各波次 Core、Cross-Wave Geographic 等官方原始/跨波次文件 |
| 个人键 | 通常为字符型 `HHID` + `PN`；不得数值化后丢失前导零 |
| 稳定变量单位 | Tracker 为一人一行 |
| 时变变量单位 | 各波次 Core 或从 Tracker 宽表显式转换的个人-时期长表 |

- `/home/hrs/`、`/home/harmonized/randhrs/` 与 `/home/harmonized/hrs/` 是不同产品路线，不能互换来源、变量名、版本、下载记录或验收结论。
- 本 profile 只把 Full HRS 原始库作为正式数据源。
- RAND HRS 可用于追溯构造思路和原始字段映射，但必须标为辅助证据，并按公共[来源取证方式](../../rules/stages/01-source-plan.md#来源取证方式)核实 Full HRS 来源及官方原始代码本。

## 2. 文件族与变量身份

- Tracker 提供跨期稳定信息和逐波次状态，常见字段包括 `BIRTHYR`、`BIRTHMO`、`GENDER`、`RACE`、`HISPANIC`、`SCHLYRS`、`DEGREE`、`USBORN`、`xAGE`、`xIWMONTH`、`xIWYEAR`、`xCOUPLE`。
- Core 原始变量的前缀和名称随波次变化；2004 年以后常见波次前缀为 `J` 至 `S`。
- 必须保存已核实来源中的 `Base_Variable`、`File` 和各时期实际变量名，不能仅凭前缀推断。
- Cross-Wave Geographic 提供 `REGIONxx`、`REGIONB` 和不同年份版本的 `BEALEyyyy_xx`。
- 地理文件的最新时期可能落后于 Tracker；这是结构性覆盖差异，不得用后续时期值填补。
- 同名变量可能出现在 Core、Exit、Internet Survey 等不同文件。正式选择必须使用完整的 `Variable (File)` 身份，不能只按变量 token 选择。
- 网站已核实的22个跨期或静态来源按完整文件独立导出为 `raw_data_<完整文件>.csv`，清单与原 `File type` 见[跨期文件接口表](cross-wave-files.json)。其中19个保留 `uniqPersonID`，3个人员连接历史保留 `uniqOtherID`；独立文件不表示重复明细，不附加重复表的行定位列。普通个人期来源仍合并为 `raw_data.csv`；覆盖区间和原始值不因此展开或改写。

## 3. 时期与分析单位

- HRS 核心访谈年份不等于网站展示的所有年份。实际核心时期由所选 Tracker/Core 变量的非空时期列确定。
- 将 Tracker 宽表转换成长表时，必须使用显式的前缀—年份映射，并保留 `HHID`、`PN` 和时期列。
- 稳定变量可以按个人键合并到个人-时期长表，但笔记应说明其跨时期重复。
- Exit、配偶、家庭成员和 household 记录不是 respondent core 记录的同义替代，纳入前必须单独裁决对象和连接键。

## 4. 日期与缺失边界

- `BIRTHYR` 与 `BIRTHMO` 是出生年、月；Full HRS Tracker 不提供可直接解释为真实出生日的稳定“日”字段。
- 需要从出生年、月构造日期时，具体取日方法属于主题定义方案，不由本 profile 规定；构造日期不能称为原始记录的真实出生日。
- 原始文件的特殊缺失、合法值和标签按具体变量、文件和发布版本逐项核对；不得套用 RAND HRS、CHARLS 或 ELSA 的缺失规则。

## 5. 主题事实边界

- 具体变量、别名、公式、分类、时期覆盖和结构性缺失由本轮真实页面探索、实际下载、当前官方代码本、正式 R 和用户裁决确定。
- 单主题事实不回填 profile；只有经真实任务验证的跨主题稳定规律才更新本文件。

### Tracker 默认连接列

选择 `TRACKER_FILE_HRS_2022_EARLY_RELEASE_TRACKER_FILE_VERSION_2_RESPONDENT` 中的业务变量后，网站自动附带 `OVHHID`、`OVPN`、`OVRESULT`、`OVYEAR`。

- 四列不加入批量选择，不另设下载别名；R 按默认列名读取。 `OVHHID`、`OVPN` 按字符保留前导零；`OVRESULT`、`OVYEAR` 不因此视为字符身份键。
- 来源记录仍保留四列的完整身份与连接用途；不计入手选来源数，不放入逐结果的业务来源 mapping。
- 下载后核实四列全部存在，再按官方变更类型与时期判断连接，不因自动附带就自动合并编号。
- 新包的四列位于独立 Tracker 文件，不要求普通主表附带；其它独立来源不能借用这项默认列许可。
- 默认列不在 raw_codebook 的手选条目中；生成提取清单仍使用实际 raw_codebook。旧包保留原样，更新手选清单时按第2步重新下载，不改旧 CSV 表头伪装新导出。


### 稳定历史来源接入另一结果时期

HRS/SHARE可选 `analysis_source_bindings` 逐结果、逐承载期声明稳定历史来源；不改原source_groups/questionnaire_evidence/coverage的时期。每条完整字段为analysis_var、target_period、primary_file、primary_period、source_group、source_file、source_identities、source_periods、join_keys、join_type（left）、evidence、source_columns。source_columns每个元素是 `{alias, source_period, analysis_column}`，须恰好覆盖该源组每个真实来源期的每个别名；analysis_column为明确的原值接入列，不是新分析结果，不与原身份或结果名重名。

主样本明确来自原始文件和原始时期：HRS只接受既有uniqPersonID独立文件，按字符HHID+PN左连；SHARE来自raw_data.csv内真实Wave，按mergeid左连。每个目标时期只能有一个主frame；不得加入辅助独有人、扩行或因未匹配删人。多期原答分别保留接入列，主题R按已核文献/问卷规则处理冲突，不由接口猜取最近一答。

renderer传入与source record完全相同的字面量 `analysis_source_bindings=list(list(...))`；每条source_columns也为list(list(...))，JSON数组（含join_keys、source_periods、source_identities）在R中统一用list(...)保留相同结构。analysis_data保留这些原值接入列，缺匹配为NA（不能补0）；renderer从同一analysis_data写出 `analysis_source_values.csv`，内容为稳定个人键、结果时期和所有接入列。该过程验收文件不用于卡片或网站。结果验收先复用原始包/身份/连接说明契约，再逐人逐源期核接入原值与未匹配空值，并核实际分析主frame未改变；不能只提供声明或手填人数。原始CSV不得写回或把来源期改成承载期。接口只核来源接入，具体域组合及评分仍由主题R实现审核/结果校验负责。

例如SHARE父母死亡年真实Wave6接入Wave3时，binding.source_periods为["Wave 6"]，primary_period/target_period为"Wave 3"；源值列可命名bound_dn127_1_w6。HRS归档2016经济题接入2006-2019承载frame时同样保留2016来源身份。收集时期与回顾事件时期在文案中区分。
