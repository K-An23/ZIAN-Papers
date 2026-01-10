"""
测试自定义论文库API功能
"""
import requests
import json

BASE_URL = "http://localhost:5000/api"

def test_custom_library_api():
    print("=" * 60)
    print("测试自定义论文库API")
    print("=" * 60)
    
    # 1. 创建自定义论文库
    print("\n[1] 创建自定义论文库...")
    create_data = {
        "name": "测试论文库",
        "description": "这是一个测试用的自定义论文库"
    }
    
    try:
        res = requests.post(f"{BASE_URL}/custom-libraries", json=create_data)
        print(f"状态码: {res.status_code}")
        result = res.json()
        print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
        
        if result.get('success'):
            lib_id = result['library']['id']
            print(f"\n✅ 创建成功，库ID: {lib_id}")
            
            # 2. 列出所有自定义库
            print("\n[2] 列出所有自定义库...")
            res = requests.get(f"{BASE_URL}/custom-libraries")
            result = res.json()
            print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
            
            # 3. 添加论文
            print("\n[3] 向自定义库添加论文...")
            paper_data = {
                "id": "test_paper_001",
                "title": "测试论文：深度学习在自然语言处理中的应用",
                "authors": "张三, 李四, 王五",
                "year": 2024,
                "abstract": "本文探讨了深度学习技术在自然语言处理领域的最新进展...",
                "TLDR": "深度学习NLP综述",
                "primary_area": "Natural Language Processing",
                "keywords": "deep learning, NLP, transformer",
                "pdf_url": "https://example.com/paper.pdf"
            }
            
            res = requests.post(f"{BASE_URL}/custom-libraries/{lib_id}/papers", json=paper_data)
            result = res.json()
            print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
            
            if result.get('success'):
                print("\n✅ 论文添加成功")
                
                # 4. 查询论文列表
                print("\n[4] 查询论文列表...")
                res = requests.get(f"{BASE_URL}/custom-libraries/{lib_id}/papers")
                result = res.json()
                print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
                print(f"\n✅ 查询成功，共 {result.get('total', 0)} 篇论文")
                
                # 5. 删除论文库（可选）
                print("\n[5] 删除论文库...")
                confirm = input("是否删除测试论文库？(y/n): ")
                if confirm.lower() == 'y':
                    res = requests.delete(f"{BASE_URL}/custom-libraries/{lib_id}")
                    result = res.json()
                    print(f"响应: {json.dumps(result, ensure_ascii=False, indent=2)}")
                    if result.get('success'):
                        print("\n✅ 删除成功")
            else:
                print(f"\n❌ 论文添加失败: {result.get('error')}")
        else:
            print(f"\n❌ 创建失败: {result.get('error')}")
            
    except Exception as e:
        print(f"\n❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    print("请确保Flask服务器正在运行 (python api/app.py)")
    print("按Enter继续测试...")
    input()
    
    test_custom_library_api()
