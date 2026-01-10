"""
为所有会议论文数据库添加conference字段
用于存储自定义的会议名称显示
"""
from pathlib import Path
from sqlalchemy import create_engine, text
import sys

# 添加父目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent / 'api'))

from db import DB_CONFIG

def add_conference_column():
    """为所有数据库的papers表添加conference列"""
    
    for db_name, db_path in DB_CONFIG.items():
        print(f"\n处理数据库: {db_name}")
        
        try:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            
            with engine.connect() as conn:
                # 检查conference列是否已存在
                result = conn.execute(text("PRAGMA table_info(papers)"))
                columns = [row[1] for row in result.fetchall()]
                
                if 'conference' in columns:
                    print(f"  ✓ {db_name}: conference列已存在")
                else:
                    # 添加conference列
                    conn.execute(text("ALTER TABLE papers ADD COLUMN conference TEXT"))
                    conn.commit()
                    print(f"  ✓ {db_name}: conference列添加成功")
                    
        except Exception as e:
            print(f"  ✗ {db_name}: 处理失败 - {e}")

if __name__ == "__main__":
    print("=" * 60)
    print("为会议论文数据库添加conference字段")
    print("=" * 60)
    
    add_conference_column()
    
    print("\n" + "=" * 60)
    print("✅ 完成！")
    print("=" * 60)
