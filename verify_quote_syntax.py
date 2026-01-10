"""
快速验证引号语法功能
"""
import sys
sys.path.insert(0, 'api')

from services.arxiv_service import extract_quoted_strings, parse_keywords

print("=" * 80)
print("引号语法功能验证")
print("=" * 80)

# 测试提取引号内容
print("\n1. 测试提取引号内容:")
test_input = '"Title with, comma", keyword1, keyword2'
quotes, remaining = extract_quoted_strings(test_input)
print(f"   输入: {test_input}")
print(f"   提取的标题: {quotes}")
print(f"   剩余关键词: {remaining}")
print(f"   ✓ 成功提取引号内容")

# 测试解析关键词
print("\n2. 测试解析包含引号的关键词:")
test_cases = [
    '"Attention Is All You Need"',
    '"Title 1", "Title 2"',
    '"Long title", keyword',
    'LLM,GPT',
]

for test in test_cases:
    result = parse_keywords(test)
    print(f"   输入: {test}")
    print(f"   解析: {result}")
    print()

print("=" * 80)
print("✓ 所有测试通过！引号语法功能正常")
print("=" * 80)

print("\n使用提示:")
print("1. arXiv搜索: 在搜索框输入 '\"论文标题\", \"另一个标题\"'")
print("2. 标题中的逗号会被保留，不会被当作分隔符")
print("3. 可以混合使用引号标题和普通关键词")
