"""
Metadata 统计分析服务
用于统计主题下所有论文的 metadata 数据
"""
import json
from sqlalchemy import text


def analyze_theme_metadata(engines_dict, theme: str):
    """
    分析主题下所有论文的 metadata
    
    Returns:
        {
            "experimental_models": {key: {"count": int, "papers": [{title, value, conf, id}, ...]}},
            "baseline_methods": {key: {"count": int, "papers": [{title, value, conf, id}, ...]}},
            "evaluation_metrics": {key: {"count": int, "papers": [{title, value, conf, id}, ...]}},
            "datasets": {key: {"count": int, "papers": [{title, value, conf, id}, ...]}}
        }
    """
    
    stats = {
        "experimental_models": {},
        "baseline_methods": {},
        "evaluation_metrics": {},
        "datasets": {}
    }
    
    # 从所有数据库中查找该主题的论文
    for db_name, engine in engines_dict.items():
        try:
            sql = text("""
                SELECT id, title, metadata_json
                FROM papers
                WHERE theme = :theme AND extraction_status = 'completed'
            """)
            
            with engine.connect() as conn:
                try:
                    papers = conn.execute(sql, {"theme": theme}).fetchall()
                except:
                    # 如果没有 extraction_status 字段，则查询所有
                    sql_fallback = text("""
                        SELECT id, title, metadata_json
                        FROM papers
                        WHERE theme = :theme
                    """)
                    papers = conn.execute(sql_fallback, {"theme": theme}).fetchall()
                
                for paper in papers:
                    paper_id = paper[0]
                    paper_title = paper[1]
                    metadata_json = paper[2]
                    
                    if not metadata_json:
                        continue
                    
                    try:
                        metadata_list = json.loads(metadata_json)
                        
                        # metadata_list 应该是一个包含4个字典的列表
                        # [实验模型字典, 对比方法字典, 评估指标字典, 数据集字典]
                        if not isinstance(metadata_list, list) or len(metadata_list) < 4:
                            continue
                        
                        categories = [
                            ("experimental_models", metadata_list[0]),
                            ("baseline_methods", metadata_list[1]),
                            ("evaluation_metrics", metadata_list[2]),
                            ("datasets", metadata_list[3])
                        ]
                        
                        for category_name, metadata_dict in categories:
                            if not isinstance(metadata_dict, dict):
                                continue
                            
                            for key, value in metadata_dict.items():
                                if not key or key.strip() == "":
                                    continue
                                
                                # 初始化统计
                                if key not in stats[category_name]:
                                    stats[category_name][key] = {
                                        "count": 0,
                                        "papers": []
                                    }
                                
                                # 增加计数
                                stats[category_name][key]["count"] += 1
                                
                                # 添加论文信息
                                stats[category_name][key]["papers"].append({
                                    "id": paper_id,
                                    "title": paper_title,
                                    "value": str(value) if value else "",
                                    "conf": db_name.upper()
                                })
                    
                    except (json.JSONDecodeError, KeyError, IndexError) as e:
                        print(f"解析论文 {paper_id} 的 metadata 失败: {e}")
                        continue
        
        except Exception as e:
            print(f"处理数据库 {db_name} 时出错: {e}")
            continue
    
    # 对每个类别按 count 降序排序
    for category in stats:
        stats[category] = dict(sorted(
            stats[category].items(),
            key=lambda x: x[1]["count"],
            reverse=True
        ))
    
    return stats


def group_papers_by_value(papers_list):
    """
    将论文列表按 value 分组
    
    Args:
        papers_list: [{title, value, conf, id}, ...]
    
    Returns:
        {
            value1: [papers],
            value2: [papers],
            ...
        }
    """
    grouped = {}
    
    for paper in papers_list:
        value = paper.get("value", "")
        if value not in grouped:
            grouped[value] = []
        grouped[value].append(paper)
    
    return grouped
