"""
论文提取相关的数据库服务
包括：metadata提取、核心问题、实验现象、问题-解决手段等
"""
from sqlalchemy import text
from datetime import datetime
import json
import uuid


def init_extraction_tables(engine):
    """初始化提取相关的数据库表"""
    
    # 1. 扩展 papers 表（如果字段不存在则添加）
    with engine.connect() as conn:
        # 检查并添加 metadata_json 字段
        try:
            conn.execute(text("SELECT metadata_json FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN metadata_json TEXT DEFAULT ''"))
        
        # 检查并添加 core_question 字段
        try:
            conn.execute(text("SELECT core_question FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN core_question TEXT DEFAULT ''"))
        
        # 检查并添加 extraction_status 字段
        try:
            conn.execute(text("SELECT extraction_status FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN extraction_status TEXT DEFAULT 'pending'"))
        
        # 检查并添加 extraction_error 字段
        try:
            conn.execute(text("SELECT extraction_error FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN extraction_error TEXT DEFAULT ''"))
        
        # 检查并添加 method_solutions_json 字段（存储问题-解决手段）
        try:
            conn.execute(text("SELECT method_solutions_json FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN method_solutions_json TEXT DEFAULT ''"))
        
        # 检查并添加 raw_summary_output 字段（存储summaryinfo_extract原始输出）
        try:
            conn.execute(text("SELECT raw_summary_output FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN raw_summary_output TEXT DEFAULT ''"))
        
        # 检查并添加 raw_method_output 字段（存储papersmethod_conclusion原始输出）
        try:
            conn.execute(text("SELECT raw_method_output FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN raw_method_output TEXT DEFAULT ''"))
        
        # 检查并添加 general_phenomena 字段（存储实验现象列表）
        try:
            conn.execute(text("SELECT general_phenomena FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN general_phenomena TEXT DEFAULT ''"))
        
        conn.commit()


def init_global_tables(engine):
    """初始化全局数据库表"""
    
    # 2. 创建 general_phenomena 表（全局实验现象数据库）
    create_phenomena_table = text("""
        CREATE TABLE IF NOT EXISTS general_phenomena (
            id TEXT PRIMARY KEY,
            content TEXT NOT NULL,
            paper_ids TEXT,
            paper_titles TEXT,
            source TEXT DEFAULT 'auto',
            created_at TEXT,
            updated_at TEXT
        )
    """)
    
    # 3. 创建 problem_solutions 表（全局问题-解决手段数据库）
    create_solutions_table = text("""
        CREATE TABLE IF NOT EXISTS problem_solutions (
            id TEXT PRIMARY KEY,
            problem TEXT NOT NULL,
            solutions TEXT NOT NULL,
            source TEXT DEFAULT 'auto',
            created_at TEXT,
            updated_at TEXT
        )
    """)
    
    # 4. 创建 theme_analysis 表（主题趋势分析）
    create_analysis_table = text("""
        CREATE TABLE IF NOT EXISTS theme_analysis (
            theme TEXT PRIMARY KEY,
            analysis_content TEXT DEFAULT '',
            updated_at TEXT
        )
    """)
    
    with engine.connect() as conn:
        conn.execute(create_phenomena_table)
        conn.execute(create_solutions_table)
        conn.execute(create_analysis_table)
        
        # 为已存在的表添加source字段
        try:
            conn.execute(text("SELECT source FROM general_phenomena LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE general_phenomena ADD COLUMN source TEXT DEFAULT 'auto'"))
        
        try:
            conn.execute(text("SELECT source FROM problem_solutions LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE problem_solutions ADD COLUMN source TEXT DEFAULT 'auto'"))
        
        conn.commit()


def update_paper_extraction(engine, paper_id: str, metadata_json: str = None, 
                            core_question: str = None, status: str = None, 
                            error: str = None, method_solutions_json: str = None,
                            raw_summary_output: str = None, raw_method_output: str = None,
                            general_phenomena: str = None):
    """更新论文的提取结果"""
    updates = []
    params = {"paper_id": paper_id}
    
    if metadata_json is not None:
        updates.append("metadata_json = :metadata_json")
        params["metadata_json"] = metadata_json
    
    if core_question is not None:
        updates.append("core_question = :core_question")
        params["core_question"] = core_question
    
    if status is not None:
        updates.append("extraction_status = :status")
        params["status"] = status
    
    if error is not None:
        updates.append("extraction_error = :error")
        params["error"] = error
    
    if method_solutions_json is not None:
        updates.append("method_solutions_json = :method_solutions_json")
        params["method_solutions_json"] = method_solutions_json
    
    if raw_summary_output is not None:
        updates.append("raw_summary_output = :raw_summary_output")
        params["raw_summary_output"] = raw_summary_output
    
    if raw_method_output is not None:
        updates.append("raw_method_output = :raw_method_output")
        params["raw_method_output"] = raw_method_output
    
    if general_phenomena is not None:
        updates.append("general_phenomena = :general_phenomena")
        params["general_phenomena"] = general_phenomena
    
    if not updates:
        return
    
    sql = text(f"UPDATE papers SET {', '.join(updates)} WHERE id = :paper_id")
    
    with engine.connect() as conn:
        conn.execute(sql, params)
        conn.commit()


def get_paper_extraction(engine, paper_id: str):
    """获取论文的提取结果"""
    sql = text("""
        SELECT id, title, metadata_json, core_question, extraction_status, 
               extraction_error, method_solutions_json, pdf_url, summary,
               raw_summary_output, raw_method_output, general_phenomena
        FROM papers WHERE id = :paper_id
    """)
    
    with engine.connect() as conn:
        try:
            result = conn.execute(sql, {"paper_id": paper_id}).fetchone()
            if result:
                return {
                    "id": result[0],
                    "title": result[1],
                    "metadata_json": result[2],
                    "core_question": result[3],
                    "extraction_status": result[4],
                    "extraction_error": result[5],
                    "method_solutions_json": result[6],
                    "pdf_url": result[7],
                    "summary": result[8],
                    "raw_summary_output": result[9] if len(result) > 9 else "",
                    "raw_method_output": result[10] if len(result) > 10 else "",
                    "general_phenomena": result[11] if len(result) > 11 else ""
                }
        except Exception as e:
            # 如果字段不存在，回退到不包含原始输出的查询
            if 'no such column' in str(e):
                fallback_sql = text("""
                    SELECT id, title, metadata_json, core_question, extraction_status, 
                           extraction_error, method_solutions_json, pdf_url, summary
                    FROM papers WHERE id = :paper_id
                """)
                result = conn.execute(fallback_sql, {"paper_id": paper_id}).fetchone()
                if result:
                    return {
                        "id": result[0],
                        "title": result[1],
                        "metadata_json": result[2],
                        "core_question": result[3],
                        "extraction_status": result[4],
                        "extraction_error": result[5],
                        "method_solutions_json": result[6],
                        "pdf_url": result[7],
                        "summary": result[8],
                        "raw_summary_output": "",
                        "raw_method_output": "",
                        "general_phenomena": ""
                    }
            else:
                raise
        return None


def add_general_phenomenon(engine, content: str, paper_id: str, paper_title: str):
    """添加实验现象到全局数据库"""
    phenomenon_id = str(uuid.uuid4())
    now = datetime.now().isoformat()
    
    sql = text("""
        INSERT INTO general_phenomena (id, content, paper_ids, paper_titles, created_at, updated_at)
        VALUES (:id, :content, :paper_ids, :paper_titles, :created_at, :updated_at)
    """)
    
    with engine.connect() as conn:
        conn.execute(sql, {
            "id": phenomenon_id,
            "content": content,
            "paper_ids": paper_id,
            "paper_titles": paper_title,
            "created_at": now,
            "updated_at": now
        })
        conn.commit()
    
    return phenomenon_id


def add_problem_solution(engine, problem: str, solution: str, paper_id: str, paper_title: str):
    """添加问题-解决手段到全局数据库"""
    solution_id = str(uuid.uuid4())
    now = datetime.now().isoformat()
    
    # solutions 存储为 JSON 数组
    solutions_data = json.dumps([{
        "solution": solution,
        "paper_id": paper_id,
        "paper_title": paper_title
    }])
    
    sql = text("""
        INSERT INTO problem_solutions (id, problem, solutions, created_at, updated_at)
        VALUES (:id, :problem, :solutions, :created_at, :updated_at)
    """)
    
    with engine.connect() as conn:
        conn.execute(sql, {
            "id": solution_id,
            "problem": problem,
            "solutions": solutions_data,
            "created_at": now,
            "updated_at": now
        })
        conn.commit()
    
    return solution_id


def get_all_phenomena(engine, search_query: str = None):
    """获取所有实验现象"""
    if search_query:
        sql = text("""
            SELECT id, content, paper_ids, paper_titles, created_at, updated_at
            FROM general_phenomena
            WHERE content LIKE :query
            ORDER BY created_at DESC
        """)
        params = {"query": f"%{search_query}%"}
    else:
        sql = text("""
            SELECT id, content, paper_ids, paper_titles, created_at, updated_at
            FROM general_phenomena
            ORDER BY created_at DESC
        """)
        params = {}
    
    with engine.connect() as conn:
        results = conn.execute(sql, params).fetchall()
        return [{
            "id": r[0],
            "content": r[1],
            "paper_ids": r[2].split(",") if r[2] else [],
            "paper_titles": r[3].split("|||") if r[3] else [],
            "created_at": r[4],
            "updated_at": r[5]
        } for r in results]


def get_all_problem_solutions(engine, search_query: str = None):
    """获取所有问题-解决手段"""
    if search_query:
        sql = text("""
            SELECT id, problem, solutions, created_at, updated_at
            FROM problem_solutions
            WHERE problem LIKE :query
            ORDER BY created_at DESC
        """)
        params = {"query": f"%{search_query}%"}
    else:
        sql = text("""
            SELECT id, problem, solutions, created_at, updated_at
            FROM problem_solutions
            ORDER BY created_at DESC
        """)
        params = {}
    
    with engine.connect() as conn:
        results = conn.execute(sql, params).fetchall()
        return [{
            "id": r[0],
            "problem": r[1],
            "solutions": json.loads(r[2]) if r[2] else [],
            "created_at": r[3],
            "updated_at": r[4]
        } for r in results]


def merge_phenomena(engine, source_id: str, target_id: str):
    """合并两个实验现象"""
    sql_get = text("SELECT content, paper_ids, paper_titles FROM general_phenomena WHERE id = :id")
    
    with engine.connect() as conn:
        source = conn.execute(sql_get, {"id": source_id}).fetchone()
        target = conn.execute(sql_get, {"id": target_id}).fetchone()
        
        if not source or not target:
            return False
        
        # 合并内容
        merged_content = target[0] + "\n" + source[0]
        merged_paper_ids = target[1] + "," + source[1] if source[1] else target[1]
        merged_paper_titles = target[2] + "|||" + source[2] if source[2] else target[2]
        
        # 更新目标记录
        sql_update = text("""
            UPDATE general_phenomena 
            SET content = :content, paper_ids = :paper_ids, paper_titles = :paper_titles, updated_at = :updated_at
            WHERE id = :id
        """)
        conn.execute(sql_update, {
            "content": merged_content,
            "paper_ids": merged_paper_ids,
            "paper_titles": merged_paper_titles,
            "updated_at": datetime.now().isoformat(),
            "id": target_id
        })
        
        # 删除源记录
        sql_delete = text("DELETE FROM general_phenomena WHERE id = :id")
        conn.execute(sql_delete, {"id": source_id})
        
        conn.commit()
    
    return True


def merge_problem_solutions(engine, source_id: str, target_id: str):
    """合并两个问题-解决手段"""
    sql_get = text("SELECT problem, solutions FROM problem_solutions WHERE id = :id")
    
    with engine.connect() as conn:
        source = conn.execute(sql_get, {"id": source_id}).fetchone()
        target = conn.execute(sql_get, {"id": target_id}).fetchone()
        
        if not source or not target:
            return False
        
        # 合并问题
        merged_problem = target[0] + "\n" + source[0]
        
        # 合并解决方案
        target_solutions = json.loads(target[1]) if target[1] else []
        source_solutions = json.loads(source[1]) if source[1] else []
        merged_solutions = target_solutions + source_solutions
        
        # 更新目标记录
        sql_update = text("""
            UPDATE problem_solutions 
            SET problem = :problem, solutions = :solutions, updated_at = :updated_at
            WHERE id = :id
        """)
        conn.execute(sql_update, {
            "problem": merged_problem,
            "solutions": json.dumps(merged_solutions),
            "updated_at": datetime.now().isoformat(),
            "id": target_id
        })
        
        # 删除源记录
        sql_delete = text("DELETE FROM problem_solutions WHERE id = :id")
        conn.execute(sql_delete, {"id": source_id})
        
        conn.commit()
    
    return True


def delete_phenomenon(engine, phenomenon_id: str):
    """删除实验现象"""
    sql = text("DELETE FROM general_phenomena WHERE id = :id")
    with engine.connect() as conn:
        conn.execute(sql, {"id": phenomenon_id})
        conn.commit()


def create_phenomenon(engine, content: str):
    """创建新实验现象"""
    import uuid
    phenomenon_id = str(uuid.uuid4())
    sql = text("""
        INSERT INTO general_phenomena (id, content, paper_ids, paper_titles, created_at, updated_at)
        VALUES (:id, :content, :paper_ids, :paper_titles, :created_at, :updated_at)
    """)
    with engine.connect() as conn:
        now = datetime.now().isoformat()
        conn.execute(sql, {
            "id": phenomenon_id,
            "content": content,
            "paper_ids": "",
            "paper_titles": "",
            "created_at": now,
            "updated_at": now
        })
        conn.commit()
    return phenomenon_id


def delete_problem_solution(engine, solution_id: str):
    """删除问题-解决手段"""
    sql = text("DELETE FROM problem_solutions WHERE id = :id")
    with engine.connect() as conn:
        conn.execute(sql, {"id": solution_id})
        conn.commit()


def create_problem_solution(engine, problem: str, solutions: list):
    """创建新问题-解决方案"""
    import uuid
    solution_id = str(uuid.uuid4())
    sql = text("""
        INSERT INTO problem_solutions (id, problem, solutions, created_at, updated_at)
        VALUES (:id, :problem, :solutions, :created_at, :updated_at)
    """)
    with engine.connect() as conn:
        now = datetime.now().isoformat()
        conn.execute(sql, {
            "id": solution_id,
            "problem": problem,
            "solutions": json.dumps(solutions),
            "created_at": now,
            "updated_at": now
        })
        conn.commit()
    return solution_id


def update_phenomenon_content(engine, phenomenon_id: str, content: str):
    """更新实验现象内容"""
    sql = text("""
        UPDATE general_phenomena 
        SET content = :content, updated_at = :updated_at
        WHERE id = :id
    """)
    with engine.connect() as conn:
        conn.execute(sql, {
            "content": content,
            "updated_at": datetime.now().isoformat(),
            "id": phenomenon_id
        })
        conn.commit()


def update_phenomenon_papers(engine, phenomenon_id: str, paper_ids: list, paper_titles: list):
    """更新实验现象的论文来源"""
    sql = text("""
        UPDATE general_phenomena 
        SET paper_ids = :paper_ids, paper_titles = :paper_titles, updated_at = :updated_at
        WHERE id = :id
    """)
    with engine.connect() as conn:
        conn.execute(sql, {
            "paper_ids": ",".join(paper_ids),
            "paper_titles": "|||".join(paper_titles),
            "updated_at": datetime.now().isoformat(),
            "id": phenomenon_id
        })
        conn.commit()


def update_problem_solution_content(engine, solution_id: str, problem: str = None, solutions: str = None):
    """更新问题-解决手段内容"""
    updates = []
    params = {"id": solution_id, "updated_at": datetime.now().isoformat()}
    
    if problem is not None:
        updates.append("problem = :problem")
        params["problem"] = problem
    
    if solutions is not None:
        updates.append("solutions = :solutions")
        params["solutions"] = solutions
    
    if not updates:
        return
    
    updates.append("updated_at = :updated_at")
    sql = text(f"UPDATE problem_solutions SET {', '.join(updates)} WHERE id = :id")
    
    with engine.connect() as conn:
        conn.execute(sql, params)
        conn.commit()


def get_theme_analysis(engine, theme: str):
    """获取主题趋势分析"""
    sql = text("SELECT analysis_content FROM theme_analysis WHERE theme = :theme")
    with engine.connect() as conn:
        result = conn.execute(sql, {"theme": theme}).fetchone()
        return result[0] if result else ""


def update_theme_analysis(engine, theme: str, analysis_content: str):
    """更新主题趋势分析"""
    sql_check = text("SELECT theme FROM theme_analysis WHERE theme = :theme")
    
    with engine.connect() as conn:
        exists = conn.execute(sql_check, {"theme": theme}).fetchone()
        
        if exists:
            sql = text("""
                UPDATE theme_analysis 
                SET analysis_content = :content, updated_at = :updated_at
                WHERE theme = :theme
            """)
        else:
            sql = text("""
                INSERT INTO theme_analysis (theme, analysis_content, updated_at)
                VALUES (:theme, :content, :updated_at)
            """)
        
        conn.execute(sql, {
            "theme": theme,
            "content": analysis_content,
            "updated_at": datetime.now().isoformat()
        })
        conn.commit()
