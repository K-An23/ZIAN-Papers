def build_keyword_condition(keywords):
    """
    构建关键词搜索条件
    支持引号语法进行精确标题匹配
    
    语法规则:
    - 用引号("")括住的内容进行精确标题匹配（返回最相似的一个结果）
    - 不带引号的部分：分号(;)表示 AND，逗号(,)表示 OR
    
    例如:
    - "Exact Title" -> 精确匹配标题（只返回最相似的一个）
    - "Title 1", "Title 2" -> 精确匹配两个标题（每个只返回最相似的一个）
    - "Exact Title", keyword -> 精确匹配标题 OR 模糊匹配关键词
    - A;B,C -> A AND (B OR C)
    """
    if not keywords:
        return "", {}, False

    import re
    
    # 检测是否包含引号
    pattern_en = r'"[^"]+"'  # 英文双引号
    pattern_cn = r'"[^"]+"'  # 中文双引号
    has_quotes = bool(re.search(pattern_en, keywords)) or bool(re.search(pattern_cn, keywords))
    
    # 如果包含引号，使用精确匹配逻辑（返回最相似的结果）
    if has_quotes:
        from services.arxiv_service import extract_quoted_strings
        quoted_titles, remaining = extract_quoted_strings(keywords)
        
        print(f"[搜索] build_keyword_condition 检测到引号")
        print(f"[搜索] 提取的标题: {quoted_titles}")
        print(f"[搜索] 剩余关键词: {remaining}")
        
        all_conditions = []
        params = {}
        param_idx = 0
        
        # 处理引号括住的精确标题
        for title in quoted_titles:
            title = title.strip()
            if title:
                p = f"exact_kw{param_idx}"
                # 使用 LIKE 进行包含匹配（大小写不敏感），更容易匹配到结果
                # 用户输入的标题应该作为标题的一部分出现
                all_conditions.append(f"title LIKE :{p} COLLATE NOCASE")
                params[p] = f"%{title}%"
                param_idx += 1
        
        # 处理剩余的关键词（如果有）
        if remaining:
            remaining_clause, remaining_params, _ = build_keyword_condition_legacy(remaining)
            if remaining_clause:
                # 将参数键名添加前缀避免冲突
                for k, v in remaining_params.items():
                    new_k = f"rem_{k}"
                    params[new_k] = v
                    remaining_clause = remaining_clause.replace(f":{k}", f":{new_k}")
                all_conditions.append(f"({remaining_clause.lstrip(' AND ')})")
        
        if not all_conditions:
            return "", {}, False, []
        
        # 所有条件用 OR 连接（引号标题之间 OR，引号标题和关键词之间也是 OR）
        final_clause = " AND (" + " OR ".join(all_conditions) + ")"
        # 返回第三个参数表示是引号搜索，需要后处理筛选最相似的结果
        return final_clause, params, True, quoted_titles
    
    # 没有引号，使用原有逻辑
    clause, params = build_keyword_condition_legacy(keywords)
    return clause, params, False, []


def build_keyword_condition_legacy(keywords):
    """
    原有的关键词搜索逻辑（不支持引号）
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


def calculate_similarity(str1, str2):
    """
    计算两个字符串的相似度（使用编辑距离）
    返回值在 0-1 之间，1表示完全相同
    """
    str1 = str1.lower().strip()
    str2 = str2.lower().strip()
    
    if str1 == str2:
        return 1.0
    
    # 使用 Levenshtein 距离算法
    m, n = len(str1), len(str2)
    if m == 0:
        return 0.0 if n > 0 else 1.0
    if n == 0:
        return 0.0
    
    # 创建距离矩阵
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    
    for i in range(m + 1):
        dp[i][0] = i
    for j in range(n + 1):
        dp[0][j] = j
    
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            if str1[i-1] == str2[j-1]:
                dp[i][j] = dp[i-1][j-1]
            else:
                dp[i][j] = min(dp[i-1][j], dp[i][j-1], dp[i-1][j-1]) + 1
    
    distance = dp[m][n]
    max_len = max(m, n)
    similarity = 1 - (distance / max_len)
    return similarity


def filter_most_similar_papers(papers, quoted_titles):
    """
    对于每个引号标题，只保留最相似的一篇论文
    
    Args:
        papers: 论文列表
        quoted_titles: 引号括住的标题列表
    
    Returns:
        过滤后的论文列表（每个引号标题只保留最相似的一篇）
    """
    if not quoted_titles or not papers:
        return papers
    
    print(f"[相似度筛选] 开始筛选，共 {len(papers)} 篇论文，{len(quoted_titles)} 个搜索标题")
    
    result_papers = []
    
    for search_title in quoted_titles:
        search_title = search_title.strip()
        if not search_title:
            continue
        
        # 计算每篇论文与搜索标题的相似度
        paper_similarities = []
        for paper in papers:
            paper_title = paper.get('title', '')
            similarity = calculate_similarity(search_title, paper_title)
            paper_similarities.append((paper, similarity))
        
        if paper_similarities:
            # 按相似度排序，选择最高的
            paper_similarities.sort(key=lambda x: x[1], reverse=True)
            best_paper, best_sim = paper_similarities[0]
            print(f"[相似度筛选] 搜索 '{search_title}' -> 找到 '{best_paper.get('title', '')}' (相似度: {best_sim:.3f})")
            
            # 避免重复添加同一篇论文
            if best_paper not in result_papers:
                result_papers.append(best_paper)
    
    print(f"[相似度筛选] 筛选完成，返回 {len(result_papers)} 篇论文")
    return result_papers