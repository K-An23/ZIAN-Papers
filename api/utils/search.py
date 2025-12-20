def build_keyword_condition(keywords: str):
    """
    构建关键词搜索条件
    - 分号(;)分隔不同的关键词槽位，表示 AND 关系
    - 逗号(,)在同一个槽位内表示可选项，表示 OR 关系
    例如: "A;B,C" 表示 A AND (B OR C)，即包含A和B 或者 包含A和C
    """
    if not keywords:
        return "", {}
    
    # 先按分号分隔成多个槽位（AND 关系）
    slots = [s.strip() for s in keywords.split(";") if s.strip()]
    if not slots:
        return "", {}
    
    all_and_conds, params = [], {}
    param_idx = 0
    
    for slot in slots:
        # 每个槽位内按逗号分隔成多个选项（OR 关系）
        options = [o.strip() for o in slot.split(",") if o.strip()]
        if not options:
            continue
        
        if len(options) == 1:
            # 只有一个选项，直接作为条件
            p = f"kw{param_idx}"
            all_and_conds.append(f"(LOWER(title) LIKE :{p} OR LOWER(COALESCE(abstract,'')) LIKE :{p})")
            params[p] = f"%{options[0].lower()}%"
            param_idx += 1
        else:
            # 多个选项，用 OR 连接
            or_conds = []
            for opt in options:
                p = f"kw{param_idx}"
                or_conds.append(f"(LOWER(title) LIKE :{p} OR LOWER(COALESCE(abstract,'')) LIKE :{p})")
                params[p] = f"%{opt.lower()}%"
                param_idx += 1
            all_and_conds.append("(" + " OR ".join(or_conds) + ")")
    
    if not all_and_conds:
        return "", {}
    
    return " AND " + " AND ".join(all_and_conds), params