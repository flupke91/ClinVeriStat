#!/usr/bin/env Rscript

if (nzchar(Sys.getenv("R_LIBS_USER"))) {
  .libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))
}

suppressPackageStartupMessages({
  library(jsonlite)
  library(car)
})

args <- commandArgs(trailingOnly = TRUE)
params_path <- args[1]
data_path <- args[2]
output_path <- args[3]

params <- fromJSON(params_path, simplifyVector = TRUE)
df <- read.csv(data_path, colClasses = "character", na.strings = "",
               stringsAsFactors = FALSE, check.names = FALSE,
               fileEncoding = "UTF-8")
protocol_id <- params$protocol_id
method <- params$method
outcome <- params$outcome
group_col <- params$group
factor2_col <- params$factor2
paired_by_col <- params$paired_by
predictors <- unlist(params$predictors, use.names = FALSE)
alpha <- params$alpha
if (is.null(alpha) || is.na(alpha)) alpha <- 0.05
ci_level <- params$ci_level
if (is.null(ci_level) || is.na(ci_level)) ci_level <- 1 - alpha
ci_level <- as.numeric(ci_level)
alternative <- params$alternative
if (is.null(alternative) || !nzchar(as.character(alternative))) alternative <- "two-sided"
alternative <- gsub("_", "-", tolower(as.character(alternative)))
r_alternative <- if (alternative == "two-sided") "two.sided" else alternative
reference_label <- params$reference_label
reference_levels <- if (is.list(params$reference_levels)) params$reference_levels else list()
scale_overrides <- if (is.list(params$scale_overrides)) params$scale_overrides else list()
predictor_types <- if (is.list(params$predictor_types)) params$predictor_types else list()

resolve_reference <- function(col_name) {
  if (is.null(col_name) || !nzchar(as.character(col_name))) return(NULL)
  key <- enc2utf8(as.character(col_name))
  if (!is.null(reference_levels[[key]]) && nzchar(as.character(reference_levels[[key]]))) {
    return(enc2utf8(as.character(reference_levels[[key]])))
  }
  if (!is.null(group_col) && key == enc2utf8(as.character(group_col)) &&
      !is.null(reference_label) && nzchar(as.character(reference_label))) {
    return(enc2utf8(as.character(reference_label)))
  }
  NULL
}

order_two_groups <- function(labels, ref_lbl, warnings = NULL, col_name = "") {
  if (length(labels) == 2 && !is.null(ref_lbl) && nzchar(as.character(ref_lbl))) {
    if (ref_lbl %in% labels) {
      target <- labels[labels != ref_lbl][1]
      return(c(target, ref_lbl))
    }
  }
  labels
}

p_value_list <- function(alt, p_val) {
  out <- list()
  key <- if (alt == "two-sided") "two_sided" else "one_sided"
  out[[key]] <- as.numeric(p_val)
  out
}

encode_predictors_r <- function(work, pred_cols) {
  design <- data.frame(row.names = seq_len(nrow(work)))
  orig_names <- character(0)
  pred_refs <- list()
  col_idx <- 1L
  for (pred in pred_cols) {
    s <- work[[pred]]
    pk <- enc2utf8(as.character(pred))
    ov <- if (!is.null(scale_overrides[[pk]])) tolower(as.character(scale_overrides[[pk]])) else ""
    force_cat <- ov %in% c("nominal", "ordinal")
    force_cont <- ov == "continuous"

    is_bool_str <- function(vec) {
      non_na <- tolower(trimws(as.character(vec[!is.na(vec)])))
      length(non_na) > 0L && all(non_na %in% c("true", "false"))
    }
    to_bool_num <- function(vec) {
      ch <- tolower(trimws(as.character(vec)))
      out <- rep(NA_real_, length(ch))
      out[!is.na(ch) & ch %in% c("true", "t", "1")] <- 1.0
      out[!is.na(ch) & ch %in% c("false", "f", "0")] <- 0.0
      out
    }
    pt <- if (!is.null(predictor_types[[pk]])) tolower(as.character(predictor_types[[pk]])) else ""
    is_cat <- FALSE
    is_bool_col <- FALSE
    if (force_cat) {
      is_cat <- TRUE
    } else if (force_cont) {
      is_cat <- FALSE
      is_bool_col <- is.logical(s) || pt == "bool" || is_bool_str(s)
    } else if (pt == "categorical") {
      is_cat <- TRUE
    } else if (pt == "bool") {
      is_cat <- FALSE
      is_bool_col <- TRUE
    } else if (pt == "numeric") {
      is_cat <- FALSE
    } else if (is.logical(s)) {
      is_cat <- FALSE
      is_bool_col <- TRUE
    } else if (is.numeric(s)) {
      is_cat <- FALSE
    } else if (is_bool_str(s)) {
      is_cat <- FALSE
      is_bool_col <- TRUE
    } else {
      non_na_ch <- trimws(as.character(s[!is.na(s)]))
      if (any(grepl("^0[0-9]+$", non_na_ch))) {
        is_cat <- TRUE
      } else {
        num_s <- suppressWarnings(as.numeric(as.character(s)))
        is_cat <- any(is.na(num_s[!is.na(s)]))
      }
    }

    if (!is_cat) {
      safe_name <- paste0("v", col_idx)
      col_idx <- col_idx + 1L
      design[[safe_name]] <- if (is_bool_col) to_bool_num(s) else suppressWarnings(as.numeric(as.character(s)))
      orig_names <- c(orig_names, pred)
    } else {
      levels <- radix_sort(s[!is.na(s)])
      if (length(levels) < 2) next
      ref_req <- if (!is.null(reference_levels[[pk]])) enc2utf8(as.character(reference_levels[[pk]])) else NULL
      ref_lvl <- if (!is.null(ref_req) && ref_req %in% levels) ref_req else levels[1]
      pred_refs[[pk]] <- ref_lvl
      for (lvl in levels) {
        if (lvl == ref_lvl) next
        safe_name <- paste0("v", col_idx)
        col_idx <- col_idx + 1L
        design[[safe_name]] <- as.numeric(enc2utf8(as.character(s)) == lvl)
        orig_names <- c(orig_names, paste0(pred, "_", lvl))
      }
    }
  }
  list(design = design, orig_names = orig_names, pred_refs = pred_refs)
}

complete_case <- function(data, cols) {
  data[stats::complete.cases(data[, cols, drop = FALSE]), , drop = FALSE]
}

as_num <- function(x) {
  suppressWarnings(as.numeric(as.character(x)))
}

ORDINAL_VOCABS_R <- list(
  c("无", "极轻", "极轻度", "轻", "轻度", "中", "中度", "重", "重度", "极重", "极重度", "危重"),
  c("极低", "低", "低剂量", "低风险", "中", "中剂量", "中风险", "高", "高剂量", "高风险", "极高"),
  c("恶化", "无效", "差", "较差", "一般", "中", "中等", "有效", "良", "良好", "显效", "优", "优秀", "治愈", "痊愈"),
  c("文盲", "小学", "小学及以下", "初中", "初中及以下", "中专", "高中", "高中及中专", "高中/中专", "大专", "大专及以上", "本科", "本科及以上", "硕士", "研究生", "研究生及以上", "博士")
)

ROMAN_RANK_R <- c(
  "Ⅰ" = 1L, "Ⅱ" = 2L, "Ⅲ" = 3L, "Ⅳ" = 4L, "Ⅴ" = 5L, "Ⅵ" = 6L,
  "I" = 1L, "II" = 2L, "III" = 3L, "IV" = 4L, "V" = 5L, "VI" = 6L
)

map_ordinal_column_r <- function(vec, col_name) {
  non_na <- vec[!is.na(vec)]
  if (length(non_na) == 0L) return(rep(NA_real_, length(vec)))
  num_try <- suppressWarnings(as.numeric(as.character(non_na)))
  if (all(!is.na(num_try))) {
    return(suppressWarnings(as.numeric(as.character(vec))))
  }
  trimmed <- trimws(enc2utf8(as.character(vec)))
  uniq <- unique(trimmed[!is.na(vec)])
  ordered_levels <- NULL
  for (vocab in ORDINAL_VOCABS_R) {
    if (all(uniq %in% vocab)) {
      ranks <- match(uniq, vocab)
      ordered_levels <- uniq[order(ranks)]
      break
    }
  }
  if (is.null(ordered_levels)) {
    grade_pat <- "^(?:第)?([0-9]+|[ⅠⅡⅢⅣⅤⅥ]|I{1,3}|IV|V|VI)(?:级|期|度|类|阶)?$"
    matches <- regexec(grade_pat, uniq, ignore.case = TRUE)
    parts <- regmatches(uniq, matches)
    if (all(vapply(parts, function(p) length(p) >= 2L, logical(1)))) {
      vals <- vapply(parts, function(p) {
        tok <- toupper(p[2])
        if (grepl("^[0-9]+$", tok)) as.integer(tok) else unname(ROMAN_RANK_R[[tok]])
      }, integer(1))
      if (!any(is.na(vals))) {
        ordered_levels <- uniq[order(vals, uniq)]
      }
    }
  }
  if (is.null(ordered_levels)) {
    stop(paste0(
      "有序分类变量「", col_name, "」包含未识别的文本等级：",
      paste(radix_sort(uniq), collapse = "、"), "，无法自动赋秩。"
    ))
  }
  out <- rep(NA_real_, length(vec))
  valid <- !is.na(vec)
  out[valid] <- as.numeric(match(trimmed[valid], ordered_levels) - 1L)
  out
}

prepare_numeric_work <- function(data, num_cols, req_cols) {
  work <- data
  for (col in num_cols) {
    if (!is.null(col) && col %in% names(work)) {
      ck <- enc2utf8(as.character(col))
      ov <- if (!is.null(scale_overrides[[ck]])) tolower(as.character(scale_overrides[[ck]])) else ""
      if (ov == "ordinal") {
        work[[col]] <- map_ordinal_column_r(work[[col]], col)
      } else {
        work[[col]] <- as_num(work[[col]])
      }
    }
  }
  complete_case(work, req_cols)
}

sorted_labels <- function(x) {
  vals <- unique(enc2utf8(as.character(x)))
  vals[order(vals, method = "radix")]
}

radix_sort <- function(x) {
  sorted_labels(x)
}

anderson_darling_normality <- function(values) {
  arr <- sort(as.numeric(values))
  n <- length(arr)
  m <- mean(arr)
  s <- sd(arr)
  if (is.na(s) || s == 0) {
    return(list(statistic = Inf, p_value = 0.0))
  }
  z <- (arr - m) / s
  p <- pmin(pmax(pnorm(z), 1e-15), 1 - 1e-15)
  idx <- seq_len(n)
  a2 <- -n - sum((2 * idx - 1) * (log(p) + log(1 - rev(p)))) / n
  aa <- a2 * (1 + 0.75 / n + 2.25 / (n * n))
  if (aa >= 0.6) {
    p_val <- exp(1.2937 - 5.709 * aa + 0.0186 * aa * aa)
  } else if (aa >= 0.34) {
    p_val <- exp(0.9177 - 4.279 * aa - 1.38 * aa * aa)
  } else if (aa >= 0.20) {
    p_val <- 1 - exp(-8.318 + 42.796 * aa - 59.938 * aa * aa)
  } else {
    p_val <- 1 - exp(-13.436 + 101.14 * aa - 223.73 * aa * aa)
  }
  p_val <- min(max(p_val, 0.0), 1.0)
  list(statistic = as.numeric(a2), p_value = as.numeric(p_val))
}

shapiro_checks <- function(groups, alpha) {
  checks <- list()
  for (label in names(groups)) {
    values <- groups[[label]]
    values <- values[!is.na(values)]
    if (length(values) < 3) {
      checks[[length(checks) + 1L]] <- list(
        name = paste0("shapiro_wilk:", label),
        passed = NA,
        statistic = NA,
        p_value = NA,
        detail = "n<3, test not computed"
      )
    } else if (sd(values) == 0) {
      checks[[length(checks) + 1L]] <- list(
        name = paste0("shapiro_wilk:", label),
        passed = FALSE,
        statistic = NA,
        p_value = NA,
        detail = "all values identical (zero variance)"
      )
    } else if (length(values) > 5000) {
      ad <- anderson_darling_normality(values)
      checks[[length(checks) + 1L]] <- list(
        name = paste0("anderson_darling:", label),
        passed = ad$p_value >= alpha,
        statistic = ad$statistic,
        p_value = ad$p_value,
        detail = "n>5000, switched to Anderson-Darling normality test"
      )
    } else {
      test <- shapiro.test(values)
      checks[[length(checks) + 1L]] <- list(
        name = paste0("shapiro_wilk:", label),
        passed = test$p.value >= alpha,
        statistic = as.numeric(test$statistic),
        p_value = as.numeric(test$p.value),
        detail = ""
      )
    }
  }
  checks
}

levene_check <- function(groups, alpha) {
  if (length(groups) < 2) {
    return(list())
  }
  sizes <- lengths(groups)
  if (any(sizes < 3)) {
    return(list(list(
      name = "levene_equal_variance",
      passed = NA,
      statistic = NA,
      p_value = NA,
      detail = "requires at least 3 observations per group, test not computed"
    )))
  }
  values <- unlist(groups, use.names = FALSE)
  labels <- rep(names(groups), times = sizes)
  test <- car::leveneTest(values, factor(labels), center = median)
  p_value <- test$`Pr(>F)`[1]
  list(list(
    name = "levene_equal_variance",
    passed = p_value >= alpha,
    statistic = as.numeric(test$`F value`[1]),
    p_value = as.numeric(p_value),
    detail = ""
  ))
}

assumption_warnings <- function(checks, warnings) {
  for (check in checks) {
    if (isTRUE(check$passed == FALSE)) {
      p_text <- ifelse(is.na(check$p_value), "n/a",
                       sprintf("p=%.6g", check$p_value))
      warnings[[length(warnings) + 1L]] <- paste0(
        "Assumption check '", check$name, "' may be violated (", p_text, ")"
      )
    }
  }
  warnings
}

engine_info <- function() {
  list(
    name = "R",
    version = as.character(getRversion()),
    libraries = list(
      jsonlite = as.character(packageVersion("jsonlite")),
      car = as.character(packageVersion("car"))
    )
  )
}

run_descriptive <- function() {
  values <- as_num(df[[outcome]])
  values <- values[!is.na(values)]
  n <- length(values)
  if (n == 0) stop("Descriptive analysis needs at least 1 value")
  q <- as.numeric(quantile(values, probs = c(0.25, 0.75), names = FALSE))
  statistics <- list(
    n = n,
    mean = mean(values),
    median = median(values),
    std = sd(values),
    q1 = q[1],
    q3 = q[2],
    min = min(values),
    max = max(values)
  )
  warnings <- list()
  if (n >= 2) {
    sem <- sd(values) / sqrt(n)
    ci_alpha <- 1 - ci_level
    t_crit <- qt(1 - ci_alpha / 2, df = n - 1)
    ci_lo <- mean(values) - t_crit * sem
    ci_hi <- mean(values) + t_crit * sem
    statistics$sem <- sem
    statistics$ci95_lower <- ci_lo
    statistics$ci95_upper <- ci_hi
    statistics$ci_lower <- ci_lo
    statistics$ci_upper <- ci_hi
  } else {
    warnings[[length(warnings) + 1L]] <-
      "Descriptive analysis with n=1 cannot compute SEM/CI"
  }
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = statistics,
    p_values = list(),
    effect_size = list(),
    assumptions = list(),
    warnings = warnings,
    parameters = list(alpha = alpha, ci_level = ci_level, missing_policy = "complete_case"),
    metadata = list(variable = outcome)
  )
}

run_independent_t_test <- function() {
  required <- c(outcome, group_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  labels <- order_two_groups(sorted_labels(work[[group_col]]), resolve_reference(group_col))
  if (length(labels) != 2) {
    stop(paste0("Independent t-test requires exactly 2 groups; found ",
                length(labels), ": ", paste(labels, collapse = ",")))
  }
  groups <- list()
  for (label in labels) {
    values <- as_num(work[[outcome]][enc2utf8(as.character(work[[group_col]])) == label])
    if (length(values) < 2) stop(paste0("Group '", label, "' needs at least 2 observations"))
    groups[[label]] <- values
  }
  a <- groups[[1]]
  b <- groups[[2]]
  equal_var <- identical(params$variance, "equal_variance")
  test <- t.test(a, b, alternative = r_alternative, var.equal = equal_var)
  n1 <- length(a)
  n2 <- length(b)
  m1 <- mean(a)
  m2 <- mean(b)
  s1 <- sd(a)
  s2 <- sd(b)
  if (equal_var) {
    dfree <- n1 + n2 - 2
    pooled_sd <- sqrt(((n1 - 1) * s1^2 + (n2 - 1) * s2^2) / dfree)
    se_diff <- pooled_sd * sqrt(1 / n1 + 1 / n2)
    cohens_d <- (m1 - m2) / pooled_sd
  } else {
    variance_numer <- s1^2 / n1 + s2^2 / n2
    dfree <- variance_numer^2 /
      ((s1^2 / n1)^2 / (n1 - 1) + (s2^2 / n2)^2 / (n2 - 1))
    se_diff <- sqrt(variance_numer)
    cohens_d <- (m1 - m2) / sqrt((s1^2 + s2^2) / 2)
  }
  mean_diff <- m1 - m2
  t_crit <- qt(0.5 + ci_level / 2, df = dfree)
  mean_diff_ci_lower <- mean_diff - t_crit * se_diff
  mean_diff_ci_upper <- mean_diff + t_crit * se_diff
  checks <- shapiro_checks(groups, alpha)
  if (equal_var) {
    checks <- c(checks, levene_check(groups, alpha))
  }
  warnings <- assumption_warnings(checks, warnings)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = list(
      t = as.numeric(test$statistic),
      df = as.numeric(dfree),
      mean_difference = mean_diff,
      mean_diff_ci_lower = mean_diff_ci_lower,
      mean_diff_ci_upper = mean_diff_ci_upper,
      mean_group1 = m1,
      mean_group2 = m2,
      sd_group1 = s1,
      sd_group2 = s2,
      n_group1 = n1,
      n_group2 = n2
    ),
    p_values = p_value_list(alternative, as.numeric(test$p.value)),
    effect_size = list(cohens_d = cohens_d),
    assumptions = checks,
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      alternative = alternative,
      missing_policy = "complete_case"
    ),
    metadata = list(
      groups = labels,
      target_group = labels[1],
      reference_group = labels[2],
      outcome = outcome,
      group_column = group_col
    )
  )
}

run_paired_t_test <- function() {
  required <- c(outcome, group_col, paired_by_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  pair_keys <- paste0(enc2utf8(as.character(work[[paired_by_col]])), "\x1f",
                      enc2utf8(as.character(work[[group_col]])))
  if (any(duplicated(pair_keys))) {
    stop(paste0("配对变量「", paired_by_col, "」在同一分组「", group_col, "」下存在重复记录，无法执行配对检验，请先清洗重复行。"))
  }
  labels <- order_two_groups(sorted_labels(work[[group_col]]), resolve_reference(group_col))
  if (length(labels) != 2) stop("Paired t-test requires exactly 2 groups")
  ids <- unique(work[[paired_by_col]])
  a <- numeric(0)
  b <- numeric(0)
  for (id in ids) {
    rows <- work[work[[paired_by_col]] == id, , drop = FALSE]
    a_val <- as_num(rows[[outcome]][enc2utf8(as.character(rows[[group_col]])) == labels[1]])
    b_val <- as_num(rows[[outcome]][enc2utf8(as.character(rows[[group_col]])) == labels[2]])
    if (length(a_val) == 1 && length(b_val) == 1 &&
        !is.na(a_val) && !is.na(b_val)) {
      a <- c(a, a_val)
      b <- c(b, b_val)
    }
  }
  if (length(a) < 2) stop("Paired analysis requires at least 2 complete pairs")
  test <- t.test(a, b, paired = TRUE, alternative = r_alternative)
  differences <- a - b
  mean_diff <- mean(differences)
  sd_diff <- sd(differences)
  se_diff <- sd_diff / sqrt(length(differences))
  t_crit <- qt(0.5 + ci_level / 2, df = length(differences) - 1)
  mean_diff_ci_lower <- mean_diff - t_crit * se_diff
  mean_diff_ci_upper <- mean_diff + t_crit * se_diff
  cohens_d <- mean_diff / sd_diff
  checks <- shapiro_checks(list(paired_differences = differences), alpha)
  warnings <- assumption_warnings(checks, warnings)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = list(
      t = as.numeric(test$statistic),
      df = as.numeric(test$parameter),
      mean_difference = mean_diff,
      mean_diff_ci_lower = mean_diff_ci_lower,
      mean_diff_ci_upper = mean_diff_ci_upper,
      sd_difference = sd_diff,
      n_pairs = length(a)
    ),
    p_values = p_value_list(alternative, as.numeric(test$p.value)),
    effect_size = list(cohens_d = cohens_d),
    assumptions = checks,
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      alternative = alternative,
      missing_policy = "complete_case"
    ),
    metadata = list(
      groups = labels,
      target_group = labels[1],
      reference_group = labels[2],
      outcome = outcome,
      group_column = group_col
    )
  )
}

run_one_way_anova <- function() {
  required <- c(outcome, group_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  labels <- sorted_labels(work[[group_col]])
  groups <- list()
  for (label in labels) {
    values <- as_num(work[[outcome]][enc2utf8(as.character(work[[group_col]])) == label])
    if (length(values) < 2) stop(paste0("Group '", label, "' needs at least 2 observations"))
    groups[[label]] <- values
  }
  # Encode group labels as safe G1..Gk codes so TukeyHSD never splits real hyphens or uses locale sort
  safe_codes <- paste0("G", seq_along(labels))
  aov_data <- data.frame(
    value = unlist(groups, use.names = FALSE),
    group = factor(rep(safe_codes, times = lengths(groups)), levels = safe_codes)
  )
  model <- aov(value ~ group, data = aov_data)
  summary_table <- summary(model)[[1]]
  f_stat <- summary_table$`F value`[1]
  p_value <- summary_table$`Pr(>F)`[1]
  ss_between <- summary_table$`Sum Sq`[1]
  ss_within <- summary_table$`Sum Sq`[2]
  ss_total <- ss_between + ss_within
  df1 <- summary_table$Df[1]
  df2 <- summary_table$Df[2]
  eta_squared <- ss_between / ss_total

  tukey <- TukeyHSD(model, conf.level = ci_level)
  tukey_table <- tukey[[1]]
  pairwise <- list()
  for (row_name in rownames(tukey_table)) {
    pair_idx <- strsplit(sub("^G([0-9]+)-G([0-9]+)$", "\\1:\\2", row_name), ":", fixed = TRUE)[[1]]
    idx_j <- as.integer(pair_idx[1])
    idx_i <- as.integer(pair_idx[2])
    if (idx_i < idx_j) {
      g1 <- labels[idx_i]
      g2 <- labels[idx_j]
      diff <- as.numeric(tukey_table[row_name, "diff"])
      lo <- as.numeric(tukey_table[row_name, "lwr"])
      hi <- as.numeric(tukey_table[row_name, "upr"])
    } else {
      g1 <- labels[idx_j]
      g2 <- labels[idx_i]
      diff <- -as.numeric(tukey_table[row_name, "diff"])
      lo <- -as.numeric(tukey_table[row_name, "upr"])
      hi <- -as.numeric(tukey_table[row_name, "lwr"])
    }
    key <- paste0(g1, "-", g2)
    pairwise[[key]] <- list(
      mean_difference = diff,
      p_value = as.numeric(tukey_table[row_name, "p adj"]),
      ci_lower = lo,
      ci_upper = hi
    )
  }

  checks <- shapiro_checks(groups, alpha)
  checks <- c(checks, levene_check(groups, alpha))
  warnings <- assumption_warnings(checks, warnings)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = list(
      F = as.numeric(f_stat),
      df1 = df1,
      df2 = df2,
      n_total = length(unlist(groups)),
      ss_between = ss_between,
      ss_within = ss_within,
      ss_total = ss_total,
      ms_between = ss_between / df1,
      ms_within = ss_within / df2
    ),
    p_values = list(
      overall = as.numeric(p_value),
      pairwise = pairwise
    ),
    effect_size = list(eta_squared = eta_squared),
    assumptions = checks,
    warnings = warnings,
    parameters = list(alpha = alpha, ci_level = ci_level, missing_policy = "complete_case"),
    metadata = list(groups = labels)
  )
}

run_two_way_anova <- function() {
  if (is.null(factor2_col) || is.na(factor2_col)) {
    stop("Two-way ANOVA requires factor2")
  }
  required <- c(outcome, group_col, factor2_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  work[[outcome]] <- as_num(work[[outcome]])
  work[["_factor1"]] <- factor(as.character(work[[group_col]]))
  work[["_factor2"]] <- factor(as.character(work[[factor2_col]]))
  counts <- table(work[["_factor1"]], work[["_factor2"]])
  if (length(unique(as.numeric(counts))) > 1) {
    warnings[[length(warnings) + 1L]] <-
      "Unbalanced design detected; Type III sums of squares are reported"
  }
  if (nrow(work) < 4) stop("Two-way ANOVA needs at least 4 complete observations")

  options(contrasts = c(unordered = "contr.sum", ordered = "contr.poly"))
  anova_data <- data.frame(
    y = work[[outcome]],
    f1 = work[["_factor1"]],
    f2 = work[["_factor2"]]
  )
  model <- lm(y ~ f1 * f2, data = anova_data)
  anova_table <- Anova(model, type = 3)
  residual_ss <- anova_table["Residuals", "Sum Sq"]
  term_map <- c(
    "f1" = "factor1",
    "f2" = "factor2",
    "f1:f2" = "interaction"
  )
  statistics <- list(
    n = nrow(work),
    residual_df = anova_table["Residuals", "Df"],
    residual_ss = residual_ss
  )
  p_values <- list()
  effect_size <- list()
  for (term in names(term_map)) {
    label <- term_map[[term]]
    ss <- anova_table[term, "Sum Sq"]
    statistics[[paste0("F_", label)]] <- anova_table[term, "F value"]
    statistics[[paste0("df_", label)]] <- anova_table[term, "Df"]
    statistics[[paste0("ss_", label)]] <- ss
    p_values[[label]] <- anova_table[term, "Pr(>F)"]
    effect_size[[paste0("partial_eta_squared_", label)]] <-
      ss / (ss + residual_ss)
  }

  residuals <- residuals(model)
  checks <- shapiro_checks(list(residuals = residuals), alpha)
  interaction <- paste(work[["_factor1"]], work[["_factor2"]], sep = "_")
  lev_groups <- list()
  for (label in sorted_labels(interaction)) {
    lev_groups[[label]] <-
      as_num(work[[outcome]][interaction == label])
  }
  checks <- c(checks, levene_check(lev_groups, alpha))
  warnings <- assumption_warnings(checks, warnings)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = statistics,
    p_values = p_values,
    effect_size = effect_size,
    assumptions = checks,
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      missing_policy = "complete_case",
      type_iii_ss = TRUE
    ),
    metadata = list(factor1 = group_col, factor2 = factor2_col)
  )
}

run_mann_whitney_u <- function() {
  required <- c(outcome, group_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  labels <- order_two_groups(sorted_labels(work[[group_col]]), resolve_reference(group_col))
  if (length(labels) != 2) stop("Mann-Whitney U requires exactly 2 groups")
  groups <- list()
  for (label in labels) {
    groups[[label]] <-
      as_num(work[[outcome]][enc2utf8(as.character(work[[group_col]])) == label])
  }
  a <- groups[[1]]
  b <- groups[[2]]
  n1 <- length(a)
  n2 <- length(b)
  combined <- c(a, b)
  n_total <- n1 + n2
  if (length(unique(combined)) == 1L) {
    u_stat <- n1 * n2 / 2
    p_value <- 1.0
    warnings[[length(warnings) + 1L]] <- "两组观测值完全相同（无变异），不存在组间差异，P 值按 1.000 处理。"
  } else {
    ranks <- rank(combined)
    r1 <- sum(ranks[seq_along(a)])
    u_stat <- r1 - n1 * (n1 + 1) / 2
    has_ties <- length(unique(combined)) < n_total
    if (!has_ties && (n1 <= 8L || n2 <= 8L)) {
      wt <- wilcox.test(a, b, alternative = r_alternative, exact = TRUE)
      p_value <- as.numeric(wt$p.value)
    } else {
      tie_counts <- table(combined)
      tie_term <- sum(tie_counts^3 - tie_counts)
      s <- sqrt(n1 * n2 / 12 * ((n_total + 1) - tie_term / (n_total * (n_total - 1))))
      mu <- n1 * n2 / 2
      if (is.na(s) || s == 0) {
        p_value <- 1.0
      } else if (alternative == "greater") {
        z <- (u_stat - mu - 0.5) / s
        p_value <- pnorm(z, lower.tail = FALSE)
      } else if (alternative == "less") {
        z <- (u_stat - mu + 0.5) / s
        p_value <- pnorm(z, lower.tail = TRUE)
      } else {
        numerator <- u_stat - mu
        if (numerator == 0) {
          z <- 0
        } else {
          z <- sign(numerator) * max(abs(numerator) - 0.5, 0) / s
        }
        p_value <- min(1.0, 2 * pnorm(-abs(z)))
      }
    }
  }
  rank_biserial <- 1 - (2 * u_stat) / (n1 * n2)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = list(
      U = u_stat,
      n_group1 = n1,
      n_group2 = n2
    ),
    p_values = p_value_list(alternative, p_value),
    effect_size = list(rank_biserial = rank_biserial),
    assumptions = list(),
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      alternative = alternative,
      missing_policy = "complete_case"
    ),
    metadata = list(
      groups = labels,
      target_group = labels[1],
      reference_group = labels[2],
      outcome = outcome,
      group_column = group_col
    )
  )
}

dunn_pairwise <- function(groups) {
  values <- unlist(groups, use.names = FALSE)
  labels <- rep(names(groups), times = lengths(groups))
  ranks <- rank(values)
  mean_ranks <- tapply(ranks, labels, mean)
  n <- lengths(groups)
  n_total <- length(values)
  tie_counts <- table(values)
  tie_correction <- sum(tie_counts^3 - tie_counts) / 12

  pairs <- list()
  raw_p <- numeric(0)
  pair_names <- character(0)
  for (i in seq_along(names(groups))) {
    for (j in seq_along(names(groups))) {
      if (j <= i) next
      g1 <- names(groups)[i]
      g2 <- names(groups)[j]
      z <- (mean_ranks[[g1]] - mean_ranks[[g2]]) /
        sqrt((n_total * (n_total + 1) / 12 - tie_correction / (n_total - 1)) *
               (1 / n[g1] + 1 / n[g2]))
      raw_p <- c(raw_p, 2 * pnorm(-abs(z)))
      pair_names <- c(pair_names, paste(radix_sort(c(g1, g2)), collapse = "-"))
    }
  }
  m <- length(raw_p)
  order_idx <- order(raw_p)
  adjusted <- pmin(1, raw_p[order_idx] * (m:1))
  adjusted <- cummax(adjusted)
  adj_p <- numeric(m)
  adj_p[order_idx] <- adjusted
  for (idx in seq_along(pair_names)) {
    pairs[[pair_names[idx]]] <- adj_p[idx]
  }
  pairs
}

run_kruskal_wallis <- function() {
  required <- c(outcome, group_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  labels <- sorted_labels(work[[group_col]])
  groups <- list()
  for (label in labels) {
    groups[[label]] <-
      as_num(work[[outcome]][enc2utf8(as.character(work[[group_col]])) == label])
  }
  test <- kruskal.test(groups)
  h_stat <- as.numeric(test$statistic)
  p_value <- as.numeric(test$p.value)
  n_total <- length(unlist(groups))
  epsilon_squared <- h_stat / (n_total - 1)
  pairwise <- dunn_pairwise(groups)
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = list(
      H = h_stat,
      df = length(groups) - 1,
      n_total = n_total
    ),
    p_values = list(
      overall = p_value,
      pairwise = pairwise
    ),
    effect_size = list(epsilon_squared = epsilon_squared),
    assumptions = list(),
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      missing_policy = "complete_case",
      posthoc_adjustment = "holm"
    ),
    metadata = list(groups = labels)
  )
}

run_correlation <- function(kind) {
  if (length(predictors) != 1) {
    stop(paste0(kind, " correlation requires exactly one predictor variable"))
  }
  x_name <- predictors[1]
  work <- prepare_numeric_work(df, c(outcome, x_name), c(outcome, x_name))
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  x <- as_num(work[[x_name]])
  y <- as_num(work[[outcome]])
  if (kind == "spearman") {
    test <- cor.test(x, y, method = "spearman", alternative = r_alternative, exact = FALSE)
  } else {
    test <- cor.test(x, y, method = kind, alternative = r_alternative)
  }
  statistic <- as.numeric(test$estimate)
  effect_key <- ifelse(kind == "pearson", "pearson_r", "spearman_rho")
  stat_key <- ifelse(kind == "pearson", "r", "rho")
  n_obs <- length(x)
  statistics <- list(statistic, n_obs)
  names(statistics) <- c(stat_key, "n")
  if (kind == "pearson" && n_obs > 3 && abs(statistic) < 1 - 1e-12) {
    z_val <- atanh(statistic)
    se_z <- 1 / sqrt(n_obs - 3)
    z_crit <- qnorm(0.5 + ci_level / 2)
    statistics$r_ci_lower <- tanh(z_val - z_crit * se_z)
    statistics$r_ci_upper <- tanh(z_val + z_crit * se_z)
  }
  effect_size <- list(statistic)
  names(effect_size) <- effect_key
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = statistics,
    p_values = p_value_list(alternative, as.numeric(test$p.value)),
    effect_size = effect_size,
    assumptions = list(),
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      alternative = alternative,
      missing_policy = "complete_case"
    ),
    metadata = list(x = x_name, y = outcome)
  )
}

compute_vif_r <- function(x_df, orig_names) {
  if (ncol(x_df) < 2) return(list(vif = NULL, max_vif = NULL, singular = FALSE))
  mat <- as.matrix(x_df)
  sds <- apply(mat, 2, stats::sd)
  if (any(is.na(sds)) || any(sds <= 0) || any(!is.finite(mat))) {
    return(list(vif = NULL, max_vif = NULL, singular = TRUE))
  }
  corr <- stats::cor(mat)
  if (any(!is.finite(corr))) {
    return(list(vif = NULL, max_vif = NULL, singular = TRUE))
  }
  # Match Python np.linalg.cond(corr) > 1e12 singularity guard
  ev <- eigen(corr, symmetric = TRUE, only.values = TRUE)$values
  if (length(ev) == 0 || min(ev) <= 0 || (max(ev) / min(ev)) > 1e12) {
    return(list(vif = NULL, max_vif = NULL, singular = TRUE))
  }
  inv_corr <- tryCatch(solve(corr), error = function(e) NULL)
  if (is.null(inv_corr)) return(list(vif = NULL, max_vif = NULL, singular = TRUE))
  vvals <- as.numeric(diag(inv_corr))
  if (any(!is.finite(vvals)) || any(vvals <= 0)) {
    return(list(vif = NULL, max_vif = NULL, singular = TRUE))
  }
  vlist <- as.list(vvals)
  names(vlist) <- orig_names
  list(vif = vlist, max_vif = max(vvals), singular = FALSE)
}

compute_binary_auc_r <- function(y_true, probs) {
  y <- as.integer(y_true)
  p <- as.numeric(probs)
  n1 <- sum(y == 1L)
  n0 <- sum(y == 0L)
  if (n1 == 0L || n0 == 0L || length(y) != length(p)) return(NULL)
  ranks <- rank(p, ties.method = "average")
  u1 <- sum(ranks[y == 1L]) - n1 * (n1 + 1) / 2.0
  as.numeric(u1 / (n1 * n0))
}

run_linear_regression <- function() {
  if (length(predictors) == 0) {
    stop("Linear regression requires at least one predictor")
  }
  required <- c(outcome, predictors)
  work <- prepare_numeric_work(df, c(outcome), required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  enc <- encode_predictors_r(work, predictors)
  design <- enc$design
  orig_names <- enc$orig_names
  pred_refs <- enc$pred_refs
  if (length(orig_names) == 0) {
    stop("No valid predictors available for linear regression")
  }
  design[["_y"]] <- as_num(work[[outcome]])
  design <- design[stats::complete.cases(design), , drop = FALSE]
  name_map <- setNames(orig_names, names(design)[seq_along(orig_names)])

  model <- lm(`_y` ~ ., data = design)
  summary_model <- summary(model)
  coef_table <- summary_model$coefficients
  ci <- confint(model, level = ci_level)
  coefficients <- list()
  for (name in rownames(coef_table)) {
    key <- if (name == "(Intercept)") "const" else name_map[[name]]
    coefficients[[key]] <- list(
      estimate = coef_table[name, "Estimate"],
      std_error = coef_table[name, "Std. Error"],
      t = coef_table[name, "t value"],
      p_value = coef_table[name, "Pr(>|t|)"],
      ci_lower = ci[name, 1],
      ci_upper = ci[name, 2]
    )
  }
  residuals <- residuals(model)
  checks <- shapiro_checks(list(residuals = residuals), alpha)
  warnings <- assumption_warnings(checks, warnings)
  f_stat <- as.numeric(summary_model$fstatistic[1])
  f_p_value <- pf(f_stat, summary_model$fstatistic[2],
                  summary_model$fstatistic[3], lower.tail = FALSE)
  x_only <- design[, seq_along(orig_names), drop = FALSE]
  vif_res <- compute_vif_r(x_only, orig_names)
  stats_out <- list(
    n = nrow(design),
    k = nrow(coef_table),
    residual_df = model$df.residual,
    r_squared = summary_model$r.squared,
    adjusted_r_squared = summary_model$adj.r.squared,
    f_statistic = f_stat,
    residual_std_error = summary_model$sigma,
    coefficients = coefficients
  )
  if (!is.null(vif_res$vif)) {
    stats_out$vif <- vif_res$vif
    stats_out$max_vif <- vif_res$max_vif
  }
  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = stats_out,
    p_values = list(
      overall_f = f_p_value,
      coefficients = lapply(coefficients, function(x) x$p_value)
    ),
    effect_size = list(r_squared = summary_model$r.squared),
    assumptions = checks,
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      missing_policy = "complete_case",
      include_intercept = TRUE
    ),
    metadata = list(
      outcome = outcome,
      predictors = predictors,
      encoded_predictors = orig_names,
      predictor_references = pred_refs
    )
  )
}

run_chi_square_fisher <- function() {
  if (is.null(group_col) || is.na(group_col)) {
    stop("chi_square_fisher requires group column")
  }
  work <- complete_case(df, c(outcome, group_col))
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  r_vals <- enc2utf8(as.character(work[[group_col]]))
  c_vals <- enc2utf8(as.character(work[[outcome]]))
  r_labels <- order_two_groups(radix_sort(r_vals), resolve_reference(group_col))
  c_labels <- radix_sort(c_vals)
  if (!is.null(params$positive_label) && nzchar(as.character(params$positive_label)) &&
      length(c_labels) == 2 && enc2utf8(as.character(params$positive_label)) %in% c_labels) {
    pos_c <- enc2utf8(as.character(params$positive_label))
    c_labels <- c(pos_c, c_labels[c_labels != pos_c][1])
  }
  tab <- table(factor(r_vals, levels = r_labels),
               factor(c_vals, levels = c_labels))
  n_rows <- nrow(tab)
  n_cols <- ncol(tab)
  n_total <- sum(tab)
  if (n_rows < 2 || n_cols < 2 || n_total == 0) {
    stop("Contingency table requires at least 2x2 non-empty cells")
  }
  raw_chi <- suppressWarnings(chisq.test(tab, correct = FALSE))
  expected <- raw_chi$expected
  min_expected <- min(expected)
  pct_below_5 <- mean(expected < 5) * 100
  chi2_pearson <- as.numeric(raw_chi$statistic)
  denom <- n_total * (min(n_rows, n_cols) - 1)
  cramers_v <- sqrt(chi2_pearson / denom)

  sample_or <- NULL
  if (n_rows == 2 && n_cols == 2) {
    a <- as.numeric(tab[1, 1]); b <- as.numeric(tab[1, 2])
    c_v <- as.numeric(tab[2, 1]); d <- as.numeric(tab[2, 2])
    if (b * c_v > 0) sample_or <- (a * d) / (b * c_v)
  }

  stat_val <- NULL
  df_val <- NULL
  if (n_rows == 2 && n_cols == 2) {
    if (n_total < 40 || min_expected < 1) {
      ft <- fisher.test(tab, alternative = "two.sided")
      p_value <- as.numeric(ft$p.value)
      test_code <- "fisher_exact"
    } else if (min_expected < 5) {
      yt <- suppressWarnings(chisq.test(tab, correct = TRUE))
      stat_val <- as.numeric(yt$statistic)
      df_val <- as.integer(yt$parameter)
      p_value <- as.numeric(yt$p.value)
      test_code <- "chi2_yates"
    } else {
      stat_val <- chi2_pearson
      df_val <- as.integer(raw_chi$parameter)
      p_value <- as.numeric(raw_chi$p.value)
      test_code <- "chi2_pearson"
    }
  } else {
    if (min_expected < 1 || pct_below_5 > 20) {
      set.seed(42)
      mc <- suppressWarnings(chisq.test(tab, simulate.p.value = TRUE, B = 10000))
      stat_val <- chi2_pearson
      df_val <- as.integer(raw_chi$parameter)
      p_value <- as.numeric(mc$p.value)
      test_code <- "fisher_mc"
    } else {
      stat_val <- chi2_pearson
      df_val <- as.integer(raw_chi$parameter)
      p_value <- as.numeric(raw_chi$p.value)
      test_code <- "chi2_pearson"
    }
  }

  contingency_rows <- list()
  for (ri in seq_along(r_labels)) {
    r_lbl <- r_labels[ri]
    r_total <- as.integer(sum(tab[r_lbl, ]))
    cells <- list()
    for (ci in seq_along(c_labels)) {
      c_lbl <- c_labels[ci]
      cnt <- as.integer(tab[r_lbl, c_lbl])
      pct <- if (r_total > 0) (cnt / r_total * 100.0) else 0.0
      cells[[c_lbl]] <- list(count = cnt, row_pct = round(pct, 2))
    }
    contingency_rows[[ri]] <- list(row_label = r_lbl, total = r_total, cells = cells)
  }

  stats_out <- list(
    n_total = as.integer(n_total),
    n_rows = as.integer(n_rows),
    n_cols = as.integer(n_cols),
    min_expected = as.numeric(min_expected),
    pct_below_5 = as.numeric(pct_below_5),
    chi2_pearson = as.numeric(chi2_pearson),
    cramers_v = as.numeric(cramers_v),
    row_labels = r_labels,
    col_labels = c_labels,
    contingency_rows = contingency_rows
  )
  if (!is.null(stat_val)) stats_out$statistic <- stat_val
  if (!is.null(df_val)) stats_out$df <- df_val
  if (!is.null(sample_or)) stats_out$sample_odds_ratio <- sample_or

  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = stats_out,
    p_values = list(two_sided = p_value),
    effect_size = list(cramers_v = as.numeric(cramers_v)),
    assumptions = list(),
    warnings = warnings,
    parameters = if (test_code == "fisher_mc") {
      list(alpha = alpha, missing_policy = "complete_case", mc_simulations = 10000)
    } else {
      list(alpha = alpha, missing_policy = "complete_case")
    },
    metadata = list(test_code = test_code, group_column = group_col, outcome = outcome)
  )
}

run_auto_group_comparison <- function() {
  required <- c(outcome, group_col)
  work <- prepare_numeric_work(df, c(outcome), required)
  labels <- order_two_groups(sorted_labels(work[[group_col]]), resolve_reference(group_col))
  if (length(labels) < 2) stop("auto_group_comparison requires at least 2 groups")
  groups <- list()
  for (label in labels) {
    vals <- as_num(work[[outcome]][enc2utf8(as.character(work[[group_col]])) == label])
    if (length(vals) < 2) stop(paste0("Group '", label, "' needs at least 2 observations"))
    groups[[label]] <- vals
  }
  out_key <- enc2utf8(as.character(outcome))
  out_ov <- if (!is.null(scale_overrides[[out_key]])) tolower(as.character(scale_overrides[[out_key]])) else ""
  orig_alt <- alternative
  orig_r_alt <- r_alternative
  if (length(labels) >= 3 && alternative != "two-sided") {
    alternative <<- "two-sided"
    r_alternative <<- "two.sided"
  }

  if (out_ov == "ordinal") {
    s_checks <- list()
    l_checks <- list()
    if (length(labels) == 2) {
      res <- run_mann_whitney_u()
      sel_id <- "mann_whitney_u_v1"
    } else {
      res <- run_kruskal_wallis()
      sel_id <- "kruskal_wallis_dunn_v1"
    }
  } else {
    s_checks <- shapiro_checks(groups, alpha)
    l_checks <- levene_check(groups, alpha)
    all_normal <- all(vapply(s_checks, function(x) isTRUE(x$passed), logical(1)))
    equal_var <- length(l_checks) > 0 && isTRUE(l_checks[[1]]$passed)

    if (length(labels) == 2) {
      if (all_normal && equal_var) {
        params$variance <<- "equal_variance"
        res <- run_independent_t_test()
        sel_id <- "independent_t_test_student_v1"
      } else if (all_normal && !equal_var) {
        params$variance <<- "unequal_variance"
        res <- run_independent_t_test()
        sel_id <- "independent_t_test_welch_v1"
      } else {
        res <- run_mann_whitney_u()
        sel_id <- "mann_whitney_u_v1"
      }
    } else {
      if (all_normal && equal_var) {
        res <- run_one_way_anova()
        sel_id <- "one_way_anova_tukey_v1"
      } else {
        res <- run_kruskal_wallis()
        sel_id <- "kruskal_wallis_dunn_v1"
      }
    }
  }
  eff_alt <- alternative
  alternative <<- orig_alt
  r_alternative <<- orig_r_alt
  group_descriptives <- list()
  for (lbl in labels) {
    arr <- groups[[lbl]]
    qs <- as.numeric(quantile(arr, probs = c(0.25, 0.75), names = FALSE, type = 7))
    group_descriptives[[lbl]] <- list(
      n = as.integer(length(arr)),
      mean = as.numeric(mean(arr)),
      sd = as.numeric(sd(arr)),
      median = as.numeric(median(arr)),
      q1 = qs[1],
      q3 = qs[2]
    )
  }

  res$protocol_id <- protocol_id
  res$method <- method
  res$statistics$group_descriptives <- group_descriptives
  res$assumptions <- c(s_checks, l_checks)
  res$parameters$selected_protocol_id <- sel_id
  res$parameters$ci_level <- ci_level
  res$parameters$alternative <- eff_alt
  res$metadata$selected_protocol_id <- sel_id
  if (length(labels) == 2) {
    res$metadata$target_group <- labels[1]
    res$metadata$reference_group <- labels[2]
  }
  res
}

run_auto_correlation <- function() {
  if (length(predictors) != 1) stop("auto_correlation requires exactly 1 predictor")
  x_name <- predictors[1]
  work <- prepare_numeric_work(df, c(outcome, x_name), c(outcome, x_name))
  x <- as_num(work[[x_name]])
  y <- as_num(work[[outcome]])
  xk <- enc2utf8(as.character(x_name))
  yk <- enc2utf8(as.character(outcome))
  x_ov <- if (!is.null(scale_overrides[[xk]])) tolower(as.character(scale_overrides[[xk]])) else ""
  y_ov <- if (!is.null(scale_overrides[[yk]])) tolower(as.character(scale_overrides[[yk]])) else ""
  if (x_ov == "ordinal" || y_ov == "ordinal") {
    assumptions_corr <- list()
    kind <- "spearman"
    sel_id <- "spearman_correlation_v1"
  } else {
    sx <- shapiro_checks(list(x = x), alpha)
    sy <- shapiro_checks(list(y = y), alpha)
    assumptions_corr <- c(sx, sy)
    both_normal <- isTRUE(sx[[1]]$passed) && isTRUE(sy[[1]]$passed)
    kind <- if (both_normal) "pearson" else "spearman"
    sel_id <- if (both_normal) "pearson_correlation_v1" else "spearman_correlation_v1"
  }
  res <- run_correlation(kind)
  res$protocol_id <- protocol_id
  res$method <- method
  res$assumptions <- assumptions_corr
  res$parameters$selected_protocol_id <- sel_id
  res$parameters$ci_level <- ci_level
  res$parameters$alternative <- alternative
  res$metadata$selected_protocol_id <- sel_id
  res
}

run_logistic_regression <- function() {
  if (length(predictors) == 0) stop("logistic_regression requires at least 1 predictor")
  required <- c(outcome, predictors)
  work <- complete_case(df, required)
  warnings <- list()
  dropped <- nrow(df) - nrow(work)
  if (dropped > 0) {
    warnings[[length(warnings) + 1L]] <- paste0(
      "complete_case removed ", dropped, " row(s)"
    )
  }
  y_raw <- work[[outcome]]
  raw_labels <- radix_sort(y_raw)
  if (length(raw_labels) != 2) stop("Binary logistic regression requires exactly 2 outcome levels")

  pos_lbl <- params$positive_label
  if (!is.null(pos_lbl) && nzchar(as.character(pos_lbl))) {
    pos_lbl <- as.character(pos_lbl)
    ref_lbl <- raw_labels[raw_labels != pos_lbl][1]
    y <- as.numeric(as.character(y_raw) == pos_lbl)
  } else {
    num_y <- suppressWarnings(as.numeric(as.character(y_raw)))
    if (all(!is.na(num_y)) && identical(sort(unique(num_y)), c(0, 1))) {
      y <- num_y
      ref_lbl <- "0"; pos_lbl <- "1"
    } else {
      a_lbl <- raw_labels[1]; b_lbl <- raw_labels[2]
      neg_pat <- "^(未|无|非|不|否|正常|阴性|no|none|negative|false)"
      b_neg <- grepl(neg_pat, trimws(b_lbl), ignore.case = TRUE)
      a_neg <- grepl(neg_pat, trimws(a_lbl), ignore.case = TRUE)
      if (b_neg && !a_neg) {
        ref_lbl <- b_lbl; pos_lbl <- a_lbl
      } else {
        ref_lbl <- a_lbl; pos_lbl <- b_lbl
      }
      y <- as.numeric(enc2utf8(as.character(y_raw)) == pos_lbl)
    }
  }

  enc <- encode_predictors_r(work, predictors)
  design <- enc$design
  orig_names <- enc$orig_names
  pred_refs <- enc$pred_refs
  if (length(orig_names) == 0) {
    stop("No valid predictors available for logistic regression")
  }
  design[["_y"]] <- y
  design <- design[stats::complete.cases(design), , drop = FALSE]
  y <- design[["_y"]]
  name_map <- setNames(orig_names, names(design)[seq_along(orig_names)])

  model <- glm(`_y` ~ ., data = design, family = binomial(),
               control = glm.control(epsilon = 1e-12, maxit = 100))
  null_model <- glm(`_y` ~ 1, data = design, family = binomial(),
                    control = glm.control(epsilon = 1e-12, maxit = 100))
  sm <- summary(model)
  coef_mat <- sm$coefficients
  # Recompute exact Fisher information SE at the converged MLE so R matches
  # statsmodels' exact Hessian evaluation to machine precision (avoids R's
  # one-step-lagged IRLS weight quirk in summary.glm()$cov.unscaled).
  x_mat <- model.matrix(model)
  p_hat <- as.numeric(fitted(model))
  w_exact <- p_hat * (1 - p_hat)
  se_exact <- tryCatch(
    sqrt(diag(solve(crossprod(x_mat, w_exact * x_mat)))),
    error = function(e) as.numeric(coef_mat[, "Std. Error"])
  )
  z_crit <- qnorm(1 - (1 - ci_level) / 2)

  coefficients <- list()
  for (i in seq_len(nrow(coef_mat))) {
    rn <- rownames(coef_mat)[i]
    key <- if (rn == "(Intercept)") "const" else name_map[[rn]]
    beta <- as.numeric(coef_mat[rn, "Estimate"])
    se <- as.numeric(se_exact[i])
    z_val <- beta / se
    p_val <- 2 * pnorm(-abs(z_val))
    lo <- beta - z_crit * se
    hi <- beta + z_crit * se
    coefficients[[key]] <- list(
      estimate = beta,
      std_error = se,
      z = z_val,
      p_value = p_val,
      ci_lower = lo,
      ci_upper = hi,
      or = exp(min(max(beta, -50), 50)),
      or_ci_lower = exp(min(max(lo, -50), 50)),
      or_ci_upper = exp(min(max(hi, -50), 50))
    )
  }

  llf <- as.numeric(logLik(model))
  llnull <- as.numeric(logLik(null_model))
  llr_stat <- 2 * (llf - llnull)
  df_mod <- length(orig_names)
  llr_p <- pchisq(llr_stat, df = df_mod, lower.tail = FALSE)
  mcfadden <- 1 - llf / llnull
  probs <- as.numeric(predict(model, type = "response"))
  acc <- mean(as.numeric(probs >= 0.5) == y)
  n_obs <- nrow(design)
  events <- sum(y)
  auc_val <- compute_binary_auc_r(y, probs)
  epv_val <- as.numeric(min(events, n_obs - events) / max(1L, df_mod))
  x_only <- design[, seq_along(orig_names), drop = FALSE]
  vif_res <- compute_vif_r(x_only, orig_names)

  lr_stats <- list(
    n = as.integer(n_obs),
    events = as.integer(events),
    event_rate = as.numeric(events / n_obs),
    k = as.integer(nrow(coef_mat)),
    log_likelihood = llf,
    llnull = llnull,
    aic = as.numeric(AIC(model)),
    bic = as.numeric(BIC(model)),
    mcfadden_r2 = mcfadden,
    llr_stat = llr_stat,
    accuracy = as.numeric(acc),
    epv = epv_val,
    coefficients = coefficients
  )
  if (!is.null(auc_val)) lr_stats$auc <- auc_val
  if (!is.null(vif_res$vif)) {
    lr_stats$vif <- vif_res$vif
    lr_stats$max_vif <- vif_res$max_vif
  }

  list(
    protocol_id = protocol_id,
    method = method,
    engine = engine_info(),
    statistics = lr_stats,
    p_values = list(
      overall_llr = as.numeric(llr_p),
      coefficients = lapply(coefficients, function(x) x$p_value)
    ),
    effect_size = list(mcfadden_r2 = mcfadden),
    assumptions = list(),
    warnings = warnings,
    parameters = list(
      alpha = alpha,
      ci_level = ci_level,
      missing_policy = "complete_case",
      positive_label = pos_lbl,
      reference_label = ref_lbl
    ),
    metadata = list(
      outcome = outcome,
      predictors = predictors,
      encoded_predictors = orig_names,
      positive_label = pos_lbl,
      reference_label = ref_lbl,
      predictor_references = pred_refs
    )
  )
}

result <- tryCatch(
  {
    if (method == "descriptive") {
      run_descriptive()
    } else if (method == "independent_t_test") {
      run_independent_t_test()
    } else if (method == "paired_t_test") {
      run_paired_t_test()
    } else if (method == "one_way_anova") {
      run_one_way_anova()
    } else if (method == "two_way_anova") {
      run_two_way_anova()
    } else if (method == "mann_whitney_u") {
      run_mann_whitney_u()
    } else if (method == "kruskal_wallis") {
      run_kruskal_wallis()
    } else if (method == "pearson_correlation") {
      run_correlation("pearson")
    } else if (method == "spearman_correlation") {
      run_correlation("spearman")
    } else if (method == "linear_regression") {
      run_linear_regression()
    } else if (method == "chi_square_fisher") {
      run_chi_square_fisher()
    } else if (method == "auto_group_comparison") {
      run_auto_group_comparison()
    } else if (method == "auto_correlation") {
      run_auto_correlation()
    } else if (method == "logistic_regression") {
      run_logistic_regression()
    } else {
      stop(paste0("No R handler for method: ", method))
    }
  },
  error = function(e) {
    writeLines(toJSON(list(error = conditionMessage(e)), auto_unbox = TRUE),
               output_path)
    quit(status = 1)
  }
)

writeLines(toJSON(result, auto_unbox = TRUE, digits = NA, na = "null",
                  null = "null"), output_path)
