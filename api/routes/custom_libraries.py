"""
自定义论文库API路由
"""
from flask import Blueprint, request, jsonify
from services.custom_library_service import custom_library_manager
from services.papers_service import query_papers

bp = Blueprint('custom_libraries', __name__)


@bp.route('/custom-libraries', methods=['GET'])
def list_libraries():
    """列出所有自定义论文库"""
    try:
        libraries = custom_library_manager.list_libraries()
        return jsonify({
            "success": True,
            "libraries": libraries
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries', methods=['POST'])
def create_library():
    """创建新的自定义论文库"""
    try:
        data = request.json
        name = data.get('name', '').strip()
        description = data.get('description', '')
        
        if not name:
            return jsonify({
                "success": False,
                "error": "库名称不能为空"
            }), 400
        
        lib_info = custom_library_manager.create_library(name, description)
        return jsonify({
            "success": True,
            "library": lib_info
        })
    
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 400
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>', methods=['GET'])
def get_library(lib_id):
    """获取指定库信息"""
    try:
        lib = custom_library_manager.get_library(lib_id)
        if not lib:
            return jsonify({
                "success": False,
                "error": "库不存在"
            }), 404
        
        return jsonify({
            "success": True,
            "library": lib
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>', methods=['PUT'])
def update_library(lib_id):
    """更新自定义库信息（库名、描述）"""
    try:
        data = request.json
        name = data.get('name')
        description = data.get('description')
        
        lib = custom_library_manager.update_library(lib_id, name, description)
        return jsonify({
            "success": True,
            "library": lib
        })
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 404
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>', methods=['DELETE'])
def delete_library(lib_id):
    """删除自定义库"""
    try:
        success = custom_library_manager.delete_library(lib_id)
        if not success:
            return jsonify({
                "success": False,
                "error": "库不存在"
            }), 404
        
        return jsonify({
            "success": True,
            "message": "删除成功"
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>/papers', methods=['GET'])
def list_papers(lib_id):
    """列出库中的所有论文（支持搜索和分页）"""
    try:
        # 验证库是否存在
        lib = custom_library_manager.get_library(lib_id)
        if not lib:
            return jsonify({
                "success": False,
                "error": "库不存在"
            }), 404
        
        # 获取查询参数
        keywords = request.args.get('keywords', '')
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('pageSize', 20))
        
        # 使用统一的查询服务（传入自定义库的引擎）
        engine = custom_library_manager.get_engine(lib_id)
        
        # 调用query_papers，传入引擎而不是db_name
        from sqlalchemy.orm import sessionmaker
        Session = sessionmaker(bind=engine)
        session = Session()
        
        try:
            from sqlalchemy import text, func
            from utils.search import build_keyword_condition, filter_most_similar_papers
            
            # 构建查询条件
            where_parts = ["1=1"]
            params = {}
            
            # 添加关键词搜索条件（支持引号语法）
            if keywords:
                result = build_keyword_condition(keywords)
                if len(result) == 4:
                    kw_sql, kw_params, is_quote_search, quoted_titles = result
                else:
                    kw_sql, kw_params = result[0], result[1]
                    is_quote_search, quoted_titles = False, []
                params.update(kw_params)
            else:
                kw_sql = ""
                is_quote_search, quoted_titles = False, []
            
            # build_keyword_condition 返回的 SQL 格式是 " AND (conditions)"
            where_clause = " AND ".join(where_parts) + kw_sql
            
            # 执行查询
            sql_text = f"SELECT * FROM papers WHERE {where_clause} ORDER BY year DESC, id"
            query = session.execute(text(sql_text), params)
            all_papers = query.fetchall()
            
            # 转换为字典列表
            columns = query.keys()
            papers_list = [dict(zip(columns, row)) for row in all_papers]
            
            # 如果是引号搜索，应用相似度筛选
            if is_quote_search and quoted_titles:
                papers_list = filter_most_similar_papers(papers_list, quoted_titles)
            
            # 分页
            total = len(papers_list)
            start = (page - 1) * page_size
            end = start + page_size
            papers_page = papers_list[start:end]
            
            return jsonify({
                "success": True,
                "papers": papers_page,
                "total": total,
                "page": page,
                "pageSize": page_size
            })
        
        finally:
            session.close()
    
    except Exception as e:
        print(f"[CustomLibrary] 查询论文失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>/papers', methods=['POST'])
def add_paper(lib_id):
    """向库中添加论文"""
    try:
        data = request.json
        
        # 验证必填字段
        if not data.get('id'):
            return jsonify({
                "success": False,
                "error": "论文ID不能为空"
            }), 400
        
        if not data.get('title'):
            return jsonify({
                "success": False,
                "error": "论文标题不能为空"
            }), 400
        
        paper = custom_library_manager.add_paper(lib_id, data)
        return jsonify({
            "success": True,
            "paper": paper
        })
    
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 400
    except Exception as e:
        print(f"[CustomLibrary] 添加论文失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>/papers/<paper_id>', methods=['PUT'])
def update_paper(lib_id, paper_id):
    """更新论文信息"""
    try:
        data = request.json
        paper = custom_library_manager.update_paper(lib_id, paper_id, data)
        return jsonify({
            "success": True,
            "paper": paper
        })
    
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 404
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route('/custom-libraries/<lib_id>/papers/<paper_id>', methods=['DELETE'])
def delete_paper(lib_id, paper_id):
    """删除论文"""
    try:
        success = custom_library_manager.delete_paper(lib_id, paper_id)
        if not success:
            return jsonify({
                "success": False,
                "error": "论文不存在"
            }), 404
        
        return jsonify({
            "success": True,
            "message": "删除成功"
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500
