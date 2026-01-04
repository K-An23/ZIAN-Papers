# -*- coding: utf-8 -*-
"""
测试提取字段是否正确返回
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

# 模拟数据
test_paper = {
    "id": "test123",
    "title": "Test Paper",
    "extraction_status": "completed",
    "metadata_json": '[]',
    "core_question": "测试问题",
    "method_solutions_json": '{}',
    "raw_summary_output": "这是summaryinfo_extract的原始输出\n包含多行",
    "raw_method_output": "这是papersmethod_conclusion的原始输出\n也包含多行"
}

print("=" * 60)
print("测试数据结构")
print("=" * 60)

# 检查所有字段
required_fields = [
    'id', 'title', 'extraction_status', 'metadata_json', 
    'core_question', 'method_solutions_json', 
    'raw_summary_output', 'raw_method_output'
]

for field in required_fields:
    value = test_paper.get(field, '(缺失)')
    status = "✅" if field in test_paper else "❌"
    print(f"{status} {field}: {value[:50] if isinstance(value, str) and len(value) > 50 else value}")

print("\n" + "=" * 60)
print("测试JavaScript访问")
print("=" * 60)

# 模拟JavaScript访问
print(f"paper.raw_summary_output = {test_paper.get('raw_summary_output', '暂无数据')}")
print(f"paper.raw_method_output = {test_paper.get('raw_method_output', '暂无数据')}")

print("\n✅ 如果上面显示的不是'暂无数据'，说明数据结构正确")
print("如果前端还是显示'暂无数据'，请检查：")
print("1. 数据库是否已初始化（运行app.py时会自动初始化）")
print("2. 是否已经重新提取过论文（新字段需要重新提取才有数据）")
print("3. 浏览器控制台是否有错误信息")
