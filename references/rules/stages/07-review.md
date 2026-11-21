# 7. 成品交接

- 本步stage_id为review。
- 输入为已通过[文案内容审核](03-copy.md#文案内容审核)的文案、生成物和结果检查报告；输出为当前发布许可。
- 执行者先完成本次范围的生成、结果核对和常规程序检查，再做下方格式审核，通过后生成发布许可。内容审核在生成前完成，本阶段只审核格式与实际显示。
- 不填写八项scope、逐项PASS、全文通读声明或代码复述。程序检查与代理的内容判断分别报告。

## 成品补充审核

- 新稿和整篇更新审当前成果的格式与显示；局部修改只审受影响显示及衔接。纯同步沿用未变且有效的结论，不借机重审旧稿或补造历史审核。
- 复用本主题的文案内容审核代理。审核者只读，不代写成果、不修改已确认方案、不操作网站。
- 提供本次范围、审核通过的文案及其有效结论、当前生成物、常规检查结果，以及[通用格式](03-copy.md#通用格式)和[生成展示标准](05-generate.md#展示标准)。不重新派发来源研究、算法或文字内容审核。
- 只核对实际格式与显示：栏目顺序、编号、缩进、表格和分项、单位与 meta 标记、关系树及链接是否正确呈现，有无丢失、错位、截断或可读性受损。核对生成物是否忠实呈现已审文案，不在此重新组织文字。程序已有的内容一致性结论沿用，不再人工逐字比对全文。
- 格式与显示问题写明位置、问题及依据，返回生成或相关文案格式修正；复用原代理核对受影响显示。偶然发现内容错误时，退回第3步处理，修正后只复核受影响内容和显示。
- 结论用简短自然语言说明实际核对范围及未核内容；局部复查说明沿用哪些仍有效的结论。程序检查或局部审核通过，不表述为整篇已符合全部标准，不另填自评表。

复用现有执行报告；角色名仍为“成品补充审核”，本轮范围仅为格式与显示：

```powershell
& $Python scripts/execution_report.py review-start --process-dir $Process --role "成品补充审核" --input $Note --input $Copy
# 实际审核的 HTML、格式标准和相关检查结果同样追加 --input。
& $Python scripts/execution_report.py review-result --process-dir $Process --role "成品补充审核" --result pass --agent-id $ReviewerId --output $ReviewOutput --evidence $Conclusion
& $Python scripts/execution_report.py review-check --process-dir $Process --role "成品补充审核" --read-only
```

`review-result` 保存审核者真实交付；有未解决问题时用 blocked。审核输入不包含随后生成的 `publish_readiness.json`，也不包含随审核登记变化的 `execution_report.json`，以免形成循环。发现登记及返修见[角色交接](../review-roles.md#输入可见性日志定位与发现记录)。建议留在原始交付中，不要求另建文件。

## 生成发布许可

```powershell
& $Python -X utf8 scripts/check_definition_readability.py init `
  --formal-dir $Formal --process-dir $Process --topic-id $TopicId `
  --note $Note --r-script $RScript --analysis-db $AnalysisDb --analysis-codebook $AnalysisCodebook
& $Python -X utf8 scripts/check_definition_readability.py check `
  --formal-dir $Formal --process-dir $Process --topic-id $TopicId
```

- 为兼容现有入口，文件仍叫readability_audit.json。
- 新版记录（格式版本7）由程序生成ARTIFACTS_BOUND状态，绑定当前文件及证据，不含写作自评项，不需要手动修改。
- 成果变化后使用init --overwrite重新绑定，再check。

- 程序检查结果报告、文件身份、文案与生成内容一致性、已登记问卷展示和未解决问题；writing_quality=NOT_ASSESSED表示程序不判断写作质量。文案内容审核与成品格式审核分别核对当前绑定和真实结论，待审、过期或未解决发现不能忽略。未登记的历史审核不伪装成已通过；纯同步不补造前置审核。
- 正式生成前的独立R实现复核保持原要求；不在这里重复审核。
- 历史格式版本5、6的记录按原版本只读验证，不改写旧结论。
- `--order-only`、`--summary-only`、`--metadata-only`、`--component-only` 用于核验已有的历史局部凭据；凭据与当前成果仍匹配时可沿用其范围同步。新的修改走当前生成、结果检查及上述发布许可入口，不创建旧格式凭据。
- 旧局部验收中的程序版本和生成环境只用于追溯。当前程序仍核对原始基线、来源、允许的改动及保留证据；缺失或不一致时停止该项验收，补核对受影响部分，不重建当时环境。沿用旧结论不表示重新验证过历史计算。

- 失败按报错返回对应文件、生成或结果检查，只重做受影响部分，见[返修范围](../validation.md#修正后的复核范围)。
- 已有unresolved_issues在重新初始化时保留，实际解决后记录处理依据再移除，不能靠重新初始化抹去。
- 发布前网站入口仍运行verify-ready。

## 按需普通读者复核

仅按[盲读触发条件](../validation.md#普通读者复核)使用init-reader。普通文字可读性已由生成前的文案内容审核覆盖，不重复启动此入口；未发起不生成记录。

- 只读角色看ordinary_reader_input.md，在reader_comprehension_review.json记录真实结论；一旦发起，未完成、未解决或已过期就不能发布。
- 返修复用角色，只复核受影响内容；相同笔记的有效记录可用 `init --overwrite --preserve-reader` 保留。
- 最后运行check取得当前许可。

