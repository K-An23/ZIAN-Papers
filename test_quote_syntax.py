"""
测试引号语法功能
"""
from api.services.arxiv_service import extract_quoted_strings, parse_keywords


def test_extract_quoted_strings():
    """测试提取引号内容"""
    print("=" * 80)
    print("测试 extract_quoted_strings 函数")
    print("=" * 80)
    
    test_cases = [
        ('"Title 1", "Title 2"', ['Title 1', 'Title 2'], ''),
        ('"Title with, comma", keyword', ['Title with, comma'], 'keyword'),
        ('"Long title here", keyword1, keyword2', ['Long title here'], 'keyword1, keyword2'),
        ('keyword1, "Title", keyword2', ['Title'], 'keyword1, keyword2'),
        ('"Title 1","Title 2","Title 3"', ['Title 1', 'Title 2', 'Title 3'], ''),
        ('no quotes here', [], 'no quotes here'),
        ('"Only one title"', ['Only one title'], ''),
    ]
    
    for i, (input_text, expected_quotes, expected_remaining) in enumerate(test_cases, 1):
        print(f"\n测试 {i}:")
        print(f"  输入: {input_text}")
        quotes, remaining = extract_quoted_strings(input_text)
        print(f"  提取的引号内容: {quotes}")
        print(f"  剩余文本: '{remaining}'")
        print(f"  预期引号内容: {expected_quotes}")
        print(f"  预期剩余文本: '{expected_remaining}'")
        
        if quotes == expected_quotes:
            print("  ✓ 引号内容匹配")
        else:
            print("  ✗ 引号内容不匹配")
        
        # 剩余文本的比较可能有空格差异，简单检查
        if remaining.replace(' ', '') == expected_remaining.replace(' ', ''):
            print("  ✓ 剩余文本匹配")
        else:
            print(f"  ⚠ 剩余文本可能有差异")


def test_parse_keywords():
    """测试关键词解析（包括引号支持）"""
    print("\n" + "=" * 80)
    print("测试 parse_keywords 函数（引号语法）")
    print("=" * 80)
    
    test_cases = [
        # (输入, 描述)
        ('"Title with, comma here"', '单个引号标题（包含逗号）'),
        ('"Title 1", "Title 2"', '多个引号标题（OR关系）'),
        ('"Long title", keyword1, keyword2', '混合：引号标题 + 关键词'),
        ('keyword1, "Title", keyword2', '混合：关键词 + 引号标题 + 关键词'),
        ('LLM,GPT,BERT', '纯关键词OR'),
        ('LLM;reasoning', '纯关键词AND'),
        ('"Title 1", "Title 2"; keyword', '复杂混合'),
    ]
    
    for input_text, description in test_cases:
        print(f"\n输入: {input_text}")
        print(f"描述: {description}")
        result = parse_keywords(input_text)
        print(f"解析结果: {result}")


def test_real_world_examples():
    """测试真实世界的例子"""
    print("\n" + "=" * 80)
    print("真实场景测试")
    print("=" * 80)
    
    examples = [
        '"On improving adversarial transferability of vision transformers"',
        '"On improving adversarial transferability of vision transformers", "Towards Transferable Adversarial Attacks on Vision Transformers"',
        '"Attention Is All You Need"',
        '"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"',
        'transformer, attention, "Attention Is All You Need"',
    ]
    
    for example in examples:
        print(f"\n示例: {example}")
        result = parse_keywords(example)
        print(f"解析: {result}")


if __name__ == "__main__":
    test_extract_quoted_strings()
    test_parse_keywords()
    test_real_world_examples()
    
    print("\n" + "=" * 80)
    print("所有测试完成！")
    print("=" * 80)
