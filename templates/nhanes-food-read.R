# 食品判定页两文件包：直接读取人期结果；从结构式生成工作字典。
dt <- read.csv("raw_food.csv")
food_definitions <- readLines("food_definitions.txt", encoding = "UTF-8")
food_blocks <- split(food_definitions, cumsum(grepl("^定义名称：", food_definitions)))
food_blocks <- food_blocks[names(food_blocks) != "0"]

# 每项定义默认输出第1、2天的是否摄入和克数；旧结构式的特殊输出按原设置恢复。
name_z <- do.call(rbind, lapply(food_blocks, function(lines) {
  name_line <- which(grepl("^变量名：", lines))
  variable <- sub("^变量名：", "", lines[name_line])
  label <- sub("^定义名称：", "", lines[1])
  if (name_line > 2) {
    label <- paste(c(label, sub("^  ", "", lines[2:(name_line - 1)])), collapse = "\n")
  }
  day_line <- lines[grepl("^回顾日：", lines)]
  output_line <- lines[grepl("^输出指标：", lines)]
  days <- if (length(day_line)) {
    as.integer(gsub("[^12]", "", strsplit(sub("^回顾日：", "", day_line), "、")[[1]]))
  } else c(1, 2)
  outputs <- if (length(output_line)) {
    ifelse(strsplit(sub("^输出指标：", "", output_line), "、")[[1]] == "摄入克数", "grams", "flag")
  } else c("flag", "grams")
  rows <- expand.grid(output = outputs, day = days, stringsAsFactors = FALSE)
  variables <- paste0(
    variable,
    ifelse(rows$output == "grams", "_g", ""),
    "_d", rows$day
  )
  data.frame(
    Variable = variables,
    newname = variables,
    Label = paste0(
      label, "（第", rows$day, "天，",
      ifelse(rows$output == "grams", "摄入克数", "是否摄入"), "）"
    ),
    stringsAsFactors = FALSE
  )
}))
data <- dt
