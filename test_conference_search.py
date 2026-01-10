"""
测试会议论文搜索的引号功能
"""
import sys
sys.path.insert(0, 'api')

from services.arxiv_service import extract_quoted_strings

print("=" * 80)
print("测试引号提取功能")
print("=" * 80)

# 测试用例
test_query = '"MiroThinker: Pushing the Performance Boundaries of Open-Source Research Agents via Model, Context, and Interactive Scaling"'

print(f"\n输入查询: {test_query}\n")

# 提取引号内容
quoted_titles, remaining = extract_quoted_strings(test_query)

print(f"提取的标题数量: {len(quoted_titles)}")
print(f"提取的标题:")
for i, title in enumerate(quoted_titles, 1):
    print(f"  {i}. {title}")

print(f"\n剩余关键词: '{remaining}'")

if len(quoted_titles) == 1 and not remaining:
    print("\n✓ 正确识别为单个精确标题搜索")
    print("✓ 应该只返回精确匹配的论文（0篇或1篇）")
else:
    print("\n✗ 识别有误")
    
print("\n" + "=" * 80)

# 测试正则表达式
import re
pattern = r'[""]([^""]+)[""]'
has_quotes = bool(re.search(pattern, test_query))
print(f"正则检测到引号: {has_quotes}")

if has_quotes:
    matches = re.findall(pattern, test_query)
    print(f"正则提取的内容: {matches}")

print("=" * 80)
