import sqlite3
from pathlib import Path
from theme_summarize import run_workflow
from tqdm import tqdm
import json

DB_NAME = "aaai"
DB_PATH = Path(__file__).parent / f"../../db/{DB_NAME}.db"

def extract_papers(db_path):
    """提取 db 中的 id, title, abstract 字段，返回字典列表"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # 使结果可按列名访问
    cursor = conn.cursor()
    
    cursor.execute("SELECT id, title, abstract FROM papers")
    rows = cursor.fetchall()
    
    papers = [
        {
            "id": row["id"],
            "title": row["title"],
            "abstract": row["abstract"]
        }
        for row in rows
    ]
    
    conn.close()
    return papers

with open(Path(__file__).parent / f"../../db/existed_theme.json", "r", encoding="utf-8") as f:
    existed_themes = f.read()
# 将二维列表中的每个值用逗号连为字符串
existed_themes = set([theme for sublist in json.loads(existed_themes) for theme in sublist])
existed_themes_str = ", ".join(existed_themes)
added_themes = set()
theme_state = {"existed_themes_str": existed_themes_str, "existed_themes": existed_themes}

def summarize_paper_theme(papers):
    """对每篇论文进行主题总结"""
    for paper in tqdm(papers, desc="论文主题总结"):
        input_data = {
            "title": paper['title'],
            "abstract": paper['abstract'],
            "existed_themes": theme_state["existed_themes_str"]
        }
        user = "test_user"
        result = run_workflow(input_data, user, response_mode="blocking")
        if "data" not in result:
            paper['theme_summary'] = ""
            continue
        if "+ " in result["data"]["outputs"]["text"]:
            # 去掉多余的加号
            result["data"]["outputs"]["text"] = result["data"]["outputs"]["text"].replace("+ ", "")
        paper['theme_summary'] = result["data"]["outputs"]["text"]
        # 更新已存在主题集合和字符串
        if result["data"]["outputs"]["text"] not in theme_state["existed_themes"] and result["data"]["outputs"]["text"] not in added_themes:
            added_themes.add(result["data"]["outputs"]["text"])
            theme_state["existed_themes_str"] += ", " + result["data"]["outputs"]["text"]
    return papers

if __name__ == "__main__":
    DB_NAME = ["aaai"]
    # DB_NAME = ["acl", "colm", "eccv", "iccv", "icml", "iclr", "neurips", "cvpr"]
    for db_name in DB_NAME:
        DB_PATH = Path(__file__).parent / f"../../db/{db_name}.db"
        papers = extract_papers(DB_PATH)
        print(f"共提取 {len(papers)} 篇论文")
        papers_addtheme = summarize_paper_theme(papers)
        # 保存结果到新文件
        out_path = Path(__file__).parent / f"../../cache/papers_theme/{db_name}_addtheme.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(papers_addtheme, f, ensure_ascii=False, indent=2)

    with open(Path(__file__).parent / f"../../db/existed_theme.json", "r", encoding="utf-8") as f:
        existed_themes = json.load(f)
    # 更新已存在主题文件
    existed_themes.append(list(added_themes))
    with open(Path(__file__).parent / f"../../db/existed_theme.json", "w", encoding="utf-8") as f:
        json.dump(existed_themes, f, ensure_ascii=False, indent=2)
        