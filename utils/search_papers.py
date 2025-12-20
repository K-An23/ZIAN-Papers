def build_keyword_condition(keywords: str):
    """
    解析分号分隔的关键词，构建 SQL 条件和参数
    多个关键词是"与"关系（AND）
    """
    if not keywords:
        return "", {}
    
    keyword_list = [k.strip() for k in keywords.split(';') if k.strip()]
    if not keyword_list:
        return "", {}
    
    conditions = []
    params = {}
    for i, kw in enumerate(keyword_list):
        param_name = f"kw{i}"
        conditions.append(f"(LOWER(title) LIKE :{param_name} OR LOWER(COALESCE(abstract, '')) LIKE :{param_name})")
        params[param_name] = f"%{kw.lower()}%"
    
    sql_fragment = " AND " + " AND ".join(conditions)
    return sql_fragment, params