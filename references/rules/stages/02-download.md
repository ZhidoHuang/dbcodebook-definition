# 2. 选择与下载

执行记录：本步 `stage_id` 为 `download`。

- 若任务仅要求离线准备交接文件，直接使用 [离线准备](../scoped-tasks.md#offline-download)，不要连接浏览器或执行下方完整下载流程。
- `--prepare-download` 只生成本地动作和快照；生成的动作交给浏览器执行才会联网下载。

## 本步执行与验收

- 输入：执行者已核对的来源方案、完整身份和别名清单
- 另读：所选数据库差异说明的选择与下载部分；[共用浏览器会话](../write-boundaries.md#浏览器会话)和[来源缺口](../write-boundaries.md#来源缺口)
- 执行：按共同浏览器规则连接 Chrome 或 Edge，确认登录、选择和实际下载目录，再执行下方固定下载动作一次；核对本次包和 raw
- 交付：当前下载包、原样 raw/codebook、下载凭据和实际取值/路径记录
- 程序检查：prepare-download 直接检查选择；恢复与正式 R 前来源检查对账清单、包内原文件和实际路径人数
- 模型判断：原始取值是否与问卷含义相符；数据异常是否要求修订方案
- 未通过：来源或别名变更回到方案并重新全量下载；下载失败查同次尝试，不重复点击

- 进入下载前由 prepare-download 校验来源方案、用途、别名和未解决问题。
- 新流程在下载前验证双路探索及主线程合并已完成，不另派下载前审核；第4步复核实现是否符合合并方案。
- 旧执行报告仍按原有要求校验，不手改历史记录跳过审核。

- 准备入口自动创建指定下载目录；记录检查接受已定义的同义动作名（如normal_search与ordinary_search），按同一用途核验，不要求为通过检查改写原过程。
- 未知动作集中报出，不能自动猜成证据核对；步骤标题的Markdown层级不同不影响S编号对应。

通过本步才交接下一步。返修及复核条件见[执行顺序](../validation.md)，复核输入见[角色交接](../review-roles.md)。

## 来源命名

### 1.1 来源变量命名

- 来源变量在本次定义中使用，下载别名尽可能简短且能联想含义，不要求共同前缀，也不要求优先沿用旧主题的来源名称。
- 先按下节确定来源与最终结果的关系；其余仅作计算输入的来源，原名简短易懂时可保留，需要时设置简短别名。完整原始身份仍保存在来源记录和映射中。
- 合理词干可以保留；区分来源身份、跨期合并关系及重复成员所需的词干和后缀，按下节确定。
- 不把处理步骤或解释性长句塞进变量名，也不能删掉区分即时/延迟、状态/数量、单项/汇总等含义所需的核心维度。
- 最终结果的模块前缀见[最终分析变量命名](01-source-plan.md#最终分析变量命名)；来源名与结果名的衔接按下节处理。

### 1.2 来源别名必须在下载前确定

在网站核对来源含义、单位和用途时确定下载名。直接保留原值、且最终用途已确定的来源，下载名使用最终结果名；R 直接将该列纳入结果，不再复制或自我赋值。需要计算、重编码或合并的来源，按下表命名；完整官方身份仍由来源记录、字典和映射保存。

先确认来源身份和研究关系，再按下表选择别名：

| 来源关系 | 别名要求及处理顺序 |
| --- | --- |
| 单个来源直接保留原值为最终结果 | 下载前使用已确认的最终结果名；原名已符合最终命名时直接沿用 |
| 已按[合并条件](04-public-r.md#yyds_coalesce-yyds_coalesce)确认可直接合并为同一结果的来源 | 自定别名统一使用最终结果名作为词干，加 `_1`、`_2` 等顺序后缀。下载前写清来源优先级；存在重叠时按已确认方案处理 |
| 已确认可合并，但原始编码或单位不同 | 下载前确定统一方法及对应关系，别名沿用上述顺序后缀；R 按方案统一后再合并 |
| 需要分别保留，或尚未确认可合并的来源 | 使用能区分含义或身份的名称，不编入同一合并组 |
| 不同文件或模块有同名变量 | 设置能够区分来源的唯一别名 |
| 无需区分来源身份，且不受变量族统一命名约束 | 不额外添加文件或模块后缀 |

来源的原始名称、文件或模块、时期及补充样本等身份完整保留在来源记录、字典和映射中；已确认合并的组内不因这些身份另混用语义后缀。命名一致不代表来源已经具备合并资格。

- 按成员编号重复展开的变量按完整变量族处理。
- 只要其中一个成员需要调查时期、模块或来源后缀，整组成员都使用同一后缀；不得只给发生重名的个别成员改名。
- 完整别名模式和编号范围写入 `definition_search_record.json` 的 `alias_families`。
- 连续数字成员用 `template`（含 `{n}`）与整数 `start/end`；字母、跳号或不连续成员用 `members` 明确列出全部最终别名，两种声明不混用。逐成员仍核对存在、唯一及不同族不重叠；原始槽位是否完整由实际目录和问卷证据判断。
- 最终别名在 dbCodeBook 页面选择变量时设置。
- 重新下载后的 `raw_data.csv` 和 `raw_codebook.csv` 必须直接带有这些别名；不得下载后修改 CSV 表头，也不得在正式 R 中复制、改名或按列位置制造别名。
- 正式 raw、codebook、公开 R、mapping 和完整定义链路保留每个来源的完整别名。
- 面向读者的紧凑来源图可以把已经核实属于同一组的重复成员合并成范围标签，但该标签只用于展示，不能反向改变正式来源清单。
- `definition_search_record.json` 保存来源关系、最终别名和变量族。
- 页面选择、预览、下载及恢复按本页公共步骤执行；数据库差异见所选库的差异说明。
- 记录模板和任务卡只保存本次事实，不另立命名规则。
- 最终手动选择的来源字段必须至少承担一种明确作用：参与定义、作为辅助判定条件，或执行本主题实际需要并会报告结论的验证。
- 仅用于“顺便保留”“可能链接”“标记来源版本”而未在当前主题使用的字段不得纳入。
- 平台自动提供且正式输出必需的记录键单独管理，不用无关业务字段代替记录键。

#### 先按出现位置区分三种变量关系

本流程有三种外观相近但用途不同的变量关系。读到“原始变量名映射”“来源映射”或“变量对应”时，先确认它出现在下面哪一个位置，再读取和修改；不能把一种关系的格式或取舍套到另一种关系上。

| 出现位置 | 用途 |
| --- | --- |
| `材料 → 1-提取变量` | 生成可直接粘贴到网站批量输入框的清单 |
| 正式 R 的 `add_mapping()`、`analysis_codebook` | 说明一个分析变量实际由哪些来源构成 |
| 定义卡变量名右侧的 `←` 来源 | 让读者查看该变量的完整定义来源 |

**网站批量输入清单**：

- 每个来源写成 `网站完整原始变量身份=下载别名`。
- 左侧逐字取自 `raw_codebook.csv` 的 `Variable`，保留模块或文件括号。
- 右侧逐字取自 `newname`；没有改名时，左右仍各写一次。
- 每项完整列出，以逗号分隔，不用范围标签或解释性文字。

**正式 R 的来源对应**：

- `add_mapping()` 追溯到全部参与赋值、路由、补值或完整性判断的原始变量。
- 可以同时保留中间变量；其来源关系须在传入渲染器的 `codebook` 或 `analysis_codebook` 中登记，并能递归追溯到全部最初来源。中间变量不能替代最初来源。
- 只作独立验证、没有参与生成的变量，不写成该变量的定义来源。

**定义卡来源**：

- 来源范围与正式 R 的 `add_mapping()` 追溯、去重后的原始来源一致，包括赋值、补零、缺失判定、路由和完整性判断所用来源。
- 公共渲染器从 `analysis_codebook$processed_vars` 读取来源，按已登记的正式来源关系递归展开中间变量并去重。
- 从 `raw_codebook$Variable` 和 `raw_codebook$newname` 的同一行，生成逐项完整的 `网站完整原始变量身份=下载别名`。
- 正式 R 不另设定义卡来源子集或展示文本。

网站批量输入示例：

```text
da040 (health status and functioning)=da040,
zda040 (health status and functioning)=zda040,
ztooth (health status and functioning)=ztooth
```

- 上例左侧的括号属于网站原始变量身份，不能省略；右侧才是下载后的列名。
- 生成时固定使用 `paste0(raw_codebook$Variable, "=", raw_codebook$newname)`，不从 `add_mapping()` 或定义卡来源文字反推。

## Download Commands

- 下载前预览核对来源身份与别名、记录数、文件层级和身份列，确认筛选、跳题及计算所需来源齐全。
- 重复成员变量族至少查看首项、中间项和末项，核对编号与后缀；预览抽查不能代替完整选择清单及落盘包校验。
- 各库具体 header、文件类型和连接键见对应数据库差异说明。

网站默认附带的连接列按数据库已核实的导出规则处理：保留来源身份和依赖，但不重复放入手选清单，不为默认列设置别名。检查器须按对应文件核对默认列确实存在，不能全局放行同名额外列。具体 Tracker 列见 [HRS 差异](../../databases/hrs/profile.md#tracker-默认连接列)。

### 固定选择与别名输入

- 从主线程已合并的 `READY` 来源记录生成选择清单：每个来源组的 `source_identities` 保存网站完整 `Variable (File)`，与 `raw_variables` 中的最终下载别名逐项对应。
- 同一来源可被多个概念引用，程序按完整身份去重；同一身份出现不同别名、不同身份共用别名或对应项缺失时停止，不替执行者猜测。
- 旧记录只有文件名时，先依据已取得的证据补全身份。

先离线生成动作及下载别名清单，两者来自同一输入，不从网页再抄一份：

```powershell
& $Python -X utf8 "$Skill/scripts/prepare_source_selection.py" --config $Config --database $Database --record "$Process/definition_search_record.json" --action-file "$Process/selection_action.json" --expect-vars-file "$Process/download_selection.txt"
& $Python -X utf8 "$Skill/scripts/playwright_session_action.py" --config $Config --mode select --database $Database --action "$Process/selection_action.json" --session $Session --session-workdir $SessionWorkdir --tab-id $TabId --out "$Process/selection_result.json"
```

- 固定动作只操作绑定页：检查页面和登录，打开批量输入框，填入完整清单，点击一次确认，核对网站返回的无效项，并确认页面最终已选来源的完整身份、别名及数量与本任务清单一致，且加载已经结束；不能仅凭数量相等认定选择完成。
- 别名由网站原有输入功能设置；不另写 `addTag`、直接请求验证接口或修改页面 DOM 的脚本，不预先清空旧选择，不逐项重复探索已确定的来源。

| 返回 | 处理 |
| --- | --- |
| `SELECTION_READY` | 选择完成，继续已有下载步骤；仍须通过原有包内来源核对 |
| `LOGIN_REQUIRED` | 按共用登录步骤交还用户，登录后再执行选择 |
| `SOURCE_REJECTED` / `SELECTION_COUNT_MISMATCH` / `SELECTION_CONTENT_MISMATCH` | 不下载；只调查返回的缺项、身份、别名或数量差异，需要修改方案时返回来源探索 |
| `INPUT_DIALOG_ALREADY_OPEN` | 保留现场。输入已完整填好、尚未提交且标签区为空时，在原动作副本中加 `selection_input_resume=true`；固定入口逐字核对输入后只确认一次。不符合时保留现场核实，不覆盖其它输入 |
| `WRONG_PAGE` / 控件变化 / 登录状态未知 | 核实绑定页或页面结构，不换页猜选项 |
| `SELECTION_UNCERTAIN` / `SESSION_UNAVAILABLE_OR_UNCERTAIN` | 保存结果并检查原动作。动作未结束时不重发；已结束且页面已有本批标签时，在原动作中加 `selection_resume=true`，用同一固定入口等待加载并核对完整身份和别名，不重复输入或确认。确实尚未选择时，才按完整清单重新选择，不触发下载 |

- 此入口适用于已配置数据库的现有批量输入页面。NHANES 普通来源的完整身份为 `Variable (常规(唯一SEQN))`，固定入口核对 `data-source-type`；已接入明细及 FPED 个人日总量使用各自完整的 `Variable (数据源类型)` 身份，支持类型及文件契约见 [NHANES 数据库差异](../../databases/nhanes/profile.md)。
- 已有独立 `Variable (File)=alias` 清单仍可用兼容参数 `--input`，新流程不再另抄一份。
- 来源含输入分隔符或页面不再支持此格式时明确报告，不静默删改身份。
- 离线生成成功只证明输入格式成立，不证明来源存在、已登录或获准下载；原下载准备检查仍须通过。

- 复用已记录的Chrome/Edge会话和本任务标签页，确认登录、来源清单和最终下载控件。
- `$Downloads`是执行入口保存动作结果及ZIP的目录，不猜测系统Downloads。
- 新设备与绑定方法见[浏览器会话](../write-boundaries.md#浏览器会话)。

1. 运行一次本地准备，建立快照和唯一尝试。成功后直接使用生成的动作文件，不复制脚本或重复准备：

```powershell
$Action = "$Process/download_action.json"
& $Python -X utf8 scripts/recover_dbcodebook_export.py --prepare-download $Downloads --snapshot-file "$Process/download_before.json" --action-file $Action --database $Database --base-url $BaseUrl --out $Formal --expect-vars-file "$Process/download_selection.txt"
```

2. 同一会话执行一次动作。入口在最终点击前建立下载事件监听，点击后等待事件、保存文件并返回实际路径；分派前原子登记尝试，连接丢失不允许重新分派同次付费动作：

```powershell
& $Python -X utf8 scripts/playwright_session_action.py --config $Config --mode download --action $Action --session $Session --session-workdir $SessionWorkdir --tab-id $TabId --out $Result
```

3. 返回 `DOWNLOAD_FILE_READY` 时将 `download_path` 原样作为 `$Archive`，校验并安装：

```powershell
& $Python -X utf8 scripts/recover_dbcodebook_export.py --archive $Archive --database $Database --out $Formal --expect-vars-file "$Process/download_selection.txt"
```

- 有意替换现有正式raw时才加 `--overwrite`。
- 返回 `observe_same_attempt` 时，保留原标签，用原 `$Action` 继续接收同一次下载，结果另存，不覆盖首次记录：

```powershell
& $Python -X utf8 scripts/playwright_session_action.py --config $Config --mode download-observe --action $Action --session $Session --session-workdir $SessionWorkdir --tab-id $TabId --out $ObserveResult
```

- `DOWNLOAD_EVENT_PENDING` 表示尚未收到浏览器下载事件，不证明服务器未生成；`DOWNLOAD_FILE_SAVING` 表示已收到事件、文件正在保存。
- 首次等待30秒后接收器仍保留，后续每次观察最多等20秒，不点击、不重新导出，也不导航原标签。
- 等待事件超过10分钟、标签关闭或接收器丢失时，转入原快照文件观察及同次下载记录核对；过期不授权重下。

返回 `run_watch_command` 时运行原快照对应的观察命令；观察器已安装文件则不重复安装。变量清单及包内CSV通过校验才算成功，点击返回或尝试已登记不等于文件已到达。

正常导出验收必须证明本次选择页的新包完整落盘，不能用找回测试替代。包安装核验结束下载计时；下载后实际取值、路径人数与方案修订另记sources工作或返工段。

## 下载结果与找回

| 结果 | 下一步 |
| --- | --- |
| 本次新包已校验安装 | 继续定义，不再等事件、找回或重下 |
| 临时文件仍在下载 | 保留原页和原快照继续观察，不重新准备 |
| 没有匹配文件 | 查看同次下载记录，不据此认定未生成或再次付费 |
| 多个匹配文件 | 辨明本次文件，不自动选最新一个 |

仅接受相对快照新增或变化、稳定且完整校验的包；旧包、临时文件及来源不符的包不作结果。分派前认领不能证明已点击，失败需根据原动作结果区分未点击、已提交和文件未取得。

| 本次尝试状态 | 允许的下一步 |
| --- | --- |
| 同时返回 `DOWNLOAD_NOT_CLICKED`、`operation_completed=true`、`click_requested=false` | 表示动作已结束且尚未调用最终下载点击。保留原动作、快照、尝试记录及结果；修复原因后，在原下载授权范围内用新文件名重新执行第1步准备，建立新尝试 |
| 已调用点击、已提交或提交状态不明 | 按观察、找回及付费重试规则处理，不能直接重新导出 |

不重发原动作，不覆盖旧文件。
超时、连接中断或未发现文件，都不能证明没有点击。

- 没有文件时，在原浏览器按本次时间、数据库、来源及别名核对下载记录。
- 已有对应记录且下载环境可用时才使用其找回入口，不重新导出。
- 直接下载链接先建立 `page.waitForEvent("download")` 再点击已核实链接，以 `saveAs` 保存到本次目录，再走同一archive校验。
- 页面显示“已找回”不代表落盘；仍无文件时保留事实，不消耗其它找回机会。

- 只有确证浏览器关闭或崩溃导致失败时，先用 `tests/probe_browser_download.py --browser msedge --config $Config --out <独立测试目录>`（Chrome用chrome）做免费本地19MB下载测试；它仅关闭自己的临时会话，不访问网站。
- 测试通过只证明测试环境可落盘，不证明生产会话恢复。
- 生产会话确已关闭才用原配置恢复并重新绑定；不凭saveAs错误断言崩溃，不新建登录挤掉其它任务。

- 观察或找回均不授权重新付费导出。
- 重试前说明已有记录及文件状态；不明确或仍在下载时停止重试。
- 用户已授权付费复测时，在确认前次未成功且无进行中的下载后沿用授权，不重复确认；该授权不包括改网站、重启服务或切换浏览器。

## 来源重叠核对

- 多个来源在相同时期覆盖同一研究概念，且方案需要将它们视为等值替代或按优先级合并时，比较该时期对应记录的非空值与缺失模式，记录总行数、双方非空可比人数、双方均缺失人数、缺失模式不同人数、有效值不同人数及采用理由。
- 首次比较在下载后、正式 R 前完成；第6步沿用仍有效的证据，核对实现是否遵循方案。
- 结果符合已定方案时继续；发现方案未解释的差异时返回来源环节调查，不用合并优先级掩盖问题，也不因已解释的差异固定要求用户重新裁决。
- 不同对象、不同含义的来源不作等值比较。

## 记录字段的阶段边界

- 下载后、编写正式 R 前，完成本页[来源重叠核对](#来源重叠核对)中影响来源选择或合并的实际数据比较；未解释的差异先返回来源方案。
- 第6步验证实现与该结论一致，不到成品阶段才首次确定来源关系。

- 下载后某个实际取值涉及哪些时期，直接从逐期统计提取，再用于探索记录和R注释，不手写另一份时期清单。
- 可运行 `scripts/observed_value_periods.py --raw <raw_data.csv> --variable <raw_data.csv中的实际列名> --value <完整原值> --period-column <时期列> --out <过程目录/取值时期.json>`；仅在已确认ID由“时期+分隔符+身份”组成时改传ID列并加 `--id-separator <分隔符>`。
- 这只证明实际出现范围，不能反推问卷施测范围或缺失原因。

下表右列在各自环节完成：实际人数归下载后数据核实；问卷展示标记归文案完成。不能在下载结束时提前填文案已展示。

| 字段 | 下载前 | 后续要求与完成时点 |
| --- | --- | --- |
| status / logic_review.result | READY；clear 或 reported_and_resolved，未决问题不得掩盖 | 继续保留真实结论 |
| directory_entries / discovery.value | 网页分支：完整 UI 路径且 verified_in_ui=true；本地分支：按[本地证据接口](../local-source-evidence.md)绑定查询结果，不冒称网页观察；discovery 指向已登记条目 | 保留同一来源身份 |
| 单期 source_group | handling_decision=single_period | 与实际时期核对 |
| questionnaire_evidence | 完整题文，或符合[题意概括条件](../evidence-and-literature.md#questionnaire-evidence)的已核实概括；两者均须核实必要选项和路径；材料位置按该节的 `local_material_scope` 和 `local_material_path` 登记 | 文案完成后：需展示项的rendered_in_copy=true、copy_locator指向实际文案；省略项按[问卷证据登记](../copy/questionnaire.md#问卷证据登记)登记，研究证据仍保留 |
| questionnaire_path_closure | 真实进入/退出条件；未知人数和统计结论用 null | 下载后数据核实、正式 R 前：observed_count 为非负整数，unexplained_count=0，实际闭合有依据 |
| human_record / evidence_steps | 探索记录存在同号 S001 等步骤标题 | 沿用可追溯步骤，不为过检查编造观察 |

- 跨期复用同一 raw 列但题义变化时，按研究概念登记来源组，在各组列出准确单期与路由；组间可以共享该 raw，下载清单只保留一次。
- 不同概念不能合并成一个定义；同一概念的跨期口径差异按[跨期结果合并](01-source-plan.md#跨期结果合并)处理。不在下载后复制来源列以绕过去重。

- 材料范围、相对路径和 `locator` 的写法见[材料定位要求](../evidence-and-literature.md#questionnaire-evidence)。
- 校验器提示基址错误时按提示改记录，不自动改选另一份材料。
