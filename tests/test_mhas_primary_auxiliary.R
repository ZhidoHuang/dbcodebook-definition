args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==3L)
root <- normalizePath(args[[1]],winslash="/",mustWork=TRUE)
directory <- normalizePath(args[[2]],winslash="/",mustWork=TRUE)
report_path <- args[[3]]
Sys.setenv(DBCODEBOOK_DEFINITION_SKILL_ROOT=root)
source(file.path(root,"scripts","mhas_primary_auxiliary.R"))
source(file.path(root,"scripts","render_definition_bundle.R"))
source(file.path(root,"scripts","check_public_raw_reads.R"))
record_path <- file.path(directory,"definition_search_record.json")
record <- jsonlite::fromJSON(record_path,simplifyVector=FALSE)
plan <- record$mhas_primary_auxiliary
ids <- unlist(plan$primary_identity_columns,use.names=FALSE)
native <- function(name) read.csv(file.path(directory,name),colClasses=setNames(rep("character",length(ids)),ids))
primary <- native(plan$primary_file);auxiliary <- native(plan$auxiliary_file)
cases <- list()
positive <- function(label, expr) {
  result <- tryCatch({force(expr);NULL},error=function(e) conditionMessage(e))
  cases[[length(cases)+1L]] <<- list(name=label,type="positive",ok=is.null(result),error=result)
}
negative <- function(label, expr) {
  result <- tryCatch({force(expr);NULL},error=function(e) conditionMessage(e))
  cases[[length(cases)+1L]] <<- list(name=label,type="negative",ok=!is.null(result),rejection=result)
}
positive("same-year matching, wrong person and wrong year retained NA", {
 index <- mhas_core_auxiliary_index(primary,auxiliary,plan)
 stopifnot(identical(index,c(3L,1L,2L,NA_integer_,NA_integer_,NA_integer_)))
 mapped <- auxiliary$aux_age_12[index]
 stopifnot(length(mapped)==nrow(primary),all(is.na(mapped[c(4,5,6)])))
})
positive("renderer independently checks all primary rows and eight identities", {
 validate_mhas_primary_auxiliary_render(list(primary,primary,primary),plan,record_path,directory)
})
positive("standalone explicit contract binds original dictionary", {
 validate_mhas_primary_auxiliary_render(list(primary),plan,"",directory)
})
positive("blank unused identity and NA remain equivalent", {
 f <- primary
 for (name in ids) f[[name]][f[[name]]==""] <- NA_character_
 validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("auxiliary duplicate key never silently selects first", {
 f <- rbind(auxiliary,auxiliary[1,,drop=FALSE]);mhas_core_auxiliary_index(primary,f,plan)
})
negative("auxiliary values cannot be used outside bound same year", {
 f <- auxiliary;f$aux_sexo[4] <- "1.Male";mhas_core_auxiliary_index(primary,f,plan)
})
negative("original primary row order cannot change", {
 f <- primary[c(2,1,3:nrow(primary)),,drop=FALSE]
 validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("unmatched main row cannot be dropped", {
 validate_mhas_primary_auxiliary_render(list(primary[-nrow(primary),,drop=FALSE]),plan,record_path,directory)
})
negative("auxiliary-only or future row cannot be appended", {
 f <- rbind(primary,primary[1,,drop=FALSE]);f$ID[nrow(f)] <- "2015|00007|01";f$Wave_id[nrow(f)] <- "2015"
 validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("leading zeros cannot be lost", {
 f <- primary;f$cunicah[1] <- "7";validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("default identities must stay character", {
 f <- primary;f$ps3 <- as.numeric(f$ps3);validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("main plus auxiliary without explicit contract cannot shrink outputs", {
 validate_mhas_primary_auxiliary_render(list(primary),NULL,"",directory)
})
negative("bound source plan cannot omit renderer contract", {
 validate_mhas_primary_auxiliary_render(list(primary),NULL,record_path,directory)
})
negative("renderer cannot alter bound join periods", {
 changed <- plan;changed$join_periods <- c("2001","2003","2012","2016")
 validate_mhas_primary_auxiliary_render(list(primary),changed,record_path,directory)
})
negative("renderer cannot pretend a module union", {
 f <- primary;f$source_module <- "MHAS_ANCILLARY_ANTHROPOMETRICS_BIOMARKERS"
 validate_mhas_primary_auxiliary_render(list(f),plan,record_path,directory)
})
negative("auxiliary aliases cannot replace original identity columns", {
 reserved <- record;old <- reserved$mhas_primary_auxiliary$auxiliary_bindings[[1]]$alias
 reserved$mhas_primary_auxiliary$auxiliary_bindings[[1]]$alias <- "ID"
 for (i in seq_along(reserved$source_groups)) if (identical(reserved$source_groups[[i]]$raw_variables,list(old)))
   reserved$source_groups[[i]]$raw_variables <- list("ID")
 for (i in seq_along(reserved$mhas_selection$inputs)) for (raw in names(reserved$mhas_selection$inputs[[i]]$aliases))
   if (identical(reserved$mhas_selection$inputs[[i]]$aliases[[raw]],old)) reserved$mhas_selection$inputs[[i]]$aliases[[raw]] <- "ID"
 mhas_validate_primary_auxiliary(reserved$mhas_primary_auxiliary,reserved)
})
classes <- paste(paste0('"',ids,'"="character"'),collapse=",")
lines <- c(paste0('dt <- read.csv("',plan$primary_file,'",colClasses=c(',classes,'))'),
 paste0('core_dt <- read.csv("',plan$auxiliary_file,'",colClasses=c(',classes,'))'),
 'name_z <- read.csv("raw_codebook.csv")')
positive("public raw-read gate accepts only source-bound native pair", {
 check_public_raw_reads(lines,"MHAS",directory,record_path)
})
negative("public raw-read gate without opt-in still rejects mixed files", {
 check_public_raw_reads(lines,"MHAS",directory,"")
})
negative("public raw-read gate requires every default identity character", {
 bad <- sub(',"ps3"="character"','',lines,fixed=TRUE)
 check_public_raw_reads(bad,"MHAS",directory,record_path)
})
negative("public raw-read gate cannot drop auxiliary file silently", {
 check_public_raw_reads(lines[-2],"MHAS",directory,record_path)
})
positive("auxiliary column count comes from source plan, not topic constants", {
 fewer <- record;keep <- c("sex_12","age_12")
 fewer$mhas_primary_auxiliary$auxiliary_bindings <- Filter(function(b) any(vapply(keep,function(k) startsWith(b$source_identity,paste0(k," (")),logical(1))),plan$auxiliary_bindings)
 fewer$source_groups <- Filter(function(g) !endsWith(g$source_identities[[1]]," (MHAS_SURVEY_CORE_RESPONDENT)") || any(vapply(keep,function(k) startsWith(g$source_identities[[1]],paste0(k," (")),logical(1))),record$source_groups)
 fewer$mhas_selection$inputs <- Filter(function(i) i$file!="MHAS_SURVEY_CORE_RESPONDENT" || identical(names(i$period_bindings),"2012"),record$mhas_selection$inputs)
 mhas_validate_primary_auxiliary(fewer$mhas_primary_auxiliary,fewer)
})
passed <- vapply(cases,function(x)x$ok,logical(1))
report <- list(ok=all(passed),tests=length(cases),passed=sum(passed),failed=sum(!passed),
 scope="synthetic_contract_only",new_raw_read=FALSE,shared_applied=FALSE,cases=cases)
jsonlite::write_json(report,report_path,pretty=TRUE,auto_unbox=TRUE,null="null")
cat(jsonlite::toJSON(report[c("ok","tests","passed","failed","scope")],auto_unbox=TRUE),"\n")
if (!all(passed)) {
 for (x in cases[!passed]) cat(x$name,": ",if(is.null(x$error)) "unexpected acceptance" else x$error,"\n",sep="")
 quit(status=1L)
}
