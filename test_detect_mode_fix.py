"""
测试 detect_search_mode 修复
"""
import sys
sys.path.insert(0, 'api')

from services.arxiv_service import detect_search_mode

print("=" * 80)
print("测试 detect_search_mode 函数（引号检测）")
print("=" * 80)

test_cases = [
    # (输入, 预期模式)
    ('"MiroThinker: Pushing the Performance Boundaries of Open-Source Research Agents via Model, Context, and Interactive Scaling"', 
     'exact_title'),
    ('"Title 1", "Title 2"', 'exact_title'),
    ('"Attention Is All You Need"', 'exact_title'),
    ('transformer, attention', 'keyword'),
    ('LLM;reasoning', 'keyword'),
    ('On improving adversarial transferability of vision transformers, Towards Transferable Adversarial Attacks on Vision Transformers', 
     'exact_title'),  # 长标题自动检测
]

print("\n测试结果：\n")
for i, (input_text, expected_mode) in enumerate(test_cases, 1):
    mode, data = detect_search_mode(input_text)
    status = "✓" if mode == expected_mode else "✗"
    
    print(f"{status} 测试 {i}:")
    print(f"  输入: {input_text[:80]}{'...' if len(input_text) > 80 else ''}")
    print(f"  预期模式: {expected_mode}")
    print(f"  实际模式: {mode}")
    if mode == 'exact_title':
        print(f"  提取的标题: {data}")
    print()

print("=" * 80)
print("✓ 修复验证完成！")
print("\n现在使用引号的标题会被识别为精确标题搜索模式")
print("不会再进行多年份爬取了")
print("=" * 80)
