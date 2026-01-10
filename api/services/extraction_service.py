"""
论文提取服务
负责调用 summaryinfo_extract 和 papersmethod_conclusion 提取论文信息
"""
import json
import os
import re
from sqlalchemy import text
from utils.summaryinfo_extract import run_workflow as run_summary_workflow
from utils.papersmethod_conclusion import upload_file, run_workflow as run_method_workflow
from utils.download_pdf import download_pdf
from services.extraction_db import (
    update_paper_extraction, 
    add_general_phenomenon, 
    add_problem_solution
)


def clean_json_output(text: str) -> str:
    """
    清理API返回的文本，移除Markdown代码块标记，并尝试修复被截断的JSON
    
    Args:
        text: 原始文本
    
    Returns:
        str: 清理后的JSON文本
    """
    if not text:
        return text
    
    # 移除开头的 ```json 或 ```
    text = re.sub(r'^```(?:json)?\s*\n?', '', text.strip())
    
    # 移除结尾的 ```
    text = re.sub(r'\n?```\s*$', '', text.strip())
    
    cleaned = text.strip()
    
    # 检查JSON是否被截断（缺少结束的 } 或 "）
    if cleaned and not cleaned.endswith('}'):
        # 检查最后一个字符
        if cleaned.endswith(',') or cleaned.endswith(':'):
            # 移除最后的逗号或冒号
            cleaned = cleaned.rstrip(',: \t\n')
        
        # 如果最后没有引号，可能是字符串值被截断
        if cleaned.count('"') % 2 != 0:
            # 奇数个引号，添加缺失的引号
            cleaned += '"'
        
        # 添加缺失的结束大括号
        cleaned += '}'
    
    return cleaned


def extract_single_paper(engine, paper_id: str, paper_title: str, summary: str, pdf_url: str, user: str = "ZIAN"):
    """
    对单篇论文执行完整提取流程
    
    Args:
        engine: 数据库引擎
        paper_id: 论文ID
        paper_title: 论文标题
        summary: 论文摘要/总结内容
        pdf_url: PDF下载链接
        user: 用户名
    
    Returns:
        dict: 提取结果 {"success": bool, "step": str, "message": str, "data": dict}
    """
    
    # 初始化变量，确保在整个函数作用域内可用
    metadata_list = []
    core_question = ""
    general_phenomena = []
    method_data = {}
    
    # 第一步：提取 metadata、core_question、general_phenomena
    try:
        update_paper_extraction(engine, paper_id, status="processing")
        
        # 调用 summaryinfo_extract
        input_data = {"content": summary}
        summary_result = run_summary_workflow(input_data, user)
        
        # 检查API调用是否成功
        if not summary_result or 'data' not in summary_result:
            error_msg = f"summaryinfo_extract API调用失败: {summary_result}"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "api_call", "message": error_msg}
        
        # 解析返回的 JSON
        try:
            output_text = summary_result['data']['outputs']['text']
            
            # 检查输出是否为空
            if not output_text or not output_text.strip():
                error_msg = "summaryinfo_extract 返回空内容"
                update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
                return {"success": False, "step": "empty_output", "message": error_msg}
            
            # 清理Markdown代码块标记
            cleaned_text = clean_json_output(output_text)
            extraction_data = json.loads(cleaned_text)
            
            metadata_list = extraction_data.get("metadata_list", [])
            core_question = extraction_data.get("core_question", "")
            general_phenomena = extraction_data.get("general_phenomena", [])
            
            # 存储 metadata、core_question、general_phenomena 和原始输出到论文表
            update_paper_extraction(
                engine, 
                paper_id, 
                metadata_json=json.dumps(metadata_list),
                core_question=core_question,
                general_phenomena=json.dumps(general_phenomena),  # 保存实验现象
                raw_summary_output=output_text  # 保存原始输出
            )
            
        except (KeyError, json.JSONDecodeError) as e:
            output_preview = output_text if len(output_text) <= 1000 else (output_text[:500] + '\n...\n' + output_text[-500:])
            error_msg = f"summaryinfo_extract 输出解析失败: {str(e)}\n输出长度: {len(output_text)} 字符\n原始输出: {output_preview}"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "parse_summary", "message": error_msg}
            
    except Exception as e:
        error_msg = f"summaryinfo_extract 执行异常: {str(e)}"
        update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
        return {"success": False, "step": "summary_extract", "message": error_msg}
    
    # 第二步：下载 PDF 并提取问题-解决手段
    file_path = None
    try:
        # 下载 PDF
        file_path = download_pdf(pdf_url)
        if not file_path:
            error_msg = "PDF 下载失败"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "download_pdf", "message": error_msg}
        
        # 上传文件到工作流
        file_id = upload_file(file_path, user)
        if not file_id:
            error_msg = "PDF 文件上传失败"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "upload_pdf", "message": error_msg}
        
        # 调用 papersmethod_conclusion
        method_result = run_method_workflow(file_id, user)
        
        # 检查API调用是否成功
        if not method_result or 'data' not in method_result:
            error_msg = f"papersmethod_conclusion API调用失败: {method_result}"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "api_call", "message": error_msg}
        
        # 解析返回的 JSON
        try:
            output_text = method_result['data']['outputs']['text']
            
            # 检查输出是否为空
            if not output_text or not output_text.strip():
                error_msg = "papersmethod_conclusion 返回空内容"
                update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
                return {"success": False, "step": "empty_output", "message": error_msg}
            
            # 清理Markdown代码块标记
            cleaned_text = clean_json_output(output_text)
            method_data = json.loads(cleaned_text)
            
            # method_data 应该是一个字典，键是问题，值是解决手段
            # 存储到论文表，包括原始输出
            update_paper_extraction(
                engine,
                paper_id,
                method_solutions_json=json.dumps(method_data),
                raw_method_output=output_text  # 保存原始输出
            )
            
        except (KeyError, json.JSONDecodeError) as e:
            output_preview = output_text if len(output_text) <= 1000 else (output_text[:500] + '\n...\n' + output_text[-500:])
            error_msg = f"papersmethod_conclusion 输出解析失败: {str(e)}\n输出长度: {len(output_text)} 字符\n原始输出: {output_preview}"
            update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
            return {"success": False, "step": "parse_method", "message": error_msg}
        
    except Exception as e:
        error_msg = f"papersmethod_conclusion 执行异常: {str(e)}"
        update_paper_extraction(engine, paper_id, status="failed", error=error_msg)
        return {"success": False, "step": "method_extract", "message": error_msg}
    finally:
        # 清理下载的 PDF
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except:
                pass
    
    # 第三步：标记提取完成
    update_paper_extraction(engine, paper_id, status="completed")
    
    # 从数据库读取原始输出（使用 SQL 查询）
    raw_summary_output = ""
    raw_method_output = ""
    
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT raw_summary_output, raw_method_output FROM papers WHERE id = :paper_id"),
            {"paper_id": paper_id}
        ).fetchone()
        
        if result:
            raw_summary_output = result[0] or ""
            raw_method_output = result[1] or ""
    
    return {
        "success": True,
        "step": "complete",
        "message": "提取完成",
        "data": {
            "metadata_list": metadata_list,
            "core_question": core_question,
            "general_phenomena": general_phenomena,
            "method_solutions": method_data,
            "raw_summary_output": raw_summary_output,
            "raw_method_output": raw_method_output
        }
    }


def publish_to_global_db(arxiv_engine, paper_id: str, paper_title: str, 
                         general_phenomena: list, method_solutions: dict, force: bool = False):
    """
    将提取结果发布到全局数据库
    
    Args:
        arxiv_engine: arxiv 数据库引擎（全局数据库所在）
        paper_id: 论文ID
        paper_title: 论文标题
        general_phenomena: 实验现象列表
        method_solutions: 问题-解决手段字典
        force: 是否强制覆盖已存在的记录
    """
    from sqlalchemy import text
    
    # 如果强制覆盖，先删除已存在的记录
    if force:
        with arxiv_engine.connect() as conn:
            # 删除该论文的所有实验现象（使用LIKE匹配paper_ids）
            conn.execute(
                text("DELETE FROM general_phenomena WHERE paper_ids LIKE :paper_id"),
                {"paper_id": f"%{paper_id}%"}
            )
            # 删除该论文的所有问题-解决手段（solutions是JSON，使用LIKE匹配）
            conn.execute(
                text("DELETE FROM problem_solutions WHERE solutions LIKE :paper_id"),
                {"paper_id": f"%{paper_id}%"}
            )
            conn.commit()
            print(f"[发布] 已删除论文 {paper_id} 的旧记录")
    
    # 发布实验现象
    for phenomenon in general_phenomena:
        if phenomenon and phenomenon.strip():
            add_general_phenomenon(arxiv_engine, phenomenon, paper_id, paper_title)
    
    # 发布问题-解决手段
    for problem, solution in method_solutions.items():
        if problem and solution:
            add_problem_solution(arxiv_engine, problem, solution, paper_id, paper_title)


def batch_extract_theme_papers(engines_dict, theme: str, user: str = "ZIAN"):
    """
    批量提取主题下所有论文
    
    Args:
        engines_dict: 所有数据库引擎字典
        theme: 主题名称
        user: 用户名
    
    Returns:
        dict: 统计信息 {"total": int, "success": int, "failed": int, "results": list}
    """
    from sqlalchemy import text
    
    results = []
    success_count = 0
    failed_count = 0
    
    # 从所有数据库中查找该主题的论文
    for db_name, engine in engines_dict.items():
        try:
            sql = text("""
                SELECT id, title, summary, pdf_url
                FROM papers
                WHERE theme = :theme AND summary IS NOT NULL AND summary != ''
            """)
            
            with engine.connect() as conn:
                papers = conn.execute(sql, {"theme": theme}).fetchall()
                
                for paper in papers:
                    paper_id = paper[0]
                    paper_title = paper[1]
                    summary = paper[2]
                    pdf_url = paper[3]
                    
                    if not summary or not pdf_url:
                        results.append({
                            "paper_id": paper_id,
                            "paper_title": paper_title,
                            "success": False,
                            "message": "缺少 summary 或 pdf_url"
                        })
                        failed_count += 1
                        continue
                    
                    # 执行提取
                    result = extract_single_paper(
                        engine, paper_id, paper_title, summary, pdf_url, user
                    )
                    
                    if result["success"]:
                        success_count += 1
                        
                        # 发布到全局数据库
                        arxiv_engine = engines_dict.get("arxiv")
                        if arxiv_engine:
                            try:
                                publish_to_global_db(
                                    arxiv_engine,
                                    paper_id,
                                    paper_title,
                                    result["data"].get("general_phenomena", []),
                                    result["data"].get("method_solutions", {})
                                )
                            except Exception as e:
                                print(f"发布到全局数据库失败: {e}")
                    else:
                        failed_count += 1
                    
                    results.append({
                        "paper_id": paper_id,
                        "paper_title": paper_title,
                        "success": result["success"],
                        "message": result.get("message", ""),
                        "step": result.get("step", "")
                    })
                    
        except Exception as e:
            print(f"处理数据库 {db_name} 时出错: {e}")
            continue
    
    return {
        "total": success_count + failed_count,
        "success": success_count,
        "failed": failed_count,
        "results": results
    }
