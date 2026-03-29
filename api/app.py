from flask import Flask, send_from_directory
from flask_cors import CORS
from routes.papers import bp as papers_bp
from routes.custom_libraries import bp as custom_libraries_bp
import os
from dotenv import load_dotenv

load_dotenv()

# Flask应用配置 - 静态文件目录指向项目根目录
app = Flask(__name__, 
            static_folder='../',  # 项目根目录作为静态文件目录
            static_url_path='')
CORS(app)
app.register_blueprint(papers_bp, url_prefix="/api")
app.register_blueprint(custom_libraries_bp, url_prefix="/api")

# 提供HTML文件的路由
@app.route('/')
def index():
    return send_from_directory('..', 'index.html')

@app.route('/<path:path>')
def serve_static(path):
    # 提供所有静态文件（HTML, JS, CSS等）
    return send_from_directory('..', path)


def init_databases():
    """初始化所有数据库表结构"""
    from db import engines
    from services.extraction_db import init_extraction_tables, init_global_tables
    
    # 为所有会议数据库初始化扩展字段
    for db_name, engine in engines.items():
        try:
            init_extraction_tables(engine)
            print(f"[App] 已初始化 {db_name} 数据库的提取字段")
        except Exception as e:
            print(f"[App] 初始化 {db_name} 数据库失败: {e}")
    
    # 在 arxiv 数据库中创建全局表
    arxiv_engine = engines.get("arxiv")
    if arxiv_engine:
        try:
            init_global_tables(arxiv_engine)
            print("[App] 已初始化全局数据库表（general_phenomena, problem_solutions, theme_analysis）")
        except Exception as e:
            print(f"[App] 初始化全局数据库表失败: {e}")


def init_scheduler():
    """初始化并启动自动爬取调度器"""
    from db import engines, DB_CONFIG
    from sqlalchemy import create_engine, text
    from services.crawl_scheduler import init_scheduler as create_scheduler
    from pathlib import Path
    
    # 确保 arxiv 数据库引擎存在
    if "arxiv" not in engines:
        arxiv_path = DB_CONFIG.get("arxiv")
        if arxiv_path:
            engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)
    
    arxiv_engine = engines.get("arxiv")
    if arxiv_engine:
        scheduler = create_scheduler(engines, arxiv_engine)
        
        # 获取数据库中现有的主题，标记为已完成历史爬取
        # 遍历所有数据库（包括 arxiv）
        existing_themes = set()
        for db_name, engine in engines.items():
            try:
                with engine.connect() as conn:
                    result = conn.execute(text(
                        "SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''"
                    ))
                    for row in result:
                        if row[0]:
                            existing_themes.add(row[0])
            except:
                pass
        
        if existing_themes:
            scheduler.mark_themes_as_done(list(existing_themes))
            print(f"[App] 已标记 {len(existing_themes)} 个现有主题为已完成")
        
        scheduler.start()
        print("[App] 自动爬取调度器已启动（监控模式）")
        print(f"[App] 定时爬取时间: 每天 02:00")
    else:
        print("[App] 警告: arxiv 数据库未配置，调度器未启动")


if __name__ == "__main__":
    # 初始化数据库表结构
    init_databases()
    # 初始化调度器
    init_scheduler()
    app.run(host='0.0.0.0', debug=True, port=5000, use_reloader=False)