# KLoSA 接口与版本

- 网站有英文 `/home/klosa/en/` 与韩文 `/home/klosa/ko/` 两个产品入口，当前分别覆盖普通 Wave 1–9 与 Wave 1–10。
- 来源计划、选择动作、下载快照、恢复记录和目录链接必须使用同一显式语言，不能将两版当成只换显示文字。

- 当前普通导出默认身份为 `ID`、`Harmonized_id`、`Wave_id`、`pid`；旧包可能只有前三列。按实际包保留，`pid` 不重复手选、不设别名。
- ID保持原样，不能推断其内部编码或把Harmonized_id直接等同官方pid。
- 普通表按ID连接，同时检查个人—时期唯一；插补表另带`RowIndex`、`v_imputation_`，不得当普通个人表去重。

- 普通CSV为`raw_data.csv`，退出访谈可独立导出为`raw_data_KLoSA_Exit.csv`，插补为`raw_data_KLoSA_Imputation.csv`。按字典来源文件核对列归属；兼容Exit仍在普通CSV中的旧包。
- 当前字典五列为`Easy label`、`Base_Variable`、`Variable`、`File type`、`newname`；旧包兼容在`Base_Variable`与`Variable`之间单列`Wave`的六列格式。
- `Base_Variable`批量选择会展开并改变别名，因此当前固定选择须采用网页已经确认的具体`wXX`字段身份，不能凭变量命名自行猜出各期来源。

Core、str、Light、Exit及Imputation的对象与覆盖分别核实；同名字段不证明同一版本或同一对象。具体教育、年龄、婚姻等含义由当期材料与主题方案确定，不由本接口代定。

- 当前完整生成接收身份唯一的个人—时期表；普通及Exit来源的接口边界和插补包支持范围见[数据库差异说明](workflow.md)。
- 目录、搜索和逐期详情使用[固定来源读取入口](../../rules/stages/01-source-plan.md#网页取证固定入口)，保持显式语言。
