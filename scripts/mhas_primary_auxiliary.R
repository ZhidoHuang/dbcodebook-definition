# Fixed MHAS file pair only. The source plan owns auxiliary column identities.
mhas_aux_normalize <- function(x) {
  if (is.list(x)) {
    if (is.null(names(x)) && length(x) && all(vapply(x,function(y) is.atomic(y) && length(y)==1L,logical(1))))
      return(mhas_aux_normalize(unlist(x,use.names=FALSE)))
    if (!is.null(names(x))) x <- x[order(names(x))]
    return(lapply(x, mhas_aux_normalize))
  }
  if (is.integer(x)) return(as.numeric(x))
  x
}

mhas_validate_primary_auxiliary <- function(plan, record = NULL, book = NULL) {
  primary <- "MHAS_ANCILLARY_ANTHROPOMETRICS_BIOMARKERS"
  auxiliary <- "MHAS_SURVEY_CORE_RESPONDENT"
  fixed <- list(schema_version=1, kind="anthropometrics_core_same_year_v1",
    primary_file=paste0("raw_data_",primary,".csv"), auxiliary_file=paste0("raw_data_",auxiliary,".csv"),
    join_keys=c("ID","Wave_id"), join_periods=c("2001","2003","2012"),
    primary_periods=c("2001","2003","2012","2016"), join="left_to_primary",
    unmatched_primary="retain_na", duplicate_auxiliary_key="stop", auxiliary_rows="lookup_only",
    primary_rows="all_in_original_order", identity_policy="preserve_primary_unchanged")
  if (!is.list(plan) || anyDuplicated(names(plan)) || !setequal(names(plan),c(names(fixed),"auxiliary_bindings","primary_identity_columns")))
    stop("Invalid MHAS primary/auxiliary fields.")
  for (name in names(fixed)) if (!identical(mhas_aux_normalize(plan[[name]]),mhas_aux_normalize(fixed[[name]])))
    stop("Only the verified Anthropometrics/Core same-year contract is supported.")
  identities <- as.character(unlist(plan$primary_identity_columns,use.names=FALSE))
  defaults <- c("ID","Wave_id","cunicah","np","acthog","ent2","unhhid","ps3","source_file","source_row")
  if (!all(c("ID","Wave_id") %in% identities) || anyDuplicated(identities) || any(!identities %in% defaults))
    stop("Invalid original primary identity declaration.")
  bindings <- plan$auxiliary_bindings
  if (!is.list(bindings) || !length(bindings)) stop("Settled auxiliary sources are required.")
  ids <- aliases <- character()
  for (b in bindings) {
    periods <- as.character(unlist(b$business_periods,use.names=FALSE))
    if (!is.list(b) || !setequal(names(b),c("source_identity","alias","business_periods","purpose")) ||
        !is.character(b$source_identity) || length(b$source_identity)!=1L ||
        !grepl(paste0("^[^()[:space:]]+ \\(",auxiliary,"\\)$"),b$source_identity) ||
        !b$purpose %in% c("age","sex") || !is.character(b$alias) || length(b$alias)!=1L ||
        b$alias %in% c(defaults,"UNHHIDNP","CUNICAH","NP","codent01","codent03","source_module") ||
        !grepl("^[A-Za-z][A-Za-z0-9_.]*$",b$alias) || !length(periods) || anyDuplicated(periods) ||
        any(!periods %in% fixed$join_periods)) stop("Invalid source-bound Core age/sex auxiliary input.")
    ids <- c(ids,b$source_identity); aliases <- c(aliases,b$alias)
  }
  if (anyDuplicated(ids) || anyDuplicated(aliases)) stop("Duplicate auxiliary source or alias.")
  if (!is.null(record)) {
    if (!identical(toupper(record$database),"MHAS") || !is.null(record$mhas_analysis_scope) ||
        !is.null(record$identity_keys) || (!is.null(record$analysis_unit) && record$analysis_unit!="person_period"))
      stop("Auxiliary contract cannot use a module union or another identity unit.")
    if (!identical(mhas_aux_normalize(record$mhas_primary_auxiliary),mhas_aux_normalize(plan)))
      stop("Renderer auxiliary declaration differs from the bound source record.")
    if (!identical(record$mhas_selection$mode,"raw_columns")) stop("Auxiliary contract requires raw-column selection.")
    business <- list()
    for (item in record$mhas_selection$inputs) if (identical(item$file,auxiliary)) {
      for (period in names(item$period_bindings)) {
        variable <- item$period_bindings[[period]]
        identity <- paste0(variable," (",auxiliary,")")
        alias <- item$period_aliases[[period]]
        if (is.null(alias)) alias <- item$aliases[[variable]]
        if (!is.null(business[[identity]]) && (!identical(business[[identity]]$alias,alias) || period %in% business[[identity]]$periods))
          stop("Duplicated/conflicting auxiliary business selection.")
        if (is.null(business[[identity]])) business[[identity]] <- list(alias=alias,periods=character())
        business[[identity]]$periods <- c(business[[identity]]$periods,period)
      }
    }
    if (!setequal(names(business),ids)) stop("Auxiliary business sources differ from the settled plan.")
    for (b in bindings) if (!identical(business[[b$source_identity]]$alias,b$alias) ||
        !setequal(business[[b$source_identity]]$periods,unlist(b$business_periods,use.names=FALSE)))
      stop("Auxiliary business periods/aliases differ from the settled plan.")
    pairs <- do.call(rbind,lapply(record$source_groups,function(g) {
      if (length(g$source_identities)!=length(g$raw_variables)) stop("Invalid source group.")
      data.frame(Variable=unlist(g$source_identities),newname=unlist(g$raw_variables))
    }))
    if (!is.null(book) && (!setequal(paste(book$Variable,book$newname),paste(pairs$Variable,pairs$newname)) || nrow(book)!=nrow(pairs)))
      stop("Source record and raw dictionary differ.")
    book <- pairs
  }
  if (!is.null(book)) {
    if (!all(c("Variable","newname") %in% names(book)) || anyDuplicated(book$Variable) || anyDuplicated(book$newname))
      stop("Invalid auxiliary source dictionary.")
    owner <- sub("^.* \\(([^()]*)\\)$","\\1",book$Variable)
    if (!setequal(unique(owner),c(primary,auxiliary))) stop("Exactly the two native files must be selected.")
    own <- owner==auxiliary
    if (!setequal(book$Variable[own],ids) || !identical(as.character(book$newname[match(ids,book$Variable)]),aliases))
      stop("Auxiliary identities/aliases differ from the settled dictionary.")
  }
  invisible(plan)
}

mhas_aux_identity_check <- function(frame, source) {
  periods <- if (source=="primary") c("2001","2003","2012","2016") else c("2001","2003","2012","2015","2018","2021","2024")
  if (!all(c("ID","Wave_id") %in% names(frame)) || !is.character(frame$ID) || !is.character(frame$Wave_id) ||
      anyNA(frame[c("ID","Wave_id")]) || any(!nzchar(frame$ID)) || anyDuplicated(frame$ID) ||
      anyDuplicated(frame[c("ID","Wave_id")]) || any(!frame$Wave_id %in% periods) ||
      any(!startsWith(frame$ID,paste0(frame$Wave_id,"|")))) stop("Invalid MHAS source identity/period or duplicate auxiliary key.")
  shapes <- if (source=="primary") list(c("unhhid","ps3"),c("cunicah","acthog","ent2"),c("cunicah","np")) else
    list("unhhidnp",c("cunicah","np"),c("unhhid","np"),c("cunicah","acthog","ent2"),c("cunicah","ent2"),c("unhhid","ps3"),c("cunicah","acthog","codent03"),c("cunicah","codent01"))
  for (i in seq_len(nrow(frame))) {
    accepted <- FALSE
    wanted <- if (source=="primary") shapes[if (frame$Wave_id[i]=="2001") 1L else if (frame$Wave_id[i]=="2003") 2L else 3L] else shapes
    for (shape in wanted) {
      columns <- match(tolower(shape),tolower(names(frame)))
      if (anyNA(columns)) next
      values <- vapply(columns,function(j) {
        x <- frame[[j]][i]
        if (is.na(x)) "" else sub("(?<=\\d)\\.0$","",trimws(as.character(x)),perl=TRUE)
      },character(1))
      if (all(nzchar(values)) && identical(frame$ID[i],paste(c(frame$Wave_id[i],values),collapse="|"))) accepted <- TRUE
    }
    if (!accepted) stop("MHAS source ID differs from its own original components.")
  }
  invisible(TRUE)
}

mhas_core_auxiliary_index <- function(primary, auxiliary, plan) {
  mhas_validate_primary_auxiliary(plan)
  mhas_aux_identity_check(primary,"primary");mhas_aux_identity_check(auxiliary,"auxiliary")
  for (b in plan$auxiliary_bindings) {
    if (!b$alias %in% names(auxiliary)) stop("Missing bound Core source column.")
    outside <- !auxiliary$Wave_id %in% unlist(b$business_periods)
    values <- auxiliary[[b$alias]][outside]
    if (any(!is.na(values) & as.character(values)!="")) stop("Auxiliary value outside verified business period.")
  }
  result <- match(paste(primary$ID,primary$Wave_id,sep="\r"),paste(auxiliary$ID,auxiliary$Wave_id,sep="\r"))
  result[!primary$Wave_id %in% unlist(plan$join_periods)] <- NA_integer_
  result
}

validate_mhas_primary_auxiliary_frames <- function(frames, plan, source_record_path=Sys.getenv("DBCODEBOOK_DEFINITION_SOURCE_RECORD"), source_dir=".") {
  record <- if (nzchar(source_record_path)) jsonlite::fromJSON(source_record_path,simplifyVector=FALSE) else NULL
  if (!setequal(list.files(source_dir,pattern="^raw_data.*\\.csv$"),c(plan$primary_file,plan$auxiliary_file)))
    stop("Primary/auxiliary requires exactly the two native source files.")
  book <- read.csv(file.path(source_dir,"raw_codebook.csv"),check.names=FALSE)
  mhas_validate_primary_auxiliary(plan,record,book)
  defaults <- c("ID","Wave_id","UNHHIDNP","CUNICAH","NP","cunicah","np","unhhid","ps3","acthog","ent2","codent01","codent03","source_file","source_row")
  read_native <- function(filename) {
    columns <- names(read.csv(file.path(source_dir,filename),nrows=0L,check.names=FALSE))
    ids <- intersect(columns,defaults)
    read.csv(file.path(source_dir,filename),colClasses=setNames(rep("character",length(ids)),ids),check.names=FALSE)
  }
  primary <- read_native(plan$primary_file); auxiliary <- read_native(plan$auxiliary_file)
  columns <- as.character(unlist(plan$primary_identity_columns,use.names=FALSE))
  if (!identical(names(primary)[names(primary) %in% defaults],columns)) stop("Main original identity declaration differs from raw.")
  index <- mhas_core_auxiliary_index(primary,auxiliary,plan)
  for (frame in frames) {
    if ("source_module" %in% names(frame) || !all(columns %in% names(frame)) || nrow(frame)!=nrow(primary))
      stop("All main rows and identities must be preserved; auxiliary-only rows are not outputs.")
    for (name in columns) {
      if (!is.character(frame[[name]])) stop("Original main identities must remain character.")
      identity_text <- function(x) { x[is.na(x)] <- ""; x }
      if (!identical(identity_text(frame[[name]]),identity_text(primary[[name]]))) stop("Changed main row order, identity or leading zero.")
    }
  }
  invisible(list(rows=nrow(primary),matched=sum(!is.na(index)),unmatched=sum(is.na(index)),auxiliary_rows_output=0L))
}
