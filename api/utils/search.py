def build_keyword_condition(keywords):
    """
    构建关键词搜索条件
    - 分号(;)分隔不同的关键词槽位，表示 AND 关系
    - 逗号(,)在同一个槽位内表示可选项，表示 OR 关系
    例如: "A;B,C" 表示 A AND (B OR C)，即包含A和B 或者 包含A和C
    """
    if not keywords:
        return "", {}

    # 支持传入列表（多个关键词组，组间为 OR）或字符串（单组）
    groups = []
    if isinstance(keywords, list):
        groups = [g for g in keywords if g and str(g).strip()]
    else:
        # 单字符串，作为一个组
        groups = [keywords]

    all_group_clauses = []
    params = {}
    param_idx = 0

    def build_clause_for_group(group_str):
        nonlocal param_idx
        slots = [s.strip() for s in str(group_str).split(";") if s.strip()]
        if not slots:
            return None, {}
        group_and_conds = []
        local_params = {}
        for slot in slots:
            options = [o.strip() for o in slot.split(",") if o.strip()]
            if not options:
                continue
            if len(options) == 1:
                p = f"kw{param_idx}"
                group_and_conds.append(f"(LOWER(title) LIKE :{p} OR LOWER(COALESCE(abstract,'')) LIKE :{p})")
                local_params[p] = f"%{options[0].lower()}%"
                param_idx += 1
            else:
                or_conds = []
                for opt in options:
                    p = f"kw{param_idx}"
                    or_conds.append(f"(LOWER(title) LIKE :{p} OR LOWER(COALESCE(abstract,'')) LIKE :{p})")
                    local_params[p] = f"%{opt.lower()}%"
                    param_idx += 1
                group_and_conds.append("(" + " OR ".join(or_conds) + ")")
        if not group_and_conds:
            return None, {}
        return " AND " + " AND ".join(group_and_conds), local_params

    for g in groups:
        clause, local = build_clause_for_group(g)
        if clause:
            all_group_clauses.append("(" + clause.lstrip(" AND ") + ")")
            params.update(local)

    if not all_group_clauses:
        return "", {}

    # 多组之间为 OR
    if len(all_group_clauses) == 1:
        return " AND " + all_group_clauses[0], params
    else:
        return " AND (" + " OR ".join(all_group_clauses) + ")", params