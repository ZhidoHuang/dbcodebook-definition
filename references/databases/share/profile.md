# SHARE 个人唯一记录接入契约

- 本接入接受 Wave 1–9、Corona Survey 1/2 的个人 `uniqID` 文件；时期名称原样保留，未知时期拒绝。
- 产品名称不是记录层级。SHARELIFE、Corona、HCAP、NL 等须以当次正常UI、字典和连接说明核实个人uniqID、完整来源身份及个人—时期键，不能凭文件后缀排除或直接认定支持。其他独立记录层级、重复明细、国家及访员文件仍不在本接入范围。

- 网站原始入口 `/home/share/` 与 Harmonized SHARE 为不同产品。
- 使用网站完整 `Variable (File)` 身份和下载前别名；同名来源不合并猜测。
- `ID` 是平台原样字符串。
- 个人跨期身份为 `mergeid`，当期唯一键为 `Wave_id + mergeid`；不解析或重建ID，也不把问卷版本 `waveid` 当调查Wave。
- 同一mergeid可跨期出现，ID及当期个人键都须非空且唯一。国家、家庭和访员标识按实际包保留字符身份。
- 所选个人文件合并为 `raw_data.csv`。
- 新版字典列为 `Variable,Label,File type,newname`，时期、官方文件及连接键在同包 `连接说明.html` 中核对。个人来源仍须为 `uniqID`，按 `Wave_id + mergeid` 唯一；原样保留说明文件及 CSV。
- 新版包可保留来源期外的全空身份行。逐变量核对连接说明中该变量的来源时期；期外出现任何非空业务值仍拒绝，不以整表时期或无关文件的时期代替变量来源期。
- 旧版含 `Period` 和 `Match key` 时，继续核对两列；不能只缺一列后按新版跳过检查。新版说明缺失、时期或个人连接关系不符时不安装。
- 自动标识列可包含ID、Wave_id、Record_id、mergeid、hhid、country、intid、intidwX。
- 多个来源同时有intid时保留 `intid (实际来源文件名)`；不将它误判为漏选业务变量，也不重命名原CSV表头。
- 来源值可能已经是发布标签字符串。按本次实际字典和官方材料解释，不能只调用数值转换而静默丢失标签。

- 网站导出包没有明确的release标识，不能把所用官方文档版本当作包版本；其他来源仍须按实际下载包核实。

- 已核实特殊产品正常UI的个人合并预览与连接说明，不等于某主题完整下载或算法验收；每次新包仍须完整键、来源和时期检查。HCAP/NL即使使用普通Wave标签，也保留独立问卷产品字段，不覆盖普通访谈。


### 稳定历史来源接入另一结果时期

HRS/SHARE可选 `analysis_source_bindings` 逐结果、逐承载期声明稳定历史来源；不改原source_groups/questionnaire_evidence/coverage的时期。每条完整字段为analysis_var、target_period、primary_file、primary_period、source_group、source_file、source_identities、source_periods、join_keys、join_type（left）、evidence、source_columns。source_columns每个元素是 `{alias, source_period, analysis_column}`，须恰好覆盖该源组每个真实来源期的每个别名；analysis_column为明确的原值接入列，不是新分析结果，不与原身份或结果名重名。

主样本明确来自原始文件和原始时期：HRS只接受既有uniqPersonID独立文件，按字符HHID+PN左连；SHARE来自raw_data.csv内真实Wave，按mergeid左连。每个目标时期只能有一个主frame；不得加入辅助独有人、扩行或因未匹配删人。多期原答分别保留接入列，主题R按已核文献/问卷规则处理冲突，不由接口猜取最近一答。

renderer传入与source record完全相同的字面量 `analysis_source_bindings=list(list(...))`；每条source_columns也为list(list(...))，JSON数组（含join_keys、source_periods、source_identities）在R中统一用list(...)保留相同结构。analysis_data保留这些原值接入列，缺匹配为NA（不能补0）；renderer从同一analysis_data写出 `analysis_source_values.csv`，内容为稳定个人键、结果时期和所有接入列。该过程验收文件不用于卡片或网站。结果验收先复用原始包/身份/连接说明契约，再逐人逐源期核接入原值与未匹配空值，并核实际分析主frame未改变；不能只提供声明或手填人数。原始CSV不得写回或把来源期改成承载期。接口只核来源接入，具体域组合及评分仍由主题R实现审核/结果校验负责。

例如SHARE父母死亡年真实Wave6接入Wave3时，binding.source_periods为["Wave 6"]，primary_period/target_period为"Wave 3"；源值列可命名bound_dn127_1_w6。HRS归档2016经济题接入2006-2019承载frame时同样保留2016来源身份。收集时期与回顾事件时期在文案中区分。
