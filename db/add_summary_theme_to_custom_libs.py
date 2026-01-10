"""
为所有自定义论文库添加summary和theme字段，使其与会议库保持一致
"""
from pathlib import Path
from sqlalchemy import create_engine, text
import sys
import json

# 添加父目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent / 'api'))

# 自定义库目录
CUSTOM_DB_DIR = Path(__file__).parent / "custom_libraries"
METADATA_FILE = CUSTOM_DB_DIR / "libraries_metadata.json"

def add_summary_theme_to_custom_libs():
    """为所有自定义库的papers表添加summary和theme列"""
    
    if not CUSTOM_DB_DIR.exists():
        print(f"自定义库目录不存在: {CUSTOM_DB_DIR}")
        return
    
    if not METADATA_FILE.exists():
        print("没有找到自定义库元数据文件")
        return
    
    # 读取元数据
    try:
        metadata = json.loads(METADATA_FILE.read_text(encoding='utf-8'))
    except Exception as e:
        print(f"读取元数据失败: {e}")
        return
    
    if not metadata:
        print("没有自定义库需要处理")
        return
    
    print(f"\n找到 {len(metadata)} 个自定义库")
    
    for lib in metadata:
        lib_id = lib['id']
        lib_name = lib['name']
        db_path = CUSTOM_DB_DIR / f"{lib_id}.db"
        
        if not db_path.exists():
            print(f"  ⚠️  {lib_name}: 数据库文件不存在")
            continue
        
        print(f"\n处理自定义库: {lib_name}")
        
        try:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            
            with engine.connect() as conn:
                # 检查表结构
                result = conn.execute(text("PRAGMA table_info(papers)"))
                columns = [row[1] for row in result.fetchall()]
                
                # 检查并添加summary列
                if 'summary' in columns:
                    print(f"  ✓ {lib_name}: summary列已存在")
                else:
                    conn.execute(text("ALTER TABLE papers ADD COLUMN summary TEXT"))
                    conn.commit()
                    print(f"  ✓ {lib_name}: summary列添加成功")
                
                # 检查并添加theme列
                if 'theme' in columns:
                    print(f"  ✓ {lib_name}: theme列已存在")
                else:
                    conn.execute(text("ALTER TABLE papers ADD COLUMN theme TEXT"))
                    conn.commit()
                    print(f"  ✓ {lib_name}: theme列添加成功")
                    
        except Exception as e:
            print(f"  ✗ {lib_name}: 处理失败 - {e}")

if __name__ == "__main__":
    print("=" * 60)
    print("为自定义论文库添加summary和theme字段")
    print("=" * 60)
    
    add_summary_theme_to_custom_libs()
    
    print("\n" + "=" * 60)
    print("✅ 完成！")
    print("=" * 60)
