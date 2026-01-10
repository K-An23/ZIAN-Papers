"""
自定义论文库管理服务
支持用户创建自己的论文库，字段与会议论文库保持一致
"""
import os
import json
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional
from sqlalchemy import create_engine, Column, String, Text, Integer, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session

# 自定义库存储目录
CUSTOM_DB_DIR = Path(__file__).parent / "../../db/custom_libraries"
CUSTOM_DB_DIR.mkdir(parents=True, exist_ok=True)

# 元数据文件路径
METADATA_FILE = CUSTOM_DB_DIR / "libraries_metadata.json"

Base = declarative_base()


class Paper(Base):
    """论文表结构（与会议论文库保持一致）"""
    __tablename__ = 'papers'
    
    id = Column(String(64), primary_key=True)
    title = Column(Text, nullable=False)
    authors = Column(Text)
    abstract = Column(Text)
    TLDR = Column(Text)
    primary_area = Column(Text)
    keywords = Column(Text)
    pdf_url = Column(String(512))
    year = Column(Integer, index=True)
    conference = Column(String(128))  # 所属会议名
    summary = Column(Text)  # 总结内容（与会议库一致）
    theme = Column(Text)  # 主题标签（与会议库一致）
    created_at = Column(DateTime, default=datetime.now)


class CustomLibraryManager:
    """自定义论文库管理器"""
    
    def __init__(self):
        self.metadata_file = METADATA_FILE
        self._ensure_metadata_file()
    
    def _ensure_metadata_file(self):
        """确保元数据文件存在"""
        if not self.metadata_file.exists():
            self.metadata_file.write_text(json.dumps([], ensure_ascii=False, indent=2))
    
    def _load_metadata(self) -> List[Dict]:
        """加载元数据"""
        try:
            return json.loads(self.metadata_file.read_text(encoding='utf-8'))
        except Exception as e:
            print(f"[CustomLibrary] 加载元数据失败: {e}")
            return []
    
    def _save_metadata(self, metadata: List[Dict]):
        """保存元数据"""
        try:
            self.metadata_file.write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2),
                encoding='utf-8'
            )
        except Exception as e:
            print(f"[CustomLibrary] 保存元数据失败: {e}")
    
    def list_libraries(self) -> List[Dict]:
        """列出所有自定义库"""
        return self._load_metadata()
    
    def get_library(self, lib_id: str) -> Optional[Dict]:
        """获取指定库信息"""
        metadata = self._load_metadata()
        for lib in metadata:
            if lib['id'] == lib_id:
                return lib
        return None
    
    def create_library(self, name: str, description: str = "") -> Dict:
        """
        创建新的自定义论文库
        
        Args:
            name: 库名称
            description: 库描述
        
        Returns:
            创建的库信息
        """
        metadata = self._load_metadata()
        
        # 检查名称是否已存在
        for lib in metadata:
            if lib['name'] == name:
                raise ValueError(f"库名称 '{name}' 已存在")
        
        # 生成库ID（使用时间戳+名称的hash）
        lib_id = f"custom_{int(datetime.now().timestamp())}_{hash(name) % 10000}"
        
        # 创建数据库文件
        db_path = CUSTOM_DB_DIR / f"{lib_id}.db"
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        
        # 创建表结构
        Base.metadata.create_all(engine)
        
        # 保存元数据
        lib_info = {
            "id": lib_id,
            "name": name,
            "description": description,
            "db_path": str(db_path),
            "created_at": datetime.now().isoformat(),
            "paper_count": 0
        }
        metadata.append(lib_info)
        self._save_metadata(metadata)
        
        print(f"[CustomLibrary] 创建论文库: {name} (ID: {lib_id})")
        return lib_info
    
    def update_library(self, lib_id: str, name: str = None, description: str = None) -> Dict:
        """更新自定义库信息"""
        metadata = self._load_metadata()
        
        for lib in metadata:
            if lib['id'] == lib_id:
                if name:
                    lib['name'] = name
                if description is not None:
                    lib['description'] = description
                
                self._save_metadata(metadata)
                print(f"[CustomLibrary] 更新论文库: {lib['name']} (ID: {lib_id})")
                return lib
        
        raise ValueError(f"库不存在: {lib_id}")
    
    def delete_library(self, lib_id: str) -> bool:
        """删除自定义库"""
        metadata = self._load_metadata()
        
        for i, lib in enumerate(metadata):
            if lib['id'] == lib_id:
                # 删除数据库文件
                db_path = Path(lib['db_path'])
                if db_path.exists():
                    db_path.unlink()
                
                # 从元数据中移除
                metadata.pop(i)
                self._save_metadata(metadata)
                
                print(f"[CustomLibrary] 删除论文库: {lib['name']} (ID: {lib_id})")
                return True
        
        return False
    
    def get_engine(self, lib_id: str):
        """获取指定库的数据库引擎"""
        lib = self.get_library(lib_id)
        if not lib:
            raise ValueError(f"库不存在: {lib_id}")
        
        db_path = Path(lib['db_path'])
        if not db_path.exists():
            raise FileNotFoundError(f"数据库文件不存在: {db_path}")
        
        return create_engine(f"sqlite:///{db_path}", future=True)
    
    def get_session(self, lib_id: str) -> Session:
        """获取数据库会话"""
        engine = self.get_engine(lib_id)
        SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
        return SessionLocal()
    
    def add_paper(self, lib_id: str, paper_data: Dict) -> Dict:
        """
        向自定义库添加论文
        
        Args:
            lib_id: 库ID
            paper_data: 论文数据字典
        
        Returns:
            添加的论文信息
        """
        session = self.get_session(lib_id)
        
        try:
            # 检查论文是否已存在
            existing = session.query(Paper).filter_by(id=paper_data['id']).first()
            if existing:
                raise ValueError(f"论文ID已存在: {paper_data['id']}")
            
            # 创建论文对象
            paper = Paper(
                id=paper_data['id'],
                title=paper_data.get('title', ''),
                authors=paper_data.get('authors', ''),
                abstract=paper_data.get('abstract', ''),
                TLDR=paper_data.get('TLDR', ''),
                primary_area=paper_data.get('primary_area', ''),
                keywords=paper_data.get('keywords', ''),
                pdf_url=paper_data.get('pdf_url', ''),
                year=paper_data.get('year'),
                conference=paper_data.get('conference', '')  # 新增：会议名
            )
            
            session.add(paper)
            session.commit()
            
            # 更新论文数量
            self._update_paper_count(lib_id)
            
            print(f"[CustomLibrary] 添加论文: {paper.title}")
            return paper_data
        
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()
    
    def update_paper(self, lib_id: str, paper_id: str, paper_data: Dict) -> Dict:
        """更新论文信息"""
        session = self.get_session(lib_id)
        
        try:
            paper = session.query(Paper).filter_by(id=paper_id).first()
            if not paper:
                raise ValueError(f"论文不存在: {paper_id}")
            
            # 更新字段
            for key, value in paper_data.items():
                if hasattr(paper, key) and key != 'id':
                    setattr(paper, key, value)
            
            session.commit()
            
            print(f"[CustomLibrary] 更新论文: {paper.title}")
            return paper_data
        
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()
    
    def delete_paper(self, lib_id: str, paper_id: str) -> bool:
        """删除论文"""
        session = self.get_session(lib_id)
        
        try:
            paper = session.query(Paper).filter_by(id=paper_id).first()
            if not paper:
                return False
            
            session.delete(paper)
            session.commit()
            
            # 更新论文数量
            self._update_paper_count(lib_id)
            
            print(f"[CustomLibrary] 删除论文: {paper.title}")
            return True
        
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()
    
    def _update_paper_count(self, lib_id: str):
        """更新库中的论文数量"""
        session = self.get_session(lib_id)
        try:
            count = session.query(Paper).count()
            
            metadata = self._load_metadata()
            for lib in metadata:
                if lib['id'] == lib_id:
                    lib['paper_count'] = count
                    break
            self._save_metadata(metadata)
        finally:
            session.close()


# 全局管理器实例
custom_library_manager = CustomLibraryManager()
