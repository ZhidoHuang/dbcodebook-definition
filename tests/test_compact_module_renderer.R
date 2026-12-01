# Run from the Skill root. This creates only a temporary synthetic topic.
local({
  root <- normalizePath(".", winslash="/")
  source(file.path(root, "scripts/summary_fact_helpers.R"), encoding="UTF-8")
  source(file.path(root, "scripts/render_definition_bundle.R"), encoding="UTF-8")
  library(dbCodeBookr)
  library(openxlsx)
  Sys.setenv(DBCODEBOOK_DEFINITION_SKILL_ROOT=root)
  before_dir <- getwd()
  folder <- tempfile("compact_module_11_")
  dir.create(folder)
  on.exit(setwd(before_dir), add=TRUE)
  setwd(folder)

  vars <- sprintf("defined_%02d", 1:11)
  vars[1] <- "defined_01_ng.ml"
  raw <- "raw_source_only"
  periods <- c("2017-2018", "2017-2020")
  db <- data.frame(SEQN=as.character(1:4), YEAR=rep(periods, each=2), raw_source_only=101:104)
  for (v in vars) db[[v]] <- c(1, 2, NA_real_, 3)
  analysis <- db[c("SEQN", "YEAR", vars)]
  raw_book <- data.frame(Variable="ORIGINAL_SOURCE", newname=raw, Label="SOURCE_ONLY_MARKER")
  analysis_book <- data.frame(Variable=vars, original_vars="ORIGINAL_SOURCE",
    processed_vars=raw, Label=paste0("检测", seq_along(vars)), count=1L)
  book <- dplyr::bind_rows(
    data.frame(Variable=c("SEQN", "YEAR", raw), original_vars=c("SEQN", "YEAR", "ORIGINAL_SOURCE"),
      processed_vars=c("SEQN", "YEAR", raw), Label=c("编号", "周期", "SOURCE_ONLY_MARKER"), count=1L),
    analysis_book)
  # Default cycle participates in the first definition; it is not a manually selected source.
  analysis_book$original_vars[1] <- "ORIGINAL_SOURCE, YEAR"
  analysis_book$processed_vars[1] <- paste(raw, "YEAR", sep=", ")
  analysis_book$count[1] <- 2L
  book$original_vars[book$Variable==vars[1]] <- analysis_book$original_vars[1]
  book$processed_vars[book$Variable==vars[1]] <- analysis_book$processed_vars[1]
  book$count[book$Variable==vars[1]] <- 2L
  # One source is already named as its final result. Its original English label
  # stays in the source dictionary, while the result uses the confirmed label.
  raw_book <- rbind(raw_book, data.frame(Variable="UNCHANGED_SOURCE", newname=vars[2],
    Label="ORIGINAL_ENGLISH_LABEL"))
  analysis_book$original_vars[2] <- "UNCHANGED_SOURCE"
  analysis_book$processed_vars[2] <- vars[2]
  analysis_book$Label[2] <- "检测二（ng/mL）"
  book$original_vars[book$Variable==vars[2]] <- "UNCHANGED_SOURCE"
  book$processed_vars[book$Variable==vars[2]] <- vars[2]
  book$Label[book$Variable==vars[2]] <- "ORIGINAL_ENGLISH_LABEL"
  before_objects <- list(db=db, book=book, analysis=analysis, analysis_book=analysis_book)
  files <- c("analysis_db.xlsx", "analysis_codebook.xlsx")
  objects <- list(analysis, analysis_book)
  for (i in seq_along(files)) write.xlsx(objects[[i]], files[i])
  before_hashes <- tools::md5sum(files)
  writeLines(c("---", "topic_kind: module", "---", "",
    "# NHANES — 检测模块（Test Module）", "", "## 摘要导读", "",
    paste0("本主题定义 **11** 个变量：", paste0("[[序号:", seq_along(vars), "]]**检测", seq_along(vars), "**", collapse="、"), "。"), "", "## 小book提示", "",
    "保留每日发布的检测数值。"), "文案.md", useBytes=TRUE)
  writeLines(c("# synthetic public code", "print('fixture')", "# 输出"), "define_fixture.R")
  criteria_lines <- unlist(lapply(seq_along(vars), function(i) c(
    paste0("### ", vars[i]), "", "#### 定义", "", paste0("检测", i, "的发布数值。"), "",
    "#### 定义逻辑", "", "保留来源发布的检测数值。", "", "#### 分类", "", "- [数值] 检测单位。", "")))
  writeLines(c(readLines("文案.md", encoding="UTF-8"), "", "## Criteria", "", criteria_lines), "文案.md", useBytes=TRUE)
  copy <- read_definition_copy(vars)
  stopifnot(!copy$display_policy$compact_module, identical(names(copy$criteria), vars))
  reject <- function(expr) stopifnot(inherits(tryCatch({force(expr); NULL}, error=identity), "error"))
  reject(validate_definition_display_policy(copy$display_policy, rev(vars)))
  stale_policy <- copy$display_policy; stale_policy$compact_module <- TRUE
  reject(validate_definition_display_policy(stale_policy, vars))
  stopifnot(is.null(validate_definition_display_policy(NULL, vars)))
  # A business category must not silently change the final variable order.
  sample_wide <- data.frame(Variable=vars, category="Defined variables")
  ordered_groups <- setNames(c(rep("甲类", 5), rep("乙类", 6)), vars)
  stopifnot(identical(as.character(definition_component_categories(
    sample_wide, vars, ordered_groups)$data$Variable), vars))
  interleaved_groups <- setNames(rep(c("甲类", "乙类"), length.out=length(vars)), vars)
  reject(definition_component_categories(sample_wide, vars, interleaved_groups))
  reverse_levels <- factor(ordered_groups, levels=c("乙类", "甲类"))
  names(reverse_levels) <- vars
  reject(definition_component_categories(sample_wide, vars, reverse_levels))

  display <- c("a", "b", "c", "calc_b", "calc_a", "calc_extra")
  groups <- setNames(c("First", "First", "Second", "Second·Components",
    "First·Components", "Extra·Components"), display)
  expected <- c("First·Components", "First", "Second·Components", "Second", "Extra·Components")
  for (mapping in list(groups, setNames(factor(groups, levels = unique(groups)), display))) {
    prepared <- definition_component_categories(data.frame(Variable = display), display[1:3], mapping)
    stopifnot(identical(prepared$groups, expected),
      identical(prepared$data$Variable, c("calc_a", "a", "b", "calc_b", "c", "calc_extra")))
  }

  # Observe the real renderer inputs without replacing chart or HTML generation.
  detail_calls <- list(); long_inputs <- NULL; compact_test <- TRUE
  real_details <- dbCodeBookr::generate_var_details
  real_long <- dbCodeBookr::generate_html_definition_long
  generate_var_details <- function(data, ...) {
    detail_calls[[length(detail_calls)+1L]] <<- names(data)
    if (compact_test) stopifnot(identical(setdiff(names(data), "year"), vars))
    real_details(data, ...)
  }
  generate_html_definition_long <- function(heat_df, meta_df, ...) {
    long_inputs <<- list(heat=heat_df, meta=meta_df)
    if (compact_test) stopifnot(identical(as.character(heat_df$Variable), vars),
      all(as.character(heat_df$category)=="检测"),
      !any(c("Definition", "Criteria") %in% names(meta_df)))
    real_long(heat_df, meta_df, ...)
  }
  generate_html_definition <- function(...) {
    # Definition output is required for a module of any size.
    dbCodeBookr::generate_html_definition(...)
  }
  # Source the function into this scope so its calls resolve the observing wrappers.
  environment(render_definition_bundle) <- environment()
  writeLines("STALE_DEFINITION", "NHANES_compact_definition.html")
  render_definition_bundle(data=db, db_data=db, codebook=book, analysis_data=analysis,
    analysis_codebook=analysis_book, analysis_vars=vars, raw_vars=c(raw, vars[2]), raw_codebook=raw_book,
    criteria=copy$criteria, summary_meanings=setNames(analysis_book$Label, vars),
    summary_groups=setNames(rep("检测", 11), vars), component_groups=setNames(rep("检测", 11), vars), summary_entry=copy$summary_entry,
    summary_selection=NULL, summary_insight_items=copy$summary_insight_items,
    summary_source=list(path=c("Core > A", "Core > B"), variable_count=88),
    file_stem="compact", note_name="note.md", qa_title="fixture QA", transaction_id="fixture",
    script_file="define_fixture.R", database="NHANES", cycle_order=periods,
    reference_lines=copy$reference_lines, display_policy=copy$display_policy)
  stopifnot(length(detail_calls)==2L, !is.null(long_inputs),
    file.exists("NHANES_compact_definition.html"), file.exists("NHANES_compact_detail.html"))
  note <- readLines("note.md", encoding="UTF-8")
  html <- paste(readLines("NHANES_compact_detail.html", encoding="UTF-8"), collapse="\n")
  stopifnot("## 定义" %in% note,
    !any(grepl("STALE_DEFINITION", readLines("NHANES_compact_definition.html"))),
    !grepl("Source variables", html, fixed=TRUE), grepl('data-variable-role="defined"', html, fixed=TRUE),
    grepl('data-component-group="检测" data-variable-role="defined">检测</a>', html, fixed=TRUE),
    !grepl("SOURCE_ONLY_MARKER", html, fixed=TRUE),
    all(vapply(vars, grepl, logical(1), x=html, fixed=TRUE)),
    identical(before_hashes, tools::md5sum(files)),
    identical(before_objects, list(db=db, book=book, analysis=analysis, analysis_book=analysis_book)))
  stopifnot(grepl('>检测二（ng/mL）</td>', html, fixed=TRUE),
    grepl('<span class="var-summary">检测二（ng/mL）</span>', html, fixed=TRUE),
    !grepl("ORIGINAL_ENGLISH_LABEL", html, fixed=TRUE),
    '- component card label overrides: {}' %in% readLines("NHANES_compact_QA.txt", encoding="UTF-8"))
  for (i in seq_along(files)) {
    actual <- read.xlsx(files[i])
    stopifnot(identical(names(actual), names(objects[[i]])),
      isTRUE(all.equal(actual, objects[[i]], check.attributes=FALSE)))
  }
  # A legacy topic without metadata, and without a policy argument, keeps the
  # complete definition output. Reuse the dotted result name in this path too.
  compact_test <- FALSE
  single <- vars[1]
  writeLines(c("# NHANES — 检测（Test）", "", "## 摘要导读", "",
    "本主题定义 **1** 个变量：①**检测数值**。", "", "## Criteria", "",
    paste0("### ", single), "", "#### 定义", "", "检测的发布数值。", "",
    "#### 定义逻辑", "", "保留来源发布的检测数值。", "", "#### 分类", "",
    "- [数值] 检测单位。", "", "## 小book提示", "", "保留每日发布的检测数值。"),
    "文案.md", useBytes=TRUE)
  legacy_copy <- read_definition_copy(single)
  stopifnot(!legacy_copy$display_policy$compact_module,
    identical(legacy_copy$display_policy$topic_kind, "standard"))
  render_definition_bundle(data=db, db_data=db, codebook=book,
    analysis_data=analysis[c("SEQN", "YEAR", single)], analysis_codebook=analysis_book[1,,drop=FALSE],
    analysis_vars=single, raw_vars=raw, raw_codebook=raw_book, criteria=legacy_copy$criteria,
    summary_meanings=setNames(analysis_book$Label[1], single),
    summary_groups=setNames("检测", single), component_groups=setNames("Test Module", single), summary_entry=legacy_copy$summary_entry,
    component_card_labels=setNames("已确认的旧卡片说明（ng/mL）", single),
    summary_selection=NULL, summary_insight_items=legacy_copy$summary_insight_items,
    summary_source=list(lines=list("本主题在数据中对应 88 个原始变量，可从目录进入检索。")),
    file_stem="legacy", note_name="legacy-note.md", qa_title="legacy QA", transaction_id="fixture",
    script_file="define_fixture.R", database="NHANES", cycle_order=periods)
  for (output in c("note.md", "legacy-note.md")) {
    rendered <- paste(readLines(output, encoding="UTF-8"), collapse="\n")
    stopifnot(!grepl("raw-source-link|source-directory-tree|88 个原始变量|进入检索", rendered),
      grepl("检测数值", rendered, fixed=TRUE))
  }
  stopifnot(file.exists("NHANES_legacy_definition.html"),
    "## 定义" %in% readLines("legacy-note.md", encoding="UTF-8"),
    length(detail_calls)==4L, identical(before_hashes, tools::md5sum(files)))
  legacy_html <- paste(readLines("NHANES_legacy_detail.html", encoding="UTF-8"), collapse="\n")
  override_record <- grep("^- component card label overrides: ",
    readLines("NHANES_legacy_QA.txt", encoding="UTF-8"), value=TRUE)
  stopifnot(grepl('>已确认的旧卡片说明（ng/mL）</td>', legacy_html, fixed=TRUE),
    grepl('<span class="var-summary">已确认的旧卡片说明（ng/mL）</span>', legacy_html, fixed=TRUE),
    identical(jsonlite::fromJSON(sub("^- component card label overrides: ", "", override_record))[[single]],
      "已确认的旧卡片说明（ng/mL）"),
    identical(before_objects, list(db=db, book=book, analysis=analysis, analysis_book=analysis_book)))
  # A calculated intermediate is displayed, while its raw input is never charted.
  component_db <- db
  component_db$deficit <- as.integer(component_db[[single]] > 1)
  component_book <- rbind(book, data.frame(Variable="deficit", original_vars="ORIGINAL_SOURCE",
    processed_vars=raw, Label="计算缺陷", count=1L))
  render_definition_bundle(data=component_db, db_data=component_db, codebook=component_book,
    analysis_data=analysis[c("SEQN", "YEAR", single)], analysis_codebook=analysis_book[1,,drop=FALSE],
    analysis_vars=single, raw_vars=raw, raw_codebook=raw_book, criteria=legacy_copy$criteria,
    summary_meanings=setNames(analysis_book$Label[1], single), summary_groups=setNames("检测", single),
    component_groups=setNames(c("FI", "FI·Components"), c(single, "deficit")),
    summary_entry=legacy_copy$summary_entry, summary_selection=NULL,
    summary_insight_items=legacy_copy$summary_insight_items, file_stem="components", note_name="components.md",
    qa_title="fixture QA", transaction_id="fixture", script_file="define_fixture.R",
    database="NHANES", cycle_order=periods)
  component_html <- paste(readLines("NHANES_components_detail.html", encoding="UTF-8"), collapse="\n")
  stopifnot(identical(as.character(long_inputs$heat$Variable), c("deficit", single)),
    identical(as.character(long_inputs$heat$category), c("FI·Components", "FI")),
    grepl('data-variable-role="component">FI·Components</a>', component_html, fixed=TRUE),
    grepl('data-variable-role="defined">FI</a>', component_html, fixed=TRUE),
    !grepl("data-component-title|Source variables|Defined variables|SOURCE_ONLY_MARKER", component_html),
    identical(before_hashes, tools::md5sum(files)))
  setwd(before_dir)
  unlink(folder, recursive=TRUE)
  cat("COMPACT_MODULE_RENDER_PASS: 11 variables; real detail HTML and complete Criteria; no source charts; two xlsx and original objects unchanged; dotted names and legacy NULL-policy full render pass\n")
})

local({
  root <- normalizePath(".", winslash="/")
  before_dir <- getwd()
  folder <- tempfile("definition_template_")
  dir.create(folder)
  on.exit({ setwd(before_dir); unlink(folder, recursive=TRUE) }, add=TRUE)
  setwd(folder)
  suppressPackageStartupMessages(library(dplyr))
  suppressPackageStartupMessages(library(openxlsx))
  data <- data.frame(ID=c("a", "b"), id=c("1", "2"), year=c(2011, 2011),
    source_a=c(1, 2), source_b=c(2, 3), defined_value=c(3, 5))
  name_z <- data.frame(Variable=c("A (file)", "B (file)"), newname=c("source_a", "source_b"))
  source(file.path(root, "templates/public-r-dictionary.R"), encoding="UTF-8", local=TRUE)
  stopifnot(identical(sort(list.files()), c("analysis_codebook_topic.xlsx", "analysis_db_topic.xlsx")))
  exported_data <- read.xlsx("analysis_db_topic.xlsx")
  exported_dictionary <- read.xlsx("analysis_codebook_topic.xlsx")
  stopifnot(identical(names(exported_data), c("ID", "id", "year", "defined_value")),
    identical(exported_data$defined_value, c(3, 5)),
    identical(exported_dictionary$Variable, "defined_value"),
    identical(exported_dictionary$processed_vars, "source_a, source_b"),
    all(c("source_a", "source_b") %in% names(db_data)),
    identical(codebook$Variable, names(db_data)))
  source(file.path(root, "scripts/render_definition_bundle.R"), encoding="UTF-8", local=TRUE)
  stopifnot(identical(format_definition_card_sources(analysis_codebook, name_z, codebook),
    c(defined_value="A (file)=source_a, B (file)=source_b")))
  cat("PUBLIC_TEMPLATE_OUTPUTS_PASS\n")
})
